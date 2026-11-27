"""Native file metadata with the original storage and atomic-write rules."""
from sqlalchemy.util.concurrency import await_only

from client.orm_client import ORMClient
from models.files.storage import FileStorageService
from models.storage.async_operation import run_orm_operation
from models.storage.database import get_async_database
from utils.async_boundary import await_complete, call_service


class _NativeFileStorage(FileStorageService):
    def __init__(self, storage, validated_root):
        self.mysql_client = ORMClient(storage)
        self.root = validated_root

    def _persist_bytes(self, payload):
        return await_only(call_service(super()._persist_bytes, payload))

    def _persist_stream(self, stream, limit):
        return await_only(call_service(super()._persist_stream, stream, limit))

    def _format_file_metadata(self, row, allow_missing):
        return await_only(call_service(super()._format_file_metadata, row, allow_missing))

    def _path_from_row(self, row):
        return await_only(call_service(super()._path_from_row, row))

    def _read_blob(self, row):
        return await_only(call_service(super()._read_blob, row))

    def _unlink_blob(self, storage_key):
        return await_only(call_service(super()._unlink_blob, storage_key))


class AsyncFileStorageService:
    def __init__(self, root_dir=None, *, database=None):
        self.root_dir = root_dir
        self.database = database

    async def _call(self, method, *args, **kwargs):
        return await self.run_storage_operation(lambda service: getattr(service, method)(*args, **kwargs))

    async def run_storage_operation(self, operation):
        validated = await call_service(FileStorageService, mysql_client=object(), root_dir=self.root_dir)
        return await run_orm_operation(self.database or get_async_database(), lambda storage:
            operation(_NativeFileStorage(storage, validated.root)))

    async def check_metadata(self, check):
        return await run_orm_operation(self.database or get_async_database(), lambda storage: check(ORMClient(storage)))

    async def save_bytes(self, *args, **kwargs):
        # Once a blob write starts, keep its metadata/cleanup together even if
        # the upload caller disconnects. An uncertain commit is never replayed.
        return await await_complete(self._call('save_bytes', *args, **kwargs))

    async def save_stream(self, *args, **kwargs):
        return await await_complete(self._call('save_stream', *args, **kwargs))

    async def get_file(self, *args, **kwargs):
        return await self._call('get_file', *args, **kwargs)

    async def file_path(self, *args, **kwargs):
        return await self._call('file_path', *args, **kwargs)

    async def read_bytes(self, *args, **kwargs):
        return await self._call('read_bytes', *args, **kwargs)

    async def file_ref(self, *args, **kwargs):
        return await self._call('file_ref', *args, **kwargs)

    async def storage_stats(self, *args, **kwargs):
        return await self._call('storage_stats', *args, **kwargs)

    async def overview_stats(self, *args, **kwargs):
        return await self._call('overview_stats', *args, **kwargs)

    async def list_files(self, *args, **kwargs):
        return await self._call('list_files', *args, **kwargs)

    async def list_groups(self, *args, **kwargs):
        return await self._call('list_groups', *args, **kwargs)

    async def create_group(self, *args, **kwargs):
        return await self._call('create_group', *args, **kwargs)

    async def delete_group(self, *args, **kwargs):
        return await await_complete(self._call('delete_group', *args, **kwargs))

    async def assign_group(self, *args, **kwargs):
        return await await_complete(self._call('assign_group', *args, **kwargs))

    async def update_remark(self, *args, **kwargs):
        return await self._call('update_remark', *args, **kwargs)

    async def update_common_download(self, *args, **kwargs):
        return await self._call('update_common_download', *args, **kwargs)

    async def delete_file(self, *args, **kwargs):
        return await await_complete(self._call('delete_file', *args, **kwargs))
