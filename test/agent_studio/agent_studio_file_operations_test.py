import unittest
import tempfile
from pathlib import Path

from agent.agent_studio.workspace import WorkspaceFiles
from agent.agent_studio.workspace_operations import run_workspace_operation
from agent.agent_studio.workspace_disk import WorkspaceDisk
from agent.agent_studio.workspace import sha256


class WorkspaceOperationsTest(unittest.TestCase):
    def test_create_folder_and_move_all_text_files_without_copying(self):
        files = WorkspaceFiles({path: {"content": data} for path, data in {
            "a.txt": b"a", "b.txt": b"b", "report.pdf": b"binary",
        }.items()})
        run_workspace_operation("create_directory", {"path": "texts/empty"}, files)
        run_workspace_operation("move_files", {"paths": ["a.txt", "b.txt"], "directory": "texts"}, files)
        self.assertEqual(set(files), {"texts/a.txt", "texts/b.txt", "report.pdf"})
        self.assertEqual(files["texts/a.txt"]["content"], b"a")
        self.assertIn("texts/empty", files.directories)
        run_workspace_operation("rename_directory", {"path": "texts", "new_name": "archive"}, files)
        self.assertIn("archive/a.txt", files)
        self.assertIn("archive/empty", files.directories)

    def test_conflicting_batch_is_atomic_and_paths_cannot_escape(self):
        files = WorkspaceFiles({"a.txt": {"content": b"a"}, "folder/a.txt": {"content": b"b"}})
        original = dict(files)
        with self.assertRaises(ValueError):
            run_workspace_operation("move_files", {"paths": ["a.txt"], "directory": "folder"}, files)
        self.assertEqual(files, original)
        for path in ("../outside", "/absolute", ".git", "data/.env", "file.txt/child"):
            target = WorkspaceFiles({"file.txt": {"content": b"x"}})
            with self.assertRaises(ValueError):
                run_workspace_operation("create_directory", {"path": path}, target)

    def test_delete_directory_requires_recursive_and_preserves_other_files(self):
        files = WorkspaceFiles({"data/a.txt": {"content": b"a"}, "keep.txt": {"content": b"keep"}})
        with self.assertRaises(ValueError):
            run_workspace_operation("delete_directory", {"path": "data"}, files)
        run_workspace_operation("delete_directory", {"path": "data", "recursive": True}, files)
        self.assertEqual(set(files), {"keep.txt"})
        self.assertNotIn("data", files.directories)

    def test_copy_rename_replace_and_delete_file(self):
        files = WorkspaceFiles({"a.txt": {"content": b"hello hello"}, "a.pdf": {"content": b"binary"}})
        with self.assertRaises(ValueError):
            run_workspace_operation("replace_text", {"path": "a.txt", "old_text": "hello", "new_text": "hi"}, files)
        run_workspace_operation("replace_text", {"path": "a.txt", "old_text": "hello", "new_text": "hi", "expected_count": 2}, files)
        self.assertEqual(files["a.txt"]["content"], b"hi hi")
        run_workspace_operation("copy_file", {"path": "a.pdf", "destination": "copies/copy.pdf"}, files)
        with self.assertRaises(ValueError):
            run_workspace_operation("rename_file", {"path": "a.pdf", "new_name": "fake.docx"}, files)
        run_workspace_operation("rename_file", {"path": "copies/copy.pdf", "new_name": "renamed.pdf"}, files)
        self.assertEqual(files["copies/renamed.pdf"]["content"], b"binary")
        run_workspace_operation("delete_file", {"path": "a.txt"}, files)
        self.assertNotIn("a.txt", files)

    def test_empty_directories_and_move_deletions_survive_restart(self):
        with tempfile.TemporaryDirectory() as root:
            store = WorkspaceDisk(root, 1)
            store.sync([{"path": "a.txt", "content": b"original", "expected": ""}])
            revision, files = store.read()
            run_workspace_operation("create_directory", {"path": "empty/nested"}, files)
            run_workspace_operation("move_file", {"path": "a.txt", "destination": "archive/a.txt"}, files)
            store.save(revision, files)
            state = WorkspaceDisk(root, 1).describe()
            self.assertEqual(state["deleted_files"], {"a.txt": sha256(b"original")})
            self.assertIn("empty/nested", state["directories"])
            self.assertTrue((Path(root) / "1/generations" / state["revision"] / "files/empty/nested").is_dir())
            with self.assertRaises(ValueError):
                store.close(state["revision"])
            store.sync([
                {"path": "archive/a.txt", "expected": sha256(b"original"), "ack": True},
                {"path": "a.txt", "expected": sha256(b"original"), "ack_deleted": True},
            ], [{"path": path, "expected": True, "exists": True} for path in state["directories"]])
            self.assertEqual(store.describe()["deleted_files"], {})
            revision, files = store.read()
            run_workspace_operation("delete_directory", {"path": "archive", "recursive": True}, files)
            store.save(revision, files)
            self.assertIn("archive", store.describe()["deleted_directories"])
            store.sync([{"path": "archive/a.txt", "expected": sha256(b"original"), "ack_deleted": True}],
                       [{"path": "archive", "expected": False, "exists": False}])
            self.assertEqual(store.describe()["deleted_directories"], [])
            store.close(store.describe()["revision"])

    def test_local_empty_directory_deletion_needs_no_remote_tombstone(self):
        with tempfile.TemporaryDirectory() as root:
            store = WorkspaceDisk(root, 1)
            store.sync([], [{"path": "empty", "expected": False, "exists": True}])
            store.sync([], [{"path": "empty", "expected": True, "exists": False}])
            self.assertEqual(store.describe()["directories"], [])
            self.assertEqual(store.describe()["deleted_directories"], [])

    def test_old_client_cannot_silently_reupload_a_deleted_file(self):
        with tempfile.TemporaryDirectory() as root:
            store = WorkspaceDisk(root, 1)
            store.sync([{"path": "a.txt", "content": b"original", "expected": ""}])
            revision, files = store.read()
            run_workspace_operation("delete_file", {"path": "a.txt"}, files)
            store.save(revision, files)
            with self.assertRaises(ValueError):
                store.sync([{"path": "a.txt", "content": b"original", "expected": ""}])
            store.sync([{"path": "a.txt", "content": b"restored", "expected": sha256(b"original"), "restore_deleted": True}])
            self.assertEqual(store.read_file("a.txt")["content"], b"restored")
            self.assertEqual(store.describe()["deleted_files"], {})

    def test_chat_actions_are_atomic_and_move_without_reading_contents(self):
        from agent.agent_studio.work_runtime import _apply_chat_changes
        files = WorkspaceFiles({"a.txt": {"content": b"do not regenerate"}})
        _apply_chat_changes([{"action": "create_directory", "path": "texts"},
                             {"action": "move_files", "paths": ["a.txt"], "directory": "texts"}], files, set())
        self.assertEqual(files["texts/a.txt"]["content"], b"do not regenerate")
        with self.assertRaises(ValueError):
            _apply_chat_changes([{"action": "create_directory", "path": "should-not-exist"},
                                 {"action": "move_file", "path": "missing", "destination": "other"}], files, set())
        self.assertNotIn("should-not-exist", files.directories)

    def test_rename_cycle_keeps_original_local_baselines(self):
        with tempfile.TemporaryDirectory() as root:
            store = WorkspaceDisk(root, 1)
            store.sync([{"path": name, "expected": "", "content": value} for name, value in (("a.txt", b"a"), ("b.txt", b"b"))])
            revision, files = store.read()
            for source, destination in (("a.txt", "temporary.txt"), ("b.txt", "a.txt"), ("temporary.txt", "b.txt")):
                run_workspace_operation("move_file", {"path": source, "destination": destination}, files)
            store.save(revision, files)
            state = store.describe()
            self.assertEqual(state["files"]["a.txt"]["base_sha256"], sha256(b"a"))
            self.assertEqual(state["files"]["a.txt"]["content_sha256"], sha256(b"b"))

    def test_native_agent_executes_directory_and_batch_move_tools(self):
        from unittest.mock import patch
        from langchain_core.messages import AIMessage
        from test.agent_studio.agent_studio_work_recursion_test import WorkspaceModel
        from agent.agent_studio.work_runtime import run_work_agent
        operations = [
            ("create_directory", {"path": "texts/empty"}),
            ("move_files", {"paths": ["a.txt", "b.txt"], "directory": "texts"}),
            ("rename_directory", {"path": "texts", "new_name": "archive"}),
        ]
        responses = [AIMessage(content="", tool_calls=[{"name": name, "args": arguments, "id": str(index)}])
                     for index, (name, arguments) in enumerate(operations)] + [AIMessage(content="已移动并重命名")]
        files = WorkspaceFiles({"a.txt": {"content": b"a"}, "b.txt": {"content": b"b"}})
        with patch("agent.agent_studio.work_runtime.create_chat_model", return_value=WorkspaceModel(responses=responses)):
            result = run_work_agent({}, [{"role": "user", "content": "创建文件夹并移动 txt"}], files)
        self.assertEqual(set(files), {"archive/a.txt", "archive/b.txt"})
        self.assertIn("archive/empty", files.directories)
        self.assertEqual([item["tool"] for item in result["trace"]], [name for name, _ in operations])
        self.assertTrue(all(item["status"] == "completed" for item in result["trace"]))
