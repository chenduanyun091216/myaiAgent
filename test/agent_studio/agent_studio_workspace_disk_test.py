"""Isolated filesystem regressions; never touch application workspaces."""
import tempfile
import unittest
import multiprocessing
import threading
import time
from pathlib import Path
from unittest.mock import patch

from agent.agent_studio.workspace import sha256
from agent.agent_studio.workspace_disk import WorkspaceDisk


def locked_worker(root, queue):
    try:
        WorkspaceDisk(root, 1).sync([])
        queue.put("acquired")
    except ValueError:
        queue.put("busy")


class WorkspaceDiskTest(unittest.TestCase):
    def test_preview_read_is_bounded_and_never_reads_baseline(self):
        with tempfile.TemporaryDirectory() as root:
            store = WorkspaceDisk(root, 1)
            store.sync([{"path": "large.txt", "content": b'a' * 300000, "expected": ""}])
            revision, files = store.read()
            files['large.txt']['content'] = b'b' * 400000
            store.save(revision, files)
            with patch.object(Path, 'read_bytes', side_effect=AssertionError('preview must not read full content or baseline')):
                row = store.read_file('large.txt', max_bytes=256 * 1024 + 1)
            self.assertEqual(len(row['content']), 256 * 1024 + 1)
            self.assertEqual(row['size_bytes'], 400000)
            self.assertNotIn('base_content', row)
            self.assertEqual(store.read_file('large.txt')['content'], b'b' * 400000)

    def test_incremental_files_conflict_ack_and_close(self):
        with tempfile.TemporaryDirectory() as root:
            store = WorkspaceDisk(root, 1)
            store.sync([{"path": "src/a.txt", "content": b"local", "expected": ""}])
            revision, files = store.read()
            self.assertEqual(files["src/a.txt"]["base_content"], b"local")
            files["src/a.txt"]["content"] = b"model"
            store.save(revision, files)
            with self.assertRaisesRegex(ValueError, "冲突"):
                store.sync([{"path": "src/a.txt", "content": b"editor", "expected": sha256(b"local")}])
            with self.assertRaisesRegex(ValueError, "未同步"):
                store.close(store.read()[0])
            store.ack("src/a.txt", sha256(b"model"))
            revision, files = WorkspaceDisk(root, 1).read()
            self.assertEqual(files["src/a.txt"]["base_content"], b"model")
            self.assertTrue(any(Path(root).glob("1/generations/*/files/src/a.txt")))
            with self.assertRaisesRegex(ValueError, "版本"):
                store.close("stale")
            store.close(revision)
            closed_revision, closed_files = store.read()
            self.assertEqual(closed_files["src/a.txt"]["content"], b"model")
            self.assertTrue(store.describe()["closed"])
            self.assertNotEqual(closed_revision, revision)

    def test_reset_physically_removes_contents_and_keeps_closed_marker(self):
        with tempfile.TemporaryDirectory() as root:
            store = WorkspaceDisk(root, 1)
            store.sync([{"path": "src/a.txt", "content": b"saved", "expected": ""}])
            store.sync([], [{"path": "empty", "expected": False, "exists": True}])
            revision = store.describe()["revision"]
            store.reset(revision)
            self.assertEqual(store.read()[1], {})
            state = store.describe()
            self.assertTrue(state["closed"])
            self.assertEqual(state["directories"], [])
            self.assertFalse((store.directory / "objects").exists())
            self.assertFalse((store.directory / "generations").exists())

    def test_idle_purge_uses_manifest_access_time_and_preserves_marker(self):
        with tempfile.TemporaryDirectory() as root:
            store = WorkspaceDisk(root, 1)
            store.sync([{"path": "a.txt", "content": b"old", "expected": ""}])
            state_path = store.directory / "state.json"
            old_timestamp = time.time() - 8 * 24 * 60 * 60
            import os
            os.utime(state_path, (old_timestamp, old_timestamp))
            cutoff = time.time() - 7 * 24 * 60 * 60
            self.assertTrue(store.purge_if_idle(cutoff))
            self.assertEqual(store.read()[1], {})
            self.assertTrue(store.describe()["closed"])
            self.assertFalse((store.directory / "objects").exists())

            store.sync([{"path": "a.txt", "content": b"new", "expected": ""}])
            os.utime(state_path, (old_timestamp, old_timestamp))
            store.touch()
            self.assertFalse(store.purge_if_idle(cutoff))
            self.assertEqual(store.read()[1]["a.txt"]["content"], b"new")

    def test_delete_cas_paths_and_isolation(self):
        with tempfile.TemporaryDirectory() as root:
            store = WorkspaceDisk(root, 1)
            store.sync([{"path": "a.txt", "content": b"a", "expected": ""}])
            stale, files = store.read()
            store.sync([{"path": "a.txt", "content": None, "expected": sha256(b"a")}])
            self.assertEqual(store.read()[1], {})
            with self.assertRaisesRegex(ValueError, "版本"):
                store.save(stale, files)
            with self.assertRaises(ValueError):
                store.sync([{"path": "../escape", "content": b"x", "expected": ""}])
            self.assertEqual(WorkspaceDisk(root, 2).read()[1], {})

    def test_atomic_failure_and_process_lock(self):
        with tempfile.TemporaryDirectory() as root:
            store = WorkspaceDisk(root, 1)
            store.sync([{"path": "a.txt", "content": b"original", "expected": ""}])
            revision, files = store.read()
            files["a.txt"]["content"] = b"replacement"
            import os
            replace = os.replace
            def fail_manifest(source, target):
                if Path(target).name == "state.json":
                    raise OSError("disk unavailable")
                return replace(source, target)
            with patch("agent.agent_studio.workspace_disk.os.replace", side_effect=fail_manifest):
                with self.assertRaises(OSError):
                    store.save(revision, files)
            self.assertEqual(store.read_file("a.txt")["content"], b"original")
            queue = multiprocessing.Queue()
            with store.locked():
                worker = multiprocessing.Process(target=locked_worker, args=(root, queue))
                worker.start()
                try:
                    self.assertEqual(queue.get(timeout=10), "busy")
                finally:
                    worker.join(10)
                    if worker.is_alive():
                        worker.terminate()
                        worker.join()
            self.assertEqual(store.read()[0], revision)

    def test_wait_until_idle_observes_workspace_lock_release(self):
        with tempfile.TemporaryDirectory() as root:
            store = WorkspaceDisk(root, 1)
            revision = store.sync([{"path": "a.txt", "content": b"a", "expected": ""}])
            result = {}
            finished = threading.Event()

            def wait_for_idle():
                result["revision"] = WorkspaceDisk(root, 1).wait_until_idle(2)
                finished.set()

            with store.locked():
                worker = threading.Thread(target=wait_for_idle)
                worker.start()
                time.sleep(.15)
                self.assertFalse(finished.is_set())
            worker.join(3)

            self.assertFalse(worker.is_alive())
            self.assertTrue(finished.is_set())
            self.assertEqual(result["revision"], revision)

    def test_path_collisions_never_modify_existing_objects(self):
        with tempfile.TemporaryDirectory() as root:
            store = WorkspaceDisk(root, 1)
            store.sync([{"path": "a.txt", "content": b"safe", "expected": ""}])
            for path in ("A.txt", "a.txt/child", "CON.txt", "trailing."):
                with self.assertRaises(ValueError):
                    store.sync([{"path": path, "content": b"collision", "expected": ""}])
                self.assertEqual(store.read_file("a.txt")["content"], b"safe")
            store.close(store.read()[0])
            self.assertTrue(store.describe()["closed"])


if __name__ == "__main__":
    unittest.main()
