"""解析管理台上传的文档，并切分后写入 ChromaDB。"""

import re
import uuid
from io import BytesIO
from pathlib import PurePath

from models.exceptions import InvalidRequestException
from models.document_import.limits import validate_upload, check_records, check_text_size
from models.ocr import OCR_IMAGE_EXTENSIONS, OCRUnavailableError, recognize_image
from models.document_import.chunking import (
    CHUNK_SIZE,
    CHUNK_OVERLAP,
    TEXT_EXTENSIONS,
    _text,
    fit_prepared_records_to_token_limit,
    split_records,
    split_text,
)
from models.document_import.formats import (
    _parse_csv,
    _parse_docx,
    _parse_excel,
    _excel_image_texts,
    _parse_pdf,
    _parse_pptx,
    _parse_text,
    _split_excel_records,
    _table_records,
)


EXCEL_EXTENSIONS = {".xlsx", ".xlsm"}
CHAT_EXCEL_EXTENSIONS = EXCEL_EXTENSIONS | {".xls"}
WORD_EXTENSIONS = {".docx"}
PDF_EXTENSIONS = {".pdf"}
PRESENTATION_EXTENSIONS = {".pptx"}
CHAT_TEXT_EXTENSIONS = TEXT_EXTENSIONS | {
    ".bash", ".c", ".cc", ".conf", ".cpp", ".h", ".hpp", ".htm", ".ini",
    ".sh", ".sql", ".toml", ".ts", ".tsx", ".vue", ".yaml", ".yml",
}


def parse_document(filename, data, size=CHUNK_SIZE, overlap=CHUNK_OVERLAP, ocr_scanned_pdf=False):
    try:
        validate_upload(filename, data)
        records, file_type = _parse_document(filename, data, size, overlap, ocr_scanned_pdf)
        return check_records(records), file_type
    except ValueError as exc:
        raise InvalidRequestException(str(exc)) from exc


def _parse_document(filename, data, size=CHUNK_SIZE, overlap=CHUNK_OVERLAP, ocr_scanned_pdf=False):
    suffix = PurePath(filename or "").suffix.lower()
    if suffix in EXCEL_EXTENSIONS:
        return _split_excel_records(_parse_excel(data), filename, size, overlap), "excel"
    if suffix in WORD_EXTENSIONS:
        return _parse_docx(data, size, overlap, filename), "word"
    if suffix in PDF_EXTENSIONS:
        return _parse_pdf(data, size, overlap, filename, ocr_scanned_pages=ocr_scanned_pdf), "pdf"
    if suffix in PRESENTATION_EXTENSIONS:
        return _parse_pptx(data, size, overlap, filename), "pptx"
    if suffix == ".csv":
        return _parse_csv(data, size, overlap, filename), "csv"
    if suffix in TEXT_EXTENSIONS:
        return _parse_text(data, size, overlap, filename), "text"
    raise InvalidRequestException("不支持的文件类型，仅支持 Markdown、Word(docx)、PPT(pptx)、Excel(xlsx/xlsm)、TXT、CSV、PDF 等")


def extract_chat_text(filename, data, *, bounded=False, ocr_images=True, records_out=None):
    """Extract text and optionally retain the parser records for knowledge indexing."""
    suffix = PurePath(filename or "").suffix.lower()
    if suffix in OCR_IMAGE_EXTENSIONS:
        if not ocr_images:
            return ""
        try:
            text = recognize_image(filename, data)["text"]
        except OCRUnavailableError as exc:
            raise InvalidRequestException(str(exc)) from exc
        if not text.strip():
            raise InvalidRequestException("图片没有可读取的文字")
        return text
    if suffix in WORD_EXTENSIONS:
        records = _parse_docx(data, filename=filename, ocr_images=ocr_images)
    elif suffix in PDF_EXTENSIONS:
        records = _parse_pdf(data, filename=filename, ocr_scanned_pages=ocr_images, ocr_images=ocr_images)
    elif suffix in PRESENTATION_EXTENSIONS:
        records = _parse_pptx(data, filename=filename, ocr_images=ocr_images)
    elif suffix in CHAT_EXCEL_EXTENSIONS:
        lines = []
        text_chars = 0
        if suffix == ".xls":
            try:
                import xlrd
            except ImportError as exc:
                raise InvalidRequestException("读取 XLS 需要安装 xlrd") from exc
            workbook = xlrd.open_workbook(file_contents=data, on_demand=True)
            try:
                for sheet in workbook.sheets():
                    rows = []
                    for row_index in range(sheet.nrows):
                        values = [str(cell.value).strip() if cell.value is not None else "" for cell in sheet.row(row_index)]
                        while values and not values[-1]:
                            values.pop()
                        if any(values):
                            line = " | ".join(values)
                            text_chars += len(line) + 1
                            if bounded:
                                check_text_size(text_chars)
                            rows.append(line)
                    if rows:
                        lines.append(f"工作表：{sheet.name}")
                        lines.extend(rows)
            finally:
                workbook.release_resources()
        else:
            try:
                from openpyxl import load_workbook
            except ImportError as exc:
                raise InvalidRequestException("读取 Excel 需要安装 openpyxl") from exc
            workbook = load_workbook(BytesIO(data), read_only=not ocr_images, data_only=True)
            try:
                for table_number, sheet in enumerate(workbook.worksheets, 1):
                    rows = []
                    table_rows = []
                    image_texts = _excel_image_texts(sheet) if ocr_images else {}
                    last_row = max([sheet.max_row, *(row for row, _ in image_texts)], default=sheet.max_row)
                    last_column = max([sheet.max_column, *(column for _, column in image_texts)], default=sheet.max_column)
                    sheet_rows = sheet.iter_rows(max_row=last_row, max_col=last_column, values_only=True)
                    for row_number, row in enumerate(sheet_rows, 1):
                        values = []
                        for column in range(1, last_column + 1):
                            value = row[column - 1]
                            parts = [str(value).strip() if value is not None else ""]
                            parts.extend(image_texts.get((row_number, column), []))
                            values.append("\n".join(part for part in parts if part))
                        while values and not values[-1]:
                            values.pop()
                        if records_out is not None:
                            table_rows.append(values)
                        if any(values):
                            line = " | ".join(values)
                            text_chars += len(line) + 1
                            if bounded:
                                check_text_size(text_chars)
                            rows.append(line)
                    if rows:
                        lines.append(f"工作表：{sheet.title}")
                        lines.extend(rows)
                    if table_rows and any(table_rows[0]) and len(table_rows) > 1:
                        width = max(map(len, table_rows))
                        table_rows[0].extend([""] * (width - len(table_rows[0])))
                        for record in _table_records(table_rows, CHUNK_SIZE, table_number, sheet.title):
                            record["metadata"]["sheet_name"] = sheet.title
                            records_out.append(record)
                    elif records_out is not None and rows:
                        records_out.extend(split_records("\n".join(rows), filename=filename))
            finally:
                workbook.close()
        text = "\n".join(lines)
        if not text.strip():
            raise InvalidRequestException("文件没有可读取的文字")
        return text
    elif suffix == ".csv" and records_out is not None:
        records = _parse_csv(data, filename=filename, ocr_images=ocr_images)
    elif suffix in CHAT_TEXT_EXTENSIONS:
        records = _parse_text(data, filename=filename, ocr_images=ocr_images)
    else:
        raise InvalidRequestException("暂不支持此文件格式；请上传 DOCX、PPTX、XLS、XLSX、XLSM、PDF、TXT、Markdown、CSV 或常见文本文件")
    text = "\n\n".join(record.get("document", "") for record in records).strip()
    if records_out is not None:
        records_out.extend(records)
    if not text:
        raise InvalidRequestException("文件没有可读取的文字")
    return text


def prepare_records(records, filename, file_type, collection_name):
    result = []
    for index, record in enumerate(records):
        target_collection = _text(record.get("collection_name")) or collection_name
        if not target_collection or not re.fullmatch(r"[A-Za-z0-9_]{1,90}", target_collection):
            raise InvalidRequestException("collection_name 只能包含字母、数字和下划线，长度不超过 90")
        metadata = dict(record.get("metadata") or {})
        document = _text(record.get("document"))
        context = [f"文档：{filename}"]
        if metadata.get("hierarchy_path"):
            context.append(f"章节：{metadata['hierarchy_path']}")
        if document:
            document = "\n".join(context) + "\n\n" + document
        result.append({
            "id": _text(record.get("id")) or f"upload-{uuid.uuid4().hex}",
            "collection_name": target_collection,
            "document": document,
            "metadata": {
                "source": filename,
                "source_file": filename,
                "source_type": file_type,
                "chunk_index": index,
                **metadata,
            },
        })
    return [record for record in result if record["document"]]
