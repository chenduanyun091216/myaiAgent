"""Account-scoped Manager quick-access shortcuts."""

import json

from sqlalchemy import insert, select, update

from client.orm_client import ORMClient
from models.manager.entities import QuickAccess


QuickAccess_table = QuickAccess.__table__
MAX_ITEMS = 6
ACTIVITY_TAB = '__activity__'
ALLOWED_ITEMS = {
    ('chat', None), ('workflow', None), ('agent-studio', None),
    ('template', None), ('knowledge-base', None), ('vector', None), ('files', None),
    ('data-distribution', 'query'), ('data-distribution', 'integration'),
    ('data-distribution', 'import'), ('data-distribution', 'scheduler'),
    ('data-distribution', 'sql2api'), ('common-tools', 'database'),
    ('common-tools', 'aes'),
    ('common-tools', 'json'), ('common-tools', 'compare'),
    ('common-tools', 'python'),
    ('tools', 'help'), ('tools', 'docs'), ('tools', 'custom'),
    ('app-config', None), ('runtime-logs', None), ('users', None),
    ('users', ACTIVITY_TAB),
}
ADMIN_ONLY_ITEMS = {('app-config', None), ('runtime-logs', None), ('users', None), ('users', ACTIVITY_TAB)}


class QuickAccessError(ValueError):
    pass


class QuickAccessService:
    def __init__(self, mysql_client=None):
        self.db = mysql_client or ORMClient()

    def init_table(self):
        if not self.db.ensure_table_exists(QuickAccess):
            raise RuntimeError('初始化快捷收藏表失败')

    @staticmethod
    def _normalize(items, is_admin=False):
        if not isinstance(items, list) or len(items) > MAX_ITEMS:
            raise QuickAccessError('快捷收藏格式无效，最多保存 6 项')
        normalized = []
        seen = set()
        for item in items:
            if not isinstance(item, dict):
                raise QuickAccessError('快捷收藏格式无效')
            view = item.get('view')
            tab = item.get('tab') or None
            # Ignore the retired whole-page card in stored data and older clients.
            if view == 'tools' and tab is None:
                continue
            if view == 'help' and tab is None:
                view, tab = 'tools', 'help'
            if (not isinstance(view, str) or (tab is not None and not isinstance(tab, str))
                    or (view, tab) not in ALLOWED_ITEMS
                    or ((view, tab) in ADMIN_ONLY_ITEMS and not is_admin)):
                raise QuickAccessError('快捷收藏页面无效')
            if (view, tab) in seen:
                raise QuickAccessError('快捷收藏不能重复')
            seen.add((view, tab))
            normalized.append({'id': f'{view}:{tab or ""}', 'title': view, 'view': view, 'tab': tab})
        return normalized

    def load(self, username, is_admin=False):
        self.init_table()
        rows = self.db.execute_query(select(QuickAccess_table.c.items_json).where(QuickAccess_table.c.username == username), ())
        if not rows:
            return []
        try:
            items = json.loads(rows[0]['items_json'])
            if isinstance(items, list):
                items = [item for item in items
                         if not isinstance(item, dict) or item.get('view') != 'database-workbench']
            return self._normalize(items, is_admin)
        except (TypeError, json.JSONDecodeError, QuickAccessError):
            return []

    def save(self, username, items, is_admin=False):
        normalized = self._normalize(items, is_admin)
        self.init_table()
        values = {'username': username, 'items_json': json.dumps(normalized, ensure_ascii=False, separators=(',', ':'))}
        exists = self.db.execute_query(select(QuickAccess_table.c.username).where(QuickAccess_table.c.username == username), ())
        if exists:
            self.db.execute_update(update(QuickAccess_table).where(QuickAccess_table.c.username == username).values(items_json=values['items_json']), ())
        else:
            inserted = self.db.execute_update(insert(QuickAccess_table).values(**values), ())
            if not inserted:
                # A concurrent first save may have created the row after our update.
                raced = self.db.execute_query(select(QuickAccess_table.c.username).where(QuickAccess_table.c.username == username), ())
                if raced:
                    self.db.execute_update(update(QuickAccess_table).where(QuickAccess_table.c.username == username).values(items_json=values['items_json']), ())
                else:
                    raise RuntimeError('保存快捷收藏失败')
        return normalized
