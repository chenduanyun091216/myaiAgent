from datetime import datetime
import tempfile
import unittest
from pathlib import Path

from models.files.favorites import FavoriteError, PersonalFavoritesService


from test.storage.orm_support import MemoryDatabase


class PersonalFavoritesTest(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.addCleanup(self.directory.cleanup)
        self.db = MemoryDatabase()
        self.service = PersonalFavoritesService(self.db, self.directory.name)

    def test_text_persists_and_other_users_including_admin_cannot_access(self):
        item = self.service.create('alice', {'kind': 'text', 'title': '笔记', 'content': '<script>plain text</script>'})
        restored = PersonalFavoritesService(self.db, self.directory.name)
        self.assertEqual(restored.get('alice', item['id'])['content'], '<script>plain text</script>')
        self.assertEqual(restored.list('alice')['total'], 1)
        self.assertEqual(restored.list('admin')['items'], [])
        for actor in ('bob', 'admin'):
            with self.assertRaises(FavoriteError) as error:
                restored.get(actor, item['id'])
            self.assertEqual(error.exception.status_code, 404)
            with self.assertRaises(FavoriteError):
                restored.update(actor, item['id'], {'title': 'changed', 'content': 'x'})
            with self.assertRaises(FavoriteError):
                restored.delete(actor, item['id'])

    def test_links_only_allow_http_and_https_without_embedded_credentials(self):
        for url in ('javascript:alert(1)', 'file:///etc/passwd', '//example.com', 'https://user:secret@example.com', 'https://', 'https://example.com\nHeader: value'):
            with self.subTest(url=url), self.assertRaises(FavoriteError):
                self.service.create('alice', {'kind': 'link', 'title': '地址', 'url': url})
        item = self.service.create('alice', {'kind': 'link', 'title': '系统', 'url': 'https://example.com/path?q=1', 'content': '备注'})
        self.assertEqual(item['url'], 'https://example.com/path?q=1')

    def test_pin_persists_orders_before_pagination_and_checks_owner(self):
        from sqlalchemy import update
        from models.files.entities import PersonalFavorite
        first = self.service.create('alice', {'kind': 'text', 'title': 'old', 'content': 'note'})
        self.db.execute_update(update(PersonalFavorite).where(PersonalFavorite.id == first['id']).values(created_at=datetime(2020, 1, 1)))
        second = self.service.create('alice', {'kind': 'link', 'title': 'new', 'url': 'https://example.com'})
        self.assertEqual(self.service.list('alice', limit=1)['items'][0]['id'], second['id'])
        self.service.set_pinned('alice', first['id'], True)
        restored = PersonalFavoritesService(self.db, self.directory.name)
        self.assertEqual(restored.list('alice', limit=1)['items'][0]['id'], first['id'])
        self.assertEqual(restored.list('alice', query='old')['items'][0]['pinned'], 1)
        self.service.set_pinned('alice', first['id'], True)
        for actor in ('bob', 'admin'):
            with self.assertRaises(FavoriteError):
                self.service.set_pinned(actor, first['id'], False)
        for invalid in (1, 'true', None):
            with self.assertRaises(FavoriteError):
                self.service.set_pinned('alice', first['id'], invalid)
        self.service.set_pinned('alice', first['id'], False)
        self.assertEqual(restored.list('alice', limit=1)['items'][0]['id'], second['id'])

    def test_file_is_private_and_delete_removes_only_its_blob(self):
        first = self.service.upload('alice', {'title': '文档'}, b'document', '../../example.txt')
        second = self.service.upload('bob', {}, b'other', 'other.txt')
        self.assertEqual(first['filename'], 'example.txt')
        self.assertEqual(self.service.file_path('alice', first['id']).read_bytes(), b'document')
        with self.assertRaises(FavoriteError):
            self.service.file_path('admin', first['id'])
        self.service.delete('alice', first['id'])
        self.assertFalse((self.service.root / first['id']).exists())
        self.assertTrue(self.service.file_path('bob', second['id']).exists())

    def test_failed_insert_cleans_file_and_oversize_upload_is_rejected(self):
        self.db.fail_insert = True
        with self.assertRaises(FavoriteError):
            self.service.upload('alice', {}, b'document', 'example.txt')
        self.assertEqual(list(Path(self.service.root).iterdir()), [])
        self.service.max_file_bytes = 3
        with self.assertRaises(FavoriteError):
            self.service.upload('alice', {}, b'1234', 'example.txt')

    def test_edit_keeps_file_and_kind_and_unchanged_update_succeeds(self):
        item = self.service.upload('alice', {}, b'document', 'example.txt')
        updated = self.service.update('alice', item['id'], {'title': '新标题', 'content': '备注', 'kind': 'link'})
        self.assertEqual(updated['kind'], 'file')
        self.assertEqual(updated['content'], '备注')
        self.assertEqual(self.service.file_path('alice', item['id']).read_bytes(), b'document')
        original_update = self.db.execute_update
        self.db.execute_update = lambda *_args: 0
        self.assertEqual(self.service.update('alice', item['id'], {'title': '新标题', 'content': '备注'})['title'], '新标题')
        self.db.execute_update = original_update

    def test_text_link_conversion_keeps_owner_and_file_boundary(self):
        item = self.service.create('alice', {'kind': 'text', 'title': '系统', 'content': '笔记'})
        updated = self.service.update('alice', item['id'], {'kind': 'link', 'title': '系统', 'url': 'https://example.com', 'content': ''})
        self.assertEqual(updated['kind'], 'link')
        self.assertEqual(self.service.get('alice', item['id'])['kind'], 'link')
        updated = self.service.update('alice', item['id'], {'kind': 'text', 'title': '系统', 'content': '改为笔记'})
        self.assertEqual(updated['kind'], 'text')
        self.assertEqual(updated['url'], '')
        with self.assertRaises(FavoriteError):
            self.service.update('bob', item['id'], {'kind': 'link', 'title': '系统', 'url': 'https://example.com'})
        with self.assertRaises(FavoriteError):
            self.service.update('alice', item['id'], {'kind': 'file', 'title': '系统', 'content': ''})

    def test_validation_and_invalid_ids(self):
        for payload in ({'kind': 'password', 'title': 'x'}, {'kind': 'text', 'title': '', 'content': 'x'}, {'kind': 'text', 'title': 'x', 'content': ''}, {'kind': 'text', 'title': 'x' * 121, 'content': 'x'}):
            with self.subTest(payload=payload), self.assertRaises(FavoriteError):
                self.service.create('alice', payload)
        with self.assertRaises(FavoriteError):
            self.service.get('alice', '../../etc/passwd')

    def test_failed_delete_keeps_file_and_failed_update_is_not_success(self):
        item = self.service.upload('alice', {}, b'document', 'example.txt')
        self.db.last_error = 'unavailable'
        def fail_update(*_args):
            self.db.last_error = 'unavailable'
            return 0
        self.db.execute_update = fail_update
        with self.assertRaises(FavoriteError):
            self.service.delete('alice', item['id'])
        self.assertTrue(self.service.file_path('alice', item['id']).exists())
        with self.assertRaises(FavoriteError) as error:
            self.service.update('alice', item['id'], {'title': 'new', 'content': 'x'})
        self.assertEqual(error.exception.status_code, 503)

    def test_cleanup_failure_is_reported_and_access_is_revoked(self):
        from unittest.mock import patch
        item = self.service.upload('alice', {}, b'document', 'example.txt')
        with patch.object(Path, 'unlink', side_effect=PermissionError('denied')), self.assertLogs('models.files.favorites', level='WARNING'):
            result = self.service.delete('alice', item['id'])
        self.assertTrue(result['file_cleanup_pending'])
        with self.assertRaises(FavoriteError):
            self.service.file_path('alice', item['id'])


if __name__ == '__main__':
    unittest.main()
