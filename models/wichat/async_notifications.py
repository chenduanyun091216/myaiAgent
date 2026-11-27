"""Bounded, owned wakeups; durable sync events remain the source of truth."""
import asyncio
import json

from client.redis_client import get_async_redis
from client.async_resources import current_resources
from models.wichat.sync import CHANNEL, _record_notification_failure


class AsyncNotifications:
    def __init__(self):
        self.queue = asyncio.Queue(maxsize=256)
        self.closed = False
        self.worker = asyncio.create_task(self._publish())

    def enqueue(self, recipients):
        if self.closed:
            _record_notification_failure('queue_full')
            return
        try:
            self.queue.put_nowait(set(recipients))
        except asyncio.QueueFull:
            _record_notification_failure('queue_full')

    async def _publish(self):
        while True:
            recipients = await self.queue.get()
            try:
                redis = await get_async_redis()
                await redis.publish(CHANNEL, json.dumps(sorted(recipients)))
            except Exception:
                _record_notification_failure('publish_failed')
            finally:
                self.queue.task_done()

    async def aclose(self):
        if self.closed:
            return
        self.closed = True
        try:
            async with asyncio.timeout(3):
                await self.queue.join()
        except TimeoutError:
            _record_notification_failure('publish_failed')
        finally:
            self.worker.cancel()
            await asyncio.gather(self.worker, return_exceptions=True)


async def notify_committed(recipients):
    if not recipients:
        return
    resources = current_resources()
    if resources is None:
        raise RuntimeError('WiChat notifications require an owned resource scope')
    if resources.notifications is None:
        resources.notifications = AsyncNotifications()
    resources.notifications.enqueue(recipients)
