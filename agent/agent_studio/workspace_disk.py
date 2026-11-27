"""Disposable project snapshots shared by workers on the same filesystem."""
import json
import os
import shutil
import threading
import time
import uuid
from contextlib import contextmanager
from pathlib import Path

from agent.agent_studio.workspace import (
    MAX_PROJECT_BYTES, MAX_PROJECT_FILES, MAX_WORKSPACE_FILE_BYTES,
    sha256, validate_project_path,
    WorkspaceFiles, parent_directories, validate_workspace_layout,
)


class WorkspaceDisk:
    _BUSY_ERROR = "工作区正在执行或同步，请稍后重试"

    def __init__(self, root, agent_id):
        self.directory = Path(root).resolve() / str(int(agent_id))
        self._local = threading.local()

    @contextmanager
    def locked(self):
        if getattr(self._local, "depth", 0):
            self._local.depth += 1
            try:
                yield
            finally:
                self._local.depth -= 1
            return
        self.directory.mkdir(parents=True, exist_ok=True)
        with (self.directory / "workspace.lock").open("a+b") as lock:
            if os.name == "nt":
                import msvcrt
                lock.seek(0, 2)
                if not lock.tell():
                    lock.write(b"0")
                    lock.flush()
                lock.seek(0)
                acquire = lambda: msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
                release = lambda: (lock.seek(0), msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1))
            else:
                import fcntl
                acquire = lambda: fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                release = lambda: fcntl.flock(lock, fcntl.LOCK_UN)
            try:
                acquire()
            except OSError as exc:
                raise ValueError(self._BUSY_ERROR) from exc
            self._local.depth = 1
            try:
                yield
            finally:
                self._local.depth = 0
                release()

    def wait_until_idle(self, timeout=5):
        deadline = time.monotonic() + max(0, min(float(timeout), 30))
        while True:
            try:
                with self.locked():
                    return self._manifest().get("revision", "")
            except ValueError as exc:
                if str(exc) != self._BUSY_ERROR:
                    raise
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                return None
            time.sleep(min(.1, remaining))

    def _manifest(self):
        path = self.directory / "state.json"
        return json.loads(path.read_text("utf-8")) if path.exists() else {"revision": "", "files": {}}

    def exists(self):
        return (self.directory / "state.json").exists()

    def touch(self):
        with self.locked():
            state_path = self.directory / "state.json"
            if state_path.exists():
                os.utime(state_path, None)

    def describe(self):
        with self.locked():
            return self._manifest()

    def read(self):
        with self.locked():
            state = self._manifest()
            files = WorkspaceFiles(directories=state.get("directories", ()))
            files.base_directories = set(state.get("base_directories", ()))
            files.deleted_files = dict(state.get("deleted_files", {}))
            files.deleted_directories = set(state.get("deleted_directories", ()))
            for path, item in state["files"].items():
                validate_project_path(path)
                content = (self.directory / "objects" / item["content_sha256"]).read_bytes()
                baseline = item["base_sha256"]
                files[path] = {
                    "content": content, "content_sha256": item["content_sha256"],
                    "base_content": content if baseline == item["content_sha256"] else (self.directory / "objects" / baseline).read_bytes() if baseline else None,
                    "base_sha256": baseline,
                }
                files.directories.update(parent_directories(path))
                if "base_directories" not in state and baseline:
                    files.base_directories.update(parent_directories(path))
            return state["revision"], files

    def read_file(self, path, max_bytes=None, *, max_full_bytes=None):
        with self.locked():
            path = validate_project_path(path)
            item = self._manifest()["files"].get(path)
            if item is None:
                return None
            baseline = item["base_sha256"]
            content_path = self.directory / "objects" / item["content_sha256"]
            if max_bytes is not None:
                with content_path.open('rb') as stream:
                    size = content_path.stat().st_size
                    content = stream.read(size if max_full_bytes is not None and size <= max_full_bytes else max_bytes)
                return {**item, "content": content, "size_bytes": size}
            content = content_path.read_bytes()
            return {**item, "content": content, "base_content": content if baseline == item["content_sha256"] else (self.directory / "objects" / baseline).read_bytes() if baseline else None}

    def save(self, expected_revision, files, closed=False, *, demo_paths=None):
        with self.locked():
            previous = self._manifest()
            if previous["revision"] != expected_revision:
                raise ValueError("工作区版本已变化，请重新同步")
            if len(files) > MAX_PROJECT_FILES or sum(len(f["content"]) for f in files.values()) > MAX_PROJECT_BYTES:
                raise ValueError("项目超过 1000 个文件或 256 MiB 上限")
            directories = validate_workspace_layout(files, getattr(files, "directories", previous.get("directories", ())))
            revision = uuid.uuid4().hex
            generation = self.directory / "generations" / revision
            objects = self.directory / "objects"
            objects.mkdir(exist_ok=True)
            manifest = {"revision": revision, "files": {}, "closed": closed}
            if demo_paths is not None:
                manifest["demo_paths"] = sorted(demo_paths)
            elif "demo_paths" in previous:
                manifest["demo_paths"] = previous["demo_paths"]
            old_dirs = set(previous.get("directories", ()))
            for path in previous["files"]:
                old_dirs.update(parent_directories(path))
            deleted_files = dict(getattr(files, "deleted_files", previous.get("deleted_files", {})))
            for path in set(previous["files"]) - set(files):
                if path in getattr(files, "synced_deletions", ()):
                    continue
                old = previous["files"][path]
                deleted_files[path] = old["base_sha256"] or old["content_sha256"]
            deleted_files = {path: digest for path, digest in deleted_files.items() if path not in files}
            deleted_dirs = (set(getattr(files, "deleted_directories", previous.get("deleted_directories", ()))) | (old_dirs - directories)) - directories - set(getattr(files, "synced_directory_deletions", ()))
            manifest.update({"directories": sorted(directories),
                             "base_directories": sorted(set(getattr(files, "base_directories", previous.get("base_directories", ()))) & directories),
                             "deleted_files": {} if closed else deleted_files,
                             "deleted_directories": [] if closed else sorted(deleted_dirs)})
            try:
                for path in sorted(directories):
                    (generation / "files" / path).mkdir(parents=True, exist_ok=True)
                for path, item in sorted(files.items()):
                    validate_project_path(path)
                    content = bytes(item["content"])
                    if len(content) > MAX_WORKSPACE_FILE_BYTES:
                        raise ValueError("单文件不能超过 64 MiB")
                    digest = sha256(content)
                    baseline = item.get("base_content")
                    base_hash = sha256(baseline) if baseline is not None else ""
                    if baseline is None and path in previous["files"]:
                        base_hash = previous["files"][path]["base_sha256"]
                    for payload, key in ((content, digest), (baseline, base_hash)):
                        if payload is not None and key and not (objects / key).exists():
                            temporary = objects / (key + ".tmp")
                            temporary.write_bytes(payload)
                            os.replace(temporary, objects / key)
                    target = generation / "files" / path
                    target.parent.mkdir(parents=True, exist_ok=True)
                    try:
                        os.link(objects / digest, target)
                    except OSError:
                        with (objects / digest).open("rb") as source, target.open("xb") as destination:
                            shutil.copyfileobj(source, destination)
                    manifest["files"][path] = {"content_sha256": digest, "base_sha256": base_hash, "size_bytes": len(content)}
                temporary = self.directory / "state.tmp"
                with temporary.open("w", encoding="utf-8") as output:
                    json.dump(manifest, output, ensure_ascii=False)
                    output.flush()
                    os.fsync(output.fileno())
                os.replace(temporary, self.directory / "state.json")
            except BaseException:
                if generation.exists():
                    shutil.rmtree(generation)
                raise
            # Only internal UUID generations and hash objects are eligible for cleanup.
            for old in (self.directory / "generations").glob("*"):
                if old.name != revision and len(old.name) == 32 and all(c in "0123456789abcdef" for c in old.name):
                    shutil.rmtree(old)
            referenced = {value for item in manifest["files"].values() for key, value in item.items() if key.endswith("sha256") and value}
            for old in objects.iterdir():
                if old.name not in referenced and len(old.name) == 64 and all(c in "0123456789abcdef" for c in old.name):
                    old.unlink()
            return revision

    def sync(self, changes, directory_changes=(), *, server_upload=False, upload_directory=None):
        with self.locked():
            revision, files = self.read()
            original_directories = set(files.directories)
            if upload_directory is not None and upload_directory not in original_directories:
                raise ValueError("上传目标文件夹已不存在")
            seen = set()
            for change in changes:
                path = validate_project_path(change["path"])
                if path in seen:
                    raise ValueError("同步文件路径重复")
                seen.add(path)
                current = files.get(path)
                if change.get("ack_deleted"):
                    if current is not None or (path in files.deleted_files and files.deleted_files[path] != change["expected"]):
                        raise ValueError(f"文件同步冲突：{path}")
                    files.deleted_files.pop(path, None)
                    files.synced_deletions.add(path)
                    continue
                actual = current["content_sha256"] if current else ""
                restoring = change.get("restore_deleted")
                if restoring:
                    if current is not None or files.deleted_files.get(path) != change["expected"]:
                        raise ValueError(f"文件同步冲突：{path}")
                elif path in files.deleted_files and change.get("content") is not None:
                    raise ValueError(f"文件已删除，须明确选择恢复本地版本：{path}")
                elif actual != change["expected"]:
                    raise ValueError(f"文件同步冲突：{path}")
                if change.get("ack") and current is None:
                    raise ValueError(f"待确认文件不存在：{path}")
                content = current["content"] if change.get("ack") and current else change["content"]
                if content is None:
                    files.pop(path, None)
                else:
                    files[path] = {"content": bytes(content), "base_content": None if server_upload else bytes(content)}
                    files.directories.update(parent_directories(path))
                    if not server_upload:
                        files.base_directories.update(parent_directories(path))
                if content is None:
                    # A local deletion is already applied, so it needs no tombstone.
                    files.deleted_files.pop(path, None)
                    files.synced_deletions.add(path)
            for change in directory_changes:
                path = validate_project_path(change["path"])
                if (path in original_directories) != change["expected"]:
                    raise ValueError(f"文件夹同步冲突：{path}")
                if change["exists"]:
                    files.directories.add(path)
                    files.directories.update(parent_directories(path))
                    files.base_directories.add(path)
                    files.base_directories.update(parent_directories(path))
                    files.deleted_directories.discard(path)
                    files.synced_directory_deletions.add(path)
                else:
                    if any(item.startswith(path + "/") for item in set(files) | files.directories):
                        raise ValueError(f"文件夹仍有内容，未删除：{path}")
                    files.directories.discard(path)
                    files.base_directories.discard(path)
                    files.deleted_directories.discard(path)
                    files.synced_directory_deletions.add(path)
            return self.save(revision, files) if changes or directory_changes else revision

    def edit_tree(self, revision, action, path, directory, *, shared=False):
        with self.locked():
            current_revision, files = self.read()
            if revision != current_revision:
                raise ValueError("工作区已变化，请刷新后重试")
            if action in ("create_file", "create_directory"):
                parent = path.rpartition("/")[0]
                if parent and parent not in files.directories:
                    raise ValueError("目标文件夹不存在")
                if path in files or path in files.directories or path in files.deleted_files or path in files.deleted_directories:
                    raise ValueError("目标位置已有同名文件或文件夹，或有待同步的删除记录")
                if action == "create_file":
                    files[path] = {"content": b"", "base_content": b"" if shared else None}
                else:
                    files.directories.add(path)
                    if shared:
                        files.base_directories.add(path)
                return self.save(current_revision, files)
            removed_files = [path]
            removed_directories = set()
            if action == "delete_directory":
                if path not in files.directories:
                    raise ValueError("项目文件夹不存在")
                prefix = path + "/"
                removed_files = [item for item in files if item.startswith(prefix)]
                removed_directories = {item for item in files.directories if item == path or item.startswith(prefix)}
            elif path not in files:
                raise ValueError("项目文件不存在")
            elif action == "move_file":
                if directory and directory not in files.directories:
                    raise ValueError("目标文件夹不存在")
                name = path.rsplit("/", 1)[-1]
                target = validate_project_path(f"{directory}/{name}" if directory else name)
                if target == path:
                    return current_revision
                if target in files or target in files.directories or target in files.deleted_files or target in files.deleted_directories:
                    raise ValueError("目标位置已有同名文件或文件夹，或有待同步的删除记录")
                content = files[path]["content"]
                files[target] = {"content": content, "base_content": content if shared else None}

            for item in removed_files:
                del files[item]
            files.directories.difference_update(removed_directories)
            if shared:
                files.synced_deletions.update(removed_files)
                files.synced_directory_deletions.update(removed_directories)
            return self.save(current_revision, files)

    def ack(self, path, expected_hash):
        with self.locked():
            revision, files = self.read()
            path = validate_project_path(path)
            if path not in files or files[path]["content_sha256"] != expected_hash:
                raise ValueError("服务端文件版本已变化，请重新同步")
            if files[path]["base_sha256"] != expected_hash:
                files[path]["base_content"] = files[path]["content"]
                files.base_directories.update(parent_directories(path))
                self.save(revision, files)

    def close(self, expected_revision):
        with self.locked():
            state = self._manifest()
            if state["revision"] != expected_revision:
                raise ValueError("工作区版本已变化，请重新同步")
            self._require_synchronized(state)
            _, files = self.read()
            self.save(expected_revision, files, closed=True)

    @staticmethod
    def _require_synchronized(state):
        if any(f["base_sha256"] != f["content_sha256"] for f in state["files"].values()):
            raise ValueError("还有文件未同步到本地，不能关闭工作区")
        if state.get("deleted_files") or state.get("deleted_directories") or set(state.get("directories", ())) != set(state.get("base_directories", ())):
            raise ValueError("还有文件或文件夹未同步到本地，不能关闭工作区")

    def reset(self, expected_revision):
        with self.locked():
            state = self._manifest()
            if state["revision"] != expected_revision:
                raise ValueError("工作区版本已变化，请重新同步")
            self._require_synchronized(state)
            self._purge_locked()

    def purge(self):
        with self.locked():
            self._purge_locked()

    def purge_if_idle(self, cutoff_timestamp):
        state_path = self.directory / "state.json"
        if not state_path.is_file() or state_path.stat().st_mtime > cutoff_timestamp:
            return False
        try:
            with self.locked():
                state_path = self.directory / "state.json"
                if not state_path.is_file() or state_path.stat().st_mtime > cutoff_timestamp:
                    return False
                self._purge_locked()
                return True
        except ValueError as exc:
            if str(exc) == self._BUSY_ERROR:
                return False
            raise

    def _purge_locked(self):
        state = self._manifest()
        self.save(state["revision"], WorkspaceFiles(), closed=True)
        for name in ("objects", "generations"):
            path = self.directory / name
            if path.exists():
                shutil.rmtree(path)
