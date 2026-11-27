"""Validate historical tables and prediction inputs against a saved contract."""
import csv
import math
from datetime import datetime
from zipfile import BadZipFile, ZipFile
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

import numpy as np
from openpyxl import load_workbook
from openpyxl.utils.exceptions import InvalidFileException
from xml.etree.ElementTree import ParseError

from models.data_import.parsing import _headers

MAX_ROWS = 200_000
MAX_CELLS = 10_000_000
MAX_COLUMNS = 256
MAX_FEATURES = 128
PERIOD_SECONDS = {"15min": 900, "hour": 3600, "day": 86400, "month": None}


class ScenarioLimit(ValueError):
    pass


def number(value, kind="number"):
    if isinstance(value, bool) or not isinstance(value, (str, int, float)):
        raise ValueError("请输入有效数值")
    try:
        result = float(value)
    except (ValueError, OverflowError):
        raise ValueError("请输入有效数值") from None
    if not math.isfinite(result):
        raise ValueError("数值必须有限")
    if kind == "binary" and result not in (0, 1):
        raise ValueError("仅接受 0 或 1")
    return result or 0.0


def contract(raw, headers=None):
    if not isinstance(raw, dict):
        raise ValueError("请选择训练字段和时间口径")
    schema = {}
    for key, limit, required in (
        ("scope", 500, False), ("target_column", 255, True), ("target_unit", 40, True),
        ("timezone", 80, True), ("frequency", 10, True), ("order_mode", 16, True),
        ("time_column", 255, False),
    ):
        value = raw.get(key, "")
        if not isinstance(value, str) or len(value.strip()) > limit or required and not value.strip():
            raise ValueError(f"字段 {key} 无效")
        schema[key] = value.strip()
    if schema["frequency"] not in PERIOD_SECONDS or schema["order_mode"] not in {"file_order", "target_time"}:
        raise ValueError("时间粒度或顺序口径无效")
    try:
        ZoneInfo(schema["timezone"])
    except (ZoneInfoNotFoundError, ValueError):
        raise ValueError("时区无效，请使用 Asia/Shanghai 等时区名") from None
    for key, minimum in (("lead_steps", 1), ("label_delay_steps", 0)):
        value = raw.get(key, 0 if minimum == 0 else None)
        if type(value) is not int or not minimum <= value <= MAX_ROWS:
            raise ValueError(f"字段 {key} 必须为有效期数")
        schema[key] = value
    if schema["order_mode"] == "file_order":
        schema["time_column"] = ""
    elif not schema["time_column"]:
        raise ValueError("请选择目标时间列")
    features = raw.get("features")
    if not isinstance(features, list) or not 1 <= len(features) <= MAX_FEATURES:
        raise ValueError(f"请选择 1 至 {MAX_FEATURES} 个指标")
    schema["features"] = []
    for item in features:
        if not isinstance(item, dict):
            raise ValueError("指标配置无效")
        name, unit, kind = item.get("name"), item.get("unit", ""), item.get("type", "number")
        if (not isinstance(name, str) or not name or name != name.strip() or len(name) > 255
                or not isinstance(unit, str) or len(unit) > 40 or kind not in ("number", "binary")):
            raise ValueError("指标名称、单位或类型无效")
        schema["features"].append(dict(name=name, unit=unit.strip(), type=kind))
    selected = [schema["target_column"], *(item["name"] for item in schema["features"])]
    if schema["time_column"]:
        selected.append(schema["time_column"])
    if len(set(selected)) != len(selected) or (headers is not None and not set(selected) <= set(headers)):
        raise ValueError("目标、时间和指标列必须存在且互不重复")
    return schema


def unique_fields(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"JSON 含有重复字段「{key[:80]}」")
        result[key] = value
    return result


def timestamp(value, schema):
    if schema["frequency"] == "month" and isinstance(value, str) and len(value.strip()) == 7:
        value = value.strip() + "-01"
    try:
        stamp = datetime.fromisoformat(str(value).strip())
        if stamp.tzinfo:
            stamp = stamp.astimezone(ZoneInfo(schema["timezone"])).replace(tzinfo=None)
    except (ValueError, OverflowError, TypeError):
        raise ValueError("时间须为 ISO 日期或日期时间") from None
    frequency = schema["frequency"]
    if (stamp.second or stamp.microsecond or (frequency != "15min" and stamp.minute)
            or (frequency == "15min" and stamp.minute % 15)
            or (frequency in ("day", "month") and stamp.hour)
            or (frequency == "month" and stamp.day != 1)):
        raise ValueError("时间必须对齐目标时段起点")
    return stamp.isoformat(timespec="seconds")


def period(stamp, frequency):
    if frequency == "month":
        return stamp.year * 12 + stamp.month
    return (stamp - datetime(1970, 1, 1)).days * (86400 // PERIOD_SECONDS[frequency]) + (
        stamp.hour * 3600 + stamp.minute * 60
    ) // PERIOD_SECONDS[frequency]


def _csv_rows(path):
    for encoding in ("utf-8-sig", "gb18030"):
        try:
            with path.open(encoding=encoding, newline="") as stream:
                for _ in iter(lambda: stream.read(65536), ""):
                    pass
        except UnicodeError:
            continue
        with path.open(encoding=encoding, newline="") as stream:
            yield from csv.reader(stream, strict=True)
        return
    raise ValueError("CSV 文件编码无法识别，请使用 UTF-8 或 GB18030")


def _xlsx_rows(path):
    with ZipFile(path) as archive:
        if sum(entry.file_size for entry in archive.infolist()) > 256 * 1024**2:
            raise ScenarioLimit("Excel 解压后超过 256 MiB")
    with path.open("rb") as stream:
        book = load_workbook(stream, read_only=True, data_only=True, keep_links=False)
        try:
            if not book.worksheets:
                raise ValueError("Excel 文件没有工作表")
            sheet = book.worksheets[0]
            yield sheet.title
            if (sheet.max_column or 0) > MAX_COLUMNS or (sheet.max_row or 0) > MAX_ROWS + 1:
                raise ScenarioLimit("Excel 行数或列数超过限制")
            # Some exporters write inaccurate dimensions. Apply our own streaming bounds.
            sheet.reset_dimensions()
            yield from sheet.iter_rows(max_col=MAX_COLUMNS + 1, values_only=True)
        finally:
            book.close()


def rows(path, extension):
    if extension not in {".csv", ".xlsx"}:
        raise ValueError("仅支持 CSV 或 XLSX")
    source = _csv_rows(path) if extension == ".csv" else _xlsx_rows(path)
    try:
        sheet = next(source, "") if extension == ".xlsx" else ""
        header = list(next(source, ()))
        if extension == ".xlsx":
            while header and header[-1] is None:
                header.pop()
        if len(header) > MAX_COLUMNS:
            raise ScenarioLimit("文件最多支持 256 列")
        headers = _headers(header)
        if any(len(name) > 255 for name in headers):
            raise ValueError("列名最多 255 字符")
        yield sheet, headers
        for index, raw in enumerate(source, 2):
            if index > MAX_ROWS + 1 or (index - 1) * len(headers) > MAX_CELLS:
                raise ScenarioLimit("文件行数或单元格数超过限制")
            values = list(raw)
            if extension == ".xlsx":
                if any(value is not None for value in values[len(headers):]):
                    raise ValueError(f"第 {index} 行存在表头之外的数据")
                values = (values + [None] * len(headers))[:len(headers)]
            if not any(value is not None and str(value).strip() for value in values):
                continue
            if len(values) != len(headers):
                raise ValueError(f"第 {index} 行列数与表头不一致")
            yield index, values
    except (BadZipFile, InvalidFileException, ParseError, csv.Error, KeyError, UnicodeError, IndexError):
        raise ValueError("文件格式无效或内容损坏") from None
    finally:
        source.close()


def inspect_table(path, extension):
    with_rows = rows(path, extension)
    try:
        sheet, headers = next(with_rows)
        preview, count = [], 0
        numeric = [True] * len(headers)
        present = [False] * len(headers)
        for _, values in with_rows:
            count += 1
            if len(preview) < 5:
                preview.append([str(value)[:200] if value is not None else None for value in values])
            for index, value in enumerate(values):
                if value is None or not str(value).strip():
                    continue
                present[index] = True
                if numeric[index]:
                    try:
                        number(value)
                    except ValueError:
                        numeric[index] = False
        if not count:
            raise ValueError("文件没有可训练的样本")
        return dict(sheet_name=sheet, headers=headers, preview=preview, row_count=count,
                    columns=[dict(name=name, numeric=numeric[i] and present[i]) for i, name in enumerate(headers)])
    finally:
        with_rows.close()


def load_training(path, extension, schema, row_count, feedback=()):
    reader = rows(path, extension)
    try:
        _, headers = next(reader)
        features = schema["features"]
        indexes = [(headers.index(field["name"]), field["type"]) for field in features]
        target_index = headers.index(schema["target_column"])
        time_index = headers.index(schema["time_column"]) if schema["time_column"] else None
        if (row_count + len(feedback)) * len(features) > MAX_CELLS:
            raise ScenarioLimit("训练样本含回填后超过单元格限制")
        inputs = np.empty((row_count + len(feedback), len(features)), dtype=np.float64)
        labels = np.empty(len(inputs), dtype=np.float64)
        times, seen = [], {}

        def add(stamp, vector, actual):
            if time_index is not None and stamp in seen:
                previous = seen[stamp]
                if not np.array_equal(inputs[previous], vector) or labels[previous] != actual:
                    raise ValueError(f"目标时段 {stamp} 有冲突样本，请检查源表和回填")
                return
            seen[stamp] = len(times)
            inputs[len(times)] = vector
            labels[len(times)] = actual
            times.append(stamp)

        def cell(values, index, convert):
            try:
                return convert(values[index])
            except ValueError as exc:
                raise ValueError(f"第 {row_no} 行「{headers[index]}」{exc}") from None

        for row_no, values in reader:
            stamp = row_no if time_index is None else cell(values, time_index, lambda v: timestamp(v, schema))
            vector = [cell(values, index, lambda v: number(v, kind)) for index, kind in indexes]
            add(stamp, vector, cell(values, target_index, number))
        for stamp, vector, actual in feedback:
            add(stamp, [vector[field["name"]] for field in features], actual)
        if time_index is None:
            return inputs[:len(times)], labels[:len(times)], times
        order = sorted(range(len(times)), key=times.__getitem__)
        return inputs[order], labels[order], [times[i] for i in order]
    finally:
        reader.close()
