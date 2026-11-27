"""Application credentials and short-lived tickets for embedded conversations."""

import base64
import hashlib
import hmac
import json
import secrets
import time

from config import config
from models.manager.async_settings import save_setting
from models.chat.embed_applications import SETTING_KEY

ACCESS_TTL = 300


def credential_hash(value):
    return hashlib.sha256(value.encode('utf-8')).hexdigest()


async def change_credential(app_id, action):
    if action not in ('issue', 'revoke'):
        raise ValueError('无效的嵌入应用凭据操作')
    issued = secrets.token_urlsafe(36) if action == 'issue' else None

    def normalize(current, _patch):
        apps = dict(current.get('apps') or {})
        old = apps.get(app_id)
        if not old or old.get('deleted'):
            raise ValueError('应用不存在')
        app = {**old}
        if issued:
            if not app.get('enabled') or not app.get('origin'):
                raise ValueError('应用必须启用并配置宿主来源')
            app['credential_hash'] = credential_hash(issued)
        else:
            app.pop('credential_hash', None)
        apps[app_id] = app
        return {'apps': apps}

    await save_setting(SETTING_KEY, {}, defaults={'apps': {}}, normalize=normalize)
    return issued


def _signature(payload, application):
    hashed = application.get('credential_hash', '')
    scope = f'myai:embed:v1:{application["app_id"]}:{application.get("origin", "")}:{hashed}:'
    key = base64.b64decode(config.CONFIG_MASTER_KEY, altchars=b'-_', validate=True)
    return hmac.digest(key, scope.encode() + payload.encode('ascii'), 'sha256').hex()


def issue_ticket(application, namecode, credential, *, now=None):
    expected = application.get('credential_hash')
    if not expected or not hmac.compare_digest(expected, credential_hash(credential)):
        raise PermissionError('应用凭据无效或已撤销')
    expires = int(time.time() if now is None else now) + ACCESS_TTL
    payload = base64.urlsafe_b64encode(json.dumps([namecode, expires], separators=(',', ':')).encode()).decode().rstrip('=')
    return f'{payload}.{_signature(payload, application)}', expires


def valid_ticket(ticket, application, namecode, *, now=None):
    if not application.get('credential_hash') or not isinstance(ticket, str) or len(ticket) > 512:
        return False
    try:
        payload, signature = ticket.split('.', 1)
        if not hmac.compare_digest(signature, _signature(payload, application)):
            return False
        owner, expires = json.loads(base64.urlsafe_b64decode(payload + '=' * (-len(payload) % 4)))
        current = int(time.time() if now is None else now)
        return owner == namecode and type(expires) is int and current < expires <= current + ACCESS_TTL
    except (ValueError, TypeError):
        return False
