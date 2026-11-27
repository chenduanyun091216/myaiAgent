import tempfile
import unittest
from unittest.mock import patch
from pathlib import Path
from zipfile import ZipFile

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, insert
from sqlalchemy.pool import StaticPool
from client.orm_client import ORMClient
from models.storage.database import BusinessDatabase
from agent.agent_studio import service as module
from views import agent_studio_view as view


@patch("models.manager.config.get_app_config", new=lambda: {})
class SystemWorkDemoTest(unittest.TestCase):
    def test_existing_workspace_receives_new_templates_once(self):
        with tempfile.TemporaryDirectory() as root, patch.object(module.config, "FILE_STORAGE_DIR", root):
            service = module.AgentStudioService(mysql_client=object())
            user = {"username": "existing"}
            folder = "动画HTML"
            template = f"{folder}/新增动画.html"
            same_name = f"{folder}/用户版本.html"
            content = b"<!doctype html>" + b" " * (2 * 1024 * 1024)
            store = service._workspace_store(0, user)
            store.save("", {
                "我的资料.txt": {"content": b"existing", "base_content": b"existing"},
                same_name: {"content": b"user", "base_content": b"user"},
            })
            previous = store.describe()["revision"]
            demo_root = Path(root) / "demo"
            (demo_root / folder).mkdir(parents=True)
            (demo_root / template).write_bytes(content)
            (demo_root / same_name).write_bytes(b"template")
            (demo_root / "后来加入.md").write_text("new", encoding="utf-8")

            with (
                patch.object(service, "init_tables"),
                patch.object(module, "__file__", str(demo_root.parent / "service.py")),
            ):
                state = service.workspace_state(0, user, known_revision=previous)
                self.assertEqual({file["path"] for file in state["files"]},
                                 {template, same_name, "我的资料.txt", "后来加入.md"})
                self.assertIn({"path": folder, "base_exists": True}, state["directories"])
                self.assertEqual(store.read_file(template)["content"], content)
                self.assertEqual(store.read_file(same_name)["content"], b"user")
                self.assertTrue(service.workspace_state(0, user, state["revision"])["unchanged"])

                edited = service.edit_workspace_tree(0, user, {
                    "revision": state["revision"], "action": "delete_file", "path": template,
                })
                self.assertNotIn(template, {file["path"] for file in edited["files"]})
                self.assertTrue(service.workspace_state(0, user, edited["revision"])["unchanged"])
                other = service.workspace_state(0, {"username": "new"})
                self.assertIn(template, {file["path"] for file in other["files"]})

    def test_isolated_workspaces_and_conversations(self):
        with tempfile.TemporaryDirectory() as root, patch.object(module.config, 'FILE_STORAGE_DIR', root):
            engine = create_engine('sqlite://', poolclass=StaticPool, connect_args={'check_same_thread': False})
            try:
                service = module.AgentStudioService(mysql_client=ORMClient(BusinessDatabase(engine)))
                service.init_tables()
                alice, bob = {'username': 'alice'}, {'username': 'bob', 'is_admin': True}
                legacy_store = module.WorkspaceDisk(Path(root) / "agent-workspaces", 0)
                legacy_store.save("", {"旧共享.txt": {"content": b"legacy", "base_content": b"legacy"}})
                with engine.begin() as connection:
                    connection.execute(insert(module.StudioConversation_table).values(
                        id="legacy", agent_id=0, created_by="__system_work_demo__", title="旧共享对话",
                    ))
                state = service.workspace_state(0, alice)
                self.assertTrue(state['files'])
                self.assertNotIn("旧共享.txt", [file["path"] for file in state["files"]])
                self.assertEqual(service.list_work_conversations(0, alice), [])
                with self.assertRaises(module.AgentStudioNotFound):
                    service.get_work_conversation(0, "legacy", alice)
                self.assertEqual(state['files'], service.workspace_state(0, bob)['files'])
                service.sync_workspace_files(0, alice, [
                    {"path": "资料/说明.txt", "expected": "", "content_base64": "aGVsbG8="},
                ], [{"path": "资料/空目录", "expected": False, "exists": True}])
                with self.assertRaises(module.AgentStudioNotFound):
                    service.get_workspace_file(0, "资料/说明.txt", bob, preview=True)
                with self.assertRaises(module.AgentStudioNotFound):
                    service.export_workspace_archive(0, bob, folder="资料")
                archive, filename = service.export_workspace_archive(0, alice, folder="资料")
                self.assertEqual(filename, "资料.zip")
                with archive, ZipFile(archive) as zipped:
                    self.assertEqual(set(zipped.namelist()), {"资料/", "资料/空目录/", "资料/说明.txt"})
                    self.assertEqual(zipped.read("资料/说明.txt"), b"hello")
                with self.assertRaises(module.AgentStudioNotFound):
                    service.export_workspace_archive(0, bob, folder="不存在")
                with self.assertRaises(ValueError):
                    service.export_workspace_archive(0, bob, folder="../outside")
                bob_state = service.workspace_state(0, bob)
                service.edit_workspace_tree(0, bob, {
                    "action": "create_directory", "path": "资料", "revision": bob_state["revision"],
                })
                service.sync_workspace_files(0, bob, [
                    {"path": "资料/说明.txt", "expected": "", "content_base64": "Ym9i"},
                ], server_upload=True, upload_directory="资料")
                other_worker = module.AgentStudioService(mysql_client=ORMClient(BusinessDatabase(engine)))
                self.assertEqual(other_worker.get_workspace_file(0, "资料/说明.txt", alice)["content"], "hello")
                self.assertEqual(other_worker.get_workspace_file(0, "资料/说明.txt", bob)["content"], "bob")
                conversation = service.create_work_conversation(0, alice)
                self.assertEqual(service.list_work_conversations(0, bob), [])
                for operation, args in (
                    (service.get_work_conversation, ()),
                    (service.rename_work_conversation, ("越权重命名",)),
                    (service.pin_work_conversation, (True,)),
                    (service.delete_work_conversation, ()),
                    (service.send_work_message, ("越权发送",)),
                ):
                    with self.assertRaises(module.AgentStudioNotFound):
                        operation(0, conversation['id'], *args, bob)
                def run_with_output(agent, history, files, **kwargs):
                    files["模型产物.txt"] = {"content": b"output", "base_content": None}
                    return {"answer": "示例回答"}

                with (
                    patch.object(module, 'run_work_agent', side_effect=run_with_output) as run,
                    patch("models.files.storage.FileStorageService") as storage_factory,
                ):
                    storage = storage_factory.return_value
                    storage.get_file.return_value = {
                        "source": "chat_upload", "created_by": "alice", "original_name": "参考.txt",
                    }
                    storage.file_ref.return_value = {"file_id": "example"}
                    storage.read_bytes.return_value = b"Reference text @not-a-workspace-file"
                    service.send_work_message(0, conversation['id'], '个人消息', alice, attachments=[{"file_id": "example"}])
                    message = run.call_args.args[1][-1]
                    self.assertEqual(message["content"], "个人消息")
                    self.assertIn("Reference text @not-a-workspace-file", message["attachment_context"])
                    from agent.agent_studio.work_context import fit_context
                    _, chat_message = fit_context("system", {}, [message])[0][1:]
                    self.assertIn("Reference text", chat_message["content"])
                    self.assertNotIn("Reference text", service.get_work_conversation(0, conversation['id'], alice)['messages'][0]['content'])
                    self.assertEqual(run.call_args.args[2]["资料/说明.txt"]["content"], b"hello")
                    storage.get_file.return_value["created_by"] = "bob"
                    with self.assertRaisesRegex(ValueError, "无权使用其他用户的文件"):
                        service.send_work_message(0, conversation['id'], '个人消息', alice, attachments=[{"file_id": "example"}])
                self.assertEqual(service.get_work_conversation(0, conversation['id'], alice)['messages'][1]['content'], '示例回答')
                self.assertEqual(service.list_work_conversations(0, bob), [])
                self.assertTrue(service.pin_work_conversation(0, conversation["id"], True, alice)["is_pinned"])
                renamed = service.rename_work_conversation(0, conversation["id"], "个人项目", alice)
                self.assertEqual(renamed["created_by"], "alice")
                self.assertEqual(service.list_work_conversations(0, alice)[0]["title"], "个人项目")
                self.assertEqual(service.get_workspace_file(0, "模型产物.txt", alice)["content"], "output")
                with self.assertRaises(module.AgentStudioNotFound):
                    service.get_workspace_file(0, "模型产物.txt", bob)
                app = FastAPI()
                app.include_router(view.agent_studio_router)
                prefix = "/jxai/apijson/manager/agent-studio/agents/0"
                with TestClient(app) as client, patch.object(view, "_service", return_value=other_worker):
                    for user, expected in ((alice, 200), (bob, 404)):
                        with patch.object(view, "_current_user", return_value=user):
                            preview = client.post(prefix + "/workspace/files/read", json={
                                "path": "模型产物.txt", "preview": True,
                            })
                            self.assertEqual(preview.status_code, expected)
                            history = client.post(prefix + f"/conversations/{conversation['id']}", json={})
                            self.assertEqual(history.status_code, expected)
                self.assertEqual(legacy_store.read_file("旧共享.txt")["content"], b"legacy")
                alice_revision = service.workspace_state(0, alice)['revision']
                with service._workspace_store(0, alice).locked():
                    self.assertTrue(service.wait_for_workspace_idle(0, bob, 0)['idle'])
                bob_file = service.get_workspace_file(0, "资料/说明.txt", bob)
                service.keep_workspace_file(0, bob_file["path"], bob_file["content_sha256"], bob)
                current_state = service.workspace_state(0, bob)
                service.close_workspace(0, bob, current_state['revision'])
                closed_state = service.workspace_state(0, bob)
                self.assertTrue(closed_state['closed'])
                self.assertEqual(service.workspace_state(0, alice)['revision'], alice_revision)
                self.assertFalse(service.workspace_state(0, alice)['closed'])
                self.assertEqual(closed_state['files'], current_state['files'])
                with self.assertRaises(module.AgentStudioPermissionError):
                    service.reset_workspace(0, bob, closed_state['revision'])
            finally:
                engine.dispose()
