from unittest.mock import patch

from models.exceptions import InvalidRequestException
from models.wichat.quote_context import quoted_message_context


def _assert_raises(exception_type, expected_text, callback):
    try:
        callback()
    except exception_type as exc:
        assert expected_text in str(exc)
    else:
        raise AssertionError(f"expected {exception_type.__name__}")


class FakeService:
    db = object()

    def __init__(self, message):
        self.message = message
        self.lookup = None

    def quoted_message(self, conversation_id, username, message_id):
        self.lookup = (conversation_id, username, message_id)
        return self.message


def test_quoted_attachment_ocr_is_added_to_temporary_context():
    service = FakeService({
        "body": "请看附件",
        "attachment_id": "file-id",
        "attachment_name": "mixed.docx",
        "attachment_expired": 0,
    })

    class Storage:
        def __init__(self, mysql_client):
            assert mysql_client is service.db

        def get_file(self, file_id):
            assert file_id == "file-id"
            return {"source": "microchat", "original_name": "mixed.docx"}

        def read_bytes(self, file_id):
            assert file_id == "file-id"
            return b"pdf-data"

    with patch("models.wichat.quote_context.FileStorageService", Storage), patch(
        "models.wichat.quote_context.extract_chat_text", return_value="正文和图片 OCR 文字",
    ) as extract:
        context, has_attachment = quoted_message_context(service, "conversation", "alice", "7")

    assert service.lookup == ("conversation", "alice", 7)
    assert "请看附件" in context and "正文和图片 OCR 文字" in context
    assert has_attachment is True
    extract.assert_called_once_with("mixed.docx", b"pdf-data")


def test_quoted_context_rejects_invisible_or_expired_attachments():
    _assert_raises(
        InvalidRequestException, "不可见",
        lambda: quoted_message_context(FakeService(None), "conversation", "alice", 7),
    )

    service = FakeService({"attachment_id": "file-id", "attachment_expired": 1})
    _assert_raises(
        InvalidRequestException, "已过期",
        lambda: quoted_message_context(service, "conversation", "alice", 7),
    )


def test_quoted_context_rejects_files_outside_wichat_storage():
    service = FakeService({"attachment_id": "file-id", "attachment_expired": 0})

    class Storage:
        def __init__(self, **_kwargs): pass
        def get_file(self, _file_id): return {"source": "chat_upload"}

    with patch("models.wichat.quote_context.FileStorageService", Storage):
        _assert_raises(
            InvalidRequestException, "不可用",
            lambda: quoted_message_context(service, "conversation", "alice", 7),
        )
