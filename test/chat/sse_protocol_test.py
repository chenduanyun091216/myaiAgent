import unittest

from models.chat.sse import encode_json_event


class ChatSseProtocolTest(unittest.TestCase):
    def test_encodes_unicode_json_and_preserves_event_frame(self):
        self.assertEqual(
            encode_json_event("delta", {"content": "你好"}),
            'event: delta\ndata: {"content": "你好"}\n\n',
        )

    def test_encodes_empty_payload_without_changing_frame_shape(self):
        self.assertEqual(encode_json_event("done", {}), "event: done\ndata: {}\n\n")


if __name__ == "__main__":
    unittest.main()
