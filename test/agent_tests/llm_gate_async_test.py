import asyncio
import unittest
from agent import llm_gate


class AsyncLlmGateTest(unittest.IsolatedAsyncioTestCase):
    async def test_cancelled_waiter_never_acquires_later(self):
        namespace = 'qa-cancelled-stream'
        await llm_gate.wait_for_llm_slot_async(namespace, min_interval=0, max_concurrency=1)
        waiter = asyncio.create_task(llm_gate.wait_for_llm_slot_async(namespace, min_interval=0, max_concurrency=1))
        await asyncio.sleep(.01)
        waiter.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await waiter
        llm_gate.mark_llm_slot_done(namespace)
        await asyncio.sleep(.1)
        self.assertEqual(llm_gate._state(namespace).inflight, 0)
        await asyncio.wait_for(llm_gate.wait_for_llm_slot_async(namespace, min_interval=0, max_concurrency=1), .2)
        llm_gate.mark_llm_slot_done(namespace)

    async def test_waiter_timeout_and_event_loop_remains_available(self):
        namespace = 'qa-timeout-stream'
        await llm_gate.wait_for_llm_slot_async(namespace, min_interval=0, max_concurrency=1)
        try:
            with self.assertRaises(TimeoutError):
                await asyncio.wait_for(llm_gate.wait_for_llm_slot_async(namespace, min_interval=0, max_concurrency=1), .02)
            self.assertEqual(llm_gate._state(namespace).inflight, 1)
        finally:
            llm_gate.mark_llm_slot_done(namespace)

    async def test_astream_cancellation_does_not_leak_default_slot(self):
        from unittest.mock import patch
        from client.llm_client import LLMClient
        from config import config
        with patch.object(config, 'LLM_REQUEST_MIN_INTERVAL', .001):
            llm_gate.wait_for_llm_slot()
            try:
                stream = LLMClient('https://example.test', 'unused', 'test').astream([])
                waiter = asyncio.create_task(anext(stream))
                await asyncio.sleep(.02)
                waiter.cancel()
                with self.assertRaises(asyncio.CancelledError):
                    await waiter
                llm_gate.mark_llm_slot_done()
                await asyncio.sleep(.1)
                self.assertEqual(llm_gate._state('default').inflight, 0)
            finally:
                llm_gate.mark_llm_slot_done()

    async def test_astream_timeout_does_not_release_another_request_slot(self):
        from unittest.mock import patch
        from client.llm_client import LLMClient
        from config import config
        with patch.object(config, 'LLM_REQUEST_MIN_INTERVAL', .001):
            llm_gate.wait_for_llm_slot()
            try:
                chunks = [chunk async for chunk in LLMClient('https://example.test', 'unused', 'test', timeout=.02).astream([])]
                self.assertEqual(chunks[0]['type'], 'error')
                self.assertIn('排队超时', chunks[0]['error'])
                self.assertEqual(llm_gate._state('default').inflight, 1)
            finally:
                llm_gate.mark_llm_slot_done()

    async def test_active_stream_cancel_closes_connection_and_releases_slot(self):
        from unittest.mock import patch
        import httpx
        from client import llm_client
        from config import config
        ready = asyncio.Event()
        class Bytes(httpx.AsyncByteStream):
            closed = False
            async def __aiter__(self):
                ready.set()
                await asyncio.sleep(10)
                yield b''
            async def aclose(self):
                self.closed = True
        stream = Bytes()
        transport = httpx.MockTransport(lambda request: httpx.Response(200, stream=stream))
        original_client = httpx.AsyncClient
        with patch.object(config, 'LLM_REQUEST_MIN_INTERVAL', .001), patch.object(llm_client.httpx, 'AsyncClient', side_effect=lambda **kwargs: original_client(transport=transport, **kwargs)), patch.object(llm_client, 'arecord_llm_usage'):
            waiter = asyncio.create_task(anext(llm_client.LLMClient('https://example.test', 'unused', 'test').astream([])))
            await asyncio.wait_for(ready.wait(), 1)
            waiter.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await waiter
            self.assertTrue(stream.closed)
            self.assertEqual(llm_gate._state('default').inflight, 0)
