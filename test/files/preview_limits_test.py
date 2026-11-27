import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from models.files.preview_limits import MAX_TEXT_BYTES, read_text_preview, text_preview_payload


class PreviewLimitsTest(unittest.TestCase):
    def test_byte_budget_never_reads_the_entire_file(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'large.txt'
            path.write_bytes(b'x' * (MAX_TEXT_BYTES * 2))
            with patch.object(Path, 'read_bytes', side_effect=AssertionError('unbounded read')):
                result = read_text_preview(path.name, path)
            self.assertTrue(result['truncated'])
            self.assertEqual(len(result['text']), 200000)

    def test_original_text_is_not_chunked_or_ocr_processed(self):
        source = 'data:image/png;base64,aW52YWxpZA==\r\n' + '正文 ' * 1000
        self.assertEqual(text_preview_payload('file.csv', source.encode())['text'], source)

    def test_line_limit_and_large_rich_text_degrade_to_plaintext(self):
        payload = text_preview_payload('large.md', b'line\n' * 3000)
        self.assertTrue(payload['truncated'])
        self.assertEqual(len(payload['text'].splitlines()), 2000)
        self.assertEqual(payload['language'], 'plaintext')
        payload = text_preview_payload('large.py', b'x' * 40000)
        self.assertFalse(payload['truncated'])
        self.assertEqual(payload['language'], 'plaintext')

    def test_utf8_byte_boundary_does_not_invent_a_replacement_character(self):
        payload = text_preview_payload('text.txt', ('中文' * 50000).encode())
        self.assertTrue(payload['truncated'])
        self.assertNotIn('\ufffd', payload['text'])

    def test_binary_and_unknown_files_remain_unsupported(self):
        self.assertEqual(text_preview_payload('binary.txt', b'a\x00b')['kind'], 'unsupported')
        self.assertEqual(text_preview_payload('unknown.bin', b'abc')['kind'], 'unsupported')
