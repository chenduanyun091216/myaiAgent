"""Office、PDF 与表格文件解析。"""

import base64
import binascii
import csv
import io
import json
import re

from models.exceptions import InvalidRequestException
from models.document_import.chunking import (
    CHUNK_SIZE,
    CHUNK_OVERLAP,
    _is_heading,
    _recursive_chunks,
    _text,
    split_records,
)


def _decode(data):
    return data.decode("utf-8-sig", errors="replace")


def _ocr_image(data, filename="embedded.png"):
    from models.ocr import OCRUnavailableError, recognize_image_data

    try:
        text = recognize_image_data(data, filename)["text"].strip()
    except OCRUnavailableError as exc:
        raise InvalidRequestException(str(exc)) from exc
    return f"\n[图片 OCR]\n{text}\n" if text else ""


def _ocr_inline_images(text, ocr_images=True):
    uri_pattern = re.compile(r"data:image/[A-Za-z0-9.+-]+;base64,([A-Za-z0-9+/]+={0,2})", re.IGNORECASE)

    def recognize(uri, payload):
        if not ocr_images:
            return ""
        try:
            image_data = base64.b64decode(payload, validate=True)
        except (ValueError, binascii.Error):
            return uri
        return _ocr_image(image_data)

    def replace_tag(match):
        return recognize(match.group("uri"), match.group("payload"))

    image_tag = re.compile(
        r"<[A-Za-z][\w:-]*\b[^>]*\bsrc\s*=\s*[\"']?(?P<uri>data:image/[A-Za-z0-9.+-]+;base64,(?P<payload>[A-Za-z0-9+/]+={0,2}))[\"']?[^>]*>",
        re.IGNORECASE,
    )
    text = image_tag.sub(replace_tag, text)
    return uri_pattern.sub(lambda match: recognize(match.group(0), match.group(1)), text)


def _parse_text(data, size=CHUNK_SIZE, overlap=CHUNK_OVERLAP, filename="", *, ocr_images=True):
    return split_records(_ocr_inline_images(_decode(data), ocr_images), size, overlap, filename)


def _docx_paragraph_text(paragraph, ocr_images=True):
    from docx.oxml.ns import qn

    parts = []
    for node in paragraph._p.iter():
        if node.tag == qn("w:t"):
            parts.append(node.text or "")
        elif node.tag in {qn("w:tab"), qn("w:br"), qn("w:cr")}:
            parts.append("\n")
        elif ocr_images and node.tag == qn("a:blip"):
            relationship_id = node.get(qn("r:embed"))
            image_part = paragraph.part.related_parts.get(relationship_id)
            if image_part is not None:
                parts.append(_ocr_image(image_part.blob, str(image_part.partname)))
    return "".join(parts).strip()


def _docx_cell_text(cell, ocr_images=True):
    parts = []
    for block in cell.iter_inner_content():
        if hasattr(block, "rows"):
            parts.extend(_docx_cell_text(nested_cell, ocr_images) for row in block.rows for nested_cell in row.cells)
        else:
            value = _docx_paragraph_text(block, ocr_images)
            if value:
                parts.append(value)
    return "\n".join(part for part in parts if part)


def _table_records(rows, size, table_number, hierarchy_path):
    """Keep rows together and repeat their labeled columns in each group."""
    if not rows:
        return []
    width = max(len(row) for row in rows)
    headers = [rows[0][index] if index < len(rows[0]) and rows[0][index] else f"列{index + 1}"
               for index in range(width)]
    labeled = [
        (number, " | ".join(f"{headers[index]}: {value}" for index, value in enumerate(row) if value))
        for number, row in enumerate(rows[1:], 2) if any(row)
    ]
    if not labeled and any(rows[0]):
        labeled = [(1, " | ".join(value for value in rows[0] if value))]
    groups = []
    lines = []
    start = end = length = 0

    def flush():
        if lines:
            metadata = {
                "chunk_strategy": "table_group", "table_number": table_number,
                "row_start": start, "row_end": end,
            }
            if hierarchy_path:
                metadata["hierarchy_path"] = hierarchy_path
            if any(len(line) > size for line in lines):
                metadata["chunk_warning"] = "table_row_exceeds_target"
            groups.append({"document": "\n".join(lines), "metadata": metadata})

    for number, line in labeled:
        if lines and length + 1 + len(line) > size:
            flush()
            lines = []
            length = 0
        if not lines:
            start = number
        length += len(line) + bool(lines)
        lines.append(line)
        end = number
    flush()
    return groups


def _parse_docx(data, size=CHUNK_SIZE, overlap=CHUNK_OVERLAP, filename="", *, ocr_images=True):
    try:
        from docx import Document
    except ImportError as exc:
        raise InvalidRequestException("导入 Word 需要安装 python-docx") from exc
    document = Document(io.BytesIO(data))
    parts = []
    records = []
    headings = []
    table_number = 0

    def flush_text():
        if parts:
            records.extend(_parse_text(
                "\n\n".join(parts).encode("utf-8"), size, overlap, filename, ocr_images=ocr_images,
            ))
            parts.clear()

    for block in document.iter_inner_content():
        if hasattr(block, "rows"):
            flush_text()
            table_number += 1
            rows = [[""] * row.grid_cols_before +
                    [_text(_docx_cell_text(cell, ocr_images)) for cell in row.cells]
                    for row in block.rows]
            records.extend(_table_records(rows, size, table_number, " > ".join(value for _, value in headings)))
            continue
        value = _docx_paragraph_text(block, ocr_images)
        if not value:
            continue
        style_name = block.style.name or ""
        level_match = re.search(r"(?:Heading|标题)\s*(\d+)$", style_name, re.IGNORECASE)
        if level_match:
            level = int(level_match.group(1))
            headings = [(depth, title) for depth, title in headings if depth < level]
            headings.append((level, value))
            parts.append("#" * level + " " + value)
        else:
            if not parts:
                parts.extend("#" * depth + " " + title for depth, title in headings)
            parts.append(value)
    flush_text()
    return records


def _record_page_numbers(document, pages):
    normalized_document = re.sub(r"\s+", " ", document).strip()
    anchor_width = min(12, len(normalized_document))
    anchors = {
        normalized_document[index:index + anchor_width]
        for index in range(0, len(normalized_document), max(1, anchor_width))
        if len(normalized_document[index:index + anchor_width]) == anchor_width
    }
    matches = []
    for page_number, page_text in pages:
        normalized_page = re.sub(r"\s+", " ", page_text).strip()
        if not normalized_page:
            continue
        if normalized_document in normalized_page or normalized_page in normalized_document:
            matches.append(page_number)
            continue
        if anchors and any(anchor in normalized_page for anchor in anchors):
            matches.append(page_number)
    return matches


def _pdf_page_image_text(images):
    parts = []
    for image in images:
        image_data = getattr(image, "data", None)
        if image_data:
            parts.append(_ocr_image(image_data, getattr(image, "name", "embedded.png")))
    return "".join(parts).strip()


def _repeated_header_pdf_table(pages, size):
    """Recognize a table only when consecutive layout pages repeat a fixed header."""
    if len(pages) < 2 or any(right[0] != left[0] + 1 for left, right in zip(pages, pages[1:])):
        return []
    header = None
    rows, row_pages = [], []
    for page_number, text in pages:
        cells = [re.split(r" {2,}|\t+", line.strip()) for line in text.splitlines() if line.strip()]
        if len(cells) < 2 or len(cells[0]) < 2:
            return []
        if header is None:
            header = cells[0]
            rows.append(header)
        if cells[0] != header or any(len(row) != len(header) for row in cells[1:]):
            return []
        rows.extend(cells[1:])
        row_pages.extend([page_number] * (len(cells) - 1))
    records = _table_records(rows, size, 1, "")
    for record in records:
        metadata = record["metadata"]
        metadata["page_start"] = row_pages[metadata["row_start"] - 2]
        metadata["page_end"] = row_pages[metadata["row_end"] - 2]
        metadata["page"] = metadata["page_end"]
    return records


def _parse_pdf(data, size=CHUNK_SIZE, overlap=CHUNK_OVERLAP, filename="", ocr_scanned_pages=False, *, ocr_images=True):
    try:
        from pypdf import PdfReader
    except ImportError as exc:
        raise InvalidRequestException("导入 PDF 需要安装 pypdf") from exc
    pages = []
    scanned_pages = []
    embedded_image_pages = 0
    from models.ocr import MAX_OCR_PDF_PAGES

    for page_index, page in enumerate(PdfReader(io.BytesIO(data)).pages, 1):
        try:
            page_text = (page.extract_text(
                extraction_mode="layout",
                layout_mode_space_vertically=True,
            ) or "").strip()
        except TypeError:
            page_text = (page.extract_text() or "").strip()
        page_text = "\n".join(
            line for line in page_text.splitlines() if not re.fullmatch(r"\s*\d+\s*", line)
        ).strip()
        image_items = list(getattr(page, "images", ())) if ocr_images and (page_text or not ocr_scanned_pages) else []
        if image_items:
            embedded_image_pages += 1
            if embedded_image_pages > MAX_OCR_PDF_PAGES:
                raise InvalidRequestException(f"单个 PDF 最多 OCR {MAX_OCR_PDF_PAGES} 页")
        if page_text:
            image_text = _pdf_page_image_text(image_items)
            if image_text:
                page_text += "\n\n" + image_text
            pages.append((page_index, page_text))
        elif ocr_images and ocr_scanned_pages:
            scanned_pages.append(page_index - 1)
            if embedded_image_pages + len(scanned_pages) > MAX_OCR_PDF_PAGES:
                raise InvalidRequestException(f"单个 PDF 最多 OCR {MAX_OCR_PDF_PAGES} 页")
        else:
            image_text = _pdf_page_image_text(image_items)
            if image_text:
                pages.append((page_index, image_text))
    if scanned_pages:
        from models.ocr import OCRUnavailableError, recognize_pdf_pages

        try:
            recognized_pages = recognize_pdf_pages(data, scanned_pages)
        except OCRUnavailableError as exc:
            raise InvalidRequestException(str(exc)) from exc
        pages.extend(
            (page["page"], page["text"])
            for page in recognized_pages if page["text"].strip()
        )
        pages.sort(key=lambda item: item[0])
    if not pages:
        return []
    if not scanned_pages:
        table = _repeated_header_pdf_table(pages, size)
        if table:
            return table
    combined = pages[0][1]
    previous_text = pages[0][1]
    for _, page_text in pages[1:]:
        previous_lines = [line for line in previous_text.splitlines() if line.strip()]
        separator = "\n\n" if len(previous_lines) == 1 and _is_heading(previous_lines[0]) else "\n"
        combined += separator + page_text
        previous_text = page_text
    records = split_records(combined, size, overlap, filename)
    first_page, last_page = pages[0][0], pages[-1][0]
    scanned_page_numbers = {index + 1 for index in scanned_pages}
    for record in records:
        page_numbers = _record_page_numbers(record["document"], pages)
        page_start = min(page_numbers) if page_numbers else first_page
        page_end = max(page_numbers) if page_numbers else last_page
        record["metadata"]["page"] = page_end
        if any(page_start <= number <= page_end for number in scanned_page_numbers):
            record["metadata"]["chunk_warning"] = "ocr_text_layout_unverified"
        if page_start != page_end:
            record["metadata"].update(page_start=page_start, page_end=page_end)
    return records


def _excel_value(value):
    return value if isinstance(value, (str, int, float, bool)) or value is None else str(value)


def _excel_image_texts(sheet):
    images = {}
    for image in getattr(sheet, "_images", ()):
        source = getattr(getattr(image, "anchor", None), "_from", None)
        if source is None:
            continue
        image_format = getattr(image, "format", None) or "png"
        text = _ocr_image(image._data(), f"embedded.{image_format}")
        if text:
            key = (int(source.row) + 1, int(source.col) + 1)
            images.setdefault(key, []).append(text.strip())
    return images


def _parse_excel(data):
    try:
        from openpyxl import load_workbook
    except ImportError as exc:
        raise InvalidRequestException("导入 Excel 需要安装 openpyxl") from exc
    workbook = load_workbook(io.BytesIO(data), read_only=False, data_only=True)
    records = []
    try:
        for sheet in workbook.worksheets:
            rows = sheet.iter_rows(values_only=True)
            headers = [_text(value) for value in next(rows, ())]
            if "document" not in headers:
                raise InvalidRequestException(f"Excel 工作表“{sheet.title}”必须包含 document 列")
            document_index = headers.index("document")
            image_texts = _excel_image_texts(sheet)
            last_row = max([sheet.max_row, *(row for row, _ in image_texts)], default=sheet.max_row)
            for row_number in range(2, last_row + 1):
                row = tuple(
                    sheet.cell(row=row_number, column=index + 1).value
                    for index in range(max(len(headers), sheet.max_column))
                )
                row_images = {
                    column: list(texts) for (image_row, column), texts in image_texts.items()
                    if image_row == row_number
                }
                document_parts = [_text(row[document_index] if document_index < len(row) else "")]
                document_parts.extend(row_images.pop(document_index + 1, []))
                document = "\n".join(part for part in document_parts if part)
                if not document and not row_images:
                    continue
                metadata = {}
                metadata_value = row[headers.index("metadata")] if "metadata" in headers and headers.index("metadata") < len(row) else None
                if metadata_value:
                    try:
                        metadata = json.loads(str(metadata_value))
                    except (TypeError, json.JSONDecodeError) as exc:
                        raise InvalidRequestException(f"Excel 工作表“{sheet.title}”第 {row_number} 行 metadata 必须是 JSON 对象") from exc
                    if not isinstance(metadata, dict):
                        raise InvalidRequestException(f"Excel 工作表“{sheet.title}”第 {row_number} 行 metadata 必须是 JSON 对象")
                for index, header in enumerate(headers):
                    if header and header not in {"document", "id", "collection_name", "metadata"} and index < len(row) and row[index] is not None:
                        metadata[header] = _excel_value(row[index])
                row_context = []
                for index, header in enumerate(headers):
                    if not header or header in {"document", "id", "collection_name", "metadata"}:
                        continue
                    cell_parts = [_text(row[index]) if index < len(row) else ""]
                    cell_parts.extend(row_images.pop(index + 1, []))
                    cell_value = "\n".join(part for part in cell_parts if part)
                    if cell_value:
                        row_context.append(f"{header}: {cell_value}")
                row_context.extend(
                    "\n".join(["图片 OCR：", *texts]) for texts in row_images.values()
                )
                if row_context:
                    document = "\n".join([*row_context, document])
                records.append({
                    "id": _text(row[headers.index("id")]) if "id" in headers and headers.index("id") < len(row) else "",
                    "collection_name": _text(row[headers.index("collection_name")]) if "collection_name" in headers and headers.index("collection_name") < len(row) else "",
                    "document": document,
                    "metadata": {**metadata, "chunk_strategy": "table_row"},
                })
    finally:
        workbook.close()
    return records


def _parse_csv(data, size=CHUNK_SIZE, overlap=CHUNK_OVERLAP, filename="", *, ocr_images=True):
    rows = [[_ocr_inline_images(_text(value), ocr_images) for value in row]
            for row in csv.reader(io.StringIO(_decode(data)))]
    if not rows:
        return _parse_text(data, size, overlap, filename, ocr_images=ocr_images)
    width = max(map(len, rows))
    rows[0].extend([""] * (width - len(rows[0])))
    return _table_records(rows, size, 1, "")


def _parse_pptx(data, size=CHUNK_SIZE, overlap=CHUNK_OVERLAP, filename="", *, ocr_images=True):
    try:
        from pptx import Presentation
        from pptx.enum.shapes import MSO_SHAPE_TYPE
    except ImportError as exc:
        raise InvalidRequestException("导入 PPT 需要安装 python-pptx") from exc
    presentation = Presentation(io.BytesIO(data))
    records = []
    for slide_number, slide in enumerate(presentation.slides, 1):
        texts = []
        table_number = 0
        title = _text(slide.shapes.title.text) if slide.shapes.title is not None else ""

        def flush_text():
            if not texts:
                return
            content = "\n\n".join(texts)
            for chunk in ([content] if len(content) <= size else _recursive_chunks(content, size, overlap)):
                metadata = {"chunk_strategy": "slide", "slide_number": slide_number}
                if title:
                    metadata["hierarchy_path"] = title
                records.append({"document": chunk, "metadata": metadata})
            texts.clear()

        def append_shapes(shapes):
            nonlocal table_number
            for shape in sorted(shapes, key=lambda item: (item.top, item.left)):
                if getattr(shape, "shape_type", None) == MSO_SHAPE_TYPE.GROUP:
                    append_shapes(shape.shapes)
                elif getattr(shape, "shape_type", None) == MSO_SHAPE_TYPE.PICTURE:
                    if ocr_images:
                        image_text = _ocr_image(shape.image.blob, f"embedded.{shape.image.ext}").strip()
                        if image_text:
                            texts.append(image_text)
                elif getattr(shape, "has_table", False):
                    flush_text()
                    table_number += 1
                    rows = [[_text(cell.text) for cell in row.cells] for row in shape.table.rows]
                    for record in _table_records(rows, size, table_number, title):
                        record["metadata"]["slide_number"] = slide_number
                        records.append(record)
                elif getattr(shape, "has_text_frame", False) and shape.text.strip():
                    texts.append(shape.text.strip())

        append_shapes(slide.shapes)
        flush_text()
    return records


def _split_excel_records(records, filename, size, overlap):
    result = []
    for record in records:
        chunks = split_records(record["document"], size, overlap, filename)
        for index, chunk in enumerate(chunks):
            item = dict(
                record,
                document=chunk["document"],
                metadata={**(record.get("metadata") or {}), **chunk["metadata"], "chunk_strategy": "table_row"},
            )
            if index and item.get("id"):
                item["id"] = f"{item['id']}-part-{index + 1}"
            result.append(item)
    return result

