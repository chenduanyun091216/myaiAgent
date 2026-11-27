import json
import os
import re
import secrets
import tempfile
import time
import unittest
from contextlib import AsyncExitStack
from html.parser import HTMLParser
from pathlib import Path
from unittest.mock import patch

import httpx
from sqlalchemy import BigInteger, Column, MetaData, String, Table, Text, create_engine, inspect, select
from sqlalchemy.ext.asyncio import create_async_engine

from client.async_resources import async_resource_scope
from models.chat.async_sessions import AsyncSessionService
from models.chat.embed_repository import EmbedChatMessage, EmbedChatSession
from models.chat.repository import ChatMessage, ChatSession, SessionRepository, UserSession
from models.storage.database import AsyncBusinessDatabase, Base, BusinessDatabase
from test.storage.network_guard import network_guard
from test.storage.support import isolated_storage
from test.auth.api_response_integration_test import _AsyncRedisFixture
from utils.chat_embed_auth import PAGE_PREFIX, embed_crypto_key
from utils.request_decryption import decrypt_request_body
from utils.response_encryption import encrypt_response_data


class SharedChatSchemaTest(unittest.TestCase):
    def test_init_creates_embed_tables_without_changing_legacy_chat_tables(self):
        engine = create_engine('sqlite://')
        self.addCleanup(engine.dispose)
        old = Table('jxai_chat_session', MetaData(),
                    Column('session_id', String(191), primary_key=True),
                    Column('context_json', Text, nullable=False), Column('mode_json', Text, nullable=False),
                    Column('updated_at', BigInteger, nullable=False), Column('revision', String(32), nullable=False))
        old.create(engine)
        ChatMessage.__table__.create(engine)
        message = {'role': 'user', 'content': '原有消息'}
        with engine.begin() as connection:
            connection.execute(old.insert().values(session_id='old-session', context_json=json.dumps([message]),
                               mode_json='{}', updated_at=42, revision='legacy-revision'))
            connection.execute(ChatMessage.__table__.insert().values(session_id='old-session', payload_json=json.dumps(message)))

        database = BusinessDatabase(engine)
        database.init_tables()
        database.init_tables()
        embedded_tables = inspect(engine).get_table_names()
        self.assertIn('jxai_chat_embed_session', embedded_tables)
        self.assertIn('jxai_chat_embed_message', embedded_tables)
        self.assertEqual([column['name'] for column in inspect(engine).get_columns(old.name)],
                         ['session_id', 'context_json', 'mode_json', 'updated_at', 'revision'])
        self.assertNotIn('ix_chat_session_embed_owner', [index['name'] for index in inspect(engine).get_indexes(old.name)])
        embedded_index = next((index for index in inspect(engine).get_indexes('jxai_chat_embed_session')
                               if index['name'] == 'ix_chat_embed_session_owner_updated'), None)
        self.assertIsNotNone(embedded_index)
        self.assertEqual(embedded_index['column_names'], ['app_id', 'namecode', 'updated_at', 'session_id'])
        with database.transaction() as db:
            row = db.get(ChatSession, 'old-session')
            self.assertEqual((row.updated_at, row.revision, json.loads(row.context_json)), (42, 'legacy-revision', [message]))
            self.assertEqual(json.loads(db.scalar(select(ChatMessage.payload_json))), message)

    def test_sync_history_and_abao_are_separate_from_embed_history(self):
        from models.wichat.memory import AbaoMemoryService

        with isolated_storage() as (database, redis):
            repo = SessionRepository(database)
            embedded_message = {'role': 'user', 'content': '嵌入会话私有内容'}
            with database.transaction() as db:
                db.add(EmbedChatSession(session_id='same-id', app_id='portal', subject='person-a', namecode='001023',
                                        title='嵌入标题', updated_at=42))
                db.add(EmbedChatMessage(session_id='same-id', payload_json=json.dumps(embedded_message, ensure_ascii=False)))
            legacy_message = {'role': 'user', 'content': '旧会话问题'}
            repo.bind('person-a', 'same-id', '旧标题')
            repo.save_message('same-id', legacy_message)
            redis.values['jxai:cache:chat:same-id'] = json.dumps({'revision': 'component-only', 'messages': [embedded_message]})
            self.assertEqual(repo.history('same-id'), [legacy_message])
            self.assertEqual(repo.history('same-id', full=True), [legacy_message])
            self.assertEqual(repo.context_count('same-id'), 1)
            self.assertFalse(repo.attachment_referenced_elsewhere('嵌入会话私有内容', 'another-session'))
            self.assertEqual([row['session_id'] for row in repo.list_sessions()], ['same-id'])
            self.assertEqual([row['session_id'] for row in repo.list_sessions('person-a')], ['same-id'])
            items = AbaoMemoryService(database).preview_backfill('person-a', 'chat')
            self.assertEqual([item['content'] for item in items], ['智能对话历史问题：旧会话问题'])
            with database.transaction() as db:
                embed_session = db.get(EmbedChatSession, 'same-id')
                self.assertEqual((embed_session.app_id, embed_session.subject, embed_session.namecode, embed_session.title),
                                 ('portal', 'person-a', '001023', '嵌入标题'))
                self.assertEqual(json.loads(db.scalar(select(EmbedChatMessage.payload_json).where(
                    EmbedChatMessage.session_id == 'same-id'))), embedded_message)


class DemoModel:
    async def achat(self, messages, **_options):
        return {'success': True, 'data': {'choices': [{'message': {'content': '普通回复'}}]}}

    async def astream(self, _messages, **_options):
        yield {'type': 'text', 'content': '流式'}
        yield {'type': 'text', 'content': '回复'}
        yield {'type': 'done'}


class ChatEmbedAPI(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        import run

        stack = AsyncExitStack()
        await stack.__aenter__()
        self.addAsyncCleanup(stack.aclose)
        stack.enter_context(network_guard())
        directory = stack.enter_context(tempfile.TemporaryDirectory())
        resources = await stack.enter_async_context(async_resource_scope())
        path = Path(directory) / 'system.db'
        _, redis = stack.enter_context(isolated_storage(database_path=path))
        resources.database = AsyncBusinessDatabase(create_async_engine(f'sqlite+aiosqlite:///{path}'))
        resources.redis = _AsyncRedisFixture(redis)

        self.key = secrets.token_hex(16)
        self.origin = 'https://host.example'
        self.apps = {
            '110017': {'origin': self.origin, 'enabled': True, 'sql_table_scope': ['orders'], 'rag_collection': ['orders-docs']},
            '110018': {'origin': self.origin, 'enabled': True, 'sql_table_scope': [], 'rag_collection': []},
            'disabled': {'origin': self.origin, 'enabled': False},
        }
        self.settings = {
            'cookie_aes_key': self.key, 'bda_req_spell_aes_key': self.key, 'bda_req_spell_routes': [],
            'manager_chat_tokens_per_second': 100, 'manager_chat_sql_mode': 'toolkit',
            'manager_chat_rewrite_enabled': False, 'query_retrieval_prompts': {},
        }
        self.stamp = self.issue_stamp()
        stack.enter_context(patch.dict(os.environ, {'JXAI_SCHEMA_INIT': '0'}))
        stack.enter_context(patch.object(run, 'preload_clients'))
        stack.enter_context(patch.object(run, 'has_configured_proxy_route', return_value=False))
        for module in ('models.manager.async_config', 'utils.request_decryption', 'utils.response_encryption',
                       'views.session_view', 'views.chat_embed_view', 'utils.cors_middleware'):
            stack.enter_context(patch(f'{module}.get_app_config', return_value=self.settings))
        stack.enter_context(patch('models.chat.embed_applications.load_applications', return_value=self.apps))
        stack.enter_context(patch('views.session_view.get_llm_client', return_value=DemoModel()))
        stack.enter_context(patch('views.session_view.aget_query_retrieval_prompt', return_value=''))
        stack.enter_context(patch('views.session_view.schedule_session_summary'))
        stack.enter_context(patch('views.session_view._memory_operation'))
        stack.enter_context(patch('views.session_view.capture_judged_memory'))
        stack.enter_context(patch('views.session_view._chat_configuration', return_value={
            'rag_enabled': False, 'sql_enabled': False, 'query_rewrite_history_rounds': 3,
        }))
        self.client = await stack.enter_async_context(httpx.AsyncClient(
            transport=httpx.ASGITransport(app=run.create_app()), base_url='https://chat.example',
        ))

    def issue_stamp(self, millis=None):
        body = str(time.time_ns() // 1_000_000 if millis is None else millis).encode()
        return encrypt_response_data(body, self.key.encode()).decode()

    async def post(self, action, payload=None, *, app='110017', namecode='001023', stamp=None, **extra_headers):
        stamp = self.stamp if stamp is None else stamp
        if action == 'user/list' and payload is None:
            payload = {'name_code': namecode or '001023'}
        headers = {'Content-Type': 'application/json', 'X-Request-Encrypted': 'AES', **extra_headers}
        if app is not None:
            headers['X-JXAI-Chat-App'] = app
        if namecode is not None:
            headers['X-JXAI-Chat-Namecode'] = namecode
        if stamp:
            headers['bda-req-spell'] = stamp
        key = embed_crypto_key(stamp) if app is not None else self.key.encode()
        body = encrypt_response_data(json.dumps(payload or {}).encode(), key)
        return await self.client.post(f'/jxai/apijson/sessions/{action}', content=body, headers=headers)

    def unwrap(self, response, *, embedded=True, status=200):
        self.assertEqual(response.status_code, status, response.text[:250])
        self.assertEqual(response.headers.get('X-Data-Encrypted'), 'AES')
        if embedded:
            self.assertEqual(response.headers.get('Cache-Control'), 'no-store')
        key = embed_crypto_key(self.stamp) if embedded else self.key.encode()
        return json.loads(decrypt_request_body(response.json()['data'].encode(), key))

    async def test_launch_renders_the_shared_manager_chat_with_bda_and_theme(self):
        path = f'{PAGE_PREFIX}/110017'
        page = await self.client.get(path, params={'namecode': '001023', 'theam': 'aurora', 'bda-req-spell': self.stamp})
        self.assertEqual(page.status_code, 200, page.text[:200])
        self.assertIn(f'frame-ancestors {self.origin}', page.headers['Content-Security-Policy'])
        self.assertEqual(page.headers['Referrer-Policy'], 'no-referrer')
        self.assertIn('data-theme="aurora"', page.text)
        for path in ('manager/chat/sessions.js', 'manager/chat/generation.js', 'manager/chat/controller-bindings.js'):
            self.assertIn(path, page.text)
        manager_template = (Path(__file__).resolve().parents[2] / 'templates/manager/index.html').read_text()
        for asset in ('themed-select.css', 'themed-select.js', 'manager-motion.css', 'manager-motion.js',
                      'manager-x-icons.css', 'manager-action-menu.css'):
            with self.subTest(asset=asset):
                tag_url = re.search(r'/jxai/manager/assets/manager/shared/' + re.escape(asset) + r'\?v=[^"]+', manager_template)
                self.assertIsNotNone(tag_url)
                self.assertIn(tag_url.group(), page.text)
        self.assertNotIn(self.stamp, page.text)
        self.assertNotIn('/chat_embed/chat.js', page.text)
        self.assertNotIn('/chat_embed/transport.js', page.text)

        self.assertEqual((await self.client.get(f'{PAGE_PREFIX}/110017', params={'namecode': '001023'})).status_code, 401)
        self.assertEqual((await self.client.get(f'{PAGE_PREFIX}/110017',
            params={'namecode': '001023', 'bda-req-spell': self.issue_stamp(1_000_000_000_000)})).status_code, 401)
        self.assertEqual((await self.client.get(f'{PAGE_PREFIX}/disabled',
            params={'namecode': '001023', 'bda-req-spell': self.stamp})).status_code, 403)

    async def test_existing_timestamp_and_exact_chat_routes_are_required(self):
        for stamp in ('', 'invalid', self.issue_stamp(1_000_000_000_000)):
            self.assertEqual((await self.post('user/list', stamp=stamp)).status_code, 401)
        self.assertEqual((await self.post('user/list', app='unknown')).status_code, 404)
        self.assertEqual((await self.post('user/list', namecode=None)).status_code, 400)
        self.assertEqual((await self.post('user/list', app=None, namecode=None)).status_code, 401)
        self.assertEqual((await self.post('list')).status_code, 403)
        self.assertEqual((await self.post('chat/config')).status_code, 403)
        self.assertEqual((await self.post('user/list', {'name_code': 'someone-else'})).status_code, 403)
        self.assertEqual((await self.post('chat', {'session_id': 'new-id', 'content': 'hi', '_stream_prepare': True})).status_code, 400)

    async def test_host_origin_can_be_unset_without_removing_bda_requirement(self):
        app = self.apps['110017']
        path = f'{PAGE_PREFIX}/110017'
        params = {'namecode': '001023', 'bda-req-spell': self.stamp}
        for origin in ('', None):
            with self.subTest(origin=origin):
                if origin is None:
                    app.pop('origin')
                else:
                    app['origin'] = origin
                page = await self.client.get(path, params=params)
                self.assertEqual(page.status_code, 200)
                self.assertNotIn('frame-ancestors', page.headers['Content-Security-Policy'])
                self.assertIn("script-src 'self'", page.headers['Content-Security-Policy'])
                self.assertEqual((await self.post('user/list')).status_code, 200)
        self.assertEqual((await self.client.get(path, params={'namecode': '001023'})).status_code, 401)
        self.assertEqual((await self.post('user/list', stamp='invalid')).status_code, 401)
        app['origin'] = '*'
        self.assertEqual((await self.client.get(path, params=params)).status_code, 404)

    async def test_launch_exposes_each_app_default_and_supports_legacy_settings(self):
        for mode in (None, 'llm', 'search', 'search_sql'):
            with self.subTest(mode=mode):
                if mode is not None:
                    self.apps['110017']['default_chat_mode'] = mode
                page = await self.client.get(f'{PAGE_PREFIX}/110017', params={
                    'namecode': '001023', 'bda-req-spell': self.stamp,
                })
                self.assertEqual(page.status_code, 200)
                self.assertIn(f'data-default-chat-mode="{mode or "llm"}"', page.text)

    async def test_host_builds_a_direct_iframe_url(self):
        from test.chat.embed_host import create_test_host

        class IframeSource(HTMLParser):
            url = ''

            def handle_starttag(self, tag, attrs):
                if tag == 'iframe':
                    self.url = dict(attrs)['src']

        chat_origin = 'http://127.0.0.1:38120'
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=create_test_host(chat_origin, self.key)),
                                     base_url=self.origin) as host_client:
            host = await host_client.get('/', params={'application': '110018', 'person': 'b', 'theam': 'white'})
        self.assertEqual(host.status_code, 200)
        source = IframeSource()
        source.feed(host.text)
        self.assertTrue(source.url.startswith(chat_origin + PAGE_PREFIX + '/110018?'))
        page = await self.client.get(source.url)
        self.assertEqual(page.status_code, 200)
        self.assertIn('data-namecode="001024"', page.text)
        self.assertIn('data-theme="white"', page.text)

    async def test_search_uses_app_config_and_preserves_global_config(self):
        from copy import deepcopy

        global_config = {
            'sql_enabled': True, 'sql_table_scope': ['native_table'], 'rag_enabled': True,
            'rag_collection': ['native-docs'],
        }
        original = deepcopy(global_config)
        self.apps['110017']['sql_table_scope'].append('jxai_chat_message')
        calls = []

        async def search(_request, **kwargs):
            calls.append(kwargs)
            return dict(sql_answer='业务回复', hits=[], injected_content=None, combine_sql_and_rag=False,
                        search_evidence_source='sql', no_search_result=False, search_error=False,
                        sql_stats={'status': 'ok'}, rag_stats={'status': 'skipped'}, query_rewrite_stats={})

        with patch('views.session_view._chat_configuration', return_value=global_config), \
                patch('views.session_view.execute_search_branches', new=search):
            for app, action in (('110017', 'chat'), ('110018', 'chat/stream')):
                response = await self.post(action, {'session_id': app, 'content': '查询数据', 'mode': 'search'}, app=app)
                self.assertEqual(response.status_code, 200, response.text[:200])
                if action.endswith('stream'):
                    self.assertIn('event: done', response.text)
        first, second = (kwargs['config'] for kwargs in calls)
        self.assertEqual((first['sql_table_scope'], first['rag_collection']), (['orders'], ['orders-docs']))
        self.assertEqual((second['sql_enabled'], second['rag_enabled']), (False, False))
        self.assertEqual(global_config, original)
        self.assertTrue(calls[0]['retrieve_documents'].keywords['app_scope'])

    async def test_native_history_and_history_in_each_app_are_independent(self):
        legacy = AsyncSessionService()
        await legacy.bind_user_session('001023', 'shared-id', '原智能对话')
        await legacy.save_message('shared-id', 'user', '原智能对话历史')
        await legacy.bind_user_session('001023', 'old-only', '旧会话')
        await legacy.save_message('old-only', 'user', '原历史只能走原存储')

        before = await legacy.get_user_sessions('001023')
        ref = {'session_id': 'shared-id'}
        data = self.unwrap(await self.post('chat', {**ref, 'content': '应用一的对话', 'session_name': '应用一'}))
        self.assertEqual(data['content'], '普通回复')

        stream = await self.post('chat/stream', {**ref, 'content': '继续流式对话'})
        self.assertEqual(stream.status_code, 200, stream.text[:200])
        self.assertEqual(stream.headers.get('X-Data-Encrypted'), 'AES')
        self.assertEqual(stream.headers.get('Cache-Control'), 'no-store')
        frames = [event.splitlines() for event in stream.text.strip().split('\n\n')]
        events = {lines[0] for lines in frames}
        self.assertTrue({'event: start', 'event: delta', 'event: done'} <= events)
        chunks = [json.loads(decrypt_request_body(lines[1][6:].encode(), embed_crypto_key(self.stamp)))['content']
                  for lines in frames if lines[0] == 'event: delta']
        self.assertEqual(''.join(chunks), '流式回复')

        self.unwrap(await self.post('chat', {'session_id': 'other-id', 'content': '应用二的对话'}, app='110018'))
        for app, expected in (('110017', 'shared-id'), ('110018', 'other-id')):
            listing = self.unwrap(await self.post('user/list', {'name_code': '001023'}, app=app))
            self.assertEqual([item['session_id'] for item in listing['sessions']], [expected])
        self.assertEqual(self.unwrap(await self.post('user/list', namecode='001024'))['sessions'], [])
        history = self.unwrap(await self.post('get', ref))['messages']
        self.assertEqual([item['content'] for item in history],
                         ['应用一的对话', '普通回复', '继续流式对话', '流式回复'])
        for app, namecode in (('110018', '001023'), ('110017', '001024')):
            for endpoint, payload in (
                ('get', ref), ('user/rename', {**ref, 'session_name': '错误改名'}),
                ('user/pin', {**ref, 'is_pinned': True}), ('user/delete', ref),
                ('chat', {**ref, 'content': '错误续聊'}),
            ):
                self.assertEqual((await self.post(endpoint, payload, app=app, namecode=namecode)).status_code, 404)
        self.assertEqual((await self.post('get', {'session_id': 'old-only'})).status_code, 404)

        with patch('run.parse_manager_session', return_value=('001023', 'manager-session')), \
                patch('run.amanager_session_status', return_value=({'username': '001023'}, None, None)), \
                patch('views.session_view.aapproved_manager_user_from_token', return_value={'username': '001023'}):
            from config import config

            headers = {'Cookie': f'{config.MANAGER_COOKIE_NAME}=manager-session'}
            listing = self.unwrap(await self.post('user/list', app=None, namecode=None, stamp='', **headers), embedded=False)
            self.assertEqual(listing['sessions'], before)
            original = self.unwrap(await self.post('get', ref, app=None, namecode=None, stamp='', **headers), embedded=False)
            self.assertEqual([item['content'] for item in original['messages']], ['原智能对话历史'])
            # An existing Manager cookie cannot turn an embedded read into a Manager read.
            embedded = self.unwrap(await self.post('get', ref, **headers))
            self.assertEqual(embedded['messages'], history)

        self.unwrap(await self.post('user/rename', {**ref, 'session_name': '应用一新标题'}))
        self.unwrap(await self.post('user/pin', {**ref, 'is_pinned': True}))
        selected = self.unwrap(await self.post('user/mode', {**ref, 'mode': 'search', 'database_search': True}))
        self.assertIs(selected['database_search'], True)
        self.unwrap(await self.post('chat', {**ref, 'content': 'another turn', 'mode': 'llm'}))
        saved = self.unwrap(await self.post('user/list'))['sessions'][0]
        self.assertEqual((saved['mode'], saved['database_search']), ('search', True))
        self.unwrap(await self.post('user/mode', {**ref, 'mode': 'search', 'database_search': False}))
        renamed = self.unwrap(await self.post('user/list'))['sessions'][0]
        self.assertIs(renamed['database_search'], False)
        self.assertEqual((renamed['session_name'], renamed['mode'], renamed['is_pinned']), ('应用一新标题', 'search', True))
        self.unwrap(await self.post('user/delete', ref))
        self.assertEqual((await self.post('get', ref)).status_code, 404)
        self.assertEqual(await legacy.get_user_sessions('001023'), before)
        self.assertEqual([item['content'] for item in await legacy.get_full_history('shared-id')], ['原智能对话历史'])
        self.assertEqual(self.unwrap(await self.post('get', {'session_id': 'other-id'}, app='110018'))['messages'][0]['content'],
                         '应用二的对话')
