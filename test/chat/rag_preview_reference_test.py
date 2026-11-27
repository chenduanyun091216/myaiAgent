import unittest

from models.chat.content import build_rag_references


class RagPreviewReferenceTest(unittest.TestCase):
    def test_upload_sources_receive_correct_preview_links(self):
        file_id = 'a' * 32
        item_id = 'b' * 32
        references = build_rag_references([
            {'document': 'vector', 'metadata': {'source_managed': True, 'source_file_id': file_id}},
            {'document': 'knowledge', 'metadata': {'item_id': item_id, 'file_id': file_id}},
            {'document': 'plain', 'metadata': {'source_file': 'same-name.pdf'}},
            {'document': 'invalid', 'metadata': {'source_managed': True, 'source_file_id': '../bad'}},
        ])
        self.assertEqual(references[0]['preview_url'], f'/jxai/manager/files/{file_id}/preview')
        self.assertEqual(references[1]['preview_url'], f'/jxai/apijson/manager/knowledge/{item_id}/file?file_id={file_id}&inline=true')
        self.assertNotIn('preview_url', references[2])
        self.assertNotIn('preview_url', references[3])
