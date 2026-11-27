"""Authenticate scoped workflow-to-API calls within this installation."""

import base64
import hashlib
import hmac
import json
import time

from config import config


WORKFLOW_INTERNAL_HEADER = b'x-myai-workflow-internal'
_TOKEN_TTL = 60
_PERMISSIONS = {
    'workflows': 'workflow', 'template': 'template', 'templates': 'template', 'sessions': 'chat',
    'chromadb': 'vector', 'redis': 'vector',
}


def workflow_api_permission(path):
    if not path.startswith('/myai/apijson/'):
        return None
    return _PERMISSIONS.get(path.removeprefix('/myai/apijson/').split('/', 1)[0])


def _signature(payload):
    key = str(config.MANAGER_SESSION_SECRET).encode('utf-8')
    return hmac.new(key, b'myai-workflow-internal-v1:' + payload.encode('ascii'), hashlib.sha256).hexdigest()


def workflow_internal_token(username, path, method):
    if not isinstance(username, str) or not username or not workflow_api_permission(path):
        raise ValueError('工作流内部接口需要授权的运行用户和保留的业务入口')
    claims = [username, path, method.upper(), int(time.time()) + _TOKEN_TTL]
    payload = base64.urlsafe_b64encode(json.dumps(claims, separators=(',', ':')).encode()).decode().rstrip('=')
    return f'{payload}.{_signature(payload)}'


def workflow_internal_identity(scope):
    path = scope.get('path', '')
    if scope.get('type') != 'http' or not workflow_api_permission(path):
        return None
    tokens = [value for name, value in scope.get('headers', []) if name.lower() == WORKFLOW_INTERNAL_HEADER]
    if len(tokens) != 1 or len(tokens[0]) > 1024:
        return None
    try:
        payload, signature = tokens[0].decode('ascii').split('.', 1)
        if not hmac.compare_digest(signature, _signature(payload)):
            return None
        user, target, method, expires = json.loads(base64.urlsafe_b64decode(payload + '=' * (-len(payload) % 4)))
        if target == path and method == scope.get('method') and 0 < expires - int(time.time()) <= _TOKEN_TTL:
            return user
    except (ValueError, TypeError):
        return None
    return None


def is_workflow_internal_request(scope):
    return bool(workflow_internal_identity(scope))


def workflow_internal_user(request):
    state = request.scope.setdefault('state', {})
    if state.get('workflow_internal_user_checked'):
        return state.get('workflow_internal_user')
    username = state.get('workflow_internal_identity') or workflow_internal_identity(request.scope)
    if not username:
        return None
    from models.manager.users import ManagerUserService
    from utils.manager_auth import manager_user_has_permission

    user = ManagerUserService().get_user(username)
    if not manager_user_has_permission(user, workflow_api_permission(request.url.path)):
        user = None
    state.update(workflow_internal_user_checked=True, workflow_internal_user=user, manager_user=user)
    return user
