"""Native streamed MySQL reads with bounded, off-loop CSV file operations."""
import csv
import asyncio
import io
import re
import tempfile

from sqlglot import exp, parse_one

from client.async_mysql_client import get_async_mysql_client
from models.database_workbench import actions
from models.database_workbench.async_service import AsyncDatabaseWorkbenchService
from models.database_workbench.service import DatabaseWorkbenchError, DatabaseWorkbenchService
from utils.async_boundary import call_service, await_complete


class _CSVOutput:
    def __init__(self):
        self.output = tempfile.SpooledTemporaryFile(max_size=1024 * 1024, mode='w+b')
        try:
            self.text = io.TextIOWrapper(self.output, encoding='utf-8-sig', newline='')
        except BaseException:
            self.output.close()
            raise
        self.writer = csv.writer(self.text)

    def write(self, rows):
        self.writer.writerows(rows)

    def finish(self):
        self.text.flush()
        self.text.detach()
        self.output.seek(0)
        return self.output

    def close(self):
        try:
            self.text.close()
        except (ValueError, OSError):
            pass
        self.output.close()


async def _open_output():
    creation = asyncio.create_task(call_service(_CSVOutput))
    try:
        return await asyncio.shield(creation)
    except asyncio.CancelledError:
        try:
            await await_complete(creation)
        finally:
            if creation.done() and not creation.cancelled() and creation.exception() is None:
                await await_complete(call_service(creation.result().close))
        raise


async def _prepare(source, database, table, sql, view):
    if source.source:
        from models.storage.business_sql import validate_select
        if table or view:
            source._table(table or view)
        else:
            validate_select(sql, source.source)
    return await source._operate(database, lambda native: actions._prepare_export_query(native, database, table, sql, view))


async def _audit(source, username, database, sql, count, success, error='', audit_id=None, status='导出中'):
    return await source._operate(database, lambda native: native._audit(username, database, 'select', sql, count, success,
                                                                      error or (status if audit_id is None else ''), audit_id))


async def probe_export_data(username, database, table=None, sql=None, view=None, *, source=None):
    if str(database or '').strip().lower() != 'mysql':
        return await call_service(lambda: actions.probe_export_data(DatabaseWorkbenchService(), username, database, table, sql, view))
    source = source or AsyncDatabaseWorkbenchService()
    database, sql, limited = await _prepare(source, database, table, sql, view)
    if not limited:
        return {'rows': None, 'truncated': False}
    parsed = parse_one(sql, read=database)
    probe_sql = exp.select(exp.Count(this=exp.Star())).from_(parsed.subquery('_dbw_export_probe')).sql(dialect=database)
    audit_id = await _audit(source, username, database, probe_sql, None, False, status='导出行数检查中')
    try:
        rows = await (source.mysql or await get_async_mysql_client()).execute_query(probe_sql)
        count = int(next(iter(rows[0].values()))) if rows else 0
        await _audit(source, username, database, probe_sql, count, True, audit_id=audit_id)
        return {'rows': count, 'truncated': count > actions.MAX_TABLE_EXPORT_ROWS}
    except BaseException as exc:
        await await_complete(_audit(source, username, database, probe_sql, None, False, str(exc)[:400], audit_id))
        if isinstance(exc, Exception) and not isinstance(exc, DatabaseWorkbenchError):
            raise DatabaseWorkbenchError(f'CSV 导出行数检查失败：{str(exc)[:400]}') from exc
        raise


async def export_data(username, database, table=None, sql=None, view=None, *, source=None):
    if str(database or '').strip().lower() != 'mysql':
        return await call_service(lambda: actions.export_data(DatabaseWorkbenchService(), username, database, table, sql, view))
    source = source or AsyncDatabaseWorkbenchService()
    database, sql, limited = await _prepare(source, database, table, sql, view)
    output = await _open_output()
    audit_id, count, truncated = None, 0, False
    try:
        audit_id = await _audit(source, username, database, sql, None, False)
        mysql = source.mysql or await get_async_mysql_client()
        async with mysql.stream_query(sql) as (columns, rows):
            await call_service(output.write, [columns])
            batch = []
            async for row in rows:
                if limited and count >= actions.MAX_TABLE_EXPORT_ROWS:
                    truncated = True
                    continue
                batch.append([value.hex() if isinstance(value, bytes) else value for value in row])
                count += 1
                if len(batch) == 1000:
                    await call_service(output.write, batch)
                    batch = []
            if batch:
                await call_service(output.write, batch)
        file = await call_service(output.finish)
        await _audit(source, username, database, sql, count, True, audit_id=audit_id)
        name = re.sub(r'[^\w.-]', '_', str(table or view or 'query-result'))[:100] or 'export'
        return {'file': file, 'filename': name + '.csv', 'rows': count, 'truncated': truncated}
    except BaseException as exc:
        await await_complete(call_service(output.close))
        if audit_id is not None:
            await await_complete(_audit(source, username, database, sql, count, False, str(exc)[:400], audit_id))
        if isinstance(exc, Exception) and not isinstance(exc, DatabaseWorkbenchError):
            raise DatabaseWorkbenchError(f'CSV 导出失败：{str(exc)[:400]}') from exc
        raise
