import asyncio
import base64
import json
import os
import time
import unittest
from unittest.mock import patch

from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from fastapi import FastAPI, Request
from fastapi.responses import Response, StreamingResponse
from fastapi.testclient import TestClient

from utils.response_encryption import ResponseEncryptionMiddleware, should_encrypt_path


KEY = '0123456789abcdef'


def decrypt(value, key=KEY):
    decryptor = Cipher(algorithms.AES(key.encode()), modes.ECB()).decryptor()
    padded = decryptor.update(base64.b64decode(value, validate=True)) + decryptor.finalize()
    unpadder = padding.PKCS7(128).unpadder()
    return (unpadder.update(padded) + unpadder.finalize()).decode()


class ResponseEncryptionTest(unittest.TestCase):
    def setUp(self):
        self.config = patch('utils.response_encryption.get_app_config', return_value={'cookie_aes_key': KEY})
        self.config.start()
        self.addCleanup(self.config.stop)
        app = FastAPI()
        app.add_middleware(ResponseEncryptionMiddleware)
        self.handled = False

        @app.get('/myai/apijson/example')
        def example():
            self.handled = True
            return {'message': '中文', 'items': [None, 1, False]}

        @app.get('/myai/manager/example')
        def manager():
            return {'plain': True}

        @app.get('/myai/apijson/download')
        def download():
            return Response(b'{"file":true}', media_type='application/json', headers={'Content-Disposition': 'attachment; filename=test.json'})

        @app.post('/myai/apijson/sessions/chat/stream')
        def stream():
            async def events():
                for chunk in [b': ping\r\n\r\nevent: delta\r', b'\nid: 1\r\ndata: {"content":', '"中文"}\r\n\r\nevent: done\ndata: {"ok":\ndata: true}\n\n'.encode()]:
                    yield chunk
            return StreamingResponse(events(), media_type='text/event-stream')

        self.client = TestClient(app)

    def test_json_and_error_responses_are_encrypted(self):
        response = self.client.get('/myai/apijson/example')
        self.assertEqual(response.headers['X-Data-Encrypted'], 'AES')
        self.assertEqual(response.headers['content-type'], 'application/json')
        self.assertEqual(int(response.headers['content-length']), len(response.content))
        self.assertEqual(json.loads(decrypt(response.json()['data'])), {'items': [None, 1, False]})
        response = self.client.get('/myai/apijson/missing')
        self.assertEqual(response.status_code, 404)
        self.assertEqual(json.loads(decrypt(response.json()['data'])), {'detail': 'Not Found'})

    def test_large_json_processing_does_not_block_event_loop(self):
        def slow_encrypt(*_args):
            time.sleep(0.15)
            return b'{}'

        async def exercise():
            sent = []

            async def send(message):
                sent.append(message)

            async def app(_scope, _receive, send_response):
                await send_response({'type': 'http.response.start', 'status': 200,
                                     'headers': [(b'content-type', b'application/json')]})
                await send_response({'type': 'http.response.body', 'body': b'{"data":"' + b'a' * (256 * 1024) + b'"}'})

            with patch('utils.response_encryption.encrypted_json_body', side_effect=slow_encrypt):
                started = time.monotonic()
                request = asyncio.create_task(ResponseEncryptionMiddleware(app)(
                    {'type': 'http', 'method': 'GET', 'path': '/myai/apijson/example'}, None, send))
                await asyncio.sleep(0.02)
                lag = time.monotonic() - started
                await request
            self.assertLess(lag, 0.08)
            self.assertEqual(sent[1]['body'], b'{}')

        asyncio.run(exercise())

    def test_large_json_keeps_encryption_envelope(self):
        payload = {'message': '中文', 'content': '内容' * (256 * 1024)}
        original = json.dumps(payload, ensure_ascii=False).encode()

        async def exercise():
            sent = []

            async def send(message):
                sent.append(message)

            async def app(_scope, _receive, send_response):
                await send_response({'type': 'http.response.start', 'status': 200,
                                     'headers': [(b'content-type', b'application/json')]})
                await send_response({'type': 'http.response.body', 'body': original})

            await ResponseEncryptionMiddleware(app)(
                {'type': 'http', 'method': 'GET', 'path': '/myai/apijson/example'}, None, send)
            headers = dict(sent[0]['headers'])
            body = sent[1]['body']
            self.assertEqual(int(headers[b'content-length']), len(body))
            self.assertEqual(json.loads(decrypt(json.loads(body)['data'])), {'content': payload['content']})

        asyncio.run(exercise())

    def test_other_paths_and_downloads_remain_original(self):
        for path in ['/myai/manager/example', '/myai/apijson/download', '/myai/apijson-other']:
            response = self.client.get(path)
            self.assertNotIn('X-Data-Encrypted', response.headers)

    def test_response_header_names_are_case_insensitive(self):
        async def exercise():
            for extra in ([], [(b'Content-Disposition', b'attachment; filename=example.json')]):
                sent = []

                async def send(message):
                    sent.append(message)

                async def app(scope, receive, send):
                    await send({'type': 'http.response.start', 'status': 200, 'headers': [(b'Content-Type', b'Application/JSON')] + extra})
                    await send({'type': 'http.response.body', 'body': b'{"items":[]}'})

                await ResponseEncryptionMiddleware(app)({'type': 'http', 'method': 'POST', 'path': '/myai/apijson/example'}, None, send)
                headers = {k.lower(): v for k, v in sent[0]['headers']}
                self.assertEqual(b'x-data-encrypted' in headers, not bool(extra))
        asyncio.run(exercise())

    def test_response_encryption_exemptions_match_current_wire_contract(self):
        for path in ('/myai/manager', '/myai/apijson/manager/session-crypto-key',
                     '/myai/apijson/chat-embed/sample/access'):
            self.assertFalse(should_encrypt_path(path))
        for path in ('/myai/apijson/templates/chat', '/myai/apijson/sessions/chat',
                     '/myai/apijson/sessions/chat/stream'):
            self.assertTrue(should_encrypt_path(path))

    def test_sse_preserves_events_and_encrypts_joined_data(self):
        response = self.client.post('/myai/apijson/sessions/chat/stream', json={})
        self.assertEqual(response.headers['X-Data-Encrypted'], 'AES')
        self.assertNotIn('content-length', response.headers)
        frames = response.text.split('\n\n')
        self.assertEqual(frames[0], ': ping')
        self.assertTrue(frames[1].startswith('event: delta\nid: 1\ndata: '))
        self.assertEqual(json.loads(decrypt(frames[1].split('data: ')[1])), {'content': '中文'})
        self.assertEqual(json.loads(decrypt(frames[2].split('data: ')[1])), {'ok': True})

    def test_invalid_key_fails_without_business_plaintext(self):
        with patch('utils.response_encryption.get_app_config', return_value={'cookie_aes_key': 'invalid'}):
            response = self.client.get('/myai/apijson/example')
        self.assertEqual(response.status_code, 503)
        self.assertFalse(self.handled)
        self.assertNotIn('中文', response.text)

    def test_invalid_key_can_be_repaired_without_plaintext_response(self):
        settings = {'cookie_aes_key': 'invalid'}
        app = FastAPI()
        app.add_middleware(ResponseEncryptionMiddleware)
        @app.put('/myai/apijson/manager/app-config')
        def repair():
            settings['cookie_aes_key'] = KEY
            return {'success': True, 'config': dict(settings)}
        with patch('utils.response_encryption.get_app_config', side_effect=lambda: dict(settings)):
            response = TestClient(app).put('/myai/apijson/manager/app-config')
        self.assertEqual(response.status_code, 200)
        self.assertEqual(json.loads(decrypt(response.json()['data']))['config']['cookie_aes_key'], KEY)
        self.assertNotIn(KEY, response.text)

    def test_sse_first_event_sent_before_generator_completes(self):
        async def exercise():
            sent = []

            async def send(message):
                sent.append(message)

            async def app(scope, receive, send):
                await send({'type': 'http.response.start', 'status': 200, 'headers': [(b'content-type', b'text/event-stream')]})
                await send({'type': 'http.response.body', 'body': b'event: delta\ndata: {"content":"a"}\n\n', 'more_body': True})
                self.assertEqual(json.loads(decrypt(sent[-1]['body'].decode().split('data: ')[1].strip())), {'content': 'a'})
                self.assertTrue(sent[-1]['more_body'])
                await send({'type': 'http.response.body', 'body': b'', 'more_body': False})

            await ResponseEncryptionMiddleware(app)({'type': 'http', 'method': 'GET', 'path': '/myai/apijson/stream'}, None, send)
        asyncio.run(exercise())

    def test_real_app_auth_cors_and_unexpected_error(self):
        from test.storage.support import isolated_storage
        import run
        from utils.manager_auth import create_manager_session
        with isolated_storage(), patch.dict(os.environ, {'_DB_INIT_DONE': '1'}), patch.object(run, 'preload_clients'), patch.object(run, 'has_valid_api_credential', return_value=False), patch('utils.app_config_proxy.get_app_config', return_value={'proxy_routes': []}), patch('utils.cors_middleware.get_app_config', return_value={'cors_allowed_origins': ['https://client.example']}):
            app = run.create_app()

            @app.get('/myai/apijson/test-error')
            def unexpected_error():
                raise RuntimeError('test failure')

            @app.post('/myai/apijson/test-echo')
            async def encrypted_echo(request: Request):
                return {'received': await request.json()}

            client = TestClient(app, raise_server_exceptions=False)
            denied = client.get('/myai/apijson/llm/chat', headers={'Origin': 'https://client.example'})
            self.assertEqual(denied.status_code, 401)
            self.assertEqual(denied.json()['code'], -1)
            self.assertEqual(json.loads(decrypt(denied.json()['data']))['error_code'], 'COOKIE_AUTH_REQUIRED')
            self.assertIn('X-Data-Encrypted', denied.headers['access-control-expose-headers'])
            self.assertEqual(denied.headers['access-control-allow-origin'], 'https://client.example')
            preflight = client.options('/myai/apijson/llm/chat', headers={
                'Origin': 'https://client.example', 'Access-Control-Request-Method': 'POST',
                'Access-Control-Request-Headers': 'content-type,x-request-encrypted',
            })
            self.assertEqual(preflight.status_code, 200)
            self.assertIn('x-request-encrypted', preflight.headers['access-control-allow-headers'].lower())
            self.assertNotIn('X-Data-Encrypted', preflight.headers)
            client.cookies.set(run.config.MANAGER_COOKIE_NAME, create_manager_session('test-user'))
            from test.auth.request_encryption_test import encrypt_json
            with patch('run.amanager_session_status', return_value=({'username': 'test-user'}, (), None)), \
                 patch('utils.request_decryption.get_app_config', return_value={'cookie_aes_key': KEY}), \
                 patch('utils.response_encryption.get_app_config', return_value={'cookie_aes_key': KEY}):
                payload = {'question': 'middleware-order'}
                echo = client.post('/myai/apijson/test-echo', content=encrypt_json(payload), headers={
                    'Content-Type': 'application/json', 'X-Request-Encrypted': 'AES',
                })
                self.assertEqual(echo.status_code, 200)
                self.assertEqual(json.loads(decrypt(echo.json()['data'])), {'received': payload})
                with self.assertLogs('run', level='ERROR'):
                    error = client.get('/myai/apijson/test-error', headers={'Origin': 'https://client.example'})
                    blocked = client.get('/myai/apijson/test-error', headers={'Origin': 'https://blocked.example'})
            self.assertEqual(error.status_code, 500)
            self.assertEqual(json.loads(decrypt(error.json()['data']))['error_code'], 'INTERNAL_ERROR')
            self.assertEqual(error.headers['access-control-allow-origin'], 'https://client.example')
            self.assertIn('X-Data-Encrypted', error.headers['access-control-expose-headers'])
            self.assertNotIn('access-control-allow-origin', blocked.headers)

    def test_config_key_length_and_preserved_override(self):
        from models.manager import config as settings
        for key in [KEY, KEY + '12345678', KEY * 2, '中文' * 4]:
            result = settings._normalize_app_config(dict(settings._FIELDS), {'cookie_aes_key': key})
            self.assertEqual(result['cookie_aes_key'], key)
        for key in ['x' * 17, '中文' * 8, '中文' * 16]:
            with self.assertRaisesRegex(ValueError, '字节'):
                settings._normalize_app_config(dict(settings._FIELDS), {'cookie_aes_key': key})
        with patch.object(settings, '_cache', {'ts': 0, 'loaded_at': 0, 'value': None}), patch.object(settings, 'load_setting', return_value={'cookie_aes_key': KEY}):
            self.assertEqual(settings.get_app_config()['cookie_aes_key'], KEY)
        with patch.object(settings, '_cache', {'ts': 0, 'loaded_at': 0, 'value': None}), patch.object(settings, 'load_setting', return_value={'cookie_aes_key': 'x' * 37}):
            self.assertEqual(settings.get_app_config()['cookie_aes_key'], settings.config.COOKIE_AES_KEY)

    def test_head_options_and_empty_statuses_have_no_encryption_header(self):
        self.assertNotIn('X-Data-Encrypted', self.client.head('/myai/apijson/example').headers)
        self.assertNotIn('X-Data-Encrypted', self.client.options('/myai/apijson/example').headers)
        for status in (204, 304):
            app = FastAPI()
            app.add_middleware(ResponseEncryptionMiddleware)

            @app.get('/myai/apijson/empty')
            def empty():
                return Response(status_code=status, media_type='application/json')

            response = TestClient(app).get('/myai/apijson/empty')
            self.assertEqual(response.content, b'')
            self.assertNotIn('X-Data-Encrypted', response.headers)

    def test_proxy_state_preserves_original_response(self):
        async def exercise():
            sent = []

            async def send(message):
                sent.append(message)

            async def app(scope, receive, send):
                scope.setdefault('state', {})['response_encryption_bypass'] = True
                await send({'type': 'http.response.start', 'status': 200, 'headers': [(b'content-type', b'application/json')]})
                await send({'type': 'http.response.body', 'body': b'{"upstream":true}'})

            await ResponseEncryptionMiddleware(app)({'type': 'http', 'method': 'GET', 'path': '/myai/apijson/proxy'}, None, send)
            self.assertNotIn(b'x-data-encrypted', dict(sent[0]['headers']))
            self.assertEqual(sent[1]['body'], b'{"upstream":true}')
        asyncio.run(exercise())
