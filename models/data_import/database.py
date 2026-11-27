"""Database connection, schema inspection and column mapping."""

import logging

from config import config
from models.data_import.parsing import DataImportError

logger = logging.getLogger(__name__)


class DataImportDatabaseMixin:
    def _client(self, database):
        return self.mysql_client

    @staticmethod
    def _error(client, prefix):
        error = getattr(client, "last_error", None)
        return f"{prefix}: {error}" if error else prefix

    @classmethod
    def quote_identifier(cls, value, database):
        quote = "`"
        escaped = []
        for part in str(value).split("."):
            part = part
            part = part.replace(quote, quote * 2)
            escaped.append(f"{quote}{part}{quote}")
        return ".".join(escaped)

    @staticmethod
    def _parts(table):
        return table.split(".")

    def _connection_status(self, database):
        client = self._client(database)
        if client.execute_query("SELECT 1") is None:
            raise RuntimeError(self._error(client, "MySQL 连接失败"))

    def _table_exists(self, database, table):
        client = self._client(database)
        parts = self._parts(table)
        schema = parts[0] if len(parts) == 2 else self.mysql_schema
        table_name = parts[-1]
        rows = client.execute_query(
            "SELECT 1 AS table_exists FROM information_schema.tables "
            "WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s LIMIT 1",
            (schema, table_name),
        )
        if rows is None:
            raise RuntimeError(self._error(client, f"检查 {database}.{table} 是否存在失败"))
        return bool(rows)

    def _columns(self, database, table):
        client = self._client(database)
        rows = client.execute_query(f"SHOW COLUMNS FROM {self.quote_identifier(table, database)}")
        if rows is None:
            raise RuntimeError(self._error(client, f"读取 MySQL 表 {table} 结构失败"))
        columns = [row.get("Field") for row in rows if row.get("Field")]
        keys = [row.get("Field") for row in rows if row.get("Field") and row.get("Key") == "PRI"]
        column_types = {
            row["Field"]: row.get("Type")
            for row in rows
            if row.get("Field")
        }
        return columns, keys, column_types


    def _target_info(self, database, table):
        exists = self._table_exists(database, table)
        if not exists:
            return {"exists": False, "columns": [], "keys": [], "column_types": {}}
        columns, keys, column_types = self._columns(database, table)
        if not columns:
            raise DataImportError(f"目标表 {table} 不存在或没有可写字段")
        return {"exists": True, "columns": columns, "keys": keys, "column_types": column_types}

    @staticmethod
    def _mapping(headers, target_columns):
        target_by_name = {str(column).casefold(): column for column in target_columns}
        mappings = [
            {"source": header, "target": target_by_name[header.casefold()]}
            for header in headers
            if header.casefold() in target_by_name
        ]
        mapped = {item["source"].casefold() for item in mappings}
        return mappings, [header for header in headers if header.casefold() not in mapped]

    @staticmethod
    def _target_kind(database, column_type):
        text = str(column_type or "").upper()
        if any(token in text for token in ("CHAR", "TEXT", "ENUM", "SET", "JSON")):
            return "string"
        if any(token in text for token in ("DECIMAL", "NUMERIC", "FLOAT", "DOUBLE", "REAL")):
            return "number"
        if any(token in text for token in ("DATE", "DATETIME", "TIMESTAMP", "TIME")):
            return "datetime"
        if "INT" in text:
            return "integer"
        return None


