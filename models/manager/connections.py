"""Versioned configuration backed by MySQL and installation-key encryption."""

import base64
import json
import os
import re
from dataclasses import dataclass, field
from urllib.parse import urlsplit
from uuid import uuid4

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from sqlalchemy import select

from config import config
from models.manager.connection_entities import DataSource, ModelConnection
from models.manager.settings import RuntimeSetting
from models.storage.database import get_database, insert_missing

_ENTITIES = {'model': ModelConnection, 'data-source': DataSource}
_MODEL_ROLES = {'chat', 'agent', 'nl2sql'}
_DEFAULTS_KEY = 'myai:connections:model-defaults'
_IDENTIFIER = re.compile(r'[A-Za-z0-9_$][A-Za-z0-9_$-]{0,63}')
_DATA_USES = {'query', 'integration-read', 'integration-write', 'import', 'scheduler', 'sql2api',
              'agent', 'nl2sql', 'vector', 'workflow-read', 'workflow-write', 'workbench-write', 'scheduler-write'}


class ConnectionReferenced(ValueError):
    def __init__(self, references):
        super().__init__('此连接仍在使用，请先解除引用')
        self.references = references


class ConnectionConflict(ValueError):
    pass


@dataclass(frozen=True)
class Connection:
    id: str
    name: str
    version: int
    settings: dict = field(repr=False)
    secret: str = field(repr=False)


def _cipher():
    try:
        key = base64.b64decode(config.CONFIG_MASTER_KEY, altchars=b'-_', validate=True)
        if len(key) != 32:
            raise ValueError
    except (TypeError, ValueError):
        raise RuntimeError('MYAI_CONFIG_MASTER_KEY 必须是 Base64 编码的 32 字节密钥') from None
    return AESGCM(key)


def _encrypt(kind, connection_id, secret):
    nonce = os.urandom(12)
    aad = f'myai:{kind}:{connection_id}'.encode()
    return base64.b64encode(nonce + _cipher().encrypt(nonce, secret.encode(), aad)).decode()


def _decrypt(kind, row):
    if not row.credential:
        return ''
    try:
        payload = base64.b64decode(row.credential, validate=True)
        aad = f'myai:{kind}:{row.id}'.encode()
        return _cipher().decrypt(payload[:12], payload[12:], aad).decode()
    except (ValueError, InvalidTag):
        raise RuntimeError('无法读取连接凭据，请确认安装密钥并轮换凭据') from None


def _required(value, label, limit):
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > limit:
        raise ValueError(f'{label}必填，最长 {limit} 个字符')
    return value.strip()


def _strings(value, label):
    if not isinstance(value, list) or len(value) > 200 or any(
            not isinstance(item, str) or not item.strip() or len(item.strip()) > 120 for item in value):
        raise ValueError(f'{label}须为有效的字符串列表')
    return list(dict.fromkeys(item.strip() for item in value))


def _model_settings(value):
    base_url = _required(value.get('base_url'), 'Base URL', 500).rstrip('/')
    parsed = urlsplit(base_url)
    if (parsed.scheme not in {'http', 'https'} or not parsed.hostname or parsed.username is not None
            or parsed.password is not None or parsed.query or parsed.fragment):
        raise ValueError('Base URL 必须是无凭据、无查询参数的 HTTP 或 HTTPS 地址')
    provider = value.get('provider')
    if provider not in ('deepseek', 'openai-compatible'):
        raise ValueError('请选择支持的模型协议')
    thinking = value.get('thinking', 'disabled')
    if thinking not in ('disabled', 'low', 'high', 'max') or (provider != 'deepseek' and thinking != 'disabled'):
        raise ValueError('当前模型协议不支持所选思考模式')
    return {
        'provider': provider, 'base_url': base_url,
        'model': _required(value.get('model'), '模型 ID', 150),
        'text': True, 'vision': value.get('vision') is True, 'tools': value.get('tools') is True,
        'files': _strings(value.get('files', []), '原生文件类型'), 'thinking': thinking,
    }


def _source_settings(value):
    schema = _required(value.get('schema'), '数据库', 64)
    host = _required(value.get('host'), 'MySQL 主机', 253)
    if not _IDENTIFIER.fullmatch(schema):
        raise ValueError('数据库名称无效')
    if schema.lower() in {'mysql', 'sys', 'performance_schema', 'information_schema', config.MYSQL_DATABASE.lower()}:
        raise ValueError('请选择专用业务库')
    port = value.get('port', 3306)
    if type(port) is not int or not 1 <= port <= 65535:
        raise ValueError('MySQL 端口无效')
    purposes = _strings(value.get('purposes', []), '用途')
    if not purposes or not set(purposes) <= _DATA_USES:
        raise ValueError('请选择有效的数据源用途')
    tables = _strings(value.get('tables', []), '授权表')
    if not tables or any(not _IDENTIFIER.fullmatch(item) for item in tables):
        raise ValueError('请填写允许访问的业务表名')
    return {
        'type': 'mysql', 'schema': schema, 'host': host, 'port': port,
        'username': _required(value.get('username'), 'MySQL 用户', 128),
        'purposes': purposes, 'tables': tables,
        'users': _strings(value.get('users', []), '允许的用户名'),
        'roles': _strings(value.get('roles', []), '允许的角色 ID'),
    }


def _public(row):
    return {'id': row.id, 'name': row.name, 'version': row.version, 'enabled': row.enabled,
            'credential_configured': bool(row.credential), **row.settings}


def list_connections(kind):
    entity = _ENTITIES[kind]
    with get_database().transaction() as session:
        rows = session.scalars(select(entity).order_by(entity.name, entity.id))
        result = {'items': [_public(row) for row in rows]}
        if kind == 'model':
            defaults = session.get(RuntimeSetting, _DEFAULTS_KEY)
            result['defaults'] = json.loads(defaults.value_json) if defaults else {}
    return result


def inspect_references(kind, connection_id):
    from models.manager.connection_references import connection_references

    with get_database().transaction() as session:
        if not connection_id or not session.get(_ENTITIES[kind], connection_id):
            raise ValueError('连接不存在')
        return connection_references(session, kind, connection_id)


def _require_unused(session, kind, connection_id):
    from models.manager.connection_references import connection_references

    if references := connection_references(session, kind, connection_id):
        raise ConnectionReferenced(references)


def delete_connection(kind, connection_id, version):
    with get_database().transaction() as session:
        row = session.get(_ENTITIES[kind], connection_id, with_for_update=True)
        if not row or type(version) is not int or version != row.version:
            raise ConnectionConflict('配置已变更，请刷新后重试')
        if row.enabled:
            raise ValueError('请先停用连接，再删除')
        _require_unused(session, kind, connection_id)
        session.delete(row)


def list_user_models(role):
    if role not in _MODEL_ROLES:
        raise ValueError('无效的模型用途')
    with get_database().transaction() as session:
        rows = session.scalars(select(ModelConnection).where(ModelConnection.enabled.is_(True)).order_by(ModelConnection.name))
        key = 'tools_verified' if role == 'agent' else 'text_verified'
        return [{'id': row.id, 'name': row.name} for row in rows if row.settings.get(key)]


def save_connection(kind, fields):
    entity = _ENTITIES[kind]
    connection_id = fields.get('id')
    with get_database().transaction() as session:
        row = None
        if connection_id:
            row = session.scalar(select(entity).where(entity.id == connection_id).with_for_update())
            if row is None or type(fields.get('version')) is not int or fields['version'] != row.version:
                raise ConnectionConflict('配置已变更，请刷新后重试')
        values = {**(row.settings if row else {}), **fields}
        settings = _model_settings(values) if kind == 'model' else _source_settings(values)
        if kind == 'data-source' and row and any(settings[key] != row.settings[key] for key in ('host', 'port', 'schema')):
            raise ValueError('写入目标变更需要新建数据源并重新绑定')
        name = _required(fields.get('name', row.name if row else ''), '名称', 100)
        secret = fields.get('secret', '')
        if not isinstance(secret, str) or len(secret) > 4096:
            raise ValueError('连接凭据无效')
        enabled = fields.get('enabled', row.enabled if row else True)
        if type(enabled) is not bool:
            raise ValueError('启用状态无效')
        clear = fields.get('clear_credential') is True
        if clear and secret:
            raise ValueError('请分别执行清除或轮换凭据')
        connection_id = row.id if row else uuid4().hex
        credential = _encrypt(kind, connection_id, secret) if secret else (row.credential if row else '')
        if kind == 'model' and row and not clear and not secret and all(
                row.settings.get(key) == value for key, value in settings.items()):
            settings.update({key: value for key, value in row.settings.items() if key.endswith('_verified')})
        if clear:
            if row:
                _require_unused(session, kind, row.id)
            enabled, credential = False, ''
        if enabled and not credential:
            raise ValueError('启用连接前须保存凭据')
        if row is None:
            row = entity(id=connection_id, version=0)
            session.add(row)
        row.name, row.settings, row.enabled, row.credential = name, settings, enabled, credential
        row.version += 1
        return _public(row)


def _snapshot(kind, row):
    return Connection(row.id, row.name, row.version, dict(row.settings), _decrypt(kind, row))


def resolve_model(connection_id=None, *, role='chat'):
    if role not in _MODEL_ROLES:
        raise ValueError('无效的模型用途')
    with get_database().transaction() as session:
        if not connection_id:
            defaults = session.get(RuntimeSetting, _DEFAULTS_KEY)
            connection_id = json.loads(defaults.value_json).get(role) if defaults else None
        row = session.get(ModelConnection, connection_id) if connection_id else None
        if row is None or not row.enabled:
            raise ValueError('此功能尚未配置可用模型，请到系统配置检查连接')
        if role == 'agent' and not (row.settings.get('tools') and row.settings.get('tools_verified')):
            raise ValueError('Agent 需要已通过工具调用测试的模型')
        return _snapshot('model', row)


def set_model_default(role, connection_id, version):
    if role not in _MODEL_ROLES:
        raise ValueError('无效的模型用途')
    with get_database().transaction() as session:
        insert_missing(session, RuntimeSetting, {'key': _DEFAULTS_KEY, 'value_json': '{}', 'revision': 0})
        defaults = session.scalar(select(RuntimeSetting).where(RuntimeSetting.key == _DEFAULTS_KEY).with_for_update())
        row = session.get(ModelConnection, connection_id, with_for_update=True)
        if not row or row.version != version or not row.enabled:
            raise ConnectionConflict('连接状态已变更，请刷新后重试')
        needed = 'tools_verified' if role == 'agent' else 'text_verified'
        if row.settings.get(needed) is not True:
            raise ValueError('请先完成所需的模型能力测试')
        defaults.value_json = json.dumps({**json.loads(defaults.value_json), role: connection_id})
        defaults.revision += 1


def resolve_data_source(connection_id, *, user, purpose):
    with get_database().transaction() as session:
        row = session.get(DataSource, connection_id) if connection_id else None
        if row is None or not row.enabled:
            raise ValueError('数据源未配置或已停用')
        if purpose not in row.settings['purposes']:
            raise PermissionError('数据源未授予所需用途')
        if not user or user.get('status') != 'approved':
            raise PermissionError('数据源需要有效的执行身份')
        if (not user.get('is_admin') and user.get('username') not in row.settings['users']
                and str(user.get('role_id')) not in row.settings['roles']):
            raise PermissionError('当前账号无权使用该数据源')
        return _snapshot('data-source', row)


def resolve_application_source(application):
    from dataclasses import replace

    source_id = application.get('sql_data_source_id') if application.get('enabled') is True else None
    with get_database().transaction() as session:
        row = session.get(DataSource, source_id) if source_id else None
        if not row or not row.enabled or 'nl2sql' not in row.settings['purposes']:
            raise ValueError('嵌入应用的查询数据源未配置或已停用')
        scope = set(application.get('sql_table_scope') or [])
        allowed = [table for table in row.settings['tables'] if table in scope]
        if not allowed:
            raise PermissionError('嵌入应用当前没有可用的业务表')
        source = _snapshot('data-source', row)
        return replace(source, settings={**source.settings, 'tables': allowed})


def inspect_connection(kind, connection_id, *, version):
    with get_database().transaction() as session:
        row = session.get(_ENTITIES[kind], connection_id)
        if not row or row.version != version:
            raise ConnectionConflict('配置已变更，请刷新后重试')
        if not row.credential:
            raise ValueError('请先保存连接凭据')
        return _snapshot(kind, row)


def record_model_test(connection, capability):
    with get_database().transaction() as session:
        row = session.get(ModelConnection, connection.id, with_for_update=True)
        if not row or row.version != connection.version:
            raise ConnectionConflict('测试期间配置已变更，请重新测试')
        row.settings = {**row.settings, capability + '_verified': True}
        row.version += 1


def clear_model_default(role, expected_id):
    if role not in _MODEL_ROLES:
        raise ValueError('无效的模型用途')
    with get_database().transaction() as session:
        row = session.get(RuntimeSetting, _DEFAULTS_KEY, with_for_update=True)
        values = json.loads(row.value_json) if row else {}
        if values.get(role) != expected_id:
            raise ConnectionConflict('默认连接已变更，请刷新后重试')
        if role in values:
            values.pop(role)
            row.value_json = json.dumps(values)
            row.revision += 1


def list_user_sources(user, purpose):
    if not user or user.get('status') != 'approved':
        return []
    with get_database().transaction() as session:
        rows = session.scalars(select(DataSource).where(DataSource.enabled.is_(True)).order_by(DataSource.name))
        return [{'id': row.id, 'name': row.name} for row in rows if purpose in row.settings['purposes']
                and (user.get('is_admin') or user.get('username') in row.settings['users']
                     or str(user.get('role_id')) in row.settings['roles'])]
