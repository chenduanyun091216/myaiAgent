import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from starlette.middleware.gzip import GZipMiddleware
from starlette.testclient import TestClient
from utils.manager_assets import ManagerStaticFiles
from utils.manager_summary_cache import ManagerSummaryInvalidationMiddleware, is_summary_mutation


class ManagerAssetsTest(unittest.TestCase):
    def test_static_cache_conditional_requests_and_gzip(self):
        with tempfile.TemporaryDirectory() as directory:
            Path(directory, 'example.js').write_text('const sample = 1;\n' * 300)
            app = FastAPI()
            app.mount('/assets', GZipMiddleware(ManagerStaticFiles(directory=directory), minimum_size=1024))
            with TestClient(app) as client:
                response = client.get('/assets/example.js?v=test')
                self.assertIn('max-age=3600', response.headers['cache-control'])
                self.assertEqual(response.headers['content-encoding'], 'gzip')
                cached = client.get('/assets/example.js?v=test', headers={'If-None-Match':response.headers['etag']})
                self.assertEqual(cached.status_code, 304)
                self.assertIn('max-age=3600', cached.headers['cache-control'])
                self.assertIn('max-age=0', client.get('/assets/example.js').headers['cache-control'])

    def test_extension_download_selects_package_for_server_environment(self):
        with tempfile.TemporaryDirectory() as directory:
            package_dir = Path(directory, 'manager', 'agent-studio')
            package_dir.mkdir(parents=True)
            Path(package_dir, 'local-file-extension-testing.zip').write_bytes(b'testing-package')
            Path(package_dir, 'local-file-extension-production.zip').write_bytes(b'production-package')
            for mode, expected in (('testing', b'testing-package'), ('production', b'production-package')):
                app = FastAPI()
                app.mount('/assets', ManagerStaticFiles(directory=directory, extension_package_mode=mode))
                with TestClient(app) as client:
                    response = client.get('/assets/manager/agent-studio/local-file-extension.zip?v=1.0.5')
                    head = client.head('/assets/manager/agent-studio/local-file-extension.zip?v=1.0.5')
                self.assertEqual(response.content, expected)
                self.assertEqual(response.headers['x-agent-extension-mode'], mode)
                self.assertEqual(response.headers['content-disposition'], f'attachment; filename="local-file-extension-{mode}.zip"')
                self.assertEqual(head.status_code, 200)
                self.assertEqual(head.headers['x-agent-extension-mode'], mode)

    def test_only_relevant_mutations_invalidate(self):
        for path in ('/jxai/apijson/manager/knowledge/home', '/jxai/apijson/manager/files/stats', '/jxai/apijson/chromadb/collections', '/jxai/apijson/manager/templates/query', '/jxai/apijson/manager/workflows/node-types', '/jxai/apijson/manager/workflows/12/runs/34', '/jxai/apijson/manager/scheduler/tasks/12', '/jxai/apijson/chromadb/import/status'):
            self.assertFalse(is_summary_mutation(path, 'POST'))
        self.assertTrue(is_summary_mutation('/jxai/apijson/manager/knowledge/history/clear', 'POST'))
        self.assertTrue(is_summary_mutation('/jxai/apijson/manager/files/abc', 'DELETE'))
        app = FastAPI()
        app.add_middleware(ManagerSummaryInvalidationMiddleware)
        @app.post('/jxai/apijson/manager/knowledge/text')
        def write():
            return {'success':True}
        with patch('utils.manager_summary_cache.ainvalidate_summaries') as invalidate, TestClient(app) as client:
            client.post('/jxai/apijson/manager/knowledge/text', json={})
            invalidate.assert_called_once()
