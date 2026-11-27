import tempfile
import unittest
from pathlib import Path

from models.manager.api_documents import ApiDocumentError, ApiDocumentService


class ApiDocumentServiceTest(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.service = ApiDocumentService(self.temp.name)

    def tearDown(self):
        self.temp.cleanup()

    def test_markdown_documents_can_be_created_updated_and_listed(self):
        created = self.service.save({"title": "支付接口", "content": "# 支付接口\n\n说明"}, "alice")
        self.assertEqual(self.service.get(created["id"])["content"], "# 支付接口\n\n说明")
        self.assertEqual(self.service.list()[0]["title"], "支付接口")
        self.service.save({"id": created["id"], "title": "支付接口 V2", "content": "更新"}, "bob")
        self.assertEqual(self.service.get(created["id"])["updated_by"], "bob")
        self.assertEqual(self.service.list()[0]["title"], "支付接口 V2")

    def test_apipost_markdown_upload_uses_heading_as_title(self):
        content = "# 全局公共参数\n\n# 状态码说明\n\n# 订单接口\n\n| 字段 | 类型 |\n| --- | --- |".encode("utf-8")
        created = self.service.upload(b"\xef\xbb\xbf" + content, "apipost-export.md", "alice")
        self.assertEqual(self.service.get(created["id"])["title"], "订单接口")
        self.assertIn("| 字段 | 类型 |", self.service.get(created["id"])["content"])

    def test_upload_rejects_non_markdown_and_invalid_utf8(self):
        with self.assertRaises(ApiDocumentError):
            self.service.upload(b"content", "export.json", "alice")
        with self.assertRaises(ApiDocumentError):
            self.service.upload(b"\xff", "export.md", "alice")

    def test_invalid_document_id_cannot_escape_storage_directory(self):
        with self.assertRaises(ApiDocumentError):
            self.service.get("../outside")
        self.assertEqual(list(Path(self.temp.name).glob("**/*.json")), [])

    def test_document_can_be_deleted_and_missing_document_returns_not_found(self):
        created = self.service.save({"title": "临时接口", "content": "# 临时接口"}, "alice")
        self.assertEqual(self.service.delete(created["id"]), {"id": created["id"]})
        with self.assertRaises(ApiDocumentError) as error:
            self.service.get(created["id"])
        self.assertEqual(error.exception.status_code, 404)
        with self.assertRaises(ApiDocumentError) as error:
            self.service.delete(created["id"])
        self.assertEqual(error.exception.status_code, 404)


if __name__ == "__main__":
    unittest.main()
