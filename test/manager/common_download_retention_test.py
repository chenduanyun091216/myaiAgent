import asyncio
import tempfile
import unittest
from datetime import datetime, timedelta
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import bindparam, update

from test.storage.support import isolated_storage


class CommonDownloadRetentionTest(unittest.TestCase):
    def test_source_cleanup_preserves_common_download_and_manager_can_force_delete(self):
        from models.files.storage import FileStorageService

        with isolated_storage(), tempfile.TemporaryDirectory() as directory:
            storage = FileStorageService(root_dir=directory)
            item = storage.save_bytes(b'keep me', 'image.png', 'image/png', created_by='alice', source='microchat')
            storage.update_common_download(item['file_id'], True, 'admin', True)

            self.assertFalse(storage.delete_file(item['file_id'], is_admin=True))
            self.assertEqual(storage.read_bytes(item['file_id']), b'keep me')
            self.assertTrue(storage.delete_file(item['file_id'], is_admin=True, preserve_common_download=False))
            self.assertIsNone(storage.get_file(item['file_id']))

    def test_file_manager_delete_explicitly_overrides_source_retention(self):
        from views import file_view

        class Storage:
            deleted = None

            def get_file(self, _file_id, allow_missing=False):
                return {'file_id': 'f' * 32, 'common_download': True, 'source': 'microchat'}

            def delete_file(self, *args, **kwargs):
                self.deleted = (args, kwargs)
                return True

        storage = Storage()
        app = FastAPI()
        app.include_router(file_view.file_manager_router)
        with patch.object(file_view, '_current_user', return_value={'username': 'admin', 'is_admin': True}), \
                patch.object(file_view, '_service', return_value=storage):
            result = TestClient(app).delete(
                f'/jxai/apijson/manager/files/{"f" * 32}?confirm_common_download=true'
            )

        self.assertTrue(result.json()['success'])
        self.assertIs(storage.deleted[1].get('preserve_common_download'), False)

    def test_file_manager_rejects_stale_delete_without_common_download_confirmation(self):
        from views import file_view

        class Storage:
            def get_file(self, _file_id, allow_missing=False):
                return {'file_id': 'f' * 32, 'common_download': True, 'source': 'microchat'}

            def delete_file(self, *_args, **_kwargs):
                raise AssertionError('a stale file row must not delete a newly shared file')

        app = FastAPI()
        app.include_router(file_view.file_manager_router)
        with patch.object(file_view, '_current_user', return_value={'username': 'admin', 'is_admin': True}), \
                patch.object(file_view, '_service', return_value=Storage()):
            result = TestClient(app).delete(f'/jxai/apijson/manager/files/{"f" * 32}')

        self.assertEqual(result.status_code, 409)

    def test_public_common_download_does_not_apply_wichat_expiration(self):
        from views import file_view

        class Storage:
            mysql_client = object()

            def get_file(self, _file_id):
                return {'file_id': 'f' * 32, 'source': 'microchat', 'common_download': True,
                        'original_name': 'image.png', 'media_type': 'image/png'}

            def read_bytes(self, _file_id):
                return b'image-data'

        class Request:
            cookies = {}
            headers = {}

        with patch.object(file_view, 'approved_manager_user', return_value=None), \
                patch.object(file_view, 'has_valid_bda_req_spell', return_value=False), \
                patch.object(file_view, '_service', return_value=Storage()), \
                patch.object(file_view, '_is_expired_wichat_attachment', side_effect=AssertionError('common downloads do not expire')):
            result = asyncio.run(file_view.download_file(Request(), 'f' * 32))

        self.assertEqual(result.body, b'image-data')

    def test_wichat_retention_skips_common_download_until_it_is_unshared(self):
        from models.files.entities import StoredFile
        from models.files.storage import FileStorageService
        from models.wichat.service import WiChatService

        with isolated_storage(), tempfile.TemporaryDirectory() as directory:
            storage = FileStorageService(root_dir=directory)
            item = storage.save_bytes(b'image', 'image.png', 'image/png', created_by='alice', source='microchat')
            storage.mysql_client.execute_update(update(StoredFile.__table__).values(
                common_download=bindparam('p0'), created_at=bindparam('p1'),
            ).where(StoredFile.__table__.c.file_id == bindparam('p2')),
                (1, datetime.now() - timedelta(days=120), item['file_id']))
            chat = WiChatService(storage.mysql_client)

            self.assertEqual(chat.expired_attachments(), [])
            storage.update_common_download(item['file_id'], False, 'admin', True)
            self.assertEqual([row['file_id'] for row in chat.expired_attachments()], [item['file_id']])

    def test_knowledge_source_delete_keeps_common_download_attachment(self):
        from client.orm_client import ORMClient
        from models.files.storage import FileStorageService
        from models.knowledge_base.service import KnowledgeBaseService

        class Chroma:
            def get_documents_by_metadata(self, _metadata):
                return {'ids': []}

            def delete_documents_by_ids(self, _ids):
                return None

        with isolated_storage() as (database, _redis), tempfile.TemporaryDirectory() as directory:
            storage = FileStorageService(ORMClient(database), root_dir=directory)
            service = KnowledgeBaseService(database, storage, lambda _collection: Chroma())
            with patch('models.knowledge_base.service.wake_worker'):
                item = service.create_entry('alice', '知识', '正文', [('notes.txt', 'text/plain', b'keep')], 'other')
            storage.update_common_download(item['file_id'], True, 'admin', True)

            service.remove('alice', item['id'])

            self.assertIsNotNone(storage.get_file(item['file_id']))
            self.assertEqual(storage.read_bytes(item['file_id']), b'keep')

    def test_workflow_cleanup_keeps_common_download_artifact(self):
        from models.files.storage import FileStorageService

        with isolated_storage(), tempfile.TemporaryDirectory() as directory:
            storage = FileStorageService(root_dir=directory)
            item = storage.save_bytes(b'keep', 'report.txt', 'text/plain', created_by='alice',
                                      source='workflow_output', workflow_id=42)
            storage.update_common_download(item['file_id'], True, 'admin', True)

            self.assertEqual(storage.delete_by_workflow(42), 0)
            self.assertEqual(storage.read_bytes(item['file_id']), b'keep')

    def test_vector_collection_cleanup_skips_common_download_sources(self):
        from views import chromadb_view

        class Storage:
            def __init__(self):
                self.deleted = []

            def list_files(self, **_kwargs):
                return {'files': [
                    {'file_id': 'common', 'original_name': 'image.png', 'sha256': 'a', 'common_download': True},
                    {'file_id': 'ordinary', 'original_name': 'notes.txt', 'sha256': 'b', 'common_download': False},
                ]}

            def delete_file(self, file_id, is_admin=False, preserve_common_download=False):
                self.deleted.append((file_id, is_admin, preserve_common_download))
                return True

        storage = Storage()
        with patch.object(chromadb_view, 'FileStorageService', return_value=storage):
            chromadb_view._delete_import_source_files('docs')

        self.assertEqual(storage.deleted, [('ordinary', True, True)])

    def test_explicit_vector_source_delete_keeps_common_download_file(self):
        self.enterContext(isolated_storage())
        from views import chromadb_view

        class Request:
            cookies = {}

            async def json(self):
                return {'file_id': 'f' * 32, 'collection_name': 'docs', 'sync_documents': True}

        class Storage:
            def get_file(self, _file_id, allow_missing=False):
                if allow_missing:
                    return {'common_download': True}
                return {'file_id': 'f' * 32, 'source': 'vector_import', 'collection_name': 'docs',
                        'original_name': 'image.png', 'sha256': 'a', 'common_download': True}

            def delete_file(self, *_args, **_kwargs):
                return False

        class Chroma:
            def get_documents_by_metadata(self, _metadata):
                return {'ids': ['doc-1']}

            def delete_documents_by_ids(self, _ids):
                return None

        storage = Storage()
        with patch.object(chromadb_view, '_resolve_collection_name', return_value='docs'), \
                patch.object(chromadb_view, '_collection_write_check', return_value=None), \
                patch.object(chromadb_view, '_manager_user', return_value={'username': 'admin', 'is_admin': True}), \
                patch.object(chromadb_view, 'FileStorageService', return_value=storage), \
                patch.object(chromadb_view, 'get_chroma_db', return_value=Chroma()):
            result = asyncio.run(chromadb_view.delete_import_file(Request()))

        self.assertTrue(result['success'])
        self.assertFalse(result['file_deleted'])
        self.assertTrue(result['file_preserved'])
        self.assertEqual(result['documents_deleted'], 1)


if __name__ == '__main__':
    unittest.main()
