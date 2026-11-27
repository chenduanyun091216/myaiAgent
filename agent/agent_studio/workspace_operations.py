"""Atomic, bounded file and directory operations on an in-memory snapshot."""
from pathlib import PurePosixPath

from agent.agent_studio.workspace import (
    MAX_PROJECT_BYTES, MAX_TOOL_WRITE_CHARS, MAX_WORKSPACE_FILE_BYTES,
    WorkspaceFiles, decode_text_file, is_binary_document, parent_directories,
    validate_project_path, validate_workspace_layout,
)

WORKSPACE_OPERATIONS = {
    "list_directory", "create_directory", "delete_directory", "move_directory", "rename_directory",
    "delete_file", "move_file", "rename_file", "copy_file", "move_files", "replace_text",
}


def run_workspace_operation(name, arguments, files):
    def path_arg(key):
        if not isinstance(arguments.get(key), str):
            raise ValueError(f"{key} 必须是项目内的相对路径")
        return validate_project_path(arguments[key])

    candidate = WorkspaceFiles({path: dict(item) for path, item in files.items()}, getattr(files, "directories", None))
    directories = candidate.directories
    if name == "list_directory":
        path = arguments.get("path") or ""
        if path:
            path = validate_project_path(path)
            if path not in directories:
                raise ValueError("项目中不存在该文件夹")
        prefix = path + "/" if path else ""
        entries = [{"path": item, "kind": "directory" if item in directories else "file"}
                   for item in sorted(set(candidate) | directories)
                   if item.startswith(prefix) and "/" not in item[len(prefix):]]
        offset = max(0, int(arguments.get("offset", 0)))
        limit = max(1, min(300, int(arguments.get("limit", 100))))
        return {"entries": entries[offset:offset + limit], "total": len(entries), "offset": offset}

    path = path_arg("path") if name != "move_files" else None
    affected = []
    destination = None
    if name == "create_directory":
        if path in directories:
            return {"path": path, "status": "exists"}
        directories.add(path)
        directories.update(parent_directories(path))
    elif name == "delete_directory":
        if path not in directories:
            raise ValueError("项目中不存在该文件夹")
        descendants = [item for item in candidate if item.startswith(path + "/")]
        child_dirs = {item for item in directories if item.startswith(path + "/")}
        if (descendants or child_dirs) and arguments.get("recursive") is not True:
            raise ValueError("文件夹非空，删除其内容必须明确设置 recursive=true")
        affected = descendants
        for item in descendants:
            del candidate[item]
        directories.difference_update(child_dirs | {path})
    elif name in {"move_directory", "rename_directory"}:
        if path not in directories:
            raise ValueError("项目中不存在该文件夹")
        destination = _destination(name, path, arguments, path_arg)
        if destination.casefold() == path.casefold() or destination.casefold().startswith(path.casefold() + "/"):
            raise ValueError("不能将文件夹移动到自身或其子文件夹")
        if any(item.casefold() == destination.casefold() for item in set(candidate) | directories):
            raise ValueError("目标路径已存在，不能覆盖")
        affected = [item for item in candidate if item.startswith(path + "/")]
        for item in affected:
            target = destination + item[len(path):]
            candidate[target] = {**candidate.pop(item), "base_content": None, "base_sha256": "", "content_sha256": ""}
        moved = {item for item in directories if item == path or item.startswith(path + "/")}
        directories.difference_update(moved)
        directories.update(destination + item[len(path):] for item in moved)
        directories.update(parent_directories(destination))
    elif name == "delete_file":
        if path not in candidate:
            raise ValueError("项目中不存在该文件")
        del candidate[path]
        affected = [path]
    elif name == "replace_text":
        if path not in candidate or is_binary_document(path):
            raise ValueError("只能精确修改已有文本文件")
        old, new = arguments.get("old_text"), arguments.get("new_text")
        if not isinstance(old, str) or not old or not isinstance(new, str) or max(len(old), len(new)) > MAX_TOOL_WRITE_CHARS:
            raise ValueError("替换内容必须是有界文本，old_text 不能为空")
        text = decode_text_file(path, candidate[path]["content"])
        expected = arguments.get("expected_count", 1)
        if not isinstance(expected, int) or isinstance(expected, bool) or expected < 1 or text.count(old) != expected:
            raise ValueError("原文匹配次数与 expected_count 不符，未修改文件")
        payload = text.replace(old, new).encode("utf-8")
        decode_text_file(path, payload)
        candidate[path]["content"] = payload
        candidate[path]["content_sha256"] = ""
        affected = [path]
    else:
        if name == "move_files":
            sources = arguments.get("paths")
            if not isinstance(sources, list) or not sources or len(sources) > 1000 or any(not isinstance(item, str) for item in sources):
                raise ValueError("paths 必须是包含 1–1000 个文件路径的数组")
            sources = [validate_project_path(item) for item in sources]
            if len(set(sources)) != len(sources):
                raise ValueError("移动清单包含重复路径")
            directory = path_arg("directory")
            directories.add(directory)
            pairs = [(source, directory + "/" + PurePosixPath(source).name) for source in sources]
        else:
            destination = _destination(name, path, arguments, path_arg)
            pairs = [(path, destination)]
        for source, target in pairs:
            if source not in candidate:
                raise ValueError(f"项目中不存在该文件：{source}")
            if any(item.casefold() == target.casefold() for item in set(candidate) | directories):
                raise ValueError(f"目标路径已存在，不能覆盖：{target}")
            if is_binary_document(source) or is_binary_document(target):
                if PurePosixPath(source).suffix.lower() != PurePosixPath(target).suffix.lower():
                    raise ValueError("移动、复制或重命名不能转换文档格式，请使用文档生成工具")
            else:
                decode_text_file(target, candidate[source]["content"])
            candidate[target] = {**candidate[source], "base_content": None, "base_sha256": "", "content_sha256": ""}
            directories.update(parent_directories(target))
            if name != "copy_file":
                del candidate[source]
        affected = [source for source, _ in pairs]
    directories = validate_workspace_layout(candidate, directories)
    if any(len(item["content"]) > MAX_WORKSPACE_FILE_BYTES for item in candidate.values()) or sum(len(item["content"]) for item in candidate.values()) > MAX_PROJECT_BYTES:
        raise ValueError("项目文件大小超过上限")
    files.clear()
    files.update(candidate)
    if isinstance(files, WorkspaceFiles):
        files.directories = directories
    return {"path": path or arguments.get("directory"), "status": "completed", "affected_files": len(affected),
            **({"destination": destination} if destination is not None else {})}


def _destination(name, path, arguments, path_arg):
    if name.startswith("rename_"):
        new_name = arguments.get("new_name")
        if not isinstance(new_name, str) or "/" in new_name:
            raise ValueError("new_name 必须是单个文件或文件夹名称")
        validate_project_path(new_name)
        parent = str(PurePosixPath(path).parent)
        return validate_project_path(new_name if parent == "." else parent + "/" + new_name)
    return path_arg("destination")
