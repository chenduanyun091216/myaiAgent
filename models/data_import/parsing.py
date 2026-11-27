"""CSV/Excel 导入的读取、类型分析与字段映射。"""

import csv
import io
import os
import re
from datetime import date, datetime, time as datetime_time
from decimal import Decimal

from config import config

_DATABASES = {"mysql"}
_IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]{0,63}$")
_FORBIDDEN_WHERE_RE = re.compile(r";|--|#|/\*|\*/|\x00")
_MUTATING_SQL_RE = re.compile(
    r"\b(?:insert|update|delete|drop|alter|create|truncate|replace|grant|revoke|call|load|merge)\b",
    re.IGNORECASE,
)
_INT_RE = re.compile(r"^[+-]?\d+$")
_NUMBER_RE = re.compile(r"^[+-]?(?:\d+\.\d+|\d+\.?\d*)$")
_DATE_RE = re.compile(r"^\d{4}-\d{1,2}-\d{1,2}(?:[ T]\d{1,2}:\d{2}(?::\d{2}(?:\.\d+)?)?)?$")
_SUPPORTED_EXTENSIONS = {".csv", ".xls", ".xlsx"}


class DataImportError(ValueError):
    """Input file, table structure, or import rule is invalid."""


def _normalize_database(value):
    value = str(value or "").strip().lower()
    if value not in _DATABASES:
        raise DataImportError("目标数据库只能选择 mysql")
    return value

def normalize_table(value):
    value = str(value or "").strip()
    parts = value.split(".")
    if len(parts) not in (1, 2) or not all(_IDENTIFIER_RE.fullmatch(part) for part in parts):
        raise DataImportError(
            "目标表名必须以字母或下划线开头，只能包含字母、数字、下划线，可选模式名.表名"
        )
    return ".".join(parts)

def _normalize_where(value):
    value = str(value or "").strip()
    if value.lower().startswith("where "):
        value = value[6:].strip()
    if value and (_FORBIDDEN_WHERE_RE.search(value) or _MUTATING_SQL_RE.search(value)):
        raise DataImportError("删除条件必须是安全的 SQL 条件，不能包含多语句、注释或修改语句")
    return value or None
def _extension(filename):
    extension = os.path.splitext(str(filename or ""))[1].lower()
    if extension not in _SUPPORTED_EXTENSIONS:
        raise DataImportError("只支持 xls、xlsx、csv 文件")
    return extension

def _read_bytes(file_obj):
    file_obj.seek(0)
    chunks = []
    total = 0
    limit = max(1, int(config.DATA_IMPORT_MAX_FILE_BYTES))
    while True:
        chunk = file_obj.read(1024 * 1024)
        if not chunk:
            break
        total += len(chunk)
        if total > limit:
            raise DataImportError(f"文件不能超过 {limit // (1024 * 1024)}MB")
        chunks.append(chunk)
    if not total:
        raise DataImportError("上传文件不能为空")
    return b"".join(chunks)

def _decode_csv(data):
    for encoding in ("utf-8-sig", "utf-8", "gb18030"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    raise DataImportError("CSV 文件编码无法识别，请使用 UTF-8 或 GB18030")

def _empty(value):
    return value is None or (isinstance(value, str) and not value.strip())

def _parse_rows(data, filename):
    extension = _extension(filename)
    if extension == ".csv":
        reader = csv.reader(io.StringIO(_decode_csv(data)))
        for row in reader:
            yield tuple(None if _empty(value) else value for value in row)
        return
    if extension == ".xlsx":
        try:
            from openpyxl import load_workbook
        except ImportError as exc:
            raise DataImportError("导入 xlsx 需要安装 openpyxl") from exc
        workbook = load_workbook(io.BytesIO(data), read_only=True, data_only=True)
        try:
            if not workbook.worksheets:
                raise DataImportError("Excel 文件没有工作表")
            for row in workbook.worksheets[0].iter_rows(values_only=True):
                yield tuple(None if _empty(value) else value for value in row)
        finally:
            workbook.close()
        return
    try:
        import xlrd
    except ImportError as exc:
        raise DataImportError("导入 xls 需要安装 xlrd") from exc
    workbook = None
    try:
        workbook = xlrd.open_workbook(file_contents=data, on_demand=True)
        if not workbook.sheets():
            raise DataImportError("Excel 文件没有工作表")
        sheet = workbook.sheet_by_index(0)
        for row_index in range(sheet.nrows):
            values = []
            for cell in sheet.row(row_index):
                if cell.ctype == xlrd.XL_CELL_DATE:
                    value = xlrd.xldate_as_datetime(cell.value, workbook.datemode)
                elif cell.ctype == xlrd.XL_CELL_BOOLEAN:
                    value = bool(cell.value)
                elif cell.ctype == xlrd.XL_CELL_EMPTY:
                    value = None
                else:
                    value = cell.value
                values.append(None if _empty(value) else value)
            yield tuple(values)
    finally:
        if workbook is not None:
            workbook.release_resources()

def _headers(first_row):
    if not first_row:
        raise DataImportError("文件没有表头")
    headers = []
    seen = set()
    for value in first_row:
        name = str(value or "").strip()
        key = name.casefold()
        if not name:
            raise DataImportError("表头不能有空列名")
        if key in seen:
            raise DataImportError(f"表头存在重复列：{name}")
        seen.add(key)
        headers.append(name)
    return headers

def _value_kind(value):
    if isinstance(value, bool):
        return "boolean"
    if isinstance(value, datetime):
        return "datetime"
    if isinstance(value, (date, datetime_time)):
        return "date"
    if isinstance(value, int) and not isinstance(value, bool):
        return "integer"
    if isinstance(value, (float, Decimal)):
        return "number"
    if isinstance(value, str):
        text = value.strip()
        if text.lower() in {"true", "false"}:
            return "boolean"
        if _INT_RE.fullmatch(text):
            return "integer"
        if _NUMBER_RE.fullmatch(text):
            return "number"
        if _DATE_RE.fullmatch(text):
            return "datetime" if ("T" in text or " " in text) else "date"
    return "string"

def _analyze(data, filename):
    rows = _parse_rows(data, filename)
    try:
        headers = _headers(next(rows))
    except StopIteration as exc:
        raise DataImportError("文件没有可导入数据") from exc
    kinds = [[] for _ in headers]
    max_lengths = [0 for _ in headers]
    preview = []
    total_rows = 0
    for raw_row in rows:
        if all(_empty(value) for value in raw_row):
            continue
        values = tuple(raw_row[index] if index < len(raw_row) else None for index in range(len(headers)))
        total_rows += 1
        if len(preview) < 10:
            preview.append({header: _display_value(value) for header, value in zip(headers, values)})
        for index, value in enumerate(values):
            if _empty(value):
                continue
            kinds[index].append(_value_kind(value))
            max_lengths[index] = max(max_lengths[index], len(str(value)))
    if not total_rows:
        raise DataImportError("文件只有表头，没有可导入数据")
    column_info = []
    for index, header in enumerate(headers):
        present = set(kinds[index])
        if not present:
            kind = "string"
        elif present <= {"boolean"}:
            kind = "boolean"
        elif present <= {"integer"}:
            kind = "integer"
        elif present <= {"integer", "number"}:
            kind = "number"
        elif present <= {"date"}:
            kind = "date"
        elif present <= {"date", "datetime"}:
            kind = "datetime"
        else:
            kind = "string"
        column_info.append({"name": header, "kind": kind, "length": max_lengths[index]})
    return {
        "headers": headers,
        "columns": column_info,
        "preview": preview,
        "total_rows": total_rows,
    }

def _display_value(value):
    if isinstance(value, (datetime, date, datetime_time)):
        return value.isoformat(sep=" ") if isinstance(value, datetime) else value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    return value

def _sql_type(kind, database):
    return {
        "boolean": "TINYINT(1)",
        "integer": "BIGINT",
        "number": "DECIMAL(20,6)",
        "date": "DATE",
        "datetime": "DATETIME",
        "string": "VARCHAR(255)",
    }[kind]
