"""SQL-backed API definitions, ownership, immutable publication and execution."""
import copy
import hashlib
import hmac
import secrets
import re
import uuid
from datetime import datetime, timezone

from client.sql2api_client import aquery
from models.sql2api.repository import Repository, AsyncRepository
from models.sql2api.sql import prepare


class NotFound(ValueError):
    pass


class Forbidden(ValueError):
    pass


def _text(value, name, maximum):
    if not isinstance(value, str) or not value.strip() or len(value.strip()) > maximum:
        raise ValueError(f'{name}不能为空且不能超过 {maximum} 字符')
    return value.strip()


def definition(payload):
    if not isinstance(payload, dict):
        raise ValueError('接口定义必须是对象')
    name = _text(payload.get('name'), '接口名称', 100)
    method = str(payload.get('method', '')).upper()
    if method not in {'GET', 'POST', 'PUT', 'PATCH', 'DELETE'}:
        raise ValueError('不支持的请求方式')
    path = _text(payload.get('path'), '接口路由', 200)
    path = '/' + path.lstrip('/')
    if not re.fullmatch(r'(?:/[A-Za-z0-9_-]+)+', path):
        raise ValueError('路由仅支持英文、数字、下划线、短横线和 / 分隔符')
    database = payload.get('db') or 'mysql'
    source_id = payload.get('data_source_id')
    if database != 'mysql' or not isinstance(source_id, str) or not re.fullmatch(r'[0-9a-f]{32}', source_id):
        raise ValueError('请选择有效的 MySQL 业务数据源')
    sql = payload.get('sql')
    names, _, _ = prepare(sql, database)
    params = payload.get('params', {})
    if not isinstance(params, dict):
        raise ValueError('入参描述格式错误')
    # Test values are deliberately not persisted in interface definitions.
    if any(not isinstance(params.get(key, {}), dict) for key in names):
        raise ValueError('参数描述必须是对象')
    inputs = {key: {'description': str(params.get(key, {}).get('description', ''))[:500]} for key in names}
    outputs = payload.get('outputs', [])
    if not isinstance(outputs, list) or len(outputs) > 500 or any(not isinstance(item, dict) for item in outputs):
        raise ValueError('输出字段格式错误或超过 500 个字段')
    outputs = [{'name': _text(item.get('name'), '输出字段', 200), 'type': str(item.get('type', ''))[:100],
                'description': str(item.get('description', ''))[:500]} for item in outputs if isinstance(item, dict)]
    return {'name': name, 'method': method, 'path': path, 'db': database, 'data_source_id': source_id, 'sql': sql, 'params': inputs, 'outputs': outputs}


class Service:
    def __init__(self, repository=None, executor=None):
        self.repository = repository or Repository()
        self.executor = executor

    @staticmethod
    def _owned(folder, user):
        if not user.get('is_admin') and folder['owner'] != user['username']:
            raise Forbidden('只能修改自己创建的目录和接口')

    @staticmethod
    def _folder(catalog, folder_id):
        folder = next((item for item in catalog['folders'] if item['id'] == folder_id), None)
        if folder is None:
            raise NotFound('目录不存在')
        return folder

    @staticmethod
    def _api(folder, api_id):
        item = next((item for item in folder['apis'] if item['id'] == api_id), None)
        if item is None:
            raise NotFound('接口不存在')
        return item

    @staticmethod
    def _snapshot(catalog, revision, user):
        folders = copy.deepcopy(catalog['folders'])
        for folder in folders:
            for item in folder['apis']:
                item['credential_configured'] = bool(item.pop('credential_hash', None))
        return {'folders': folders, 'revision': revision}

    def list(self, user):
        return self._snapshot(*self.repository.read(), user)

    def change(self, user, payload, reserved=()):
        catalog, revision = self.repository.change(payload.get('revision'), self._change_mutator(user, payload, reserved))
        return self._snapshot(catalog, revision, user)

    def _change_mutator(self, user, payload, reserved, credential_hash=None):
        action = payload.get('action')
        def update(catalog):
            if action == 'create-folder':
                name = _text(payload.get('name'), '目录名称', 80)
                prefix = str(payload.get('prefix', '')).strip().lower()
                if not re.fullmatch(r'[a-z][a-z0-9_]{0,63}', prefix) or prefix in reserved:
                    raise ValueError('前缀须以英文字母开头，且不能占用系统路由')
                if any(folder['prefix'] == prefix for folder in catalog['folders']):
                    raise ValueError('英文路由前缀已存在；请在目录中按前缀搜索，若无结果则可能被其他账号占用，请换用其他前缀')
                catalog['folders'].append({'id': uuid.uuid4().hex, 'name': name, 'prefix': prefix,
                                           'owner': user['username'], 'apis': []})
                return
            folder = self._folder(catalog, payload.get('folder_id'))
            self._owned(folder, user)
            if action == 'delete-folder':
                if folder['apis']:
                    raise ValueError('请先删除目录内的所有接口，再删除目录')
                catalog['folders'].remove(folder)
                return
            if action == 'create-api':
                folder['apis'].append({'id': uuid.uuid4().hex, 'name': '未命名接口', 'method': 'POST', 'path': '',
                                       'db': 'mysql', 'sql': '', 'params': {}, 'outputs': [], 'published': None})
                return
            item = self._api(folder, payload.get('api_id'))
            if action == 'delete-api':
                if item.get('published'):
                    raise ValueError('请先下线接口，再删除')
                folder['apis'].remove(item)
                return
            if action == 'unpublish':
                item['published'] = None
                return
            if action == 'issue-credential':
                if not item.get('published') or not credential_hash:
                    raise ValueError('请先发布接口')
                item['credential_hash'] = credential_hash
                return
            if action == 'revoke-credential':
                item.pop('credential_hash', None)
                return
            if action not in {'save', 'publish'}:
                raise ValueError('不支持的操作')
            draft = definition(payload.get('definition') or {})
            for other_folder in catalog['folders']:
                if other_folder['prefix'] != folder['prefix']:
                    continue
                for other in other_folder['apis']:
                    if other['id'] == item['id']:
                        continue
                    for candidate in (other, other.get('published')):
                        if candidate and (candidate.get('method'), candidate.get('path')) == (draft['method'], draft['path']):
                            raise ValueError('相同请求方式的路由已存在')
            item.update(draft)
            item['updated_at'] = datetime.now(timezone.utc).isoformat()
            if action == 'publish':
                item['published'] = copy.deepcopy(draft)
                item['published_at'] = item['updated_at']
        return update

    def trial(self, user, payload):
        catalog, _ = self.repository.read()
        folder = self._folder(catalog, payload.get('folder_id'))
        self._api(folder, payload.get('api_id'))
        draft = definition(payload.get('definition') or {})
        return self.execute(draft, payload.get('values', {}))

    def execute(self, draft, values):
        _, sql, params = prepare(draft['sql'], draft['db'], values)
        if self.executor is None:
            raise ValueError('SQL2API 执行需要授权的数据源')
        result = self.executor(draft['db'], sql, params)
        descriptions = {item['name']: item['description'] for item in draft.get('outputs', [])}
        for column in result['columns']:
            column['description'] = descriptions.get(column['name'], '')
        return result

    def invoke(self, prefix, path, method, values):
        catalog, _ = self.repository.read()
        for folder in catalog['folders']:
            if folder['prefix'] != prefix:
                continue
            for item in folder['apis']:
                published = item.get('published')
                if published and published['path'] == '/' + path and published['method'] == method:
                    return self.execute(published, values)
        raise NotFound('接口未发布、已下线或请求方式不匹配')


class AsyncService(Service):
    def __init__(self, repository=None, executor=None):
        self.repository = repository or AsyncRepository()
        self.executor = executor or aquery

    async def list(self, user):
        return self._snapshot(*await self.repository.read(), user)

    async def change(self, user, payload, reserved=()):
        from models.manager.connections import resolve_data_source
        from models.storage.business_sql import validate_select
        from utils.async_boundary import call_service

        action = payload.get('action')
        if action in {'save', 'publish'}:
            draft = definition(payload.get('definition') or {})
            source = await call_service(resolve_data_source, draft['data_source_id'], user=user, purpose='sql2api')
            _, normalized, _ = prepare(draft['sql'], 'mysql')
            validate_select(normalized, source)
        token = secrets.token_urlsafe(36) if action == 'issue-credential' else None
        fingerprint = hashlib.sha256(token.encode()).hexdigest() if token else None
        catalog, revision = await self.repository.change(
            payload.get('revision'), self._change_mutator(user, payload, reserved, fingerprint),
        )
        result = self._snapshot(catalog, revision, user)
        if token:
            result['issued_credential'] = token
        return result

    async def trial(self, user, payload):
        catalog, _ = await self.repository.read()
        folder = self._folder(catalog, payload.get('folder_id'))
        self._owned(folder, user)
        self._api(folder, payload.get('api_id'))
        draft = definition(payload.get('definition') or {})
        return await self.execute(draft, payload.get('values', {}), user=user)

    async def execute(self, draft, values, *, user):
        from client.business_mysql import business_mysql
        from models.storage.business_sql import validate_select

        _, normalized, _ = prepare(draft['sql'], 'mysql')
        _, sql, params = prepare(draft['sql'], 'mysql', values)
        async with business_mysql(draft.get('data_source_id'), user=user, purpose='sql2api') as (client, source):
            validate_select(normalized, source)
            result = await self.executor('mysql', sql, params, client=client)
        descriptions = {item['name']: item['description'] for item in draft.get('outputs', [])}
        for column in result['columns']:
            column['description'] = descriptions.get(column['name'], '')
        return result

    async def invoke(self, prefix, path, method, values, *, token):
        from models.manager.users import ManagerUserService
        from utils.manager_auth import manager_user_has_permission

        catalog, _ = await self.repository.read()
        for folder in catalog['folders']:
            if folder['prefix'] != prefix:
                continue
            for item in folder['apis']:
                published = item.get('published')
                if not published or published['path'] != '/' + path or published['method'] != method:
                    continue
                expected = item.get('credential_hash')
                if not expected or not token or not hmac.compare_digest(expected, hashlib.sha256(token.encode()).hexdigest()):
                    raise Forbidden('应用凭据无效或已撤销')
                owner = await ManagerUserService().aget_user(folder['owner'])
                if not manager_user_has_permission(owner, 'data:sql2api'):
                    raise Forbidden('发布者已失去 SQL2API 权限')
                return await self.execute(published, values, user=owner)
        raise NotFound('接口未发布、已下线或请求方式不匹配')
