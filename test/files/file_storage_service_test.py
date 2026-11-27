import io
import tempfile
import unittest
from pathlib import Path

from models.files.favorites import PersonalFavoritesService
from models.files.storage import FileStorageError, FileStorageService


from test.storage.orm_support import MemoryDatabase


class FileStorageServiceTest(unittest.TestCase):
    def test_interrupted_stream_removes_temporary_upload(self):
        class InterruptedStream(io.BytesIO):
            def __init__(self, data):
                super().__init__(data)
                self.read_count = 0

            def read(self, size=-1):
                self.read_count += 1
                if self.read_count > 1:
                    raise OSError("upload interrupted")
                return super().read(min(size, 4))

        with tempfile.TemporaryDirectory() as directory:
            service = FileStorageService(MemoryDatabase(), directory)
            with self.assertRaisesRegex(OSError, "upload interrupted"):
                service.save_stream(InterruptedStream(b"partial payload"), "upload.txt", "text/plain")
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_metadata_failure_removes_uploaded_blob(self):
        database = MemoryDatabase()
        database.fail_insert = True
        with tempfile.TemporaryDirectory() as directory:
            service = FileStorageService(database, directory)
            with self.assertRaisesRegex(FileStorageError, "保存文件元数据失败"):
                service.save_stream(io.BytesIO(b"payload"), "upload.txt", "text/plain")
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_favorites_contribute_to_visible_catalog_and_physical_size(self):
        db = MemoryDatabase()
        with tempfile.TemporaryDirectory() as directory:
            storage = FileStorageService(db, directory)
            favorites = PersonalFavoritesService(db, directory)
            alice = favorites.upload('alice', {}, b'same', 'alice.pdf')
            bob = favorites.upload('bob', {}, b'same', 'bob.pdf')
            favorites.create('alice', {'kind': 'text', 'title': 'Note', 'content': 'private'})
            storage.save_bytes(b'same', 'regular.pdf', 'application/pdf', 'alice')
            storage.save_bytes(b'same', 'second.pdf', 'application/pdf', 'alice')

            own = storage.storage_stats('alice')
            self.assertEqual((own['total'], own['physical_files'], own['physical_bytes']), (3, 2, 8))
            self.assertEqual(own['filter_counts']['sources']['personal_favorite'], 1)
            self.assertEqual(storage.overview_stats('alice')['total_bytes'], 12)
            self.assertEqual(storage.storage_stats('bob', query='alice.pdf')['total'], 0)
            self.assertEqual(storage.storage_stats('alice', common_download=True)['total'], 0)
            self.assertEqual(storage.storage_stats('alice', source='personal_favorite', created_by='bob')['total'], 0)

            all_files = storage.storage_stats('admin', True)
            self.assertEqual((all_files['total'], all_files['physical_files'], all_files['physical_bytes']), (4, 3, 12))
            first = storage.storage_stats('admin', True, source='personal_favorite', file_type='pdf', limit=1)
            second = storage.storage_stats('admin', True, source='personal_favorite', file_type='pdf', limit=1, offset=1)
            self.assertEqual({first['files'][0]['file_id'], second['files'][0]['file_id']}, {alice['id'], bob['id']})
            self.assertEqual(first['total'], 2)
            favorites.delete('alice', alice['id'])
            self.assertEqual(storage.storage_stats('alice')['physical_bytes'], 4)

    def test_creator_filter_applies_before_pagination_and_preserves_visibility(self):
        with tempfile.TemporaryDirectory() as directory:
            service = FileStorageService(MemoryDatabase(), directory)
            service.save_bytes(b'a', 'alice.txt', 'text/plain', 'alice')
            service.save_bytes(b'bb', 'bob.txt', 'text/plain', 'bob')
            result = service.storage_stats('admin', True, created_by='bob', limit=1)
            self.assertEqual(result['total'], 1)
            self.assertEqual(result['total_bytes'], 2)
            self.assertEqual(result['physical_bytes'], 2)
            self.assertEqual(result['creator_count'], 1)
            self.assertEqual(result['files'][0]['created_by'], 'bob')
            self.assertEqual(service.list_files('alice', created_by='bob')['total'], 0)
            self.assertEqual(service.list_files('admin', True, created_by="bob' OR 1=1 --")['total'], 0)
            self.assertEqual(service.list_files('admin', True, created_by='bob', offset=1)['files'], [])

    def test_file_search_matches_remarks_in_list_and_statistics(self):
        with tempfile.TemporaryDirectory() as directory:
            database = MemoryDatabase()
            service = FileStorageService(database, directory)

            item = service.save_bytes(b'doc', 'notes.txt', 'text/plain', 'tester')
            service.update_remark(item['file_id'], 'release notes', 'tester')
            service.save_bytes(b'other', 'unrelated.txt', 'text/plain', 'tester')
            result = service.storage_stats('tester', query='release')
            self.assertEqual([row['file_id'] for row in result['files']], [item['file_id']])
            self.assertEqual(result['total'], 1)
            self.assertEqual(result['physical_bytes'], 3)
            self.assertEqual(result['creator_count'], 1)

    def test_creator_count_uses_current_file_filters_and_counts_distinct_users(self):
        with tempfile.TemporaryDirectory() as directory:
            service = FileStorageService(MemoryDatabase(), directory)
            service.save_bytes(b'a', 'release-a.txt', 'text/plain', 'alice')
            service.save_bytes(b'b', 'release-b.txt', 'text/plain', 'alice')
            service.save_bytes(b'c', 'other.txt', 'text/plain', 'bob')

            unfiltered = service.storage_stats('admin', True)
            filtered = service.storage_stats('admin', True, query='release')
            creator_filtered = service.storage_stats('admin', True, created_by='bob')

            self.assertEqual(unfiltered['creator_count'], 2)
            self.assertEqual(filtered['creator_count'], 1)
            self.assertEqual(creator_filtered['creator_count'], 1)

    def test_filter_option_counts_follow_other_active_filters(self):
        with tempfile.TemporaryDirectory() as directory:
            service = FileStorageService(MemoryDatabase(), directory)
            first_group = service.create_group('第一组', 'alice')
            second_group = service.create_group('第二组', 'alice')
            service.save_bytes(b'a', 'a.txt', 'text/plain', 'alice', source='upload', group_id=first_group['group_id'])
            service.save_bytes(b'b', 'b.pdf', 'application/pdf', 'bob', source='vector_import')
            service.save_bytes(b'c', 'c.txt', 'text/plain', 'alice', source='vector_import', group_id=second_group['group_id'])

            counts = service.storage_stats('admin', True, source='upload')['filter_counts']

            self.assertEqual(counts['sources'], {'upload': 1, 'vector_import': 2})
            self.assertEqual(counts['types'], {'text': 1})
            self.assertEqual(counts['creators'], {'alice': 1})
            self.assertEqual(counts['groups'], {first_group['group_id']: 1, second_group['group_id']: 0})

    def test_content_addressed_storage_and_reference_counting(self):
        with tempfile.TemporaryDirectory() as directory:
            service = FileStorageService(MemoryDatabase(), directory)
            first = service.save_bytes(b"same", "a.txt", "text/plain", "tester")
            second = service.save_bytes(b"same", "b.txt", "text/plain", "tester")
            self.assertNotEqual(first["file_id"], second["file_id"])
            self.assertEqual(first["sha256"], second["sha256"])
            stats = service.storage_stats("tester")
            self.assertEqual(stats["physical_files"], 1)
            self.assertEqual(stats["physical_bytes"], 4)
            self.assertEqual(service.read_bytes(second["file_id"]), b"same")
            service.delete_file(first["file_id"], "tester")
            self.assertEqual(service.read_bytes(second["file_id"]), b"same")
            service.delete_file(second["file_id"], "tester")
            self.assertEqual(list(Path(directory).rglob("*")), [])

    def test_storage_is_outside_project_and_download_url_uses_file_id(self):
        with tempfile.TemporaryDirectory() as directory:
            service = FileStorageService(MemoryDatabase(), directory)
            item = service.save_bytes(b"data", "report.csv", "text/csv", "tester")
            self.assertRegex(item["file_id"], r"^[a-f0-9]{32}$")
            self.assertEqual(item["download_url"], f"/jxai/apijson/files/{item['file_id']}/download")
            self.assertTrue((Path(directory) / item["sha256"][:2] / item["sha256"][2:4] / item["sha256"]).is_file())

    def test_fresh_install_private_directory_is_allowed(self):
        root = Path(__file__).resolve().parents[2] / ".myai-state" / "files"
        self.assertEqual(FileStorageService(MemoryDatabase(), root).root, root)

    def test_project_directory_is_rejected_as_storage_root(self):
        with self.assertRaises(FileStorageError):
            FileStorageService(MemoryDatabase(), Path(__file__).resolve().parents[2] / "file-storage-test")

    def test_docker_volume_paths_inside_app_root_are_allowed(self):
        project_root = Path(__file__).resolve().parents[2]
        for storage_root in (project_root / "data" / "jxai-files", project_root / "jxai-files"):
            with self.subTest(storage_root=storage_root):
                FileStorageService(MemoryDatabase(), storage_root)

    def test_groups_and_remarks_roundtrip_with_filtered_stats(self):
        database = MemoryDatabase()
        with tempfile.TemporaryDirectory() as directory:
            service = FileStorageService(database, directory)
            group = service.create_group("资料", "tester")
            item = service.save_bytes(b"grouped", "notes.txt", "text/plain", "tester", remark="初始备注", group_id=group["group_id"])
            listed = service.list_files("tester", group_id=group["group_id"])
            self.assertEqual(listed["files"][0]["groups"][0]["name"], "资料")
            self.assertEqual(service.storage_stats("tester", group_id=group["group_id"])["group_count"], 1)
            self.assertEqual(service.update_remark(item["file_id"], "更新备注", "tester"), "更新备注")
            self.assertEqual(service.update_remark(item["file_id"], "更新备注", "tester"), "更新备注")
            self.assertEqual(service.get_file(item["file_id"])["remark"], "更新备注")
            service.delete_file(item["file_id"], "tester")
            self.assertEqual(database.members, [])

    def test_common_download_roundtrip_and_filter(self):
        database = MemoryDatabase()
        with tempfile.TemporaryDirectory() as directory:
            service = FileStorageService(database, directory)
            first = service.save_bytes(b"first", "first.txt", "text/plain", "tester")
            second = service.save_bytes(b"second", "second.txt", "text/plain", "tester")
            self.assertFalse(service.get_file(first["file_id"])["common_download"])
            self.assertTrue(service.update_common_download(first["file_id"], True, "tester"))
            listed = service.list_files("tester", common_download=True)
            self.assertEqual([item["file_id"] for item in listed["files"]], [first["file_id"]])
            self.assertTrue(service.get_file(first["file_id"])["common_download"])
            self.assertFalse(service.update_common_download(second["file_id"], False, "admin", True))
            with self.assertRaises(PermissionError):
                service.update_common_download(first["file_id"], False, "other")
            self.assertFalse(service.update_common_download(first["file_id"], False, "tester"))
            self.assertTrue(service.update_common_download(second["file_id"], True, "admin", True))

    def test_empty_groups_are_included_in_unfiltered_group_count(self):
        database = MemoryDatabase()
        with tempfile.TemporaryDirectory() as directory:
            service = FileStorageService(database, directory)
            service.create_group("空分组", "tester")
            self.assertEqual(service.storage_stats("tester")["group_count"], 1)

    def test_vector_import_files_can_be_filtered_by_collection(self):
        database = MemoryDatabase()
        with tempfile.TemporaryDirectory() as directory:
            service = FileStorageService(database, directory)
            first = service.save_bytes(
                b"first", "first.txt", "text/plain", "tester", source="vector_import", collection_name="knowledge"
            )
            service.save_bytes(
                b"second", "second.txt", "text/plain", "tester", source="vector_import", collection_name="other"
            )
            listed = service.list_files(is_admin=True, source="vector_import", collection_name="knowledge")
            self.assertEqual([item["file_id"] for item in listed["files"]], [first["file_id"]])

    def test_file_type_classification_covers_common_media_and_documents(self):
        cases = {
            ("photo.HEIC", "application/octet-stream"): "image",
            ("report.pdf", "application/octet-stream"): "pdf",
            ("table.xlsx", "application/octet-stream"): "excel",
            ("document", "application/vnd.openxmlformats-officedocument.wordprocessingml.document"): "word",
            ("sheet", "application/vnd.ms-excel"): "excel",
            ("slides", "application/vnd.ms-powerpoint"): "presentation",
            ("script.py", "text/plain"): "code",
            ("notes.txt", "text/plain"): "text",
            ("backup.zip", "application/octet-stream"): "archive",
            ("movie.mp4", "video/mp4"): "video",
        }
        for (filename, media_type), expected in cases.items():
            self.assertEqual(FileStorageService.file_type_info(filename, media_type)[0], expected)
        with self.assertRaises(FileStorageError):
            FileStorageService._file_type_filter_clause("unknown")


class FileVisibilityServiceTest(unittest.TestCase):
    def test_scoped_chat_attachment_delete_preserves_other_sources_and_common_files(self):
        db = MemoryDatabase()
        with tempfile.TemporaryDirectory() as directory:
            service = FileStorageService(db, directory)
            ordinary = service.save_bytes(b'ordinary', 'ordinary.txt', 'text/plain', 'alice', source='upload')
            chat = service.save_bytes(b'chat', 'chat.txt', 'text/plain', 'alice', source='chat_upload')
            self.assertFalse(service.delete_file(ordinary['file_id'], 'alice', expected_source='chat_upload'))
            self.assertIsNotNone(service.get_file(ordinary['file_id']))
            service.update_common_download(chat['file_id'], True, 'admin', True)
            self.assertFalse(service.delete_file(chat['file_id'], 'admin', True, expected_source='chat_upload', preserve_common_download=True))
            self.assertIsNotNone(service.get_file(chat['file_id']))

    def test_shared_file_owner_can_unshare_but_cannot_delete(self):
        db = MemoryDatabase()
        with tempfile.TemporaryDirectory() as directory:
            service = FileStorageService(db, directory)
            item = service.save_bytes(b'public', 'public.txt', 'text/plain', 'alice')
            service.update_common_download(item['file_id'], True, 'admin', True)
            self.assertEqual(service.list_files('bob')['total'], 1)
            with self.assertRaises(PermissionError):
                service.delete_file(item['file_id'], 'alice')
            self.assertFalse(service.update_common_download(item['file_id'], False, 'alice'))
            self.assertTrue(service.delete_file(item['file_id'], 'admin', True))

    def test_search_and_statistics_all_use_the_visibility_predicate(self):
        db = MemoryDatabase()
        with tempfile.TemporaryDirectory() as directory:
            FileStorageService(db, directory).storage_stats('alice', query='needle')
        queries = [sql for sql, _ in db.queries if 'common_download' in sql and 'joined_after' in sql]
        self.assertGreaterEqual(len(queries), 4)
        for sql in queries:
            self.assertIn('common_download = 1 OR', sql)
            self.assertIn('message_id > joined_after', sql)


if __name__ == "__main__":
    unittest.main()
