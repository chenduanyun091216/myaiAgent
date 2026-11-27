import asyncio
from unittest import TestCase
from unittest.mock import AsyncMock, patch

from sqlalchemy import MetaData, create_engine, text
from sqlalchemy.pool import StaticPool

from models.chat.repository import ChatMessage, ChatSession, SessionRepository, UserSession
from models.chat.sessions import SessionService
from models.exceptions import InvalidRequestException
from models.storage.database import BusinessDatabase
from models.storage.schema_columns import ensure_missing_columns
from views import session_view


class JsonRequest:
    def __init__(self, data):
        self.data = data

    async def json(self):
        return self.data


class SessionPinningTest(TestCase):
    def setUp(self):
        self.engine = create_engine('sqlite://', poolclass=StaticPool, connect_args={'check_same_thread': False})
        for model in (ChatSession, ChatMessage, UserSession):
            model.__table__.create(self.engine)
        self.database = BusinessDatabase(self.engine)
        self.service = SessionService(SessionRepository(self.database))
        with self.database.transaction() as session:
            session.add_all([ChatSession(session_id='old', updated_at=1), ChatSession(session_id='new', updated_at=2)])
            session.add_all([UserSession(username='alice', session_id='old'), UserSession(username='alice', session_id='new'), UserSession(username='bob', session_id='old')])

    def tearDown(self):
        self.engine.dispose()

    def test_pin_persists_per_account_and_unpin_restores_time_order(self):
        self.assertTrue(self.service.pin_user_session('alice', 'old', True))
        fresh = SessionService(SessionRepository(self.database))
        self.assertEqual([row['session_id'] for row in fresh.get_user_sessions('alice')], ['old', 'new'])
        self.assertTrue(fresh.get_user_sessions('alice')[0]['is_pinned'])
        self.assertFalse(fresh.get_user_sessions('bob')[0]['is_pinned'])
        self.assertTrue(fresh.pin_user_session('alice', 'old', False))
        self.assertEqual([row['session_id'] for row in fresh.get_user_sessions('alice')], ['new', 'old'])
        self.assertFalse(fresh.pin_user_session('outsider', 'old', True))

    def call_pin(self, user, data):
        with patch.object(session_view, '_manager_chat_user_async', AsyncMock(return_value=(user, None))), patch.object(session_view, '_session_service', return_value=self.service):
            return asyncio.run(session_view.session_pin(JsonRequest(data)))

    def test_api_uses_signed_user_and_rejects_foreign_or_anonymous_pin(self):
        result = self.call_pin({'username': 'alice'}, {'name_code': 'bob', 'session_id': 'old', 'is_pinned': True})
        self.assertTrue(result['success'])
        self.assertTrue(self.service.get_user_sessions('alice')[0]['is_pinned'])
        self.assertFalse(self.service.get_user_sessions('bob')[0]['is_pinned'])
        self.assertEqual(self.call_pin({'username': 'other'}, {'session_id': 'old', 'is_pinned': True}).status_code, 403)
        self.assertEqual(self.call_pin(None, {'session_id': 'old', 'is_pinned': True}).status_code, 401)

    def test_pin_requires_boolean(self):
        for value in ('false', 1, None):
            with self.assertRaises(InvalidRequestException):
                self.call_pin({'username': 'alice'}, {'session_id': 'old', 'is_pinned': value})

    def test_existing_bindings_receive_unpinned_default(self):
        engine = create_engine('sqlite://')
        try:
            with engine.begin() as connection:
                connection.execute(text('CREATE TABLE jxai_chat_user_session (username VARCHAR(191), session_id VARCHAR(191), session_name TEXT, PRIMARY KEY (username, session_id))'))
                connection.execute(text("INSERT INTO jxai_chat_user_session VALUES ('alice', 'old', '原有对话')"))
            metadata = MetaData()
            UserSession.__table__.to_metadata(metadata)
            ensure_missing_columns(engine, metadata)
            ensure_missing_columns(engine, metadata)
            with engine.connect() as connection:
                self.assertEqual(connection.execute(text('SELECT session_name, is_pinned FROM jxai_chat_user_session')).one(), ('原有对话', 0))
        finally:
            engine.dispose()
