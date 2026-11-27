"""Persistent registry for applications allowed to use embedded chat."""

import re

from models.manager.async_settings import load_setting, save_setting

SETTING_KEY = 'myai:chat:embed:applications'
APP_ID_PATTERN = re.compile(r'[A-Za-z0-9][A-Za-z0-9_-]{0,39}')
APP_NAME_PATTERN = re.compile(r'[^\x00-\x1f]{1,100}')
DEFAULT_CHAT_MODE = 'llm'
_CHAT_MODES = ('llm', 'search', 'search_sql')
_INTERNAL_TABLES = frozenset({
    'myai_chat_session', 'myai_chat_user_session', 'myai_chat_message',
    'myai_chat_embed_session', 'myai_chat_embed_message', 'myai_runtime_config',
})


def is_embedded_sql_table(name):
    return (isinstance(name, str) and bool(name) and '*' not in name and '%' not in name
            and name.casefold() not in _INTERNAL_TABLES)


def resolve_embedded_sql_tables(rules, available_tables):
    """Resolve saved rules to exact business tables before granting access."""
    from agent.sql_scope import parse_scope_pattern as _parse_scope_pattern, table_matches as _table_matches

    business_tables = [name for name in available_tables if is_embedded_sql_table(name)]
    selected = {}
    for rule in rules:
        spec = _parse_scope_pattern(rule)
        matches = [name for name in business_tables if _table_matches(name, spec)]
        if not matches:
            raise ValueError(f'数据库表不存在或未匹配到可授权的业务表：{rule}')
        selected.update(dict.fromkeys(matches))
    return list(selected)


async def load_applications():
    value = await load_setting(SETTING_KEY)
    apps = value.get('apps', {}) if isinstance(value, dict) else {}
    apps = {key: app for key, app in apps.items()
            if isinstance(app, dict) and not app.get('deleted')} if isinstance(apps, dict) else {}
    return dict(apps)


def _validate_app(app_id, name, origin, sql_tables, collections, origin_validator, default_chat_mode):
    if not isinstance(app_id, str) or not APP_ID_PATTERN.fullmatch(app_id):
        raise ValueError('app_id 只能包含字母、数字、下划线和连字符，且不能以符号开头')
    if not isinstance(name, str) or not APP_NAME_PATTERN.fullmatch(name.strip()):
        raise ValueError('应用名称不能为空且不能超过 100 个字符')
    origin = '' if origin is None else origin
    if isinstance(origin, str):
        origin = origin.strip()
    if origin is not ... and not origin_validator(origin):
        raise ValueError('宿主来源格式无效，请填写协议、主机和端口')
    for value, label in ((sql_tables, '数据库表'), (collections, '向量 collection')):
        if not isinstance(value, list) or any(not isinstance(item, str) or not item.strip() for item in value):
            raise ValueError(f'{label}必须是名称列表')
    if any(not is_embedded_sql_table(name.strip()) for name in sql_tables):
        raise ValueError('嵌入式应用只允许绑定具体业务表，不能绑定会话历史或系统运行配置表')
    if default_chat_mode not in _CHAT_MODES:
        raise ValueError('默认对话模式无效')
    return {
        'app_id': app_id,
        'name': name.strip(),
        'origin': origin,
        'sql_table_scope': list(dict.fromkeys(item.strip() for item in sql_tables)),
        'rag_collection': list(dict.fromkeys(item.strip() for item in collections)),
        'default_chat_mode': default_chat_mode,
        'enabled': True,
    }


async def create_application(app_id, name, origin, sql_tables, collections, origin_validator, *,
                             default_chat_mode=DEFAULT_CHAT_MODE, sql_table_rules=None, sql_data_source_id=None):
    app = _validate_app(app_id, name, origin, sql_tables, collections, origin_validator, default_chat_mode)
    app['sql_data_source_id'] = sql_data_source_id
    if sql_table_rules is not None:
        app['sql_table_rules'] = sql_table_rules

    def normalize(current, patch):
        apps = dict(current.get('apps') or {})
        if app_id in apps:
            raise ValueError('app_id 已存在，应用编号不能重复使用')
        apps[app_id] = app
        return {'apps': apps}

    await save_setting(SETTING_KEY, {'create': app_id}, defaults={'apps': {}}, normalize=normalize)
    return app


async def update_application(app_id, name, origin, sql_tables, collections, enabled, origin_validator, *,
                             default_chat_mode=..., sql_table_rules=None, sql_data_source_id=None):
    mode = DEFAULT_CHAT_MODE if default_chat_mode is ... else default_chat_mode
    app = _validate_app(app_id, name, origin,
                        sql_tables, collections, origin_validator, mode)
    if type(enabled) is not bool:
        raise ValueError('enabled 必须是布尔值')
    app['enabled'] = enabled
    app['sql_data_source_id'] = sql_data_source_id
    if sql_table_rules is not None:
        app['sql_table_rules'] = sql_table_rules

    def normalize(current, patch):
        apps = dict(current.get('apps') or {})
        previous = apps.get(app_id)
        if not isinstance(previous, dict) or previous.get('deleted'):
            raise ValueError('应用不存在')
        if origin is ...:
            app['origin'] = previous.get('origin', '')
        if previous.get('credential_hash'):
            app['credential_hash'] = previous['credential_hash']
        if default_chat_mode is ...:
            app['default_chat_mode'] = previous.get('default_chat_mode', DEFAULT_CHAT_MODE)
        apps[app_id] = app
        return {'apps': apps}

    await save_setting(SETTING_KEY, {'update': app_id}, defaults={'apps': {}}, normalize=normalize)
    return app


async def delete_application(app_id):
    def normalize(current, patch):
        apps = dict(current.get('apps') or {})
        app = apps.get(app_id)
        if not isinstance(app, dict) or app.get('deleted'):
            raise ValueError('应用不存在')
        # Keep this number reserved so a new application cannot inherit old history.
        apps[app_id] = {'deleted': True}
        return {'apps': apps}

    await save_setting(SETTING_KEY, {'delete': app_id}, defaults={'apps': {}}, normalize=normalize)
