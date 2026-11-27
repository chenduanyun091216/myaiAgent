"""Real ORM + temporary disk workspace; model/network are mocked."""
import base64
import tempfile
import unittest
from datetime import datetime, timedelta
from io import BytesIO
from unittest.mock import patch
from zipfile import ZipFile

from sqlalchemy import create_engine, insert, select
from sqlalchemy.pool import StaticPool
from client.orm_client import ORMClient
from models.storage.database import BusinessDatabase
from agent.agent_studio import service as module
from agent.agent_studio.service import AgentStudioService, AgentStudioPermissionError
from agent.agent_studio.work_runtime import WorkAgentCancelled
from agent.agent_studio.workspace import sha256


class WorkspaceServiceTest(unittest.TestCase):
    def test_large_preview_skips_diff_and_preserves_full_edit_read(self):
        content = b'line\n' * 50000
        self.service.sync_workspace_files(self.id, self.user, [self.change('large.txt', content)])
        with patch.object(module, 'unified_file_diff', side_effect=AssertionError('preview must not diff')):
            result = self.service.get_workspace_file(self.id, 'large.txt', self.user, preview=True)
        self.assertTrue(result['truncated'])
        self.assertLessEqual(len(result['content'].splitlines()), 2000)
        self.assertEqual(result['size_bytes'], len(content))
        self.assertNotIn('diff', result)
        self.assertNotIn('content_base64', result)
        self.assertEqual(self.service.get_workspace_file(self.id, 'large.txt', self.user)['content'], content.decode())

    def test_office_preview_returns_bounded_text_without_binary_payload(self):
        from io import BytesIO
        from openpyxl import Workbook
        workbook = Workbook()
        for _ in range(501):
            workbook.active.append(['content'])
        data = BytesIO()
        workbook.save(data)
        self.service.sync_workspace_files(self.id, self.user, [self.change('large.xlsx', data.getvalue())])
        result = self.service.get_workspace_file(self.id, 'large.xlsx', self.user, preview=True)
        self.assertTrue(result['truncated'])
        self.assertIn('content', result['preview_text'])
        self.assertNotIn('content_base64', result)
        self.assertNotIn('diff', result)

    def test_html_preview_keeps_complete_document_within_its_byte_limit(self):
        limit = module.MAX_WORKSPACE_HTML_PREVIEW_BYTES
        start = b"<!doctype html><script>"
        end = b"</script>"
        html = start + b" " * (limit - len(start) - len(end)) + end
        store = self.service._workspace_store(self.id, self.user)
        store.save("", {
            path: {"content": content, "base_content": content}
            for path, content in {"whole.html": html, "large.htm": html + b" "}.items()
        })

        whole = self.service.get_workspace_file(self.id, "whole.html", self.user, preview=True)
        self.assertFalse(whole["truncated"])
        self.assertEqual(whole["content"].encode(), html)
        oversized = self.service.get_workspace_file(self.id, "large.htm", self.user, preview=True)
        self.assertTrue(oversized["truncated"])
        self.assertLessEqual(len(oversized["content"]), 200000)

    def setUp(self):
        self.enterContext(patch("models.manager.config.get_app_config", return_value={}))
        self.temp = tempfile.TemporaryDirectory()
        self.setting = patch.object(module.config, "FILE_STORAGE_DIR", self.temp.name)
        self.setting.start()
        self.engine = create_engine("sqlite://", poolclass=StaticPool, connect_args={"check_same_thread": False})
        self.client = ORMClient(BusinessDatabase(self.engine))
        self.service = AgentStudioService(mysql_client=self.client)
        self.user = {"username": "workspace-test"}
        self.agent = self.service.create_agent({"name": "test", "instructions": "test", "agent_type": "work", "project_name": "test"}, self.user)
        self.id = self.agent["id"]

    def tearDown(self):
        self.engine.dispose()
        self.setting.stop()
        self.temp.cleanup()

    def change(self, path, content, expected=""):
        return {"path": path, "expected": expected, "content_base64": base64.b64encode(content).decode()}

    def test_manual_upload_can_add_missing_files_without_overwriting_existing_paths(self):
        self.service.sync_workspace_files(self.id, self.user, [self.change("existing.txt", b"server")])
        state = self.service.sync_workspace_files(self.id, self.user, [self.change("nested/new.txt", b"local")])
        self.assertEqual(self.service.get_workspace_file(self.id, "existing.txt", self.user)["content"], "server")
        self.assertEqual(self.service.get_workspace_file(self.id, "nested/new.txt", self.user)["content"], "local")
        with self.assertRaises(ValueError):
            self.service.sync_workspace_files(self.id, self.user, [self.change("existing.txt", b"overwrite")])
        self.assertEqual(self.service.workspace_state(self.id, self.user)["revision"], state["revision"])

    def test_tree_edits_are_revision_checked_and_preserve_bound_sync(self):
        state = self.service.sync_workspace_files(
            self.id, self.user, [self.change("note.txt", b"data"), self.change("docs/sub/keep.txt", b"keep")],
        )
        move = {"action": "move_file", "path": "note.txt", "directory": "docs/sub", "revision": state["revision"]}
        moved = self.service.edit_workspace_tree(self.id, self.user, move)
        self.assertEqual(self.service.get_workspace_file(self.id, "docs/sub/note.txt", self.user)["content"], "data")
        self.assertEqual(moved["deleted_files"][0]["path"], "note.txt")
        self.assertEqual(next(item for item in moved["files"] if item["path"].endswith("/note.txt"))["base_sha256"], "")
        with self.assertRaisesRegex(ValueError, "工作区已变化"):
            self.service.edit_workspace_tree(self.id, self.user, move)
        with self.assertRaisesRegex(ValueError, "不存在"):
            self.service.sync_workspace_files(
                self.id, self.user, [self.change("missing/file.txt", b"new")],
                server_upload=True, upload_directory="missing",
            )
        deleted = self.service.edit_workspace_tree(self.id, self.user, {
            "action": "delete_directory", "path": "docs", "revision": moved["revision"],
        })
        self.assertEqual(deleted["files"], [])
        self.assertEqual(set(deleted["deleted_directories"]), {"docs", "docs/sub"})

    def test_tree_creation_saves_empty_items_without_overwriting(self):
        state = self.service.workspace_state(self.id, self.user)
        created = self.service.edit_workspace_tree(self.id, self.user, {
            "action": "create_directory", "path": "notes", "revision": state["revision"],
        })
        self.assertEqual(created["directories"], [{"path": "notes", "base_exists": False}])
        edit = {"action": "create_file", "path": "notes/todo.txt", "revision": created["revision"]}
        result = self.service.edit_workspace_tree(self.id, self.user, edit)
        self.assertEqual(self.service.get_workspace_file(self.id, "notes/todo.txt", self.user)["content"], "")
        self.assertEqual(result["files"][0]["base_sha256"], "")
        with self.assertRaisesRegex(ValueError, "同名"):
            self.service.edit_workspace_tree(self.id, self.user, {**edit, "revision": result["revision"]})
        with self.assertRaisesRegex(ValueError, "不存在"):
            self.service.edit_workspace_tree(self.id, self.user, {
                **edit, "revision": result["revision"], "path": "missing/todo.txt",
            })

    def test_shared_tree_move_and_delete_do_not_leave_local_tombstones(self):
        state = self.service.sync_workspace_files(
            0, self.user, [self.change("qa.txt", b"file"), self.change("docs/qa.txt", b"existing")],
        )
        move = {"action": "move_file", "path": "qa.txt", "directory": "docs", "revision": state["revision"]}
        with self.assertRaisesRegex(ValueError, "同名"):
            self.service.edit_workspace_tree(0, self.user, move)
        state = self.service.edit_workspace_tree(0, self.user, {
            "action": "delete_file", "path": "docs/qa.txt", "revision": state["revision"],
        })
        moved = self.service.edit_workspace_tree(0, self.user, {**move, "revision": state["revision"]})
        self.assertEqual(moved["deleted_files"], [])
        self.assertEqual(self.service.get_workspace_file(0, "docs/qa.txt", self.user)["content"], "file")

    def test_workspace_archive_contains_nested_files_and_empty_directories(self):
        self.service.sync_workspace_files(
            self.id, self.user,
            [self.change("src/main.py", b"print('ok')"), self.change("docs/report.pdf", b"%PDF-data")],
            directories=[{"path": "empty", "expected": False, "exists": True}],
        )
        archive, filename = self.service.export_workspace_archive(self.id, self.user)
        try:
            with ZipFile(archive) as zipped:
                self.assertEqual(set(zipped.namelist()), {"src/", "docs/", "empty/", "src/main.py", "docs/report.pdf"})
                self.assertEqual(zipped.read("src/main.py"), b"print('ok')")
                self.assertEqual(zipped.read("docs/report.pdf"), b"%PDF-data")
        finally:
            archive.close()
        self.assertEqual(filename, "test.zip")
        with self.assertRaises(AgentStudioPermissionError):
            self.service.export_workspace_archive(self.id, {"username": "someone-else"})

    def test_manual_server_upload_is_pending_local_writeback(self):
        state = self.service.sync_workspace_files(
            self.id, self.user, [self.change("new-folder/new.txt", b"uploaded")], server_upload=True,
        )
        self.assertEqual(state["files"][0]["status"], "new")
        self.assertFalse(state["files"][0]["base_sha256"])
        self.assertEqual(state["directories"], [{"path": "new-folder", "base_exists": False}])
        with self.assertRaisesRegex(ValueError, "只允许新增文件"):
            self.service.sync_workspace_files(
                self.id, self.user, [{"path": "new-folder/new.txt", "expected": "", "deleted": True}],
                server_upload=True,
            )

    def test_local_model_sync_close_and_reopen_without_blob_writes(self):
        service = self.service
        service.sync_workspace_files(self.id, self.user, [self.change("src/a.txt", b"local")])
        conversation = service.create_work_conversation(self.id, self.user)

        def model(agent, history, files, **kwargs):
            files["src/a.txt"]["content"] = b"model"
            files["reports/new.pdf"] = {"content": b"%PDF-test", "base_content": None}
            return {"answer": "done"}

        with patch.object(module, "run_work_agent", side_effect=model):
            service.send_work_message(self.id, conversation["id"], "edit", self.user)
        with self.assertRaises(ValueError):
            service.sync_workspace_files(self.id, self.user, [self.change("src/a.txt", b"conflict", sha256(b"local"))])
        state = service.workspace_state(self.id, self.user)
        with self.assertRaises(ValueError):
            service.close_workspace(self.id, self.user, state["revision"])
        changes = [{"path": f["path"], "expected": f["content_sha256"], "ack": True} for f in state["files"]]
        state = service.sync_workspace_files(self.id, self.user, changes)
        self.assertTrue(service.workspace_state(self.id, self.user, state["revision"])["unchanged"])
        self.assertEqual(service.get_workspace_file(self.id, "reports/new.pdf", self.user)["content_base64"], base64.b64encode(b"%PDF-test").decode())
        service.close_workspace(self.id, self.user, state["revision"])
        self.assertEqual([item["path"] for item in service.list_workspace_files(self.id, self.user)], ["reports/new.pdf", "src/a.txt"])
        closed_state = service.workspace_state(self.id, self.user)
        self.assertTrue(closed_state["closed"])
        service.sync_workspace_files(self.id, self.user, [self.change("src/a.txt", b"model", sha256(b"model"))])
        self.assertEqual(service.get_workspace_file(self.id, "src/a.txt", self.user)["content"], "model")
        self.assertEqual(self.client.execute_query(select(module.StudioWorkspaceFile_table)), [])
        self.assertEqual(len(service.get_work_conversation(self.id, conversation["id"], self.user)["messages"]), 2)

    def test_reset_workspace_clears_server_files_after_clean_revision(self):
        self.service.sync_workspace_files(self.id, self.user, [self.change("a.txt", b"saved")])
        self.client.execute_update(insert(module.StudioWorkspaceFile_table).values(
            agent_id=self.id, relative_path="legacy.txt", content=b"legacy", base_content=b"legacy",
            content_sha256=sha256(b"legacy"), base_sha256=sha256(b"legacy"),
        ), ())
        state = self.service.workspace_state(self.id, self.user)
        self.service.reset_workspace(self.id, self.user, state["revision"])
        after = self.service.workspace_state(self.id, self.user)
        self.assertTrue(after["closed"])
        self.assertEqual(after["files"], [])
        self.assertEqual(self.client.execute_query(select(module.StudioWorkspaceFile_table)), [])
        store = self.service._workspace_store(self.id)
        self.assertFalse((store.directory / "objects").exists())
        self.assertFalse((store.directory / "generations").exists())

    def test_startup_cleanup_clears_only_locally_bound_personal_workspaces(self):
        self.service.mark_local_project_binding(self.id, self.user)
        self.service.sync_workspace_files(self.id, self.user, [self.change("local.txt", b"local copy")])
        server_only = self.service.create_agent({
            "name": "server only", "instructions": "test", "agent_type": "work", "project_name": "server-only",
        }, self.user)
        self.service.sync_workspace_files(server_only["id"], self.user, [self.change("server.txt", b"server copy")])
        with self.assertRaises(AgentStudioPermissionError):
            self.service.mark_local_project_binding(self.id, {"username": "someone-else"})

        self.assertEqual(self.service.cleanup_local_bound_workspaces(), 1)

        local_state = self.service.workspace_state(self.id, self.user)
        self.assertTrue(local_state["closed"])
        self.assertEqual(local_state["files"], [])
        self.assertEqual(
            [item["path"] for item in self.service.list_workspace_files(server_only["id"], self.user)],
            ["server.txt"],
        )

    def test_expired_workspace_is_purged_and_recent_reads_extend_retention(self):
        import os
        import time

        self.service.sync_workspace_files(self.id, self.user, [self.change("a.txt", b"saved")])
        state_path = self.service._workspace_store(self.id).directory / "state.json"
        old_timestamp = time.time() - 8 * 24 * 60 * 60
        os.utime(state_path, (old_timestamp, old_timestamp))
        self.service.workspace_state(self.id, self.user)
        self.assertEqual(self.service.cleanup_expired_workspaces(datetime.now()), 0)
        self.assertEqual([item["path"] for item in self.service.list_workspace_files(self.id, self.user)], ["a.txt"])

        os.utime(state_path, (old_timestamp, old_timestamp))
        self.assertGreaterEqual(self.service.cleanup_expired_workspaces(datetime.now()), 1)
        after = self.service.workspace_state(self.id, self.user)
        self.assertTrue(after["closed"])
        self.assertEqual(after["files"], [])

    def test_expired_legacy_database_files_are_deleted_and_not_recovered(self):
        self.client.execute_update(insert(module.StudioWorkspaceFile_table).values(
            agent_id=self.id, relative_path="stale.txt", content=b"stale", base_content=b"stale",
            content_sha256=sha256(b"stale"), base_sha256=sha256(b"stale"),
            updated_at=datetime.now() - timedelta(days=8),
        ), ())
        self.assertGreaterEqual(self.service.cleanup_expired_workspaces(datetime.now()), 1)
        self.assertEqual(self.client.execute_query(select(module.StudioWorkspaceFile_table)), [])
        self.assertEqual(self.service.list_workspace_files(self.id, self.user), [])

    def test_cancelled_work_message_keeps_workspace_and_records_stop(self):
        before = self.service.workspace_state(self.id, self.user)
        conversation = self.service.create_work_conversation(self.id, self.user)
        with patch.object(module, "run_work_agent", side_effect=WorkAgentCancelled("已停止执行，本轮工作区修改未保存。", [])):
            with self.assertRaisesRegex(module.AgentStudioError, "已停止执行"):
                self.service.send_work_message(self.id, conversation["id"], "修改文件", self.user)

        after = self.service.workspace_state(self.id, self.user)
        self.assertEqual(after["revision"], before["revision"])
        messages = self.service.get_work_conversation(self.id, conversation["id"], self.user)["messages"]
        self.assertEqual([message["role"] for message in messages], ["user", "assistant"])
        self.assertIn("已停止执行", messages[-1]["content"])

    def test_legacy_recovery_authorization_and_invalid_batch_are_safe(self):
        self.client.execute_update(insert(module.StudioWorkspaceFile_table).values(
            agent_id=self.id, relative_path="old.txt", content=b"old", base_content=b"old",
            content_sha256=sha256(b"old"), base_sha256=sha256(b"old"),
        ), ())
        self.assertEqual(self.service.get_workspace_file(self.id, "old.txt", self.user)["content"], "old")
        with self.assertRaises(AgentStudioPermissionError):
            self.service.sync_workspace_files(self.id, {"username": "someone-else"}, [])
        with self.assertRaises(ValueError):
            self.service.sync_workspace_files(self.id, self.user, [self.change("new.txt", b"new"), self.change("../outside", b"bad")])
        self.assertEqual([f["path"] for f in self.service.list_workspace_files(self.id, self.user)], ["old.txt"])
        revision = self.service.workspace_state(self.id, self.user)["revision"]
        self.service.close_workspace(self.id, self.user, revision)
        self.assertEqual([item["path"] for item in self.service.list_workspace_files(self.id, self.user)], ["old.txt"])
        self.assertEqual(len(self.client.execute_query(select(module.StudioWorkspaceFile_table))), 1)

    def test_routes_sync_revision_and_close_with_real_service(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from views import agent_studio_view as view
        app = FastAPI()
        app.include_router(view.agent_studio_router)
        prefix = f"/jxai/apijson/manager/agent-studio/agents/{self.id}/workspace"
        with patch.object(view, "_current_user", return_value=self.user), patch.object(view, "_service", return_value=self.service):
            client = TestClient(app)
            binding = client.post(prefix + "/files/query", json={"local_project_bound": True})
            self.assertEqual(binding.status_code, 200)
            self.assertTrue(self.service.get_agent(self.id)["local_project_bound"])
            response = client.post(prefix + "/sync", json={"changes": [self.change("a.txt", b"local")]})
            self.assertEqual(response.status_code, 200)
            state = response.json()
            self.assertEqual(client.post(prefix + "/files/query", json={"revision": state["revision"]}).json()["unchanged"], True)
            self.assertEqual(client.post(prefix + "/close", json={"revision": "stale"}).status_code, 400)
            self.assertEqual(client.post(prefix + "/close", json={"revision": state["revision"]}).status_code, 200)
            closed = client.post(prefix + "/files/query", json={}).json()
            self.assertTrue(closed["closed"])
            self.assertEqual([item["path"] for item in closed["files"]], ["a.txt"])
            self.assertEqual(client.post(prefix + "/reset", json={"revision": closed["revision"]}).status_code, 200)
            self.assertEqual(client.post(prefix + "/files/query", json={}).json()["files"], [])
        with patch.object(view, "_current_user", return_value=None):
            for suffix in ("/sync", "/close", "/files/query"):
                self.assertEqual(TestClient(app).post(prefix + suffix, json={}).status_code, 401)

    def test_workspace_download_route_returns_authenticated_zip(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from views import agent_studio_view as view
        app = FastAPI()
        app.include_router(view.agent_studio_router)
        self.service.sync_workspace_files(self.id, self.user, [self.change("a.txt", b"archive")])
        path = f"/jxai/apijson/manager/agent-studio/agents/{self.id}/workspace/download"
        with patch.object(view, "_current_user", return_value=self.user), patch.object(view, "_service", return_value=self.service):
            response = TestClient(app).get(path)
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.headers["content-type"], "application/zip")
        self.assertIn("filename*=UTF-8''test.zip", response.headers["content-disposition"])
        with ZipFile(BytesIO(response.content)) as zipped:
            self.assertEqual(zipped.read("a.txt"), b"archive")
        with patch.object(view, "_current_user", return_value=None):
            self.assertEqual(TestClient(app).get(path).status_code, 401)

    def test_sync_and_close_keep_request_and_response_encryption(self):
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from views import agent_studio_view as view
        from utils.request_decryption import RequestDecryptionMiddleware
        from utils.response_encryption import ResponseEncryptionMiddleware
        from test.auth.request_encryption_test import encrypt_json, decrypt_response, KEY
        app = FastAPI()
        app.include_router(view.agent_studio_router)
        app.add_middleware(RequestDecryptionMiddleware, application=app)
        app.add_middleware(ResponseEncryptionMiddleware)
        prefix = f"/jxai/apijson/manager/agent-studio/agents/{self.id}/workspace"
        with patch.object(view, "_current_user", return_value=self.user), patch.object(view, "_service", return_value=self.service), \
                patch("utils.request_decryption.get_app_config", return_value={"cookie_aes_key": KEY}), \
                patch("utils.response_encryption.get_app_config", return_value={"cookie_aes_key": KEY}):
            client = TestClient(app)
            payload = {"changes": [self.change("a.txt", b"local")], "directories": [{"path": "empty", "expected": False, "exists": True}]}
            self.assertEqual(client.post(prefix + "/sync", json=payload).status_code, 400)
            headers = {"Content-Type": "application/json", "X-Request-Encrypted": "AES"}
            response = client.post(prefix + "/sync", content=encrypt_json(payload), headers=headers)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers.get("X-Data-Encrypted"), "AES")
            state = decrypt_response(response.json())
            self.assertEqual(state["files"][0]["path"], "a.txt")
            self.assertEqual(state["directories"], [{"path": "empty", "base_exists": True}])
            response = client.post(prefix + "/close", content=encrypt_json({"revision": state["revision"]}), headers=headers)
            self.assertEqual(response.status_code, 200)
            self.assertTrue(decrypt_response(response.json())["closed"])
            closed_state = self.service.workspace_state(self.id, self.user)
            response = client.post(prefix + "/reset", content=encrypt_json({"revision": closed_state["revision"]}), headers=headers)
            self.assertEqual(response.status_code, 200)
            self.assertTrue(decrypt_response(response.json())["closed"])

    def test_model_directory_operations_and_sync_acknowledgements(self):
        from langchain_core.messages import AIMessage
        from test.agent_studio.agent_studio_work_recursion_test import WorkspaceModel
        self.service.update_agent(self.id, {"name": "test", "instructions": "test", "runtime_engine": "agent"}, self.user)
        self.service.sync_workspace_files(self.id, self.user, [self.change("a.txt", b"original")])
        conversation = self.service.create_work_conversation(self.id, self.user)
        model = WorkspaceModel(responses=[
            AIMessage(content="", tool_calls=[{"name": "create_directory", "args": {"path": "archive/empty"}, "id": "mkdir"}]),
            AIMessage(content="", tool_calls=[{"name": "move_files", "args": {"paths": ["a.txt"], "directory": "archive"}, "id": "move"}]),
            AIMessage(content="moved"),
        ])
        progress = []
        with patch("agent.agent_studio.work_runtime.create_chat_model", return_value=model):
            self.service.send_work_message(self.id, conversation["id"], "move", self.user, on_progress=progress.append)
        saving = [event for event in progress if event["stage"] == "saving"]
        self.assertEqual([event["status"] for event in saving], ["running", "completed"])
        self.assertEqual(saving[-1]["created_files"], 1)
        self.assertEqual(saving[-1]["deleted_files"], 1)
        self.assertEqual(saving[-1]["created_directories"], 2)
        state = self.service.workspace_state(self.id, self.user)
        self.assertEqual([file["path"] for file in state["files"]], ["archive/a.txt"])
        self.assertEqual(state["deleted_files"], [{"path": "a.txt", "base_sha256": sha256(b"original")}])
        self.assertIn("archive/empty", [item["path"] for item in state["directories"]])
        state = self.service.sync_workspace_files(self.id, self.user, [
            {"path": "archive/a.txt", "expected": sha256(b"original"), "ack": True},
            {"path": "a.txt", "expected": sha256(b"original"), "ack_deleted": True},
        ], [{"path": item["path"], "expected": True, "exists": True} for item in state["directories"]])
        self.assertEqual(state["deleted_files"], [])
        self.service.close_workspace(self.id, self.user, state["revision"])

    def test_empty_directory_upload_and_invalid_directory_sync(self):
        self.service.upload_workspace_files(self.id, self.user, [], directories=["empty"])
        self.assertEqual(self.service.workspace_state(self.id, self.user)["directories"], [{"path": "empty", "base_exists": True}])
        for directories in ([{"path": "../escape", "expected": False, "exists": True}], [{"path": "x", "expected": "false", "exists": True}]):
            with self.assertRaises(ValueError):
                self.service.sync_workspace_files(self.id, self.user, [], directories)

    def test_agent_deletion_respects_workspace_lock_and_cleans_files(self):
        from pathlib import Path
        from agent.agent_studio.workspace_disk import WorkspaceDisk
        self.service.sync_workspace_files(self.id, self.user, [self.change("a.txt", b"local")])
        other_worker = WorkspaceDisk(Path(self.temp.name) / "agent-workspaces", self.id)
        with other_worker.locked():
            with self.assertRaises(ValueError):
                self.service.delete_agent(self.id, self.user)
        self.assertIsNotNone(self.service.get_agent(self.id))
        self.service.delete_agent(self.id, self.user)
        self.assertIsNone(self.service.get_agent(self.id))
        self.assertEqual(other_worker.read()[1], {})
        self.assertFalse((other_worker.directory / "objects").exists())
        self.assertFalse((other_worker.directory / "generations").exists())


if __name__ == "__main__":
    unittest.main()
