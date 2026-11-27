"""Durable messages and a separate, bounded LLM context."""

import json
import time
import uuid

from sqlalchemy import BigInteger, Integer, String, Text, delete, func, select
from sqlalchemy.dialects.mysql import LONGTEXT
from sqlalchemy.orm import Mapped, load_only, mapped_column

from config import config
from client.redis_client import get_redis
from models.storage.database import Base, get_database, identifier_type, insert_missing

_JSON = Text().with_variant(LONGTEXT(), 'mysql')


def write_session_mode(row, value, *, from_turn=False):
    stored = json.loads(row.mode_json)
    # A turn can finish after the user explicitly changes the composer settings.
    if not from_turn or 'database_search' not in stored:
        row.mode_json = json.dumps({**stored, **value})


class ChatSession(Base):
    __tablename__ = 'myai_chat_session'
    session_id: Mapped[str] = mapped_column(identifier_type(191), primary_key=True)
    context_json: Mapped[str] = mapped_column(_JSON, default='[]')
    mode_json: Mapped[str] = mapped_column(Text, default='{}')
    updated_at: Mapped[int] = mapped_column(BigInteger, default=0)
    revision: Mapped[str] = mapped_column(String(32), default=lambda: uuid.uuid4().hex)


class ChatMessage(Base):
    __tablename__ = 'myai_chat_message'
    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, 'sqlite'), primary_key=True, autoincrement=True)
    session_id: Mapped[str] = mapped_column(identifier_type(191), index=True)
    payload_json: Mapped[str] = mapped_column(_JSON)


class UserSession(Base):
    __tablename__ = 'myai_chat_user_session'
    username: Mapped[str] = mapped_column(identifier_type(191), primary_key=True)
    session_id: Mapped[str] = mapped_column(identifier_type(191), primary_key=True, index=True)
    session_name: Mapped[str] = mapped_column(Text, default='')
    is_pinned: Mapped[int] = mapped_column(Integer, default=0, server_default='0', comment='用户是否置顶会话')


class ContextHistory(list):
    """Keep the snapshot version without adding fields to message JSON."""
    def __init__(self, messages, revision):
        super().__init__(messages)
        self.revision = revision


class SessionRepository:
    def __init__(self, database=None):
        self.database = database or get_database()

    @staticmethod
    def locked(session, session_id):
        insert_missing(session, ChatSession, {'session_id': session_id, 'context_json': '[]',
                                            'mode_json': '{}', 'updated_at': 0, 'revision': uuid.uuid4().hex})
        return session.scalar(select(ChatSession).where(ChatSession.session_id == session_id).with_for_update())

    def save_message(self, session_id, message):
        with self.database.transaction() as session:
            row = self.locked(session, session_id)
            session.add(ChatMessage(session_id=session_id, payload_json=json.dumps(message, ensure_ascii=False)))
            context = json.loads(row.context_json)
            context.append(message)
            row.context_json = json.dumps(context[-config.MAX_SESSION_MESSAGES:], ensure_ascii=False)
            row.updated_at = int(time.time() * 1000)
            row.revision = uuid.uuid4().hex

    def history(self, session_id, full=False, limit=None):
        if not full:
            with self.database.transaction() as session:
                row = session.scalar(select(ChatSession).options(load_only(ChatSession.revision)).where(ChatSession.session_id == session_id))
                revision = row.revision if row else None
            messages = []
            if revision is not None:
                cache_key = 'myai:cache:chat:' + session_id
                cached = None
                try:
                    raw = get_redis().get(cache_key)
                    cached = json.loads(raw) if raw else None
                except Exception:
                    pass
                if isinstance(cached, dict) and cached.get('revision') == revision and isinstance(cached.get('messages'), list):
                    messages = cached['messages']
                else:
                    with self.database.transaction() as session:
                        row = session.get(ChatSession, session_id)
                        if row:
                            messages = json.loads(row.context_json)
                            revision = row.revision
                        else:
                            revision = None
                    if revision is not None:
                        try:
                            get_redis().setex(cache_key, 600, json.dumps({'revision': revision, 'messages': messages}, ensure_ascii=False))
                        except Exception:
                            pass
            result = messages[-limit:] if limit is not None and limit > 0 else ([] if limit == 0 else messages)
            return ContextHistory(result, revision)
        with self.database.transaction() as session:
            query = select(ChatMessage.payload_json).where(ChatMessage.session_id == session_id).order_by(ChatMessage.id)
            messages = [json.loads(raw) for raw in session.scalars(query)]
        return messages[-limit:] if limit is not None and limit > 0 else ([] if limit == 0 else messages)

    def attachment_referenced_elsewhere(self, file_id, excluding_session_id):
        with self.database.transaction() as session:
            # Message payloads are durable JSON text; a conservative substring
            # match keeps a file if any other conversation still mentions its ID.
            return session.scalar(
                select(ChatMessage.id).where(
                    ChatMessage.session_id != excluding_session_id,
                    ChatMessage.payload_json.like(f'%{file_id}%'),
                ).limit(1)
            ) is not None

    def summary(self, session_id, summary, keep_messages, expected_history):
        with self.database.transaction() as session:
            row = self.locked(session, session_id)
            if expected_history is not None and json.loads(row.context_json) != expected_history:
                return False
            expected_revision = getattr(expected_history, 'revision', None)
            if expected_revision is not None and expected_revision != row.revision:
                return False
            row.context_json = json.dumps([{'role': 'system', 'content': summary}, *keep_messages], ensure_ascii=False)
            row.updated_at = int(time.time() * 1000)
            row.revision = uuid.uuid4().hex
        return True

    def delete(self, session_id):
        with self.database.transaction() as session:
            row = self.locked(session, session_id)
            session.execute(delete(ChatMessage).where(ChatMessage.session_id == session_id))
            session.execute(delete(UserSession).where(UserSession.session_id == session_id))
            session.delete(row)

    def mode(self, session_id, value=None):
        with self.database.transaction() as session:
            if value is None:
                row = session.get(ChatSession, session_id)
                return json.loads(row.mode_json) if row else {}
            row = self.locked(session, session_id)
            write_session_mode(row, value)

    def bind(self, username, session_id, name, mode=None):
        with self.database.transaction() as session:
            row = self.locked(session, session_id)
            insert_missing(session, UserSession, {'username': username, 'session_id': session_id, 'session_name': name})
            binding = session.get(UserSession, (username, session_id))
            binding.session_name = name
            if mode is not None:
                write_session_mode(row, mode, from_turn=True)

    def owns(self, username, session_id):
        with self.database.transaction() as session:
            return session.get(UserSession, (username, session_id)) is not None

    def rename(self, username, session_id, name):
        with self.database.transaction() as session:
            self.locked(session, session_id)
            row = session.get(UserSession, (username, session_id))
            if row is None:
                return False
            row.session_name = name
            return True

    def unbind(self, username, session_id):
        with self.database.transaction() as session:
            row = self.locked(session, session_id)
            session.execute(delete(UserSession).where(UserSession.username == username, UserSession.session_id == session_id))
            row.mode_json = '{}'

    def pin(self, username, session_id, pinned):
        with self.database.transaction() as session:
            row = session.scalar(select(UserSession).where(UserSession.username == username, UserSession.session_id == session_id).with_for_update())
            if row is None:
                return False
            row.is_pinned = int(pinned)
            return True

    def list_sessions(self, username=None):
        with self.database.transaction() as session:
            count = select(func.count(ChatMessage.id)).where(ChatMessage.session_id == ChatSession.session_id).correlate(ChatSession).scalar_subquery()
            query = select(ChatSession, count)
            if username is not None:
                query = query.add_columns(UserSession.session_name, UserSession.is_pinned).join(UserSession, UserSession.session_id == ChatSession.session_id).where(UserSession.username == username).order_by(UserSession.is_pinned.desc())
            query = query.order_by(ChatSession.updated_at.desc(), ChatSession.session_id)
            result = []
            for values in session.execute(query):
                row, count = values[:2]
                item = {'session_id': row.session_id, 'message_count': count or 0}
                if username is not None:
                    item.update(session_name=values[2], updated_at=row.updated_at, **json.loads(row.mode_json))
                    item['is_pinned'] = bool(values[3])
                result.append(item)
            return result

    def context_count(self, session_id):
        return len(self.history(session_id))
