import asyncio
import unittest
from unittest.mock import AsyncMock, patch
from types import SimpleNamespace
import httpx
from fastapi import FastAPI
from views.sql2api_view import manager_router, public_router
from test.sql2api import sql2api_service_test as fixture


class ApiTest(unittest.TestCase):
    setUp = fixture.ServiceTest.setUp
    tearDown = fixture.ServiceTest.tearDown
    mutate = fixture.ServiceTest.mutate
    save = fixture.ServiceTest.save
    def request(self, method, path, **kwargs):
        async def run():
            app = FastAPI()
            app.include_router(manager_router)
            app.include_router(public_router)
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
                return await client.request(method, path, **kwargs)
        service = SimpleNamespace(**{name: AsyncMock(side_effect=getattr(self.service, name)) for name in ('list', 'change', 'trial', 'invoke')})
        with patch('views.sql2api_view.service', return_value=service), patch('views.sql2api_view.aapproved_manager_user', return_value=self.user):
            return asyncio.run(run())

    def test_catalog_and_get_post_published_dispatch(self):
        self.save('publish')
        self.assertEqual(self.request('POST', '/jxai/apijson/manager/sql2api/catalog', json={}).status_code, 200)
        response = self.request('POST', '/jxai/apijson/sql2api/lwzd/list', json={'id': 3})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()['rows'], [{'id': 1}])
        self.assertEqual(self.request('POST', '/jxai/apijson/lwzd/list', json={'id': 3}).status_code, 200)
        self.assertEqual(self.request('GET', '/jxai/apijson/sql2api/lwzd/list?id=3').status_code, 404)
        self.save('publish', method='GET')
        self.assertEqual(self.request('GET', '/jxai/apijson/sql2api/lwzd/list?id=3').status_code, 200)
        self.assertEqual(self.request('GET', '/jxai/apijson/sql2api/lwzd/list?id=3&id=4').status_code, 400)

    def test_no_plaintext_content_type_bypass(self):
        self.save('publish')
        for content_type in ('text/plain', 'application/x-www-form-urlencoded', ''):
            response = self.request('POST', '/jxai/apijson/sql2api/lwzd/list', content='{"id":3}', headers={'Content-Type': content_type})
            self.assertEqual(response.status_code, 415)

    def test_management_requires_login(self):
        self.user = None
        self.assertEqual(self.request('POST', '/jxai/apijson/manager/sql2api/catalog', json={}).status_code, 401)

    def test_readonly_rejection_before_executor(self):
        self.definition['sql'] = 'DELETE FROM staff'
        response = self.request('POST', '/jxai/apijson/manager/sql2api/trial', json={
            'folder_id': self.folder, 'api_id': self.item, 'definition': self.definition, 'values': {}})
        self.assertEqual(response.status_code, 400)
        self.assertEqual(self.calls, [])

    def test_change_accepts_quoted_parameter_and_trial_binds_it(self):
        self.definition['sql'] = "SELECT 'prefix ${id} suffix' AS id"
        response = self.request('POST', '/jxai/apijson/manager/sql2api/change', json={
            'action': 'save', 'revision': self.revision, 'folder_id': self.folder,
            'api_id': self.item, 'definition': self.definition})
        self.assertEqual(response.status_code, 200)
        trial = self.request('POST', '/jxai/apijson/manager/sql2api/trial', json={
            'folder_id': self.folder, 'api_id': self.item,
            'definition': self.definition, 'values': {'id': 7}})
        self.assertEqual(trial.status_code, 200)
        self.assertIn("CONCAT('prefix ', %(s2a_0)s, ' suffix')", self.calls[-1][1])
        self.assertEqual(self.calls[-1][2], {'s2a_0': 7})

    def test_existing_endpoint_wrong_method_remains_405(self):
        response = self.request('GET', '/jxai/apijson/manager/sql2api/catalog')
        self.assertEqual(response.status_code, 405)
        self.assertIn('POST', response.headers['allow'])

    def test_encrypted_json_transport_and_response(self):
        import json
        from utils.request_decryption import RequestDecryptionMiddleware
        from utils.response_encryption import ResponseEncryptionMiddleware, encrypt_response_data
        from utils.request_decryption import decrypt_request_body
        self.save('publish')
        key = b'0123456789abcdef'
        async def run():
            app = FastAPI()
            app.include_router(manager_router)
            app.include_router(public_router)
            app.add_middleware(RequestDecryptionMiddleware, application=app)
            app.add_middleware(ResponseEncryptionMiddleware)
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
                response = await client.post('/jxai/apijson/sql2api/lwzd/list', content=encrypt_response_data(b'{"id":42}', key),
                                             headers={'Content-Type': 'application/json', 'X-Request-Encrypted': 'AES'})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.headers.get('X-Data-Encrypted'), 'AES')
                plain = decrypt_request_body(response.json()['data'].encode(), key)
                self.assertEqual(json.loads(plain)['rows'], [{'id': 1}])
                denied = await client.post('/jxai/apijson/sql2api/lwzd/list', json={'id': 42})
                self.assertEqual(denied.status_code, 400)
        service = SimpleNamespace(invoke=AsyncMock(side_effect=self.service.invoke))
        with patch('views.sql2api_view.service', return_value=service), \
             patch('utils.response_encryption.get_app_config', return_value={'cookie_aes_key': key.decode()}), \
             patch('utils.request_decryption.get_app_config', return_value={'cookie_aes_key': key.decode()}):
            asyncio.run(run())

    def test_manager_and_configured_proxy_prefixes_are_reserved(self):
        with patch('models.manager.config.get_app_config', return_value={'proxy_routes': [{'request_route': 'http://localhost/jxai/apijson/external/query'}]}):
            for prefix in ('manager', 'external'):
                response = self.request('POST', '/jxai/apijson/manager/sql2api/change', json={
                    'action': 'create-folder', 'revision': self.revision, 'name': 'Forbidden', 'prefix': prefix})
                self.assertEqual(response.status_code, 400)
