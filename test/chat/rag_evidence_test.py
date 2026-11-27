import unittest

from models.rag.evidence import expand_knowledge_parents
from models.rag.planning import plan_comparison_queries
from models.rag.publication import CURRENT_PARENT, prepare_knowledge_parents, save_knowledge_parents
from test.storage.support import isolated_storage


class RagEvidenceTest(unittest.TestCase):
    def test_parent_context_stays_in_same_attachment_and_current_content(self):
        source = {"file_id": "file-a", "hierarchy_path": "安全规程"}
        records, parents = prepare_knowledge_parents([
            {"document": "关闭电源", "metadata": source},
            {"document": "检查接地", "metadata": source},
            {"document": "其他附件", "metadata": {**source, "file_id": "file-b"}},
        ])
        item_id = "a" * 32
        fingerprint = "b" * 32
        name = "jxai_kb_code"
        metadata = {**records[0]["metadata"], "item_id": item_id, "index_fingerprint": fingerprint, "chunk_index": 0}
        hit = {"document": "关闭电源", "collection": name, "metadata": metadata}
        with isolated_storage() as (database, _):
            with database.transaction() as session:
                save_knowledge_parents(session, item_id, CURRENT_PARENT, parents)
            expanded = expand_knowledge_parents(database, [hit], {name: {item_id: fingerprint}},
                                                max_chars=4, max_chunks=2)
            self.assertEqual(expanded[0]["document"], "关闭电源\n\n检查接地")
            withdrawn = expand_knowledge_parents(database, [hit], {name: {}}, max_chars=4, max_chunks=2)
            self.assertEqual(withdrawn, [hit])
            replaced = expand_knowledge_parents(database, [hit], {name: {item_id: "new"}},
                                               max_chars=4, max_chunks=2)
            self.assertEqual(replaced, [hit])

    def test_simple_comparison_preserves_existing_rewrite_budget(self):
        self.assertEqual(plan_comparison_queries("比较 E042 手册与 E043 手册的区别", ["原始改写"]),
                         (["E042 手册", "E043 手册", "原始改写"], "comparison"))
        self.assertEqual(plan_comparison_queries("E042 怎么处理", []), ([], "hybrid"))

    def test_vector_source_visibility_parent_and_cleanup_follow_file_lifecycle(self):
        from datetime import datetime, timedelta
        from unittest.mock import Mock

        from models.rag.vector_sources import (
            VectorSource, cleanup_one_source, publish_source, ready_vector_sources, revoke_source,
            start_source, vector_chunk_visible,
        )

        file_id, collection = "c" * 32, "private"
        metadata = {"source_managed": True, "source_file_id": file_id, "parent_id": "0", "chunk_index": 0}
        hit = {"document": "关闭电源", "collection": collection, "metadata": metadata}
        with isolated_storage() as (database, _):
            start_source(file_id, collection)
            ready = ready_vector_sources(database, [collection])
            self.assertFalse(vector_chunk_visible(metadata, ready[collection]))
            publish_source(file_id, collection, {"0": {"0": "关闭电源", "1": "检查接地"}})
            ready = ready_vector_sources(database, [collection])
            self.assertTrue(vector_chunk_visible(metadata, ready[collection]))
            expanded = expand_knowledge_parents(database, [hit], {}, max_chars=4, max_chunks=1,
                                                ready_vectors=ready)
            self.assertEqual(expanded[0]["document"], "关闭电源\n\n检查接地")
            revoke_source(file_id)
            self.assertFalse(vector_chunk_visible(metadata, ready_vector_sources(database, [collection])[collection]))
            with self.assertRaises(ValueError):
                publish_source(file_id, collection, {})
            chroma = Mock()
            chroma.get_documents_by_metadata.return_value = {"ids": ["child"]}
            chroma.delete_documents_by_ids.side_effect = [RuntimeError("temporary outage"), None]
            with self.assertRaises(RuntimeError):
                cleanup_one_source(lambda _: chroma)
            self.assertFalse(cleanup_one_source(lambda _: chroma))
            with database.transaction() as session:
                session.get(VectorSource, file_id).retry_at = datetime.now() - timedelta(seconds=1)
            self.assertTrue(cleanup_one_source(lambda _: chroma))
            self.assertEqual(chroma.delete_documents_by_ids.call_count, 2)
            self.assertFalse(cleanup_one_source(lambda _: chroma))

    def test_filter_and_followup_preserve_precise_constraints(self):
        from models.rag.planning import concise_followup, explicit_filters, matches_filters

        question = "请问E042怎么处理？[设备型号=E042][生效年份=2025]"
        filters = explicit_filters(question)
        self.assertTrue(matches_filters({"equipment_model": "E042", "effective_date": "2025-10-03"}, filters))
        self.assertFalse(matches_filters({"equipment_model": "E043", "effective_year": 2025}, filters))
        self.assertFalse(matches_filters({"equipment_model": "E042"}, filters))
        self.assertEqual(concise_followup(question, [question]), "E042")
        with self.assertRaises(ValueError):
            explicit_filters("[设备型号=E042][设备型号=E043]")


    def test_natural_language_filters_and_partial_comparison_evidence(self):
        from models.rag.planning import comparison_evidence, explicit_filters, strip_explicit_filters

        question = "比较E042手册与E043手册，部门为华东，2025年生效"
        self.assertEqual(explicit_filters(question), {"department": "华东", "effective_year": "2025"})
        self.assertEqual(strip_explicit_filters(question), "比较E042手册与E043手册")
        hits = [{"document": "E042 应先关闭电源"}, {"document": "E0430 应更换电池"}]
        self.assertEqual(comparison_evidence(("E042手册", "E043手册"), hits), [[1], []])
        with self.assertRaises(ValueError):
            explicit_filters("部门为华东，[部门=华南]")
