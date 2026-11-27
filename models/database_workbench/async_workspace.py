"""Account-owned query drafts using native settings storage."""
from functools import partial

from client.async_redis_bridge import RedisBridge
from models.database_workbench import workspace
from models.manager import settings
from models.storage.async_operation import run_orm_operation
from models.storage.database import get_async_database


async def _call(method, *args):
    def execute(storage):
        redis = RedisBridge()
        loader = partial(settings.load_setting, database=storage, redis_getter=lambda: redis)
        kwargs = {'settings_loader': loader}
        if method is workspace.save_workspace:
            kwargs['settings_saver'] = partial(settings.save_setting, database=storage, redis_getter=lambda: redis)
        return method(*args, **kwargs)

    return await run_orm_operation(get_async_database(), execute)


async def load_workspace(username, database):
    return await _call(workspace.load_workspace, username, database)


async def load_last_database(username):
    return await _call(workspace.load_last_database, username)


async def save_workspace(username, payload):
    return await _call(workspace.save_workspace, username, payload)
