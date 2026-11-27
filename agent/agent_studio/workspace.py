"""Bounds and text-file operations for uploaded Agent Studio workspaces."""

import difflib
import hashlib
from pathlib import PurePosixPath


MAX_PROJECT_FILES = 1000
MAX_PROJECT_BYTES = 256 * 1024 * 1024
MAX_WORKSPACE_FILE_BYTES = 64 * 1024 * 1024
MAX_TOOL_READ_CHARS = 30000
MAX_TOOL_WRITE_CHARS = 200000
MAX_PROJECT_DIRECTORIES = 1000


class WorkspaceFiles(dict):
    """File snapshot plus explicit directories, including empty directories."""

    def __init__(self, files=(), directories=None):
        super().__init__(files)
        self.directories = set(directories if directories is not None else getattr(files, "directories", ()))
        self.base_directories = set(getattr(files, "base_directories", ()))
        self.deleted_files = dict(getattr(files, "deleted_files", {}))
        self.deleted_directories = set(getattr(files, "deleted_directories", ()))
        self.synced_deletions = set()
        self.synced_directory_deletions = set()
        for path in self:
            self.directories.update(parent_directories(path))


def parent_directories(path):
    parts = path.split("/")
    return {"/".join(parts[:index]) for index in range(1, len(parts))}


def validate_workspace_layout(files, directories):
    directories = set(directories)
    for path in list(files) + list(directories):
        validate_project_path(path)
        directories.update(parent_directories(path))
    if len(files) > MAX_PROJECT_FILES or len(directories) > MAX_PROJECT_DIRECTORIES:
        raise ValueError("项目不能超过 1000 个文件或 1000 个文件夹")
    names = {}
    for path in sorted(set(files) | directories):
        key = path.casefold()
        if key in names and names[key] != path:
            raise ValueError("项目路径存在大小写冲突")
        names[key] = path
    if set(files) & directories:
        raise ValueError("项目文件与文件夹路径冲突")
    return directories

_IGNORED_PARTS = {
    ".git", ".hg", ".svn", "node_modules", ".venv", "venv", "__pycache__",
    ".pytest_cache", ".mypy_cache", ".ruff_cache", "dist", "build", "coverage",
    ".next", ".nuxt", "target", ".aws", ".ssh", ".azure", ".gnupg", ".kube",
}
_SECRET_NAMES = {
    "id_rsa", "id_ed25519", "credentials", "secrets.json", ".npmrc", ".pypirc",
    ".netrc", ".git-credentials", ".htpasswd", "terraform.tfstate",
    "credentials.json", "service-account.json", "token.json", "token", ".envrc",
}


def is_binary_document(path):
    return PurePosixPath(path).suffix.lower() in {".docx", ".xlsx", ".pdf"}


def workspace_media_type(path):
    return {
        ".docx": "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        ".xlsx": "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        ".pdf": "application/pdf", ".md": "text/markdown", ".csv": "text/csv",
    }.get(PurePosixPath(path).suffix.lower(), "text/plain")


def sha256(data):
    return hashlib.sha256(bytes(data)).hexdigest()


def validate_project_path(value):
    path = str(value or "")
    if not path or len(path) > 512 or "\\" in path or "\x00" in path:
        raise ValueError("项目文件路径无效")
    parts = path.split("/")
    if any(part in {"", ".", ".."} for part in parts):
        raise ValueError("项目文件路径不能越出项目目录")
    reserved = {"CON", "PRN", "AUX", "NUL", *[f"COM{i}" for i in range(1, 10)], *[f"LPT{i}" for i in range(1, 10)]}
    if any(part.rstrip(" .") != part or part.split(".")[0].upper() in reserved for part in parts):
        raise ValueError("项目路径包含跨平台不支持的文件名")
    if any(part.lower() in _IGNORED_PARTS for part in parts):
        raise ValueError("该路径属于依赖或生成目录，不能加入工作区")
    names = [part.lower() for part in parts]
    name = names[-1]
    if any(part in _SECRET_NAMES or part == ".env" or part.startswith(".env.") for part in names):
        raise ValueError("凭据文件不能加入工作区")
    if name.endswith((".pem", ".key", ".p12", ".pfx")):
        raise ValueError("密钥文件不能加入工作区")
    if name.endswith((".tfstate", ".tfvars")):
        raise ValueError("可能包含凭据的基础设施状态文件不能加入工作区")
    if any(char in part for part in parts for char in (":", "*", "?", '"', "<", ">", "|")):
        raise ValueError("项目文件路径包含不支持的字符")
    return PurePosixPath(*parts).as_posix()


def decode_text_file(path, payload):
    path = validate_project_path(path)
    if is_binary_document(path):
        raise ValueError("上传只接收文本项目文件；Word、Excel、PDF 请使用生成工具创建")
    payload = bytes(payload or b"")
    if len(payload) > MAX_WORKSPACE_FILE_BYTES:
        raise ValueError(f"文件超过 64 MiB：{path}")
    if b"\x00" in payload:
        raise ValueError(f"工作区只接收文本文件：{path}")
    try:
        return payload.decode("utf-8")
    except UnicodeDecodeError:
        raise ValueError(f"文件不是 UTF-8 文本：{path}") from None


def changed_file_status(row):
    if not row.get("base_sha256"):
        return "new"
    return "modified" if row.get("base_sha256") != row.get("content_sha256") else "kept"


def unified_file_diff(path, base_content, content):
    before = bytes(base_content or b"").decode("utf-8", errors="replace").splitlines(keepends=True)
    after = bytes(content or b"").decode("utf-8", errors="replace").splitlines(keepends=True)
    return "".join(difflib.unified_diff(before, after, fromfile=f"a/{path}", tofile=f"b/{path}"))


def list_workspace_paths(files, prefix="", limit=300):
    prefix = str(prefix or "").strip().strip("/")
    if prefix:
        prefix = validate_project_path(prefix)
    paths = sorted(path for path in files if not prefix or path == prefix or path.startswith(prefix + "/"))
    return paths[:max(1, min(int(limit or 300), 300))]


def search_workspace_files(files, query, limit=20):
    query = str(query or "").strip()
    if not query or len(query) > 200:
        raise ValueError("搜索内容不能为空且不能超过 200 个字符")
    matches = []
    needle = query.casefold()
    for path, state in sorted(files.items()):
        if is_binary_document(path):
            continue
        text = bytes(state.get("content") or b"").decode("utf-8", errors="replace")
        for line_number, line in enumerate(text.splitlines(), 1):
            if needle in line.casefold():
                matches.append({"path": path, "line": line_number, "text": line[:500]})
                if len(matches) >= max(1, min(int(limit or 20), 20)):
                    return matches
    return matches
