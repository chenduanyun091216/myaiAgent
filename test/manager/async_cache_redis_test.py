"""Real Redis on an owned Unix socket; all keys disappear with its temporary dir."""
import asyncio
import json
import shutil
import socket
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import AsyncMock, patch

from redis import asyncio as redis

from client.async_resources import async_resource_scope
from client.redis_client import get_async_redis
from models.cache.service import CacheService
from models.manager.summary_cache import acached_summary, ainvalidate_summaries
from test.storage.network_guard import network_guard, allow_unix_socket, allow_loopback_port


@unittest.skipUnless(shutil.which('redis-server'), 'requires local redis-server')
class AsyncCacheRedisTest(unittest.IsolatedAsyncioTestCase):
    async def test_vector_import_native_http_submission_and_owned_redis_slot(self):
        import os
        import httpx
        from fastapi import FastAPI
        from sqlalchemy.ext.asyncio import create_async_engine
        from config import config
        from models.files.entities import StoredFile, FileGroup, FileGroupMember
        from models.manager.settings import RuntimeSetting
        from models.storage.database import AsyncBusinessDatabase
        from models.vector.async_import_state import AsyncImportState
        from views import chromadb_view as view

        database = AsyncBusinessDatabase(create_async_engine('sqlite+aiosqlite://'))
        self.resources.database = database
        async with database.engine.begin() as connection:
            for model in (StoredFile, FileGroup, FileGroupMember, RuntimeSetting):
                await connection.run_sync(model.__table__.create)
        app = FastAPI()
        app.include_router(view.chroma_router)
        state = AsyncImportState(view._IMPORT_TASK_PREFIX, view._IMPORT_SLOT_KEY, view._IMPORT_TASK_TTL, durable=False)
        with tempfile.TemporaryDirectory(prefix='jxai-vector-source-qa.') as folder, \
                patch.object(config, 'FILE_STORAGE_DIR', folder), patch.dict(os.environ, {'JXAI_PROCESS_ROLE': ''}), \
                patch.object(view, '_start_import_process') as spawn:
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://qa') as client:
                upload = {'file': ('qa.txt', b'isolated vector source', 'text/plain')}
                response = await client.post('/jxai/apijson/chromadb/import', files=upload, data={'collection_name': 'qa_docs'})
                self.assertEqual(response.status_code, 202, response.text)
                task_id = response.json()['task_id']
                self.assertEqual(await self.client.get(view._IMPORT_SLOT_KEY), task_id)
                self.assertGreater(await self.client.ttl(view._IMPORT_SLOT_KEY), 0)
                spawn.assert_called_once()
                await state.release('wrong-owner')
                self.assertEqual(await self.client.get(view._IMPORT_SLOT_KEY), task_id)
                busy = await client.post('/jxai/apijson/chromadb/import', files=upload, data={'collection_name': 'qa_docs'})
                self.assertEqual(busy.status_code, 409, busy.text)
                status = await client.post('/jxai/apijson/chromadb/import/status', json={'task_id': task_id})
                self.assertEqual(status.status_code, 200, status.text)
                self.assertEqual((await state.get(task_id))['status'], 'queued')
                await state.mark_failed(task_id, 'controlled QA failure')
                self.assertIsNone(await self.client.get(view._IMPORT_SLOT_KEY))
                self.assertEqual((await state.get(task_id))['status'], 'failed')

    async def test_ai_sql_native_index_and_generation_keep_vector_work_off_loop(self):
        import threading
        from sqlalchemy.ext.asyncio import create_async_engine
        from models.storage.database import AsyncBusinessDatabase
        from models.manager.settings import RuntimeSetting
        from models.database_workbench.service import DatabaseWorkbenchService
        from models.database_workbench.ai_sql_index import AiSqlSchemaIndex
        from models.database_workbench.async_ai_sql_index import with_index
        from models.database_workbench.async_ai_sql import AsyncAiSqlService
        from test.database_workbench.ai_sql_index_test import FakeCollection

        owner = threading.get_ident()
        workers = []

        class Collection(FakeCollection):
            def upsert(self, **kwargs):
                workers.append(threading.get_ident())
                return super().upsert(**kwargs)

        collection = Collection()
        schema = {'database': 'mysql', 'objects': [{
            'name': 'orders', 'type': 'TABLE', 'comment': '订单',
            'columns': [{'name': 'amount', 'type': 'DECIMAL(10,2)', 'nullable': False, 'comment': '金额'}],
            'unique_keys': [], 'foreign_keys': [],
        }]}
        database = AsyncBusinessDatabase(create_async_engine('sqlite+aiosqlite://'))
        async with database.engine.begin() as connection:
            await connection.run_sync(RuntimeSetting.__table__.create)
        self.resources.database = database
        self.resources.mysql = AsyncMock()
        state_key = AiSqlSchemaIndex._keys('mysql')['state']
        await self.client.set(state_key, json.dumps({'status': 'ready', 'table_manifest': {}, 'index_version': 'empty'}))
        llm = AsyncMock()
        llm.achat.return_value = {'success': True, 'data': {'choices': [{'message': {'content': 'SELECT amount FROM orders'}}]}}
        try:
            with patch.object(DatabaseWorkbenchService, 'ai_sql_schema', return_value=schema), \
                    patch.object(AiSqlSchemaIndex, '_vector', return_value=collection), \
                    patch('models.database_workbench.ai_sql.plan_simple_sql', return_value=None), \
                    patch('models.database_workbench.ai_sql.load_examples', return_value=[]), \
                    patch('models.database_workbench.async_ai_sql.get_llm_client', return_value=llm):
                refreshed = await with_index('mysql', lambda source, index, redis: index.refresh_object('mysql', 'orders'))
                self.assertTrue(refreshed)
                service = AsyncAiSqlService()
                result = await service.generate('mysql', '列出金额', context_table='orders')
                self.assertEqual(result['generation_path'], 'vanna_mschema')
                self.assertIn('SELECT', result['sql'])
                llm.achat.assert_awaited_once()
                llm.chat.assert_not_called()
                self.assertTrue(workers)
                self.assertNotIn(owner, workers)
                cached = await service.generate('mysql', '列出金额', context_table='orders')
                self.assertEqual(cached['generation_path'], 'validated_draft_cache')
                llm.achat.assert_awaited_once()
        finally:
            self.resources.database = None
            await database.aclose()

    async def test_native_sql_watcher_reads_remote_cancel_and_cleans_ownership(self):
        from sqlalchemy.ext.asyncio import create_async_engine
        from client.async_mysql_bridge import MySQLBridge
        from common_tools.async_query_cancellation import AsyncSqlQueryCancellation, _active
        from common_tools.query_cancellation import SqlQueryCancelled, query_cancel_key
        from models.storage.database import AsyncBusinessDatabase
        from models.storage.async_operation import run_orm_operation

        started = asyncio.Event()

        async def slow_query(*args):
            started.set()
            await asyncio.Event().wait()

        native = AsyncMock(execute_query=slow_query)
        database = AsyncBusinessDatabase(create_async_engine('sqlite+aiosqlite://'))
        query_id = 'c' * 32

        def execute(storage):
            with AsyncSqlQueryCancellation('qa-sql', query_id) as cancellation:
                bridge = MySQLBridge(native)
                bridge.execute_query('controlled slow substitute', cancellation=cancellation)
                cancellation.check()

        task = asyncio.create_task(run_orm_operation(database, execute))
        try:
            await asyncio.wait_for(started.wait(), 2)
            await self.client.set(query_cancel_key('another-user', query_id), '1', ex=120)
            await asyncio.sleep(0.15)
            self.assertFalse(task.done())
            # This is the cross-worker wire contract, not the local registry API.
            await self.client.set(query_cancel_key('qa-sql', query_id), '1', ex=120)
            with self.assertRaises(SqlQueryCancelled):
                await asyncio.wait_for(task, 2)
            self.assertIsNone(await self.client.get(query_cancel_key('qa-sql', query_id)))
            self.assertNotIn((asyncio.get_running_loop(), 'qa-sql', query_id), _active)
        finally:
            if not task.done():
                task.cancel()
                await asyncio.gather(task, return_exceptions=True)
            await database.aclose()

    async def test_workbench_native_snapshot_lease_cache_and_fencing(self):
        from sqlalchemy.ext.asyncio import create_async_engine
        from sqlalchemy.util.concurrency import await_only
        from models.storage.database import AsyncBusinessDatabase
        from models.storage.async_operation import run_orm_operation
        from models.database_workbench.async_metadata_cache import AsyncMetadataCache, _NativeMetadataCache, _RedisBridge
        from models.database_workbench.metadata_cache import MetadataCache
        from models.database_workbench.service import DatabaseWorkbenchError

        calls = []

        class Source:
            def list_objects(self, database):
                calls.append(database)
                await_only(asyncio.sleep(0.02))
                return {'database': database, 'tables': [{'name': 'qa'}], 'views': [], 'routines': []}

        database = AsyncBusinessDatabase(create_async_engine('sqlite+aiosqlite://'))

        class NativeSource:
            async def _operate(self, dialect, operation):
                return await run_orm_operation(database, lambda storage: operation(Source()))

        try:
            cache = AsyncMetadataCache(NativeSource())
            result = await cache.list_objects('mysql')
            self.assertEqual(result['_metadata_cache']['source'], 'redis')
            self.assertEqual((await cache.list_objects('mysql'))['tables'], [{'name': 'qa'}])
            self.assertEqual(calls, ['mysql'])
            self.assertIsNone(await self.client.get(MetadataCache._key('mysql') + ':lock'))
            self.assertFalse([task for task in asyncio.all_tasks() if task.get_name() == 'jxai-metadata-renew'])

            def publish_after_lease_loss(storage):
                native = _NativeMetadataCache(Source(), _RedisBridge(self.client))
                claim = native._claim('mysql')
                native.redis.set(claim[0], 'new-owner', ex=300)
                try:
                    native._publish('mysql', {}, claim)
                finally:
                    native._release(claim)

            with self.assertRaisesRegex(DatabaseWorkbenchError, '租约已过期'):
                await run_orm_operation(database, publish_after_lease_loss)
            self.assertEqual(await self.client.get(MetadataCache._key('mysql') + ':lock'), 'new-owner')
        finally:
            await database.aclose()

    async def asyncSetUp(self):
        self.enterContext(network_guard())
        self.directory = tempfile.TemporaryDirectory(prefix='jxai-async-redis-qa.', dir='/private/tmp')
        self.socket = str(Path(self.directory.name) / 'redis.sock')
        self.enterContext(allow_unix_socket(self.socket))
        with socket.socket() as probe:
            probe.bind(('127.0.0.1', 0))
            self.port = probe.getsockname()[1]
        self.server = subprocess.Popen([
            'redis-server', '--bind', '127.0.0.1', '--port', str(self.port), '--unixsocket', self.socket,
            '--save', '', '--appendonly', 'no', '--dir', self.directory.name,
        ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.scope = async_resource_scope()
        self.resources = await self.scope.__aenter__()
        self.client = redis.Redis(unix_socket_path=self.socket, decode_responses=True, max_connections=4)
        self.resources.redis = self.client
        try:
            for _ in range(100):
                try:
                    if await self.client.ping():
                        break
                except redis.ConnectionError:
                    await asyncio.sleep(0.02)
            else:
                self.fail('isolated Redis did not start')
            self.enterContext(allow_loopback_port(self.port))
        except BaseException:
            await self.asyncTearDown()
            raise

    async def asyncTearDown(self):
        await self.scope.__aexit__(None, None, None)
        self.server.terminate()
        await asyncio.to_thread(self.server.wait, 5)
        self.directory.cleanup()

    async def test_llm_cache_wire_format_hit_missing_corrupt_and_ttl(self):
        cache = CacheService()
        self.assertIsNone(await cache.aget_cache('missing'))
        self.assertTrue(await cache.asave_cache('hash', '/chat', {'model': 'test'}, {'content': 'ok'}))
        cached = await cache.aget_cache('hash')
        self.assertTrue(cached['from_cache'])
        self.assertEqual(cached['response_data'], {'content': 'ok'})
        from models.cache.service import _CACHE_PREFIX
        key = _CACHE_PREFIX + 'hash'
        self.assertGreater(await self.client.ttl(key), 0)
        await self.client.set(key, 'invalid-json')
        self.assertIsNone(await cache.aget_cache('hash'))
        await self.client.pexpire(key, 1)
        await asyncio.sleep(0.01)
        self.assertIsNone(await cache.aget_cache('hash'))

    async def test_native_notification_reaches_existing_realtime_subscription(self):
        from config import config
        from models.wichat import realtime
        from models.wichat.async_notifications import notify_committed

        with patch.object(config, 'REDIS_HOST', '127.0.0.1'), patch.object(config, 'REDIS_PORT', self.port), \
                patch.object(config, 'REDIS_PASSWORD', ''), patch.object(config, 'REDIS_DB', 0):
            alice, other = realtime.subscribe('qa-notify'), realtime.subscribe('qa-other')
            try:
                self.assertTrue(await realtime.wait_until_ready(timeout=2))
                await notify_committed({'qa-notify'})
                await self.resources.notifications.queue.join()
                self.assertTrue(await asyncio.wait_for(alice.get(), 2))
                self.assertTrue(other.empty())
                await realtime.stop_realtime()
                self.assertEqual(realtime._listeners, {})
                self.assertIsNone(realtime._task)
            finally:
                realtime.unsubscribe('qa-notify', alice)
                realtime.unsubscribe('qa-other', other)
                await realtime.stop_realtime()

    async def test_shutdown_drains_lazy_publisher_before_closing_redis(self):
        from models.wichat.async_notifications import notify_committed

        self.resources.redis = None
        original_close = self.client.aclose
        self.client.aclose = AsyncMock(wraps=original_close)
        with patch('redis.asyncio.Redis', return_value=self.client):
            await notify_committed({'qa-notify'})
            await self.resources.aclose()
        self.assertTrue(self.resources.notifications.worker.done())
        self.assertEqual(self.resources.notifications.queue.qsize(), 0)
        self.client.aclose.assert_awaited_once()

    async def test_factory_is_reused_and_closed_by_owner(self):
        self.resources.redis = None
        with patch('redis.asyncio.Redis', return_value=self.client) as factory:
            first = await get_async_redis(required=True)
            self.assertIs(first, await get_async_redis(required=True))
            factory.assert_called_once()

    async def test_cache_scan_pipeline_pagination_delete_and_clear(self):
        cache = CacheService()
        for index in range(5):
            self.assertTrue(await cache.asave_cache(str(index), '/qa', {}, {'index': index}))
        rows, total = await cache.alist_cache(1, 2)
        self.assertEqual(total, 5)
        self.assertEqual(len(rows), 2)
        self.assertTrue(await cache.adelete_cache('0'))
        self.assertFalse(await cache.adelete_cache('0'))
        self.assertEqual(await cache.aclear_all_cache(), 4)
        self.assertEqual(await cache.alist_cache(1, 2), ([], 0))

    async def test_cache_http_routes_use_the_native_redis_adapter(self):
        import httpx
        from fastapi import FastAPI
        from views.cache_view import cache_router

        self.assertTrue(await CacheService().asave_cache('http', '/qa', {}, {'content': 'QA'}))
        app = FastAPI()
        app.include_router(cache_router)
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://qa.test') as client:
            found = (await client.post('/jxai/apijson/cache/get', json={'request_hash': 'http'})).json()
            self.assertTrue(found['exists'])
            listed = (await client.post('/jxai/apijson/cache/list', json={'page': 1, 'page_size': 2})).json()
            self.assertEqual(listed['total'], 1)
            self.assertTrue((await client.post('/jxai/apijson/cache/delete', json={'request_hash': 'http'})).json()['success'])
            self.assertEqual((await client.post('/jxai/apijson/cache/clear')).status_code, 200)

    async def test_summary_lock_competition_and_invalidation(self):
        async def loader():
            await asyncio.sleep(0.02)
            return {'count': 7}

        mocked = AsyncMock(side_effect=loader)
        self.assertEqual(await asyncio.gather(*[acached_summary('parallel', 10, mocked) for _ in range(3)]), [{'count': 7}] * 3)
        self.assertEqual(mocked.await_count, 1)
        await ainvalidate_summaries()
        await acached_summary('parallel', 10, mocked)
        self.assertEqual(mocked.await_count, 2)

    async def test_invalidation_during_loader_does_not_restore_stale_revision(self):
        entered, release = asyncio.Event(), asyncio.Event()

        async def old_loader():
            entered.set()
            await release.wait()
            return {'old': True}

        old = asyncio.create_task(acached_summary('race', 10, old_loader))
        await entered.wait()
        await ainvalidate_summaries()
        release.set()
        await old
        fresh = AsyncMock(return_value={'old': False})
        self.assertEqual(await acached_summary('race', 10, fresh), {'old': False})
        fresh.assert_awaited_once()

    async def test_loader_failure_is_not_cached_or_retried_and_lock_is_released(self):
        loader = AsyncMock(side_effect=ValueError('query failed'))
        with self.assertRaisesRegex(ValueError, 'query failed'):
            await acached_summary('failed', 10, loader)
        loader.assert_awaited_once()
        keys = [key async for key in self.client.scan_iter('*')]
        self.assertEqual(keys, [])

    async def test_cancelled_loader_releases_its_owned_lock(self):
        entered = asyncio.Event()

        async def loader():
            entered.set()
            await asyncio.Event().wait()

        task = asyncio.create_task(acached_summary('cancel', 10, loader))
        await entered.wait()
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual([key async for key in self.client.scan_iter('*')], [])

    async def test_pipeline_assembly_lua_lock_and_pubsub(self):
        async with self.client.pipeline() as pipeline:
            pipeline.set('counter', '1')
            pipeline.incr('counter')
            self.assertEqual(await pipeline.execute(), [True, 2])
        async with self.client.lock('lock', timeout=2, thread_local=False):
            self.assertTrue(await self.client.exists('lock'))
        self.assertFalse(await self.client.exists('lock'))
        async with self.client.pubsub() as subscriber:
            await subscriber.subscribe('channel')
            await subscriber.get_message(timeout=1)
            await self.client.publish('channel', 'event')
            message = await subscriber.get_message(ignore_subscribe_messages=True, timeout=1)
            self.assertEqual(message['data'], 'event')

    async def test_optional_failure_cooldown_and_required_failure(self):
        await self.client.aclose()
        self.resources.redis = None
        broken = AsyncMock()
        broken.ping.side_effect = redis.ConnectionError('offline')
        with patch('redis.asyncio.Redis', return_value=broken) as factory:
            unavailable = await get_async_redis()
            with self.assertRaises(redis.ConnectionError):
                unavailable.get('key')
            with self.assertRaises(RuntimeError):
                await get_async_redis(required=True)
            factory.assert_called_once()
            broken.aclose.assert_awaited_once()
        self.resources.redis_failure_until = 0
        recovered = redis.Redis(unix_socket_path=self.socket, decode_responses=True)
        with patch('redis.asyncio.Redis', return_value=recovered):
            self.assertIs(await get_async_redis(required=True), recovered)
            self.assertTrue(await recovered.ping())
