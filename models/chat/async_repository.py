"""Native asynchronous session persistence; synchronous compatibility stays separate."""
import json
import time
import uuid

from sqlalchemy import delete, func, select
from sqlalchemy.orm import load_only

from config import config
from client.redis_client import get_async_redis
from models.storage.database import get_async_database, insert_missing
from models.chat.repository import ChatSession, ChatMessage, UserSession, ContextHistory, write_session_mode


class AsyncSessionRepository:

    def __init__(self, database=None):
        self.database = database or get_async_database()

    @staticmethod
    async def locked(session, session_id):
        await session.run_sync(insert_missing, ChatSession, {'session_id': session_id, 'context_json': '[]', 'mode_json': '{}', 'updated_at': 0, 'revision': uuid.uuid4().hex})
        return await session.scalar(select(ChatSession).where(ChatSession.session_id == session_id).with_for_update())

    async def save_message(self, session_id, message):
        async with self.database.transaction() as session:
            row = await self.locked(session, session_id)
            session.add(ChatMessage(session_id=session_id, payload_json=json.dumps(message, ensure_ascii=False)))
            context = json.loads(row.context_json)
            context.append(message)
            row.context_json = json.dumps(context[-config.MAX_SESSION_MESSAGES:], ensure_ascii=False)
            row.updated_at = int(time.time() * 1000)
            row.revision = uuid.uuid4().hex

    async def history(self, session_id, full=False, limit=None):
        if not full:
            async with self.database.transaction() as session:
                row = await session.scalar(select(ChatSession).options(load_only(ChatSession.revision)).where(ChatSession.session_id == session_id))
                revision = row.revision if row else None
            messages = []
            if revision is not None:
                cache_key = 'myai:cache:chat:' + session_id
                cached = None
                try:
                    raw = await (await get_async_redis()).get(cache_key)
                    cached = json.loads(raw) if raw else None
                except Exception:
                    pass
                if isinstance(cached, dict) and cached.get('revision') == revision and isinstance(cached.get('messages'), list):
                    messages = cached['messages']
                else:
                    async with self.database.transaction() as session:
                        row = await session.get(ChatSession, session_id)
                        if row:
                            messages = json.loads(row.context_json)
                            revision = row.revision
                        else:
                            revision = None
                    if revision is not None:
                        try:
                            await (await get_async_redis()).setex(cache_key, 600, json.dumps({'revision': revision, 'messages': messages}, ensure_ascii=False))
                        except Exception:
                            pass
            result = messages[-limit:] if limit is not None and limit > 0 else [] if limit == 0 else messages
            return ContextHistory(result, revision)
        async with self.database.transaction() as session:
            query = select(ChatMessage.payload_json).where(ChatMessage.session_id == session_id).order_by(ChatMessage.id)
            messages = [json.loads(raw) for raw in await session.scalars(query)]
        return messages[-limit:] if limit is not None and limit > 0 else [] if limit == 0 else messages

    async def attachment_referenced_elsewhere(self, file_id, excluding_session_id):
        async with self.database.transaction() as session:
            return await session.scalar(select(ChatMessage.id).where(ChatMessage.session_id != excluding_session_id, ChatMessage.payload_json.like(f'%{file_id}%')).limit(1)) is not None

    async def summary(self, session_id, summary, keep_messages, expected_history):
        async with self.database.transaction() as session:
            row = await self.locked(session, session_id)
            if expected_history is not None and json.loads(row.context_json) != expected_history:
                return False
            expected_revision = getattr(expected_history, 'revision', None)
            if expected_revision is not None and expected_revision != row.revision:
                return False
            row.context_json = json.dumps([{'role': 'system', 'content': summary}, *keep_messages], ensure_ascii=False)
            row.updated_at = int(time.time() * 1000)
            row.revision = uuid.uuid4().hex
        return True

    async def delete(self, session_id):
        async with self.database.transaction() as session:
            row = await self.locked(session, session_id)
            await session.execute(delete(ChatMessage).where(ChatMessage.session_id == session_id))
            await session.execute(delete(UserSession).where(UserSession.session_id == session_id))
            await session.delete(row)

    async def mode(self, session_id, value=None):
        async with self.database.transaction() as session:
            if value is None:
                row = await session.get(ChatSession, session_id)
                return json.loads(row.mode_json) if row else {}
            row = await self.locked(session, session_id)
            write_session_mode(row, value)

    async def bind(self, username, session_id, name, mode=None):
        async with self.database.transaction() as session:
            row = await self.locked(session, session_id)
            await session.run_sync(insert_missing, UserSession, {'username': username, 'session_id': session_id, 'session_name': name})
            binding = await session.get(UserSession, (username, session_id))
            binding.session_name = name
            if mode is not None:
                write_session_mode(row, mode, from_turn=True)

    async def owns(self, username, session_id):
        async with self.database.transaction() as session:
            return await session.get(UserSession, (username, session_id)) is not None

    async def rename(self, username, session_id, name):
        async with self.database.transaction() as session:
            await self.locked(session, session_id)
            row = await session.get(UserSession, (username, session_id))
            if row is None:
                return False
            row.session_name = name
            return True

    async def unbind(self, username, session_id):
        async with self.database.transaction() as session:
            row = await self.locked(session, session_id)
            await session.execute(delete(UserSession).where(UserSession.username == username, UserSession.session_id == session_id))
            row.mode_json = '{}'

    async def pin(self, username, session_id, pinned):
        async with self.database.transaction() as session:
            row = await session.scalar(select(UserSession).where(UserSession.username == username, UserSession.session_id == session_id).with_for_update())
            if row is None:
                return False
            row.is_pinned = int(pinned)
            return True

    async def list_sessions(self, username=None):
        async with self.database.transaction() as session:
            count = select(func.count(ChatMessage.id)).where(ChatMessage.session_id == ChatSession.session_id).correlate(ChatSession).scalar_subquery()
            query = select(ChatSession, count)
            if username is not None:
                query = query.add_columns(UserSession.session_name, UserSession.is_pinned).join(UserSession, UserSession.session_id == ChatSession.session_id).where(UserSession.username == username).order_by(UserSession.is_pinned.desc())
            query = query.order_by(ChatSession.updated_at.desc(), ChatSession.session_id)
            result = []
            for values in await session.execute(query):
                row, count = values[:2]
                item = {'session_id': row.session_id, 'message_count': count or 0}
                if username is not None:
                    item.update(session_name=values[2], updated_at=row.updated_at, **json.loads(row.mode_json))
                    item['is_pinned'] = bool(values[3])
                result.append(item)
            return result

    async def context_count(self, session_id):
        return len(await self.history(session_id))
