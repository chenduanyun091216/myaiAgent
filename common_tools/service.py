from common_tools.sql_audit import record_sql_audit
from common_tools.entities import SqlAudit
import ast
import base64
import binascii
import json
import math
import os
import re
import signal
import subprocess
import sys
import tempfile
import time
from datetime import date, datetime, time as datetime_time
from decimal import Decimal

from cryptography.hazmat.primitives import hashes, padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlglot import ErrorLevel, exp, parse, parse_one, transpile
from sqlglot.errors import ParseError, SqlglotError
from sqlglot.tokens import TokenType, Tokenizer

from client.mysql_client import MySQLClient
from client.query_columns import unique_column_names
from client.orm_client import ORMClient
from config import config
from models.files.storage import FileStorageService
from common_tools.query_cancellation import SqlQueryCancellation, SqlQueryCancelled



_SQL_START_RE = re.compile(r"^([A-Za-z]+)\b", re.IGNORECASE)
_SQL_COMMENT_RE = re.compile(r"(--[^\n]*|#[^\n]*|/\*.*?\*/)", re.DOTALL)
_READ_SQL = {"select", "with", "show", "describe", "desc", "explain"}
_WRITE_SQL = {"insert", "update", "delete", "merge", "create table", "create view", "create procedure", "call", "alter", "drop", "truncate"}
_BLOCKED_SQL = {"create", "grant", "revoke", "load", "replace"}
_UNSAFE_READ_RE = re.compile(r"\b(?:into\s+(?:out|dump)file|for\s+update|lock\s+in\s+share\s+mode)\b", re.IGNORECASE)
_SQL_DEFAULT_PAGE_SIZE = 50
_SQL_MAX_BATCH_ROWS = 2000
_SQL_MAX_PAGE = 100000
_MAX_CODE_CHARS = 30000
_MAX_OUTPUT_CHARS = 50000
_PYTHON_BLOCKED_MODULES = {
    "agent", "builtins", "cffi", "client", "common_tools", "config", "ctypes", "importlib",
    "inspect", "models", "resource", "sys", "utils", "views",
}
_PYTHON_BLOCKED_NAMES = {
    "__builtins__", "__import__", "breakpoint", "compile", "delattr", "eval", "exec", "getattr",
    "globals", "inspect", "locals", "open", "setattr", "vars",
}


class _PythonSecurityVisitor(ast.NodeVisitor):
    def __init__(self):
        self.reason = None

    def _reject(self, reason):
        if self.reason is None:
            self.reason = reason

    def visit_Import(self, node):
        for alias in node.names:
            if alias.name.split(".", 1)[0] in _PYTHON_BLOCKED_MODULES:
                self._reject("不允许导入系统内部或可绕过执行隔离的模块")
        self.generic_visit(node)

    def visit_ImportFrom(self, node):
        if (node.module or "").split(".", 1)[0] in _PYTHON_BLOCKED_MODULES:
            self._reject("不允许导入系统内部或可绕过执行隔离的模块")
        self.generic_visit(node)

    def visit_Name(self, node):
        if node.id in _PYTHON_BLOCKED_NAMES:
            self._reject("不允许直接文件访问或动态代码/反射执行")

    def visit_Attribute(self, node):
        if node.attr.startswith("_"):
            self._reject("不允许访问 Python 内部属性")
        self.generic_visit(node)


class CommonToolsError(ValueError):
    """A user-correctable common-tools request error."""


class WriteConfirmationRequired(CommonToolsError):
    def __init__(self, statement_type, sql):
        super().__init__("写操作需要二次确认")
        self.statement_type = statement_type
        self.sql = sql


def _sql_parse_error(exc, label="SQL"):
    if isinstance(exc, ParseError) and exc.errors:
        first = exc.errors[0]
        location = f"第 {first['line']} 行，第 {first['col']} 列"
        token = first["highlight"][:40].strip()
        detail = f"，请检查“{token}”附近的语法" if token else ""
        return CommonToolsError(f"{label} 解析失败（{location}）{detail}")
    return CommonToolsError(f"{label} 解析失败：{exc}")


def _unparsed_create_error(sql, database_name):
    tokens = Tokenizer(dialect=database_name).tokenize(sql)
    modifiers = {TokenType.OR, TokenType.REPLACE, TokenType.ALTER, TokenType.TEMPORARY}
    kind = next((token for token in tokens[1:] if token.token_type not in modifiers), None)
    if kind and kind.token_type == TokenType.TRIGGER:
        return CommonToolsError("工作台仅允许通过 SQL 创建表、视图或存储过程")
    if kind and kind.token_type in {TokenType.TABLE, TokenType.VIEW}:
        for token, following in zip(tokens, tokens[1:]):
            if token.token_type != TokenType.ALIAS or following.token_type not in {TokenType.SELECT, TokenType.WITH}:
                continue
            # Keep the location in the complete DDL while reparsing the query for diagnostics.
            query_sql = re.sub(r"[^\r\n]", " ", sql[:following.start]) + sql[following.start:]
            try:
                parse_one(query_sql, read=database_name)
            except SqlglotError as exc:
                return CommonToolsError(f"{_sql_parse_error(exc)}。请检查 SELECT 字段之间的逗号和查询语法")
            break
    label = f"CREATE {kind.text.upper()}" if kind and kind.token_type in {
        TokenType.TABLE, TokenType.VIEW, TokenType.PROCEDURE,
    } else "CREATE"
    return CommonToolsError(f"无法解析 {label} 语句，请检查语法及所选数据库方言")


def _json_safe(value):
    if isinstance(value, (datetime, date, datetime_time)):
        return value.isoformat(sep=" ") if isinstance(value, datetime) else value.isoformat()
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, float) and not math.isfinite(value):
        return str(value)
    if isinstance(value, (bytes, bytearray, memoryview)):
        return base64.b64encode(bytes(value)).decode("ascii")
    if isinstance(value, dict):
        return {str(key): _json_safe(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_json_safe(item) for item in value]
    return value


def _has_file_output_clause(sql, database_name):
    tokens = Tokenizer(dialect=database_name).tokenize(sql)
    into = next((
        token for token, following in zip(tokens, tokens[1:])
        if token.token_type == TokenType.INTO
        and following.token_type == TokenType.VAR
        and following.text.upper() in {"OUTFILE", "DUMPFILE"}
    ), None)
    if into is None:
        return False
    try:
        parsed = parse_one(sql, read=database_name)
    except ParseError as exc:
        if exc.errors:
            first = exc.errors[0]
            if (first["line"], first["col"]) < (into.line, into.col):
                raise
        # MySQL file output is blocked even when the parser cannot represent the clause.
        return True
    return any(select.args.get("into") for select in parsed.find_all(exp.Select))


def _has_unsafe_lock_clause(sql, database_name):
    tokens = Tokenizer(dialect=database_name).tokenize(sql)
    candidate = False
    for index, token in enumerate(tokens):
        if token.token_type == TokenType.FOR and index + 1 < len(tokens):
            if tokens[index + 1].token_type == TokenType.UPDATE:
                candidate = True
        if token.token_type == TokenType.LOCK and index + 3 < len(tokens):
            if (
                tokens[index + 1].token_type == TokenType.IN
                and tokens[index + 2].text.upper() == "SHARE"
                and tokens[index + 3].text.upper() == "MODE"
            ):
                candidate = True
    if not candidate:
        return False
    parsed = parse_one(sql, read=database_name)
    return parsed.find(exp.Lock) is not None


class CommonToolsService:
    def __init__(self, mysql_client=None, file_storage_service=None, orm_client=None):
        self.mysql_client = mysql_client or MySQLClient()
        self.orm = orm_client or ORMClient()
        self.file_storage_service = file_storage_service or FileStorageService()

    def init_tables(self):
        if not self.orm.ensure_table_exists(SqlAudit):
            raise RuntimeError("初始化业务表失败")

    async def aexecute_database(self, username, is_admin, database_name, sql, confirm_write=False, page=1, include_total=False, query_id=None, *, page_count=1, page_size=_SQL_DEFAULT_PAGE_SIZE):
        if str(database_name or '').strip().lower() == 'mysql':
            from common_tools.async_service import execute_database
            return await execute_database(username, is_admin, database_name, sql, confirm_write, page, include_total, query_id, page_count=page_count, page_size=page_size)
        from utils.async_boundary import call_service
        return await call_service(self.execute_database, username, is_admin, database_name, sql, confirm_write, page, include_total, query_id, page_count=page_count, page_size=page_size)

    @staticmethod
    def _strip_sql_comments(sql, database_name="mysql"):
        source = str(sql or "")
        tokens = Tokenizer(dialect=database_name).tokenize(source)
        parts = []
        cursor = 0
        for token in tokens:
            parts.append(_SQL_COMMENT_RE.sub(" ", source[cursor:token.start]))
            parts.append(source[token.start : token.end + 1])
            cursor = token.end + 1
        parts.append(_SQL_COMMENT_RE.sub(" ", source[cursor:]))
        return "".join(parts).strip()

    @staticmethod
    def _mysql_procedure_parse_sql(sql):
        tokens = Tokenizer(dialect="mysql").tokenize(sql)
        if len(tokens) > 1 and tokens[-1].token_type == tokens[-2].token_type == TokenType.SEMICOLON:
            raise CommonToolsError("只允许执行一条 CREATE SQL")
        depth = 0
        in_parameters = False
        parameter_start = False
        removed = []
        for token in tokens:
            if token.token_type == TokenType.L_PAREN:
                depth += 1
                if not in_parameters:
                    in_parameters = True
                    parameter_start = True
                elif depth == 2:
                    parameter_start = False
            elif token.token_type == TokenType.R_PAREN:
                if in_parameters and depth == 1:
                    in_parameters = False
                depth = max(0, depth - 1)
            elif in_parameters and depth == 1:
                if parameter_start and token.text.upper() in {"IN", "OUT", "INOUT"}:
                    removed.append((token.start, token.end + 1))
                parameter_start = token.token_type == TokenType.COMMA
        parse_sql = sql
        for start, end in reversed(removed):
            parse_sql = parse_sql[:start] + parse_sql[end:]
        return parse_sql.rstrip().rstrip(";").strip()

    @staticmethod
    def _assert_mysql57_read_compatibility(sql):
        try:
            parsed = parse_one(sql, read="mysql")
        except SqlglotError as exc:
            raise _sql_parse_error(exc) from exc
        unsupported = (
            (exp.CTE, "CTE"),
            (exp.Window, "窗口函数"),
            (exp.RowNumber, "窗口函数"),
            (exp.JSONTable, "JSON_TABLE"),
            (exp.Lateral, "LATERAL"),
            (exp.Intersect, "INTERSECT"),
            (exp.Except, "EXCEPT"),
        )
        for expression, label in unsupported:
            if parsed.find(expression):
                raise CommonToolsError(f"MySQL 5.7 不支持 {label} 语法")

    @classmethod
    def classify_sql(cls, sql, database_name="mysql"):
        raw_sql = str(sql or "").strip()
        if not raw_sql:
            raise CommonToolsError("SQL 不能为空")
        leading_sql = re.sub(r"\A(?:\s+|--[^\n]*(?:\n|$)|#[^\n]*(?:\n|$)|/\*[\s\S]*?\*/)*", "", raw_sql)
        match = _SQL_START_RE.match(leading_sql)
        if not match:
            raise CommonToolsError("无法识别 SQL 类型")
        statement_type = match.group(1).lower()
        if statement_type == "create":
            database_name = str(database_name or "mysql").strip().lower()
            if database_name not in {"mysql"}:
                raise CommonToolsError("数据库仅支持 mysql")
            parse_sql = raw_sql
            if database_name == "mysql" and re.match(r"(?is)^\s*CREATE\s+PROCEDURE\b", raw_sql):
                try:
                    parse_sql = cls._mysql_procedure_parse_sql(raw_sql)
                except SqlglotError as exc:
                    raise _sql_parse_error(exc) from exc
            try:
                statements = parse(parse_sql, read=database_name)
                if len(statements) == 2 and isinstance(statements[1], exp.Semicolon):
                    terminator = Tokenizer(dialect=database_name).tokenize(raw_sql)[-1]
                    if terminator.token_type == TokenType.SEMICOLON and not re.search(
                        r"/\*(?:M)?!", raw_sql[terminator.end + 1:], re.IGNORECASE,
                    ):
                        raw_sql = raw_sql[:terminator.start].rstrip()
                        statements.pop()
                if len(statements) != 1:
                    raise CommonToolsError("只允许执行一条 CREATE SQL")
                if not isinstance(statements[0], exp.Create):
                    raise _unparsed_create_error(raw_sql, database_name)
            except SqlglotError as exc:
                raise _sql_parse_error(exc) from exc
            kind = str(statements[0].args.get("kind") or "").lower()
            if kind not in {"table", "view", "procedure"}:
                raise CommonToolsError("工作台仅允许通过 SQL 创建表、视图或存储过程")
            if database_name == "mysql" and kind == "procedure":
                body = statements[0].args.get("expression")
                expressions = body.expressions if isinstance(body, exp.Block) else []
                end_positions = [index for index, item in enumerate(expressions) if isinstance(item, exp.EndStatement)]
                if end_positions and end_positions != [len(expressions) - 1]:
                    raise CommonToolsError("存储过程 END 后不允许附加其他语句")
            if kind == "table" and statements[0].args.get("replace"):
                raise CommonToolsError("CREATE TABLE 不支持 OR REPLACE")
            statement_type = f"create {kind}"
            normalized = raw_sql if kind == "procedure" else raw_sql.rstrip().rstrip(";").strip()
            return statement_type, normalized

        try:
            sql = cls._strip_sql_comments(raw_sql, database_name).rstrip().rstrip(";").strip()
        except SqlglotError as exc:
            raise _sql_parse_error(exc) from exc
        if any(token.token_type == TokenType.SEMICOLON for token in Tokenizer(dialect=database_name).tokenize(sql)):
            raise CommonToolsError("只允许执行单条 SQL")
        if _UNSAFE_READ_RE.search(sql):
            try:
                writes_file = _has_file_output_clause(sql, database_name)
                locks_rows = _has_unsafe_lock_clause(sql, database_name)
            except SqlglotError as exc:
                raise _sql_parse_error(exc) from exc
            if writes_file or locks_rows:
                raise CommonToolsError("查询不能写入文件或锁定数据库行")
        match = _SQL_START_RE.match(sql)
        if not match:
            raise CommonToolsError("无法识别 SQL 类型")
        statement_type = match.group(1).lower()
        if statement_type == "with":
            try:
                parsed = parse_one(sql, read=database_name)
            except SqlglotError as exc:
                raise _sql_parse_error(exc) from exc
            if not isinstance(parsed, exp.Query):
                raise CommonToolsError("WITH 语句只能用于只读查询")
        if database_name == "mysql" and statement_type in {"select", "with"}:
            cls._assert_mysql57_read_compatibility(sql)
        if statement_type in {"alter", "drop", "truncate"}:
            try:
                parsed = parse_one(sql, read=database_name)
            except SqlglotError as exc:
                raise _sql_parse_error(exc, "DDL") from exc
            expected = {"alter": exp.Alter, "drop": exp.Drop, "truncate": exp.TruncateTable}[statement_type]
            kinds = {"TABLE", "VIEW", "PROCEDURE", "FUNCTION"}
            if not isinstance(parsed, expected):
                tokens = Tokenizer(dialect=database_name).tokenize(sql)
                kind = tokens[1].text.upper() if len(tokens) > 1 else ""
                if kind in {"DATABASE", "SCHEMA", "SESSION", "SYSTEM"}:
                    raise CommonToolsError("只允许修改或删除表、视图、存储过程或函数")
                label = f"{statement_type.upper()} {kind}" if kind in kinds else statement_type.upper()
                raise CommonToolsError(f"无法解析 {label} 语句，请检查语法及所选数据库方言")
            if statement_type != "truncate" and str(parsed.args.get("kind") or "").upper() not in kinds:
                raise CommonToolsError("只允许修改或删除表、视图、存储过程或函数")
        if statement_type in _BLOCKED_SQL:
            raise CommonToolsError(f"不允许执行 {statement_type.upper()} 语句")
        if statement_type not in _READ_SQL | _WRITE_SQL:
            raise CommonToolsError("只支持只读查询、CALL、INSERT/UPDATE/DELETE/MERGE，CREATE TABLE/VIEW/PROCEDURE、ALTER、DROP 和 TRUNCATE")
        return statement_type, sql

    @staticmethod
    def _prepare_read_sql(database_name, sql, client, cancellation=None):
        return sql

    @staticmethod
    def _unique_query_projections(query):
        # Oracle inline views require unambiguous names even for valid top-level joins.
        projections = query.selects
        names = [item.alias_or_name for item in projections]
        unique_names = unique_column_names(names)
        for item, name, unique_name in zip(projections, names, unique_names):
            if name and name != unique_name and not item.is_star:
                replacement = item.this if isinstance(item, exp.Alias) else item
                item.replace(exp.alias_(replacement.copy(), unique_name, quoted=True))
        return query

    @staticmethod
    def _limit_read_sql(database_name, statement_type, sql, page, page_rows=_SQL_DEFAULT_PAGE_SIZE, *, page_size=_SQL_DEFAULT_PAGE_SIZE):
        if statement_type not in {"select", "with"}:
            return sql, None
        try:
            query = parse_one(sql, read=database_name)
        except SqlglotError as exc:
            raise _sql_parse_error(exc) from exc
        limit = query.args.get("limit")
        limit_node = limit.args if limit else {}
        limit_value = limit_node.get("expression") or limit_node.get("count")
        limit_options = limit_node.get("limit_options")
        if limit_options and (limit_options.args.get("percent") or limit_options.args.get("with_ties")):
            raise CommonToolsError("分页不支持百分比或 WITH TIES 行数限制")
        if limit and (limit_value is None or not limit_value.is_number):
            raise CommonToolsError("分页仅支持数值型 LIMIT 或 FETCH 行数")
        max_rows = int(limit_value.this) if limit_value and limit_value.is_number else None
        if max_rows is None:
            rownum_limit = re.search(r"\brownum\s*<=\s*(\d+)\b", sql, re.IGNORECASE)
            if rownum_limit:
                max_rows = int(rownum_limit.group(1))
        offset = query.args.get("offset")
        if offset and not offset.expression.is_number:
            raise CommonToolsError("分页仅支持数值型 OFFSET")
        original_offset = int(offset.expression.this) if offset and offset.expression.is_number else 0
        page_offset = (page - 1) * page_size
        fetch_size = page_rows + 1
        if max_rows is not None:
            fetch_size = min(fetch_size, max(0, max_rows - page_offset))
        query.set("limit", None)
        query.set("offset", None)
        offset = original_offset + page_offset
        query = query.limit(fetch_size)
        if offset:
            query = query.offset(offset)
        return query.sql(dialect=database_name), max_rows

    @staticmethod
    def format_sql(database_name, sql):
        database_name = str(database_name or "").strip().lower()
        if database_name not in {"mysql"}:
            raise CommonToolsError("数据库仅支持 mysql")
        sql = str(sql or "").strip()
        if not sql:
            raise CommonToolsError("SQL 不能为空")
        try:
            statements = transpile(
                sql,
                read=database_name,
                write=database_name,
                pretty=True,
                error_level=ErrorLevel.RAISE,
            )
        except SqlglotError as exc:
            message = str(exc).replace("\x1b[4m", "").replace("\x1b[0m", "")
            raise CommonToolsError(f"SQL 格式化失败：{message}") from exc
        formatted_statements = [statement.strip() for statement in statements if statement.strip()]
        formatted = ";\n\n".join(formatted_statements)
        if sql.rstrip().endswith(";"):
            formatted += ";"
        if not formatted:
            raise CommonToolsError("SQL 格式化失败：未解析出有效 SQL")
        return {"success": True, "database": database_name, "sql": formatted}

    def _audit(self, username, database_name, statement_type, sql, affected_rows, success, error_message="", audit_id=None):
        try:
            return record_sql_audit(self.orm, username, database_name, statement_type, sql, affected_rows, success, error_message, audit_id)
        except RuntimeError as exc:
            raise CommonToolsError(str(exc)) from exc

    def execute_database(self, username, is_admin, database_name, sql, confirm_write=False, page=1, include_total=False, query_id=None, *, page_count=1, page_size=_SQL_DEFAULT_PAGE_SIZE, cancellation_factory=SqlQueryCancellation):
        database_name = str(database_name or "").strip().lower()
        if database_name not in {"mysql"}:
            raise CommonToolsError("数据库仅支持 mysql")
        statement_type, normalized = self.classify_sql(sql, database_name)
        if type(page_size) is not int or not 1 <= page_size <= _SQL_DEFAULT_PAGE_SIZE:
            raise CommonToolsError(f"每页行数必须是 1 到 {_SQL_DEFAULT_PAGE_SIZE} 之间的整数")
        max_page_count = _SQL_MAX_BATCH_ROWS // page_size
        if type(page_count) is not int or not 1 <= page_count <= max_page_count:
            raise CommonToolsError(f"批量页数必须是 1 到 {max_page_count} 之间的整数，每批最多 {_SQL_MAX_BATCH_ROWS} 行")
        if page_count > 1 and statement_type not in {"select", "with"}:
            raise CommonToolsError("批量分页仅支持 SELECT 或 WITH 查询")
        if database_name == "mysql" and statement_type in {"create table", "alter"}:
            parsed = parse_one(normalized, read="mysql")
            if any(isinstance(node, exp.CheckColumnConstraint) for node in parsed.walk()):
                rows = self.mysql_client.execute_query("SELECT VERSION() AS server_version")
                if rows is None or self.mysql_client.last_error:
                    raise CommonToolsError("无法读取 MySQL 版本，已阻止执行检查约束 DDL")
                version_text = str((rows[0] or {}).get("server_version", "")) if rows else ""
                match = re.match(r"\s*(\d+)\.(\d+)\.(\d+)", version_text)
                if not match or tuple(int(part) for part in match.groups()) < (8, 0, 16):
                    raise CommonToolsError(f"当前 MySQL {version_text or '版本未知'} 不会强制检查 CHECK 约束；至少需要 MySQL 8.0.16")
        if statement_type in _WRITE_SQL:
            if statement_type != "call":
                parse_sql = (
                    self._mysql_procedure_parse_sql(normalized)
                    if database_name == "mysql" and statement_type == "create procedure"
                    else normalized
                )
                try:
                    parsed = parse_one(parse_sql, read=database_name)
                except SqlglotError as exc:
                    raise _sql_parse_error(exc) from exc
                touches_audit_table = any(
                    table.name.casefold() == SqlAudit.__tablename__.casefold()
                    for table in parsed.find_all(exp.Table)
                )
                if touches_audit_table:
                    self._audit(username, database_name, statement_type, normalized, None, False, "执行日志表不允许通过 SQL 工具修改")
                    raise CommonToolsError("执行日志表不允许修改、删除或清空")
            if not confirm_write:
                self._audit(username, database_name, statement_type, normalized, None, False, "等待用户二次确认")
                raise WriteConfirmationRequired(statement_type, normalized)
        client = self.mysql_client
        cancellation = None
        if query_id and statement_type in {"select", "with"}:
            try:
                cancellation = cancellation_factory(username, query_id)
            except ValueError as exc:
                raise CommonToolsError(str(exc)) from exc
        started = time.monotonic()
        affected_rows = None
        audit_id = self._audit(username, database_name, statement_type, normalized, None, False, "执行中")
        cancellation_started = False
        try:
            if cancellation:
                cancellation.__enter__()
                cancellation_started = True
                cancellation.check()
            if statement_type == "call":
                call_result = client.execute_operations("call_sql", [(normalized, ())], _SQL_DEFAULT_PAGE_SIZE)
                rows = call_result.get("rows") or []
                columns = list(rows[0].keys()) if rows and isinstance(rows[0], dict) else []
                affected_rows = int(call_result.get("affected_rows") or 0)
                result = {
                    "rows": [_json_safe(row) for row in rows],
                    "columns": columns,
                    "total_rows": len(rows),
                    "has_more": False,
                    "affected_rows": affected_rows,
                }
            elif statement_type in _WRITE_SQL:
                affected_rows = client.execute_update(normalized)
                error = client.last_error
                if error:
                    raise RuntimeError(str(error))
                result = {"rows": [], "columns": [], "affected_rows": int(affected_rows or 0)}
            else:
                try:
                    page = int(page)
                except (TypeError, ValueError) as exc:
                    raise CommonToolsError("页码必须是正整数") from exc
                if page < 1 or page > _SQL_MAX_PAGE:
                    raise CommonToolsError(f"页码必须在 1 到 {_SQL_MAX_PAGE} 之间")
                page_rows = min(page_count, _SQL_MAX_PAGE - page + 1) * page_size
                read_sql = self._prepare_read_sql(database_name, normalized, client, cancellation=cancellation) if statement_type in {"select", "with"} else normalized
                query_sql, max_rows = self._limit_read_sql(database_name, statement_type, read_sql, page, page_rows, page_size=page_size)
                query_with_columns = getattr(client, "execute_query_with_columns", None)
                if callable(query_with_columns):
                    if cancellation:
                        rows, columns = query_with_columns(query_sql, cancellation=cancellation)
                    else:
                        rows, columns = query_with_columns(query_sql)
                else:
                    if cancellation:
                        rows = client.execute_query(query_sql, cancellation=cancellation)
                    else:
                        rows = client.execute_query(query_sql)
                    columns = list(rows[0].keys()) if rows and isinstance(rows[0], dict) else []
                if cancellation:
                    cancellation.check()
                error = client.last_error
                if error:
                    raise RuntimeError(str(error))
                rows = rows or []
                columns = [str(column) for column in (columns or [])]
                helper_positions = [index for index, column in enumerate(columns) if column.upper() == "MYAI_DBW_RN"]
                has_more = len(rows) > page_rows
                if max_rows is not None and (page - 1) * page_size + page_rows >= max_rows:
                    has_more = False
                rows = rows[:page_rows]
                rows = [_json_safe(row) for row in rows]
                result = {"rows": rows, "columns": columns, "total_rows": len(rows), "has_more": has_more, "affected_rows": len(rows)}
                if page_size != _SQL_DEFAULT_PAGE_SIZE:
                    result["page_size"] = page_size
                if include_total and statement_type in {"select", "with"} and page == 1 and not has_more:
                    result["total_count"] = len(rows)
                elif include_total and statement_type in {"select", "with"}:
                    count_query = parse_one(read_sql, read=database_name)
                    original_offset = count_query.args.get("offset")
                    offset_value = int(original_offset.expression.this) if original_offset else 0
                    count_query.set("limit", None)
                    count_query.set("offset", None)
                    count_query.set("order", None)
                    self._unique_query_projections(count_query)
                    with_clause = count_query.args.pop("with_", None)
                    prefix = f"{with_clause.sql(dialect=database_name)} " if with_clause else ""
                    count_sql = f"{prefix}SELECT COUNT(*) AS MYAI_DBW_TOTAL FROM ({count_query.sql(dialect=database_name)}) MYAI_DBW_COUNT"
                    if cancellation:
                        totals = client.execute_query(count_sql, cancellation=cancellation)
                        cancellation.check()
                    else:
                        totals = client.execute_query(count_sql)
                    if client.last_error:
                        raise RuntimeError(str(client.last_error))
                    total = next(iter(totals[0].values())) if totals and isinstance(totals[0], dict) else totals[0][0]
                    total = max(0, int(total) - offset_value)
                    result["total_count"] = min(total, max_rows) if max_rows is not None else total

            if cancellation:
                cancellation.check()
            self._audit(username, database_name, statement_type, normalized, affected_rows, True, audit_id=audit_id)
            result.update({"success": True, "database": database_name, "statement_type": statement_type, "duration_ms": round((time.monotonic() - started) * 1000, 1)})
            return result
        except Exception as exc:
            if cancellation and cancellation.cancel_requested:
                self._audit(username, database_name, statement_type, normalized, affected_rows, False, "用户停止查询", audit_id=audit_id)
                raise SqlQueryCancelled("SQL 已停止") from exc
            error_message = str(exc)
            self._audit(username, database_name, statement_type, normalized, affected_rows, False, error_message, audit_id=audit_id)
            if isinstance(exc, CommonToolsError):
                raise
            raise CommonToolsError(f"SQL 执行失败：{error_message[:500]}") from exc
        finally:
            if cancellation_started:
                cancellation.__exit__(None, None, None)

    @staticmethod
    def _decode_key(value, encoding):
        text = str(value or "").strip()
        if encoding == "base64":
            try:
                key = base64.b64decode(text, validate=True)
            except (ValueError, binascii.Error) as exc:
                raise CommonToolsError("AES 密钥不是有效的 Base64") from exc
        elif encoding == "hex":
            try:
                key = bytes.fromhex(text)
            except ValueError as exc:
                raise CommonToolsError("AES 密钥不是有效的十六进制") from exc
        else:
            key = text.encode("utf-8")
        if len(key) not in {16, 24, 32}:
            raise CommonToolsError("AES 密钥长度必须是 16、24 或 32 字节")
        return key

    @staticmethod
    def _decode_b64(value, message):
        try:
            return base64.b64decode(str(value or ""), validate=True)
        except (ValueError, binascii.Error) as exc:
            raise CommonToolsError(message) from exc

    def aes(self, operation, mode, key, data, key_encoding="utf8", iv=""):
        operation = str(operation or "encrypt").strip().lower()
        mode = str(mode or "gcm").strip().lower()
        if operation not in {"encrypt", "decrypt"} or mode not in {"gcm", "cbc", "ecb"}:
            raise CommonToolsError("AES 操作或模式无效")
        key_bytes = self._decode_key(key, key_encoding)
        if operation == "encrypt":
            plaintext = str(data or "").encode("utf-8")
            if mode == "gcm":
                nonce = os.urandom(12)
                payload = nonce + AESGCM(key_bytes).encrypt(nonce, plaintext, None)
            elif mode == "cbc":
                iv_bytes = self._decode_b64(iv, "CBC 加密需要有效的 Base64 IV") if iv else os.urandom(16)
                if len(iv_bytes) != 16:
                    raise CommonToolsError("CBC IV 必须是 16 字节")
                padder = padding.PKCS7(algorithms.AES.block_size).padder()
                padded = padder.update(plaintext) + padder.finalize()
                encryptor = Cipher(algorithms.AES(key_bytes), modes.CBC(iv_bytes)).encryptor()
                payload = iv_bytes + encryptor.update(padded) + encryptor.finalize()
            else:
                padder = padding.PKCS7(algorithms.AES.block_size).padder()
                padded = padder.update(plaintext) + padder.finalize()
                encryptor = Cipher(algorithms.AES(key_bytes), modes.ECB()).encryptor()
                payload = encryptor.update(padded) + encryptor.finalize()
            return {"success": True, "mode": mode, "operation": operation, "output": base64.b64encode(payload).decode("ascii")}
        payload = self._decode_b64(data, "AES 解密输入必须是有效的 Base64")
        try:
            if mode == "gcm":
                if len(payload) <= 12:
                    raise CommonToolsError("GCM 密文长度无效")
                plaintext = AESGCM(key_bytes).decrypt(payload[:12], payload[12:], None)
            elif mode == "cbc":
                if len(payload) <= 16:
                    raise CommonToolsError("CBC 密文长度无效")
                decryptor = Cipher(algorithms.AES(key_bytes), modes.CBC(payload[:16])).decryptor()
                padded = decryptor.update(payload[16:]) + decryptor.finalize()
                unpadder = padding.PKCS7(algorithms.AES.block_size).unpadder()
                plaintext = unpadder.update(padded) + unpadder.finalize()
            else:
                if len(payload) == 0 or len(payload) % 16:
                    raise CommonToolsError("ECB 密文长度无效")
                decryptor = Cipher(algorithms.AES(key_bytes), modes.ECB()).decryptor()
                padded = decryptor.update(payload) + decryptor.finalize()
                unpadder = padding.PKCS7(algorithms.AES.block_size).unpadder()
                plaintext = unpadder.update(padded) + unpadder.finalize()
        except CommonToolsError:
            raise
        except Exception as exc:
            raise CommonToolsError("AES 解密失败，请检查模式、密钥或密文") from exc
        return {"success": True, "mode": mode, "operation": operation, "output": plaintext.decode("utf-8", errors="replace")}

    @staticmethod
    def _sandbox_script(code, timeout=30):
        return (
            "import builtins, json, os, resource, sys\n"
            "import inspect\n"
            f"_user_code = {json.dumps(code, ensure_ascii=False)}\n"
            "_input_data = json.load(sys.stdin)\n"
            f"resource.setrlimit(resource.RLIMIT_CPU, ({timeout}, {timeout + 1}))\n"
            "if sys.platform.startswith('linux'):\n"
            "    resource.setrlimit(resource.RLIMIT_AS, (1024 * 1024 * 1024, 1024 * 1024 * 1024))\n"
            "resource.setrlimit(resource.RLIMIT_NOFILE, (64, 64))\n"
            "_output_stream = sys.stdout\n"
            "class _LimitedStream:\n"
            "    def __init__(self, stream): self.stream, self.written = stream, 0\n"
            "    def write(self, value):\n"
            "        remaining = 50000 - self.written\n"
            "        if remaining > 0:\n"
            "            text = str(value)[:remaining]\n"
            "            self.stream.write(text)\n"
            "            self.written += len(text)\n"
            "        return len(value)\n"
            "    def flush(self): self.stream.flush()\n"
            "    def isatty(self): return False\n"
            "sys.stdout, sys.stderr = _LimitedStream(sys.stdout), _LimitedStream(sys.stderr)\n"
            "_real_import = builtins.__import__\n"
            "_blocked = " + repr(sorted(_PYTHON_BLOCKED_MODULES)) + "\n"
            "def _limited_import(name, globals=None, locals=None, fromlist=(), level=0):\n"
            "    if globals and globals.get('__name__') == '__main__' and name.split('.', 1)[0] in _blocked:\n"
            "        raise PermissionError('不允许导入系统内部或可能绕过执行隔离的模块')\n"
            "    return _real_import(name, globals, locals, fromlist, level)\n"
            "_original_print = builtins.print\n"
            "_printed = [0]\n"
            "def _limited_print(*args, **kwargs):\n"
            "    if kwargs.get('file') is not None:\n"
            "        raise PermissionError('不允许向文件写入')\n"
            "    text = kwargs.get('sep', ' ').join(map(str, args)) + kwargs.get('end', '\\n')\n"
            "    remaining = 50000 - _printed[0]\n"
            "    if remaining > 0:\n"
            "        _original_print(text[:remaining], end='')\n"
            "        _printed[0] += min(len(text), remaining)\n"
            "safe_builtins = dict(vars(builtins))\n"
            "for _name in " + repr(tuple(sorted(_PYTHON_BLOCKED_NAMES - {"globals"}))) + ":\n"
            "    safe_builtins.pop(_name, None)\n"
            "safe_builtins['__import__'] = _limited_import\n"
            "safe_builtins['print'] = _limited_print\n"
            "_realpath = os.path.realpath\n"
            "_commonpath = os.path.commonpath\n"
            "_fsdecode = os.fsdecode\n"
            "_path_like = os.PathLike\n"
            "_write_flags = os.O_WRONLY | os.O_RDWR | os.O_CREAT | os.O_TRUNC | os.O_APPEND\n"
            f"_prefixes = tuple(_realpath(path) for path in ({sys.prefix!r}, {sys.base_prefix!r}))\n"
            "def _inside(path, roots):\n"
            "    try:\n"
            "        resolved = _realpath(_fsdecode(path))\n"
            "        return any(_commonpath((resolved, root)) == root for root in roots)\n"
            "    except (TypeError, ValueError, OSError):\n"
            "        return False\n"
            "def _audit(event, args):\n"
            "    if event == 'open':\n"
            "        path = args[0] if args else None\n"
            "        mode = args[1] if len(args) > 1 else 'r'\n"
            "        flags = args[2] if len(args) > 2 and isinstance(args[2], int) else 0\n"
            "        writes = any(flag in str(mode) for flag in 'wax+') or bool(flags & _write_flags)\n"
            "        if not isinstance(path, (str, bytes, _path_like)) or writes or not _inside(path, _prefixes):\n"
            "            raise PermissionError('Python 代码不允许访问文件')\n"
            "    elif event.startswith(('socket.', 'subprocess.', 'os.system', 'os.exec', 'os.spawn', 'ctypes.')):\n"
            "        raise PermissionError('Python 代码不允许访问网络或启动系统命令')\n"
            "    elif event.startswith('os.'):\n"
            "        if event in ('os.putenv', 'os.unsetenv'):\n"
            "            return\n"
            "        if event not in ('os.listdir', 'os.scandir') or not args or not _inside(args[0], _prefixes):\n"
            "            raise PermissionError('Python 代码不允许访问文件系统')\n"
            "sys.addaudithook(_audit)\n"
            "namespace = {'__name__': '__main__', '__builtins__': safe_builtins, 'input_data': _input_data, 'json': json, 'inspect': inspect, 'output': None}\n"
            "exec(compile(_user_code, '<workflow-python>', 'exec'), namespace, namespace)\n"
            "_output_stream.write('__JXAI_OUTPUT__' + json.dumps(namespace.get('output'), ensure_ascii=False, default=str) + '\\n')\n"
        )

    @staticmethod
    def _validate_python_code(code):
        try:
            tree = ast.parse(code)
        except SyntaxError as exc:
            raise CommonToolsError(f"Python 语法错误：{exc.msg}（第 {exc.lineno} 行）") from exc
        visitor = _PythonSecurityVisitor()
        visitor.visit(tree)
        if visitor.reason:
            raise CommonToolsError(visitor.reason)

    def run_python(self, code, input_data=None, files=None, created_by=None, persist_outputs=True, timeout=None, validation_code=None, cancel_event=None):
        code = str(code or "")
        if not code.strip() or len(code) > _MAX_CODE_CHARS:
            raise CommonToolsError(f"Python 代码不能为空且不能超过 {_MAX_CODE_CHARS} 个字符")
        self._validate_python_code(str(validation_code if validation_code is not None else code))
        if files:
            raise CommonToolsError("Python代码不支持文件输入或文件操作")
        timeout = max(1, int(timeout if timeout is not None else getattr(config, "COMMON_TOOLS_PYTHON_TIMEOUT", 30)))
        input_payload = input_data if input_data is not None else {}
        try:
            json_input = json.dumps(input_payload, ensure_ascii=False)
        except (TypeError, ValueError) as exc:
            raise CommonToolsError("Python 入参必须是可序列化 JSON") from exc
        if len(json_input) > 100000:
            raise CommonToolsError("Python 入参不能超过 100000 个字符")
        if cancel_event and cancel_event.is_set():
            raise CommonToolsError("Python 执行已取消")
        with tempfile.TemporaryDirectory(prefix="jxai-common-tools-") as directory:
            command = [sys.executable, "-I", "-B", "-c", self._sandbox_script(code, timeout)]
            started = time.monotonic()
            process = subprocess.Popen(
                command, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                text=True, encoding="utf-8", cwd=directory, env={}, start_new_session=True,
            )
            deadline = started + timeout
            pending_input = json_input
            while True:
                if cancel_event and cancel_event.is_set():
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    process.communicate()
                    raise CommonToolsError("Python 执行已取消")
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    try:
                        os.killpg(process.pid, signal.SIGKILL)
                    except ProcessLookupError:
                        pass
                    process.communicate()
                    raise CommonToolsError(f"Python 执行超时（限制 {timeout} 秒）")
                try:
                    stdout, stderr = process.communicate(pending_input, timeout=min(0.2, remaining))
                    break
                except subprocess.TimeoutExpired:
                    pending_input = None
            if process.returncode == -signal.SIGXCPU:
                raise CommonToolsError(f"Python 执行超时（限制 {timeout} 秒）")
            stdout = stdout[-_MAX_OUTPUT_CHARS:]
            stderr = stderr[-_MAX_OUTPUT_CHARS:]
            if process.returncode != 0:
                raise CommonToolsError(f"Python 执行失败：{stderr.strip() or '容器返回非零状态'}")
            marker = "__JXAI_OUTPUT__"
            output = None
            visible_stdout = stdout
            if marker in stdout:
                visible_stdout, encoded = stdout.rsplit(marker, 1)
                try:
                    output = json.loads(encoded.strip())
                except ValueError:
                    output = encoded.strip()
            return {
                "success": True,
                "output": _json_safe(output),
                "stdout": visible_stdout[-_MAX_OUTPUT_CHARS:],
                "stderr": stderr,
                "files": [],
                "duration_ms": round((time.monotonic() - started) * 1000, 1),
            }
