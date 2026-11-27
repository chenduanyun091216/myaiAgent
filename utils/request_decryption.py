"""Require and decrypt encrypted JSON request bodies under the API prefix."""

import asyncio
import base64
import binascii
import json

from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from starlette.responses import JSONResponse
from starlette.requests import Request
from starlette.routing import compile_path

from config import config
from utils.chat_embed_auth import is_embed_ticket_path
from models.manager.async_config import get_app_config
from utils.async_boundary import call_service
from utils.manager_auth import manager_session_crypto_key
from utils.workflow_internal import WORKFLOW_INTERNAL_HEADER, workflow_internal_identity
from utils.sql2api_crypto import sql2api_request_key


_API_PREFIX = '/myai/apijson'
_JSON_OFFLOAD_THRESHOLD = 256 * 1024
_REQUEST_ENCRYPTION_BYPASS_PATHS = frozenset({
    '/myai/apijson/manager/login',
    '/myai/apijson/manager/register',
})


def should_decrypt_request(path, method):
    normalized = path.rstrip('/') or '/'
    method = method.upper()
    if normalized != _API_PREFIX and not normalized.startswith(_API_PREFIX + '/'):
        return False
    if is_embed_ticket_path(normalized):
        return False
    if normalized in _REQUEST_ENCRYPTION_BYPASS_PATHS:
        return False
    if normalized == '/myai/apijson/manager/users' and method == 'POST':
        return False
    if normalized.rsplit('/', 1)[0] == '/myai/apijson/manager/users' and method == 'PUT':
        # This operation also carries already-encrypted password credentials.
        return False
    return True


def decrypt_request_body(body, key):
    """Return the original JSON bytes from a Base64-encrypted request body."""
    try:
        encrypted = base64.b64decode(body, validate=True)
        if not encrypted or len(encrypted) % 16:
            raise ValueError
        decryptor = Cipher(algorithms.AES(key), modes.ECB()).decryptor()
        padded = decryptor.update(encrypted) + decryptor.finalize()
        unpadder = padding.PKCS7(algorithms.AES.block_size).unpadder()
        plain = unpadder.update(padded) + unpadder.finalize()
        plain.decode('utf-8')
        json.loads(plain)
        return plain
    except (ValueError, TypeError, UnicodeDecodeError, binascii.Error):
        raise ValueError('请求密文无效或无法解密') from None


def _json_request_content_type(headers):
    content_type = next((value for name, value in headers if name.lower() == b'content-type'), b'')
    media_type = content_type.split(b';', 1)[0].strip().lower()
    return media_type == b'application/json' or media_type.endswith(b'+json')


def _header(headers, name):
    target = name.lower().encode('ascii')
    return next((value for key, value in headers if key.lower() == target), None)


class RequestDecryptionMiddleware:
    """Restore marked JSON bodies before Starlette/FastAPI parses them."""

    def __init__(self, app, application=None):
        self.app = app
        # Request-based handlers also parse JSON without checking Content-Type.
        # Use their documented contracts to prevent a text/plain bypass.
        self.json_routes = []
        if application is not None:
            for path, operations in application.openapi().get('paths', {}).items():
                for method, operation in operations.items():
                    content = operation.get('requestBody', {}).get('content', {}) if isinstance(operation, dict) else {}
                    if content and all(media == 'application/json' or media.endswith('+json') for media in content):
                        self.json_routes.append((method.upper(), compile_path(path)[0]))

    async def _reject(self, scope, receive, send, status, message):
        response = JSONResponse({'success': False, 'code': -1, 'message': message, 'data': None}, status_code=status)
        await response(scope, receive, send)

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            await self.app(scope, receive, send)
            return

        path = scope.get('path', '')
        method = scope.get('method', 'GET')
        headers = scope.get('headers', [])
        embed_key = scope.get('state', {}).get('chat_embed_crypto_key')
        if not embed_key and (identity := workflow_internal_identity(scope)):
            scope.setdefault('state', {}).update(workflow_internal=True, workflow_internal_identity=identity)
            scope['headers'] = [
                (name, value) for name, value in headers
                if name.lower() != WORKFLOW_INTERNAL_HEADER
            ]
            await self.app(scope, receive, send)
            return
        marker = _header(headers, 'x-request-encrypted')
        if (not should_decrypt_request(path, method)
                or method.upper() in {'HEAD', 'OPTIONS'}):
            await self.app(scope, receive, send)
            return

        is_json = _json_request_content_type(headers)
        expects_json = any(route_method == method.upper() and pattern.fullmatch(path.rstrip('/') or '/')
                           for route_method, pattern in self.json_routes)
        if marker is None and not is_json and not expects_json:
            await self.app(scope, receive, send)
            return
        if not is_json:
            await self._reject(scope, receive, send, 415, '加密请求必须使用 JSON Content-Type')
            return
        if marker is None and expects_json:
            await self._reject(scope, receive, send, 400, 'JSON 请求体必须加密，并设置 X-Request-Encrypted: AES')
            return
        if marker is not None and marker.decode('latin-1').strip().upper() != 'AES':
            await self._reject(scope, receive, send, 400, '不支持的请求加密方式')
            return

        if marker is not None:
            session_mode = _header(headers, 'x-manager-crypto') == b'session-v1'
            if embed_key:
                key = embed_key
            elif sql2api_key := sql2api_request_key(scope):
                key = sql2api_key
            elif session_mode:
                token = Request(scope).cookies.get(config.MANAGER_COOKIE_NAME)
                session_key = manager_session_crypto_key(token)
                if not session_key:
                    response = JSONResponse(
                        {'success': False, 'error': '登录状态无效，请重新登录。', 'error_code': 'MANAGER_SESSION_INVALID'},
                        status_code=401,
                        headers={'Cache-Control': 'no-store'},
                    )
                    await response(scope, receive, send)
                    return
                key = session_key.encode('ascii')
            else:
                settings = await call_service(get_app_config)
                key = str(settings.get('cookie_aes_key', config.COOKIE_AES_KEY)).encode('utf-8')
            if len(key) not in (16, 24, 32):
                await self._reject(scope, receive, send, 503, 'Cookie AES 加密密钥配置无效')
                return

        encrypted_body = bytearray()
        disconnected = False
        while True:
            message = await receive()
            if message['type'] == 'http.disconnect':
                disconnected = True
                break
            encrypted_body.extend(message.get('body', b''))
            if embed_key and len(encrypted_body) > 64 * 1024:
                await self._reject(scope, receive, send, 413, '组件请求体超出大小限制')
                return
            if not message.get('more_body', False):
                break
        if disconnected:
            return

        if marker is None:
            if encrypted_body:
                await self._reject(scope, receive, send, 400, 'JSON 请求体必须加密，并设置 X-Request-Encrypted: AES')
                return
            # Bodyless GET/DELETE/action requests are outside JSON body encryption.
            plain_body = b''
        else:
            try:
                if len(encrypted_body) >= _JSON_OFFLOAD_THRESHOLD:
                    plain_body = await asyncio.to_thread(decrypt_request_body, encrypted_body, key)
                else:
                    plain_body = decrypt_request_body(encrypted_body, key)
            except ValueError as exc:
                await self._reject(scope, receive, send, 400, str(exc))
                return
            scope.setdefault('state', {})['request_encrypted'] = True
        # The body is plaintext from this point on, including any proxy forwarding.
        scope['headers'] = [(name, value) for name, value in headers if name.lower() not in {b'content-length', b'x-request-encrypted'}]
        scope['headers'].append((b'content-length', str(len(plain_body)).encode('ascii')))
        replayed = False

        async def replay_receive():
            nonlocal replayed
            if not replayed:
                replayed = True
                return {'type': 'http.request', 'body': plain_body, 'more_body': False}
            return await receive()

        await self.app(scope, replay_receive, send)
