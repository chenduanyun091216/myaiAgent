"""Explicit native Redis calls for audited SQLAlchemy run_sync algorithms."""
from sqlalchemy.util.concurrency import await_only

from client.redis_client import get_async_redis


class RedisBridge:
    def __init__(self, client=None):
        self.client = client

    async def _call(self, method, *args, **kwargs):
        client = self.client if self.client is not None else await get_async_redis()
        return await getattr(client, method)(*args, **kwargs)

    def get(self, *args):
        return await_only(self._call('get', *args))

    def set(self, *args, **kwargs):
        return await_only(self._call('set', *args, **kwargs))

    def setex(self, *args):
        return await_only(self._call('setex', *args))

    def setnx(self, *args):
        return await_only(self._call('setnx', *args))

    def eval(self, *args):
        return await_only(self._call('eval', *args))

    def delete(self, *args):
        return await_only(self._call('delete', *args))
