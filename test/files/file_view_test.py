from test.storage.statements import record_statement
import io
import json
import os
import unittest
import asyncio
from unittest.mock import patch
from tempfile import SpooledTemporaryFile

from PIL import Image
from starlette.datastructures import UploadFile
import httpx

from views import file_view
from test.auth.response_encryption_test import KEY, decrypt


class Request:
    cookies = {}
    url = httpx.URL('http://test/jxai/manager/files/example/preview')


class FileManagerDeletePermissionTest(unittest.TestCase):
    def test_missing_blob_can_be_deleted_with_notice_and_permissions(self):
        import tempfile
        from models.files.storage import FileStorageService
        from test.storage.orm_support import MemoryDatabase
        with tempfile.TemporaryDirectory() as directory:
            storage = FileStorageService(MemoryDatabase(), directory)
            item = storage.save_bytes(b'missing', 'missing.txt', 'text/plain', 'alice')
            storage.file_path(item['file_id']).unlink()
            with patch.object(file_view, '_service', return_value=storage), patch.object(file_view, '_current_user', return_value={'username': 'bob', 'is_admin': False}):
                self.assertEqual(asyncio.run(file_view.delete_file(Request(), item['file_id'])).status_code, 403)
            with patch.object(file_view, '_service', return_value=storage), patch.object(file_view, '_current_user', return_value={'username': 'alice', 'is_admin': False}):
                result = asyncio.run(file_view.delete_file(Request(), item['file_id']))
            self.assertTrue(result['success'])
            self.assertIn('文件内容已丢失', result['message'])
            self.assertIsNone(storage.get_file(item['file_id']))

    def test_non_admin_cannot_delete_non_user_uploaded_file_from_file_manager(self):
        class Storage:
            def get_file(self, _file_id, allow_missing=False):
                return {"source": "workflow_output", "created_by": "tester"}

            def delete_file(self, *_args, **_kwargs):
                raise AssertionError("non-user file must not be deleted")

        original_user = file_view._current_user
        original_service = file_view._service
        file_view._current_user = lambda _request: {"username": "tester", "is_admin": False}
        file_view._service = lambda: Storage()
        try:
            response = asyncio.run(file_view.delete_file(Request(), "a" * 32))
        finally:
            file_view._current_user = original_user
            file_view._service = original_service

        self.assertEqual(response.status_code, 403)
        self.assertIn("仅管理员可删除", json.loads(response.body)["error"])

    def test_admin_can_delete_non_user_uploaded_file_from_file_manager(self):
        class Storage:
            deleted = None

            def get_file(self, _file_id, allow_missing=False):
                return {"source": "workflow_output", "created_by": "tester"}

            def delete_file(self, file_id, username=None, is_admin=False, *, preserve_common_download=True):
                self.deleted = (file_id, username, is_admin)
                return True

        original_user = file_view._current_user
        original_service = file_view._service
        storage = Storage()
        file_view._current_user = lambda _request: {"username": "admin", "is_admin": True}
        file_view._service = lambda: storage
        try:
            response = asyncio.run(file_view.delete_file(Request(), "a" * 32))
        finally:
            file_view._current_user = original_user
            file_view._service = original_service

        self.assertEqual(response, {"success": True})
        self.assertEqual(storage.deleted, ("a" * 32, "admin", True))

    def test_file_manager_cleans_vector_source_before_deleting_file(self):
        from unittest.mock import Mock

        file_id = "a" * 32
        metadata = {"source": "vector_import", "collection_name": "manuals", "created_by": "alice"}
        storage = Mock()
        storage.get_file.return_value = metadata
        events = []
        storage.delete_file.side_effect = lambda *args, **kwargs: events.append("file") or True
        with patch.object(file_view, "_service", return_value=storage), \
                patch.object(file_view, "_current_user", return_value={"username": "admin", "is_admin": True}), \
                patch("models.vector.import_queue.file_has_active_import", return_value=False), \
                patch("models.vector.source_cleanup.delete_source_index",
                      side_effect=lambda *args: events.append("index")) as cleanup:
            result = asyncio.run(file_view.delete_file(Request(), file_id))
        self.assertEqual(result, {"success": True})
        self.assertEqual(events, ["index", "file"])
        self.assertEqual(cleanup.call_args.args[:3], (file_id, metadata, "manuals"))

    def test_file_manager_upload_rejects_file_over_effective_limit(self):
        class RequestWithForm:
            headers = {"content-type": "multipart/form-data; boundary=test"}

            def __init__(self, form):
                self._form = form

            def form(self):
                return self._form

        class Form:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *_args):
                return False

            def multi_items(self):
                return [("file", upload)]

        class LargeUpload(UploadFile):
            async def read(self, size=-1):
                self.read_size = size
                return b"x" * size

        upload = LargeUpload(SpooledTemporaryFile(), filename="large.bin")
        original_user = file_view._current_user
        original_limit = file_view.FILE_MANAGER_MAX_UPLOAD_BYTES
        original_config_limit = file_view.config.FILE_STORAGE_MAX_BYTES
        file_view._current_user = lambda _request: {"username": "tester", "is_admin": False}
        file_view.FILE_MANAGER_MAX_UPLOAD_BYTES = 3 * 1024 * 1024
        file_view.config.FILE_STORAGE_MAX_BYTES = 500 * 1024 * 1024
        try:
            response = asyncio.run(file_view.upload_file(RequestWithForm(Form())))
        finally:
            file_view._current_user = original_user
            file_view.FILE_MANAGER_MAX_UPLOAD_BYTES = original_limit
            file_view.config.FILE_STORAGE_MAX_BYTES = original_config_limit
            upload.file.close()

        self.assertEqual(upload.read_size, 3 * 1024 * 1024 + 1)
        self.assertEqual(response.status_code, 400)
        self.assertIn("3 MiB", json.loads(response.body)["error"])


class ImagePreviewTest(unittest.TestCase):
    def test_thumbnail_is_resized_and_full_preview_keeps_supported_format(self):
        source = io.BytesIO()
        Image.new("RGB", (1600, 1200), (20, 120, 100)).save(source, format="PNG")
        payload = source.getvalue()
        metadata = {"file_id": "preview", "original_name": "photo.png", "media_type": "image/png"}

        thumbnail, thumbnail_type = file_view._image_preview_payload(metadata, payload, "thumb")
        with Image.open(io.BytesIO(thumbnail)) as image:
            self.assertLessEqual(max(image.size), 640)
        self.assertEqual(thumbnail_type, "image/jpeg")

        full, full_type = file_view._image_preview_payload(metadata, payload, "full")
        self.assertEqual(full, payload)
        self.assertEqual(full_type, "image/png")

    def test_heic_preview_is_converted_to_browser_format(self):
        source = io.BytesIO()
        Image.new("RGB", (80, 60), (120, 30, 80)).save(source, format="PNG")
        preview, preview_type = file_view._image_preview_payload(
            {"file_id": "heic-preview", "original_name": "photo.heic", "media_type": "image/heic"},
            source.getvalue(),
            "full",
        )
        with Image.open(io.BytesIO(preview)) as image:
            self.assertEqual(image.format, "JPEG")
            self.assertEqual(image.size, (80, 60))
        self.assertEqual(preview_type, "image/jpeg")


class FileVisibilityTest(unittest.TestCase):
    def test_cookie_middleware_allows_public_file_url_to_reach_file_permission_check(self):
        import run

        class Storage:
            mysql_client = object()
            common_download = True
            def get_file(self, _file_id):
                return {"source": "upload", "created_by": "alice", "common_download": self.common_download, "original_name": "report.txt", "media_type": "text/plain"}
            def read_bytes(self, _file_id):
                return b"public file"

        storage = Storage()
        async def request_file():
            with (
                patch.dict(os.environ, {"_DB_INIT_DONE": "1"}),
                patch("run.preload_clients"),
                patch("run.has_valid_api_credential", return_value=False),
                patch("run.has_configured_proxy_route", return_value=False),
                patch("run.parse_manager_session", return_value=None),
                patch("utils.response_encryption.get_app_config", return_value={"cookie_aes_key": KEY}),
                patch("utils.cors_middleware.get_app_config", return_value={"cors_allowed_origins": []}),
                patch.object(file_view, "approved_manager_user", return_value=None),
                patch.object(file_view, "has_valid_bda_req_spell", return_value=False),
                patch.object(file_view, "_service", return_value=storage),
                patch.object(file_view, "_is_expired_wichat_attachment", return_value=False),
            ):
                app = run.create_app()
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                    response = await client.get("/jxai/apijson/files/" + "a" * 32 + "/download")
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.content, b"public file")
                    self.assertEqual(response.headers["cache-control"], "no-store")
                    storage.common_download = False
                    private = await client.get("/jxai/apijson/files/" + "a" * 32 + "/download")
                    self.assertEqual(private.status_code, 401)
                    invalid = await client.get("/jxai/apijson/files/not-a-file-id/download")
                    self.assertEqual(json.loads(decrypt(invalid.json()["data"]))["error_code"], "COOKIE_AUTH_REQUIRED")

        asyncio.run(request_file())

    def test_common_download_url_allows_anonymous_download_only_while_enabled(self):
        class Storage:
            mysql_client = object()
            common_download = True
            read = False

            def get_file(self, _file_id):
                return {"source": "upload", "created_by": "alice", "common_download": self.common_download, "original_name": "report.txt", "media_type": "text/plain"}

            def read_bytes(self, _file_id):
                self.read = True
                return b"public file"

        storage = Storage()
        with (
            patch.object(file_view, "approved_manager_user", return_value=None),
            patch.object(file_view, "has_valid_bda_req_spell", return_value=False),
            patch.object(file_view, "_service", return_value=storage),
            patch.object(file_view, "_is_expired_wichat_attachment", return_value=False),
        ):
            response = asyncio.run(file_view.download_file(Request(), "a" * 32))
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.body, b"public file")
            self.assertEqual(response.headers["cache-control"], "no-store")
            storage.common_download = False
            storage.read = False
            unauthorized = asyncio.run(file_view.download_file(Request(), "a" * 32))

        self.assertEqual(unauthorized.status_code, 401)
        self.assertFalse(storage.read)

    def test_unrelated_files_cannot_be_downloaded_or_previewed(self):
        class Storage:
            mysql_client = None
            def get_file(self, _id):
                return {"source": "upload", "created_by": "bob", "common_download": False}
            def read_bytes(self, _id):
                raise AssertionError("Private file bytes must not be read")
        with patch.object(file_view, "approved_manager_user", return_value={"username": "alice", "is_admin": False}), patch.object(file_view, "_service", return_value=Storage()), patch.object(file_view, "_is_expired_wichat_attachment", return_value=False):
            self.assertEqual(asyncio.run(file_view.download_file(Request(), 'a' * 32)).status_code, 403)
            self.assertEqual(asyncio.run(file_view.preview_file(Request(), 'a' * 32)).status_code, 403)

    def test_common_download_is_readable_but_not_deletable_even_by_owner(self):
        metadata = {"source": "upload", "created_by": "alice", "common_download": True}
        storage = type('Storage', (), {"get_file": lambda _self, _id, **_kwargs: metadata})()
        with patch.object(file_view, "_current_user", return_value={"username": "alice", "is_admin": False}), patch.object(file_view, "_service", return_value=storage):
            self.assertTrue(file_view._can_access_wichat_file(Request(), 'a' * 32, metadata))
            self.assertEqual(asyncio.run(file_view.delete_file(Request(), 'a' * 32)).status_code, 403)

    def test_wichat_participant_can_read_received_file(self):
        class DB:
            def execute_query(self, sql, params):
                sql, params = record_statement(sql, params)
                self.sql, self.params = sql, params
                return [{"allowed": 1}]
        db = DB()
        with patch.object(file_view, "_current_user", return_value={"username": "alice", "is_admin": False}):
            self.assertTrue(file_view._can_access_wichat_file(Request(), 'a' * 32, {"source": "microchat", "created_by": "bob"}, db))
        self.assertEqual(db.params, ('a' * 32, 'alice'))
        self.assertIn('joined_after', db.sql)


    def test_lists_statistics_and_groups_receive_real_role(self):
        class Storage:
            def __init__(self): self.calls = []
            def storage_stats(self, username, is_admin, **kwargs):
                self.calls.append((username, is_admin)); return {"files": [], "total": 0}
            def list_groups(self, username, is_admin):
                self.calls.append((username, is_admin)); return []
        for is_admin in [False, True]:
            storage = Storage()
            with patch.object(file_view, "_current_user", return_value={"username": "alice", "is_admin": is_admin}), patch.object(file_view, "_service", return_value=storage):
                asyncio.run(file_view.list_files(Request(), {}))
                asyncio.run(file_view.file_stats(Request(), {}))
                asyncio.run(file_view.list_file_groups(Request(), {}))
            self.assertEqual(storage.calls, [('alice', is_admin)] * 3)
