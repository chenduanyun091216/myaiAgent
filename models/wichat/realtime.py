"""One asynchronous Redis subscriber per worker, bounded queues per connection."""
import asyncio
import json
import logging

from config import config
from models.wichat.sync import CHANNEL

_listeners = {}
_task = None
_ready_event = None
_ready_loop = None
logger = logging.getLogger(__name__)


def _subscription_ready_event():
    global _ready_event, _ready_loop
    loop = asyncio.get_running_loop()
    if _ready_event is None or _ready_loop is not loop:
        _ready_event = asyncio.Event()
        _ready_loop = loop
    return _ready_event


async def wait_until_ready(timeout=3):
    event = _ready_event
    if event is None or _ready_loop is not asyncio.get_running_loop():
        return False
    try:
        await asyncio.wait_for(event.wait(), timeout=timeout)
    except asyncio.TimeoutError:
        return False
    return True


async def _listen():
    import redis.asyncio as redis
    ready_event = _subscription_ready_event()
    warned_unavailable = False
    while _listeners:
        ready_event.clear()
        client = redis.Redis(host=config.REDIS_HOST, port=config.REDIS_PORT,
                             password=config.REDIS_PASSWORD or None, db=config.REDIS_DB,
                             socket_connect_timeout=3, decode_responses=True)
        try:
            async with client.pubsub() as subscription:
                await subscription.subscribe(CHANNEL)
                async for event in subscription.listen():
                    if event['type'] == 'subscribe':
                        ready_event.set()
                        if warned_unavailable:
                            logger.info('WiChat Redis subscriber recovered')
                            warned_unavailable = False
                        continue
                    if event['type'] != 'message':
                        continue
                    recipients = json.loads(event['data'])
                    for username in recipients:
                        for queue in tuple(_listeners.get(username, ())):
                            if queue.empty():
                                queue.put_nowait(True)
        except asyncio.CancelledError:
            raise
        except Exception:
            ready_event.clear()
            if not warned_unavailable:
                logger.warning('WiChat Redis subscriber unavailable; durable sync remains available')
                warned_unavailable = True
            for queues in tuple(_listeners.values()):
                for queue in tuple(queues):
                    if queue.empty():
                        queue.put_nowait(False)
            await asyncio.sleep(5)
        finally:
            ready_event.clear()
            await client.aclose()


def subscribe(username):
    global _task
    queue = asyncio.Queue(maxsize=1)
    _listeners.setdefault(username, set()).add(queue)
    if _task is None or _task.done() or _task.cancelling():
        _subscription_ready_event().clear()
        _task = asyncio.create_task(_listen())
    return queue


def unsubscribe(username, queue):
    queues = _listeners.get(username)
    if queues:
        queues.discard(queue)
        if not queues:
            _listeners.pop(username, None)
    if not _listeners and _task and not _task.done():
        _task.cancel()


async def stop_realtime():
    """Lifespan shutdown owns the last subscription even if no body was read."""
    global _task
    task = _task
    if task is None or task.get_loop() is not asyncio.get_running_loop():
        return
    _listeners.clear()
    _subscription_ready_event().clear()
    task.cancel()
    await asyncio.gather(task, return_exceptions=True)
    _task = None
