"""Per-loop, versioned MySQL pools for authorized business data sources."""

from contextlib import asynccontextmanager
from dataclasses import dataclass

from client.async_mysql_client import AsyncMySQLClient
from client.async_resources import async_resource_scope
from models.manager.connections import resolve_application_source, resolve_data_source
from utils.async_boundary import await_complete, call_service


@dataclass
class PoolEntry:
    client: AsyncMySQLClient
    users: int = 0


@asynccontextmanager
async def business_mysql(source_id, *, user, purpose, application=None):
    async with async_resource_scope(kind='business-query') as resources:
        if application is not None:
            if purpose != 'nl2sql' or application.get('sql_data_source_id') != source_id:
                raise PermissionError('嵌入应用无权使用此数据源')
            source = await call_service(resolve_application_source, application)
        else:
            source = await call_service(resolve_data_source, source_id, user=user, purpose=purpose)
        settings = source.settings
        key = (source.id, source.version)
        async with resources.mysql_lock:
            entries = resources.business_mysql
            expired = [old for old, entry in entries.items() if entry.users == 0 and old[0] == source.id and old != key]
            for old in expired:
                await await_complete(entries.pop(old).client.aclose())
            entry = entries.get(key)
            if entry is None:
                if len(entries) >= 16:
                    idle = next((old for old, item in entries.items() if item.users == 0), None)
                    if idle is None:
                        raise RuntimeError('业务数据库连接池已满，请稍后重试')
                    await await_complete(entries.pop(idle).client.aclose())
                client = await AsyncMySQLClient.create(host=settings['host'], port=settings['port'],
                                                       db=settings['schema'], user=settings['username'],
                                                       password=source.secret, charset='utf8mb4')
                entry = entries[key] = PoolEntry(client)
            entries.move_to_end(key)
            entry.users += 1
        try:
            yield entry.client, source
        finally:
            # Updates are confined to this loop. An in-flight query retains its
            # original version until it completes, including cancellation.
            entry.users -= 1
