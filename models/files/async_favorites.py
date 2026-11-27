"""Account-owned favorites on native ORM with isolated private file IO."""
from sqlalchemy.util.concurrency import await_only

from client.orm_client import ORMClient
from config import config
from models.files.favorites import PersonalFavoritesService
from models.storage.async_operation import run_orm_operation
from models.storage.database import get_async_database
from utils.async_boundary import await_complete, call_service


class _NativeFavorites(PersonalFavoritesService):
    def __init__(self, storage, root, limit):
        self.db = ORMClient(storage)
        self.root = root
        self.max_file_bytes = limit

    def _write_attachment(self, destination, data):
        return await_only(call_service(super()._write_attachment, destination, data))

    def _remove_attachment(self, path):
        return await_only(call_service(super()._remove_attachment, path))

    def _existing_attachment(self, path):
        return await_only(call_service(super()._existing_attachment, path))


class AsyncPersonalFavoritesService:
    def __init__(self, root_dir=None, *, database=None):
        self.root_dir = root_dir
        self.database = database
        self.max_file_bytes = min(int(config.FILE_STORAGE_MAX_BYTES), 256 * 1024 * 1024)

    async def _call(self, method, *args, **kwargs):
        validated = await call_service(PersonalFavoritesService, mysql_client=object(), root_dir=self.root_dir)
        return await run_orm_operation(self.database or get_async_database(), lambda storage:
            getattr(_NativeFavorites(storage, validated.root, self.max_file_bytes), method)(*args, **kwargs))

    async def list(self, *args, **kwargs):
        return await self._call('list', *args, **kwargs)

    async def get(self, *args, **kwargs):
        return await self._call('get', *args, **kwargs)

    async def create(self, *args, **kwargs):
        return await self._call('create', *args, **kwargs)

    async def update(self, *args, **kwargs):
        return await self._call('update', *args, **kwargs)

    async def set_pinned(self, *args, **kwargs):
        return await self._call('set_pinned', *args, **kwargs)

    async def upload(self, *args, **kwargs):
        return await await_complete(self._call('upload', *args, **kwargs))

    async def file_path(self, *args, **kwargs):
        return await self._call('file_path', *args, **kwargs)

    async def file_for_viewer(self, *args, **kwargs):
        return await self._call('file_for_viewer', *args, **kwargs)

    async def delete(self, *args, **kwargs):
        return await await_complete(self._call('delete', *args, **kwargs))
