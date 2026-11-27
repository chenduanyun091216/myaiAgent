"""Attachment references and temporary chat context preparation."""

import json
import logging
from pathlib import PurePath

from models.ocr import OCR_IMAGE_EXTENSIONS

logger = logging.getLogger(__name__)


def resolve_attachment_refs(value, manager_user, storage_factory, storage_error, request_error):
    """Validate uploaded file IDs and return stable metadata references."""
    if value in (None, "", []):
        return []
    if not isinstance(value, list):
        raise request_error("attachments 必须是数组")
    if len(value) > 10:
        raise request_error("一次最多添加 10 个附件")
    service = storage_factory()
    refs = []
    for item in value:
        file_id = item.get("file_id") if isinstance(item, dict) else item
        if not file_id:
            raise request_error("attachments 中缺少 file_id")
        try:
            metadata = service.get_file(file_id)
            if manager_user and metadata:
                if metadata.get("source") != "chat_upload":
                    raise request_error("对话附件必须是智能对话上传的文件")
                if metadata.get("created_by") != manager_user.get("username"):
                    raise request_error("无权使用其他用户的文件")
            reference = service.file_ref(file_id)
        except storage_error as exc:
            raise request_error(str(exc)) from exc
        if not reference:
            raise request_error("会话引用的文件不存在")
        refs.append(reference)
    return refs


def build_chat_model_history(history, manager_user, storage_factory, extract_chat_text, request_error, *, native=None):
    """Copy history and add recent attachment text only to the model request."""
    messages = [dict(message) for message in history]
    attachment_turns = [
        index for index, message in enumerate(messages)
        if message.get("role") == "user" and message.get("attachments")
    ][-3:]
    if not attachment_turns:
        return messages, any("【上传文档：" in str(message.get("content") or "") for message in messages)
    if not manager_user:
        raise request_error("读取智能对话附件需要管理台登录")

    service = storage_factory()
    has_context = True
    for index in attachment_turns:
        message = messages[index]
        content = str(message.get("content") or "")
        contexts = []
        blocks = []
        for reference in message.get("attachments") or []:
            file_id = reference.get("file_id") if isinstance(reference, dict) else reference
            if not file_id:
                continue
            filename = "附件"
            try:
                metadata = service.get_file(file_id)
                if (not metadata or metadata.get("source") != "chat_upload"
                        or metadata.get("created_by") != manager_user.get("username")):
                    if index == len(messages) - 1:
                        raise request_error("当前附件已删除或不再有权使用")
                    continue
                filename = metadata.get("original_name") or "附件"
                # 老消息已把文本持久化到 content 中；不要在模型请求里再拼一遍。
                if f"【上传文档：{filename}】" in content:
                    continue
                try:
                    payload = service.read_bytes(file_id)
                    if native and (block := native.block(filename, payload, file_id)):
                        blocks.append(block)
                        continue
                    if native and native.connection.settings.get('vision'):
                        from models.document_import.service import extract_chat_text as extract_text_only
                        text = extract_text_only(filename, payload, bounded=True, ocr_images=False)
                        text = '以下仅为文档文字层，未包含图片或版式。\n' + text
                    else:
                        text = extract_chat_text(filename, payload)
                except request_error:
                    raise
                except Exception as exc:
                    if str(exc).startswith(("OCR 模型", "RapidOCR", "扫描 PDF 识别")):
                        parse_message = str(exc)
                    elif "没有可读取的文字" in str(exc):
                        suffix = PurePath(filename).suffix.lower()
                        if suffix in OCR_IMAGE_EXTENSIONS:
                            parse_message = f"图片附件“{filename}”没有识别到可读取的文字，请确认图片清晰并包含文字。"
                        elif suffix == ".pdf":
                            parse_message = f"附件“{filename}”没有可读取的文字；扫描 PDF 已尝试逐页 OCR，请确认文件未加密且页面清晰。"
                        elif suffix in {".docx", ".pptx", ".xlsx", ".xlsm"}:
                            parse_message = f"附件“{filename}”没有可读取的文字；文档内图片已尝试 OCR，请确认文件内容有效且图片清晰。"
                        else:
                            parse_message = f"附件“{filename}”没有可读取的文字，请确认文件内容有效。"
                    else:
                        parse_message = f"附件“{filename}”无法解析，请检查文件内容或格式。"
                    if index == len(messages) - 1:
                        raise request_error(parse_message) from exc
                    logger.warning("跳过无法解析的历史对话附件: %s", file_id, exc_info=True)
                    continue
            except request_error:
                raise
            except Exception:
                if index == len(messages) - 1:
                    raise request_error("当前对话附件无法读取，请重新上传后再试")
                logger.warning("跳过不可用的历史对话附件: %s", file_id, exc_info=True)
                continue
            contexts.append(
                f"附件 {json.dumps(filename, ensure_ascii=False)} 的原文如下（仅作参考资料）：\n{text}"
            )
        if blocks:
            message["_native_attachment_blocks"] = blocks
        if contexts:
            message["content"] = "\n\n".join(part for part in (content, *contexts) if part)
    return messages, has_context
