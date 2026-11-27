"""ORM-only WiChat rules on the native async SQLAlchemy driver.

The compatibility service/client is fresh for each invocation. Its thread-local
fields hold only its operation-local synchronous facade, never an AsyncSession
or state shared by concurrent requests. Files/retention/schema jobs stay outside.
"""
from sqlalchemy.util.concurrency import await_only

from client.orm_client import ORMClient, AsyncORMClient
from models.storage.database import get_async_database
from models.storage.async_operation import run_orm_operation
from models.wichat.service import WiChatService


class _CommittedClient(ORMClient):
    def notify_committed(self, recipients):
        from models.wichat.async_notifications import notify_committed
        await_only(notify_committed(recipients))


class AsyncWiChatService:
    def __init__(self, database=None):
        self.database = database or get_async_database()
        self.db = AsyncORMClient(self.database)

    async def _call(self, method, *args, **kwargs):
        def operation(storage):
            service = WiChatService(_CommittedClient(storage))
            return getattr(service, method)(*args, **kwargs)
        return await run_orm_operation(self.database, operation)

    async def ensure_abao_identity(self, *args, **kwargs):
        return await self._call('ensure_abao_identity', *args, **kwargs)

    async def ensure_abao_conversation(self, *args, **kwargs):
        return await self._call('ensure_abao_conversation', *args, **kwargs)

    async def is_abao_conversation(self, *args, **kwargs):
        return await self._call('is_abao_conversation', *args, **kwargs)

    async def find_message_by_client_id(self, *args, **kwargs):
        return await self._call('find_message_by_client_id', *args, **kwargs)

    async def is_member(self, *args, **kwargs):
        return await self._call('is_member', *args, **kwargs)

    async def conversation(self, *args, **kwargs):
        return await self._call('conversation', *args, **kwargs)

    async def contacts(self, *args, **kwargs):
        return await self._call('contacts', *args, **kwargs)

    async def forward_groups(self, *args, **kwargs):
        return await self._call('forward_groups', *args, **kwargs)

    async def user_profile(self, *args, **kwargs):
        return await self._call('user_profile', *args, **kwargs)

    async def conversations(self, *args, **kwargs):
        return await self._call('conversations', *args, **kwargs)

    async def reorder_conversations(self, *args, **kwargs):
        return await self._call('reorder_conversations', *args, **kwargs)

    async def pin_conversation(self, *args, **kwargs):
        return await self._call('pin_conversation', *args, **kwargs)

    async def hide_conversation(self, *args, **kwargs):
        return await self._call('hide_conversation', *args, **kwargs)

    async def add_group_members(self, *args, **kwargs):
        return await self._call('add_group_members', *args, **kwargs)

    async def remove_group_member(self, *args, **kwargs):
        return await self._call('remove_group_member', *args, **kwargs)

    async def rename_group(self, *args, **kwargs):
        return await self._call('rename_group', *args, **kwargs)

    async def update_group_remark(self, *args, **kwargs):
        return await self._call('update_group_remark', *args, **kwargs)

    async def group_details(self, *args, **kwargs):
        return await self._call('group_details', *args, **kwargs)

    async def disband_group(self, *args, **kwargs):
        return await self._call('disband_group', *args, **kwargs)

    async def ensure_sendable(self, *args, **kwargs):
        return await self._call('ensure_sendable', *args, **kwargs)

    async def mark_read(self, *args, **kwargs):
        return await self._call('mark_read', *args, **kwargs)

    async def add_favorites(self, *args, **kwargs):
        return await self._call('add_favorites', *args, **kwargs)

    async def remove_favorites(self, *args, **kwargs):
        return await self._call('remove_favorites', *args, **kwargs)

    async def favorites(self, *args, **kwargs):
        return await self._call('favorites', *args, **kwargs)

    async def forward_messages(self, *args, **kwargs):
        return await self._call('forward_messages', *args, **kwargs)

    async def recall_message(self, *args, **kwargs):
        return await self._call('recall_message', *args, **kwargs)

    async def begin_message_generation(self, *args, **kwargs):
        return await self._call('begin_message_generation', *args, **kwargs)

    async def end_message_generation(self, *args, **kwargs):
        return await self._call('end_message_generation', *args, **kwargs)

    async def hide_messages(self, *args, **kwargs):
        return await self._call('hide_messages', *args, **kwargs)

    async def search(self, *args, **kwargs):
        return await self._call('search', *args, **kwargs)

    async def direct(self, *args, **kwargs):
        return await self._call('direct', *args, **kwargs)

    async def create_group(self, *args, **kwargs):
        return await self._call('create_group', *args, **kwargs)

    async def messages(self, *args, **kwargs):
        return await self._call('messages', *args, **kwargs)

    async def quoted_message(self, *args, **kwargs):
        return await self._call('quoted_message', *args, **kwargs)

    async def send(self, *args, **kwargs):
        return await self._call('send', *args, **kwargs)

    async def expired_attachments(self, *args, **kwargs):
        return await self._call('expired_attachments', *args, **kwargs)

    async def mark_attachment_expired(self, *args, **kwargs):
        return await self._call('mark_attachment_expired', *args, **kwargs)

    async def update_avatar(self, *args, **kwargs):
        return await self._call('update_avatar', *args, **kwargs)
