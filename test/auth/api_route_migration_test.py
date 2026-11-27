"""New-release URL coverage against the actual app and all page request literals."""
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from fastapi.routing import APIRoute
from fastapi.responses import HTMLResponse
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]


def application_routes(app):
    for entry in app.routes:
        router = getattr(entry, 'original_router', None)
        if router is not None:
            yield from router.routes
        else:
            yield entry


class APIRouteMigrationTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        import run
        with patch.dict(os.environ, {'_DB_INIT_DONE': '1'}), patch.object(run, 'preload_clients'):
            cls.app = run.create_app()
        cls.routes = [route for route in application_routes(cls.app) if isinstance(route, APIRoute)]

    def test_json_routes_use_one_prefix_and_old_apis_are_gone(self):
        exceptions = {'/docs', '/myai/manager',
                      '/myai/chat-embed/{app_id}',
                      '/myai/agent/sql_search', '/myai/agent/sql_search/{table_prefix}',
                      '/myai/manager/docs', '/myai/manager/openapi.json',
                      '/myai/manager/files/{file_id}/preview'}
        for route in self.routes:
            with self.subTest(path=route.path):
                self.assertFalse(route.path.startswith('/myai/manager/api'))
                self.assertTrue(route.path.startswith('/myai/apijson/') or route.path in exceptions)
        self.assertEqual(len({(method, route.path) for route in self.routes for method in route.methods}),
                         sum(len(route.methods) for route in self.routes))

    def test_all_frontend_api_literals_resolve_to_registered_routes(self):
        checked = 0
        for folder in ('templates', 'static/manager'):
            for source in (ROOT / folder).rglob('*'):
                if source.suffix not in {'.js', '.html'} or 'vendor' in source.parts:
                    continue
                text = source.read_text()
                self.assertNotIn('/myai/manager/api', text, str(source))
                for literal in re.findall(r'/myai/apijson[-a-zA-Z0-9_/$%{}.=?&]*', text):
                    literal = literal.split('?')[0]
                    # Template substitutions stand for a complete route segment.
                    path = re.sub(r'\$?\{[^}]*\}', '{value}', literal)
                    path = re.sub(r'/[0-9a-fA-F]{32}(?=/|$)', '/{value}', path)
                    # Concatenated URL roots are checked as registered route prefixes.
                    path = path.rstrip('/.,;)')
                    if not path or '${' in path:
                        continue
                    pattern = '^' + re.escape(path).replace(r'\{value\}', '.*') + '(?:/.*)?$'
                    matches = [route.path for route in self.routes
                               if re.match(pattern, re.sub(r'\{[^}]+\}', 'value', route.path))]
                    self.assertTrue(matches, f'{source.relative_to(ROOT)}: {literal}')
                    checked += 1
        self.assertGreater(checked, 100)

    def test_new_install_registers_only_encrypted_session_and_template_chat(self):
        from utils.request_decryption import should_decrypt_request
        from utils.response_encryption import should_encrypt_path

        paths = {route.path for route in self.routes}
        schema = self.app.openapi()
        for path in ('/myai/apijson/sessions/chat', '/myai/apijson/templates/chat'):
            self.assertIn(path, paths)
            self.assertIn(path, schema['paths'])
            self.assertTrue(should_decrypt_request(path, 'POST'))
            self.assertTrue(should_encrypt_path(path))
        for path in ('/myai/apijson/session/chat', '/myai/apijson/template/chat'):
            self.assertNotIn(path, paths)
            self.assertNotIn(path, schema['paths'])

    def test_manager_intelligent_chat_uses_encrypted_aliases(self):
        manager_sources = [
            ROOT / 'static/manager/manager-core.js',
            ROOT / 'static/manager/chat/sessions.js',
            ROOT / 'static/manager/chat/generation.js',
            ROOT / 'static/manager/wichat/wichat.js',
            ROOT / 'static/manager/chat/chat-files.js',
        ]
        text = '\n'.join(path.read_text() for path in manager_sources)
        for suffix in (
            'sessions/chat', 'sessions/chat/stream', 'sessions/get', 'sessions/user/list',
            'sessions/user/rename', 'sessions/user/delete', 'sessions/user/mode',
        ):
            self.assertIn('/myai/apijson/' + suffix, text)
        self.assertNotIn('/myai/apijson/session/', text)

    def test_every_protected_api_method_rejects_missing_session(self):
        from test.auth.api_response_integration_test import _AsyncResourceFixture
        from test.storage.support import isolated_storage
        from test.auth.response_encryption_test import KEY, decrypt
        from test.auth.request_encryption_test import encrypt_json
        from utils.request_decryption import should_decrypt_request
        from utils.response_encryption import should_encrypt_path
        import json
        public = {('POST', '/myai/apijson/manager/login'), ('POST', '/myai/apijson/manager/register'),
                  ('POST', '/myai/apijson/manager/session-status'),
                  ('GET', '/myai/apijson/check'), ('GET', '/myai/apijson/files/{file_id}/download')}
        schema = self.app.openapi()
        with TemporaryDirectory(prefix='jxai-auth-routes-') as directory, \
             isolated_storage(database_path=Path(directory) / 'auth.sqlite') as (_, redis), \
             patch('utils.response_encryption.get_app_config', return_value={'cookie_aes_key': KEY}), \
             patch('utils.request_decryption.get_app_config', return_value={'cookie_aes_key': KEY}), \
             patch('run.has_valid_api_credential', return_value=False), patch('run.parse_manager_session', return_value=None):
            client = TestClient(_AsyncResourceFixture(self.app, Path(directory) / 'auth.sqlite', redis))
            self.addCleanup(client.close)
            for route in self.routes:
                if not route.path.startswith('/myai/apijson/'):
                    continue
                path = re.sub(r'\{[^}]+\}', '1', route.path)
                for method in route.methods:
                    if (method, route.path) in public:
                        continue
                    with self.subTest(method=method, path=path):
                        content = schema['paths'].get(route.path, {}).get(method.lower(), {}).get('requestBody', {}).get('content', {})
                        kwargs = {}
                        if 'application/json' in content and should_decrypt_request(path, method):
                            kwargs = {'content': encrypt_json({}, KEY), 'headers': {
                                'Content-Type': 'application/json', 'X-Request-Encrypted': 'AES',
                            }}
                        result = client.request(method, path, **kwargs)
                        self.assertEqual(result.status_code, 401)
                        if should_encrypt_path(route.path):
                            self.assertEqual(result.headers['X-Data-Encrypted'], 'AES')
                            wire = result.json()
                            self.assertEqual((wire['success'], wire['code']), (False, -1))
                            expected = 'MANAGER_SESSION_REQUIRED' if route.path.startswith('/myai/apijson/manager/') else 'COOKIE_AUTH_REQUIRED'
                            self.assertEqual(json.loads(decrypt(wire['data']))['error_code'], expected)
                        else:
                            self.assertNotIn('X-Data-Encrypted', result.headers)
