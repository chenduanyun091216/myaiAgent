"""Cross-database inspection, validation and batch transfer operations."""

from config import config
from models.data_integration.validation import DataIntegrationError


class IntegrationTransferMixin:
    def _client(self, database, *, target=False):
        return (self.target_mysql_client if target else None) or self.mysql_client

    @staticmethod
    def _parts(table):
        return table.split(".")

    @classmethod
    def quote_identifier(cls, value, database):
        quote = "`"
        parts = cls._parts(value)
        return ".".join(f"{quote}{part}{quote}" for part in parts)

    def list_tables(self, database):
        database = self._normalize_database(database)
        rows = self.mysql_client.execute_query(
            "SELECT TABLE_NAME AS table_name FROM information_schema.tables "
            "WHERE TABLE_SCHEMA = %s AND TABLE_TYPE = 'BASE TABLE' ORDER BY TABLE_NAME",
            (config.MYSQL_DATABASE,),
        )
        if rows is None:
            raise RuntimeError(self._error(self.mysql_client, "读取 MySQL 表失败"))
        return [str(row.get("table_name")) for row in rows if row.get("table_name")]

    def connection_status(self, database, *, target=False):
        database = self._normalize_database(database)
        client = self._client(database, target=target)
        if client.execute_query("SELECT 1") is None:
            raise RuntimeError(self._error(client, "MySQL 连接失败"))
        return {"database": database, "connected": True}

    def _probe_readable(self, database, table, where=None, label="表", *, target=False):
        sql = f"SELECT 1 FROM {self.quote_identifier(table, database)}"
        if where:
            sql += f" WHERE {where}"
        sql += " LIMIT 1"
        client = self._client(database, target=target)
        if client.execute_query(sql) is None:
            raise RuntimeError(self._error(client, f"校验{label} 读取失败"))

    def _columns(self, database, table, *, target=False):
        client = self._client(database, target=target)
        rows = client.execute_query(f"SHOW COLUMNS FROM {self.quote_identifier(table, database)}")
        if rows is None:
            raise RuntimeError(self._error(client, f"读取 MySQL 表 {table} 结构失败"))
        columns = [row.get("Field") for row in rows if row.get("Field")]
        keys = [row.get("Field") for row in rows if row.get("Field") and row.get("Key") == "PRI"]
        if not columns:
            raise DataIntegrationError(f"表 {table} 不存在或没有可同步字段")
        return columns, keys

    def _preflight_integration(self, data):
        if (
            self.target_mysql_client is None and data["source_db"] == data["target_db"]
            and data["source_table"].lower() == data["target_table"].lower()
        ):
            raise DataIntegrationError("源表和目标表不能是同库同表")
        self.connection_status(data["source_db"])
        if self.target_mysql_client is not None:
            self.connection_status(data["target_db"], target=True)
        source_columns, source_keys = self._columns(data["source_db"], data["source_table"])
        target_columns, target_keys = self._columns(data["target_db"], data["target_table"], **({"target": True} if self.target_mysql_client else {}))
        target_by_name = {column.lower(): column for column in target_columns}
        mappings = [
            (source_column, target_by_name[source_column.lower()])
            for source_column in source_columns
            if source_column.lower() in target_by_name
        ]
        if not mappings:
            raise DataIntegrationError("源表与目标表没有同名字段，无法同步")
        mapped_targets = {target for _, target in mappings}
        missing_keys = [
            key for key in target_keys
            if key.lower() not in {column.lower() for column in mapped_targets}
        ]
        if missing_keys:
            raise DataIntegrationError(
                f"目标表主键缺少源表同名字段：{', '.join(missing_keys)}，无法保证幂等写入"
            )
        self._probe_readable(
            data["source_db"],
            data["source_table"],
            data["source_where"],
            f"源表 {data['source_db']}.{data['source_table']}",
        )
        if data["delete_before_write"]:
            self._probe_readable(
                data["target_db"],
                data["target_table"],
                data["delete_where"],
                f"目标表 {data['target_db']}.{data['target_table']}",
                target=True,
            )
        return source_columns, target_columns, target_keys, mappings, source_keys

    def validate_integration(
        self,
        source_db,
        source_table,
        target_db,
        target_table,
        strategy_name="",
        source_where=None,
        delete_before_write=False,
        delete_where=None,
        schedule_type="polling",
        poll_interval_minutes=60,
        daily_time=None,
        enabled=True,
        month_day=None,
    ):
        data = self.normalize_input(
            strategy_name,
            source_db,
            source_table,
            target_db,
            target_table,
            source_where,
            delete_before_write,
            delete_where,
            schedule_type,
            poll_interval_minutes,
            daily_time,
            enabled,
            month_day,
        )
        self._preflight_integration(data)
        return data

    def _source_page(
        self,
        source_db,
        source_table,
        source_columns,
        source_where,
        order_column=None,
        last_order_value=None,
        offset=0,
        batch_size=500,
    ):
        query_columns = list(source_columns)
        if order_column and order_column.lower() not in {column.lower() for column in query_columns}:
            query_columns.append(order_column)
        selected = ", ".join(self.quote_identifier(column, source_db) for column in query_columns)
        conditions = []
        params = []
        if source_where:
            conditions.append(
                source_where.replace("%", "%%")
                if source_db == "mysql" and last_order_value is not None
                else source_where
            )
        if order_column and last_order_value is not None:
            placeholder = "%s"
            conditions.append(f"{self.quote_identifier(order_column, source_db)} > {placeholder}")
            params.append(last_order_value)
        sql = f"SELECT {selected} FROM {self.quote_identifier(source_table, source_db)}"
        if conditions:
            sql += " WHERE " + " AND ".join(f"({condition})" for condition in conditions)
        if order_column:
            sql += f" ORDER BY {self.quote_identifier(order_column, source_db)}"
        sql += f" LIMIT {batch_size}" if order_column else f" LIMIT {offset}, {batch_size}"
        client = self._client(source_db)
        rows = client.execute_query(sql, tuple(params) if params else None)
        if rows is None:
            raise RuntimeError(self._error(client, f"读取 {source_db}.{source_table} 数据失败"))
        return rows

    def _delete_target(self, target_db, target_table, delete_where):
        sql = f"DELETE FROM {self.quote_identifier(target_table, target_db)}"
        if delete_where:
            sql += f" WHERE {delete_where}"
        client = self._client(target_db, target=True)
        affected = client.execute_update(sql)
        if client.last_error:
            raise RuntimeError(self._error(client, f"删除目标表 {target_db}.{target_table} 数据失败"))
        return max(0, int(affected or 0))

    def _write_sql(self, target_db, target_table, columns, key_columns):
        quoted_columns = ", ".join(self.quote_identifier(column, target_db) for column in columns)
        placeholders = ", ".join(["%s"] * len(columns))
        sql = f"INSERT INTO {self.quote_identifier(target_table, target_db)} ({quoted_columns}) VALUES ({placeholders})"
        if key_columns:
            non_keys = [column for column in columns if column.lower() not in {key.lower() for key in key_columns}]
            assignments = non_keys or key_columns[:1]
            sql += " ON DUPLICATE KEY UPDATE " + ", ".join(
                f"{self.quote_identifier(column, target_db)} = VALUES({self.quote_identifier(column, target_db)})"
                for column in assignments
            )
        return sql

    def _write_batch(self, target_db, sql, rows):
        if not rows:
            return 0, 0, None
        client = self._client(target_db, target=True)
        try:
            client.execute_many(sql, rows)
            if not client.last_error:
                return len(rows), 0, None
        except Exception as exc:
            client.last_error = exc
        error_message = self._error(client, "批量写入失败")
        written = failed = 0
        for row in rows:
            client.execute_many(sql, [row])
            if client.last_error:
                failed += 1
            else:
                written += 1
        return written, failed, error_message

    def integrate(
        self,
        source_db,
        source_table,
        target_db,
        target_table,
        source_where=None,
        delete_before_write=False,
        delete_where=None,
    ):
        data = self.normalize_input(
            "", source_db, source_table, target_db, target_table,
            source_where, delete_before_write, delete_where,
        )
        _, _, target_keys, mappings, source_keys = self._preflight_integration(data)
        write_columns = [target_column for _, target_column in mappings]
        write_key_columns = [
            target_column for target_column in target_keys
            if target_column.lower() in {column.lower() for column in write_columns}
        ]
        sql = self._write_sql(data["target_db"], data["target_table"], write_columns, write_key_columns)
        batch_size = max(1, int(config.DATA_INTEGRATION_BATCH_SIZE))
        source_columns = [source for source, _ in mappings]
        source_order_column = source_keys[0] if source_keys else None
        page = self._source_page(
            data["source_db"], data["source_table"], source_columns, data["source_where"],
            order_column=source_order_column, batch_size=batch_size,
        )
        deleted_rows = self._delete_target(
            data["target_db"], data["target_table"], data["delete_where"]
        ) if data["delete_before_write"] else 0
        selected_rows = 0
        written_rows = failed_rows = 0
        error_messages = []
        offset = 0
        last_order_value = None
        while page:
            source_name_map = {str(key).lower(): key for key in page[0].keys()}
            rows = [
                tuple(row.get(source_name_map.get(source_column.lower(), source_column)) for source_column, _ in mappings)
                for row in page
            ]
            selected_rows += len(rows)
            written, failed, error_message = self._write_batch(data["target_db"], sql, rows)
            written_rows += written
            failed_rows += failed
            if error_message and len(error_messages) < 3:
                error_messages.append(error_message)
            if len(page) < batch_size:
                break
            if source_order_column:
                order_name_map = {str(key).lower(): key for key in page[-1].keys()}
                last_order_value = page[-1].get(
                    order_name_map.get(source_order_column.lower(), source_order_column)
                )
                if last_order_value is None:
                    break
            else:
                offset += len(page)
            page = self._source_page(
                data["source_db"], data["source_table"], source_columns, data["source_where"],
                order_column=source_order_column, last_order_value=last_order_value,
                offset=offset, batch_size=batch_size,
            )
        result = {
            "success": failed_rows == 0,
            "selected_rows": selected_rows,
            "written_rows": written_rows,
            "deleted_rows": deleted_rows,
            "failed_rows": failed_rows,
            "source_db": data["source_db"],
            "target_db": data["target_db"],
        }
        result["message"] = "；".join(error_messages) if error_messages else (
            f"读取 {selected_rows} 条，写入 {written_rows} 条，删除 {deleted_rows} 条"
        )
        return result


