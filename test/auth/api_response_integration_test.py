"""Real application HTTP flows with SQLite/Redis fixtures and temporary files."""
import json
import os
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import AsyncMock, patch
from contextlib import ExitStack
from fastapi.testclient import TestClient
from sqlalchemy import update
from cryptography.hazmat.primitives import serialization
from models.manager.entities import User
from models.manager.users import ManagerUserService
from models.files.async_storage import AsyncFileStorageService
from models.files.async_favorites import AsyncPersonalFavoritesService
from test.storage.support import isolated_storage
from test.auth.manager_auth_test import encrypt_credentials, encrypt_hybrid_credentials
from test.auth.response_encryption_test import decrypt
from test.auth.request_encryption_test import encrypt_json
from config import config
from pathlib import Path
from client.async_resources import async_resource_scope
from models.storage.database import AsyncBusinessDatabase
from sqlalchemy.ext.asyncio import create_async_engine
from test.storage.network_guard import network_guard


class _AsyncRedisFixture:
    def __init__(self, sync):
        self.sync = sync

    async def get(self, key):
        return self.sync.get(key)

    async def setex(self, key, ttl, value):
        return self.sync.setex(key, ttl, value)

    async def set(self, key, value, **kwargs):
        self.sync.values[key] = value
        return True

    async def aclose(self):
        pass


class _AsyncResourceFixture:
    def __init__(self, app, database_path, redis):
        self.app, self.database_path, self.redis = app, database_path, redis

    async def __call__(self, scope, receive, send):
        async with async_resource_scope() as resources:
            resources.database = AsyncBusinessDatabase(create_async_engine('sqlite+aiosqlite:///' + str(self.database_path)))
            resources.redis = _AsyncRedisFixture(self.redis)
            await self.app(scope, receive, send)


class APIResponseIntegrationTest(unittest.TestCase):
    def setUp(self):
        stack = self.enterContext(ExitStack())
        stack.enter_context(network_guard())
        import run
        directory = stack.enter_context(TemporaryDirectory(prefix='jxai-api-contract-'))
        database_path = Path(directory) / 'contracts.sqlite'
        _, redis = stack.enter_context(isolated_storage(database_path=database_path))
        stack.enter_context(patch.dict(os.environ, {'_DB_INIT_DONE': '1'}))
        stack.enter_context(patch.object(run, 'preload_clients'))
        stack.enter_context(patch('models.wichat.proactive.send_abao_login_notice'))
        stack.enter_context(patch('views.file_view._service', return_value=AsyncFileStorageService(root_dir=directory)))
        stack.enter_context(patch('views.personal_favorites_view._service', return_value=AsyncPersonalFavoritesService(root_dir=directory)))
        users = ManagerUserService()
        user, error = users.create_user('contractadmin', 'Contract123')
        self.assertIsNone(error)
        users.mysql_client.execute_update(update(User.__table__).where(User.__table__.c.username == user['username']).values(is_admin=1))
        users.create_user('contractreader', 'Contract123')
        self.client = TestClient(_AsyncResourceFixture(run.create_app(), database_path, redis), raise_server_exceptions=False)
        self.addCleanup(self.client.close)
        self.key = config.COOKIE_AES_KEY

    def data(self, response, status=200):
        self.assertEqual(response.status_code, status, response.text[:200])
        wire = response.json()
        self.assertEqual(set(wire) - {'pageSize', 'pageNum', 'total'}, {'success', 'code', 'message', 'data'})
        self.assertEqual(response.headers['X-Data-Encrypted'], 'AES')
        self.assertEqual(wire['success'], status < 400)
        return json.loads(decrypt(wire['data'], self.key))

    def login(self, username='contractadmin'):
        result = self.client.post('/jxai/apijson/manager/login', json={'credentials': encrypt_credentials({'username': username, 'password': 'Contract123'}, self.key)})
        self.assertEqual(self.data(result)['user']['username'], username)
        self.assertTrue(self.client.cookies)

    def post_json(self, path, payload):
        return self.request_json('POST', path, payload)

    def request_json(self, method, path, payload):
        return self.client.request(method, path, content=encrypt_json(payload, self.key), headers={
            'Content-Type': 'application/json', 'X-Request-Encrypted': 'AES',
        })

    def test_login_all_module_lists_and_file_preview(self):
        self.login()
        for path in ('/jxai/apijson/manager/me', '/jxai/apijson/manager/user-display-names',
                     '/jxai/apijson/manager/app-config', '/jxai/apijson/manager/users/query',
                     '/jxai/apijson/manager/templates/query', '/jxai/apijson/manager/workflows/query',
                     '/jxai/apijson/manager/agent-studio/agents/query', '/jxai/apijson/manager/scheduler/tasks/query',
                     '/jxai/apijson/manager/files/query', '/jxai/apijson/manager/files/groups/query',
                     '/jxai/apijson/manager/personal-favorites/query', '/jxai/apijson/manager/wichat/contacts'):
            with self.subTest(path=path):
                self.data(self.post_json(path, {}))
        upload = self.client.post('/jxai/apijson/manager/files', files={'file': ('contract-note.txt', '中文预览'.encode(), 'text/plain')})
        file = self.data(upload, 201)['file']
        file_id = file['file_id']
        preview = self.data(self.client.get(f'/jxai/apijson/manager/files/{file_id}/preview'))
        self.assertEqual(preview['text'], '中文预览')
        legacy_json = self.client.get(f'/jxai/manager/files/{file_id}/preview?content=json')
        self.assertIn('application/json', legacy_json.headers['content-type'])
        self.assertNotIn('X-Data-Encrypted', legacy_json.headers)
        download = self.client.get(file['download_url'])
        self.assertEqual(download.content.decode(), '中文预览')
        self.assertNotIn('X-Data-Encrypted', download.headers)
        self.data(self.client.delete(f'/jxai/apijson/manager/files/{file_id}'))

    def test_legacy_session_list_preserves_auth_and_returns_serializable_rows(self):
        self.login()
        response = self.client.post('/jxai/apijson/session/list', json={})
        self.assertEqual(response.status_code, 200, response.text)
        payload = response.json()
        self.assertTrue(payload['success'])
        self.assertIsInstance(payload['sessions'], list)
        self.assertEqual(payload['total'], len(payload['sessions']))

    def test_chromadb_health_response_is_encrypted_without_json_request_body(self):
        self.login()
        response = self.client.post('/jxai/apijson/chromadb/check')
        self.assertEqual(response.json()['message'], '成功')
        self.assertEqual(self.data(response), {'status': 'healthy'})

    def test_manager_pages_assets_and_swagger_stay_unencrypted(self):
        self.login()
        for path in ('/jxai/manager', '/jxai/manager/docs', '/jxai/manager/openapi.json',
                     '/jxai/manager/assets/manager/manager-core-base.js',
                     '/jxai/manager/assets/manager/workbench.js',
                     '/jxai/manager/assets/manager/vector/documents-ui.js',
                     '/jxai/manager/assets/manager/manager-core.js',
                     '/jxai/manager/assets/manager/app-config/view.js',
                     '/jxai/manager/assets/manager/chat/presentation.js',
                     '/jxai/manager/assets/manager/chat/controller-bindings.js',
                     '/jxai/manager/assets/manager/dashboard/overview.js',
                     '/jxai/manager/assets/manager/vector/page-bindings.js',
                     '/jxai/manager/assets/manager/session-bootstrap.js',
                     '/jxai/manager/assets/manager/app-config.js',
                     '/jxai/manager/assets/manager/vector/import.js',
                     '/jxai/manager/assets/manager/templates/editor.js',
                     '/jxai/manager/assets/manager/templates/actions.js',
                     '/jxai/manager/assets/manager/help/documents.js',
                     '/jxai/manager/assets/manager/dashboard/usage-chart.js',
                     '/jxai/manager/assets/manager/dashboard/data.js',
                     '/jxai/manager/assets/manager/chat/markdown.js',
                     '/jxai/manager/assets/manager/chat/message-actions.js',
                     '/jxai/manager/assets/manager/chat/renderer.js',
                     '/jxai/manager/assets/manager/chat/attachments.js',
                     '/jxai/manager/assets/manager/chat/sessions.js',
                     '/jxai/manager/assets/manager/chat/generation.js',
                     '/jxai/manager/assets/manager/appearance.js',
                     '/jxai/manager/assets/manager/navigation-controller.js',
                     '/jxai/manager/assets/manager/vector/permissions.js',
                     '/jxai/manager/assets/manager/chat/references.js',
                     '/jxai/manager/assets/manager/dashboard/usage-bubbles.js',
                     '/jxai/manager/assets/manager/navigation-layout.js',
                     '/jxai/manager/assets/manager/account-avatar.js',
                     '/jxai/manager/assets/manager/users/listing.js',
                     '/jxai/manager/assets/manager/users/actions.js',
                     '/jxai/manager/assets/manager/templates/listing.js',
                     '/jxai/manager/assets/manager/data-management/strategies.js',
                     '/jxai/manager/assets/manager/data-management/import.js',
                     '/jxai/manager/assets/manager/button-icons.js',
                     '/jxai/manager/assets/manager/shared/response-crypto.js',
                     '/jxai/manager/assets/manager/vendor/crypto-js-4.2.0/hmac.js',
                     '/jxai/manager/assets/manager/vendor/jsencrypt-3.5.4/jsencrypt.min.js',
                     '/jxai/agent/sql_search'):
            with self.subTest(path=path):
                response = self.client.get(path)
                self.assertEqual(response.status_code, 200)
                self.assertNotIn('X-Data-Encrypted', response.headers)
        self.assertIn('response-crypto.js', self.client.get('/jxai/agent/sql_search').text)
        self.assertEqual(self.client.get('/jxai/chat').status_code, 404)
        self.assertEqual(self.client.get('/jxai/chat/default').status_code, 404)
        paths = self.client.get('/jxai/manager/openapi.json').json()['paths']
        self.assertIn('/jxai/apijson/scene/ocr_evaluation/parse', paths)
        self.assertIn('/jxai/apijson/scene/ocr_evaluation/parse_plus', paths)
        self.assertNotIn('/jxai/apijson/manager/scene/ocr_evaluation/parse', paths)
        self.assertNotIn('/jxai/manager/api/ocr_evaluation/parse', paths)

    def test_pagination_owner_permissions_and_key_rotation(self):
        self.login()
        created = self.data(self.post_json('/jxai/apijson/manager/personal-favorites', {'kind':'text', 'title':'契约测试', 'content':'保留业务数据'}), 201)
        response = self.post_json('/jxai/apijson/manager/personal-favorites/query', {'limit': 10, 'offset': 0})
        self.assertEqual([response.json()[name] for name in ('pageSize','pageNum','total')], [10,1,1])
        self.assertEqual(self.data(response)['items'][0]['id'], created['item']['id'])
        new_key = 'fedcba9876543210'
        updated = self.request_json('PUT', '/jxai/apijson/manager/app-config', {'cookie_aes_key':new_key})
        self.assertTrue(self.data(updated)['config']['cookie_aes_key_configured'])
        self.key = new_key
        self.data(self.post_json('/jxai/apijson/manager/me', {}))
        self.login('contractreader')
        self.data(self.post_json('/jxai/apijson/manager/app-config', {}), 403)
        self.data(self.client.delete('/jxai/apijson/manager/personal-favorites/'+created['item']['id']), 404)
        self.assertEqual(self.client.get('/jxai/manager/api/me').status_code, 404)

    def test_manager_html_and_config_do_not_expose_master_aes_keys(self):
        page = self.client.get('/jxai/manager')
        self.assertEqual(page.status_code, 200)
        self.assertNotIn(config.COOKIE_AES_KEY, page.text)
        self.assertNotIn(config.BDA_REQ_SPELL_AES_KEY, page.text)
        self.assertNotIn('managerCookieAesKeyDefault', page.text)
        self.assertIn('jsencrypt-3.5.4/jsencrypt.min.js', page.text)
        self.assertIn('managerLoginPublicKey', page.text)

        pending = self.client.get('/jxai/apijson/manager/session-crypto-key')
        self.assertEqual(pending.status_code, 401)
        self.assertEqual(pending.json()['error_code'], 'MANAGER_SESSION_REQUIRED')
        self.assertNotIn('X-Data-Encrypted', pending.headers)

        from utils.manager_auth import get_manager_login_public_key
        public_key = serialization.load_pem_public_key(get_manager_login_public_key().encode('ascii'))
        login = self.client.post('/jxai/apijson/manager/login', json={
            'credentials': encrypt_hybrid_credentials(
                {'username': 'contractadmin', 'password': 'Contract123'}, public_key,
            ),
        }, headers={'X-Manager-Crypto': 'credentials-v2'})
        self.assertEqual(login.status_code, 200, login.text)
        self.assertNotIn('X-Data-Encrypted', login.headers)

        session_response = self.client.get('/jxai/apijson/manager/session-crypto-key')
        self.assertEqual(session_response.status_code, 200)
        self.assertEqual(session_response.headers['Cache-Control'], 'no-store')
        session_key = session_response.json()['key']
        self.assertEqual(len(session_key.encode('ascii')), 32)

        encrypted_config = self.client.post('/jxai/apijson/manager/app-config', content=encrypt_json({}, session_key), headers={
            'Content-Type': 'application/json',
            'X-Request-Encrypted': 'AES',
            'X-Manager-Crypto': 'session-v1',
        })
        self.assertEqual(encrypted_config.status_code, 200, encrypted_config.text[:200])
        self.assertEqual(encrypted_config.headers['X-Data-Encrypted'], 'AES')
        cfg = json.loads(decrypt(encrypted_config.json()['data'], session_key))['config']
        self.assertTrue(cfg['cookie_aes_key_configured'])
        self.assertTrue(cfg['bda_req_spell_aes_key_configured'])
        self.assertNotIn('cookie_aes_key', cfg)
        self.assertNotIn('bda_req_spell_aes_key', cfg)
        self.assertNotIn(config.COOKIE_AES_KEY, json.dumps(cfg))
        self.assertNotIn(config.BDA_REQ_SPELL_AES_KEY, json.dumps(cfg))

    def test_plaintext_is_rejected_and_encrypted_template_request_reaches_same_handler(self):
        self.login()
        payload = {'content': '加密契约测试', 'use_cache': False}
        llm = AsyncMock(return_value={'success': True, 'data': {'choices': [{'message': {'content': 'fixture answer'}}]}})
        with patch('views.template_view.get_llm_client') as get_client:
            get_client.return_value.achat_with_template = llm
            for path in ('/jxai/apijson/templates/chat', '/jxai/apijson/sessions/chat/stream',
                         '/jxai/apijson/manager/files/query'):
                with self.subTest(path=path):
                    self.data(self.client.post(path, json=payload), 400)
                    wrong_type = self.client.post(path, content=json.dumps(payload), headers={'Content-Type': 'text/plain'})
                    self.data(wrong_type, 415)
            llm.assert_not_awaited()
            self.assertEqual(self.data(self.post_json('/jxai/apijson/templates/chat', payload))['content'], 'fixture answer')
            llm.assert_awaited_once()
            legacy = self.client.post('/jxai/apijson/template/chat', json=payload)
            self.assertEqual(legacy.status_code, 200)
            self.assertNotIn('X-Data-Encrypted', legacy.headers)
            self.assertEqual(legacy.json()['content'], 'fixture answer')

    def test_file_and_favorite_pagination_use_json_body_and_effective_page_size(self):
        self.login()
        for path, default in (('/jxai/apijson/manager/files/query', 50),
                              ('/jxai/apijson/manager/personal-favorites/query', 40)):
            for payload, size, page in (({}, default, 1), ({'limit': 2, 'offset': 2}, 2, 2),
                                        ({'limit': 200, 'offset': -1}, 100, 1)):
                with self.subTest(path=path, payload=payload):
                    response = self.post_json(path, payload)
                    self.data(response)
                    self.assertEqual([response.json()[name] for name in ('pageSize', 'pageNum', 'total')], [size, page, 0])
