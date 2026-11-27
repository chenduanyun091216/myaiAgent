import unittest
from unittest.mock import patch

from client import chromadb_client
from models.manager.entities import CollectionOwner, User
from models.rag.scope import resolve_owner_scope
from test.storage.support import isolated_storage


class RagScopeTest(unittest.TestCase):
    def test_approved_users_see_only_their_registered_collections(self):
        with isolated_storage() as (database, _):
            with database.transaction() as session:
                session.add_all([
                    User(username="alice", password_hash="fixture", status="approved"),
                    User(username="bob", password_hash="fixture", status="approved"),
                    User(username="pending", password_hash="fixture", status="pending"),
                    User(username="bdaadm", password_hash="fixture", status="approved"),
                    CollectionOwner(collection_name="a", owner_username="alice"),
                    CollectionOwner(collection_name="b", owner_username="bob"),
                    CollectionOwner(collection_name="c", owner_username="pending"),
                    CollectionOwner(collection_name="legacy", owner_username="bdaadm"),
                ])
            requested = ["legacy", "b", "missing", "a", "a", "c"]
            self.assertEqual(resolve_owner_scope("alice", requested).collections, ("a",))
            self.assertEqual(resolve_owner_scope("bob", requested).collections, ("b",))
            for username in ("pending", "bdaadm", "api", "scheduler"):
                self.assertEqual(resolve_owner_scope(username, requested).status, "no_scope")
            self.assertEqual(resolve_owner_scope(None, requested).status, "identity_required")

            with database.transaction() as session:
                session.get(CollectionOwner, "a").owner_username = "bob"
            self.assertEqual(resolve_owner_scope("alice", requested).collections, ())

    def test_database_outage_fails_closed(self):
        with patch("models.rag.scope.get_database", side_effect=RuntimeError("fixture outage")):
            with self.assertLogs("models.rag.scope", "ERROR"):
                scope = resolve_owner_scope("alice", ["a"])
        self.assertEqual((scope.collections, scope.status), ((), "unavailable"))

    def test_read_open_does_not_create_or_reuse_a_collection_handle(self):
        with patch.object(chromadb_client, "_shared_embedding_model", object()), \
                patch.object(chromadb_client, "_shared_chroma_client") as client:
            client.get_collection.side_effect = ValueError("missing collection")
            with self.assertRaisesRegex(ValueError, "missing collection"):
                chromadb_client.open_existing_chroma_db("missing")
            client.get_collection.assert_called_once()
            client.create_collection.assert_not_called()

    def test_followup_reads_current_document_and_rechecks_collections_and_version(self):
        from models.chat import router
        from models.rag.scope import OwnerScope

        refs = [
            {'collection': 'other', 'id': 'forbidden'},
            {'collection': 'a', 'id': 'valid', 'document': '过时的摘录', 'revision': 'current'},
            {'collection': 'a', 'id': 'replaced', 'revision': 'old'},
            {'collection': 'a', 'id': 'withdrawn'},
        ]
        with patch("models.rag.scope.resolve_owner_scope", return_value=OwnerScope("alice", ("a",), "ok")), \
                patch("models.rag.vector_sources.ready_vector_sources", return_value={"a": {"source"}}), \
                patch("models.storage.database.get_database"), \
                patch.object(router._retrieval, 'retrieve_documents',
                             side_effect=lambda _q, _scope, _k, stats, *_a, **_kw: stats.update(status='ok') or []), \
                patch.object(chromadb_client, 'open_existing_chroma_db') as open_db:
            db = open_db.return_value
            db.get_documents_by_ids.side_effect = lambda ids: {
                'ids': ids, 'documents': ['当前材料'],
                'metadatas': [{'revision': 'current', **({'source_managed': True, 'source_file_id': 'gone'}
                                                       if ids[0] == 'withdrawn' else {})}],
            }
            hits = router.retrieve_authorized_documents('alice', '测试乙申请车补的原因是什么？', ['a'],
                                                        prior_references=refs)
        self.assertEqual([(hit['id'], hit['document']) for hit in hits], [('valid', '当前材料')])
        self.assertNotIn(['forbidden'], [call.args[0] for call in db.get_documents_by_ids.call_args_list])

    def test_unpublished_and_revoked_knowledge_never_reaches_evidence(self):
        from models.chat import router
        from models.knowledge_base.entities import KnowledgeItem

        collection = "jxai_kb_code"
        item_id = "1" * 32
        valid_id = f"kb-{item_id}-0"

        class Corpus:
            def get_all_documents(self):
                return {
                    "ids": ["forged", valid_id],
                    "documents": ["E042 forged", "E042 published"],
                    "metadatas": [{"item_id": item_id}, {"item_id": item_id}],
                }

            def query_documents(self, queries, _limit):
                result = self.get_all_documents()
                return {**{key: [value for _ in queries] for key, value in result.items()},
                        "distances": [[0.1, 0.2] for _ in queries]}

        with isolated_storage() as (database, _):
            with database.transaction() as session:
                session.add(User(username="alice", password_hash="fixture", status="approved"))
                session.add(KnowledgeItem(id=item_id, title="E042", kind="text",
                                          collection_name=collection, created_by="alice", status="ready"))

            def revoke(_question, candidates, _limit, _stats):
                self.assertEqual([hit["id"] for hit in candidates], [valid_id])
                with database.transaction() as session:
                    session.delete(session.get(KnowledgeItem, item_id))
                return candidates

            self.addCleanup(router._RAG_INDEX_CACHE.pop, collection, None)
            with patch.object(chromadb_client, "open_existing_chroma_db", return_value=Corpus()) as open_db, \
                    patch.object(router, "rerank_documents", side_effect=revoke) as reranker:
                self.assertEqual(router.retrieve_authorized_documents("alice", "E042", [collection, "private"]), [])
                open_db.assert_called_once_with(collection)
                reranker.assert_called_once()
