"""Authenticate an application-scoped embedded conversation."""

import hashlib
import ipaddress
import re
from dataclasses import dataclass
from urllib.parse import urlsplit

from fastapi import HTTPException
from starlette.datastructures import Headers, MutableHeaders
from starlette.responses import JSONResponse

from models.chat.embed_applications import APP_ID_PATTERN
from models.chat.embed_credentials import valid_ticket

PAGE_PREFIX = '/myai/chat-embed'
APP_HEADER = 'x-myai-chat-app'
NAMECODE_HEADER = 'x-myai-chat-namecode'
TICKET_HEADER = 'x-myai-chat-ticket'
TICKET_PARAMETER = 'ticket'
NAMECODE_PATTERN = re.compile(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,63}')
CHAT_API_PATHS = frozenset('/myai/apijson/sessions/' + action for action in (
    'chat', 'chat/stream', 'get', 'user/list', 'user/rename', 'user/pin', 'user/mode', 'user/delete',
))
_PRIVATE_NETWORKS = tuple(ipaddress.ip_network(block) for block in ('10.0.0.0/8', '172.16.0.0/12', '192.168.0.0/16'))


@dataclass(frozen=True)
class EmbedIdentity:
    """The application and participant authenticated by the short-lived ticket."""

    app_id: str
    namecode: str


@dataclass(frozen=True)
class EmbedAccess:
    identity: EmbedIdentity
    application: dict


def valid_embed_origin(value):
    if not isinstance(value, str) or not re.fullmatch(r'https?://(?:[a-z0-9.-]+|\[::1\])(?::[0-9]+)?', value):
        return False
    parsed = urlsplit(value)
    try:
        port = parsed.port
    except ValueError:
        return False
    if not parsed.hostname or port == (443 if parsed.scheme == 'https' else 80):
        return False
    if parsed.scheme == 'https' or parsed.hostname in {'localhost', '127.0.0.1', '::1'}:
        return True
    try:
        address = ipaddress.ip_address(parsed.hostname)
    except ValueError:
        return False
    return any(address in network for network in _PRIVATE_NETWORKS)


def is_chat_embed_page(path):
    if not path.startswith(PAGE_PREFIX + '/'):
        return False
    return bool(APP_ID_PATTERN.fullmatch(path[len(PAGE_PREFIX) + 1:].rstrip('/')))


def embed_crypto_key(credential):
    # Per-request transport key for the existing encrypted chat API wire format.
    return hashlib.sha256(f'myai-chat-embed-v1:{credential}'.encode('ascii')).hexdigest()[:32].encode('ascii')


def is_embed_ticket_path(path):
    prefix, _, suffix = path.removesuffix('/').rpartition('/')
    app_id = prefix.removeprefix('/myai/apijson/chat-embed/')
    return suffix == 'access' and app_id != prefix and bool(APP_ID_PATTERN.fullmatch(app_id))


async def load_embed_application(app_id):
    from models.chat.embed_applications import load_applications

    try:
        application = (await load_applications()).get(app_id)
    except Exception as exc:
        raise HTTPException(503, '嵌入式应用配置暂不可用') from exc
    if not isinstance(application, dict):
        raise HTTPException(404, '该应用未开通嵌入式智能对话')
    origin = application.get('origin')
    if not valid_embed_origin(origin):
        raise HTTPException(404, '该应用未开通嵌入式智能对话')
    if application.get('enabled') is not True:
        raise HTTPException(403, '该应用已停用')
    return application


class ChatEmbedAuthMiddleware:
    """Authorize the shared chat endpoints in embedded mode without granting Manager access."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        path = scope.get('path', '').rstrip('/')
        if scope['type'] != 'http' or not path.startswith('/myai/apijson/'):
            return await self.app(scope, receive, send)

        headers = Headers(scope=scope)
        app_ids, namecodes = headers.getlist(APP_HEADER), headers.getlist(NAMECODE_HEADER)
        if not app_ids and not namecodes:
            return await self.app(scope, receive, send)

        def error(status, message):
            return JSONResponse({'success': False, 'message': message}, status_code=status,
                                headers={'Cache-Control': 'no-store'})

        if path not in CHAT_API_PATHS or scope['method'] != 'POST':
            return await error(403, '嵌入式对话不支持这个接口')(scope, receive, send)
        if (len(app_ids) != 1 or not APP_ID_PATTERN.fullmatch(app_ids[0])
                or len(namecodes) != 1 or not NAMECODE_PATTERN.fullmatch(namecodes[0])):
            return await error(400, '应用编号或人员编号无效')(scope, receive, send)

        try:
            application = await load_embed_application(app_ids[0])
        except HTTPException as exc:
            return await error(exc.status_code, exc.detail)(scope, receive, send)
        stamps = headers.getlist(TICKET_HEADER)
        if len(stamps) != 1 or not valid_ticket(stamps[0], application, namecodes[0]):
            return await error(401, '访问凭证无效或已过期，请从宿主重新打开')(scope, receive, send)

        if headers.get('content-type', '').split(';', 1)[0].strip().lower() != 'application/json':
            return await error(415, '组件接口需要 JSON 内容类型')(scope, receive, send)
        if headers.get('x-request-encrypted', '').strip().upper() != 'AES':
            return await error(400, '组件请求必须使用 AES 加密')(scope, receive, send)
        scope.setdefault('state', {}).update(
            chat_embed_access=EmbedAccess(EmbedIdentity(app_ids[0], namecodes[0]), application),
            chat_embed_crypto_key=embed_crypto_key(stamps[0]),
        )

        async def send_private(message):
            if message['type'] == 'http.response.start':
                MutableHeaders(scope=message)['Cache-Control'] = 'no-store'
            await send(message)

        await self.app(scope, receive, send_private)
