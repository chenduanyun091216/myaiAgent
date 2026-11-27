import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from models.files.favorites import PersonalFavoritesService
from test.manager.personal_favorites_test import MemoryDatabase
from views import personal_favorites_view as view


class PersonalFavoritesAPITest(unittest.TestCase):
    def setUp(self):
        import tempfile
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.db = MemoryDatabase()
        self.service = PersonalFavoritesService(self.db, self.directory.name)
        self.actor = None
        user_patch = patch.object(view, 'approved_manager_user', lambda _request: self.actor)
        service_patch = patch.object(view, '_service', lambda: self.service)
        user_patch.start()
        service_patch.start()
        self.addCleanup(user_patch.stop)
        self.addCleanup(service_patch.stop)
        app = FastAPI()
        app.include_router(view.personal_favorites_router)
        app.include_router(view.favorite_files_router)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)
        self.path = '/jxai/apijson/manager/personal-favorites'

    def test_every_route_requires_approved_manager_identity(self):
        for method, url in (('POST', '/query'), ('POST', ''), ('POST', '/upload'), ('PUT', '/' + 'a' * 32), ('DELETE', '/' + 'a' * 32), ('GET', '/' + 'a' * 32 + '/download'), ('GET', '/' + 'a' * 32 + '/preview')):
            with self.subTest(method=method, url=url):
                response = self.client.request(method, self.path + url)
                self.assertEqual(response.status_code, 401)

    def test_create_edit_list_and_admin_cannot_override_owner(self):
        self.actor = {'username': 'alice'}
        response = self.client.post(self.path, json={'kind': 'text', 'title': '笔记', 'content': 'draft', 'username': 'bob'})
        self.assertEqual(response.status_code, 201)
        item_id = response.json()['item']['id']
        self.assertEqual(self.client.post(self.path + '/query', json={}).json()['total'], 1)
        updated = self.client.put(self.path + '/' + item_id, json={'title': '笔记', 'content': 'edited'})
        self.assertEqual(updated.json()['item']['content'], 'edited')
        self.assertEqual(updated.headers['cache-control'], 'no-store')
        self.actor = {'username': 'admin', 'is_admin': True}
        self.assertEqual(self.client.post(self.path + '/query', json={}).json()['total'], 0)
        for method, suffix in (('PUT', ''), ('DELETE', ''), ('GET', '/download')):
            response = self.client.request(method, self.path + '/' + item_id + suffix, json={'title': 'x', 'content': 'x'})
            self.assertEqual(response.status_code, 404)

    def test_pin_requires_identity_boolean_and_owner(self):
        missing = self.path + '/' + 'a' * 32 + '/pin'
        self.assertEqual(self.client.put(missing, json={'pinned': True}).status_code, 401)
        self.actor = {'username': 'alice'}
        item = self.service.upload('alice', {}, b'file', 'note.txt')
        url = self.path + '/' + item['id'] + '/pin'
        for payload in ({}, {'pinned': 'true'}, {'pinned': 1}, []):
            self.assertEqual(self.client.put(url, json=payload).status_code, 400)
        self.assertEqual(self.client.put(url, content='broken').status_code, 400)
        self.assertEqual(self.client.put(url, json={'pinned': True}).json()['item']['pinned'], 1)
        self.actor = {'username': 'admin', 'is_admin': True}
        self.assertEqual(self.client.put(url, json={'pinned': False}).status_code, 404)
        self.actor = {'username': 'alice'}
        self.assertEqual(self.client.put(url, json={'pinned': False}).json()['item']['pinned'], 0)
        def fail_update(*_args):
            self.db.last_error = 'unavailable'
            return 0
        self.db.execute_update = fail_update
        self.assertEqual(self.client.put(url, json={'pinned': True}).status_code, 503)

    def test_file_manager_access_is_read_only_and_checks_owner(self):
        self.actor = {'username': 'alice'}
        file = self.client.post(self.path + '/upload', files={'file': ('report.txt', b'private attachment')}).json()['item']
        note = self.client.post(self.path, json={'kind': 'text', 'title': 'Note', 'content': 'private note'}).json()['item']
        catalog = '/jxai/apijson/manager/files/personal-favorites/'
        for actor, expected in ((None, 401), ({'username': 'bob'}, 404),
                                ({'username': 'alice'}, 200), ({'username': 'admin', 'is_admin': True}, 200)):
            self.actor = actor
            with self.subTest(actor=actor):
                download = self.client.get(catalog + file['id'] + '/download')
                self.assertEqual(download.status_code, expected)
                preview = self.client.get(catalog + file['id'] + '/preview?content=json')
                self.assertEqual(preview.status_code, expected)
                if expected == 200:
                    self.assertEqual(download.content, b'private attachment')
                    self.assertEqual(download.headers['cache-control'], 'no-store')
                    self.assertEqual(preview.json()['text'], 'private attachment')
        self.assertEqual(self.client.get(catalog + note['id'] + '/preview').status_code, 404)
        self.assertEqual(self.client.delete(catalog + file['id']).status_code, 404)
        self.assertEqual(self.client.get(self.path + '/' + file['id'] + '/download').status_code, 404)

    def test_upload_download_delete_and_malformed_requests(self):
        self.actor = {'username': 'alice'}
        response = self.client.post(self.path + '/upload', files={'file': ('document.html', b'<script>not executed</script>', 'text/html')}, data={'title': '文档', 'content': '备注'})
        self.assertEqual(response.status_code, 201)
        item_id = response.json()['item']['id']
        response = self.client.get(self.path + '/' + item_id + '/download')
        self.assertEqual(response.content, b'<script>not executed</script>')
        self.assertEqual(response.headers['content-type'], 'application/octet-stream')
        self.assertIn('attachment', response.headers['content-disposition'])
        self.assertEqual(response.headers['x-content-type-options'], 'nosniff')
        self.assertEqual(self.client.delete(self.path + '/' + item_id).status_code, 200)
        self.assertEqual(self.client.get(self.path + '/' + item_id + '/download').status_code, 404)
        self.assertEqual(self.client.post(self.path, content='broken json').status_code, 400)
        self.assertEqual(self.client.post(self.path + '/upload', json={}).status_code, 415)
        self.assertEqual(self.client.post(self.path + '/upload', files={'wrong': ('x.txt', b'x')}).status_code, 400)

    def test_preview_content_and_owner_boundary(self):
        self.actor = {'username': 'alice'}
        from io import BytesIO
        from pypdf import PdfWriter
        writer = PdfWriter()
        writer.add_blank_page(width=100, height=100)
        pdf = BytesIO()
        writer.write(pdf)
        for filename, data, media_type in (('sample.pdf', pdf.getvalue(), 'application/pdf'), ('sample.png', b'png test', 'image/png'), ('sample.html', b'<script>alert(1)</script>', 'text/html')):
            with self.subTest(filename=filename):
                uploaded = self.client.post(self.path + '/upload', files={'file': (filename, data)})
                item_id = uploaded.json()['item']['id']
                url = self.path + '/' + item_id + '/preview'
                preview = self.client.get(url)
                self.assertEqual(preview.status_code, 200)
                self.assertIn(media_type, preview.headers['content-type'])
                if filename.endswith('.html'):
                    self.assertIn('&lt;script&gt;', preview.text)
                    self.assertNotIn('<script>', preview.text)
                else:
                    self.assertEqual(preview.content, data)
                    self.assertIn('inline', preview.headers['content-disposition'])
                self.actor = {'username': 'admin', 'is_admin': True}
                self.assertEqual(self.client.get(url).status_code, 404)
                self.actor = None
                self.assertEqual(self.client.get(url).status_code, 401)
                self.actor = {'username': 'alice'}
        item = self.client.post(self.path, json={'kind': 'text', 'title': 'note', 'content': 'text'}).json()['item']
        self.assertEqual(self.client.get(self.path + '/' + item['id'] + '/preview').status_code, 404)

    def test_preview_text_and_unsupported_file(self):
        self.actor = {'username': 'alice'}
        for filename, data, expected in (('note.txt', '正文内容'.encode(), '正文内容'), ('archive.zip', b'not a supported document', '不支持预览，请下载后用专业软件打开！')):
            item = self.client.post(self.path + '/upload', files={'file': (filename, data)}).json()['item']
            response = self.client.get(self.path + '/' + item['id'] + '/preview')
            self.assertEqual(response.status_code, 200)
            self.assertIn(expected, response.text)
            self.assertIn("default-src 'none'", response.headers['content-security-policy'])

    def test_markdown_preview_keeps_source_and_loads_renderer(self):
        self.actor = {'username': 'alice'}
        source = '# 标题\n\n**加粗**\n\n<script>alert(1)</script>'
        item = self.client.post(self.path + '/upload', files={'file': ('note.md', source.encode())}).json()['item']
        response = self.client.get(self.path + '/' + item['id'] + '/preview')
        self.assertEqual(response.status_code, 200)
        self.assertIn('id="fileMarkdownPreview"', response.text)
        self.assertIn('file-preview-content.js', response.text)
        self.assertIn('&lt;script&gt;', response.text)
        self.assertIn("script-src 'self'", response.headers['content-security-policy'])

    def test_video_preview_streams_inline_and_supports_ranges(self):
        self.actor = {'username': 'alice'}
        data = b'0123456789'
        item = self.client.post(self.path + '/upload', files={'file': ('clip.mp4', data)}).json()['item']
        response = self.client.get(self.path + '/' + item['id'] + '/preview', headers={'Range': 'bytes=2-5'})
        self.assertEqual(response.status_code, 206)
        self.assertEqual(response.content, b'2345')
        self.assertEqual(response.headers['content-type'], 'video/mp4')
        self.assertIn('inline', response.headers['content-disposition'])

    def test_code_preview_uses_language_and_preserves_whitespace(self):
        self.actor = {'username': 'alice'}
        for filename, language, source in (('script.py', 'python', 'def run():\n\n    return "<script>"\n'), ('query.sql', 'sql', 'SELECT *\nFROM example;\n')):
            with self.subTest(filename=filename):
                item = self.client.post(self.path + '/upload', files={'file': (filename, source.encode())}).json()['item']
                response = self.client.get(self.path + '/' + item['id'] + '/preview')
                self.assertEqual(response.status_code, 200)
                self.assertIn('id="fileCodePreview"', response.text)
                self.assertIn(f'data-language="{language}"', response.text)
                self.assertIn('syntax-highlight.js', response.text)
                from html import unescape
                self.assertIn(source, unescape(response.text))

    def test_database_failure_and_oversize_upload_are_explicit(self):
        self.actor = {'username': 'alice'}
        self.db.fail_insert = True
        self.assertEqual(self.client.post(self.path, json={'kind': 'text', 'title': 'test', 'content': 'test'}).status_code, 503)
        self.service.max_file_bytes = 3
        response = self.client.post(self.path + '/upload', files={'file': ('x.txt', b'1234')})
        self.assertEqual(response.status_code, 400)
        def fail_query(*_args):
            raise RuntimeError('database unavailable')
        self.db.execute_query = fail_query
        self.assertEqual(self.client.post(self.path + '/query', json={}).status_code, 503)


if __name__ == '__main__':
    unittest.main()
