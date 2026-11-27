import json

from models.chat.repository import SessionRepository
from models.exceptions import ServiceUnavailableException


class SessionService:
    def __init__(self, repository=None):
        self._repository = repository

    @property
    def repository(self):
        if self._repository is None:
            self._repository = SessionRepository()
        return self._repository

    @staticmethod
    def _decode_history(raw):
        messages = [json.loads(message) for message in raw]
        if messages and messages[0].get('role') == 'system':
            return messages
        return list(reversed(messages))

    @staticmethod
    def _normalize_chat_mode(mode, sql_mode):
        mode = str(mode or 'llm').strip().lower()
        return (mode if mode in ('llm', 'search', 'agent') else 'llm', 'agent_nl2sql')

    def save_message(self, session_id, role, content, extra=None):
        message = dict(extra) if extra else {}
        message.update(role=role, content=content)
        self.repository.save_message(session_id, message)
        return True

    def get_history(self, session_id, limit=None):
        """Bounded model context; summaries never delete the durable message log."""
        return self.repository.history(session_id, limit=limit)

    def get_full_history(self, session_id):
        return self.repository.history(session_id, full=True)

    def attachment_referenced_elsewhere(self, file_id, excluding_session_id):
        return self.repository.attachment_referenced_elsewhere(file_id, excluding_session_id)

    def delete_session(self, session_id):
        self.repository.delete(session_id)
        return True

    def trim_to_summary(self, session_id, summary, keep_messages, expected_history=None):
        return self.repository.summary(session_id, summary, keep_messages, expected_history)

    def list_sessions(self):
        return self.repository.list_sessions()

    def message_count(self, session_id):
        # Existing callers use this to decide when to summarize model context.
        return self.repository.context_count(session_id)

    def set_session_chat_mode(self, session_id, mode, sql_mode=None, database_search=None, *, data_source_id=None):
        mode, sql_mode = self._normalize_chat_mode(mode, sql_mode)
        value = {'mode': mode, 'sql_mode': sql_mode}
        if database_search is not None:
            value['database_search'] = database_search
        if data_source_id is not None:
            value['data_source_id'] = data_source_id
        self.repository.mode(session_id, value)
        return True

    def get_session_chat_mode(self, session_id):
        return self.repository.mode(session_id)

    def bind_user_session(self, name_code, session_id, session_name='', mode=None, sql_mode=None):
        value = None
        if mode is not None:
            mode, sql_mode = self._normalize_chat_mode(mode, sql_mode)
            value = {'mode': mode, 'sql_mode': sql_mode}
        self.repository.bind(name_code, session_id, session_name, value)
        return True

    def owns_session(self, name_code, session_id):
        try:
            return self.repository.owns(name_code, session_id)
        except Exception as exc:
            raise ServiceUnavailableException('无法核验会话归属') from exc

    def get_user_sessions(self, name_code):
        return self.repository.list_sessions(name_code)

    def rename_user_session(self, name_code, session_id, session_name):
        return self.repository.rename(name_code, session_id, session_name)

    def pin_user_session(self, name_code, session_id, pinned):
        return self.repository.pin(name_code, session_id, pinned)

    def update_user_session_chat_mode(self, name_code, session_id, mode, sql_mode=None, database_search=None, *, data_source_id=None):
        if not self.owns_session(name_code, session_id):
            return False
        return self.set_session_chat_mode(session_id, mode, sql_mode, database_search, data_source_id=data_source_id)

    def unbind_user_session(self, name_code, session_id):
        self.repository.unbind(name_code, session_id)
        return True
