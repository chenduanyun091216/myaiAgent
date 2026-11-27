"""RAG index retention under multiple collections."""

from models.chat import rag_index
from unittest.mock import patch


class _DB:
    def get_all_documents(self):
        return {"documents": ["示例文档"], "metadatas": [{}], "ids": ["id"]}


def test_expired_collections_are_reclaimed_on_next_lookup():
    rag_index.invalidate_rag_index()
    try:
        db = _DB()
        rag_index._get_rag_index(db, "stale")
        ts, index = rag_index._RAG_INDEX_CACHE["stale"]
        rag_index._RAG_INDEX_CACHE["stale"] = (ts - rag_index._RAG_INDEX_TTL - 1, index)
        rag_index._get_rag_index(db, "current")
        assert "stale" not in rag_index._RAG_INDEX_CACHE
    finally:
        rag_index.invalidate_rag_index()


def test_collection_cache_has_fixed_entry_bound():
    rag_index.invalidate_rag_index()
    try:
        db = _DB()
        with patch.object(rag_index, "_RAG_INDEX_CACHE_MAX_ENTRIES", 4):
            for index in range(5):
                rag_index._get_rag_index(db, f"collection-{index}")
            assert len(rag_index._RAG_INDEX_CACHE) <= 4
            assert "collection-0" not in rag_index._RAG_INDEX_CACHE
    finally:
        rag_index.invalidate_rag_index()


def test_disabled_entry_bound_preserves_live_collections():
    rag_index.invalidate_rag_index()
    try:
        with patch.object(rag_index, "_RAG_INDEX_CACHE_MAX_ENTRIES", 0):
            for index in range(9):
                rag_index._get_rag_index(_DB(), f"collection-{index}")
        assert len(rag_index._RAG_INDEX_CACHE) == 9
    finally:
        rag_index.invalidate_rag_index()
