"""Native Redis metadata leases around the existing snapshot rules."""
import asyncio
import logging
from contextlib import contextmanager

from redis.exceptions import RedisError
from sqlalchemy.util.concurrency import await_only

from client.redis_client import get_async_redis
from client.async_redis_bridge import RedisBridge as _RedisBridge
from models.database_workbench.async_service import AsyncDatabaseWorkbenchService
from models.database_workbench.metadata_cache import MetadataCache, _RENEW, _LEASE_SECONDS
from utils.async_boundary import await_complete, call_service

logger = logging.getLogger(__name__)


class _NativeMetadataCache(MetadataCache):
    @contextmanager
    def _renew_lease(self, claim):
        async def renew():
            while True:
                await asyncio.sleep(30)
                try:
                    if not await self.redis.client.eval(_RENEW, 1, claim[0], claim[1], _LEASE_SECONDS):
                        return
                except RedisError:
                    return

        async def stop(task):
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

        task = asyncio.create_task(renew(), name='jxai-metadata-renew') if claim else None
        try:
            yield
        finally:
            if task is not None:
                await_only(await_complete(stop(task)))


async def _refresh_index(database, name, old_name=None):
    from models.database_workbench.async_ai_sql_index import AsyncAiSqlSchemaIndex
    return await AsyncAiSqlSchemaIndex().refresh_object(database, name, old_name)


class AsyncMetadataCache:
    def __init__(self, source=None):
        self.source = source or AsyncDatabaseWorkbenchService()

    async def _call(self, method, database, *args, **kwargs):
        if str(database or '').strip().lower() != 'mysql':
            from models.database_workbench.service import DatabaseWorkbenchService
            return await call_service(lambda: getattr(MetadataCache(DatabaseWorkbenchService()), method)(database, *args, **kwargs))
        redis = await get_async_redis()
        return await self.source._operate(database, lambda source:
            getattr(_NativeMetadataCache(source, _RedisBridge(redis)), method)(database, *args, **kwargs))

    async def list_objects(self, database, refresh=False):
        return await self._call('list_objects', database, refresh)

    async def get_object(self, database, name, object_type, refresh=False, include_properties=True, refresh_index=True):
        if str(database or '').strip().lower() != 'mysql':
            return await self._call('get_object', database, name, object_type, refresh, include_properties, refresh_index)
        result = await self._call('get_object', database, name, object_type, refresh, include_properties, False)
        if refresh and refresh_index and str(object_type or '').upper() in {'TABLE', 'BASE TABLE', 'VIEW'}:
            try:
                if not await call_service(_refresh_index, database, name):
                    result['_metadata_cache']['warning'] = '对象详情已刷新；SQL AI 索引未就绪或正在刷新'
            except Exception:
                logger.exception('数据库工作台刷新 SQL AI 对象索引失败: %s.%s', database, name)
                result['_metadata_cache']['warning'] = '对象详情已刷新；SQL AI 索引更新失败'
        return result

    async def get_object_ddl(self, database, name, object_type, refresh=False):
        return await self._call('get_object_ddl', database, name, object_type, refresh)

    async def get_oracle_table_properties(self, database, name):
        return await self._call('get_oracle_table_properties', database, name)


async def _refresh_ddl_cache(database, name, object_type, deleted):
    warnings = []
    cache = AsyncMetadataCache()
    try:
        result = await cache.list_objects(database, refresh=True)
        warning = result['_metadata_cache'].get('warning')
        if warning:
            warnings.append(warning)
    except Exception:
        logger.exception('DDL 已执行，但数据库工作台缓存刷新失败: %s', database)
        warnings.append('DDL 已执行，但共享元数据刷新失败；请点击刷新重试')
    if name and not deleted and object_type in {'TABLE', 'BASE TABLE', 'VIEW', 'PROCEDURE', 'FUNCTION'}:
        try:
            refreshed = await cache.get_object(database, name, object_type, True, refresh_index=False)
            warning = refreshed.get('_metadata_cache', {}).get('warning')
            if warning:
                warnings.append(warning)
        except Exception:
            logger.exception('DDL 已执行，但数据库工作台对象详情刷新失败: %s', database)
            warnings.append('对象详情刷新失败；请点击刷新重试')
    return warnings


async def _refresh_ddl_index(database, name, object_type, old_name):
    if not name:
        return '未能识别 DDL 对象；SQL AI 索引未更新'
    if object_type not in {'TABLE', 'BASE TABLE', 'VIEW'}:
        return None
    try:
        if not await _refresh_index(database, name, old_name):
            return 'SQL AI 索引未就绪或正在刷新；请刷新 AI SQL 元数据'
    except Exception:
        logger.exception('DDL 已执行，但 AI SQL schema 索引更新失败: %s', database)
        return 'AI SQL 索引失效标记失败；请手动刷新 AI SQL 元数据'
    return None


async def refresh_after_ddl(database, name=None, object_type='TABLE', old_name=None, sql=None, deleted=False):
    from models.database_workbench.metadata_cache import _ddl_target, refresh_after_ddl as sync_refresh
    if str(database or '').strip().lower() != 'mysql':
        return await call_service(sync_refresh, database, name, object_type, old_name, sql, deleted)
    name, object_type, deleted = _ddl_target(database, name, object_type, sql, deleted)
    object_type = str(object_type or '').upper()
    warnings, index_warning = await await_complete(asyncio.gather(
        _refresh_ddl_cache(database, name, object_type, deleted),
        _refresh_ddl_index(database, name, object_type, old_name),
    ))
    if index_warning:
        warnings.append(index_warning)
    return '；'.join(warnings) or None
