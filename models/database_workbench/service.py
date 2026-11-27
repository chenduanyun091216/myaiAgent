import re
from datetime import date, datetime

from client.mysql_client import MySQLClient
from client.orm_client import ORMClient
from config import config
from common_tools.entities import SqlAudit
from common_tools.sql_audit import record_sql_audit
from sqlglot import Tokenizer, TokenType, exp, parse_one
from sqlglot.errors import SqlglotError


_SQL_TYPE_PATTERNS = {
    "mysql": re.compile(
        r"^(?:TINYINT|SMALLINT|MEDIUMINT|INT|INTEGER|BIGINT|DECIMAL|NUMERIC|FLOAT|DOUBLE|REAL|BIT|BOOL|BOOLEAN|"
        r"CHAR|VARCHAR|BINARY|VARBINARY|TINYTEXT|TEXT|MEDIUMTEXT|LONGTEXT|TINYBLOB|BLOB|MEDIUMBLOB|LONGBLOB|"
        r"DATE|TIME|YEAR|DATETIME|TIMESTAMP|JSON)(?:\s*\(\s*\d{1,5}(?:\s*,\s*\d{1,5})?\s*\))?"
        r"(?:\s+UNSIGNED)?(?:\s+ZEROFILL)?$",
        re.IGNORECASE,
    ),

}
_MYSQL_TEXT_TYPES = {"CHAR", "VARCHAR", "TINYTEXT", "TEXT", "MEDIUMTEXT", "LONGTEXT", "ENUM", "SET"}


class DatabaseWorkbenchError(ValueError):
    """A database-workbench request or metadata error."""


class DatabaseWorkbenchWriteConfirmationRequired(DatabaseWorkbenchError):
    def __init__(self, statement_type, sql):
        super().__init__("写操作需要二次确认")
        self.statement_type = statement_type
        self.sql = sql


class DatabaseWorkbenchPartialError(DatabaseWorkbenchError):
    def __init__(self, message, affected_statements):
        super().__init__(message)
        self.affected_statements = affected_statements


class DatabaseWorkbenchService:
    def __init__(self, mysql_client=None, orm_client=None, *, mysql_schema=None):
        self.mysql_client = mysql_client or MySQLClient()
        self.orm = orm_client or ORMClient()
        self.mysql_schema = mysql_schema if mysql_schema is not None else config.MYSQL_DATABASE

    @staticmethod
    def _name(row):
        return row.get("object_name") or row.get("OBJECT_NAME") or ""

    @staticmethod
    def _type(row):
        return str(row.get("object_type") or row.get("OBJECT_TYPE") or "").upper()

    @staticmethod
    def _value(row, name, default=None):
        if name in row:
            return row[name]
        upper = name.upper()
        lower = name.lower()
        return row.get(upper, row.get(lower, default))

    @staticmethod
    def _text(value):
        if value is None:
            return ""
        read = getattr(value, "read", None)
        return str(read() if callable(read) else value)

    @staticmethod
    def _query(client, sql, params=None, label="数据库对象"):
        rows = client.execute_query(sql, params) if params is not None else client.execute_query(sql)
        if rows is None:
            error = str(client.last_error or "").strip()
            raise DatabaseWorkbenchError(f"读取{label}失败" + (f"：{error[:300]}" if error else ""))
        return rows

    @staticmethod
    def _entry(name, object_type):
        return {"name": str(name), "type": str(object_type).upper()}

    @staticmethod
    def _database(database):
        value = str(database or "").strip().lower()
        if value not in {"mysql"}:
            raise DatabaseWorkbenchError("数据库仅支持 mysql")
        return value

    @staticmethod
    def _identifier_length(database, value):
        return len(str(value))

    def _assert_mysql_feature_compatibility(self, database, proposed):
        features = []
        columns = proposed.get("columns", []) if isinstance(proposed, dict) else []
        for column in columns if isinstance(columns, list) else []:
            if not isinstance(column, dict) or column.get("deleted"):
                continue
            type_name = str(column.get("type") or "").split("(", 1)[0].strip().upper()
            if type_name == "JSON":
                features.append(("原生 JSON 字段", (5, 7, 8)))
            if column.get("invisible"):
                features.append(("隐形列", (8, 0, 23)))
        constraints = proposed.get("add_constraints", []) if isinstance(proposed, dict) else []
        if isinstance(constraints, list) and any(
            isinstance(item, dict) and str(item.get("kind") or "").lower() == "check"
            for item in constraints
        ):
            features.append(("检查约束", (8, 0, 16)))
        if not features:
            return
        rows = self._query(self.mysql_client, "SELECT VERSION() AS server_version", label="MySQL 版本")
        version_text = str(self._value(rows[0], "server_version", "")) if rows else ""
        match = re.match(r"\s*(\d+)\.(\d+)\.(\d+)", version_text)
        if not match:
            raise DatabaseWorkbenchError("无法识别 MySQL 版本，已阻止提交依赖版本能力的表结构")
        version = tuple(int(part) for part in match.groups())
        for label, minimum in features:
            if version < minimum:
                required = ".".join(str(part) for part in minimum)
                raise DatabaseWorkbenchError(f"当前 MySQL {version_text} 不支持{label}，至少需要 MySQL {required}")

    @staticmethod
    def _quote_identifier(database, name):
        value = str(name or "").strip()
        if not value or "\x00" in value:
            raise DatabaseWorkbenchError("数据库对象名称无效")
        quote = "`"
        return quote + value.replace(quote, quote * 2) + quote

    @staticmethod
    def _sql_literal(value):
        if value is None:
            return "NULL"
        if isinstance(value, bool):
            return "1" if value else "0"
        if isinstance(value, (int, float)):
            return str(value)
        return "'" + str(value).replace("'", "''") + "'"

    @classmethod
    def _preview_sql(cls, database, sql, params):
        values = list(params or ())
        for value in values:
            sql = sql.replace("%s", cls._sql_literal(value), 1)
        return sql

    @staticmethod
    def _column_type_name(column):
        return str(column.get("type") or "").split("(", 1)[0].strip().upper()

    @classmethod
    def _column_type_editable(cls, database, column):
        type_name = cls._column_type_name(column)
        return type_name not in {"BINARY", "VARBINARY", "TINYBLOB", "BLOB", "MEDIUMBLOB", "LONGBLOB"}

    @classmethod
    def _database_value(cls, database, column, value):
        return value

    def _client(self, database):
        return self.mysql_client

    def list_objects(self, database):
        database = self._database(database)
        result = {"database": database, "tables": [], "views": [], "routines": []}
        table_rows = self._query(
            self.mysql_client,
            "SELECT TABLE_NAME AS object_name, TABLE_TYPE AS object_type "
            "FROM information_schema.TABLES "
            "WHERE TABLE_SCHEMA = %s AND TABLE_TYPE IN ('BASE TABLE', 'VIEW') "
            "ORDER BY TABLE_TYPE, TABLE_NAME",
            (self.mysql_schema,),
        )
        routine_rows = self._query(
            self.mysql_client,
            "SELECT ROUTINE_NAME AS object_name, ROUTINE_TYPE AS object_type "
            "FROM information_schema.ROUTINES "
            "WHERE ROUTINE_SCHEMA = %s AND ROUTINE_TYPE IN ('PROCEDURE', 'FUNCTION') "
            "ORDER BY ROUTINE_TYPE, ROUTINE_NAME",
            (self.mysql_schema,),
            "存储过程和函数",
        )

        for row in table_rows or []:
            name = self._name(row)
            object_type = self._type(row)
            if not name:
                continue
            if object_type == "VIEW":
                result["views"].append(self._entry(name, object_type))
            else:
                result["tables"].append(self._entry(name, object_type))
        for row in routine_rows or []:
            name = self._name(row)
            if name:
                result["routines"].append(self._entry(name, self._type(row)))
        return result

    def completion_catalog(self, database, prefix='', table=None, tables_only=False):
        database = self._database(database)
        prefix = str(prefix or '').strip()
        table = str(table or '').strip()
        if not prefix and not table:
            return {"database": database, "tables": [], "columns": []}
        if prefix and not re.fullmatch(r'[\w$#]{1,128}', prefix):
            return {"database": database, "tables": [], "columns": []}
        if table and not re.fullmatch(r'[\w$#]{1,128}', table):
            return {"database": database, "tables": [], "columns": []}

        tables = []
        columns = []
        prefix = prefix.upper()
        if not table and prefix:
            rows = self._query(
                self.mysql_client,
                "SELECT TABLE_NAME AS object_name, TABLE_COMMENT AS description FROM information_schema.TABLES "
                "WHERE TABLE_SCHEMA = %s AND TABLE_TYPE IN ('BASE TABLE', 'VIEW') "
                "AND UPPER(LEFT(TABLE_NAME, CHAR_LENGTH(%s))) = %s "
                "ORDER BY TABLE_NAME LIMIT 12",
                (self.mysql_schema, prefix, prefix),
                "SQL 补全目录",
            )
            tables = [
                {
                    "name": str(self._value(row, "object_name")), "type": "表",
                    "description": str(self._value(row, "description", "") or ""),
                }
                for row in rows or [] if self._value(row, "object_name")
            ]

        if not tables_only:
            column_prefix_clause = " AND UPPER(LEFT(C.COLUMN_NAME, CHAR_LENGTH(%s))) = %s" if prefix else ""
            params = [self.mysql_schema]
            if prefix:
                params.extend([prefix, prefix])
            if table:
                params.append(table.upper())
            rows = self._query(
                self.mysql_client,
                "SELECT C.COLUMN_NAME AS column_name, MAX(C.COLUMN_COMMENT) AS description "
                "FROM information_schema.COLUMNS C WHERE C.TABLE_SCHEMA = %s" + column_prefix_clause +
                (" AND UPPER(C.TABLE_NAME) = %s" if table else "") +
                " GROUP BY C.COLUMN_NAME ORDER BY C.COLUMN_NAME LIMIT 12",
                tuple(params),
                "SQL 补全目录",
            )
            columns = [
                {
                    "name": str(self._value(row, "column_name")), "type": "字段",
                    "description": str(self._value(row, "description", "") or ""),
                }
                for row in rows or [] if self._value(row, "column_name")
            ]
        return {"database": database, "tables": tables, "columns": columns}

    def ai_sql_column_values(self, database, table, column):
        """Sample at most 256 business rows for an already verified categorical column."""
        database = self._database(database)
        table_sql = self._quote_identifier(database, table)
        column_sql = self._quote_identifier(database, column)
        sql = (
            f'SELECT DISTINCT LEFT(CAST({column_sql} AS CHAR), 65) AS enum_value FROM '
            f'(SELECT {column_sql} FROM {table_sql} LIMIT 256) AS enum_sample '
            f'WHERE {column_sql} IS NOT NULL LIMIT 17'
        )
        client = self.mysql_client
        rows = self._query(client, sql, (), 'AI SQL 枚举样本')
        return [self._value(row, 'enum_value') for row in rows or []]

    def ai_sql_schema(self, database, names=None):
        """Read table and view structure from system catalogs in bounded batches."""
        database = self._database(database)
        requested_names = None
        if names is not None:
            requested_names = list(dict.fromkeys(str(name or '').strip() for name in names if str(name or '').strip()))
            if len(requested_names) > 64:
                raise DatabaseWorkbenchError('AI SQL 元数据复核对象过多')
            if not requested_names:
                return {'database': database, 'objects': []}

        def filter_clause(column, start_index=0):
            if requested_names is None:
                return '', ()
            return f" AND {column} IN ({', '.join(['%s'] * len(requested_names))})", tuple(requested_names)

        object_filter, object_names = filter_clause('T.TABLE_NAME')
        object_rows = self._query(
            self.mysql_client,
            "SELECT T.TABLE_NAME AS object_name, T.TABLE_TYPE AS object_type, "
            "T.TABLE_COMMENT AS table_comment FROM information_schema.TABLES T "
            "WHERE T.TABLE_SCHEMA = %s AND T.TABLE_TYPE IN ('BASE TABLE', 'VIEW')" + object_filter +
            ' ORDER BY T.TABLE_NAME',
            (self.mysql_schema, *object_names), 'AI SQL 表目录',
        )
        column_filter, column_names = filter_clause('C.TABLE_NAME', 1)
        column_rows = self._query(
            self.mysql_client,
            "SELECT C.TABLE_NAME AS table_name, C.COLUMN_NAME AS column_name, "
            "C.COLUMN_TYPE AS column_type, C.IS_NULLABLE AS nullable, "
            "C.COLUMN_COMMENT AS column_comment, C.ORDINAL_POSITION AS ordinal_position "
            "FROM information_schema.COLUMNS C WHERE C.TABLE_SCHEMA = %s" + column_filter +
            ' ORDER BY C.TABLE_NAME, C.ORDINAL_POSITION',
            (self.mysql_schema, *column_names), 'AI SQL 字段目录',
        )
        key_filter, key_names = filter_clause('K.TABLE_NAME', 2)
        key_rows = self._query(
            self.mysql_client,
            "SELECT K.TABLE_NAME AS table_name, K.CONSTRAINT_NAME AS constraint_name, "
            "TC.CONSTRAINT_TYPE AS constraint_type, K.COLUMN_NAME AS column_name, "
            "K.ORDINAL_POSITION AS key_position, K.REFERENCED_TABLE_NAME AS referenced_table, "
            "K.REFERENCED_COLUMN_NAME AS referenced_column "
            "FROM information_schema.KEY_COLUMN_USAGE K "
            "JOIN information_schema.TABLE_CONSTRAINTS TC "
            "ON TC.CONSTRAINT_SCHEMA = K.CONSTRAINT_SCHEMA AND TC.TABLE_NAME = K.TABLE_NAME "
            "AND TC.CONSTRAINT_NAME = K.CONSTRAINT_NAME "
            "WHERE K.CONSTRAINT_SCHEMA = %s AND K.TABLE_SCHEMA = %s "
            "AND TC.CONSTRAINT_TYPE IN ('PRIMARY KEY', 'UNIQUE', 'FOREIGN KEY')" + key_filter +
            ' ORDER BY K.TABLE_NAME, K.CONSTRAINT_NAME, K.ORDINAL_POSITION',
            (self.mysql_schema, self.mysql_schema, *key_names), 'AI SQL 键关系',
        )

        objects = {}
        for row in object_rows or []:
            name = str(self._value(row, 'object_name', '') or '')
            if not name:
                continue
            objects[name.casefold()] = {
                'name': name,
                'type': str(self._value(row, 'object_type', '') or '').upper(),
                'comment': self._text(self._value(row, 'table_comment')),
                'columns': [], 'unique_keys': [], 'foreign_keys': [],
            }

        for row in column_rows or []:
            table_name = str(self._value(row, 'table_name', '') or '')
            item = objects.get(table_name.casefold())
            if not item:
                continue
            data_type = str(self._value(row, 'column_type') or self._value(row, 'data_type') or '')
            item['columns'].append({
                'name': str(self._value(row, 'column_name', '') or ''),
                'type': data_type,
                'nullable': str(self._value(row, 'nullable', 'Y')).upper() in {'Y', 'YES'},
                'comment': self._text(self._value(row, 'column_comment')),
            })

        keys = {}
        foreign_keys = {}
        for row in key_rows or []:
            table_name = str(self._value(row, 'table_name', '') or '')
            item = objects.get(table_name.casefold())
            constraint_name = str(self._value(row, 'constraint_name', '') or '')
            column_name = self._value(row, 'column_name')
            if not item or not constraint_name or not column_name:
                continue
            constraint_type = str(self._value(row, 'constraint_type', '') or '').upper()
            position = int(self._value(row, 'key_position') or 1)
            if constraint_type in {'R', 'FOREIGN KEY'}:
                key = (table_name.casefold(), constraint_name)
                foreign = foreign_keys.setdefault(key, {
                    'name': constraint_name, 'columns': [], 'referenced_table': '', 'referenced_columns': [],
                })
                foreign['columns'].append((position, str(column_name)))
                referenced_table = self._value(row, 'referenced_table')
                referenced_column = self._value(row, 'referenced_column')
                if referenced_table:
                    foreign['referenced_table'] = str(referenced_table)
                if referenced_column:
                    foreign['referenced_columns'].append((position, str(referenced_column)))
            else:
                key = (table_name.casefold(), constraint_name)
                unique = keys.setdefault(key, {
                    'name': constraint_name,
                    'primary': constraint_type in {'P', 'PRIMARY KEY'},
                    'columns': [],
                })
                unique['columns'].append((position, str(column_name)))

        for (table_key, _), key in keys.items():
            key['columns'] = [name for _, name in sorted(key['columns'])]
            objects[table_key]['unique_keys'].append(key)
        for (table_key, _), foreign in foreign_keys.items():
            foreign['columns'] = [name for _, name in sorted(foreign['columns'])]
            foreign['referenced_columns'] = [name for _, name in sorted(foreign['referenced_columns'])]
            objects[table_key]['foreign_keys'].append(foreign)

        result = list(objects.values())
        result.sort(key=lambda item: item['name'].casefold())
        for item in result:
            item['columns'].sort(key=lambda column: column['name'].casefold())
            item['unique_keys'].sort(key=lambda key: (not key['primary'], key['name'].casefold()))
            item['foreign_keys'].sort(key=lambda key: key['name'].casefold())
        if requested_names is not None:
            found_names = {item['name'].casefold() for item in result}
            missing = [name for name in requested_names if name.casefold() not in found_names]
            if missing:
                logger.info('AI SQL 元数据复核发现对象已不可见或已删除: count=%d', len(missing))
        return {'database': database, 'objects': result}

    def _table_exists(self, database, table_name):
        rows = self._query(
            self.mysql_client,
            "SELECT TABLE_NAME FROM information_schema.TABLES "
            "WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s AND TABLE_TYPE = 'BASE TABLE'",
            (self.mysql_schema, table_name),
            "表信息",
        )
        return bool(rows)

    def _view_exists(self, database, view_name):
        rows = self._query(
            self.mysql_client,
            "SELECT TABLE_NAME FROM information_schema.VIEWS "
            "WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s",
            (self.mysql_schema, view_name),
            "视图信息",
        )
        return bool(rows)

    @staticmethod
    def _mysql_key_sets(rows):
        groups = {}
        for row in rows:
            index_name = str(DatabaseWorkbenchService._value(row, "index_name", ""))
            column_name = DatabaseWorkbenchService._value(row, "column_name")
            if not index_name:
                continue
            group = groups.setdefault(index_name, {"columns": [], "invalid": False})
            if not column_name:
                group["invalid"] = True
            else:
                group["columns"].append(
                    (int(DatabaseWorkbenchService._value(row, "key_position") or 1), str(column_name))
                )
        result = [
            {"name": name, "primary": name.upper() == "PRIMARY", "columns": [col for _, col in sorted(group["columns"])]}
            for name, group in groups.items() if group["columns"] and not group["invalid"]
        ]
        return sorted(result, key=lambda item: (not item["primary"], item["name"].casefold()))

    @classmethod
    def _index_details(cls, rows):
        groups = {}
        for row in rows or []:
            name = str(cls._value(row, "index_name", ""))
            if not name:
                continue
            item = groups.setdefault(name, {
                "name": name,
                "unique": str(cls._value(row, "non_unique", "1")) in {"0", "False", "false"}
                or str(cls._value(row, "uniqueness", "")).upper() == "UNIQUE",
                "type": str(cls._value(row, "index_type", "")),
                "status": str(cls._value(row, "status", "")),
                "columns": [],
            })
            column = cls._value(row, "column_name")
            if column:
                item["columns"].append((int(cls._value(row, "key_position") or 1), str(column)))
        return [
            {**item, "columns": [name for _, name in sorted(item["columns"])]}
            for item in sorted(groups.values(), key=lambda value: value["name"].casefold())
        ]

    @classmethod
    def _constraint_details(cls, rows):
        type_names = {
            "P": "主键", "PRIMARY KEY": "主键",
            "U": "唯一约束", "UNIQUE": "唯一约束",
            "R": "外键", "FOREIGN KEY": "外键",
            "C": "检查约束", "CHECK": "检查约束",
        }
        groups = {}
        for row in rows or []:
            name = str(cls._value(row, "constraint_name", ""))
            if not name:
                continue
            constraint_type = str(cls._value(row, "constraint_type", ""))
            constraint_type = type_names.get(constraint_type.upper(), constraint_type)
            item = groups.setdefault(name, {
                "name": name,
                "type": constraint_type,
                "status": str(cls._value(row, "status", "")),
                "columns": [],
                "references": [],
            })
            column = cls._value(row, "column_name")
            if column:
                item["columns"].append((int(cls._value(row, "key_position") or 1), str(column)))
            referenced_table = cls._value(row, "referenced_table")
            referenced_column = cls._value(row, "referenced_column")
            if referenced_table:
                reference = str(referenced_table)
                if referenced_column:
                    reference += "." + str(referenced_column)
                item["references"].append(reference)
        result = []
        for item in groups.values():
            item["columns"] = [column for _, column in sorted(item["columns"])]
            item["references"] = list(dict.fromkeys(item["references"]))
            result.append(item)
        return sorted(result, key=lambda item: (item["type"], item["name"].casefold()))

    def _table_metadata(self, database, table_name, include_properties=False):
        database = self._database(database)
        if not self._table_exists(database, table_name):
            raise DatabaseWorkbenchError("只支持编辑当前连接下的普通表")
        table_rows = self._query(
            self.mysql_client,
            "SELECT TABLE_NAME AS table_name, TABLE_COMMENT AS table_comment, ENGINE AS engine, "
            "AUTO_INCREMENT AS auto_increment, TABLE_COLLATION AS table_collation "
            "FROM information_schema.TABLES WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s",
            (self.mysql_schema, table_name),
            "表属性",
        )
        column_rows = self._query(
            self.mysql_client,
            "SELECT COLUMN_NAME AS column_name, COLUMN_TYPE AS column_type, IS_NULLABLE AS is_nullable, "
            "COLUMN_DEFAULT AS column_default, EXTRA AS extra, COLUMN_COMMENT AS column_comment "
            "FROM information_schema.COLUMNS WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s "
            "ORDER BY ORDINAL_POSITION",
            (self.mysql_schema, table_name),
            "表字段",
        )
        key_rows = self._query(
            self.mysql_client,
            "SELECT INDEX_NAME AS index_name, COLUMN_NAME AS column_name, SEQ_IN_INDEX AS key_position "
            "FROM information_schema.STATISTICS WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s "
            "AND NON_UNIQUE = 0 "
            "ORDER BY (INDEX_NAME = 'PRIMARY') DESC, INDEX_NAME, SEQ_IN_INDEX",
            (self.mysql_schema, table_name),
            "主键和唯一索引",
        )
        table = table_rows[0]
        collations = str(self._value(table, "table_collation", "") or "").split("_", 1)
        columns = [
            {
                "name": str(self._value(row, "column_name")),
                "type": str(self._value(row, "column_type", "")),
                "nullable": str(self._value(row, "is_nullable", "YES")).upper() == "YES",
                "default": self._value(row, "column_default"),
                "comment": self._text(self._value(row, "column_comment")),
                "auto_increment": "AUTO_INCREMENT" in str(self._value(row, "extra", "")).upper(),
                "generated": bool(re.search(r"\b(?:VIRTUAL|STORED)\s+GENERATED\b", str(self._value(row, "extra", "")).upper())),
                "on_update": (
                    match.group(1)
                    if (match := re.search(r"\bON UPDATE\s+(CURRENT_TIMESTAMP(?:\(\d\))?)", str(self._value(row, "extra", "")), re.IGNORECASE))
                    else ""
                ),
                "invisible": bool(re.search(r"\bINVISIBLE\b", str(self._value(row, "extra", "")), re.IGNORECASE)),
            }
            for row in column_rows
        ]
        result = {
            "database": database,
            "name": str(self._value(table, "table_name")),
            "comment": self._text(self._value(table, "table_comment")),
            "engine": self._text(self._value(table, "engine")),
            "auto_increment": self._value(table, "auto_increment"),
            "charset": collations[0] if len(collations) == 2 else "",
            "collation": self._text(self._value(table, "table_collation")),
            "columns": columns,
            "unique_keys": self._mysql_key_sets(key_rows),
        }
        if include_properties:
            index_rows = self._query(
                self.mysql_client,
                "SELECT INDEX_NAME AS index_name, NON_UNIQUE AS non_unique, INDEX_TYPE AS index_type, "
                "COLUMN_NAME AS column_name, SEQ_IN_INDEX AS key_position "
                "FROM information_schema.STATISTICS WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s "
                "ORDER BY INDEX_NAME, SEQ_IN_INDEX",
                (self.mysql_schema, table_name),
                "表索引",
            )
            constraint_rows = self._query(
                self.mysql_client,
                "SELECT TC.CONSTRAINT_NAME AS constraint_name, TC.CONSTRAINT_TYPE AS constraint_type, "
                "KCU.COLUMN_NAME AS column_name, KCU.ORDINAL_POSITION AS key_position, "
                "KCU.REFERENCED_TABLE_NAME AS referenced_table, KCU.REFERENCED_COLUMN_NAME AS referenced_column "
                "FROM information_schema.TABLE_CONSTRAINTS TC "
                "LEFT JOIN information_schema.KEY_COLUMN_USAGE KCU ON KCU.CONSTRAINT_SCHEMA = TC.CONSTRAINT_SCHEMA "
                "AND KCU.TABLE_NAME = TC.TABLE_NAME AND KCU.CONSTRAINT_NAME = TC.CONSTRAINT_NAME "
                "WHERE TC.CONSTRAINT_SCHEMA = %s AND TC.TABLE_NAME = %s "
                "ORDER BY TC.CONSTRAINT_NAME, KCU.ORDINAL_POSITION",
                (self.mysql_schema, table_name),
                "表约束",
            )
            partition_rows = self._query(
                self.mysql_client,
                "SELECT PARTITION_NAME AS partition_name, PARTITION_METHOD AS partition_method, "
                "SUBPARTITION_METHOD AS subpartition_method, PARTITION_EXPRESSION AS partition_expression, "
                "PARTITION_DESCRIPTION AS partition_description, PARTITION_ORDINAL_POSITION AS partition_position, "
                "TABLE_ROWS AS table_rows FROM information_schema.PARTITIONS "
                "WHERE TABLE_SCHEMA = %s AND TABLE_NAME = %s AND PARTITION_NAME IS NOT NULL "
                "ORDER BY PARTITION_ORDINAL_POSITION",
                (self.mysql_schema, table_name),
                "表分区",
            )
            result.update({
                "indexes": self._index_details(index_rows),
                "constraints": self._constraint_details(constraint_rows),
                "foreign_keys": [item for item in self._constraint_details(constraint_rows) if item["type"] == "外键"],
                "partitions": {
                    "method": str(self._value(partition_rows[0], "partition_method", "") or "") if partition_rows else "",
                    "submethod": str(self._value(partition_rows[0], "subpartition_method", "") or "") if partition_rows else "",
                    "expression": str(self._value(partition_rows[0], "partition_expression", "") or "") if partition_rows else "",
                    "items": [
                        {
                            "name": str(self._value(row, "partition_name", "")),
                            "position": self._value(row, "partition_position"),
                            "description": str(self._value(row, "partition_description", "") or ""),
                            "rows": self._value(row, "table_rows"),
                        }
                        for row in partition_rows
                    ],
                },
            })
        if not result["columns"]:
            raise DatabaseWorkbenchError("表没有可编辑字段")
        return result

    def get_object(self, database, name, object_type, include_properties=True):
        database = self._database(database)
        name = str(name or "").strip()
        object_type = str(object_type or "").upper()
        if object_type == "BASE TABLE" or object_type == "TABLE":
            detail = self._table_metadata(database, name, include_properties=include_properties)
            detail["object_type"] = "TABLE"
            try:
                detail["ddl"] = self._get_ddl(database, name, "TABLE")
            except DatabaseWorkbenchError as exc:
                detail["ddl"] = ""
                detail["ddl_error"] = str(exc)
            return detail
        objects = self.list_objects(database)
        group = "views" if object_type == "VIEW" else "routines"
        known = {str(item["name"]).casefold(): item["type"] for item in objects[group]}
        if name.casefold() not in known or known[name.casefold()] != object_type:
            raise DatabaseWorkbenchError("数据库对象不存在或类型已变化")
        return {
            "database": database,
            "name": name,
            "object_type": object_type,
            "ddl": self._get_ddl(database, name, object_type),
        }

    def get_object_ddl(self, database, name, object_type, table_detail=None):
        database = self._database(database)
        name = str(name or "").strip()
        if str(object_type or "").upper() not in {"TABLE", "BASE TABLE"}:
            raise DatabaseWorkbenchError("仅支持按需读取普通表的创建脚本")
        if not self._table_exists(database, name):
            raise DatabaseWorkbenchError("数据库对象不存在或类型已变化")
        try:
            return {
                "database": database,
                "name": name,
                "object_type": "TABLE",
                "ddl": self._get_ddl(database, name, "TABLE", table_detail=table_detail),
            }
        except DatabaseWorkbenchError as exc:
            return {"database": database, "name": name, "object_type": "TABLE", "ddl": "", "ddl_error": str(exc)}

    def _get_ddl(self, database, name, object_type, table_detail=None):
        database = self._database(database)
        object_type = str(object_type or "").upper()
        quoted = self._quote_identifier(database, name)
        if object_type in {"TABLE", "BASE TABLE"}:
            sql = f"SHOW CREATE TABLE {quoted}"
        elif object_type == "VIEW":
            sql = f"SHOW CREATE VIEW {quoted}"
        elif object_type in {"PROCEDURE", "FUNCTION"}:
            sql = f"SHOW CREATE {object_type} {quoted}"
        else:
            raise DatabaseWorkbenchError("不支持读取该类型的创建脚本")
        rows = self._query(self._client(database), sql, label="创建脚本")
        if not rows:
            raise DatabaseWorkbenchError("数据库没有返回创建脚本")
        for key, value in rows[0].items():
            if str(key).lower().startswith("create ") and value:
                return self._text(value)
        raise DatabaseWorkbenchError("数据库没有返回创建脚本")

    @staticmethod
    def _parse_editable_query(database, sql):
        database = DatabaseWorkbenchService._database(database)
        try:
            query = parse_one(str(sql or ""), read=database)
        except SqlglotError:
            return None
        if not isinstance(query, exp.Select):
            return None
        if any(query.args.get(key) for key in ("distinct", "group", "having", "qualify", "windows", "into", "with_")):
            return None
        if query.args.get("joins"):
            return None
        from_clause = query.args.get("from_")
        source = from_clause.this if from_clause else None
        if not isinstance(source, exp.Table) or source.args.get("catalog"):
            return None
        table_name = source.name
        if not table_name:
            return None
        table_schema = source.db or None
        alias = source.alias_or_name
        expressions = query.expressions
        if len(expressions) == 1 and isinstance(expressions[0], exp.Star):
            return {"table": table_name, "schema": table_schema, "columns": None}
        columns = []
        result_names = set()
        for expression in expressions:
            output = expression
            if isinstance(output, exp.Alias):
                output = output.this
            if not isinstance(output, exp.Column) or output.is_star:
                return None
            qualifier = output.table
            if qualifier and qualifier.casefold() not in {str(alias).casefold(), str(table_name).casefold()}:
                return None
            source_name = output.name
            result_name = expression.alias_or_name
            if not source_name or not result_name or result_name.casefold() in result_names:
                return None
            result_names.add(result_name.casefold())
            columns.append({"result_name": result_name, "source_name": source_name})
        return {"table": table_name, "schema": table_schema, "columns": columns}

    def describe_query_editability(self, database, sql, result_columns, is_admin):
        database = self._database(database)
        target = self._parse_editable_query(database, sql)
        if not target:
            return {"editable": False, "reason": "仅支持单表、非聚合查询的结果编辑"}
        if target["table"].casefold() == SqlAudit.__tablename__.casefold():
            return {"editable": False, "reason": "执行日志表仅允许查看"}
        schema = target.get("schema")
        if database == "mysql" and schema and schema.casefold() != str(self.mysql_schema).casefold():
            return {"editable": False, "reason": "当前工作台只允许编辑服务默认库中的表"}
        try:
            metadata = self._table_metadata(database, target["table"])
        except DatabaseWorkbenchError as exc:
            if str(exc) != "只支持编辑当前连接下的普通表" or not self._view_exists(database, target["table"]):
                raise
            return {"editable": False, "reason": "视图查询结果只读"}
        column_lookup = {column["name"].casefold(): column for column in metadata["columns"]}
        if target["columns"] is None:
            mapped = []
            seen = set()
            for result_name in result_columns or []:
                column = column_lookup.get(str(result_name).casefold())
                if not column or column["name"].casefold() in seen:
                    return {"editable": False, "reason": "查询结果列无法唯一对应到源表字段"}
                seen.add(column["name"].casefold())
                mapped.append({"result_name": str(result_name), "source_name": column["name"]})
        else:
            mapped = target["columns"]
            if len(mapped) != len(result_columns or []):
                return {"editable": False, "reason": "查询结果列无法唯一对应到源表字段"}
            for item, result_name in zip(mapped, result_columns or []):
                if item["result_name"].casefold() != str(result_name).casefold():
                    return {"editable": False, "reason": "查询结果列无法唯一对应到源表字段"}
                if item["source_name"].casefold() not in column_lookup:
                    return {"editable": False, "reason": "查询包含当前表中不存在的字段"}
        source_to_result = {item["source_name"].casefold(): item["result_name"] for item in mapped}
        keys = next(
            (
                item for item in metadata["unique_keys"]
                if all(
                    column.casefold() in source_to_result
                    and self._column_type_editable(database, column_lookup[column.casefold()])
                    for column in item["columns"]
                )
            ),
            None,
        )
        mapped_columns = [
            {
                "result_name": item["result_name"],
                "source_name": item["source_name"],
                "description": column_lookup[item["source_name"].casefold()].get("comment", ""),
                "editable": not column_lookup[item["source_name"].casefold()]["generated"]
                and self._column_type_editable(database, column_lookup[item["source_name"].casefold()]),
                "insertable": not column_lookup[item["source_name"].casefold()]["generated"]
                and self._column_type_editable(database, column_lookup[item["source_name"].casefold()])
                and not column_lookup[item["source_name"].casefold()].get("auto_increment"),
            }
            for item in mapped
        ]
        return {
            "editable": True,
            "table": metadata["name"],
            "can_update": bool(keys),
            "can_delete": bool(keys),
            "can_insert": any(item["insertable"] for item in mapped_columns),
            "key_columns": keys["columns"] if keys else [],
            "key_result_columns": [source_to_result[column.casefold()] for column in keys["columns"]] if keys else [],
            "columns": mapped_columns,
        }

    @classmethod
    def _build_row_update(cls, database, table_name, key_columns, key_values, changes):
        database = cls._database(database)
        quote = lambda value: cls._quote_identifier(database, value)
        placeholder = "%s"
        params = []
        set_parts = []
        for index, change in enumerate(changes, 1):
            marker = placeholder or ":" + str(index)
            set_parts.append(f"{quote(change['column'])} = {marker}")
            column_type = str(change.get("type") or "").split("(", 1)[0].strip().upper()
            value = change["value"]
            params.append(value)
        where_parts = []
        next_index = len(params) + 1
        for column in key_columns:
            value = key_values.get(column)
            if value is None:
                where_parts.append(f"{quote(column)} IS NULL")
            else:
                where_parts.append(f"{quote(column)} = {placeholder or ':' + str(next_index)}")
                params.append(value)
                next_index += 1
        for change in changes:
            value = change.get("original")
            column_type = str(change.get("type") or "").split("(", 1)[0].strip().upper()
            column = quote(change["column"])
            if column_type in _MYSQL_TEXT_TYPES:
                where_parts.append(f"BINARY {column} <=> BINARY %s")
            else:
                where_parts.append(f"{column} <=> %s")
            params.append(value)
        sql = f"UPDATE {quote(table_name)} SET {', '.join(set_parts)} WHERE {' AND '.join(where_parts)}"
        return sql, tuple(params), cls._preview_sql(database, sql, params)

    @staticmethod
    def _validate_type(database, value):
        text = str(value or "").strip()
        if not _SQL_TYPE_PATTERNS[database].fullmatch(text):
            raise DatabaseWorkbenchError("字段类型无效或当前不支持")
        return re.sub(r"\s+", " ", text)

    @staticmethod
    def _column_sql(
        database, column, include_auto_increment=True, existing_type=None,
    ):
        proposed_type = str(column.get("type") or "").strip()
        if existing_type is not None and proposed_type.casefold() == str(existing_type).casefold():
            column_type = str(existing_type)
        else:
            column_type = DatabaseWorkbenchService._validate_type(database, proposed_type)
        sql = f"{DatabaseWorkbenchService._quote_identifier(database, column.get('name'))} {column_type}"
        default = column.get("default")
        if database == "mysql" and default == "":
            sql += " DEFAULT ''"
        elif default is not None and str(default).strip() != "":
            default_text = str(default).strip()
            mysql_timestamp_default = bool(
                re.fullmatch(r"(?i)CURRENT_TIMESTAMP(?:\(\d\))?", default_text)
            ) and bool(re.match(r"(?i)^(?:TIMESTAMP|DATETIME)\b", column_type))
            if mysql_timestamp_default:
                sql += f" DEFAULT {default_text.upper()}"
            elif re.search(r"(?:INT|NUMBER|DECIMAL|NUMERIC|FLOAT|DOUBLE|REAL|BIT)", column_type, re.IGNORECASE) and re.fullmatch(r"[+-]?(?:\d+(?:\.\d*)?|\.\d+)", default_text):
                sql += f" DEFAULT {default_text}"
            else:
                sql += f" DEFAULT {DatabaseWorkbenchService._sql_literal(default_text)}"
        if not bool(column.get("nullable", True)):
            sql += " NOT NULL"
        on_update = str(column.get("on_update") or "").strip()
        if database == "mysql" and on_update:
            if not re.fullmatch(r"(?i)CURRENT_TIMESTAMP(?:\(\d\))?", on_update):
                raise DatabaseWorkbenchError("ON UPDATE 默认表达式无效或当前不支持")
            sql += f" ON UPDATE {on_update.upper()}"
        if database == "mysql" and column.get("invisible"):
            sql += " INVISIBLE"
        if include_auto_increment and database == "mysql" and column.get("auto_increment"):
            sql += " AUTO_INCREMENT"
        if database == "mysql" and column.get("comment"):
            sql += f" COMMENT {DatabaseWorkbenchService._sql_literal(column['comment'])}"
        return sql

    @classmethod
    def _structure_columns(cls, database, values, columns, label):
        if not isinstance(values, list) or not values:
            raise DatabaseWorkbenchError(f"{label}至少需要一个字段")
        available = {str(item["name"]).casefold(): item["name"] for item in columns}
        result = []
        seen = set()
        for value in values:
            key = str(value or "").strip().casefold()
            if not key or key not in available:
                raise DatabaseWorkbenchError(f"{label}字段不存在")
            if key in seen:
                raise DatabaseWorkbenchError(f"{label}字段不能重复")
            seen.add(key)
            result.append(cls._quote_identifier(database, available[key]))
        return result

    @classmethod
    def _build_check_expression(cls, database, expression, columns):
        text = str(expression or "").strip()
        if not text or len(text) > 1000:
            raise DatabaseWorkbenchError("检查约束表达式不能为空且不能超过 1000 个字符")
        dialect = "mysql"
        try:
            tokens = Tokenizer(dialect=dialect).tokenize(text)
        except SqlglotError as exc:
            raise DatabaseWorkbenchError("检查约束表达式语法无效") from exc
        if any(token.token_type == TokenType.SEMICOLON for token in tokens):
            raise DatabaseWorkbenchError("检查约束表达式不允许语句分隔符")
        try:
            tree = parse_one(text, read=dialect)
        except (SqlglotError, ValueError) as exc:
            raise DatabaseWorkbenchError("检查约束表达式语法无效") from exc
        if any(node.comments for node in tree.walk()):
            raise DatabaseWorkbenchError("检查约束表达式不允许注释")
        allowed = (
            exp.And, exp.Or, exp.Not, exp.Paren, exp.EQ, exp.NEQ, exp.LT, exp.LTE, exp.GT, exp.GTE,
            exp.Is, exp.In, exp.Between, exp.Like, exp.Column, exp.Identifier, exp.Literal,
            exp.Boolean, exp.Null, exp.Add, exp.Sub, exp.Mul, exp.Div, exp.Mod, exp.Neg,
        )
        if not isinstance(tree, exp.Condition) or any(not isinstance(node, allowed) for node in tree.walk()):
            raise DatabaseWorkbenchError("检查约束仅支持本表字段、常量和基本比较/逻辑运算")
        available = {str(item["name"]).casefold(): str(item["name"]) for item in columns}
        for column in tree.find_all(exp.Column):
            if column.table or column.db or column.catalog:
                raise DatabaseWorkbenchError("检查约束不能引用其他表或模式")
            actual = available.get(column.name.casefold())
            if not actual:
                raise DatabaseWorkbenchError(f"检查约束字段不存在：{column.name}")
            column.set("this", exp.to_identifier(actual, quoted=True))
        return tree.sql(dialect="mysql")

    @classmethod
    def _additional_structure_plan(cls, database, current, proposed, reference_metadata=None):
        reference_metadata = reference_metadata or {}
        table_name = cls._quote_identifier(database, current["name"])
        columns = current.get("columns", [])
        indexes = proposed.get("add_indexes", [])
        constraints = proposed.get("add_constraints", [])
        if not isinstance(indexes, list) or not isinstance(constraints, list):
            raise DatabaseWorkbenchError("新增索引或约束定义无效")
        existing_index_names = {str(item.get("name") or "").casefold() for item in current.get("indexes", [])}
        existing_constraint_names = {str(item.get("name") or "").casefold() for item in current.get("constraints", [])}
        existing_constraint_names.update(str(item.get("name") or "").casefold() for item in current.get("unique_keys", []))
        existing_constraint_names.update(str(name).casefold() for name in current.get("constraint_names", []))
        new_index_names = set()
        new_constraint_names = set()
        has_primary = any(item.get("primary") for item in current.get("unique_keys", [])) or any(
            str(item.get("type") or "").casefold() == "主键" for item in current.get("constraints", [])
        )
        plans = []
        max_name_length = 64

        for item in indexes:
            if not isinstance(item, dict):
                raise DatabaseWorkbenchError("索引定义无效")
            name = str(item.get("name") or "").strip()
            if not name or cls._identifier_length(database, name) > max_name_length:
                unit = "字符"
                raise DatabaseWorkbenchError(f"索引名称必须在 1 到 {max_name_length} 个{unit}之间")
            folded = name.casefold()
            if folded == "primary" or folded in existing_index_names or folded in new_index_names:
                raise DatabaseWorkbenchError("索引名称已存在或重复")
            new_index_names.add(folded)
            index_columns = cls._structure_columns(database, item.get("columns"), columns, "索引")
            unique = "UNIQUE " if bool(item.get("unique")) else ""
            sql = f"CREATE {unique}INDEX {cls._quote_identifier(database, name)} ON {table_name} ({', '.join(index_columns)})"
            plans.append({"sql": sql, "params": (), "preview": sql})

        for item in constraints:
            if not isinstance(item, dict):
                raise DatabaseWorkbenchError("约束定义无效")
            kind = str(item.get("kind") or "").strip().lower()
            name = str(item.get("name") or "").strip()
            if kind not in {"primary", "unique", "check", "foreign_key"}:
                raise DatabaseWorkbenchError("不支持的约束类型")
            if kind != "primary" or name:
                if not name or cls._identifier_length(database, name) > max_name_length:
                    unit = "字符"
                    raise DatabaseWorkbenchError(f"约束名称必须在 1 到 {max_name_length} 个{unit}之间")
                folded = name.casefold()
                if folded in existing_constraint_names or folded in new_constraint_names:
                    raise DatabaseWorkbenchError("约束名称已存在或重复")
                new_constraint_names.add(folded)
            if kind == "primary":
                if has_primary:
                    raise DatabaseWorkbenchError("当前表已经存在主键")
                has_primary = True
                constraint_columns = cls._structure_columns(database, item.get("columns"), columns, "主键")
                clause = f"PRIMARY KEY ({', '.join(constraint_columns)})"
            elif kind == "unique":
                constraint_columns = cls._structure_columns(database, item.get("columns"), columns, "唯一约束")
                clause = f"UNIQUE ({', '.join(constraint_columns)})"
            elif kind == "check":
                expression = cls._build_check_expression(database, item.get("expression"), columns)
                clause = f"CHECK ({expression})"
            else:
                local_columns = cls._structure_columns(database, item.get("columns"), columns, "外键")
                reference_table_name = str(item.get("references_table") or "").strip()
                target = reference_metadata.get(reference_table_name.casefold())
                if not target:
                    raise DatabaseWorkbenchError(f"外键引用表不存在或不可访问：{reference_table_name}")
                target_columns = cls._structure_columns(database, item.get("references_columns"), target.get("columns", []), "外键引用")
                if len(local_columns) != len(target_columns):
                    raise DatabaseWorkbenchError("外键字段与引用字段数量必须一致")
                target_names = [str(value).casefold() for value in item.get("references_columns", [])]
                if not any([str(value).casefold() for value in key.get("columns", [])] == target_names for key in target.get("unique_keys", [])):
                    raise DatabaseWorkbenchError("外键引用列必须与目标表的主键或唯一键完全一致")
                clause = (
                    f"FOREIGN KEY ({', '.join(local_columns)}) REFERENCES "
                    f"{cls._quote_identifier(database, target['name'])} ({', '.join(target_columns)})"
                )
            if kind == "primary" and database == "mysql" and not name:
                sql = f"ALTER TABLE {table_name} ADD {clause}"
            else:
                constraint_name = name or "PRIMARY"
                sql = f"ALTER TABLE {table_name} ADD CONSTRAINT {cls._quote_identifier(database, constraint_name)} {clause}"
            plans.append({"sql": sql, "params": (), "preview": sql})
        return plans

    @classmethod
    def _build_table_ddl_plan(cls, database, current, proposed, reference_metadata=None):
        database = cls._database(database)
        current_name = str(current.get("name") or "")
        new_name = str(proposed.get("name") or "").strip()
        max_length = 64
        unit = "字符"
        if not new_name or cls._identifier_length(database, new_name) > max_length or "\x00" in new_name:
            raise DatabaseWorkbenchError(f"表名长度必须在 1 到 {max_length} 个{unit}之间")
        current_columns = {str(item["name"]).casefold(): item for item in current.get("columns", [])}
        protected_columns = {
            str(column).casefold()
            for key in current.get("unique_keys", [])
            for column in key.get("columns", [])
        }
        proposed_columns = proposed.get("columns")
        if not isinstance(proposed_columns, list):
            raise DatabaseWorkbenchError("字段列表无效")
        plans = []
        table_name = current_name
        if new_name.casefold() != current_name.casefold():
            sql = f"ALTER TABLE {cls._quote_identifier(database, current_name)} RENAME TO {cls._quote_identifier(database, new_name)}"
            plans.append({"sql": sql, "params": (), "preview": sql})
            table_name = new_name

        seen_new_names = set()
        seen_original = set()
        normalized = []
        for item in proposed_columns:
            if not isinstance(item, dict):
                raise DatabaseWorkbenchError("字段定义无效")
            original_name = item.get("original_name")
            if item.get("deleted"):
                if not original_name or str(original_name).casefold() not in current_columns or str(original_name).casefold() in seen_original:
                    raise DatabaseWorkbenchError("待删除字段不存在或重复")
                if str(original_name).casefold() in protected_columns:
                    raise DatabaseWorkbenchError("主键或唯一键字段不能直接删除，请先调整约束")
                seen_original.add(str(original_name).casefold())
                normalized.append({"original_name": str(original_name), "deleted": True})
                continue
            name = str(item.get("name") or "").strip()
            if not name or cls._identifier_length(database, name) > max_length or "\x00" in name:
                raise DatabaseWorkbenchError(f"字段名无效，长度不能超过 {max_length} 个{unit}")
            folded = name.casefold()
            if folded in seen_new_names:
                raise DatabaseWorkbenchError("字段名不能重复")
            seen_new_names.add(folded)
            original_key = str(original_name).casefold() if original_name else None
            old_column = current_columns.get(original_key) if original_key else None
            proposed_type = str(item.get("type") or "").strip()
            if old_column and proposed_type.casefold() == str(old_column.get("type", "")).casefold():
                normalized_type = str(old_column.get("type", ""))
            else:
                normalized_type = cls._validate_type(database, proposed_type)
            default_value = item.get("default")
            if database == "mysql" and str(default_value or "").strip() == "''":
                default_value = ""
            elif default_value is None or str(default_value).strip() == "":
                default_value = None
            column = {
                "name": name,
                "type": normalized_type,
                "nullable": bool(item.get("nullable", True)),
                "default": default_value,
                "comment": str(item.get("comment") or ""),
                "auto_increment": bool(item.get("auto_increment")),
                "on_update": str(item.get("on_update") or "").strip(),
                "invisible": bool(item.get("invisible")),
            }
            if original_name:
                original_key = str(original_name).casefold()
                if original_key not in current_columns or original_key in seen_original:
                    raise DatabaseWorkbenchError("原字段不存在或重复")
                if original_key in protected_columns and name.casefold() != original_key:
                    raise DatabaseWorkbenchError("主键或唯一键字段不能直接重命名，请先调整约束")
                seen_original.add(original_key)
                column["original_name"] = current_columns[original_key]["name"]
            else:
                column["original_name"] = None
            normalized.append(column)

        if seen_original != set(current_columns):
            raise DatabaseWorkbenchError("字段列表与当前表结构不一致，请刷新后重试")

        for column in normalized:
            if column.get("deleted"):
                old_name = column["original_name"]
                sql = f"ALTER TABLE {cls._quote_identifier(database, table_name)} DROP COLUMN {cls._quote_identifier(database, old_name)}"
                plans.append({"sql": sql, "params": (), "preview": sql})
                continue
            old = current_columns.get(str(column.get("original_name") or "").casefold()) if column.get("original_name") else None
            if not old:
                definition = cls._column_sql(database, column)
                sql = f"ALTER TABLE {cls._quote_identifier(database, table_name)} ADD COLUMN {definition}"
                plans.append({"sql": sql, "params": (), "preview": sql})
                continue
            if old.get("generated"):
                if (
                    old["name"].casefold() != column["name"].casefold()
                    or str(old.get("type", "")).casefold() != column["type"].casefold()
                    or old.get("nullable", True) != column["nullable"]
                    or (None if old.get("default") is None else str(old.get("default"))) != (None if column.get("default") is None else str(column.get("default")))
                    or str(old.get("comment", "")) != column["comment"]
                    or bool(old.get("auto_increment")) != column["auto_increment"]
                    or str(old.get("on_update", "")).casefold() != column["on_update"].casefold()
                    or bool(old.get("invisible")) != column["invisible"]
                ):
                    raise DatabaseWorkbenchError("生成字段不能直接修改")
                continue
            old_name = old["name"]
            changed = (
                str(old.get("type", "")).casefold() != column["type"].casefold()
                or old.get("nullable", True) != column["nullable"]
                or (None if old.get("default") is None else str(old.get("default"))) != (None if column.get("default") is None else str(column.get("default")))
                or str(old.get("comment", "")) != column["comment"]
                or bool(old.get("auto_increment")) != column["auto_increment"]
                or str(old.get("on_update", "")).casefold() != column["on_update"].casefold()
                or bool(old.get("invisible")) != column["invisible"]
            )
            renamed = old_name.casefold() != column["name"].casefold()
            if database == "mysql" and (changed or renamed):
                definition = cls._column_sql(database, column, existing_type=old.get("type"))
                sql = f"ALTER TABLE {cls._quote_identifier(database, table_name)} CHANGE COLUMN {cls._quote_identifier(database, old_name)} {definition}"
                plans.append({"sql": sql, "params": (), "preview": sql})

        if str(current.get("comment", "")) != str(proposed.get("comment") or ""):
            sql = f"ALTER TABLE {cls._quote_identifier(database, table_name)} COMMENT = %s"
            params = (str(proposed.get("comment") or ""),)
            preview = cls._preview_sql(database, sql, params)
            plans.append({"sql": sql, "params": params, "preview": preview})
        structure_metadata = dict(current)
        structure_metadata["name"] = table_name
        structure_metadata["columns"] = [{"name": item["name"]} for item in normalized if not item.get("deleted")]
        plans.extend(cls._additional_structure_plan(database, structure_metadata, proposed, reference_metadata))
        return plans

    def _load_schema_references(self, database, table_name, proposed, current_metadata):
        result = {}
        items = proposed.get("add_constraints", [])
        if not isinstance(items, list):
            return result
        for item in items:
            if not isinstance(item, dict) or str(item.get("kind") or "").lower() != "foreign_key":
                continue
            reference_table = str(item.get("references_table") or "").strip()
            if not reference_table:
                continue
            key = reference_table.casefold()
            if key == str(table_name).casefold():
                result[key] = {**current_metadata, "name": str(proposed.get("name") or current_metadata.get("name") or "")}
            elif key not in result:
                result[key] = self._table_metadata(database, reference_table)
        return result

    def preview_table_changes(self, database, table_name, proposed):
        database = self._database(database)
        self._assert_mysql_feature_compatibility(database, proposed)
        metadata = self._table_metadata(database, table_name, include_properties=True)
        references = self._load_schema_references(database, table_name, proposed, metadata)
        plan = self._build_table_ddl_plan(database, metadata, proposed, references)
        return {"database": database, "statements": [item["preview"] for item in plan]}

    def apply_table_changes(self, username, is_admin, database, table_name, proposed, confirm_write=False):
        database = self._database(database)
        self._assert_mysql_feature_compatibility(database, proposed)
        if str(table_name).casefold() == SqlAudit.__tablename__.casefold():
            raise DatabaseWorkbenchError("执行日志表不允许修改、删除或清空")
        metadata = self._table_metadata(database, table_name, include_properties=True)
        references = self._load_schema_references(database, table_name, proposed, metadata)
        plan = self._build_table_ddl_plan(database, metadata, proposed, references)
        if not plan:
            return {"success": True, "affected_statements": 0, "message": "表结构没有变化"}
        preview = "\n\n".join(item["preview"] for item in plan)
        if not confirm_write:
            self._audit(username, database, "ALTER", preview, None, False, "等待用户二次确认")
            raise DatabaseWorkbenchWriteConfirmationRequired("ALTER", preview)
        client = self._client(database)
        completed = 0
        for item in plan:
            audit_id = None
            try:
                audit_id = self._audit(username, database, "ALTER", item["preview"], None, False, "执行中")
                affected = client.execute_update(item["sql"], item["params"] or None)
                if client.last_error:
                    raise RuntimeError(str(client.last_error))
                completed += 1
                self._audit(username, database, "ALTER", item["preview"], affected, True, audit_id=audit_id)
            except Exception as exc:
                if audit_id is not None:
                    self._audit(username, database, "ALTER", item["preview"], None, False, str(exc), audit_id=audit_id)
                if completed:
                    raise DatabaseWorkbenchPartialError(
                        f"结构修改在第 {completed + 1}/{len(plan)} 条 DDL 处失败；已应用 {completed} 条，数据库 DDL 不支持统一回滚。{str(exc)[:400]}",
                        completed,
                    ) from exc
                raise DatabaseWorkbenchError(f"表结构修改失败，未应用 DDL：{str(exc)[:400]}") from exc
        return {"success": True, "affected_statements": completed, "message": f"已应用 {completed} 条结构修改"}

    def update_rows(self, username, is_admin, database, table_name, key_columns, edits, confirm_write=False, inserts=None, deletes=None):
        database = self._database(database)
        if str(table_name).casefold() == SqlAudit.__tablename__.casefold():
            raise DatabaseWorkbenchError("执行日志表不允许修改、删除或清空")
        metadata = self._table_metadata(database, table_name)
        allowed_keys = [item["columns"] for item in metadata["unique_keys"]]
        key_columns = [str(item) for item in (key_columns or [])]
        columns = {item["name"].casefold(): item for item in metadata["columns"]}
        edits = edits or []
        inserts = inserts or []
        deletes = deletes or []
        if not all(isinstance(value, list) for value in (edits, inserts, deletes)) or not (edits or inserts or deletes):
            raise DatabaseWorkbenchError("没有待保存的数据修改")
        if edits or deletes:
            if not key_columns or not any([column.casefold() for column in candidate] == [column.casefold() for column in key_columns] for candidate in allowed_keys):
                raise DatabaseWorkbenchError("提交的行定位字段不是该表的主键或唯一键")
            if any(
                name.casefold() in columns and not self._column_type_editable(database, columns[name.casefold()])
                for name in key_columns
            ):
                raise DatabaseWorkbenchError("当前不支持使用该字段类型定位行操作")
        statements = []
        quote = lambda value: self._quote_identifier(database, value)
        placeholder = "%s"
        for values in inserts:
            if not isinstance(values, dict):
                raise DatabaseWorkbenchError("新增行格式无效")
            insert_columns = []
            insert_values = []
            for name, value in values.items():
                column = columns.get(str(name).casefold())
                if not column or column["generated"] or column.get("auto_increment"):
                    raise DatabaseWorkbenchError("新增行包含不存在或自动生成的字段")
                if not self._column_type_editable(database, column):
                    raise DatabaseWorkbenchError("当前不支持编辑该字段类型")
                insert_columns.append(column["name"])
                value = self._database_value(database, column, value)
                column_type = self._column_type_name(column)
                insert_values.append(value)
            if not insert_columns:
                raise DatabaseWorkbenchError("新增行至少需要一个字段值")
            marks = [placeholder or ":" + str(index) for index in range(1, len(insert_columns) + 1)]
            sql = f"INSERT INTO {quote(metadata['name'])} ({', '.join(map(quote, insert_columns))}) VALUES ({', '.join(marks)})"
            params = tuple(insert_values)
            statements.append((sql, params, self._preview_sql(database, sql, params), "INSERT"))
        for row in deletes:
            if not isinstance(row, dict) or not isinstance(row.get("key_values"), dict):
                raise DatabaseWorkbenchError("删除行格式无效")
            conditions = []
            params = []
            for name in key_columns:
                column = columns.get(name.casefold())
                if not column:
                    raise DatabaseWorkbenchError("行定位字段不存在")
                value = row["key_values"].get(name, row["key_values"].get(column["name"]))
                if value is None:
                    raise DatabaseWorkbenchError("删除行缺少有效的唯一键值")
                conditions.append(f"{quote(column['name'])} = {placeholder or ':' + str(len(params) + 1)}")
                params.append(self._database_value(database, column, value))
            sql = f"DELETE FROM {quote(metadata['name'])} WHERE {' AND '.join(conditions)}"
            params = tuple(params)
            statements.append((sql, params, self._preview_sql(database, sql, params), "DELETE"))
        for row in edits:
            if not isinstance(row, dict) or not isinstance(row.get("key_values"), dict) or not isinstance(row.get("changes"), list):
                raise DatabaseWorkbenchError("数据修改格式无效")
            key_values = {}
            for name in key_columns:
                column = columns.get(name.casefold())
                if not column:
                    raise DatabaseWorkbenchError("行定位字段不存在")
                value = row["key_values"].get(name, row["key_values"].get(column["name"]))
                key_values[column["name"]] = self._database_value(database, column, value)
            if any(value is None for value in key_values.values()):
                raise DatabaseWorkbenchError("行定位字段不能为空值，无法保证只修改一行")
            changes = []
            seen = set()
            for change in row["changes"]:
                if not isinstance(change, dict):
                    raise DatabaseWorkbenchError("单元格修改格式无效")
                column = columns.get(str(change.get("column") or "").casefold())
                if not column or column["generated"]:
                    raise DatabaseWorkbenchError("目标字段不存在或不可修改")
                if column["name"].casefold() in seen:
                    raise DatabaseWorkbenchError("同一行的字段修改重复")
                seen.add(column["name"].casefold())
                if change.get("original") == change.get("value"):
                    continue
                if not self._column_type_editable(database, column):
                    raise DatabaseWorkbenchError("当前不支持编辑该字段类型")
                changes.append({
                    "column": column["name"],
                    "type": column.get("type", ""),
                    "original": self._database_value(database, column, change.get("original")),
                    "value": self._database_value(database, column, change.get("value")),
                })
            if changes:
                sql, params, preview = self._build_row_update(database, metadata["name"], [columns[name.casefold()]["name"] for name in key_columns], key_values, changes)
                statements.append((sql, params, preview, "UPDATE"))
        if not statements:
            return {"success": True, "affected_rows": 0, "message": "数据没有变化"}
        preview = ";\n\n".join(item[2] for item in statements) + ";"
        if not confirm_write:
            operation_types = sorted({item[3] for item in statements})
            statement_type = "/".join(operation_types)
            self._audit(username, database, statement_type, preview, None, False, "等待用户二次确认")
            raise DatabaseWorkbenchWriteConfirmationRequired(statement_type, preview)
        client = self._client(database)

        def validate(result):
            outcomes = result.get("results", [])
            if len(outcomes) != len(statements) or any(int(item.get("affected_rows") or 0) != 1 for item in outcomes):
                raise RuntimeError("数据行已被其他操作修改或删除，请刷新结果后重试")

        audit_ids = [self._audit(username, database, kind, statement_preview, None, False, "执行中") for _, _, statement_preview, kind in statements]
        try:
            result = client.execute_operations(
                "execute",
                [(sql, params) for sql, params, _, _ in statements],
                1,
                validate_result=validate,
            )
            for (_, _, statement_preview, kind), audit_id in zip(statements, audit_ids):
                self._audit(username, database, kind, statement_preview, 1, True, audit_id=audit_id)
            return {"success": True, "affected_rows": len(statements), "message": f"已保存 {len(statements)} 项行操作"}
        except Exception as exc:
            for (_, _, statement_preview, kind), audit_id in zip(statements, audit_ids):
                self._audit(username, database, kind, statement_preview, None, False, str(exc), audit_id=audit_id)
            raise DatabaseWorkbenchError(f"保存数据修改失败：{str(exc)[:500]}") from exc

    def _audit(self, username, database, statement_type, sql, affected_rows, success, error_message="", audit_id=None):
        try:
            return record_sql_audit(self.orm, username, database, statement_type, sql, affected_rows, success, error_message, audit_id)
        except RuntimeError as exc:
            raise DatabaseWorkbenchError(str(exc)) from exc
