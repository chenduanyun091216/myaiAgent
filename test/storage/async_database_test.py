"""Async transactions own their Session; no application database is contacted."""
import asyncio
import unittest

from sqlalchemy import Integer, String, insert, select
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.orm import DeclarativeBase, mapped_column

from models.storage.database import AsyncBusinessDatabase
from client.orm_client import AsyncORMClient


class Tables(DeclarativeBase):
    pass


class Entry(Tables):
    __tablename__ = 'async_entries'
    id = mapped_column(Integer, primary_key=True)
    value = mapped_column(String(32))


class AsyncDatabaseTest(unittest.IsolatedAsyncioTestCase):
    async def test_native_files_keep_content_addressing_permissions_and_cancelled_write_cleanup(self):
        import io
        from pathlib import Path
        import tempfile
        import threading
        from unittest.mock import patch
        from models.files.async_storage import AsyncFileStorageService
        from models.files.entities import StoredFile, FileGroup, FileGroupMember
        from models.wichat.entities import ChatAttachment, ChatMember
        from models.files.storage import FileStorageError, FileStorageService

        async with self.database.engine.begin() as connection:
            for model in (StoredFile, FileGroup, FileGroupMember, ChatAttachment, ChatMember):
                await connection.run_sync(model.__table__.create, checkfirst=True)
        with tempfile.TemporaryDirectory(prefix='jxai-native-files-qa.') as folder:
            files = AsyncFileStorageService(folder, database=self.database)
            first = await files.save_bytes(b'content', 'first.txt', created_by='native-files')
            second = await files.save_stream(io.BytesIO(b'content'), 'second.txt', created_by='native-other', max_bytes=8)
            with self.assertRaisesRegex(FileStorageError, '大小限制'):
                await files.save_stream(io.BytesIO(b'too long'), 'overflow.txt', max_bytes=3)
            self.assertFalse(any(files_path.name.startswith('.upload-') for files_path in Path(folder).iterdir()))
            path = await files.file_path(first['file_id'])
            self.assertEqual(path, await files.file_path(second['file_id']))
            group = await files.create_group('QA', 'native-files')
            await files.assign_group(first['file_id'], group['group_id'], 'native-files')
            with self.assertRaises(PermissionError):
                await files.assign_group(second['file_id'], group['group_id'], 'native-files')
            await files.update_common_download(first['file_id'], True, 'native-files')
            self.assertFalse(await files.delete_file(first['file_id'], is_admin=True))
            self.assertTrue(await files.delete_file(first['file_id'], is_admin=True, preserve_common_download=False))
            self.assertEqual(await files.read_bytes(second['file_id']), b'content')
            self.assertTrue(await files.delete_file(second['file_id'], 'native-other'))
            self.assertFalse(path.exists())

            original = FileStorageService._persist_bytes
            started, release = threading.Event(), threading.Event()

            def slow_persist(storage, data):
                started.set()
                if not release.wait(3):
                    raise AssertionError('test did not release disk operation')
                return original(storage, data)

            with patch.object(FileStorageService, '_persist_bytes', slow_persist):
                pending = asyncio.create_task(files.save_bytes(b'owned', 'cancelled.txt', created_by='native-files'))
                try:
                    self.assertTrue(await asyncio.to_thread(started.wait, 2))
                    pending.cancel()
                    await asyncio.sleep(0.01)
                    self.assertFalse(pending.done())
                    self.assertEqual(await self.client.execute_query(select(Entry.__table__)), [])
                finally:
                    release.set()
                with self.assertRaises(asyncio.CancelledError):
                    await pending
            listed = await files.list_files('native-files', query='cancelled.txt')
            self.assertEqual(listed['total'], 1)
            self.assertEqual(await files.read_bytes(listed['files'][0]['file_id']), b'owned')
            await files.delete_file(listed['files'][0]['file_id'], 'native-files')

    async def test_online_app_and_chat_configuration_use_native_storage(self):
        from unittest.mock import AsyncMock, patch
        from client.async_resources import async_resource_scope
        from models.manager.settings import RuntimeSetting
        from models.manager import async_config
        from models.chat import async_config as chat_config

        async with self.database.engine.begin() as connection:
            await connection.run_sync(RuntimeSetting.__table__.create, checkfirst=True)
        async with async_resource_scope() as resources:
            # This fixture owns the database; prevent scope teardown closing it
            # before the normal database contract teardown.
            resources.database = self.database
            resources.redis = AsyncMock(get=AsyncMock(return_value=None))
            try:
                saved = await async_config.update_app_config({'system_prompt': 'QA prompt', 'rag_top_k': 14})
                self.assertEqual(saved['system_prompt'], 'QA prompt')
                self.assertEqual((await async_config.get_app_config())['rag_top_k'], 14)
                await async_config.update_app_config({'rag_top_k': 16})
                self.assertEqual((await async_config.get_app_config())['system_prompt'], 'QA prompt')
                self.assertEqual((await async_config.get_app_config())['rag_top_k'], 16)
                with self.assertRaises(ValueError):
                    await async_config.update_app_config({'cookie_aes_key': 'invalid'})
                self.assertEqual((await async_config.get_app_config(force_refresh=True))['rag_top_k'], 16)
                with patch('models.cache.schema.schedule_refresh') as refresh:
                    await chat_config.update_chat_config({'sql_table_scope': ['qa'], 'sql_enabled': True})
                    refresh.assert_called_once_with('sql_table_scope_saved')
                await chat_config.update_chat_config({'rag_collection': [], 'rag_enabled': True})
                current = await chat_config.get_chat_config()
                self.assertFalse(current['rag_enabled'])
                self.assertEqual(current['sql_table_scope'], ['qa'])
            finally:
                resources.database = None

    async def test_native_settings_revision_cache_and_failed_normalization(self):
        import json
        from unittest.mock import AsyncMock, patch
        from client.async_resources import async_resource_scope
        from models.manager.settings import RuntimeSetting
        from models.manager.async_settings import load_setting, save_setting

        async with self.database.engine.begin() as connection:
            await connection.run_sync(RuntimeSetting.__table__.create, checkfirst=True)
        values = {}

        async def get(key):
            return values.get(key)

        async def setex(key, ttl, value):
            values[key] = value

        async with async_resource_scope() as resources:
            resources.redis = AsyncMock(get=get, setex=setex)
            await save_setting('qa', {'first': 1}, database=self.database)
            await save_setting('qa', {'second': 2}, database=self.database)
            self.assertEqual(await load_setting('qa', database=self.database), {'first': 1, 'second': 2})
            cached = json.loads(values['jxai:cache:settings:qa'])
            self.assertEqual(cached['revision'], 2)
            values['jxai:cache:settings:qa'] = json.dumps({'revision': 1, 'value': {'stale': True}})
            self.assertEqual(await load_setting('qa', database=self.database), {'first': 1, 'second': 2})

            def reject(current, patch):
                raise ValueError('invalid setting')

            with self.assertRaisesRegex(ValueError, 'invalid setting'):
                await save_setting('qa', {'first': 3}, normalize=reject, database=self.database)
            with patch.object(resources.redis, 'get', new=AsyncMock(side_effect=ConnectionError)):
                self.assertEqual(await load_setting('qa', database=self.database), {'first': 1, 'second': 2})
            self.assertEqual(json.loads(values['jxai:cache:settings:qa'])['revision'], 2)

    async def test_orm_bridge_keeps_nested_and_standalone_commit_boundaries(self):
        from client.orm_client import ORMClient
        from models.storage.async_operation import run_orm_operation

        def grouped(storage):
            client = ORMClient(storage)
            with client.transaction():
                client.execute_insert(insert(Entry).values(value='rollback'))
                with client.transaction():
                    raise ValueError('group failed')

        with self.assertRaisesRegex(ValueError, 'group failed'):
            await run_orm_operation(self.database, grouped)
        self.assertEqual(await self.client.execute_query(select(Entry.__table__)), [])

        def standalone(storage):
            client = ORMClient(storage)
            client.execute_insert(insert(Entry).values(value='committed'))
            raise ValueError('later failure')

        with self.assertRaisesRegex(ValueError, 'later failure'):
            await run_orm_operation(self.database, standalone)
        self.assertEqual((await self.client.execute_query(select(Entry.__table__)))[0]['value'], 'committed')

    async def asyncSetUp(self):
        self.database = AsyncBusinessDatabase(create_async_engine('sqlite+aiosqlite://'))
        async with self.database.engine.begin() as connection:
            await connection.run_sync(Tables.metadata.create_all)
        self.client = AsyncORMClient(self.database)

    async def asyncTearDown(self):
        await self.database.aclose()
        await self.database.aclose()

    async def test_success_and_explicit_nested_transaction_participation(self):
        async with self.client.transaction() as session:
            first = await self.client.execute_insert(insert(Entry).values(value='first'), session=session)
            async with self.client.transaction(session=session) as nested:
                self.assertIs(nested, session)
                await self.client.execute_insert(insert(Entry).values(value='second'), session=nested)
        rows = await self.client.execute_query(select(Entry.__table__).order_by(Entry.id))
        self.assertEqual([row['value'] for row in rows], ['first', 'second'])
        self.assertEqual(first, rows[0]['id'])

    async def test_failure_rolls_back_entire_transaction(self):
        with self.assertRaises(RuntimeError):
            async with self.client.transaction() as session:
                await self.client.execute_insert(insert(Entry).values(value='rollback'), session=session)
                raise RuntimeError('failed')
        self.assertEqual(await self.client.execute_query(select(Entry.__table__)), [])

    async def test_commit_failure_is_raised_without_replaying_write(self):
        from unittest.mock import AsyncMock, patch
        from sqlalchemy import event

        writes = []

        def observe(_connection, _cursor, statement, _params, _context, _many):
            if statement.lstrip().upper().startswith('INSERT'):
                writes.append(1)

        event.listen(self.database.engine.sync_engine, 'before_cursor_execute', observe)
        try:
            with patch.object(self.database.sessions.class_, 'commit', new=AsyncMock(side_effect=ConnectionError('commit response lost'))) as commit:
                with self.assertRaisesRegex(ConnectionError, 'commit response lost'):
                    await self.client.execute_insert(insert(Entry).values(value='once'))
                commit.assert_awaited_once()
            self.assertEqual(writes, [1])
            self.assertEqual(await self.client.execute_query(select(Entry.__table__)), [])
        finally:
            event.remove(self.database.engine.sync_engine, 'before_cursor_execute', observe)

    async def test_cancel_rolls_back_and_is_not_success(self):
        entered = asyncio.Event()

        async def write():
            async with self.client.transaction() as session:
                await self.client.execute_insert(insert(Entry).values(value='cancel'), session=session)
                entered.set()
                await asyncio.Event().wait()

        task = asyncio.create_task(write())
        await entered.wait()
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual(await self.client.execute_query(select(Entry.__table__)), [])

    async def test_session_cannot_be_inherited_by_child_task(self):
        async with self.client.transaction() as session:
            with self.assertRaisesRegex(RuntimeError, 'task'):
                await asyncio.create_task(self.client.execute_query(select(Entry.__table__), session=session))

    async def test_closed_database_rejects_new_operations(self):
        await self.database.aclose()
        with self.assertRaisesRegex(RuntimeError, 'closed'):
            await self.client.execute_query(select(Entry.__table__))

    async def test_session_cannot_be_reused_after_transaction_exit(self):
        async with self.client.transaction() as session:
            pass
        with self.assertRaisesRegex(RuntimeError, 'no longer active'):
            await self.client.execute_query(select(Entry.__table__), session=session)

    async def test_chat_history_revision_ownership_and_summary_do_not_lose_messages(self):
        from unittest.mock import AsyncMock
        from client.async_resources import async_resource_scope
        from models.chat.async_repository import AsyncSessionRepository
        from models.chat.async_sessions import AsyncSessionService
        from models.chat.repository import ChatSession, ChatMessage, UserSession

        async with self.database.engine.begin() as connection:
            for model in (ChatSession, ChatMessage, UserSession):
                await connection.run_sync(model.__table__.create, checkfirst=True)
        values = {}

        async def get(key):
            return values.get(key)

        async def setex(key, ttl, value):
            values[key] = value

        async with async_resource_scope() as resources:
            resources.redis = AsyncMock(get=get, setex=setex)
            service = AsyncSessionService(AsyncSessionRepository(self.database))
            await service.bind_user_session('qa', 'chat', 'QA', 'search', 'agent')
            self.assertTrue(await service.update_user_session_chat_mode('qa', 'chat', 'llm', 'agent', True))
            await service.bind_user_session('qa', 'chat', 'QA', 'search', 'toolkit')
            self.assertTrue(await service.update_user_session_chat_mode('qa', 'chat', 'llm', 'agent'))
            saved = (await service.get_user_sessions('qa'))[0]
            self.assertEqual((saved['mode'], saved['database_search']), ('llm', True))
            self.assertTrue(await service.owns_session('qa', 'chat'))
            self.assertFalse(await service.owns_session('other', 'chat'))
            await service.save_message('chat', 'user', 'question')
            snapshot = await service.get_history('chat')
            await service.save_message('chat', 'assistant', 'answer')
            self.assertFalse(await service.trim_to_summary('chat', 'stale', [], expected_history=snapshot))
            history = await service.get_history('chat')
            self.assertEqual([row['content'] for row in history], ['question', 'answer'])
            self.assertNotEqual(snapshot.revision, history.revision)
            self.assertTrue(await service.pin_user_session('qa', 'chat', True))
            self.assertTrue((await service.get_user_sessions('qa'))[0]['is_pinned'])
            await service.delete_session('chat')
            self.assertEqual(await service.get_full_history('chat'), [])

    async def test_native_auth_preserves_role_context_and_revocation(self):
        from unittest.mock import patch
        from models.manager.entities import User, ManagerRole
        from utils.manager_auth import amanager_session_status, create_manager_session

        async with self.database.engine.begin() as connection:
            for model in (User, ManagerRole):
                await connection.run_sync(model.__table__.create, checkfirst=True)
        async with self.database.transaction() as session:
            session.add(ManagerRole(id=1, name='QA', kind='admin', menus_json='["dashboard"]'))
            session.add(User(username='qa-auth', password_hash='unused', status='approved', role_id=1, active_session_id='active'))
        token = create_manager_session('qa-auth', session_id='active')
        with patch('models.manager.users.get_async_database', return_value=self.database):
            user, claims, error = await amanager_session_status(token)
            self.assertIsNone(error)
            self.assertTrue(user['is_admin'])
            self.assertEqual(user['allowed_menus'], ['dashboard'])
            self.assertEqual(claims[1], 'active')
            async with self.database.transaction() as session:
                user = await session.scalar(select(User).where(User.username == 'qa-auth'))
                user.status = 'disabled'
            self.assertEqual((await amanager_session_status(token))[2], 'MANAGER_ACCOUNT_UNAVAILABLE')

    async def test_native_login_tracks_failures_and_active_session(self):
        from datetime import datetime, timedelta
        from unittest.mock import patch
        import bcrypt
        from models.manager.entities import User, ManagerRole
        from models.manager.users import ManagerUserService

        async with self.database.engine.begin() as connection:
            for model in (User, ManagerRole):
                await connection.run_sync(model.__table__.create, checkfirst=True)
        password_hash = (await asyncio.to_thread(bcrypt.hashpw, b'Good!River82', bcrypt.gensalt(rounds=4))).decode()
        async with self.database.transaction() as session:
            session.add(User(username='qa-login', password_hash=password_hash, status='approved'))
        now = datetime(2026, 11, 7)
        service = ManagerUserService()
        with patch('models.manager.users.get_async_database', return_value=self.database):
            user, state, _ = await service.aauthenticate_login('qa-login', 'Good!River82', now)
            self.assertEqual(state, 'ok')
            self.assertEqual(user['username'], 'qa-login')
            self.assertEqual(await service.aset_active_session('qa-login', 'active'), 1)
            self.assertEqual(await service.aclear_active_session('qa-login', 'old'), 0)
            self.assertEqual(await service.aclear_active_session('qa-login', 'active'), 1)
            for _ in range(2):
                self.assertEqual((await service.aauthenticate_login('qa-login', 'wrong', now))[1], 'invalid')
            self.assertEqual((await service.aauthenticate_login('qa-login', 'wrong', now))[1], 'paused')
            self.assertEqual((await service.aauthenticate_login('qa-login', 'Good!River82', now + timedelta(minutes=1)))[1], 'paused')

    async def test_native_template_reads_keep_numbers_columns_and_missing_semantics(self):
        from decimal import Decimal
        from models.llm.entities import PromptTemplate
        from models.llm.async_templates import AsyncPromptTemplateReader

        async with self.database.engine.begin() as connection:
            await connection.run_sync(PromptTemplate.__table__.create, checkfirst=True)
        async with self.database.transaction() as session:
            session.add(PromptTemplate(identifier='qa-template', prompt='QA', temperature=Decimal('0.70'), top_p=Decimal('0.90')))
        reader = AsyncPromptTemplateReader(self.client)
        row = await reader.get_template_by_identifier('qa-template')
        self.assertEqual(row['temperature'], 0.7)
        self.assertEqual(row['top_p'], 0.9)
        self.assertEqual(row['expected_response_format'], 'text')
        self.assertIsNone(await reader.get_template_by_identifier('missing'))
        self.assertEqual(await reader.count_templates(), 1)
        self.assertEqual((await reader.list_templates())[0]['identifier'], 'qa-template')
