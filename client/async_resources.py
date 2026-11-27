"""Explicit resources for a Web lifespan or one background execution loop."""
import asyncio
import logging
import os
from collections import OrderedDict
from contextlib import asynccontextmanager
from http.cookiejar import CookieJar, DefaultCookiePolicy

import httpx
from utils.async_boundary import await_complete, run_sync_complete

logger = logging.getLogger(__name__)
_resources = {}


class _RejectCookies(DefaultCookiePolicy):
    def set_ok(self, cookie, request):
        return False


class AsyncResources:
    def __init__(self, kind='web'):
        self.kind = kind
        self._owner = (os.getpid(), asyncio.get_running_loop())
        self._http = {}
        self._http_lock = asyncio.Lock()
        self._ssl_context = None
        self.redis = None
        self.redis_failure_until = 0.0
        self.redis_lock = asyncio.Lock()
        self.database = None
        self.mysql = None
        self.business_mysql = OrderedDict()
        self.mysql_lock = asyncio.Lock()
        self.notifications = None
        self.app_config_cache = {'ts': 0.0, 'loaded_at': 0.0, 'value': None, 'generation': -1}
        self.app_config_lock = asyncio.Lock()
        self.chat_config_cache = {'ts': 0.0, 'cfg': None, 'generation': -1}
        self.chat_config_lock = asyncio.Lock()
        self.toolkit_databases = OrderedDict()
        self.toolkit_database_lock = asyncio.Lock()
        self.nl2sql_table_vectors = None
        self.sql_agents = OrderedDict()
        self.sql_agent_lock = asyncio.Lock()
        self.sql_search_slots = asyncio.Semaphore(max(1, int(os.getenv('SQL_AGENT_MAX_WORKERS', '2'))))
        self._close_task = None
        self._closed = False

    def check_owner(self):
        if self._owner != (os.getpid(), asyncio.get_running_loop()):
            raise RuntimeError('Async resources belong to another process or event loop')
        if self._closed:
            raise RuntimeError('Async resources are closed')

    async def http_client(self, purpose, *, transport=None):
        self.check_owner()
        async with self._http_lock:
            self.check_owner()
            if purpose not in self._http:
                if self._ssl_context is None:
                    # HTTPX's default SSL factory reads certificate files. Load
                    # those off-loop, then create the network client on its loop.
                    self._ssl_context = await run_sync_complete(httpx.create_ssl_context)
                self.check_owner()
                options = {} if transport is None else {'transport': transport}
                self._http[purpose] = httpx.AsyncClient(
                    verify=self._ssl_context, cookies=CookieJar(policy=_RejectCookies()),
                    limits=httpx.Limits(max_connections=20, max_keepalive_connections=10),
                    timeout=30.0, follow_redirects=False, **options,
                )
        return self._http[purpose]

    async def aclose(self):
        if self._closed:
            return
        self.check_owner()
        async def close_all():
            async def close(resource):
                try:
                    await resource.aclose()
                except Exception as exc:
                    # Avoid logging connection strings from driver exceptions.
                    logger.error('Failed to close async resource %s: %s', type(resource).__name__, type(exc).__name__)

            if self.kind == 'web':
                from models.wichat.realtime import stop_realtime
                try:
                    await stop_realtime()
                except Exception as exc:
                    logger.error('Failed to stop WiChat subscription: %s', type(exc).__name__)
            if self.notifications is not None:
                try:
                    await self.notifications.aclose()
                except Exception as exc:
                    logger.error('Failed to stop WiChat notifications: %s', type(exc).__name__)
            # HTTP stream cleanup can still persist usage. Snapshot database
            # and Redis pools only after those dependents have finished.
            for resource in reversed(tuple(self._http.values())):
                await close(resource)
            resources = []
            if self.redis is not None:
                resources.append(self.redis)
            if self.database is not None:
                resources.append(self.database)
            if self.mysql is not None:
                resources.append(self.mysql)
            resources.extend(entry.client for entry in self.business_mysql.values())
            self.business_mysql.clear()
            for resource in reversed(resources):
                await close(resource)
            self.toolkit_databases.clear()
            self.sql_agents.clear()
        if self._close_task is None:
            self._close_task = asyncio.create_task(close_all())
        try:
            await await_complete(self._close_task)
        finally:
            self._closed = self._close_task.done()


def current_resources():
    return _resources.get((os.getpid(), asyncio.get_running_loop()))


@asynccontextmanager
async def async_resource_scope(*, kind='web'):
    existing = current_resources()
    if existing is not None:
        yield existing
        return
    resources = AsyncResources(kind=kind)
    _resources[resources._owner] = resources
    try:
        yield resources
    finally:
        try:
            await resources.aclose()
        finally:
            _resources.pop(resources._owner, None)


@asynccontextmanager
async def async_http_client(purpose, *, timeout=30.0):
    # Standalone async callers own a short scope. Web and workflow callers enter
    # the scope at lifespan/execution boundaries and reuse the same pool.
    resources = current_resources()
    if resources is not None:
        yield await resources.http_client(purpose)
    else:
        # Do not publish an ad-hoc caller's scope to unrelated concurrent tasks.
        context = await run_sync_complete(httpx.create_ssl_context)
        async with httpx.AsyncClient(timeout=timeout, verify=context, cookies=CookieJar(policy=_RejectCookies())) as client:
            yield client
