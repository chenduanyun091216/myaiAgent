"""External binary file storage shared by the manager and workflows.

MySQL stores only metadata.  The bytes live in a configured directory (a Docker
volume in production) and are addressed by their SHA-256 digest so identical
uploads share one physical blob.
"""

from models.rag.scope import ABAO_COLLECTION_PREFIX
from models.wichat.entities import ChatAttachment, ChatMember
from models.storage.expressions import date_offset
from models.files.wichat_retention import SHORT_RETENTION_MIN_BYTES, wichat_expiry
from models.files.entities import StoredFile, FileGroup, FileGroupMember, PersonalFavorite

import hashlib
import os
import re
import tempfile
import uuid
from pathlib import Path
from client.orm_client import ORMClient
from config import config


from sqlalchemy import select, insert, update, delete, func, and_, or_, not_, exists, literal, bindparam, distinct, union_all

FileGroupMember_table = FileGroupMember.__table__
FileGroup_table = FileGroup.__table__
StoredFile_table = StoredFile.__table__

FAVORITE_FILE_SOURCE = "personal_favorite"
FAVORITE_FILE_API_PREFIX = "/myai/apijson/manager/files/personal-favorites"

FILE_ID_RE = re.compile(r"^[a-f0-9]{32}$")
PROJECT_ROOT = Path(__file__).resolve().parents[2]

FILE_TYPE_LABELS = {
    "image": "图片",
    "pdf": "PDF",
    "word": "Word 文档",
    "excel": "Excel 表格",
    "presentation": "演示文稿",
    "text": "文本",
    "code": "代码",
    "archive": "压缩包",
    "audio": "音频",
    "video": "视频",
    "font": "字体",
    "other": "其他",
}
FILE_TYPE_EXTENSIONS = {
    "image": ("png", "jpg", "jpeg", "gif", "webp", "bmp", "tif", "tiff", "heic", "heif", "avif", "svg"),
    "pdf": ("pdf",),
    "word": ("doc", "docx", "rtf", "odt"),
    "excel": ("xls", "xlsx", "xlsm", "csv", "tsv", "ods"),
    "presentation": ("ppt", "pptx", "pptm", "odp"),
    "text": ("txt", "md", "markdown", "log", "json", "xml", "html", "htm", "yaml", "yml", "toml", "ini", "conf"),
    "code": ("py", "js", "ts", "jsx", "tsx", "java", "go", "rs", "c", "cc", "cpp", "h", "hpp", "sql", "sh", "bash", "vue"),
    "archive": ("zip", "rar", "7z", "tar", "gz", "bz2", "xz"),
    "audio": ("mp3", "wav", "ogg", "m4a", "flac", "aac"),
    "video": ("mp4", "mov", "avi", "mkv", "webm", "m4v"),
    "font": ("ttf", "otf", "woff", "woff2"),
}
FILE_TYPE_MEDIA_PREFIXES = {"image": "image/", "audio": "audio/", "video": "video/", "text": "text/"}
FILE_TYPE_MEDIA_EXACT = {
    "pdf": ("application/pdf",),
    "word": ("application/msword", "application/vnd.openxmlformats-officedocument.wordprocessingml.document", "application/vnd.oasis.opendocument.text", "application/rtf", "text/rtf"),
    "excel": ("application/vnd.ms-excel", "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet", "application/vnd.ms-excel.sheet.macroenabled.12", "application/vnd.oasis.opendocument.spreadsheet", "text/csv", "text/tab-separated-values"),
    "presentation": ("application/vnd.ms-powerpoint", "application/vnd.openxmlformats-officedocument.presentationml.presentation", "application/vnd.ms-powerpoint.presentation.macroenabled.12", "application/vnd.oasis.opendocument.presentation"),
    "archive": ("application/zip", "application/x-7z-compressed", "application/x-rar-compressed", "application/x-tar", "application/gzip", "application/x-bzip2", "application/x-xz"),
    "font": ("font/ttf", "font/otf", "font/woff", "font/woff2", "application/font-sfnt", "application/vnd.ms-fontobject"),
    "text": ("application/json", "application/xml", "application/yaml"),
    "code": ("application/javascript", "application/x-python", "text/x-python", "text/javascript", "application/x-sh", "application/sql"),
}


class FileStorageError(RuntimeError):
    """A file metadata row or its physical blob is invalid or unavailable."""


class FileSizeLimitError(FileStorageError):
    """A streamed file exceeded its configured byte limit."""


class FileStorageService:
    def __init__(self, mysql_client=None, root_dir=None):
        self.mysql_client = mysql_client or ORMClient()
        self.root = Path(root_dir or config.FILE_STORAGE_DIR).expanduser().resolve()
        try:
            self.root.relative_to(PROJECT_ROOT)
        except ValueError:
            pass
        else:
            installation_roots = {
                PROJECT_ROOT / ".myai-state" / "files",
                PROJECT_ROOT / ".myai-state" / "local-test" / "app" / "files",
                (PROJECT_ROOT / "data" / "jxai-files").resolve(),
                (PROJECT_ROOT / "jxai-files").resolve(),
            }
            if self.root not in installation_roots:
                raise FileStorageError("请选择项目外的附件目录或安装默认的私有附件目录")

    def init_table(self):
        if not self.mysql_client.ensure_table_exists(StoredFile, FileGroup, FileGroupMember):
            raise RuntimeError("初始化业务表失败")

    @staticmethod
    def _validate_file_id(file_id):
        value = str(file_id or "").strip().lower()
        if not FILE_ID_RE.fullmatch(value):
            raise FileStorageError("文件 ID 无效")
        return value

    @staticmethod
    def _display_name(filename):
        value = os.path.basename(str(filename or "upload.bin").replace("\\", "/")).strip()
        value = value.replace("\x00", "")
        return (value or "upload.bin")[:255]

    @classmethod
    def file_type_info(cls, filename, media_type=""):
        name = cls._display_name(filename)
        suffix = Path(name).suffix.lower().lstrip(".")
        media = str(media_type or "").lower().split(";", 1)[0].strip()
        if media.startswith("image/") or suffix in FILE_TYPE_EXTENSIONS["image"]:
            key = "image"
        elif media == "application/pdf" or suffix in FILE_TYPE_EXTENSIONS["pdf"]:
            key = "pdf"
        elif suffix in FILE_TYPE_EXTENSIONS["word"] or media in FILE_TYPE_MEDIA_EXACT.get("word", ()):
            key = "word"
        elif suffix in FILE_TYPE_EXTENSIONS["excel"] or media in FILE_TYPE_MEDIA_EXACT.get("excel", ()):
            key = "excel"
        elif suffix in FILE_TYPE_EXTENSIONS["presentation"] or media in FILE_TYPE_MEDIA_EXACT.get("presentation", ()):
            key = "presentation"
        elif suffix in FILE_TYPE_EXTENSIONS["code"] or media in FILE_TYPE_MEDIA_EXACT["code"]:
            key = "code"
        elif media.startswith("audio/") or suffix in FILE_TYPE_EXTENSIONS["audio"]:
            key = "audio"
        elif media.startswith("video/") or suffix in FILE_TYPE_EXTENSIONS["video"]:
            key = "video"
        elif suffix in FILE_TYPE_EXTENSIONS["archive"] or media in FILE_TYPE_MEDIA_EXACT.get("archive", ()):
            key = "archive"
        elif suffix in FILE_TYPE_EXTENSIONS["font"] or media in FILE_TYPE_MEDIA_EXACT.get("font", ()):
            key = "font"
        elif media.startswith("text/") or media in FILE_TYPE_MEDIA_EXACT["text"] or suffix in FILE_TYPE_EXTENSIONS["text"]:
            key = "text"
        else:
            key = "other"
        return key, FILE_TYPE_LABELS[key]

    @classmethod
    def _file_type_filter_clause(cls, file_type, table=None):
        key = str(file_type or '').strip().lower()
        if not key:
            return None
        if key not in FILE_TYPE_LABELS:
            raise FileStorageError('文件类型无效')
        table = StoredFile_table if table is None else table
        def rule(rule_key):
            parts = []
            prefix = FILE_TYPE_MEDIA_PREFIXES.get(rule_key)
            if prefix:
                parts.append(table.c.media_type.like(prefix + '%'))
            parts.extend(table.c.media_type == value for value in FILE_TYPE_MEDIA_EXACT.get(rule_key, ()))
            parts.extend(func.lower(table.c.original_name).like('%.' + extension) for extension in FILE_TYPE_EXTENSIONS.get(rule_key, ()))
            return or_(*parts)
        return rule(key) if key != 'other' else not_(or_(*(rule(known) for known in FILE_TYPE_LABELS if known != 'other')))

    def _blob_path(self, storage_key):
        key = str(storage_key or "").lower()
        if not re.fullmatch(r"[a-f0-9]{64}", key):
            raise FileStorageError("文件存储键无效")
        path = (self.root / key[:2] / key[2:4] / key).resolve()
        if os.path.commonpath((str(self.root), str(path))) != str(self.root):
            raise FileStorageError("文件存储路径无效")
        return path

    def _ensure_root(self):
        self.root.mkdir(parents=True, exist_ok=True)

    def download_url(self, file_id):
        return f"/myai/apijson/files/{self._validate_file_id(file_id)}/download"

    def save_bytes(
        self,
        data,
        original_name,
        media_type="application/octet-stream",
        created_by="api",
        source="upload",
        workflow_id=None,
        run_id=None,
        remark="",
        group_id=None,
        collection_name=None,
        *, file_id=None,
    ):
        if not isinstance(data, (bytes, bytearray, memoryview)):
            raise FileStorageError("文件内容必须是二进制")
        payload = bytes(data)
        max_bytes = int(getattr(config, "FILE_STORAGE_MAX_BYTES", config.WORKFLOW_MAX_FILE_BYTES))
        if len(payload) > max_bytes:
            raise FileStorageError(f"文件超过大小限制（最大 {max_bytes} 字节）")
        name = self._display_name(original_name)
        content_type = str(media_type or "application/octet-stream")[:128]
        file_type, file_type_label = self.file_type_info(name, content_type)
        owner = str(created_by or "api")[:64]
        collection = str(collection_name or "").strip() or None
        if collection and not re.fullmatch(r"[A-Za-z0-9_]{1,90}", collection):
            raise FileStorageError("collection 名称无效")
        note = str(remark or "").strip()[:255]
        file_id = self._validate_file_id(file_id) if file_id else uuid.uuid4().hex
        storage_key = self._persist_bytes(payload)
        inserted = self.mysql_client.execute_update(
            insert(StoredFile_table).values(file_id=bindparam('p0'), storage_key=bindparam('p1'), original_name=bindparam('p2'), media_type=bindparam('p3'), size_bytes=bindparam('p4'), sha256=bindparam('p5'), created_by=bindparam('p6'), workflow_id=bindparam('p7'), run_id=bindparam('p8'), source=bindparam('p9'), collection_name=bindparam('p10'), remark=bindparam('p11')),
            (file_id, storage_key, name, content_type, len(payload), storage_key, owner, workflow_id, run_id, str(source or "upload")[:32], collection, note),
        )
        if not inserted:
            self._cleanup_blob_if_unused(storage_key)
            raise FileStorageError(f"保存文件元数据失败: {self.mysql_client.last_error}")
        result = {
            "file_id": file_id,
            "filename": name,
            "original_name": name,
            "media_type": content_type,
            "size_bytes": len(payload),
            "sha256": storage_key,
            "source": str(source or "upload")[:32],
            "file_type": file_type,
            "file_type_label": file_type_label,
            "collection_name": collection,
            "common_download": False,
            "created_by": owner,
            "download_url": self.download_url(file_id),
        }
        if group_id:
            try:
                self.assign_group(file_id, group_id, owner, False)
            except Exception:
                self.delete_file(file_id, owner, True)
                raise
            result["group_id"] = self._validate_group_id(group_id)
        return result

    def _persist_bytes(self, payload):
        storage_key = hashlib.sha256(payload).hexdigest()
        blob_path = self._blob_path(storage_key)
        self._ensure_root()
        if not blob_path.exists():
            blob_path.parent.mkdir(parents=True, exist_ok=True)
            temporary_path = None
            try:
                with tempfile.NamedTemporaryFile(dir=blob_path.parent, prefix=".upload-", delete=False) as stream:
                    temporary_path = Path(stream.name)
                    stream.write(payload)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(temporary_path, blob_path)
            finally:
                if temporary_path and temporary_path.exists():
                    temporary_path.unlink(missing_ok=True)
        return storage_key

    def save_stream(self, stream, original_name, media_type="application/octet-stream", created_by="api", source="upload", max_bytes=None):
        """Persist with bounded memory; max_bytes overrides the generic per-file limit."""
        limit = int(max_bytes) if max_bytes is not None else int(
            getattr(config, "FILE_STORAGE_MAX_BYTES", config.WORKFLOW_MAX_FILE_BYTES)
        )
        if limit < 1:
            raise FileStorageError("文件大小限制必须大于 0")
        name = self._display_name(original_name)
        content_type = str(media_type or "application/octet-stream")[:128]
        file_type, file_type_label = self.file_type_info(name, content_type)
        owner = str(created_by or "api")[:64]
        storage_key, size = self._persist_stream(stream, limit)
        file_id = uuid.uuid4().hex
        statement = insert(StoredFile_table).values(file_id=bindparam('p0'), storage_key=bindparam('p1'), original_name=bindparam('p2'), media_type=bindparam('p3'), size_bytes=bindparam('p4'), sha256=bindparam('p5'), created_by=bindparam('p6'), workflow_id=None, run_id=None, source=bindparam('p7'), collection_name=None, remark='')
        retention_days = None
        if source == 'microchat':
            retention_days = 30 if size >= SHORT_RETENTION_MIN_BYTES else 180
            now = func.current_timestamp()
            statement = statement.values(created_at=now, expires_at=date_offset(now, retention_days))
        inserted = self.mysql_client.execute_update(
            statement,
            (file_id, storage_key, name, content_type, size, storage_key, owner, str(source or "upload")[:32]),
        )
        if not inserted:
            self._cleanup_blob_if_unused(storage_key)
            raise FileStorageError(f"保存文件元数据失败: {self.mysql_client.last_error}")
        result = {
            "file_id": file_id, "filename": name, "original_name": name,
            "media_type": content_type, "size_bytes": size, "sha256": storage_key,
            "source": str(source or "upload")[:32], "file_type": file_type,
            "file_type_label": file_type_label, "created_by": owner,
            "common_download": False, "download_url": self.download_url(file_id),
        }
        if retention_days is not None:
            rows = self.mysql_client.execute_query(
                select(StoredFile_table.c.expires_at).where(StoredFile_table.c.file_id == file_id)
            ) or []
            expiry = rows[0]["expires_at"] if rows else None
            result.update(retention_days=retention_days, expires_at=expiry.isoformat() if expiry else None)
        return result

    def _persist_stream(self, stream, limit):
        self._ensure_root()
        temporary_path = None
        digest = hashlib.sha256()
        size = 0
        try:
            stream.seek(0)
            with tempfile.NamedTemporaryFile(dir=self.root, prefix=".upload-", delete=False) as output:
                temporary_path = Path(output.name)
                while True:
                    chunk = stream.read(min(1024 * 1024, limit - size + 1))
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > limit:
                        raise FileSizeLimitError(f"文件超过大小限制（最大 {limit} 字节）")
                    digest.update(chunk)
                    output.write(chunk)
                output.flush()
                os.fsync(output.fileno())
            storage_key = digest.hexdigest()
            blob_path = self._blob_path(storage_key)
            blob_path.parent.mkdir(parents=True, exist_ok=True)
            if blob_path.exists():
                temporary_path.unlink(missing_ok=True)
            else:
                os.replace(temporary_path, blob_path)
                temporary_path = None
            return storage_key, size
        finally:
            if temporary_path and temporary_path.exists():
                temporary_path.unlink(missing_ok=True)

    def get_file(self, file_id, allow_missing=False):
        value = self._validate_file_id(file_id)
        rows = self.mysql_client.execute_query(
            select(StoredFile_table.c.file_id, StoredFile_table.c.storage_key, StoredFile_table.c.original_name, StoredFile_table.c.media_type, StoredFile_table.c.size_bytes, StoredFile_table.c.sha256, StoredFile_table.c.created_by, StoredFile_table.c.workflow_id, StoredFile_table.c.run_id, StoredFile_table.c.source, StoredFile_table.c.collection_name, StoredFile_table.c.remark, StoredFile_table.c.common_download, StoredFile_table.c.created_at, StoredFile_table.c.expires_at,
                   (wichat_expiry(StoredFile_table) <= func.current_timestamp()).label('wichat_expired')).select_from(StoredFile_table).where((StoredFile_table.c.file_id == bindparam('p0'))).limit(1),
            (value,),
        ) or []
        if not rows:
            return None
        return self._format_file_metadata(dict(rows[0]), allow_missing)

    def _format_file_metadata(self, row, allow_missing):
        path = self._blob_path(row.get("storage_key"))
        if not path.is_file() and not allow_missing:
            raise FileStorageError("文件内容已丢失，请重新上传")
        if allow_missing:
            row["content_missing"] = not path.is_file()
        row["filename"] = row.get("original_name")
        row["file_type"], row["file_type_label"] = self.file_type_info(row.get("original_name"), row.get("media_type"))
        row["size_bytes"] = int(row.get("size_bytes") or 0)
        row["download_url"] = self.download_url(row["file_id"])
        created_at = row.get("created_at")
        if hasattr(created_at, "isoformat"):
            row["created_at"] = created_at.isoformat(sep=" ")
        if row.get("source") != "microchat":
            row.pop("wichat_expired", None)
        expires_at = row.pop("expires_at", None)
        if expires_at is not None:
            row["expires_at"] = expires_at.isoformat()
        return row

    def file_path(self, file_id):
        row = self.get_file(file_id)
        if not row:
            raise FileStorageError("文件不存在")
        return self._path_from_row(row)

    def _path_from_row(self, row):
        return self._blob_path(row['storage_key'])

    def read_bytes(self, file_id):
        row = self.get_file(file_id)
        if not row:
            return None
        return self._read_blob(row)

    def _read_blob(self, row):
        try:
            return self._blob_path(row["storage_key"]).read_bytes()
        except OSError as exc:
            raise FileStorageError(f"读取文件失败: {exc}") from exc

    def file_ref(self, file_id):
        row = self.get_file(file_id)
        if not row:
            return None
        return {
            "file_id": row["file_id"],
            "filename": row["original_name"],
            "media_type": row["media_type"],
            "file_type": row.get("file_type", "other"),
            "file_type_label": row.get("file_type_label", FILE_TYPE_LABELS["other"]),
            "size_bytes": row["size_bytes"],
            "sha256": row["sha256"],
            "download_url": row["download_url"],
        }

    @staticmethod
    def _visibility_clause(username, is_admin, table=None):
        table = StoredFile_table if table is None else table
        private = func.lower(func.coalesce(table.c.collection_name, "")).startswith(ABAO_COLLECTION_PREFIX, autoescape=True)
        private_allowed = or_(~private, table.c.created_by == username)
        if is_admin:
            return private_allowed
        a, m = ChatAttachment.__table__, ChatMember.__table__
        related = exists(
            select(literal(1)).select_from(a).join(m, m.c.conversation_id == a.c.conversation_id).where(
                a.c.file_id == table.c.file_id,
                m.c.username == username,
                a.c.message_id > m.c.joined_after,
                a.c.expired_at.is_(None),
            ),
        )
        return and_(private_allowed, or_(table.c.created_by == username, table.c.common_download == 1, and_(table.c.source == 'microchat', related)))

    @classmethod
    def _manager_catalog(cls, username, is_admin):
        favorite = PersonalFavorite.__table__
        attachments = select(
            favorite.c.id.label('file_id'),
            # Each favorite has its own on-disk copy, keyed by its 32-character ID.
            favorite.c.id.label('storage_key'),
            favorite.c.filename.label('original_name'),
            literal('application/octet-stream').label('media_type'),
            favorite.c.size_bytes,
            literal(None).label('sha256'),
            favorite.c.username.label('created_by'),
            literal(None).label('workflow_id'),
            literal(None).label('run_id'),
            literal(FAVORITE_FILE_SOURCE).label('source'),
            literal(None).label('collection_name'),
            literal('').label('remark'),
            literal(0).label('common_download'),
            favorite.c.created_at,
        ).where(favorite.c.kind == 'file')
        if not is_admin:
            attachments = attachments.where(favorite.c.username == username)
        stored = select(*(column for column in StoredFile_table.c if column.name != 'expires_at')).where(
            cls._visibility_clause(username, is_admin))
        return union_all(stored, attachments).subquery('file_catalog')

    def _file_filters(self, username, is_admin, query='', source='', group_id='', collection_name='', file_type='', common_download=False, microchat_username=None, created_by="", *, table=None):
        f = StoredFile_table if table is None else table
        conditions = [self._visibility_clause(username, is_admin)] if table is None else []
        if microchat_username:
            a, m = ChatAttachment.__table__, ChatMember.__table__
            conditions.append(
                or_(
                    f.c.source != 'microchat',
                    exists(
                        select(literal(1)).select_from(a).join(
                            m,
                            m.c.conversation_id == a.c.conversation_id,
                        ).where(
                            a.c.file_id == f.c.file_id,
                            m.c.username == microchat_username,
                            a.c.message_id > m.c.joined_after,
                        ),
                    ),
                ),
            )
        if created_by:
            conditions.append(f.c.created_by == str(created_by).strip())
        query = str(query or '').strip()
        if query:
            conditions.append(or_(f.c.original_name.like(f'%{query}%'), f.c.remark.like(f'%{query}%'), f.c.file_id == query.lower()))
        source = str(source or '').strip().lower()
        if source:
            conditions.append(f.c.source == source)
        type_filter = self._file_type_filter_clause(file_type, f)
        if type_filter is not None:
            conditions.append(type_filter)
        collection = str(collection_name or '').strip()
        if collection:
            if not re.fullmatch(r'[A-Za-z0-9_]{1,90}', collection):
                raise FileStorageError('collection 名称无效')
            conditions.append(f.c.collection_name == collection)
        if group_id:
            group_id = self._validate_group_id(group_id)
            conditions.append(
                exists(
                    select(literal(1)).select_from(FileGroupMember_table).where(
                        FileGroupMember_table.c.file_id == f.c.file_id,
                        FileGroupMember_table.c.group_id == group_id,
                    ),
                ),
            )
        if common_download:
            conditions.append(f.c.common_download == 1)
        return conditions

    def list_files(self, username=None, is_admin=False, query="", source="", group_id="", limit=50, offset=0, collection_name="", file_type="", common_download=False, microchat_username=None, created_by="", *, table=None):
        f = StoredFile_table if table is None else table
        limit = max(1, min(int(limit or 50), 100))
        offset = max(0, int(offset or 0))
        conditions = self._file_filters(username, is_admin, query, source, group_id, collection_name, file_type, common_download, microchat_username, created_by, table=table)
        rows = self.mysql_client.execute_query(select(*(column for column in f.c if column.name not in {'storage_key', 'expires_at'})).where(*conditions).order_by(f.c.created_at.desc(), f.c.file_id.desc()).limit(limit).offset(offset)) or []
        count_rows = self.mysql_client.execute_query(select(func.count().label('total'), func.coalesce(func.sum(f.c.size_bytes), 0).label('total_bytes')).where(*conditions)) or [{}]
        summary = count_rows[0]
        files = []
        for row in rows:
            item = dict(row)
            item["filename"] = item.get("original_name")
            item["file_type"], item["file_type_label"] = self.file_type_info(item.get("original_name"), item.get("media_type"))
            item["size_bytes"] = int(item.get("size_bytes") or 0)
            if item['source'] == FAVORITE_FILE_SOURCE:
                endpoint = f"{FAVORITE_FILE_API_PREFIX}/{item['file_id']}"
                item['download_url'] = f"{endpoint}/download"
                item['preview_url'] = f"{endpoint}/preview"
            else:
                item["download_url"] = self.download_url(item["file_id"])
            if hasattr(item.get("created_at"), "isoformat"):
                item["created_at"] = item["created_at"].isoformat(sep=" ")
            files.append(item)
        self._attach_groups(files)
        return {
            "files": files,
            "total": int(summary.get("total") or 0),
            "total_bytes": int(summary.get("total_bytes") or 0),
        }

    def overview_stats(self, username=None, is_admin=False):
        """Dashboard counts only; keep the same file/group visibility as the list."""
        catalog = self._manager_catalog(username, is_admin)
        conditions = self._file_filters(username, is_admin, table=catalog)
        rows = self.mysql_client.execute_query(select(
            func.count().label('total'),
            func.coalesce(func.sum(catalog.c.size_bytes), 0).label('total_bytes'),
        ).where(*conditions))
        g, gm, f = FileGroup_table, FileGroupMember_table, StoredFile_table
        statement = select(func.count().label('total')).select_from(g)
        if not is_admin:
            visible = exists(select(literal(1)).select_from(gm).join(
                f, f.c.file_id == gm.c.file_id,
            ).where(gm.c.group_id == g.c.group_id, self._visibility_clause(username, is_admin)))
            statement = statement.where(or_(g.c.created_by == username, visible))
        groups = self.mysql_client.execute_query(statement)
        if rows is None or groups is None:
            raise FileStorageError('读取文件统计失败')
        summary = rows[0] if rows else {}
        return {'total': int(summary.get('total') or 0),
                'total_bytes': int(summary.get('total_bytes') or 0),
                'group_count': int((groups[0] if groups else {}).get('total') or 0)}

    def storage_stats(self, username=None, is_admin=False, query="", source="", group_id="", limit=100, offset=0, collection_name="", file_type="", common_download=False, microchat_username=None, created_by=""):
        catalog = self._manager_catalog(username, is_admin)
        result = self.list_files(username, is_admin, query=query, source=source, group_id=group_id, collection_name=collection_name, file_type=file_type, common_download=common_download, limit=limit, offset=offset, microchat_username=microchat_username, created_by=created_by, table=catalog)
        conditions = self._file_filters(username, is_admin, query, source, group_id, collection_name, file_type, common_download, microchat_username, created_by, table=catalog)
        creator_rows = self.mysql_client.execute_query(
            select(func.count(distinct(catalog.c.created_by)).label('creator_count')).where(*conditions),
        ) or [{}]
        result['creator_count'] = int(creator_rows[0].get('creator_count') or 0)
        physical = select(
            catalog.c.storage_key,
            func.max(catalog.c.size_bytes).label('size_bytes'),
        ).where(
            *conditions,
        ).group_by(
            catalog.c.storage_key,
        ).subquery()
        physical_rows = self.mysql_client.execute_query(select(func.count().label('physical_files'), func.coalesce(func.sum(physical.c.size_bytes), 0).label('physical_bytes')).select_from(physical)) or [{}]
        result['physical_bytes'] = int(physical_rows[0].get('physical_bytes') or 0)
        result['physical_files'] = int(physical_rows[0].get('physical_files') or 0)
        if not (query or source or collection_name or file_type or common_download or created_by):
            g, gm = FileGroup_table, FileGroupMember_table
            visible = exists(
                select(literal(1)).select_from(gm).join(
                    StoredFile_table,
                    StoredFile_table.c.file_id == gm.c.file_id,
                ).where(
                    gm.c.group_id == g.c.group_id,
                    self._visibility_clause(username, is_admin),
                ),
            )
            statement = select(func.count().label('total')).select_from(g)
            if not is_admin:
                statement = statement.where(or_(g.c.created_by == username, visible))
            if group_id:
                statement = statement.where(g.c.group_id == self._validate_group_id(group_id))
        else:
            statement = select(func.count(distinct(FileGroupMember_table.c.group_id)).label('total')).select_from(
                FileGroupMember_table,
            ).join(
                catalog,
                catalog.c.file_id == FileGroupMember_table.c.file_id,
            ).where(
                *conditions,
            )
        group_rows = self.mysql_client.execute_query(statement) or [{}]
        result['group_count'] = int(group_rows[0].get('total') or 0)
        result['filter_counts'] = self._filter_option_counts(
            username, is_admin, query, source, group_id, collection_name,
            file_type, common_download, microchat_username, created_by, catalog,
        )
        return result

    def _filter_option_counts(self, username, is_admin, query, source, group_id, collection_name, file_type, common_download, microchat_username, created_by, catalog):
        base = dict(query=query, source=source, group_id=group_id, collection_name=collection_name,
                    file_type=file_type, common_download=common_download,
                    microchat_username=microchat_username, created_by=created_by, table=catalog)
        counts = {'sources': {}, 'types': {}, 'creators': {}, 'groups': {}}
        for key, field, omitted in (
            ('sources', catalog.c.source, 'source'),
            ('creators', catalog.c.created_by, 'created_by'),
        ):
            filters = {**base, omitted: ''}
            conditions = self._file_filters(username, is_admin, **filters)
            rows = self.mysql_client.execute_query(
                select(field.label('key'), func.count().label('count')).where(*conditions).group_by(field),
            ) or []
            counts[key] = {str(row.get('key') or ''): int(row.get('count') or 0) for row in rows}

        conditions = self._file_filters(username, is_admin, **{**base, 'file_type': ''})
        rows = self.mysql_client.execute_query(
            select(catalog.c.original_name, catalog.c.media_type).where(*conditions),
        ) or []
        for row in rows:
            file_type_key, _ = self.file_type_info(row.get('original_name'), row.get('media_type'))
            counts['types'][file_type_key] = counts['types'].get(file_type_key, 0) + 1

        group_conditions = self._file_filters(username, is_admin, **{**base, 'group_id': ''})
        g, gm, f = FileGroup_table, FileGroupMember_table, catalog
        matching_file = and_(gm.c.file_id == f.c.file_id, *group_conditions)
        statement = select(g.c.group_id, func.count(f.c.file_id).label('count')).select_from(g).outerjoin(
            gm, gm.c.group_id == g.c.group_id,
        ).outerjoin(f, matching_file)
        if not is_admin:
            statement = statement.where(or_(g.c.created_by == username, f.c.file_id.is_not(None)))
        rows = self.mysql_client.execute_query(statement.group_by(g.c.group_id)) or []
        counts['groups'] = {str(row['group_id']): int(row.get('count') or 0) for row in rows}
        return counts

    @staticmethod
    def _validate_group_id(group_id):
        value = str(group_id or "").strip().lower()
        if not FILE_ID_RE.fullmatch(value):
            raise FileStorageError("文件分组 ID 无效")
        return value

    def _attach_groups(self, files):
        if not files:
            return
        ids = [item['file_id'] for item in files]
        gm, g = FileGroupMember_table, FileGroup_table
        rows = self.mysql_client.execute_query(select(gm.c.file_id, g.c.group_id, g.c.name).select_from(gm).join(g, g.c.group_id == gm.c.group_id).where(gm.c.file_id.in_(ids)).order_by(g.c.name)) or []
        grouped = {}
        for row in rows:
            grouped.setdefault(row['file_id'], []).append({'group_id': row['group_id'], 'name': row['name']})
        for item in files:
            item['groups'] = grouped.get(item['file_id'], [])

    def list_groups(self, username=None, is_admin=False):
        g, gm, f = FileGroup_table, FileGroupMember_table, StoredFile_table
        statement = select(*g.c, func.count(f.c.file_id).label('file_count')).select_from(g).outerjoin(
            gm,
            gm.c.group_id == g.c.group_id,
        ).outerjoin(
            f,
            and_(f.c.file_id == gm.c.file_id, self._visibility_clause(username, is_admin)),
        )
        if not is_admin:
            statement = statement.where(or_(g.c.created_by == username, f.c.file_id.is_not(None)))
        rows = self.mysql_client.execute_query(statement.group_by(*g.c).order_by(g.c.name, g.c.group_id)) or []
        for row in rows:
            row['file_count'] = int(row.get('file_count') or 0)
            if hasattr(row.get('created_at'), 'isoformat'):
                row['created_at'] = row['created_at'].isoformat(sep=' ')
        return rows

    def create_group(self, name, created_by):
        value = str(name or "").strip()
        if not value or len(value) > 80:
            raise FileStorageError("分组名称不能为空且不能超过 80 个字符")
        group_id = uuid.uuid4().hex
        inserted = self.mysql_client.execute_update(
            insert(FileGroup_table).values(group_id=bindparam('p0'), name=bindparam('p1'), created_by=bindparam('p2')),
            (group_id, value, str(created_by or "api")[:64]),
        )
        if not inserted:
            raise FileStorageError(f"创建文件分组失败: {self.mysql_client.last_error}")
        return {"group_id": group_id, "name": value, "created_by": str(created_by or "api")[:64], "file_count": 0}

    def delete_group(self, group_id, username=None, is_admin=False):
        value = self._validate_group_id(group_id)
        rows = self.mysql_client.execute_query(
            select(FileGroup_table.c.created_by).select_from(FileGroup_table).where((FileGroup_table.c.group_id == bindparam('p0'))).limit(1), (value,)
        ) or []
        if not rows:
            return False
        if not is_admin and rows[0].get("created_by") != username:
            raise PermissionError("无权删除其他用户的文件分组")
        self.mysql_client.execute_update(delete(FileGroupMember_table).where((FileGroupMember_table.c.group_id == bindparam('p0'))), (value,))
        deleted = self.mysql_client.execute_update(delete(FileGroup_table).where((FileGroup_table.c.group_id == bindparam('p0'))), (value,))
        return bool(deleted)

    def assign_group(self, file_id, group_id=None, username=None, is_admin=False):
        file_value = self._validate_file_id(file_id)
        file_rows = self.mysql_client.execute_query(
            select(StoredFile_table.c.created_by).select_from(StoredFile_table).where((StoredFile_table.c.file_id == bindparam('p0'))).limit(1), (file_value,)
        ) or []
        if not file_rows:
            raise FileStorageError("文件不存在")
        if not is_admin and file_rows[0].get("created_by") != username:
            raise PermissionError("无权修改其他用户的文件分组")
        group_value = self._validate_group_id(group_id) if group_id else None
        if group_value:
            group_rows = self.mysql_client.execute_query(
                select(FileGroup_table.c.created_by).select_from(FileGroup_table).where((FileGroup_table.c.group_id == bindparam('p0'))).limit(1), (group_value,)
            ) or []
            if not group_rows:
                raise FileStorageError("文件分组不存在")
            if not is_admin and group_rows[0].get("created_by") != username:
                raise PermissionError("无权使用其他用户的文件分组")
        self.mysql_client.execute_update(delete(FileGroupMember_table).where((FileGroupMember_table.c.file_id == bindparam('p0'))), (file_value,))
        if group_value:
            self.mysql_client.execute_update(
                insert(FileGroupMember_table).values(group_id=bindparam('p0'), file_id=bindparam('p1')),
                (group_value, file_value),
            )
        return True

    def update_remark(self, file_id, remark, username=None, is_admin=False):
        value = self._validate_file_id(file_id)
        rows = self.mysql_client.execute_query(
            select(StoredFile_table.c.created_by, StoredFile_table.c.remark).select_from(StoredFile_table).where((StoredFile_table.c.file_id == bindparam('p0'))).limit(1), (value,)
        ) or []
        if not rows:
            raise FileStorageError("文件不存在")
        if not is_admin and rows[0].get("created_by") != username:
            raise PermissionError("无权修改其他用户的文件备注")
        note = str(remark or "").strip()[:255]
        if str(rows[0].get("remark") or "").strip() == note:
            return note
        updated = self.mysql_client.execute_update(
            update(StoredFile_table).values(remark=bindparam('p0')).where((StoredFile_table.c.file_id == bindparam('p1'))), (note, value)
        )
        if not updated:
            raise FileStorageError(f"保存文件备注失败: {self.mysql_client.last_error}")
        return note

    def update_common_download(self, file_id, enabled, username=None, is_admin=False):
        value = self._validate_file_id(file_id)
        rows = self.mysql_client.execute_query(
            select(StoredFile_table.c.created_by, StoredFile_table.c.common_download, StoredFile_table.c.collection_name, StoredFile_table.c.source, StoredFile_table.c.expires_at, StoredFile_table.c.size_bytes).select_from(StoredFile_table).where((StoredFile_table.c.file_id == bindparam('p0'))).limit(1), (value,)
        ) or []
        if not rows:
            raise FileStorageError("文件不存在")
        if not is_admin and rows[0].get("created_by") != username:
            raise PermissionError("仅文件创建者或管理员可设置常用下载")
        if enabled and (rows[0].get("collection_name") or "").lower().startswith(ABAO_COLLECTION_PREFIX):
            raise PermissionError("A宝知识文件仅供本人使用")
        if (enabled and rows[0].get("source") == "microchat" and rows[0].get("expires_at")
                and rows[0]["size_bytes"] >= SHORT_RETENTION_MIN_BYTES):
            raise PermissionError("保留 30 天的 WiChat 附件不能设为常用下载")
        state = bool(enabled)
        if bool(rows[0].get("common_download")) == state:
            return state
        updated = self.mysql_client.execute_update(
            update(StoredFile_table).values(common_download=bindparam('p0')).where((StoredFile_table.c.file_id == bindparam('p1'))), (1 if state else 0, value)
        )
        if not updated:
            raise FileStorageError(f"保存常用下载设置失败: {self.mysql_client.last_error}")
        return state

    def _cleanup_blob_if_unused(self, storage_key):
        rows = self.mysql_client.execute_query(select(func.count().label('total')).select_from(StoredFile_table).where((StoredFile_table.c.storage_key == bindparam('p0'))), (storage_key,)) or []
        if rows and int(rows[0].get("total") or 0) == 0:
            self._unlink_blob(storage_key)

    def _unlink_blob(self, storage_key):
        try:
            path = self._blob_path(storage_key)
            path.unlink(missing_ok=True)
            for parent in (path.parent, path.parent.parent):
                try:
                    parent.rmdir()
                except OSError:
                    break
        except OSError:
            pass

    def delete_file(self, file_id, username=None, is_admin=False, expected_source=None, preserve_common_download=True):
        """Delete a file unless source cleanup would remove a common download."""
        value = self._validate_file_id(file_id)
        with self.mysql_client.transaction():
            rows = self.mysql_client.execute_query(
                select(StoredFile_table.c.storage_key, StoredFile_table.c.created_by, StoredFile_table.c.common_download, StoredFile_table.c.source,
                    (wichat_expiry(StoredFile_table) > func.current_timestamp()).label('within_wichat_retention')).select_from(StoredFile_table).where((StoredFile_table.c.file_id == bindparam('p0'))).limit(1).with_for_update(), (value,)
            ) or []
            if not rows:
                return False
            row = rows[0]
            if expected_source and row.get("source") != expected_source:
                return False
            if not is_admin and row.get("common_download"):
                raise PermissionError("常用下载文件仅管理员可删除")
            if not is_admin and row.get("created_by") != username:
                raise PermissionError("无权删除其他用户的文件")
            if preserve_common_download and row.get("common_download"):
                return False
            if row.get("source") == "microchat" and row.get("within_wichat_retention"):
                referenced = self.mysql_client.execute_query(select(ChatAttachment.message_id).where(
                    ChatAttachment.file_id == value,
                ).limit(1).with_for_update())
                if referenced:
                    raise PermissionError("该 WiChat 附件仍在聊天记录保留期内，不能删除")
            delete_statement = delete(StoredFile_table).where(StoredFile_table.c.file_id == bindparam('p0'))
            if preserve_common_download:
                delete_statement = delete_statement.where(StoredFile_table.c.common_download == 0)
            deleted = self.mysql_client.execute_update(delete_statement, (value,))
            if deleted:
                self.mysql_client.execute_update(delete(FileGroupMember_table).where((FileGroupMember_table.c.file_id == bindparam('p0'))), (value,))
        if deleted:
            self._cleanup_blob_if_unused(row.get("storage_key"))
        return bool(deleted)

    def delete_by_workflow(self, workflow_id):
        """Remove metadata and unreferenced blobs when a workflow is deleted."""
        rows = self.mysql_client.execute_query(
            select(StoredFile_table.c.file_id).select_from(StoredFile_table).where((StoredFile_table.c.workflow_id == bindparam('p0'))), (workflow_id,)
        ) or []
        deleted = 0
        for row in rows:
            if self.delete_file(row.get("file_id"), is_admin=True):
                deleted += 1
        return deleted
