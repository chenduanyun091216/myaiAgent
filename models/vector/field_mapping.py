"""向量文档同步的字段映射、标识符与输入校验。"""

import re

from models.exceptions import InvalidRequestException

_SAFE_NAME_RE = re.compile(r'^[A-Za-z0-9_]+$')

def build_source_sql(data):
    query_sql = str(data.get('query_sql', '')).strip()
    source_table = str(data.get('source_table', '')).strip()
    if query_sql and source_table:
        raise InvalidRequestException("source_table 和 query_sql 只能二选一")
    if query_sql:
        return _select_sql(query_sql)
    if source_table:
        table = safe_name(source_table, 'source_table')
        return f"SELECT * FROM `{table}`"
    raise InvalidRequestException("缺少 source_table 或 query_sql")

def _select_sql(sql):
    normalized = sql.lstrip().lower()
    if not normalized.startswith('select '):
        raise InvalidRequestException("query_sql 只允许 SELECT 查询")
    if ';' in sql:
        raise InvalidRequestException("query_sql 不能包含分号")
    return sql

def metadata_fields(fields):
    if isinstance(fields, list):
        return {safe_name(str(field), 'metadata_fields'): safe_name(str(field), 'metadata_fields') for field in fields}
    if isinstance(fields, dict):
        return {
            safe_name(str(key), 'metadata_fields'): safe_name(str(value), 'metadata_fields')
            for key, value in fields.items()
        }
    raise InvalidRequestException("metadata_fields 必须是列表或对象")

def document_fields(fields):
    if isinstance(fields, dict):
        result = _document_field_map(fields)
        if not result:
            raise InvalidRequestException("document_fields 不能为空")
        return result
    if not isinstance(fields, list) or not fields:
        raise InvalidRequestException("document_fields 必须是非空列表或对象")

    result = []
    for item in fields:
        if isinstance(item, dict):
            result.extend(_document_field_map(item))
        else:
            field = safe_name(str(item), 'document_fields')
            result.append((field, field))
    if not result:
        raise InvalidRequestException("document_fields 不能为空")
    return result

def _document_field_map(fields):
    result = []
    for field, label in fields.items():
        field = safe_name(str(field), 'document_fields')
        label = str(label).strip()
        if not label:
            raise InvalidRequestException("document_fields 标签不能为空")
        result.append((field, label))
    return result

def field_list(fields, name):
    if not isinstance(fields, list) or not fields:
        raise InvalidRequestException(f"{name} 必须是非空列表")
    return [safe_name(str(field), name) for field in fields]

def required_name(data, key):
    value = str(data.get(key, '')).strip()
    if not value:
        raise InvalidRequestException(f"缺少 {key}")
    return safe_name(value, key)

def optional_name(data, key):
    value = str(data.get(key, '')).strip()
    if not value:
        return None
    return safe_name(value, key)

def safe_name(value, name):
    if not _SAFE_NAME_RE.fullmatch(value):
        raise InvalidRequestException(f"{name} 只能包含字母、数字、下划线")
    return value

def validate_row_fields(row, fields):
    missing = [field for field in fields if field not in row]
    if missing:
        raise InvalidRequestException(f"源数据缺少字段: {', '.join(missing)}")

def required_value(row, field, name):
    value = row.get(field)
    value = '' if value is None else str(value).strip()
    if not value:
        raise InvalidRequestException(f"{name} 不能为空: field={field}")
    return value

def validate_target_value(value, name):
    if len(value) > 90:
        raise InvalidRequestException(f"{name} 长度不能超过 90")


def build_document(row, fields):
    if len(fields) == 1:
        value = row.get(fields[0][0])
        return '' if value is None else str(value).strip()
    lines = []
    for field, label in fields:
        value = row.get(field)
        if value is not None and str(value).strip():
            lines.append(f"{label}: {str(value).strip()}")
    return "\n".join(lines)
