"""Managed native Redis cancellation watcher for one online MySQL request."""
import asyncio

from sqlalchemy.util.concurrency import await_only

from client.redis_client import get_async_redis
from common_tools import query_cancellation as legacy
from utils.async_boundary import await_complete, run_sync_complete

_active = {}


class AsyncSqlQueryCancellation:
    def __init__(self, username, query_id):
        self.username = str(username or '')
        self.query_id = legacy._validate_query_id(query_id)
        self.key = legacy.query_cancel_key(self.username, self.query_id)
        self.registry_key = (asyncio.get_running_loop(), self.username, self.query_id)
        self.cancel_requested = False
        self.operation_task = None
        self.worker = None

    def __enter__(self):
        if self.registry_key in _active:
            raise RuntimeError('查询停止标识重复')
        _active[self.registry_key] = self
        self.worker = asyncio.create_task(self._watch())
        return self

    def __exit__(self, *_args):
        await_only(await_complete(self.aclose()))

    def request_local_cancel(self):
        self.cancel_requested = True
        if self.operation_task is not None:
            self.operation_task.cancel()

    async def acheck(self):
        if not self.cancel_requested:
            try:
                client = await get_async_redis(required=True)
                if await client.get(self.key):
                    self.cancel_requested = True
            except Exception:
                pass  # Same optional watcher semantics as the sync path.
        if self.cancel_requested:
            raise legacy.SqlQueryCancelled('SQL 已停止')

    def check(self):
        await_only(self.acheck())

    async def _watch(self):
        while True:
            await asyncio.sleep(0.1)
            try:
                await self.acheck()
            except legacy.SqlQueryCancelled:
                self.request_local_cancel()
                return

    async def aclose(self):
        if self.worker is not None:
            self.worker.cancel()
            await asyncio.gather(self.worker, return_exceptions=True)
            self.worker = None
        if _active.get(self.registry_key) is self:
            _active.pop(self.registry_key)
        try:
            await (await get_async_redis(required=True)).delete(self.key)
        except Exception:
            pass


def _request_legacy_local_cancel(username, query_id):
    with legacy._ACTIVE_LOCK:
        active = legacy._ACTIVE_QUERIES.get((str(username or ''), query_id))
    if active is not None:
        active.request_local_cancel()
        return True
    return False


async def request_query_cancellation(username, query_id):
    query_id = legacy._validate_query_id(query_id)
    key = legacy.query_cancel_key(username, query_id)
    active = _active.get((asyncio.get_running_loop(), str(username or ''), query_id))
    if active is not None:
        active.request_local_cancel()
    legacy_active = await run_sync_complete(_request_legacy_local_cancel, username, query_id)
    try:
        await (await get_async_redis(required=True)).set(key, '1', ex=legacy._CANCEL_TTL)
    except Exception as exc:
        if active is None and not legacy_active:
            raise legacy.QueryCancellationUnavailable('无法发送停止信号，SQL 仍在执行') from exc
    return True
