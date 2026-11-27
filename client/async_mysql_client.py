"""Native external-MySQL connections, separate from business ORM Sessions."""
import asyncio
import os
import logging
from contextlib import asynccontextmanager

import aiomysql

from config import config
from client.mysql_client import MYSQL_CHARSET
from client.query_columns import unique_column_names
from utils.async_boundary import await_complete

logger = logging.getLogger(__name__)


class AsyncMySQLClient:
    def __init__(self, pool, options):
        self.pool = pool
        self.options = options
        self._owner = (os.getpid(), asyncio.get_running_loop())
        self._control_slot = asyncio.Semaphore(1)
        self._closed = False

    @classmethod
    async def create(cls, **options):
        pool = await aiomysql.create_pool(minsize=0, maxsize=1, pool_recycle=1800,
                                         autocommit=True, connect_timeout=5, **options)
        return cls(pool, options)

    def check_owner(self):
        if self._owner != (os.getpid(), asyncio.get_running_loop()):
            raise RuntimeError('MySQL pool belongs to another process or event loop')
        if self._closed:
            raise RuntimeError('MySQL pool is closed')

    async def execute_query_with_columns(self, sql, params=None):
        async with self.connection() as connection:
            async with asyncio.timeout(float(os.getenv('MYAI_MYSQL_IO_TIMEOUT', '60'))):
                async with connection.cursor(aiomysql.Cursor) as cursor:
                    await cursor.execute(sql, params)
                    columns = unique_column_names(item[0] for item in (cursor.description or ()))
                    rows = await cursor.fetchall()
                    return [dict(zip(columns, row)) for row in rows], columns

    @asynccontextmanager
    async def stream_query(self, sql, params=None):
        async with self.connection() as connection:
            async with asyncio.timeout(float(os.getenv('MYAI_MYSQL_IO_TIMEOUT', '60'))):
                cursor = await connection.cursor(aiomysql.SSCursor)
                exhausted = False
                interrupted = False
                try:
                    await cursor.execute(sql, params)
                    columns = [item[0] for item in (cursor.description or ())]

                    async def rows():
                        nonlocal exhausted
                        while True:
                            batch = await cursor.fetchmany(1000)
                            if not batch:
                                exhausted = True
                                return
                            for row in batch:
                                yield row

                    yield columns, rows()
                except (asyncio.CancelledError, TimeoutError):
                    interrupted = True
                    raise
                finally:
                    if interrupted:
                        pass  # connection() performs the one server cancel.
                    elif exhausted:
                        await cursor.close()
                    elif not connection.closed:
                        # SSCursor.close drains unread server output. Discard
                        # instead, while we still own the server connection ID.
                        await await_complete(self._cancel_and_close(connection, connection.thread_id()))

    async def execute_query(self, sql, params=None):
        async with self.connection() as connection:
            async with asyncio.timeout(float(os.getenv('MYAI_MYSQL_IO_TIMEOUT', '60'))):
                async with connection.cursor(aiomysql.DictCursor) as cursor:
                    await cursor.execute(sql, params)
                    return list(await cursor.fetchall())

    async def execute_update(self, sql, params=None):
        async with self.connection() as connection:
            async with asyncio.timeout(float(os.getenv('MYAI_MYSQL_IO_TIMEOUT', '60'))):
                async with connection.cursor() as cursor:
                    affected = await cursor.execute(sql, params)
                await connection.commit()
                return affected

    async def execute_operations(self, operation, statements, max_rows, cancelled=None, validate_result=None):
        def check_cancelled():
            if cancelled is not None and cancelled.is_set():
                raise RuntimeError('数据库节点已取消或超时，事务已回滚')

        async with self.connection() as connection:
            async with asyncio.timeout(float(os.getenv('MYAI_MYSQL_IO_TIMEOUT', '60'))):
                try:
                    check_cancelled()
                    await connection.begin()
                    results = []
                    for sql, params in statements:
                        check_cancelled()
                        async with connection.cursor(aiomysql.DictCursor) as cursor:
                            if operation == 'procedure':
                                await cursor.callproc(sql, params)
                            else:
                                await cursor.execute(sql, params)
                            sets, affected = [], 0
                            while True:
                                if cursor.description:
                                    sets.append(list(await cursor.fetchmany(max_rows)))
                                else:
                                    affected += max(0, cursor.rowcount)
                                if not await cursor.nextset():
                                    break
                            rows = sets[-1] if sets else []
                            results.append({'rows': rows, 'row_count': len(rows), 'affected_rows': affected, 'result_sets': sets})
                    last = results[-1]
                    affected = sum(item['affected_rows'] for item in results)
                    result = {'rows': last['rows'], 'row_count': last['row_count'], 'affected_rows': affected,
                              'results': results, 'result_sets': [rows for item in results for rows in item['result_sets']],
                              'value': last['rows'] if operation in {'query', 'procedure'} else affected}
                    if validate_result is not None:
                        validate_result(result)
                    check_cancelled()
                    await connection.commit()
                    return result
                except asyncio.CancelledError:
                    # connection() owns server cancellation and disposal; do
                    # not issue rollback over an interrupted wire protocol.
                    raise
                except TimeoutError:
                    raise
                except BaseException:
                    await await_complete(connection.rollback())
                    raise

    async def _cancel_and_close(self, connection, thread_id):
        control = None
        try:
            # The operation still owns this connection. It cannot be reused
            # while its server query is being cancelled by the control socket.
            async with self._control_slot, asyncio.timeout(5):
                control = await aiomysql.connect(autocommit=True, connect_timeout=5, **self.options)
                async with control.cursor() as cursor:
                    await cursor.execute('KILL QUERY %s', (thread_id,))
        except (aiomysql.Error, TimeoutError) as exc:
            # Losing the client connection is never treated as SQL completion.
            # No operation is replayed, and the connection is always discarded.
            logger.warning('MySQL server cancellation could not be confirmed: %s', type(exc).__name__)
        finally:
            connection.close()
            if control is not None:
                try:
                    await control.ensure_closed()
                except Exception as exc:
                    control.close()
                    logger.warning('MySQL control connection cleanup failed: %s', type(exc).__name__)

    @asynccontextmanager
    async def connection(self):
        self.check_owner()
        async with asyncio.timeout(5):
            connection = await self.pool.acquire()
        thread_id = connection.thread_id()
        try:
            yield connection
        except (asyncio.CancelledError, TimeoutError):
            await await_complete(self._cancel_and_close(connection, thread_id))
            raise
        except BaseException:
            connection.close()
            raise
        finally:
            await self.pool.release(connection)

    async def aclose(self):
        if not self._closed:
            self.check_owner()
            self._closed = True
            self.pool.close()
            await self.pool.wait_closed()


async def get_async_mysql_client():
    from client.async_resources import current_resources

    resources = current_resources()
    if resources is None:
        raise RuntimeError('Async MySQL requires an application/execution resource scope')
    resources.check_owner()
    async with resources.mysql_lock:
        if resources.mysql is None:
            resources.mysql = await AsyncMySQLClient.create(
                host=config.MYSQL_HOST, port=config.MYSQL_PORT, user=config.MYSQL_USER,
                password=config.MYSQL_PASSWORD, db=config.MYSQL_DATABASE, charset=MYSQL_CHARSET,
            )
    return resources.mysql
