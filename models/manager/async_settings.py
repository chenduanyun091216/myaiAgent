"""Native MySQL/Redis settings with the same revision and write-lock rules."""
from client.async_redis_bridge import RedisBridge
from models.storage.database import get_async_database
from models.storage.async_operation import run_orm_operation
from models.manager import settings


async def load_setting(key, *, database=None):
    redis = RedisBridge()
    return await run_orm_operation(database or get_async_database(), lambda storage:
        settings.load_setting(key, database=storage, redis_getter=lambda: redis))


async def save_setting(key, value, *, defaults=None, normalize=None, database=None):
    redis = RedisBridge()
    return await run_orm_operation(database or get_async_database(), lambda storage:
        settings.save_setting(key, value, lambda: redis, defaults=defaults, normalize=normalize, database=storage))
