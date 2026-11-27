"""Persist SQL execution attempts before touching the target database."""
from sqlalchemy import bindparam, insert, update

from .entities import SqlAudit


def record_sql_audit(orm, username, database, statement_type, sql, affected_rows, success, error_message="", audit_id=None):
    table = SqlAudit.__table__
    values = {
        "username": bindparam("p0"), "database_name": bindparam("p1"),
        "statement_type": bindparam("p2"), "sql_text": bindparam("p3"),
        "affected_rows": bindparam("p4"), "success": bindparam("p5"),
        "error_message": bindparam("p6"),
    }
    params = (str(username or "")[:64], database, statement_type[:16], str(sql), affected_rows, int(bool(success)), str(error_message or "")[:1000])
    if audit_id is None:
        result = orm.execute_insert(insert(table).values(**values), params)
    else:
        result = orm.execute_update(update(table).where(table.c.id == bindparam("p7")).values(**values), params + (audit_id,))
    if orm.last_error or result is None or not result:
        raise RuntimeError("SQL 执行日志写入失败，请检查日志数据库；不要直接重复执行写操作")
    return result if audit_id is None else audit_id
