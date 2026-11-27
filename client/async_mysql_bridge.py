"""Operation-local facade for audited SQL-only legacy domain algorithms.

Only use inside AsyncSession.run_sync. All wire IO uses the native driver;
the legacy last_error contract is local to this one operation, never shared.
"""
import asyncio

from sqlalchemy.util.concurrency import await_only


class MySQLBridge:
    def __init__(self, client, source=None):
        self.client = client
        self.source = source
        self.last_error = None

    async def _run(self, method, args, kwargs, cancellation):
        if cancellation is not None:
            await cancellation.acheck()
            cancellation.operation_task = asyncio.current_task()
        try:
            return await method(*args, **kwargs)
        except asyncio.CancelledError:
            if cancellation is not None and cancellation.cancel_requested:
                from common_tools.query_cancellation import SqlQueryCancelled
                raise SqlQueryCancelled('SQL 已停止') from None
            raise
        finally:
            if cancellation is not None:
                cancellation.operation_task = None

    def _call(self, method, *args, cancellation=None, fallback=None, **kwargs):
        self.last_error = None
        try:
            return await_only(self._run(method, args, kwargs, cancellation))
        except Exception as exc:
            self.last_error = exc
            return fallback

    def execute_query(self, sql, params=None, cancellation=None):
        return self._call(self.client.execute_query, sql, params, cancellation=cancellation)

    def execute_query_with_columns(self, sql, params=None, cancellation=None):
        return self._call(self.client.execute_query_with_columns, sql, params, cancellation=cancellation, fallback=(None, []))

    def execute_update(self, sql, params=None):
        if self.source:
            from models.storage.business_sql import validate_statement
            validate_statement(sql, self.source, ddl=True)
        return self._call(self.client.execute_update, sql, params, fallback=0)

    def execute_operations(self, operation, statements, max_rows, cancelled=None, validate_result=None):
        # Legacy execute_operations raises errors directly; unlike single SQL
        # statements it must never translate a failed transaction into zero.
        if self.source:
            for statement, _ in statements:
                # These statements originate from the workbench itself. Replace its
                # bound-value markers before inspecting the table references.
                from models.storage.business_sql import validate_generated_sql
                validate_generated_sql(statement, self.source, ddl=True)
        return await_only(self.client.execute_operations(operation, statements, max_rows, cancelled, validate_result))
