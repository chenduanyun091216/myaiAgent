"""Shared Markdown documents used by the Manager API documentation page."""

import json
import os
import re
import tempfile
import uuid
from datetime import datetime, timezone
from pathlib import Path

from config import config


DOCUMENT_ID_RE = re.compile(r"^[a-f0-9]{32}$")
TITLE_LIMIT = 120
CONTENT_LIMIT = 2 * 1024 * 1024


class ApiDocumentError(RuntimeError):
    def __init__(self, message, status_code=400):
        super().__init__(message)
        self.status_code = status_code


class ApiDocumentService:
    MAX_BYTES = CONTENT_LIMIT

    def __init__(self, root_dir=None):
        root = Path(root_dir or config.FILE_STORAGE_DIR)
        self.root = root / "api-documents"

    @staticmethod
    def _validate_id(document_id):
        if not isinstance(document_id, str) or not DOCUMENT_ID_RE.fullmatch(document_id):
            raise ApiDocumentError("文档不存在", 404)
        return document_id

    def _path(self, document_id):
        return self.root / (self._validate_id(document_id) + ".json")

    @staticmethod
    def _validate_fields(payload):
        if not isinstance(payload, dict):
            raise ApiDocumentError("文档格式无效")
        title = payload.get("title", "")
        content = payload.get("content", "")
        if not isinstance(title, str) or not title.strip() or len(title.strip()) > TITLE_LIMIT:
            raise ApiDocumentError(f"标题不能为空且不能超过 {TITLE_LIMIT} 个字符")
        if not isinstance(content, str) or not content.strip():
            raise ApiDocumentError("请输入 Markdown 文档内容")
        if len(content.encode("utf-8")) > CONTENT_LIMIT:
            raise ApiDocumentError("Markdown 文档不能超过 2 MiB", 413)
        return title.strip(), content

    def _read(self, path):
        if path.is_symlink():
            raise ApiDocumentError("文档不存在或内容损坏", 404)
        try:
            with path.open("r", encoding="utf-8") as stream:
                document = json.load(stream)
        except (OSError, UnicodeError, json.JSONDecodeError):
            raise ApiDocumentError("文档不存在或内容损坏", 404)
        if not isinstance(document, dict):
            raise ApiDocumentError("文档不存在或内容损坏", 404)
        return document

    def list(self):
        if not self.root.exists():
            return []
        documents = []
        for path in self.root.glob("*.json"):
            try:
                item = self._read(path)
                documents.append({key: item[key] for key in ("id", "title", "updated_at")})
            except ApiDocumentError:
                continue
        return sorted(documents, key=lambda item: (item["title"].casefold(), item["id"]))

    def get(self, document_id):
        return self._read(self._path(document_id))

    def save(self, payload, updated_by):
        title, content = self._validate_fields(payload)
        document_id = payload.get("id") or uuid.uuid4().hex
        path = self._path(document_id)
        self.root.mkdir(parents=True, exist_ok=True)
        now = datetime.now(timezone.utc).isoformat(timespec="seconds")
        existing = self.get(document_id) if path.exists() else {}
        document = {
            "id": document_id,
            "title": title,
            "content": content,
            "created_at": existing.get("created_at", now),
            "updated_at": now,
            "updated_by": updated_by,
        }
        fd, temporary_path = tempfile.mkstemp(prefix=".api-doc-", suffix=".tmp", dir=self.root)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(document, stream, ensure_ascii=False)
                stream.flush()
                os.fsync(stream.fileno())
            os.replace(temporary_path, path)
        finally:
            if os.path.exists(temporary_path):
                os.unlink(temporary_path)
        return {key: value for key, value in document.items() if key != "content"}

    def upload(self, data, filename, updated_by):
        if not filename.lower().endswith(".md"):
            raise ApiDocumentError("仅支持 .md 文件")
        if not data or len(data) > CONTENT_LIMIT:
            raise ApiDocumentError("Markdown 文档不能为空且不能超过 2 MiB", 413 if data else 400)
        try:
            content = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            raise ApiDocumentError("Markdown 文件必须使用 UTF-8 编码")
        headings = re.findall(r"^#\s+(.+?)\s*#*\s*$", content, re.MULTILINE)
        title = next(
            (heading.strip() for heading in headings if heading.strip() not in {"全局公共参数", "状态码说明"}),
            "",
        )
        title = title or Path(filename).stem.strip()
        title = title[:TITLE_LIMIT] or "未命名接口文档"
        return self.save({"title": title, "content": content}, updated_by)

    def delete(self, document_id):
        path = self._path(document_id)
        try:
            path.unlink()
        except FileNotFoundError:
            raise ApiDocumentError("文档不存在", 404)
        except OSError as error:
            raise ApiDocumentError("文档删除失败", 500) from error
        return {"id": document_id}

