"""Preview and batch-write pipeline for tabular imports."""

import os
from datetime import date, datetime, time as datetime_time
from decimal import Decimal

from config import config
from models.data_import.parsing import (
    DataImportError, _DATE_RE, _INT_RE, _NUMBER_RE,
)


class DataImportPipelineMixin:
    def preview_file(self, file_obj, filename, target_db, target_table):
        target_db = self._normalize_database(target_db)
        target_table = self.normalize_table(target_table)
        data = self._read_bytes(file_obj)
        analysis = self._analyze(data, filename)
        self._connection_status(target_db)
        target = self._target_info(target_db, target_table)
        mappings, unmapped = self._mapping(analysis["headers"], target["columns"] or analysis["headers"])
        missing_keys = [
            key for key in target["keys"]
            if str(key).casefold() not in {item["target"].casefold() for item in mappings}
        ]
        return {
            "success": True,
            "filename": filename,
            "file_type": os.path.splitext(filename)[1].lower().lstrip("."),
            "target_db": target_db,
            "target_table": target_table,
            "target_exists": target["exists"],
            "target_columns": target["columns"],
            "target_keys": target["keys"],
            "columns": [
                {**column, "mysql_type": self._sql_type(column["kind"], "mysql")}
                for column in analysis["columns"]
            ],
            "preview": analysis["preview"],
            "total_rows": analysis["total_rows"],
            "mappings": mappings,
            "unmapped_columns": unmapped,
            "missing_primary_keys": missing_keys,
        }

    def _create_table(self, database, table, columns):
        definitions = ", ".join(
            f"{self.quote_identifier(column['name'], database)} {self._sql_type(column['kind'], database)}"
            for column in columns
        )
        sql = f"CREATE TABLE {self.quote_identifier(table, database)} ({definitions})"
        client = self._client(database)
        affected = client.execute_update(sql)
        if client.last_error:
            raise RuntimeError(self._error(client, f"新建目标表 {table} 失败"))
        return affected

    def _delete_target(self, database, table, delete_where):
        sql = f"DELETE FROM {self.quote_identifier(table, database)}"
        if delete_where:
            sql += f" WHERE {delete_where}"
        client = self._client(database)
        affected = client.execute_update(sql)
        if client.last_error:
            raise RuntimeError(self._error(client, f"删除目标表 {table} 数据失败"))
        return max(0, int(affected or 0))

    def _write_sql(self, database, table, columns, key_columns):
        quoted_columns = ", ".join(self.quote_identifier(column, database) for column in columns)
        placeholders = ", ".join(["%s"] * len(columns))
        sql = f"INSERT INTO {self.quote_identifier(table, database)} ({quoted_columns}) VALUES ({placeholders})"
        if key_columns:
            non_keys = [column for column in columns if column.casefold() not in {key.casefold() for key in key_columns}]
            assignments = non_keys or key_columns[:1]
            sql += " ON DUPLICATE KEY UPDATE " + ", ".join(
                f"{self.quote_identifier(column, database)} = VALUES({self.quote_identifier(column, database)})"
                for column in assignments
            )
        return sql

    def _write_batch(self, database, sql, rows):
        client = self._client(database)
        if not rows:
            return 0, 0, None
        try:
            client.execute_many(sql, rows)
            if not client.last_error:
                return len(rows), 0, None
        except Exception as exc:
            client.last_error = exc
        message = self._error(client, "批量写入失败")
        written = failed = 0
        for row in rows:
            client.execute_many(sql, [row])
            if client.last_error:
                failed += 1
            else:
                written += 1
        return written, failed, message

    @staticmethod
    def _parse_datetime(value):
        text = str(value).strip()
        try:
            return datetime.fromisoformat(text.replace("Z", "+00:00"))
        except ValueError:
            try:
                return date.fromisoformat(text)
            except ValueError:
                return value

    @classmethod
    def _coerce_value(cls, value, source_kind, target_kind=None):
        if cls._empty(value):
            return None
        kind = target_kind or source_kind
        if kind == "string":
            if isinstance(value, bool):
                return "1" if value else "0"
            if isinstance(value, (datetime, date, datetime_time)):
                return cls._display_value(value)
            return str(value)
        if kind == "boolean":
            if isinstance(value, bool):
                return int(value)
            text = str(value).strip().lower()
            if text in {"true", "yes", "y", "是"}:
                return 1
            if text in {"false", "no", "n", "否"}:
                return 0
        if isinstance(value, str):
            text = value.strip()
            if kind == "integer" and _INT_RE.fullmatch(text):
                return int(text)
            if kind == "number" and _NUMBER_RE.fullmatch(text):
                return Decimal(text)
            if kind in {"date", "datetime"} and _DATE_RE.fullmatch(text):
                return cls._parse_datetime(text)
        if kind == "integer" and isinstance(value, Decimal) and value == value.to_integral_value():
            return int(value)
        return value

    def import_file(
        self,
        file_obj,
        filename,
        target_db,
        target_table,
        delete_before_write=False,
        delete_where=None,
        create_table=False,
    ):
        target_db = self._normalize_database(target_db)
        target_table = self.normalize_table(target_table)
        delete_before_write = str(delete_before_write).strip().lower() in {"1", "true", "yes", "on"} if isinstance(delete_before_write, str) else bool(delete_before_write)
        delete_where = self._normalize_where(delete_where)
        if delete_where and not delete_before_write:
            raise DataImportError("填写删除条件前，请先启用导入前删除")
        data = self._read_bytes(file_obj)
        yield {"type": "progress", "stage": "analyzing", "message": "正在解析文件…", "processed": 0, "success_count": 0, "failed_count": 0}
        analysis = self._analyze(data, filename)
        self._connection_status(target_db)
        target = self._target_info(target_db, target_table)
        if not target["exists"] and not create_table:
            raise DataImportError("目标表不存在，请勾选“新建目标表”后再导入")
        if not target["exists"]:
            yield {"type": "progress", "stage": "creating", "message": "正在新建目标表…", "total": analysis["total_rows"], "processed": 0, "success_count": 0, "failed_count": 0}
            self._create_table(target_db, target_table, analysis["columns"])
            target = {
                "exists": True,
                "columns": analysis["headers"],
                "keys": [],
                "column_types": {column["name"]: column["kind"] for column in analysis["columns"]},
            }
        mappings, _ = self._mapping(analysis["headers"], target["columns"])
        if not mappings:
            raise DataImportError("文件表头与目标表没有同名字段，无法导入")
        missing_keys = [
            key for key in target["keys"]
            if str(key).casefold() not in {item["target"].casefold() for item in mappings}
        ]
        if missing_keys:
            raise DataImportError(f"目标表主键缺少文件中的同名字段：{', '.join(missing_keys)}")
        source_indexes = {header.casefold(): index for index, header in enumerate(analysis["headers"])}
        mapped_columns = [item["target"] for item in mappings]
        mapped_kinds = [analysis["columns"][source_indexes[item["source"].casefold()]]["kind"] for item in mappings]
        target_types = {
            str(column).casefold(): value
            for column, value in target["column_types"].items()
        }
        target_kinds = [
            self._target_kind(
                target_db,
                target_types.get(item["target"].casefold()),
            ) or source_kind
            for item, source_kind in zip(mappings, mapped_kinds)
        ]
        key_columns = [key for key in target["keys"] if key.casefold() in {column.casefold() for column in mapped_columns}]
        sql = self._write_sql(target_db, target_table, mapped_columns, key_columns)
        deleted_rows = 0
        if delete_before_write:
            yield {"type": "progress", "stage": "deleting", "message": "正在删除目标表数据…", "total": analysis["total_rows"], "processed": 0, "success_count": 0, "failed_count": 0}
            deleted_rows = self._delete_target(target_db, target_table, delete_where)
        batch_size = max(1, int(config.DATA_IMPORT_BATCH_SIZE))
        processed = success_count = failed_count = 0
        errors = []
        rows = self._parse_rows(data, filename)
        next(rows)
        batch = []
        for raw_row in rows:
            if all(self._empty(value) for value in raw_row):
                continue
            values = tuple(raw_row[index] if index < len(raw_row) else None for index in range(len(analysis["headers"])))
            batch.append(tuple(
                self._coerce_value(
                    values[source_indexes[item["source"].casefold()]],
                    source_kind,
                    target_kind,
                )
                for item, source_kind, target_kind in zip(mappings, mapped_kinds, target_kinds)
            ))
            processed += 1
            if len(batch) < batch_size:
                continue
            written, failed, error = self._write_batch(target_db, sql, batch)
            success_count += written
            failed_count += failed
            if error and len(errors) < 3:
                errors.append(error)
            batch = []
            yield {"type": "progress", "stage": "writing", "message": "正在分批写入…", "total": analysis["total_rows"], "processed": processed, "success_count": success_count, "failed_count": failed_count}
        if batch:
            written, failed, error = self._write_batch(target_db, sql, batch)
            success_count += written
            failed_count += failed
            if error and len(errors) < 3:
                errors.append(error)
            yield {"type": "progress", "stage": "writing", "message": "正在分批写入…", "total": analysis["total_rows"], "processed": processed, "success_count": success_count, "failed_count": failed_count}
        result = {
            "type": "complete",
            "success": failed_count == 0,
            "total": analysis["total_rows"],
            "processed": processed,
            "success_count": success_count,
            "failed_count": failed_count,
            "deleted_rows": deleted_rows,
            "message": "；".join(errors) if errors else f"读取 {processed} 条，成功 {success_count} 条，失败 {failed_count} 条，删除 {deleted_rows} 条",
        }
        yield result


