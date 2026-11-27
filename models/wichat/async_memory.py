"""Native MySQL for online memory reads and edits."""
from models.storage.async_operation import run_orm_operation
from models.storage.database import get_async_database
from models.wichat.memory import AbaoMemoryService


async def run_memory_operation(method, *args, **kwargs):
    return await run_orm_operation(get_async_database(), lambda storage:
        getattr(AbaoMemoryService(storage), method)(*args, **kwargs))
