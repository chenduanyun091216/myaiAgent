"""Session persistence isolated by embedded application and person code."""

import json
import time
import uuid

from sqlalchemy import BigInteger, Index, Integer, String, Text, delete, func, select
from sqlalchemy.dialects.mysql import LONGTEXT
from sqlalchemy.orm import Mapped, mapped_column

from config import config
from models.chat.async_sessions import AsyncSessionService
from models.chat.repository import ContextHistory, write_session_mode
from models.storage.database import Base, get_async_database, get_database, identifier_type, insert_missing

_JSON = Text().with_variant(LONGTEXT(), 'mysql')


class EmbedChatSession(Base):
    __tablename__ = 'myai_chat_embed_session'
    __table_args__ = (
        Index('ix_chat_embed_session_owner_updated', 'app_id', 'namecode', 'updated_at', 'session_id'),
        Base.__table_args__,
    )

    session_id: Mapped[str] = mapped_column(identifier_type(191), primary_key=True)
    app_id: Mapped[str] = mapped_column(identifier_type(40), nullable=False, comment='宿主应用标识')
    subject: Mapped[str] = mapped_column(identifier_type(128), nullable=False, comment='宿主登录身份标识')
    namecode: Mapped[str] = mapped_column(identifier_type(64), nullable=False, comment='人员编号及历史归属标识')
    title: Mapped[str] = mapped_column(String(120), default='')
    context_json: Mapped[str] = mapped_column(_JSON, default='[]')
    mode_json: Mapped[str] = mapped_column(Text, default='{}')
    updated_at: Mapped[int] = mapped_column(BigInteger, default=0)
    revision: Mapped[str] = mapped_column(String(32), default=lambda: uuid.uuid4().hex)
    is_pinned: Mapped[int] = mapped_column(Integer, default=0, server_default='0')


class EmbedChatMessage(Base):
    __tablename__ = 'myai_chat_embed_message'
    __table_args__ = (Base.__table_args__,)

    id: Mapped[int] = mapped_column(BigInteger().with_variant(Integer, 'sqlite'), primary_key=True,
                                    autoincrement=True)
    session_id: Mapped[str] = mapped_column(identifier_type(191), index=True, nullable=False)
    payload_json: Mapped[str] = mapped_column(_JSON, nullable=False)


class EmbedSessionNotFound(Exception):
    pass


class EmbedHistory:
    """Async repository for the embedded branch of the shared chat APIs."""

    def __init__(self, identity):
        self.identity = identity
        self.database = get_async_database()

    def _owned(self):
        return select(EmbedChatSession).where(EmbedChatSession.app_id == self.identity.app_id,
                                              EmbedChatSession.namecode == self.identity.namecode)

    async def _session(self, db, session_id, *, lock=False):
        query = self._owned().where(EmbedChatSession.session_id == session_id)
        row = await db.scalar(query.with_for_update() if lock else query)
        if row is None:
            raise EmbedSessionNotFound
        return row

    def _check_namecode(self, namecode):
        if namecode is not None and namecode != self.identity.namecode:
            raise EmbedSessionNotFound

    async def save_message(self, session_id, message):
        async with self.database.transaction() as db:
            row = await self._session(db, session_id, lock=True)
            context = json.loads(row.context_json)
            if message.get('role') == 'user' and not context and row.title == '新对话':
                row.title = ' '.join(str(message.get('content') or '').split())[:36] or '新对话'
            db.add(EmbedChatMessage(session_id=session_id,
                                    payload_json=json.dumps(message, ensure_ascii=False)))
            context.append(message)
            row.context_json = json.dumps(context[-config.MAX_SESSION_MESSAGES:], ensure_ascii=False)
            row.updated_at = time.time_ns() // 1_000_000
            row.revision = uuid.uuid4().hex

    async def history(self, session_id, full=False, limit=None):
        async with self.database.transaction() as db:
            if full:
                query = select(EmbedChatMessage.payload_json).join(
                    EmbedChatSession, EmbedChatSession.session_id == EmbedChatMessage.session_id,
                ).where(EmbedChatSession.app_id == self.identity.app_id,
                        EmbedChatSession.namecode == self.identity.namecode,
                        EmbedChatSession.session_id == session_id).order_by(EmbedChatMessage.id)
                messages = [json.loads(raw) for raw in await db.scalars(query)]
                return messages[-limit:] if limit is not None and limit > 0 else [] if limit == 0 else messages

            row = await db.scalar(self._owned().where(EmbedChatSession.session_id == session_id))
            messages = json.loads(row.context_json) if row else []
            result = messages[-limit:] if limit is not None and limit > 0 else [] if limit == 0 else messages
            return ContextHistory(result, row.revision if row else None)

    async def attachment_referenced_elsewhere(self, file_id, excluding_session_id):
        async with self.database.transaction() as db:
            return await db.scalar(select(EmbedChatMessage.id).join(
                EmbedChatSession, EmbedChatSession.session_id == EmbedChatMessage.session_id,
            ).where(EmbedChatSession.app_id == self.identity.app_id,
                    EmbedChatSession.namecode == self.identity.namecode,
                    EmbedChatMessage.session_id != excluding_session_id,
                    EmbedChatMessage.payload_json.like(f'%{file_id}%')).limit(1)) is not None

    async def summary(self, session_id, summary, keep_messages, expected_history):
        async with self.database.transaction() as db:
            row = await self._session(db, session_id, lock=True)
            if expected_history is not None and json.loads(row.context_json) != expected_history:
                return False
            expected_revision = getattr(expected_history, 'revision', None)
            if expected_revision is not None and expected_revision != row.revision:
                return False
            row.context_json = json.dumps([{'role': 'system', 'content': summary}, *keep_messages], ensure_ascii=False)
            row.updated_at = time.time_ns() // 1_000_000
            row.revision = uuid.uuid4().hex
        return True

    async def delete(self, session_id):
        async with self.database.transaction() as db:
            row = await self._session(db, session_id, lock=True)
            await db.execute(delete(EmbedChatMessage).where(EmbedChatMessage.session_id == row.session_id))
            await db.delete(row)

    async def mode(self, session_id, value=None):
        async with self.database.transaction() as db:
            if value is None:
                row = await db.scalar(self._owned().where(EmbedChatSession.session_id == session_id))
                return json.loads(row.mode_json) if row else {}
            row = await self._session(db, session_id, lock=True)
            write_session_mode(row, value)

    async def bind(self, namecode, session_id, name='', mode=None):
        self._check_namecode(namecode)
        async with self.database.transaction() as db:
            await db.run_sync(insert_missing, EmbedChatSession, {
                'session_id': session_id, 'app_id': self.identity.app_id, 'namecode': self.identity.namecode,
                # The former ticket identity column stays for compatibility with existing rows.
                'subject': self.identity.namecode, 'title': name or '新对话',
            })
            row = await self._session(db, session_id, lock=True)
            if name:
                row.title = name
            if mode is not None:
                write_session_mode(row, mode, from_turn=True)

    async def owns(self, namecode, session_id):
        if namecode != self.identity.namecode:
            return False
        async with self.database.transaction() as db:
            return await db.scalar(self._owned().where(EmbedChatSession.session_id == session_id)) is not None

    async def rename(self, namecode, session_id, title):
        self._check_namecode(namecode)
        try:
            await self.rename_owned(session_id, title)
        except EmbedSessionNotFound:
            return False
        return True

    async def rename_owned(self, session_id, title):
        async with self.database.transaction() as db:
            row = await self._session(db, session_id, lock=True)
            row.title = title

    async def pin(self, namecode, session_id, pinned):
        self._check_namecode(namecode)
        async with self.database.transaction() as db:
            try:
                row = await self._session(db, session_id, lock=True)
            except EmbedSessionNotFound:
                return False
            row.is_pinned = int(bool(pinned))
            return True

    async def list_sessions(self, namecode=None):
        if namecode is not None and namecode != self.identity.namecode:
            return []
        return await self._listed_sessions(0, 100000)

    async def _listed_sessions(self, offset, limit):
        count = select(func.count(EmbedChatMessage.id)).where(
            EmbedChatMessage.session_id == EmbedChatSession.session_id,
        ).correlate(EmbedChatSession).scalar_subquery()
        async with self.database.transaction() as db:
            rows = list(await db.execute(self._owned().add_columns(count).order_by(
                EmbedChatSession.is_pinned.desc(), EmbedChatSession.updated_at.desc(),
                EmbedChatSession.session_id.desc(),
            ).offset(offset).limit(limit)))
            return [{'session_id': row.session_id, 'title': row.title or '新对话',
                     'session_name': row.title or '新对话', 'updated_at': row.updated_at,
                     'message_count': count or 0, 'is_pinned': bool(row.is_pinned),
                     **json.loads(row.mode_json)} for row, count in rows]

    async def context_count(self, session_id):
        return len(await self.history(session_id))

class EmbedSummaryService:
    """Sync summary writer used by the existing background summarizer."""

    def __init__(self, identity):
        self.identity = identity
        self.database = get_database()

    def trim_to_summary(self, session_id, summary, keep_messages, expected_history=None):
        with self.database.transaction() as db:
            row = db.scalar(select(EmbedChatSession).where(
                EmbedChatSession.app_id == self.identity.app_id,
                EmbedChatSession.namecode == self.identity.namecode,
                EmbedChatSession.session_id == session_id,
            ).with_for_update())
            if row is None:
                return False
            if expected_history is not None and json.loads(row.context_json) != expected_history:
                return False
            expected_revision = getattr(expected_history, 'revision', None)
            if expected_revision is not None and expected_revision != row.revision:
                return False
            row.context_json = json.dumps([{'role': 'system', 'content': summary}, *keep_messages], ensure_ascii=False)
            row.updated_at = time.time_ns() // 1_000_000
            row.revision = uuid.uuid4().hex
        return True


class EmbedSessionService(AsyncSessionService):
    def __init__(self, identity):
        super().__init__(EmbedHistory(identity))
        self.summary_service = EmbedSummaryService(identity)
