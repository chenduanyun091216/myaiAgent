"""Preserve the document browser's ordering, matching and pagination contract."""

import unittest
from unittest.mock import Mock, patch

from views import chromadb_view


class DocumentListingTest(unittest.TestCase):
    def setUp(self):
        self.records = {'ids': ['a', 'b', 'c'], 'documents': ['Alpha', '中文', 'Gamma'],
                        'metadatas': [{'_manager_created_at': 10},
                                      {'_manager_created_at': 20, 'label': '可搜索'}, None]}
        self.db = Mock()
        self.db.get_all_documents.return_value = self.records
        self.db.get_document_count.return_value = 3

    def list(self, text='', mode='keyword', page=1, size=2):
        with patch.object(chromadb_view, 'open_existing_chroma_db', return_value=self.db), \
                patch.object(chromadb_view, '_published_ids', return_value=set()), \
                patch.object(chromadb_view, '_verify_collection_scope') as verify:
            result = chromadb_view._list_documents('reader', 'knowledge', text, mode, page, size)
            verify.assert_called_once_with('reader', 'knowledge')
            return result

    def test_newest_first_and_stable_page(self):
        page, size, total, rows = self.list()
        self.assertEqual((page, size, total), (1, 2, 3))
        self.assertEqual(rows['ids'], ['b', 'a'])
        self.assertEqual(self.list(page=2)[3]['ids'], ['c'])

    def test_casefold_and_visible_metadata_match(self):
        self.assertEqual(self.list('ALPHA')[3]['ids'], ['a'])
        self.assertEqual(self.list('可搜索')[3]['ids'], ['b'])
        self.assertEqual(self.list('_manager_created_at')[2], 0)

    def test_empty_store_defaults(self):
        self.db.get_all_documents.return_value = {}
        self.assertEqual(self.list(page=None, size=None),
                         (1, 1, 0, {'ids': [], 'documents': [], 'metadatas': []}))

    def test_missing_document_columns_keep_defaults(self):
        self.db.get_all_documents.return_value = {'ids': ['a']}
        self.assertEqual(self.list()[3], {'ids': ['a'], 'documents': [''], 'metadatas': [{}]})

    def test_semantic_order_and_query_limit_are_preserved(self):
        self.db.get_document_count.return_value = 500
        self.db.query_documents.return_value = {key: [value] for key, value in self.records.items()}
        self.assertEqual(self.list('query', 'semantic')[3]['ids'], ['a', 'b'])
        self.db.query_documents.assert_called_once_with(['query'], 100)
        self.db.get_all_documents.assert_not_called()

    def test_empty_semantic_store_does_not_query(self):
        self.db.get_document_count.return_value = 0
        self.assertEqual(self.list('query', 'semantic')[2], 0)
        self.db.query_documents.assert_not_called()


if __name__ == '__main__':
    unittest.main()
