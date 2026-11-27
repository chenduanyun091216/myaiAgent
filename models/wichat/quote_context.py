"""Build temporary, permission-checked model context from a quoted WiChat message."""

from models.document_import.service import extract_chat_text
from models.exceptions import InvalidRequestException
from models.files.storage import FileStorageError, FileStorageService


def quoted_message_context(service, conversation_id, username, message_id):
    message_id = _message_id(message_id)
    message = service.quoted_message(conversation_id, username, message_id)
    return _message_context(message, service.db if message and message.get('attachment_id') else None)


def _message_id(message_id):
    try:
        message_id = int(message_id)
    except (TypeError, ValueError) as exc:
        raise InvalidRequestException("引用消息无效") from exc
    if message_id <= 0:
        raise InvalidRequestException("引用消息无效")
    return message_id


def _message_context(message, database=None, *, storage=None, extract=None):
    if not message:
        raise InvalidRequestException("引用消息不存在或当前不可见")

    body = str(message.get("body") or "").strip()
    parts = [f"引用消息内容：\n{body}"] if body else []
    attachment_id = message.get("attachment_id")
    if not attachment_id:
        return "\n\n".join(parts), False
    if message.get("attachment_expired"):
        raise InvalidRequestException("引用附件已过期，无法识别")

    storage = storage or FileStorageService(mysql_client=database)
    try:
        metadata = storage.get_file(attachment_id)
        if not metadata or metadata.get("source") != "microchat":
            raise InvalidRequestException("引用附件不存在或当前不可用")
        filename = metadata.get("original_name") or message.get("attachment_name") or "附件"
        payload = storage.read_bytes(attachment_id)
    except FileStorageError as exc:
        raise InvalidRequestException("引用附件无法读取，请重新发送文件") from exc
    if payload is None:
        raise InvalidRequestException("引用附件无法读取，请重新发送文件")
    try:
        text = (extract or extract_chat_text)(filename, payload)
    except InvalidRequestException as exc:
        raise InvalidRequestException(f"引用附件“{filename}”识别失败：{exc.message}") from exc
    except Exception as exc:
        raise InvalidRequestException(f"引用附件“{filename}”无法解析，请检查文件内容或格式") from exc

    parts.append(f"引用附件 {filename} 的识别文本如下（仅作参考资料）：\n{text}")
    return "\n\n".join(parts), True


async def aquoted_message_context(service, conversation_id, username, message_id):
    from sqlalchemy.util.concurrency import await_only
    from client.orm_client import AsyncORMClient
    from models.files.async_storage import AsyncFileStorageService
    from utils.async_boundary import call_service

    message = await call_service(service.quoted_message, conversation_id, username, _message_id(message_id))
    if not message or not message.get('attachment_id') or message.get('attachment_expired'):
        return _message_context(message)
    if not isinstance(service.db, AsyncORMClient):
        return await call_service(_message_context, message, service.db)
    return await AsyncFileStorageService(database=service.db.database).run_storage_operation(lambda storage:
        _message_context(message, storage=storage,
                         extract=lambda name, data: await_only(call_service(extract_chat_text, name, data))))
