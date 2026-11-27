import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from views import file_view, personal_favorites_view
from models.files.favorites import PersonalFavoritesService
from test.manager.personal_favorites_test import MemoryDatabase


class SharedFilePreviewTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.actor = {'username': 'alice', 'is_admin': False}
        favorites = PersonalFavoritesService(MemoryDatabase(), self.directory.name)
        self.files = {}
        self.favorites = favorites
        owner = self

        class Storage:
            mysql_client = None

            def get_file(self, file_id):
                return owner.files.get(file_id)

            def file_path(self, file_id):
                return favorites.file_path('alice', file_id)

            def read_bytes(self, file_id):
                return favorites.file_path('alice', file_id).read_bytes()

        for target, name, replacement in (
            (file_view, 'approved_manager_user', lambda _request: self.actor),
            (file_view, '_is_expired_wichat_attachment', lambda *_args: False),
            (file_view, '_service', lambda: Storage()),
            (personal_favorites_view, 'approved_manager_user', lambda _request: self.actor),
            (personal_favorites_view, '_service', lambda: favorites),
        ):
            patched = patch.object(target, name, replacement)
            patched.start()
            self.addCleanup(patched.stop)
        app = FastAPI()
        app.include_router(file_view.file_router)
        app.include_router(personal_favorites_view.personal_favorites_router)
        self.client = TestClient(app)
        self.addCleanup(self.client.close)

    def upload(self, filename, data):
        item = self.favorites.upload('alice', {'title': filename}, data, filename)
        self.files[item['id']] = {'original_name': filename, 'media_type': 'application/octet-stream', 'source': 'upload', 'created_by': 'alice', 'common_download': False}
        return (f"/jxai/manager/files/{item['id']}/preview", f"/jxai/apijson/manager/personal-favorites/{item['id']}/preview")

    def test_both_storage_routes_share_markdown_and_code_rendering(self):
        for filename, source, language in (('note.md', '# 标题\n\n**加粗**', 'markdown'), ('code.py', 'def run():\n    return True\n', 'python'), ('query.sql', 'SELECT * FROM example;', 'sql')):
            urls = self.upload(filename, source.encode())
            for url in urls:
                with self.subTest(url=url):
                    response = self.client.get(url)
                    self.assertEqual(response.status_code, 200)
                    self.assertIn(f'data-language="{language}"', response.text)
                    self.assertIn('shared/file-preview-content.js', response.text)
                    self.assertIn("script-src 'self'", response.headers['content-security-policy'])

    def test_both_routes_stream_media(self):
        for filename, media in (('video.mp4', 'video/mp4'), ('photo.png', 'image/png')):
            for url in self.upload(filename, b'0123456789'):
                response = self.client.get(url, headers={'Range': 'bytes=2-5'})
                self.assertEqual(response.status_code, 206)
                self.assertEqual(response.content, b'2345')
                self.assertEqual(response.headers['content-type'], media)
                self.assertIn('inline', response.headers['content-disposition'])

    def test_unification_does_not_widen_access(self):
        shared, private = self.upload('note.md', b'# private')
        self.actor = {'username': 'bob', 'is_admin': False}
        self.assertEqual(self.client.get(shared).status_code, 403)
        self.assertEqual(self.client.get(private).status_code, 404)
        self.actor = None
        self.assertEqual(self.client.get(shared).status_code, 401)
        self.assertEqual(self.client.get(private).status_code, 401)

    def test_office_content_and_unsupported_are_read_only(self):
        from io import BytesIO
        from docx import Document
        from openpyxl import Workbook
        from pptx import Presentation
        document = Document()
        document.add_paragraph('正文 <script>alert(1)</script>')
        document.add_table(rows=1, cols=2).cell(0, 0).text = '表格'
        workbook = Workbook()
        workbook.active.title = '数据'
        workbook.active.append(['姓名', '金额'])
        workbook.active.append(['测试', 42])
        workbook.create_sheet('空表')
        presentation = Presentation()
        presentation.slides.add_slide(presentation.slide_layouts[1]).shapes.title.text = '第一页'
        presentation.slides.add_slide(presentation.slide_layouts[6])
        for filename, source in [('report.docx', document), ('report.xlsx', workbook), ('report.pptx', presentation)]:
            output = BytesIO()
            source.save(output)
            for url in self.upload(filename, output.getvalue()):
                response = self.client.get(url + '?content=json')
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()['kind'], 'text')
                self.assertEqual(response.json()['language'], 'plaintext')
                self.assertIn('WPS', response.json()['notice'])
                self.assertNotIn('sections', response.json())
                self.assertNotIn('content-disposition', response.headers)
                html = self.client.get(url)
                self.assertEqual(html.status_code, 200)
                self.assertNotIn('<script>alert', html.text)
                self.assertIn('office-preview', html.text)
        for filename in ['broken.docx', 'unknown.bin', 'archive.zip', 'broken.pdf']:
            for url in self.upload(filename, b'invalid'):
                response = self.client.get(url + '?content=json')
                self.assertEqual(response.json()['kind'], 'unsupported')
                self.assertEqual(response.json()['text'], '不支持预览，请下载后用专业软件打开！')

    def test_legacy_office_prompts_to_download_in_both_routes(self):
        for filename in ['legacy.doc', 'legacy.ppt']:
            for url in self.upload(filename, b'invalid'):
                response = self.client.get(url + '?content=json')
                self.assertEqual(response.json()['kind'], 'unsupported')
                self.assertIn('请下载后用 WPS 打开', response.json()['text'])
                self.assertIn('请下载后用 WPS 打开', self.client.get(url).text)

    def test_preview_json_does_not_widen_access(self):
        shared, private = self.upload('note.md', b'# private')
        self.actor = {'username': 'bob', 'is_admin': False}
        self.assertEqual(self.client.get(shared + '?content=json').status_code, 403)
        self.assertEqual(self.client.get(private + '?content=json').status_code, 404)

    def test_valid_pdf_remains_inline(self):
        from io import BytesIO
        from pypdf import PdfWriter
        writer = PdfWriter()
        writer.add_blank_page(width=100, height=100)
        data = BytesIO()
        writer.write(data)
        for url in self.upload('preview.pdf', data.getvalue()):
            response = self.client.get(url)
            self.assertEqual(response.headers['content-type'], 'application/pdf')
            self.assertIn('inline', response.headers['content-disposition'])

    def test_pdf_inline_download_bypasses_preview_parser(self):
        payload = b'%PDF-1.7 deliberately malformed for parser fallback'
        preview_urls = self.upload('broken.pdf', payload)
        file_id = preview_urls[0].split('/')[-2]
        routes = (
            f'/jxai/apijson/files/{file_id}/download?inline=1',
            f'/jxai/apijson/manager/personal-favorites/{file_id}/download?inline=1',
        )
        with patch.object(file_view.ManagerUserService, 'password_expired', return_value=False):
            for url in routes:
                with self.subTest(url=url):
                    response = self.client.get(url)
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.headers['content-type'], 'application/pdf')
                    self.assertIn('inline', response.headers['content-disposition'])
                    self.assertEqual(response.content, payload)

    def test_large_text_is_bounded_without_document_parsing(self):
        for filename in ['large.txt', 'large.csv', 'large.md', 'large.py']:
            for url in self.upload(filename, ('一行内容\n' * 50000).encode()):
                response = self.client.get(url + '?content=json')
                payload = response.json()
                self.assertTrue(payload['truncated'])
                self.assertLessEqual(len(payload['text']), 200000)
                self.assertLessEqual(len(payload['text'].splitlines()), 2000)
                self.assertEqual(payload['language'], 'plaintext')
                self.assertIn('预览已截取', self.client.get(url).text)

    def test_text_preview_preserves_original_lines_without_ocr(self):
        source = 'data:image/png;base64,aW52YWxpZA==\n' + '原始正文 ' * 300
        for url in self.upload('original.txt', source.encode()):
            with patch('models.document_import.formats._ocr_inline_images', side_effect=AssertionError('preview must not OCR')):
                payload = self.client.get(url + '?content=json').json()
            self.assertEqual(payload['text'], source)

    def test_long_single_line_is_bounded(self):
        for url in self.upload('long.json', b' ' * (300 * 1024)):
            payload = self.client.get(url + '?content=json').json()
            self.assertTrue(payload['truncated'])
            self.assertLessEqual(len(payload['text']), 200000)
