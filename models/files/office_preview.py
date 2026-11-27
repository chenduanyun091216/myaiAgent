"""Bounded, read-only Office content; no macros, conversion or formula evaluation."""
from io import BytesIO
from itertools import islice
from pathlib import Path
from threading import BoundedSemaphore
from zipfile import ZipFile

from models.exceptions import InvalidRequestException
from models.files.preview_limits import MAX_PREVIEW_CHARS, UNSUPPORTED

MAX_BYTES = 20 * 1024 * 1024
MAX_ROWS, MAX_COLUMNS, MAX_SECTIONS, MAX_BLOCKS = 500, 100, 50, 1000
MAX_CELLS = 10000
_PREVIEW_SLOT = BoundedSemaphore(1)


class _PreviewLimitReached(Exception):
    pass


def office_preview(filename, data):
    # Per process: no unbounded queue of expensive document parsers.
    if not _PREVIEW_SLOT.acquire(blocking=False):
        raise InvalidRequestException('文件预览繁忙，请稍后重试或下载查看。')
    try:
        if isinstance(data, Path):
            if data.stat().st_size > MAX_BYTES:
                raise InvalidRequestException(UNSUPPORTED)
            with data.open('rb') as stream:
                data = stream.read(MAX_BYTES + 1)
        return _office_preview(filename, data)
    finally:
        _PREVIEW_SLOT.release()


def _office_preview(filename, data):
    suffix = Path(filename).suffix.lower()
    if len(data) > MAX_BYTES:
        raise InvalidRequestException(UNSUPPORTED)
    if suffix in {'.doc', '.ppt'}:
        raise InvalidRequestException('旧版 DOC/PPT 不支持文本预览，请下载后用 WPS 打开。')
    if suffix != '.xls':
        with ZipFile(BytesIO(data)) as archive:
            if sum(info.file_size for info in archive.infolist()) > 80 * 1024 * 1024:
                raise InvalidRequestException(UNSUPPORTED)
    lines = []
    truncated = False
    remaining_chars, remaining_cells = MAX_PREVIEW_CHARS, MAX_CELLS

    def emit(value):
        nonlocal remaining_chars, truncated
        prefix = '\n' if lines else ''
        value = prefix + value
        if len(value) > remaining_chars:
            lines.append(value[:remaining_chars])
            remaining_chars = 0
            truncated = True
            raise _PreviewLimitReached
        lines.append(value)
        remaining_chars -= len(value)

    def check_budget():
        nonlocal truncated
        if remaining_chars <= 0 or remaining_cells <= 0:
            truncated = True
            raise _PreviewLimitReached

    def text(value, limit):
        nonlocal truncated
        value = '' if value is None else str(value)
        if len(value) > limit:
            truncated = True
        return value[:limit]

    def table(rows):
        nonlocal truncated, remaining_cells
        for index, row in enumerate(islice(rows, MAX_ROWS + 1)):
            check_budget()
            if index == MAX_ROWS:
                truncated = True
                break
            cells = list(islice(row, MAX_COLUMNS + 1))
            if len(cells) > MAX_COLUMNS:
                truncated = True
            count = min(len(cells), MAX_COLUMNS, remaining_cells)
            emit(' | '.join(text(value, 4000) for value in cells[:count]))
            remaining_cells -= count
            if count < min(len(cells), MAX_COLUMNS):
                truncated = True
                raise _PreviewLimitReached

    try:
        _read_office(suffix, data, emit, text, table, check_budget)
    except _PreviewLimitReached:
        truncated = True
    return {'kind': 'text', 'language': 'plaintext', 'text': ''.join(lines).strip(),
            'truncated': truncated,
            'notice': '仅提供简单文本预览；详细内容请下载后用 WPS 打开。公式仅显示文件中已保存的结果。'}


def _read_office(suffix, data, emit, text, table, check_budget):
    if suffix == '.docx':
        from docx import Document
        emit('正文')
        for index, block in enumerate(Document(BytesIO(data)).iter_inner_content()):
            check_budget()
            if index == MAX_BLOCKS:
                raise _PreviewLimitReached
            if hasattr(block, 'rows'):
                table((cell.text for cell in row.cells) for row in block.rows)
            elif block.text.strip():
                emit(text(block.text, 20000))
    elif suffix in {'.xlsx', '.xlsm', '.xls'}:
        if suffix == '.xls':
            import xlrd
            workbook = xlrd.open_workbook(file_contents=data, on_demand=True)
            try:
                for index in range(min(workbook.nsheets, MAX_SECTIONS)):
                    check_budget()
                    sheet = workbook.sheet_by_index(index)
                    emit(text(sheet.name, 1000))
                    table(sheet.row_values(row, end_colx=min(sheet.ncols, MAX_COLUMNS + 1)) for row in range(sheet.nrows))
                if workbook.nsheets > MAX_SECTIONS:
                    raise _PreviewLimitReached
            finally:
                workbook.release_resources()
        else:
            from openpyxl import load_workbook
            workbook = load_workbook(BytesIO(data), read_only=True, data_only=True)
            try:
                for sheet in workbook.worksheets[:MAX_SECTIONS]:
                    check_budget()
                    emit(text(sheet.title, 1000))
                    table(sheet.iter_rows(max_col=min(sheet.max_column or MAX_COLUMNS + 1, MAX_COLUMNS + 1), values_only=True))
                if len(workbook.worksheets) > MAX_SECTIONS:
                    raise _PreviewLimitReached
            finally:
                workbook.close()
    elif suffix == '.pptx':
        from pptx import Presentation
        presentation = Presentation(BytesIO(data))
        for index, slide in enumerate(presentation.slides):
            check_budget()
            if index == MAX_SECTIONS:
                raise _PreviewLimitReached
            emit(f'第 {index + 1} 页')
            for shape_index, shape in enumerate(sorted(slide.shapes, key=lambda item: (item.top, item.left))):
                check_budget()
                if shape_index == MAX_BLOCKS:
                    raise _PreviewLimitReached
                if shape.has_table:
                    table((cell.text for cell in row.cells) for row in shape.table.rows)
                elif shape.has_text_frame and shape.text.strip():
                    emit(text(shape.text, 20000))
    else:
        raise InvalidRequestException(UNSUPPORTED)
