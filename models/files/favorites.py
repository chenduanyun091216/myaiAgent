"""Account-scoped notes, links and private attachments for the Manager."""

from models.files.entities import PersonalFavorite

import logging
import os
import re
import tempfile
import uuid
from pathlib import Path
from urllib.parse import urlsplit

from client.orm_client import ORMClient
from config import config
from models.files.storage import FileStorageService


from sqlalchemy import select, insert, update, delete, func, and_, or_, bindparam

PersonalFavorite_table = PersonalFavorite.__table__

logger = logging.getLogger(__name__)
ITEM_ID_RE = re.compile(r'^[a-f0-9]{32}$')


class FavoriteError(RuntimeError):
    def __init__(self, message, status_code=400):
        super().__init__(message)
        self.status_code = status_code


class PersonalFavoritesService:
    def __init__(self, mysql_client=None, root_dir=None):
        self.db = mysql_client or ORMClient()
        # Attachments keep their own files and lifetime under the configured volume.
        self.root = FileStorageService(self.db, root_dir).root / 'personal-favorites'
        self.max_file_bytes = min(int(config.FILE_STORAGE_MAX_BYTES), 256 * 1024 * 1024)

    def init_table(self):
        if not self.db.ensure_table_exists(PersonalFavorite):
            raise RuntimeError("初始化业务表失败")

    @staticmethod
    def _validate_id(item_id):
        if not isinstance(item_id, str) or not ITEM_ID_RE.fullmatch(item_id):
            raise FavoriteError('收藏不存在', 404)
        return item_id

    @staticmethod
    def _fields(payload, kind):
        if not isinstance(payload, dict):
            raise FavoriteError('收藏内容格式无效')
        if kind not in {'text', 'link', 'file'}:
            raise FavoriteError('仅支持文字、网址和文件')
        fields = {}
        for name, limit in (('title', 120), ('content', 20000), ('url', 2048)):
            value = payload.get(name, '')
            if not isinstance(value, str) or len(value) > limit:
                raise FavoriteError(f'{name} 格式无效或超过 {limit} 个字符')
            fields[name] = value.strip() if name != 'content' else value
        if not fields['title']:
            raise FavoriteError('请输入标题')
        if kind == 'text' and not fields['content'].strip():
            raise FavoriteError('请输入文字内容')
        if kind == 'link':
            url = fields['url']
            try:
                parsed = urlsplit(url)
                valid = parsed.scheme in {'http', 'https'} and bool(parsed.hostname) and not parsed.username and not parsed.password
                parsed.port
            except ValueError:
                valid = False
            if not valid or any(char.isspace() or ord(char) < 32 for char in url):
                raise FavoriteError('请输入有效的 HTTP/HTTPS 网址，网址中不能包含账号密码')
        else:
            fields['url'] = ''
        return fields

    def _query(self, sql, params):
        try:
            return self.db.execute_query(sql, params)
        except Exception as exc:
            logger.warning('读取个人收藏失败: %s', type(exc).__name__)
            raise FavoriteError('收藏箱暂时无法读取，请稍后重试', 503)

    @staticmethod
    def _public(row):
        return {key: value for key, value in row.items() if key != 'username'}

    def get(self, username, item_id):
        self._validate_id(item_id)
        rows = self._query(select(*PersonalFavorite_table.c).where(PersonalFavorite_table.c.id == item_id, PersonalFavorite_table.c.username == username), ())
        if not rows:
            raise FavoriteError('收藏不存在', 404)
        return self._public(rows[0])

    def list(self, username, query='', kind='', limit=40, offset=0):
        if kind and kind not in {'text', 'link', 'file'}:
            raise FavoriteError('收藏类型无效')
        if len(query) > 200:
            raise FavoriteError('搜索内容不能超过 200 个字符')
        conditions = [PersonalFavorite_table.c.username == username]
        if kind:
            conditions.append(PersonalFavorite_table.c.kind == kind)
        if query.strip():
            pattern = '%' + query.strip() + '%'
            conditions.append(or_(*(PersonalFavorite_table.c[name].like(pattern) for name in ('title', 'content', 'url', 'filename'))))
        total = self._query(select(func.count().label('total')).select_from(PersonalFavorite_table).where(*conditions), ())[0]['total']
        rows = self._query(
            select(*PersonalFavorite_table.c).where(*conditions).order_by(
                PersonalFavorite_table.c.pinned.desc(),
                PersonalFavorite_table.c.created_at.desc(),
                PersonalFavorite_table.c.id.desc(),
            ).limit(
                min(100, max(1, limit)),
            ).offset(
                max(0, offset),
            ),
            (),
        )
        return {'items': [self._public(row) for row in rows], 'total': total, 'max_file_bytes': self.max_file_bytes}

    def _insert(self, username, kind, fields, item_id, filename='', size_bytes=0):
        params = (item_id, username, kind, fields['title'], fields['content'], fields['url'], filename, size_bytes)
        if not self.db.execute_update(insert(PersonalFavorite_table).values(id=bindparam('p0'), username=bindparam('p1'), kind=bindparam('p2'), title=bindparam('p3'), content=bindparam('p4'), url=bindparam('p5'), filename=bindparam('p6'), size_bytes=bindparam('p7')), params):
            raise FavoriteError('收藏保存失败，请稍后重试', 503)
        # The write is complete; a follow-up read failure must not turn it into
        # a failed upload and remove the attachment of an existing row.
        return dict(zip(('id', 'kind', 'title', 'content', 'url', 'filename', 'size_bytes'), (item_id, kind, fields['title'], fields['content'], fields['url'], filename, size_bytes)))

    def create(self, username, payload):
        kind = payload.get('kind') if isinstance(payload, dict) else None
        if kind == 'file':
            raise FavoriteError('文件收藏请使用上传接口')
        return self._insert(username, kind, self._fields(payload, kind), uuid.uuid4().hex)

    def upload(self, username, payload, data, filename):
        if len(data) > self.max_file_bytes:
            raise FavoriteError(f'单个文件不能超过 {self.max_file_bytes / (1024 * 1024):g} MiB')
        filename = FileStorageService._display_name(filename)
        fields = self._fields({**payload, 'title': payload.get('title') or filename[:120]}, 'file')
        item_id = uuid.uuid4().hex
        destination = self.root / item_id
        try:
            self._write_attachment(destination, data)
            return self._insert(username, 'file', fields, item_id, filename, len(data))
        except Exception:
            self._remove_attachment(destination)
            raise

    def _write_attachment(self, destination, data):
        temporary = None
        try:
            self.root.mkdir(parents=True, exist_ok=True, mode=0o700)
            with tempfile.NamedTemporaryFile(dir=self.root, delete=False) as stream:
                temporary = Path(stream.name)
                stream.write(data)
            os.replace(temporary, destination)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    @staticmethod
    def _remove_attachment(path):
        path.unlink(missing_ok=True)

    def update(self, username, item_id, payload):
        item = self.get(username, item_id)
        if not isinstance(payload, dict):
            raise FavoriteError('收藏内容格式无效')
        kind = item['kind'] if item['kind'] == 'file' else payload.get('kind', item['kind'])
        if kind not in {'text', 'link'} and item['kind'] != 'file':
            raise FavoriteError('文字收藏仅支持文本或网址')
        fields = self._fields(payload, kind)
        affected = self.db.execute_update(
            update(PersonalFavorite_table).values(
                title=bindparam('p0'),
                content=bindparam('p1'),
                url=bindparam('p2'),
                kind=bindparam('p3'),
            ).where(
                and_(
                    PersonalFavorite_table.c.id == bindparam('p4'),
                    PersonalFavorite_table.c.username == bindparam('p5'),
                ),
            ),
            (fields['title'], fields['content'], fields['url'], kind, item_id, username),
        )
        if not affected:
            if self.db.last_error:
                raise FavoriteError('收藏保存失败，请稍后重试', 503)
            self.get(username, item_id)
        return {**item, **fields, 'kind': kind}

    def set_pinned(self, username, item_id, pinned):
        if not isinstance(pinned, bool):
            raise FavoriteError('置顶状态必须是布尔值')
        item = self.get(username, item_id)
        affected = self.db.execute_update(
            update(PersonalFavorite_table).where(
                PersonalFavorite_table.c.id == item_id,
                PersonalFavorite_table.c.username == username,
            ).values(pinned=int(pinned)), (),
        )
        if not affected:
            if self.db.last_error:
                raise FavoriteError('置顶状态保存失败，请稍后重试', 503)
            self.get(username, item_id)
        return {**item, 'pinned': int(pinned)}

    def file_path(self, username, item_id):
        item = self.get(username, item_id)
        if item['kind'] != 'file':
            raise FavoriteError('该收藏不是文件', 404)
        return self._existing_attachment(self.root / item_id)

    def file_for_viewer(self, username, item_id, is_admin=False):
        self._validate_id(item_id)
        favorite = PersonalFavorite_table
        statement = select(favorite.c.filename).where(favorite.c.id == item_id, favorite.c.kind == 'file')
        if not is_admin:
            statement = statement.where(favorite.c.username == username)
        rows = self._query(statement, ())
        if not rows:
            raise FavoriteError('收藏文件不存在', 404)
        return rows[0]['filename'], self._existing_attachment(self.root / item_id)

    @staticmethod
    def _existing_attachment(path):
        if not path.is_file():
            raise FavoriteError('收藏文件不存在', 404)
        return path

    def delete(self, username, item_id):
        item = self.get(username, item_id)
        if not self.db.execute_update(delete(PersonalFavorite_table).where(and_((PersonalFavorite_table.c.id == bindparam('p0')), (PersonalFavorite_table.c.username == bindparam('p1')))), (item_id, username)):
            raise FavoriteError('收藏删除失败，请刷新后重试', 503)
        cleanup_pending = False
        if item['kind'] == 'file':
            try:
                self._remove_attachment(self.root / item_id)
            except OSError:
                logger.warning('个人收藏附件清理失败: %s', item_id, exc_info=True)
                cleanup_pending = True
        return {'file_cleanup_pending': cleanup_pending}
