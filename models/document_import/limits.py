"""Shared ingestion bounds; reject whole inputs instead of silently truncating."""

import csv
import io
import os
import re
import xml.etree.ElementTree as ET
from pathlib import PurePath
from zipfile import BadZipFile, ZipFile


class IngestionLimitError(ValueError):
    pass


OFFICE_EXTENSIONS = {'.xlsx', '.xlsm', '.docx', '.pptx'}
ARCHIVE_EXTENSIONS = {'.zip', '.rar', '.7z', '.tar', '.gz', '.gzip', '.tgz', '.bz2', '.tbz', '.tbz2', '.xz', '.txz', '.zst', '.cab'}
ARCHIVE_SIGNATURES = (b'PK\x03\x04', b'PK\x05\x06', b'PK\x07\x08', b'Rar!\x1a\x07', b'7z\xbc\xaf\x27\x1c', b'\x1f\x8b', b'BZh', b'\xfd7zXZ\x00', b'\x28\xb5\x2f\xfd', b'MSCF')


def is_archive_upload(filename, data):
    suffix = PurePath(filename or '').suffix.lower()
    return suffix in ARCHIVE_EXTENSIONS or (suffix not in OFFICE_EXTENSIONS and (
        data.startswith(ARCHIVE_SIGNATURES) or data[257:262] == b'ustar'))


def _limit(name, default):
    value = int(os.getenv('VECTOR_IMPORT_MAX_' + name, str(default)))
    if value <= 0:
        raise ValueError('向量导入限制必须为正整数：' + name)
    return value


def check_text(text):
    check_text_size(len(text))


def check_text_size(count):
    maximum = _limit('TEXT_CHARS', 1000000)
    if count > maximum:
        raise IngestionLimitError(f'提取文本超过 {maximum} 字符上限，请拆分或筛选文件后重试')


def check_chunk_count(count):
    maximum = _limit('CHUNKS', 1000)
    if count > maximum:
        raise IngestionLimitError(f'向量分块超过 {maximum} 块上限，请拆分或筛选文件后重试')


def check_records(records):
    check_chunk_count(len(records))
    check_text_size(sum(len(record['document']) for record in records))
    return records


def _extent(reference, maximum_rows):
    match = re.search(r'([A-Za-z]+)(\d+)$', reference)
    if not match:
        return 0, 0
    column = 0
    for char in match[1].upper():
        column = column * 26 + ord(char) - ord('A') + 1
    row = int(match[2])
    if row > maximum_rows + 1:
        raise IngestionLimitError(f'Excel 工作表范围超过 {maximum_rows} 行上限，请清理空白行或拆分文件')
    return column, row


def reject_legacy_word(filename):
    if PurePath(filename or '').suffix.lower() == '.doc':
        raise IngestionLimitError('暂不支持旧版 Word（.doc），请另存为 .docx 后重新上传')


def validate_upload(filename, data, allow_archive=False):
    """Run before storing/queueing, and again in workers for legacy queued files."""
    reject_legacy_word(filename)
    suffix = PurePath(filename or '').suffix.lower()
    maximum_bytes = _limit('FILE_BYTES', 50 * 1024 * 1024)
    if len(data) > maximum_bytes:
        raise IngestionLimitError(f'单文件超过 {maximum_bytes // (1024 * 1024)} MiB 上限')
    if is_archive_upload(filename, data):
        if allow_archive:
            return
        raise IngestionLimitError('压缩包不支持解析入库，请解压后上传需要的文档')
    maximum_rows = _limit('ROWS', 2000)
    if suffix == '.xls':
        try:
            import xlrd
        except ImportError as exc:
            raise ValueError('读取 XLS 需要安装 xlrd') from exc

        workbook = xlrd.open_workbook(file_contents=data, on_demand=True)
        try:
            if workbook.nsheets > _limit('SHEETS', 20):
                raise IngestionLimitError('Excel 工作表数量超过上限')
            rows = cells = 0
            for index in range(workbook.nsheets):
                sheet = workbook.sheet_by_index(index)
                rows += max(0, sheet.nrows - 1)
                cells += sheet.nrows * sheet.ncols
                if rows > maximum_rows:
                    raise IngestionLimitError(f'Excel 超过 {maximum_rows} 行上限，请拆分或筛选文件后重试')
                if cells > _limit('CELLS', 250000):
                    raise IngestionLimitError('Excel 单元格范围超过上限')
                workbook.unload_sheet(index)
        finally:
            workbook.release_resources()
    if suffix == '.csv':
        text = data.decode('utf-8-sig', errors='replace')
        check_text(text)
        rows = csv.reader(io.StringIO(text))
        next(rows, None)
        count = 0
        for row in rows:
            if any(cell.strip() for cell in row):
                count += 1
                if count > maximum_rows:
                    raise IngestionLimitError(f'表格超过 {maximum_rows} 行上限，请拆分或筛选文件后重试')
    if suffix not in OFFICE_EXTENSIONS:
        if suffix in {'.txt', '.md', '.markdown', '.json', '.log', '.xml', '.html'}:
            check_text(data.decode('utf-8-sig', errors='replace'))
        return
    try:
        with ZipFile(io.BytesIO(data)) as archive:
            entries = archive.infolist()
            if len(entries) > 2048 or sum(entry.file_size for entry in entries) > _limit('UNCOMPRESSED_BYTES', 64 * 1024 * 1024):
                raise IngestionLimitError('Office 文件解压体积或条目数超过上限，请拆分文件后重试')
            if suffix not in {'.xlsx', '.xlsm'}:
                return
            sheets = [entry for entry in entries if re.fullmatch(r'xl/worksheets/[^/]+\.xml', entry.filename)]
            if len(sheets) > _limit('SHEETS', 20):
                raise IngestionLimitError('Excel 工作表数量超过上限')
            total_rows = total_cells = text_chars = 0
            total_extent = 0
            maximum_cells = _limit('CELLS', 250000)
            for sheet in sheets:
                first_row = True
                max_column = max_row = 0
                with archive.open(sheet) as source:
                    for _, element in ET.iterparse(source, events=('end',)):
                        tag = element.tag.rsplit('}', 1)[-1]
                        if tag == 'dimension':
                            # The existing parser traverses this rectangle, even for sparse sheets.
                            max_column, max_row = _extent(element.get('ref', ''), maximum_rows)
                            if total_extent + max_column * max_row > maximum_cells:
                                raise IngestionLimitError('Excel 单元格范围超过上限，请清理空白列或拆分文件')
                        if tag != 'row':
                            continue
                        cells = [cell for cell in element if cell.tag.rsplit('}', 1)[-1] == 'c']
                        total_cells += len(cells)
                        if total_cells > maximum_cells:
                            raise IngestionLimitError('Excel 单元格数量超过上限')
                        # Also check actual coordinates; worksheet dimensions can be incorrect.
                        for cell in cells:
                            column, row = _extent(cell.get('r', ''), maximum_rows)
                            max_column, max_row = max(max_column, column), max(max_row, row)
                            if total_extent + max_column * max_row > maximum_cells:
                                raise IngestionLimitError('Excel 单元格范围超过上限')
                        values = [node.text or '' for cell in cells for node in cell.iter()
                                  if node.tag.rsplit('}', 1)[-1] in {'v', 't', 'f'}]
                        text_chars += sum(map(len, values))
                        if text_chars > _limit('TEXT_CHARS', 1000000):
                            raise IngestionLimitError('Excel 提取文本超过字符数上限')
                        if any(value.strip() for value in values):
                            if first_row:
                                first_row = False
                            else:
                                total_rows += 1
                            if total_rows > maximum_rows:
                                raise IngestionLimitError(f'Excel 超过 {maximum_rows} 行上限，请拆分或筛选文件后重试')
                        element.clear()
                total_extent += max_column * max_row
    except (BadZipFile, ET.ParseError) as exc:
        raise ValueError('Office 文件格式无效或已损坏') from exc
