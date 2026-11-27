"""Build request-only multimodal blocks from authorized local attachments."""
import base64
import threading
from collections import OrderedDict
from pathlib import PurePath
from time import monotonic

import httpx

from models.exceptions import InvalidRequestException

_IMAGE_TYPES = {'.png': 'image/png', '.jpg': 'image/jpeg', '.jpeg': 'image/jpeg',
                '.gif': 'image/gif', '.webp': 'image/webp'}
_LAYOUT = {'.pdf', '.doc', '.docx', '.ppt', '.pptx'}
_USER_DATA = {'.txt', '.md', '.csv', '.json', '.xlsx', '.xls', '.epub', '.mobi'}
_MAX_BYTES = 30 * 1024 * 1024
_handles = OrderedDict()
_guard = threading.Lock()


class AttachmentPayload:
    def __init__(self, connection, username):
        self.connection = connection
        self.username = username
        self.total_bytes = 0
        self.file_count = 0

    def block(self, filename, data, file_id):
        suffix = PurePath(filename).suffix.lower()
        settings = self.connection.settings
        native = {str(item).lower().lstrip('.') for item in settings.get('files', ())}
        file_supported = (settings['provider'] == 'deepseek' and suffix.lstrip('.') in native
                          and suffix in _LAYOUT | _USER_DATA)
        if not (file_supported or (settings.get('vision') and suffix in _IMAGE_TYPES)):
            return None
        self.total_bytes += len(data)
        self.file_count += 1
        if self.total_bytes > _MAX_BYTES or self.file_count > 20:
            raise InvalidRequestException('当前请求的模型附件数量或体积超限，请减少附件后重试')
        if file_supported:
            return {'type': 'file', 'file_id': self._upload(filename, data, file_id, suffix)}
        encoded = base64.b64encode(data).decode('ascii')
        return {'type': 'image_url', 'image_url': {'url': f'data:{_IMAGE_TYPES[suffix]};base64,{encoded}'}}

    def _upload(self, filename, data, file_id, suffix):
        settings = self.connection.settings
        purpose = ('rich_layout_recognition' if settings.get('vision') else 'text_recognition') if suffix in _LAYOUT else 'user_data'
        key = (self.username, self.connection.id, self.connection.version, file_id, purpose)
        with _guard:
            cached = _handles.get(key)
            if cached and cached[1] > monotonic():
                _handles.move_to_end(key)
                return cached[0]
        try:
            response = httpx.post(
                settings['base_url'] + '/files',
                headers={'Authorization': 'Bearer ' + self.connection.secret},
                data={'purpose': purpose, 'expires_after[anchor]': 'created_at', 'expires_after[seconds]': '3600'},
                files={'file': (filename, data)}, timeout=httpx.Timeout(125, connect=10),
            )
            if response.status_code >= 300:
                raise InvalidRequestException(f'模型附件上传失败（HTTP {response.status_code}），请稍后重试')
            ident = response.json().get('id')
        except (httpx.RequestError, ValueError, AttributeError):
            raise InvalidRequestException('模型附件上传暂不可用，请稍后重试') from None
        if not isinstance(ident, str) or not ident:
            raise InvalidRequestException('模型未返回有效文件编号，请重试')
        with _guard:
            _handles[key] = (ident, monotonic() + 3300)
            _handles.move_to_end(key)
            while len(_handles) > 64:
                _handles.popitem(last=False)
        return ident


def model_messages(messages):
    """Convert temporary blocks only at the transport boundary."""
    result = []
    for message in messages:
        blocks = message.get('_native_attachment_blocks')
        content = message.get('content') or ''
        if blocks:
            content = [{'type': 'text', 'text': str(content)}, *blocks]
        result.append({'role': message['role'], 'content': content})
    return result
