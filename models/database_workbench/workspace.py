"""Account-owned SQL drafts, durable in the existing runtime settings table."""
import hashlib
import json
import re

from models.manager.settings import load_setting, save_setting


def _key(username):
    return 'database-workbench:' + hashlib.sha256(username.encode('utf-8')).hexdigest()


def _valid_database(value):
    return isinstance(value, str) and bool(re.fullmatch(r'[0-9a-f]{32}', value))


def load_workspace(username, database, *, settings_loader=None):
    if not _valid_database(database):
        raise ValueError('数据库类型无效')
    settings = (settings_loader or load_setting)(_key(username)) or {}
    workspaces = settings.get('workspaces')
    if isinstance(workspaces, dict) and database in workspaces:
        return workspaces[database]
    legacy = settings.get('workspace')
    return legacy if isinstance(legacy, dict) and legacy.get('database') == database else None


def load_last_database(username, *, settings_loader=None):
    settings = (settings_loader or load_setting)(_key(username)) or {}
    database = settings.get('lastDatabase')
    if _valid_database(database):
        return database
    legacy = settings.get('workspace')
    if isinstance(legacy, dict) and _valid_database(legacy.get('database')):
        return legacy['database']
    return None


def save_workspace(username, payload, *, settings_loader=None, settings_saver=None):
    queries = payload.get('queries')
    if not _valid_database(payload.get('database')):
        raise ValueError('数据库类型无效')
    if not isinstance(queries, list) or not 1 <= len(queries) <= 100:
        raise ValueError('查询页数量须为 1 至 100')
    cleaned = []
    ids = set()
    for query in queries:
        if not isinstance(query, dict):
            raise ValueError('查询页格式无效')
        ident, name, sql = query.get('id'), query.get('name'), query.get('sql')
        pinned = query.get('pinned', False)
        if type(ident) is not int or not 1 <= ident <= 9007199254740991 or ident in ids:
            raise ValueError('查询页编号无效或重复')
        if not isinstance(name, str) or not 1 <= len(name) <= 100 or not isinstance(sql, str):
            raise ValueError('查询页名称或 SQL 格式无效')
        if type(pinned) is not bool:
            raise ValueError('查询页置顶状态无效')
        ids.add(ident)
        cleaned.append({'id': ident, 'name': name, 'sql': sql, 'pinned': pinned})
    if type(payload.get('activeId')) is not int or payload['activeId'] not in ids:
        raise ValueError('当前查询页无效')
    workspace = {'database': payload['database'], 'queries': cleaned, 'activeId': payload['activeId']}
    if len(json.dumps(workspace, ensure_ascii=False).encode('utf-8')) > 512000:
        raise ValueError('SQL 草稿总大小不能超过 500 KB')
    key = _key(username)
    settings = (settings_loader or load_setting)(key) or {}
    workspaces = settings.get('workspaces')
    workspaces = dict(workspaces) if isinstance(workspaces, dict) else {}
    legacy = settings.get('workspace')
    if isinstance(legacy, dict) and _valid_database(legacy.get('database')):
        workspaces.setdefault(legacy['database'], legacy)
    workspaces[payload['database']] = workspace
    settings.pop('workspace', None)
    settings['workspaces'] = workspaces
    settings['lastDatabase'] = payload['database']
    (settings_saver or save_setting)(key, settings)
    return workspace
