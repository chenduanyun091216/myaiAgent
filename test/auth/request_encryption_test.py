"""Transport tests for mandatory JSON request encryption."""

import base64
import asyncio
import httpx
import json
import time
import unittest
from unittest.mock import patch

from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from utils.request_decryption import RequestDecryptionMiddleware, decrypt_request_body, should_decrypt_request
from utils.response_encryption import ResponseEncryptionMiddleware


KEY = '0123456789abcdef'


def encrypt_json(value, key=KEY):
    plain = json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    padder = padding.PKCS7(algorithms.AES.block_size).padder()
    padded = padder.update(plain) + padder.finalize()
    encryptor = Cipher(algorithms.AES(key.encode('utf-8')), modes.ECB()).encryptor()
    ciphertext = encryptor.update(padded) + encryptor.finalize()
    return base64.b64encode(ciphertext).decode('ascii')


def decrypt_response(value, key=KEY):
    ciphertext = base64.b64decode(value['data'], validate=True)
    decryptor = Cipher(algorithms.AES(key.encode('utf-8')), modes.ECB()).decryptor()
    padded = decryptor.update(ciphertext) + decryptor.finalize()
    unpadder = padding.PKCS7(algorithms.AES.block_size).unpadder()
    return json.loads(unpadder.update(padded) + unpadder.finalize())


class RequestEncryptionTest(unittest.TestCase):
    def setUp(self):
        self.get_config = patch('utils.request_decryption.get_app_config', return_value={'cookie_aes_key': KEY})
        self.response_config = patch('utils.response_encryption.get_app_config', return_value={'cookie_aes_key': KEY})
        self.get_config.start()
        self.response_config.start()
        self.addCleanup(self.get_config.stop)
        self.addCleanup(self.response_config.stop)

        app = FastAPI()
        # Response wrapping must contain errors returned by request decryption.
        app.add_middleware(RequestDecryptionMiddleware, application=app)
        app.add_middleware(ResponseEncryptionMiddleware)
        self.received = None
        self.received_headers = None

        @app.post('/myai/apijson/echo', openapi_extra={
            'requestBody': {'content': {'application/json': {'schema': {'type': 'object'}}}},
        })
        async def echo(request: Request):
            self.received = await request.json()
            self.received_headers = request.headers
            return JSONResponse({'success': True, 'received': self.received})

        @app.post('/myai/apijson/manager/internal-workflow', openapi_extra={
            'requestBody': {'content': {'application/json': {'schema': {'type': 'object'}}}},
        })
        async def internal_workflow(request: Request):
            from utils.manager_auth import approved_manager_user
            self.internal_user = approved_manager_user(request)
            self.internal_headers = request.headers
            return {'success': True, 'received': await request.json(), 'username': self.internal_user['username']}

        @app.post('/myai/apijson/workflows/77/run', openapi_extra={
            'requestBody': {'content': {'application/json': {'schema': {'type': 'object'}}}},
        })
        async def published_workflow(request: Request):
            self.published_received = await request.json()
            return {'success': True, 'output': self.published_received}

        self.client = TestClient(app)
        self.app = app
        self.addCleanup(self.client.close)

    def test_marked_base64_body_is_decrypted_before_route_and_response_remains_encrypted(self):
        payload = {'question': '中文', 'nested': [1, None, False]}
        response = self.client.post('/myai/apijson/echo?keep=1', content=encrypt_json(payload), headers={
            'Content-Type': 'application/json', 'X-Request-Encrypted': 'AES',
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(self.received, payload)
        self.assertNotIn('X-Request-Encrypted', self.received_headers)
        self.assertEqual(int(self.received_headers['Content-Length']), len(json.dumps(payload, ensure_ascii=False, separators=(',', ':')).encode()))
        self.assertEqual(response.headers['X-Data-Encrypted'], 'AES')
        self.assertEqual(decrypt_response(response.json()), {'received': payload})

    def test_request_decryption_does_not_block_event_loop(self):
        def slow_decrypt(*_args):
            time.sleep(0.15)
            return b'{}'

        async def exercise():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app),
                                         base_url='http://test') as client:
                with patch('utils.request_decryption.decrypt_request_body', side_effect=slow_decrypt):
                    started = time.monotonic()
                    request = asyncio.create_task(client.post('/myai/apijson/echo',
                        content=encrypt_json({'data': 'a' * (256 * 1024)}), headers={'Content-Type': 'application/json',
                                                           'X-Request-Encrypted': 'AES'}))
                    await asyncio.sleep(0.02)
                    lag = time.monotonic() - started
                    response = await request
            self.assertLess(lag, 0.08)
            self.assertEqual(response.status_code, 200)

        asyncio.run(exercise())

    def test_plaintext_or_unmarked_ciphertext_is_rejected_before_route(self):
        payload = {'plaintext': True}
        for body in (json.dumps(payload), encrypt_json(payload)):
            with self.subTest(body=body):
                response = self.client.post('/myai/apijson/echo', content=body,
                                            headers={'Content-Type': 'application/json'})
                self.assertEqual(response.status_code, 400)
                self.assertIsNone(self.received)
                self.assertEqual(response.json()['message'], 'JSON 请求体必须加密，并设置 X-Request-Encrypted: AES')
        self.assertEqual(response.headers['X-Data-Encrypted'], 'AES')
        self.assertIsNone(decrypt_response(response.json()))

    def test_swagger_headers_do_not_bypass_encryption(self):
        response = self.client.post('/myai/apijson/echo', json={'swagger': True}, headers={
            'Referer': 'http://testserver/myai/manager/docs', 'X-Swagger-Request': '1',
        })
        self.assertEqual(response.status_code, 400)
        self.assertIsNone(self.received)

    def test_internal_workflow_api_uses_plain_json_without_manager_auth_or_crypto(self):
        from utils.workflow_internal import workflow_internal_token

        payload = {'file': 'runtime-file', 'score': 0}
        response = self.client.post('/myai/apijson/manager/internal-workflow', json=payload, headers={
            'X-JXAI-Workflow-Internal': workflow_internal_token(),
        })

        self.assertEqual(response.status_code, 200)
        self.assertNotIn('X-Data-Encrypted', response.headers)
        self.assertEqual(response.json(), {'success': True, 'received': payload, 'username': 'workflow'})
        self.assertTrue(self.internal_user['is_admin'])
        self.assertNotIn('X-JXAI-Workflow-Internal', self.internal_headers)

        rejected = self.client.post('/myai/apijson/manager/internal-workflow', json=payload, headers={
            'X-JXAI-Workflow-Internal': 'invalid',
        })
        self.assertEqual(rejected.status_code, 400)
        self.assertEqual(rejected.json()['message'], 'JSON 请求体必须加密，并设置 X-Request-Encrypted: AES')

    def test_published_workflow_api_keeps_external_request_and_response_encryption(self):
        payload = {'question': 'external caller'}
        plaintext = self.client.post('/myai/apijson/workflows/77/run', json=payload)
        self.assertEqual(plaintext.status_code, 400)

        response = self.client.post('/myai/apijson/workflows/77/run', content=encrypt_json(payload), headers={
            'Content-Type': 'application/json', 'X-Request-Encrypted': 'AES',
        })
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers['X-Data-Encrypted'], 'AES')
        self.assertEqual(self.published_received, payload)
        self.assertEqual(decrypt_response(response.json()), {'output': payload})

    def test_json_route_rejects_content_type_bypass_and_bodyless_requests(self):
        for headers in ({}, {'Content-Type': 'text/plain'}, {'Content-Type': 'application/x-www-form-urlencoded'},
                        {'Content-Type': 'multipart/form-data; boundary=demo'}):
            with self.subTest(headers=headers):
                response = self.client.post('/myai/apijson/echo', content='{"plaintext":true}', headers=headers)
                self.assertEqual(response.status_code, 415)
                self.assertIsNone(self.received)
        response = self.client.post('/myai/apijson/echo', headers={'Content-Type': 'application/json'})
        self.assertEqual(response.status_code, 400)
        self.assertIsNone(self.received)

    def test_exempt_requests_and_real_multipart_remain_usable(self):
        @self.app.post('/myai/apijson/manager/login')
        @self.app.post('/myai/apijson/template/chat')
        async def exempt(request: Request):
            return {'received': await request.json()}

        @self.app.post('/myai/apijson/upload')
        async def upload(request: Request):
            return {'size': len(await request.body())}

        @self.app.get('/myai/apijson/check')
        async def health():
            return {'healthy': True}

        for path in ('/myai/apijson/manager/login', '/myai/apijson/template/chat'):
            with self.subTest(path=path):
                response = self.client.post(path, json={'credentials': 'special-protocol'})
                self.assertEqual(response.status_code, 200)
                if path.endswith('/login'):
                    self.assertEqual(decrypt_response(response.json())['received']['credentials'], 'special-protocol')
                else:
                    self.assertNotIn('X-Data-Encrypted', response.headers)
        response = self.client.post('/myai/apijson/upload', files={'file': ('example.txt', b'content')})
        self.assertEqual(response.status_code, 200)
        self.assertGreater(decrypt_response(response.json())['size'], 0)
        self.assertEqual(self.client.get('/myai/apijson/check').status_code, 200)

    def test_bodyless_requests_with_json_header_do_not_need_encryption(self):
        @self.app.api_route('/myai/apijson/bodyless', methods=['GET', 'POST', 'DELETE'])
        async def bodyless(request: Request):
            return {'size': len(await request.body())}

        for method in ('GET', 'POST', 'DELETE'):
            with self.subTest(method=method):
                response = self.client.request(method, '/myai/apijson/bodyless', headers={'Content-Type': 'application/json'})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(decrypt_response(response.json())['size'], 0)
        response = self.client.post('/myai/apijson/bodyless', json={'plaintext': True})
        self.assertEqual(response.status_code, 400)

    def test_invalid_envelopes_and_markers_fail_before_route(self):
        invalid = [
            '',
            '{',
            '{}',
            json.dumps({'data': encrypt_json({'old': 'envelope'})}),
            json.dumps(encrypt_json({'quoted': 'ciphertext'})),
            '%%%',
            'AQ==',
            encrypt_json({'wrong_key': True}, 'fedcba9876543210'),
        ]
        for body in invalid:
            with self.subTest(body=body):
                self.received = None
                response = self.client.post('/myai/apijson/echo', content=body, headers={
                    'Content-Type': 'application/json', 'X-Request-Encrypted': 'AES',
                })
                self.assertEqual(response.status_code, 400)
                self.assertIsNone(self.received)
                self.assertEqual(response.headers['X-Data-Encrypted'], 'AES')
                self.assertEqual(response.json()['message'], '请求密文无效或无法解密')
        response = self.client.post('/myai/apijson/echo', content='{}', headers={
            'Content-Type': 'application/json', 'X-Request-Encrypted': 'RSA',
        })
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()['message'], '不支持的请求加密方式')
        response = self.client.post('/myai/apijson/echo', content='{}', headers={
            'Content-Type': 'text/plain', 'X-Request-Encrypted': 'AES',
        })
        self.assertEqual(response.status_code, 415)
        self.assertEqual(response.json()['message'], '加密请求必须使用 JSON Content-Type')

    def test_request_allowlist_is_independent_of_response_encryption(self):
        for path in ('/myai/apijson/manager/login', '/myai/apijson/manager/register',
                     '/myai/apijson/chat-embed/sample/access'):
            self.assertFalse(should_decrypt_request(path, 'POST'))
        for path in ('/myai/apijson/templates/chat', '/myai/apijson/sessions/chat',
                     '/myai/apijson/sessions/chat/stream'):
            self.assertTrue(should_decrypt_request(path, 'POST'))
        self.assertFalse(should_decrypt_request('/myai/apijson/manager/users', 'POST'))
        self.assertTrue(should_decrypt_request('/myai/apijson/manager/users/query', 'POST'))
        self.assertFalse(should_decrypt_request('/myai/apijson/manager/users/demo', 'PUT'))
        self.assertTrue(should_decrypt_request('/myai/apijson/manager/users/demo', 'PATCH'))
        self.assertTrue(should_decrypt_request('/myai/apijson/manager/users/demo/preferences', 'PUT'))
        self.assertTrue(should_decrypt_request('/myai/apijson/manager/app-config', 'PUT'))

    def test_decrypt_helper_rejects_non_json_plaintext(self):
        padder = padding.PKCS7(algorithms.AES.block_size).padder()
        padded = padder.update(b'not json') + padder.finalize()
        encryptor = Cipher(algorithms.AES(KEY.encode()), modes.ECB()).encryptor()
        encrypted_body = base64.b64encode(encryptor.update(padded) + encryptor.finalize())
        with self.assertRaisesRegex(ValueError, '请求密文无效'):
            decrypt_request_body(encrypted_body, KEY.encode())


if __name__ == '__main__':
    unittest.main()
