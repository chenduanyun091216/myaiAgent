import unittest

from config import config
from models.knowledge_base.categories import CATEGORIES, LEGACY_COLLECTIONS
from models.chat import intent


class ChatRagDefaultScopeTest(unittest.TestCase):
    def test_default_includes_all_knowledge_collections(self):
        expected = {item['collection_name'] for item in CATEGORIES} | set(LEGACY_COLLECTIONS)
        self.assertTrue(expected <= set(config.CHAT_ROUTER_DEFAULT_CONFIG['rag_collection']))

    def test_saved_scope_remains_authoritative(self):
        from unittest.mock import patch
        intent._invalidate_chat_config_cache()
        try:
            with patch.object(intent, 'load_setting', return_value={'rag_collection': ['custom']}):
                self.assertEqual(intent.get_chat_config()['rag_collection'], ['custom'])
        finally:
            intent._invalidate_chat_config_cache()

    def test_legacy_default_is_expanded_but_explicit_selection_is_kept(self):
        default = config.CHAT_ROUTER_DEFAULT_CONFIG['rag_collection']
        self.assertEqual(intent._merge_chat_config({'rag_collection': ['default']})['rag_collection'], default)
        self.assertEqual(intent._merge_chat_config({'rag_collection': ['default'], 'rag_scope_explicit': True})['rag_collection'], ['default'])
        self.assertEqual(intent._merge_chat_config({'rag_collection': []})['rag_collection'], [])
        saved = intent._normalize_chat_config(dict(config.CHAT_ROUTER_DEFAULT_CONFIG), {'rag_collection': ['default']})
        self.assertTrue(saved['rag_scope_explicit'])
