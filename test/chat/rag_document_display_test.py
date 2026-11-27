"""Chat citation reads reuse vector authorization and honor Chat privacy."""
import unittest
from unittest.mock import AsyncMock, Mock, patch

from fastapi import HTTPException

from views import chromadb_view


class RagDocumentDisplayTests(unittest.IsolatedAsyncioTestCase):
    async def read(self, *, preview, visible=True, fingerprint=None):
        request = AsyncMock()
        request.json.return_value = {'doc_id': 'doc-1', 'collection_name': 'docs', **preview}
        db = Mock()
        db.get_document_by_id.return_value = {
            'ids': ['doc-1'], 'documents': ['  第一行\n电话13812345678\n末行  '],
            'metadatas': [{'index_fingerprint': fingerprint}],
        }
        with patch.object(chromadb_view, '_read_collection_scope', return_value=('test-user', 'docs', True)), \
             patch.object(chromadb_view, '_verify_collection_scope') as verify, \
             patch.object(chromadb_view, '_open_vector_collection', return_value=db), \
             patch.object(chromadb_view, '_published_ids', return_value={}), \
             patch.object(chromadb_view, '_candidate_visible', return_value=visible), \
             patch('models.chat.router.get_chat_config', return_value={'privacy_enabled': True}):
            result = await chromadb_view.get_document_by_id(request)
        return result, verify

    async def test_chat_preview_keeps_full_chunk_and_masks_sensitive_text(self):
        result, verify = await self.read(preview={'reference_view': True})
        self.assertTrue(result['reference_view'])
        self.assertEqual(result['data']['document'], '  第一行\n电话138****5678\n末行  ')
        self.assertEqual(verify.call_count, 2)

    async def test_chat_preview_checks_visibility_even_for_admin(self):
        result, _ = await self.read(preview={'reference_view': True}, visible=False)
        self.assertEqual(result.status_code, 404)

    async def test_existing_document_get_remains_unchanged(self):
        result, verify = await self.read(preview={})
        self.assertIn('13812345678', result['data']['document'])
        verify.assert_not_called()

    async def test_chat_preview_detects_replaced_revision(self):
        with self.assertRaises(HTTPException) as error:
            await self.read(preview={'reference_view': True, 'reference_revision': 'old'}, fingerprint='new')
        self.assertEqual(error.exception.status_code, 409)
