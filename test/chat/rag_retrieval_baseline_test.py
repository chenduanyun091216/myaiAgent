"""Replay a fixed hybrid retrieval corpus through the legacy router."""
import unittest
from unittest.mock import patch

from models.chat import router


class _Corpus:
    def get_all_documents(self):
        return {
            "documents": ["E042 reset procedure", "Inspect power supply", "Check wiring"],
            "ids": ["exact", "power", "wiring"],
            "metadatas": [{}, {}, {}],
        }

    def query_documents(self, queries, top_k):
        return {
            "documents": [["Inspect power supply", "Check wiring"] for _ in queries],
            "ids": [["power", "wiring"] for _ in queries],
            "metadatas": [[{}, {}] for _ in queries],
            "distances": [[0.1, 0.3] for _ in queries],
        }


class RagRetrievalBaselineTest(unittest.TestCase):
    def test_exact_keyword_and_vector_order_survive_reranker_failure(self):
        collection = "rag-fixture-e042"
        self.addCleanup(router._RAG_INDEX_CACHE.pop, collection, None)
        stats = {}
        with patch.object(router, "get_chroma_db", return_value=_Corpus()), \
                patch.object(router, "rerank_documents", side_effect=RuntimeError("fixture failure")):
            with self.assertLogs(level="ERROR"):
                hits = router.retrieve_documents("E042", [collection], 3, stats, True, 2)
        self.assertEqual([hit["id"] for hit in hits], ["exact", "power"])
        self.assertEqual([hit["distance"] for hit in hits], [None, 0.1])
        self.assertGreaterEqual(stats.pop("total_ms"), 0)
        self.assertEqual(stats, {
            "status": "partial", "vector_queries": 1, "keyword_scans": 1,
            "hits": 2, "channel_failures": 0, "recall_hits": 3,
            "rerank_status": "failed", "rerank_candidates": 3, "rerank_output": 2,
            "query_variants": 1,
        })
