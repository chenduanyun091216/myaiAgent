import views.session_view as session_view
from unittest.mock import patch


class FakeFileStorage:
    def get_file(self, file_id):
        assert file_id == "image-id"
        return {"source": "chat_upload", "created_by": "alice", "original_name": "contract.png"}

    def read_bytes(self, file_id):
        assert file_id == "image-id"
        return b"image-bytes"


def test_image_ocr_text_is_temporary_model_context():
    original_storage = session_view.FileStorageService
    original_extract = session_view.extract_chat_text
    session_view.FileStorageService = FakeFileStorage
    session_view.extract_chat_text = lambda filename, data: "识别出的合同文字"
    history = [{
        "role": "user",
        "content": "请总结这张图片",
        "attachments": [{"file_id": "image-id"}],
    }]
    try:
        model_history, has_context = session_view._chat_model_history(
            history, {"username": "alice", "is_admin": False},
        )
    finally:
        session_view.FileStorageService = original_storage
        session_view.extract_chat_text = original_extract

    assert has_context is True
    assert "识别出的合同文字" in model_history[0]["content"]
    assert history[0]["content"] == "请总结这张图片"


async def test_wichat_quote_context_requires_matching_user_session():
    service = type("Service", (), {
        "quoted_message": lambda self, cid, username, message_id: {
            "body": "报价单", "attachment_id": None,
        },
    })()
    with patch.object(session_view, "WiChatService", return_value=service):
        context, has_attachment = await session_view._wichat_quote_context(
            "wichat-alice-0123456789abcdef0123456789abcdef",
            {"conversation_id": "0123456789abcdef0123456789abcdef", "message_id": 7},
            {"username": "alice"},
        )
        assert "报价单" in context and has_attachment is False
        try:
            await session_view._wichat_quote_context(
                "session-alice",
                {"conversation_id": "0123456789abcdef0123456789abcdef", "message_id": 7},
                {"username": "alice"},
            )
        except Exception as exc:
            assert "不匹配" in str(exc)
        else:
            raise AssertionError("quote context must stay inside its WiChat session")


def test_multiple_images_and_scanned_pdf_text_are_joined_only_for_model_context():
    class FakeStorage:
        def get_file(self, file_id):
            return {
                "source": "chat_upload", "created_by": "alice",
                "original_name": {"image-1": "one.png", "pdf-1": "scan.pdf", "word-1": "mixed.docx", "image-2": "two.jpg"}[file_id],
            }

        def read_bytes(self, file_id):
            return file_id.encode()

    history = [{
        "role": "user", "content": "整理附件",
        "attachments": [{"file_id": item} for item in ("image-1", "pdf-1", "word-1", "image-2")],
    }]
    original_storage = session_view.FileStorageService
    original_extract = session_view.extract_chat_text
    session_view.FileStorageService = FakeStorage
    session_view.extract_chat_text = lambda filename, _data: f"OCR {filename}"
    try:
        model_history, has_context = session_view._chat_model_history(
            history, {"username": "alice", "is_admin": False},
        )
    finally:
        session_view.FileStorageService = original_storage
        session_view.extract_chat_text = original_extract

    text = model_history[0]["content"]
    assert text.index("OCR one.png") < text.index("OCR scan.pdf") < text.index("OCR mixed.docx") < text.index("OCR two.jpg")
    assert has_context is True
    assert history[0]["content"] == "整理附件"


def test_manager_chat_rejects_more_than_ten_attachments():
    try:
        session_view._attachment_refs([{"file_id": str(index)} for index in range(11)])
    except session_view.InvalidRequestException as exc:
        assert str(exc) == "一次最多添加 10 个附件"
    else:
        raise AssertionError("expected the attachment limit to be enforced")
