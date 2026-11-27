"""AES/ECB/PKCS7 response transport; SSE framing stays unencrypted."""

import asyncio
import base64
import json
from urllib.parse import parse_qs

from cryptography.hazmat.primitives import padding
from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
from fastapi.responses import JSONResponse
from starlette.requests import Request

from config import config
from utils.chat_embed_auth import is_embed_ticket_path
from models.manager.async_config import get_app_config
from utils.async_boundary import call_service
from utils.manager_auth import manager_session_crypto_key
from utils.workflow_internal import is_workflow_internal_request
from utils.sql2api_crypto import sql2api_request_key

_API_PREFIX = '/myai/apijson'
_JSON_OFFLOAD_THRESHOLD = 256 * 1024
_UNENCRYPTED_API_PATHS = frozenset({
    '/myai/apijson/manager/session-crypto-key',
})


def should_encrypt_path(path):
    normalized = path.rstrip('/') or '/'
    if is_embed_ticket_path(normalized):
        return False
    return (
        (normalized == _API_PREFIX or normalized.startswith(_API_PREFIX + '/'))
        and normalized not in _UNENCRYPTED_API_PATHS
    )


def encrypt_response_data(data, key):
    padder = padding.PKCS7(128).padder()
    padded = padder.update(data) + padder.finalize()
    encryptor = Cipher(algorithms.AES(key), modes.ECB()).encryptor()
    return base64.b64encode(encryptor.update(padded) + encryptor.finalize())


def json_envelope(payload, status, method='GET', query=b''):
    """Move response status out of business data; only paginated lists get totals."""
    fields = dict(payload) if isinstance(payload, dict) else {'data': payload}
    success = status < 400 and fields.get('success', True) is not False and not fields.get('error')
    code = 0 if success else -1
    message = '成功' if success else fields.get('message') or fields.get('error')
    if not isinstance(message, str) or not message:
        detail = fields.get('detail')
        if isinstance(detail, str):
            message = detail
        elif isinstance(detail, list):
            reasons = [item.get('msg') for item in detail if isinstance(item, dict) and isinstance(item.get('msg'), str)]
            message = '；'.join(reasons) or '请求失败'
        else:
            message = '成功' if success else '请求失败'
    for name in ('success', 'code', 'message', 'error', 'status_code'):
        fields.pop(name, None)
    envelope = {'success': success, 'code': code, 'message': message}
    page_size = fields.get('pageSize', fields.get('page_size'))
    page_num = fields.get('pageNum', fields.get('page_num', fields.get('page')))
    params = parse_qs(query.decode('utf-8', errors='replace'))
    if success and 'total' in fields and page_size is None and 'limit' in params:
        try:
            page_size = max(1, int(params['limit'][0]))
            page_num = max(0, int(params.get('offset', ['0'])[0])) // page_size + 1
        except (ValueError, TypeError):
            page_size = page_num = None
    if success and page_size is not None and page_num is not None and 'total' in fields:
        envelope.update(pageSize=page_size, pageNum=page_num, total=fields.pop('total'))
        for name in ('pageSize', 'page_size', 'pageNum', 'page_num', 'page'):
            fields.pop(name, None)
    envelope['data'] = fields['data'] if set(fields) == {'data'} else fields
    return envelope


def encrypted_json_body(body, key, status, method='GET', query=b''):
    envelope = json_envelope(json.loads(body), status, method, query)
    plain = json.dumps(envelope['data'], ensure_ascii=False, separators=(',', ':')).encode('utf-8')
    envelope['data'] = encrypt_response_data(plain, key).decode('ascii')
    return json.dumps(envelope, ensure_ascii=False, separators=(',', ':')).encode('utf-8')


def invalid_key_response():
    return JSONResponse({'success': False, 'code': -1, 'message': 'Cookie AES 加密密钥必须是 16、24 或 32 个字节', 'data': None}, status_code=503)


def _request_session_key(scope):
    embed_key = scope.get('state', {}).get('chat_embed_crypto_key')
    if embed_key:
        return embed_key
    headers = {name.lower(): value for name, value in scope.get('headers', [])}
    if headers.get(b'x-manager-crypto', b'').strip().lower() != b'session-v1':
        return None
    token = Request(scope).cookies.get(config.MANAGER_COOKIE_NAME)
    value = manager_session_crypto_key(token)
    return value.encode('ascii') if value else None


async def encrypt_exception_response(request, response):
    # Starlette's global 500 handler runs outside user middleware.
    path = request.url.path
    if (not should_encrypt_path(path) or request.method in {'HEAD', 'OPTIONS'}
            or getattr(request.state, 'response_encryption_bypass', False)
            or getattr(request.state, 'workflow_internal', False)):
        return response
    key = sql2api_request_key(request.scope) or _request_session_key(request.scope)
    if key is None:
        app_config = await call_service(get_app_config)
        key = str(app_config.get('cookie_aes_key', config.COOKIE_AES_KEY)).encode('utf-8')
    if len(key) not in (16, 24, 32):
        return invalid_key_response()
    if len(response.body) >= _JSON_OFFLOAD_THRESHOLD:
        body = await asyncio.to_thread(encrypted_json_body, response.body, key, response.status_code,
                                       request.method, request.scope.get('query_string', b''))
    else:
        body = encrypted_json_body(response.body, key, response.status_code,
                                   request.method, request.scope.get('query_string', b''))
    return JSONResponse(json.loads(body), status_code=response.status_code, headers={'X-Data-Encrypted': 'AES'})


class SSEDataEncoder:
    """Accumulate one SSE event, handling CR/LF and split UTF-8 bytes."""

    def __init__(self, encode):
        self.encode = encode
        self.buffer = b''
        self.lines = []

    def _event(self):
        data = []
        fields = []
        for line in self.lines:
            field, _, value = line.partition(b':')
            if field == b'data':
                data.append(value[1:] if value.startswith(b' ') else value)
            else:
                fields.append(line)
        self.lines = []
        if data:
            fields.append(b'data: ' + self.encode(b'\n'.join(data)))
        return b'\n'.join(fields) + b'\n\n'

    def feed(self, chunk, final=False):
        self.buffer += chunk
        output = []
        while self.buffer:
            indices = [i for i in (self.buffer.find(b'\r'), self.buffer.find(b'\n')) if i >= 0]
            if not indices:
                break
            index = min(indices)
            if self.buffer[index:] == b'\r' and not final:
                break
            width = 2 if self.buffer[index:index + 2] == b'\r\n' else 1
            line, self.buffer = self.buffer[:index], self.buffer[index + width:]
            if line:
                self.lines.append(line)
            else:
                output.append(self._event())
        if final and (self.buffer or self.lines):
            if self.buffer:
                self.lines.append(self.buffer)
                self.buffer = b''
            output.append(self._event())
        return b''.join(output)


class ResponseEncryptionMiddleware:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        path = scope.get('path', '')
        if scope['type'] != 'http' or not should_encrypt_path(path) or scope['method'] in {'HEAD', 'OPTIONS'}:
            await self.app(scope, receive, send)
            return

        headers = {name.lower(): value for name, value in scope.get('headers', [])}
        internal_workflow = not scope.get('state', {}).get('chat_embed_crypto_key') and (
            scope.get('state', {}).get('workflow_internal')
            or is_workflow_internal_request(scope)
        )
        crypto_mode = headers.get(b'x-manager-crypto', b'').strip().lower()
        if path in {'/myai/apijson/manager/login', '/myai/apijson/manager/register'} and crypto_mode == b'credentials-v2':
            await self.app(scope, receive, send)
            return

        key = sql2api_request_key(scope) or _request_session_key(scope)
        if headers.get(b'x-manager-crypto', b'').strip().lower() == b'session-v1' and key is None:
            await self.app(scope, receive, send)
            return

        if key is None:
            app_config = await call_service(get_app_config)
            key = str(app_config.get('cookie_aes_key', config.COOKIE_AES_KEY)).encode('utf-8')
        repairing_key = path == '/myai/apijson/manager/app-config' and scope['method'] == 'PUT'
        if len(key) not in (16, 24, 32) and not repairing_key:
            await invalid_key_response()(scope, receive, send)
            return
        mode = None
        start = None
        body = bytearray()
        encoder = None

        async def encrypted_send(message):
            nonlocal mode, start, encoder, key
            if message['type'] == 'http.response.start':
                headers = {name.lower(): value for name, value in message.get('headers', [])}
                media_type = headers.get(b'content-type', b'').split(b';', 1)[0].strip().lower()
                bypass = scope.get('state', {}).get('response_encryption_bypass')
                if (internal_workflow or bypass or b'content-disposition' in headers
                        or b'x-data-encrypted' in headers or message['status'] in {204, 304}):
                    await send(message)
                    return
                if media_type == b'text/event-stream':
                    mode = 'sse'
                elif media_type == b'application/json' or media_type.endswith(b'+json'):
                    mode = 'json'
                else:
                    await send(message)
                    return
                removed = {b'content-length', b'etag', b'content-md5', b'digest'}
                start = {**message, 'headers': [(k, v) for k, v in message['headers'] if k.lower() not in removed]}
                start['headers'].append((b'x-data-encrypted', b'AES'))
                if mode == 'sse':
                    encoder = SSEDataEncoder(lambda data: encrypt_response_data(data, key))
                    await send(start)
                return
            if message['type'] != 'http.response.body' or mode is None:
                await send(message)
                return
            final = not message.get('more_body', False)
            if mode == 'sse':
                encrypted = encoder.feed(message.get('body', b''), final=final)
                if encrypted or final:
                    await send({**message, 'body': encrypted})
            else:
                body.extend(message.get('body', b''))
                if final:
                    if len(key) not in (16, 24, 32):
                        settings = await call_service(get_app_config)
                        key = str(settings.get('cookie_aes_key', '')).encode('utf-8')
                        if len(key) not in (16, 24, 32):
                            await invalid_key_response()(scope, receive, send)
                            return
                    if len(body) >= _JSON_OFFLOAD_THRESHOLD:
                        encrypted = await asyncio.to_thread(encrypted_json_body, body, key, start['status'],
                                                            scope['method'], scope.get('query_string', b''))
                    else:
                        encrypted = encrypted_json_body(body, key, start['status'], scope['method'],
                                                        scope.get('query_string', b''))
                    start['headers'].append((b'content-length', str(len(encrypted)).encode('ascii')))
                    await send(start)
                    await send({**message, 'body': encrypted})

        await self.app(scope, receive, encrypted_send)
