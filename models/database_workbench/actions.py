"""Table context actions and complete CSV exports, separate from metadata editing."""
import csv
import io
import re
import tempfile

from config import config
from sqlglot import exp, parse_one
from sqlglot.errors import SqlglotError

from common_tools.entities import SqlAudit
from common_tools.service import CommonToolsError, CommonToolsService, WriteConfirmationRequired
from models.database_workbench.service import DatabaseWorkbenchError

MAX_TABLE_EXPORT_ROWS = 20_000


class MysqlProcedureReplaceError(DatabaseWorkbenchError):
    def __init__(self, message, restored, recovery_ddl):
        super().__init__(message)
        self.restored = restored
        self.recovery_ddl = recovery_ddl


def change_table(source, tools, username, is_admin, database, table, action, new_name=None, confirm=False, object_type='TABLE'):
    database = source._database(database)
    table = str(table or '').strip()
    new_name = str(new_name or '').strip()
    object_type = str(object_type or 'TABLE').strip().upper()
    if object_type == 'BASE TABLE':
        object_type = 'TABLE'
    if action not in {'drop', 'rename'} or object_type not in {'TABLE', 'VIEW', 'PROCEDURE', 'FUNCTION'}:
        raise DatabaseWorkbenchError('数据库对象操作类型无效')
    if action == 'rename' and object_type != 'TABLE':
        raise DatabaseWorkbenchError('仅支持重命名表')
    if table.casefold() == SqlAudit.__tablename__.casefold() or (action == 'rename' and new_name.casefold() == SqlAudit.__tablename__.casefold()):
        raise DatabaseWorkbenchError('执行日志表不允许修改或删除')
    quoted = source._quote_identifier(database, table)
    if object_type == 'TABLE':
        exists = source._table_exists(database, table)
        if not exists:
            raise DatabaseWorkbenchError('表不存在或已被删除，请刷新对象列表')
    elif object_type == 'VIEW':
        exists = source._view_exists(database, table)
        if not exists:
            raise DatabaseWorkbenchError('视图不存在或已被删除，请刷新对象列表')
    else:
        listed = source.list_objects(database).get('routines', [])
        exists = any(
            str(item.get('name') or '').casefold() == table.casefold()
            and str(item.get('type') or '').upper() == object_type
            for item in listed
        )
        if not exists:
            raise DatabaseWorkbenchError('过程或函数不存在或已被删除，请刷新对象列表')
    if action == 'rename':
        if not new_name or new_name == table:
            raise DatabaseWorkbenchError('请输入不同的新表名')
        maximum = 64
        length = len(new_name)
        unit = '字符'
        if length > maximum:
            raise DatabaseWorkbenchError(f'表名长度不能超过 {maximum} 个{unit}')
        sql = f'ALTER TABLE {quoted} RENAME TO {source._quote_identifier(database, new_name)}'
    else:
        sql = f'DROP {object_type} {quoted}'
    return tools.execute_database(username, is_admin, database, sql, confirm)


def replace_mysql_procedure(source, tools, username, is_admin, database, name, sql, confirm=False):
    database = source._database(database)
    name = str(name or '').strip()
    if database != 'mysql' or not name:
        raise DatabaseWorkbenchError('仅支持替换有效的 MySQL 存储过程')
    if name.casefold() == SqlAudit.__tablename__.casefold():
        raise DatabaseWorkbenchError('执行日志表不允许修改或删除')

    try:
        statement_type, normalized = CommonToolsService.classify_sql(sql, database)
        parse_sql = CommonToolsService._mysql_procedure_parse_sql(normalized)
        statement = parse_one(parse_sql, read=database)
    except (CommonToolsError, SqlglotError) as exc:
        raise DatabaseWorkbenchError(str(exc)) from exc
    if statement_type != 'create procedure' or statement.args.get('replace'):
        raise DatabaseWorkbenchError('请提供单条 CREATE PROCEDURE 脚本；MySQL 不支持 CREATE OR REPLACE PROCEDURE')
    target = statement.this.args.get('this') if isinstance(statement.this, exp.UserDefinedFunction) else None
    if not isinstance(target, exp.Table) or target.name.casefold() != name.casefold():
        raise DatabaseWorkbenchError('脚本中的过程名称必须与当前对象名称一致')
    schema = target.db
    if schema and schema.casefold() != str(source.mysql_schema).casefold():
        raise DatabaseWorkbenchError('脚本中的数据库必须与当前 MySQL 默认库一致')

    original = source.get_object(database, name, 'PROCEDURE').get('ddl')
    if not str(original or '').strip():
        raise DatabaseWorkbenchError('无法读取当前存储过程定义，已取消保存')
    drop_sql = f'DROP PROCEDURE {source._quote_identifier(database, name)}'
    if not confirm:
        try:
            tools.execute_database(username, is_admin, database, drop_sql, False)
        except WriteConfirmationRequired:
            raise
        raise DatabaseWorkbenchError('存储过程替换需要二次确认')

    tools.execute_database(username, is_admin, database, drop_sql, True)
    try:
        return tools.execute_database(username, is_admin, database, normalized, True)
    except Exception as create_error:
        try:
            tools.execute_database(username, is_admin, database, original, True)
        except Exception as restore_error:
            raise MysqlProcedureReplaceError(
                f'新过程创建失败，自动恢复原过程也失败：{restore_error}', False, original,
            ) from create_error
        raise MysqlProcedureReplaceError(
            f'新过程创建失败；旧过程已自动恢复：{create_error}', True, original,
        ) from create_error


def _prepare_export_query(source, database, table=None, sql=None, view=None):
    database = source._database(database)
    limit_table_export = bool(table or view)
    if sum(bool(value) for value in (table, view, sql)) > 1:
        raise DatabaseWorkbenchError('表名、视图名和查询 SQL 只能选择一项')
    if table:
        if not source._table_exists(database, table):
            raise DatabaseWorkbenchError('表不存在或已被删除')
        sql = f'SELECT * FROM {source._quote_identifier(database, table)}'
    elif view:
        if not source._view_exists(database, view):
            raise DatabaseWorkbenchError('视图不存在或已被删除')
        sql = f'SELECT * FROM {source._quote_identifier(database, view)}'
    try:
        kind, sql = CommonToolsService.classify_sql(sql, database)
        parsed = parse_one(sql, read=database)
    except (CommonToolsError, SqlglotError) as exc:
        raise DatabaseWorkbenchError(str(exc)) from exc
    if kind not in {'select', 'with'} or not isinstance(parsed, exp.Query) or any(
        isinstance(node, (exp.DML, exp.DDL, exp.Into, exp.Lock)) for node in parsed.walk()
    ):
        raise DatabaseWorkbenchError('导出仅支持单条只读 SELECT/WITH 查询')
    if limit_table_export:
        sql = parsed.limit(MAX_TABLE_EXPORT_ROWS + 1).sql(dialect=database)
    return database, sql, limit_table_export


def probe_export_data(source, username, database, table=None, sql=None, view=None):
    database, sql, limit_table_export = _prepare_export_query(source, database, table, sql, view)
    if not limit_table_export:
        return {'rows': None, 'truncated': False}
    parsed = parse_one(sql, read=database)
    probe = exp.select(exp.Count(this=exp.Star())).from_(parsed.subquery('_dbw_export_probe'))
    probe_sql = probe.sql(dialect=database)
    audit_id = source._audit(username, database, 'select', probe_sql, None, False, '导出行数检查中')
    try:
        with source._client(database).stream_query(probe_sql) as (_, rows):
            row = next(iter(rows), (0,))
        count = int(row[0] if not isinstance(row, dict) else next(iter(row.values())))
        source._audit(username, database, 'select', probe_sql, count, True, audit_id=audit_id)
        return {'rows': count, 'truncated': count > MAX_TABLE_EXPORT_ROWS}
    except BaseException as exc:
        source._audit(username, database, 'select', probe_sql, None, False, str(exc)[:400], audit_id=audit_id)
        if isinstance(exc, Exception) and not isinstance(exc, DatabaseWorkbenchError):
            raise DatabaseWorkbenchError(f'CSV 导出行数检查失败：{str(exc)[:400]}') from exc
        raise


def export_data(source, username, database, table=None, sql=None, view=None):
    database, sql, limit_table_export = _prepare_export_query(source, database, table, sql, view)
    output = tempfile.SpooledTemporaryFile(max_size=1024 * 1024, mode='w+b')
    text = io.TextIOWrapper(output, encoding='utf-8-sig', newline='')
    audit_id = None
    count = 0
    truncated = False
    try:
        audit_id = source._audit(username, database, 'select', sql, None, False, '导出中')
        with source._client(database).stream_query(sql) as (columns, rows):
            writer = csv.writer(text)
            writer.writerow(columns)
            for row in rows:
                if limit_table_export and count >= MAX_TABLE_EXPORT_ROWS:
                    truncated = True
                    continue
                writer.writerow([value.hex() if isinstance(value, bytes) else value for value in row])
                count += 1
        text.flush()
        text.detach()
        output.seek(0)
        source._audit(username, database, 'select', sql, count, True, audit_id=audit_id)
        name = re.sub(r'[^\w.-]', '_', str(table or view or 'query-result'))[:100] or 'export'
        return {'file': output, 'filename': name + '.csv', 'rows': count, 'truncated': truncated}
    except BaseException as exc:
        try:
            if not text.closed:
                text.close()
        except (ValueError, OSError):
            pass
        output.close()
        if audit_id is not None:
            source._audit(username, database, 'select', sql, count, False, str(exc)[:400], audit_id=audit_id)
        if isinstance(exc, Exception) and not isinstance(exc, DatabaseWorkbenchError):
            raise DatabaseWorkbenchError(f'CSV 导出失败：{str(exc)[:400]}') from exc
        raise
