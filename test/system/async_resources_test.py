"""Resources have explicit loop ownership and never retain upstream cookies."""
import asyncio
import unittest
import threading
from unittest.mock import AsyncMock
from unittest.mock import patch

import httpx

from client.async_resources import async_resource_scope, current_resources
from test.storage.network_guard import network_guard, allow_loopback_port


class AsyncResourcesTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(network_guard())

    async def test_background_executor_shutdown_does_not_block_the_loop(self):
        from runtime.background_main import _job_executor

        release = threading.Event()
        try:
            async with _job_executor(max_workers=1) as executor:
                future = executor.submit(release.wait, 1)
                asyncio.get_running_loop().call_soon(release.set)
            self.assertTrue(future.result())
        finally:
            release.set()

    async def test_two_worker_processes_own_and_close_independent_clients(self):
        import json
        import os
        import sys

        code = """
import asyncio, json, os
import httpx
from client.async_resources import async_resource_scope, current_resources
from test.storage.network_guard import network_guard

async def exercise():
    assert current_resources() is None
    async with async_resource_scope() as resources:
        client = await resources.http_client('test', transport=httpx.MockTransport(
            lambda request: httpx.Response(200, json={'pid': os.getpid()})))
        assert client is await resources.http_client('test')
        response = await client.get('https://worker.invalid')
        assert response.json()['pid'] == os.getpid()
    assert client.is_closed and current_resources() is None
    print(json.dumps({'pid': os.getpid(), 'closed': client.is_closed}))

with network_guard():
    asyncio.run(exercise())
"""
        async with async_resource_scope() as parent:
            client = await parent.http_client('test')
            processes = [await asyncio.create_subprocess_exec(
                sys.executable, '-c', code, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            ) for _ in range(2)]
            outputs = await asyncio.wait_for(asyncio.gather(*(p.communicate() for p in processes)), 15)
            records = []
            for process, (stdout, stderr) in zip(processes, outputs):
                self.assertEqual(process.returncode, 0, stderr.decode())
                records.append(json.loads(stdout))
            self.assertEqual(len({os.getpid(), *(record['pid'] for record in records)}), 3)
            self.assertTrue(all(record['closed'] for record in records))
            self.assertFalse(client.is_closed)
        self.assertTrue(client.is_closed)

    async def test_workspace_native_model_calls_share_the_owned_background_scope(self):
        from agent.agent_studio.work_runtime import _work_chat_execution
        from utils.async_boundary import call_service

        observed = []

        class Client:
            model = 'qa'

            async def achat(self, **options):
                resources = current_resources()
                observed.append((resources, options))
                return {'success': True}

            def chat(self, **_options):
                raise AssertionError('native provider must never call sync HTTP')

        def run(client, *_args):
            self.assertEqual(client.model, 'qa')
            self.assertTrue(client.chat(messages=[], include_timings=True)['success'])
            self.assertTrue(client.chat(messages=[], include_timings=True)['success'])
            return {'answer': 'qa'}

        # Workspace execution itself is launched from a managed worker; use a
        # fresh loop so it cannot accidentally borrow this test's Web scope.
        with patch('agent.agent_studio.work_runtime._run_work_chat', side_effect=run):
            result = await call_service(lambda: asyncio.run(_work_chat_execution(Client(), {}, [], {}, 'qa', None, None)))
        self.assertEqual(result, {'answer': 'qa'})
        self.assertIs(observed[0][0], observed[1][0])
        self.assertEqual(observed[0][0].kind, 'background')
        self.assertTrue(observed[0][0]._closed)
        self.assertEqual(observed[0][1], {'messages': [], 'max_retries': 0})

    async def test_configuration_cache_invalidates_sync_updates_and_inflight_reads(self):
        from models.manager import async_config, config

        started, release = asyncio.Event(), asyncio.Event()

        async def slow_load(key):
            started.set()
            await release.wait()
            return {'system_prompt': 'old'}

        async with async_resource_scope():
            with patch.object(async_config, 'load_setting', side_effect=slow_load):
                pending = asyncio.create_task(async_config.get_app_config())
                await started.wait()
                config._invalidate_app_config_cache()
                release.set()
                self.assertEqual((await pending)['system_prompt'], 'old')
            with patch.object(async_config, 'load_setting', new=AsyncMock(return_value={'system_prompt': 'new'})) as load:
                self.assertEqual((await async_config.get_app_config())['system_prompt'], 'new')
                self.assertEqual((await async_config.get_app_config())['system_prompt'], 'new')
                load.assert_awaited_once()

    async def test_configuration_stale_fallback_expires_and_invalid_patch_does_not_save(self):
        from models.manager import async_config, config

        async with async_resource_scope() as resources:
            with patch.object(async_config, 'load_setting', new=AsyncMock(return_value={'system_prompt': 'saved'})):
                await async_config.get_app_config()
            with patch.object(async_config, 'load_setting', new=AsyncMock(side_effect=ConnectionError)):
                self.assertEqual((await async_config.get_app_config(force_refresh=True))['system_prompt'], 'saved')
                resources.app_config_cache['loaded_at'] -= config._STALE_TTL + 1
                self.assertEqual((await async_config.get_app_config(force_refresh=True))['system_prompt'], config._FIELDS['system_prompt'])
            with patch.object(async_config, 'save_setting', new=AsyncMock()) as save:
                with self.assertRaises(ValueError):
                    await async_config.update_app_config([])
                save.assert_not_awaited()

    async def test_agent_studio_stream_owns_and_closes_background_scope(self):
        from agent.agent_studio.runtime import _stream_chat_message

        observed = []

        class Client:
            async def astream(self, **kwargs):
                resources = current_resources()
                observed.append(resources)
                self_kind = resources.kind
                if self_kind != 'background':
                    raise AssertionError('Agent Studio borrowed a Web scope')
                yield {'type': 'text', 'content': 'QA'}

        result = await _stream_chat_message(Client(), [], lambda _event: None)
        self.assertEqual(result, {'content': 'QA', 'tool_calls': []})
        self.assertTrue(observed[0]._closed)
        self.assertIsNone(current_resources())

    async def test_http_certificate_loading_does_not_run_on_the_event_loop(self):
        owner = threading.get_ident()
        workers = []
        original = httpx.create_ssl_context

        def load_certificates():
            workers.append(threading.get_ident())
            return original()

        with patch('httpx.create_ssl_context', side_effect=load_certificates):
            async with async_resource_scope() as resources:
                await resources.http_client('llm')
                await resources.http_client('proxy')
        self.assertEqual(len(workers), 1)
        self.assertNotEqual(workers[0], owner)

    async def test_redis_connection_cancel_survives_failed_cleanup(self):
        from client.redis_client import get_async_redis

        client = AsyncMock()
        client.ping.side_effect = asyncio.CancelledError
        client.aclose.side_effect = RuntimeError('cleanup failed')
        async with async_resource_scope():
            with patch('redis.asyncio.Redis', return_value=client):
                with self.assertRaises(asyncio.CancelledError):
                    await get_async_redis()
        client.aclose.assert_awaited_once()

    async def test_workflow_usage_retains_sync_boundary_without_adding_mysql_pool(self):
        from client.llm_client import _finish_async_usage
        from models.storage.database import get_async_database

        async with async_resource_scope(kind='workflow') as resources:
            with patch('client.llm_client._schedule_llm_usage', return_value=True) as record:
                self.assertTrue(await _finish_async_usage('qa', {}, True, None))
                record.assert_called_once_with('qa', {}, True, None)
            self.assertIsNone(resources.database)
            with self.assertRaisesRegex(RuntimeError, 'Background compatibility'):
                get_async_database()

    async def test_real_http_keepalive_is_reused_without_cookie_or_header_leak(self):
        connections, headers_seen, writers = [], [], []

        async def upstream(reader, writer):
            connections.append(writer)
            writers.append(writer)
            try:
                while True:
                    headers = await reader.readuntil(b'\r\n\r\n')
                    headers_seen.append(headers.lower())
                    writer.write(b'HTTP/1.1 200 OK\r\nContent-Length: 2\r\nSet-Cookie: private=user-one; Path=/\r\n\r\nok')
                    await writer.drain()
            except (asyncio.IncompleteReadError, ConnectionError):
                pass
            finally:
                writer.close()
                await writer.wait_closed()

        server = await asyncio.start_server(upstream, '127.0.0.1', 0)
        try:
            port = server.sockets[0].getsockname()[1]
            self.enterContext(allow_loopback_port(port))
            async with async_resource_scope() as resources:
                # A developer's HTTP_PROXY may route even localhost through a
                # proxy that closes connections. This upstream must be direct.
                client = await resources.http_client('llm', transport=httpx.AsyncHTTPTransport(trust_env=False))
                for user in ('one', 'two'):
                    response = await client.get(f'http://127.0.0.1:{port}/', headers={'Authorization': user})
                    self.assertEqual(response.text, 'ok')
            self.assertEqual(len(connections), 1)
            self.assertIn(b'authorization: one', headers_seen[0])
            self.assertIn(b'authorization: two', headers_seen[1])
            self.assertNotIn(b'cookie:', headers_seen[1])
        finally:
            server.close()
            await server.wait_closed()
            for writer in writers:
                writer.close()
                await writer.wait_closed()

    async def test_cancelled_shutdown_finishes_other_pool_cleanup(self):
        entered, release = asyncio.Event(), asyncio.Event()
        scope = async_resource_scope()
        resources = await scope.__aenter__()
        first = await resources.http_client('llm')
        second = await resources.http_client('proxy')
        close = second.aclose

        async def slow_close():
            entered.set()
            await release.wait()
            await close()

        second.aclose = slow_close
        task = asyncio.create_task(resources.aclose())
        await entered.wait()
        task.cancel()
        await asyncio.sleep(0)
        self.assertFalse(task.done())
        release.set()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertTrue(first.is_closed)
        self.assertTrue(second.is_closed)
        await scope.__aexit__(None, None, None)

    async def test_reuses_http_and_closes_once(self):
        async with async_resource_scope() as resources:
            client = await resources.http_client('llm')
            self.assertIs(client, await resources.http_client('llm'))
            self.assertIsNot(client, await resources.http_client('proxy'))
            async with async_resource_scope() as nested:
                self.assertIs(nested, resources)
            self.assertFalse(client.is_closed)
        self.assertTrue(client.is_closed)
        self.assertIsNone(current_resources())
        await resources.aclose()

    async def test_failure_of_one_cleanup_does_not_skip_others(self):
        async with async_resource_scope() as resources:
            first = await resources.http_client('llm')
            second = await resources.http_client('proxy')
            original_close = first.aclose
            first.aclose = AsyncMock(side_effect=RuntimeError('cleanup failed'))
        self.assertTrue(second.is_closed)
        await original_close()

    async def test_response_cookies_are_never_shared_between_requests(self):
        seen = []

        async def upstream(request):
            seen.append(dict(request.headers))
            return httpx.Response(200, headers={'set-cookie': 'session=private; Path=/'})

        async with async_resource_scope() as resources:
            client = await resources.http_client('llm', transport=httpx.MockTransport(upstream))
            await client.get('https://example.test', headers={'Authorization': 'user-one'})
            await client.get('https://example.test', headers={'Authorization': 'user-two'})
            self.assertEqual(seen[0]['authorization'], 'user-one')
            self.assertEqual(seen[1]['authorization'], 'user-two')
            self.assertNotIn('cookie', seen[1])

    async def test_repeated_start_stop_has_distinct_resources(self):
        async with async_resource_scope() as first:
            client = await first.http_client('llm')
        async with async_resource_scope() as second:
            self.assertIsNot(first, second)
            self.assertIsNot(client, await second.http_client('llm'))

    async def test_thread_loop_cannot_see_web_resources(self):
        async with async_resource_scope():
            def other_loop():
                async def inspect():
                    self.assertIsNone(current_resources())
                asyncio.run(inspect())
            await asyncio.to_thread(other_loop)
