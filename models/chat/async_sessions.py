"""Online session operations use a native async repository, never a thread Session."""
from models.chat.async_repository import AsyncSessionRepository
from models.chat.sessions import SessionService
from models.exceptions import ServiceUnavailableException


class AsyncSessionService(SessionService):

    @property
    def repository(self):
        if self._repository is None:
            self._repository = AsyncSessionRepository()
        return self._repository

    async def save_message(self, session_id, role, content, extra=None):
        message = dict(extra) if extra else {}
        message.update(role=role, content=content)
        await self.repository.save_message(session_id, message)
        return True

    async def get_history(self, session_id, limit=None):
        """Bounded model context; summaries never delete the durable message log."""
        return await self.repository.history(session_id, limit=limit)

    async def get_full_history(self, session_id):
        return await self.repository.history(session_id, full=True)

    async def attachment_referenced_elsewhere(self, file_id, excluding_session_id):
        return await self.repository.attachment_referenced_elsewhere(file_id, excluding_session_id)

    async def delete_session(self, session_id):
        await self.repository.delete(session_id)
        return True

    async def trim_to_summary(self, session_id, summary, keep_messages, expected_history=None):
        return await self.repository.summary(session_id, summary, keep_messages, expected_history)

    async def list_sessions(self):
        return await self.repository.list_sessions()

    async def message_count(self, session_id):
        return await self.repository.context_count(session_id)

    async def set_session_chat_mode(self, session_id, mode, sql_mode=None, database_search=None, *, data_source_id=None):
        mode, sql_mode = self._normalize_chat_mode(mode, sql_mode)
        value = {'mode': mode, 'sql_mode': sql_mode}
        if database_search is not None:
            value['database_search'] = database_search
        if data_source_id is not None:
            value['data_source_id'] = data_source_id
        await self.repository.mode(session_id, value)
        return True

    async def get_session_chat_mode(self, session_id):
        return await self.repository.mode(session_id)

    async def bind_user_session(self, name_code, session_id, session_name='', mode=None, sql_mode=None):
        value = None
        if mode is not None:
            mode, sql_mode = self._normalize_chat_mode(mode, sql_mode)
            value = {'mode': mode, 'sql_mode': sql_mode}
        await self.repository.bind(name_code, session_id, session_name, value)
        return True

    async def owns_session(self, name_code, session_id):
        try:
            return await self.repository.owns(name_code, session_id)
        except Exception as exc:
            raise ServiceUnavailableException('无法核验会话归属') from exc

    async def get_user_sessions(self, name_code):
        return await self.repository.list_sessions(name_code)

    async def rename_user_session(self, name_code, session_id, session_name):
        return await self.repository.rename(name_code, session_id, session_name)

    async def pin_user_session(self, name_code, session_id, pinned):
        return await self.repository.pin(name_code, session_id, pinned)

    async def update_user_session_chat_mode(self, name_code, session_id, mode, sql_mode=None, database_search=None, *, data_source_id=None):
        if not await self.owns_session(name_code, session_id):
            return False
        return await self.set_session_chat_mode(session_id, mode, sql_mode, database_search, data_source_id=data_source_id)

    async def unbind_user_session(self, name_code, session_id):
        await self.repository.unbind(name_code, session_id)
        return True
