"""Online import state using the existing durable rows and Redis slot keys."""
import json
import logging

from client.redis_client import get_async_redis
from models.storage.async_operation import run_orm_operation
from models.storage.database import get_async_database
from models.vector import import_queue, import_tasks

logger = logging.getLogger(__name__)


class AsyncImportState:
    def __init__(self, prefix, slot_key, ttl, *, durable):
        self.prefix = prefix
        self.slot_key = slot_key
        self.ttl = ttl
        self.durable = durable

    def _key(self, task_id):
        return import_tasks.task_key(task_id, self.prefix)

    async def _sql(self, method, *args, **kwargs):
        return await run_orm_operation(get_async_database(), lambda storage:
            method(*args, storage=storage, **kwargs))

    async def get(self, task_id):
        if self.durable:
            return await self._sql(import_queue.get_task, task_id)
        raw = await (await get_async_redis(required=True)).get(self._key(task_id))
        if not raw:
            return None
        try:
            task = json.loads(raw)
        except (TypeError, ValueError):
            logger.warning('文档导入任务状态无效：task_id=%s', task_id)
            return None
        return task if isinstance(task, dict) else None

    async def create(self, task_id, task, *, chunk_size=None, chunk_overlap=None):
        if self.durable:
            return await self._sql(import_queue.create_task, task_id, task, chunk_size, chunk_overlap)
        await (await get_async_redis(required=True)).set(self._key(task_id), json.dumps(task, ensure_ascii=False), ex=self.ttl)

    async def update(self, task_id, **updates):
        if self.durable:
            return await self._sql(import_queue.update_task, task_id, **updates)
        task = await self.get(task_id)
        if task is None:
            logger.warning('文档导入任务状态不存在：task_id=%s', task_id)
            return
        task.update(updates)
        await self.create(task_id, task)

    async def acquire(self, task_id, timeout):
        return bool(await (await get_async_redis(required=True)).set(self.slot_key, task_id, nx=True, ex=timeout))

    async def release(self, task_id):
        redis = await get_async_redis(required=True)
        try:
            await redis.eval(import_tasks.RELEASE_SLOT_LUA, 1, self.slot_key, task_id)
        except AttributeError:
            if await redis.get(self.slot_key) == task_id:
                await redis.delete(self.slot_key)

    async def mark_failed(self, task_id, error):
        task = await self.get(task_id)
        if task and task.get('status') in {'queued', 'processing'}:
            await self.update(task_id, status='failed', error=error)
        await self.release(task_id)
