import asyncio
import sys
import types
import unittest
from unittest.mock import patch

from models.wichat import realtime


class WiChatRealtimeStateTest(unittest.IsolatedAsyncioTestCase):
    async def test_readiness_waits_for_redis_subscribe_ack(self):
        class FakePubSub:
            def __init__(self):
                self.ack = asyncio.Event()

            async def __aenter__(self):
                return self

            async def __aexit__(self, *_args):
                return None

            async def subscribe(self, _channel):
                return None

            async def listen(self):
                await self.ack.wait()
                yield {'type': 'subscribe', 'data': 1}
                await asyncio.Event().wait()

        pubsub = FakePubSub()

        class FakeRedis:
            def __init__(self, **_kwargs):
                pass

            def pubsub(self):
                return pubsub

            async def aclose(self):
                return None

        redis_module = types.ModuleType('redis.asyncio')
        redis_module.Redis = FakeRedis
        redis_package = types.ModuleType('redis')
        redis_package.__path__ = []
        redis_package.asyncio = redis_module
        old_listeners, old_task = realtime._listeners, realtime._task
        realtime._listeners = {}
        realtime._task = None
        try:
            with patch.dict(sys.modules, {'redis': redis_package, 'redis.asyncio': redis_module}):
                queue = realtime.subscribe('qa_user')
                self.assertFalse(await realtime.wait_until_ready(timeout=0.01))
                pubsub.ack.set()
                self.assertTrue(await realtime.wait_until_ready(timeout=0.2))
                self.assertTrue(queue.empty())
        finally:
            task = realtime._task
            realtime.unsubscribe('qa_user', queue)
            if task is not None:
                try:
                    await task
                except asyncio.CancelledError:
                    pass
            realtime._listeners, realtime._task = old_listeners, old_task


if __name__ == '__main__':
    unittest.main()
