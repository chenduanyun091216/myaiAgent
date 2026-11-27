"""Import CSV/Excel rows into an existing or newly created database table."""

from client.mysql_client import MySQLClient
from config import config
from models.data_import.database import DataImportDatabaseMixin
from models.data_import.pipeline import DataImportPipelineMixin
from models.data_import.parsing import (
    _analyze,
    _decode_csv,
    _display_value,
    _empty,
    _extension,
    _headers,
    _normalize_database,
    _normalize_where,
    _parse_rows,
    _read_bytes,
    _sql_type,
    _value_kind,
    normalize_table,
    DataImportError,
    _DATABASES,
    _IDENTIFIER_RE,
    _FORBIDDEN_WHERE_RE,
    _MUTATING_SQL_RE,
    _INT_RE,
    _NUMBER_RE,
    _DATE_RE,
    _SUPPORTED_EXTENSIONS,
)


class DataImportService(DataImportPipelineMixin, DataImportDatabaseMixin):
    """Preview and batch-import tabular files into MySQL."""

    def __init__(self, mysql_client=None, *, mysql_schema=None):
        self.mysql_client = mysql_client or MySQLClient()
        self.mysql_schema = mysql_schema if mysql_schema is not None else config.MYSQL_DATABASE

    # 文件读取/类型分析位于 parsing 模块；保留原类方法名供现有业务调用。
    _normalize_database = staticmethod(_normalize_database)
    normalize_table = staticmethod(normalize_table)
    _normalize_where = staticmethod(_normalize_where)
    _extension = staticmethod(_extension)
    _read_bytes = staticmethod(_read_bytes)
    _decode_csv = staticmethod(_decode_csv)
    _empty = staticmethod(_empty)
    _parse_rows = staticmethod(_parse_rows)
    _headers = staticmethod(_headers)
    _value_kind = staticmethod(_value_kind)
    _analyze = staticmethod(_analyze)
    _display_value = staticmethod(_display_value)
    _sql_type = staticmethod(_sql_type)
