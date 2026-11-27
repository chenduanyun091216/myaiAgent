from unittest.mock import patch
from test.storage.support import isolated_storage_test
import asyncio

from models.chat import router as chat_router
from views import manager_view
from models.llm.reranker import _document_windows, _load_min_score


def test_reranker_has_no_universal_default_abstention_threshold():
    from models.llm import reranker as reranker_service

    original_score = reranker_service.config.RERANK_MIN_SCORE
    original_file = reranker_service.config.RERANK_CALIBRATION_FILE
    reranker_service.config.RERANK_MIN_SCORE = ""
    reranker_service.config.RERANK_CALIBRATION_FILE = ""
    try:
        assert _load_min_score() is None
    finally:
        reranker_service.config.RERANK_MIN_SCORE = original_score
        reranker_service.config.RERANK_CALIBRATION_FILE = original_file


def test_document_windows_cover_long_document_with_overlap():
    original_size = chat_router.config.RERANK_WINDOW_CHARS
    original_overlap = chat_router.config.RERANK_WINDOW_OVERLAP
    chat_router.config.RERANK_WINDOW_CHARS = 10
    chat_router.config.RERANK_WINDOW_OVERLAP = 2
    try:
        windows = _document_windows("01234567890123456789")
        assert windows == ["0123456789", "8901234567", "6789"]
    finally:
        chat_router.config.RERANK_WINDOW_CHARS = original_size
        chat_router.config.RERANK_WINDOW_OVERLAP = original_overlap


def test_finalize_rag_hits_bypasses_reranker_when_disabled():
    hits = [{"document": "一"}, {"document": "二"}, {"document": "三"}]
    stats = {}

    result = chat_router.finalize_rag_hits("问题", hits, False, 2, stats)

    assert result == hits[:2]
    assert stats["rerank_status"] == "disabled"
    assert stats["rerank_candidates"] == 3
    assert stats["rerank_output"] == 2


def test_finalize_rag_hits_uses_reranker_and_keeps_scores():
    hits = [{"document": "一"}, {"document": "二"}, {"document": "三"}]
    original = chat_router.rerank_documents

    def fake_rerank(_question, candidates, top_n, stats):
        assert candidates == hits
        assert top_n == 2
        stats["rerank_status"] = "ok"
        return [
            {**candidates[2], "rerank_score": 9.0},
            {**candidates[0], "rerank_score": 7.0},
        ]

    chat_router.rerank_documents = fake_rerank
    try:
        stats = {}
        result = chat_router.finalize_rag_hits("问题", hits, True, 2, stats)
        assert [item["document"] for item in result] == ["三", "一"]
        assert result[0]["rerank_score"] == 9.0
        assert stats["rerank_status"] == "ok"
    finally:
        chat_router.rerank_documents = original


def test_finalize_rag_hits_falls_back_to_rrf_order_on_failure():
    hits = [{"document": "一"}, {"document": "二"}, {"document": "三"}]
    original = chat_router.rerank_documents
    chat_router.rerank_documents = lambda *_args, **_kwargs: (_ for _ in ()).throw(RuntimeError("boom"))
    try:
        stats = {}
        result = chat_router.finalize_rag_hits("问题", hits, True, 2, stats)
        assert result == hits[:2]
        assert stats["rerank_status"] == "failed"
        assert stats["rerank_output"] == 2
    finally:
        chat_router.rerank_documents = original


def test_weighted_channel_rrf_uses_70_30_defaults():
    keyword_hits = [{"document": "关键词命中"}]
    vector_lists = [
        [{"document": "语义命中"}],
        [{"document": "语义命中"}],
    ]

    scores = chat_router._weighted_channel_rrf(keyword_hits, vector_lists)

    assert scores["语义命中"] > scores["关键词命中"]
    assert abs(scores["语义命中"] - 0.7 / 61) < 1e-12
    assert abs(scores["关键词命中"] - 0.3 / 61) < 1e-12


def test_expand_hierarchical_hits_includes_all_descendants():
    hits = [
        {
            "document": "年休假",
            "score": 0.8,
            "rerank_score": 1.2,
            "metadata": {
                "source_file": "员工手册.pdf",
                "hierarchy_path": "员工手册 > 3.4考勤管理制度 > 3.4.4休假类别 > 3.4.4.2年休假",
            },
        },
        {
            "document": "事假",
            "score": 0.7,
            "rerank_score": 0.9,
            "metadata": {
                "source_file": "员工手册.pdf",
                "hierarchy_path": "员工手册 > 3.4考勤管理制度 > 3.4.4休假类别 > 3.4.4.8事假",
            },
        },
    ]
    records = [
        {
            "source": "员工手册.pdf",
            "path": "员工手册 > 3.4考勤管理制度 > 3.4.4休假类别 > 3.4.4.2年休假",
            "chunk_index": 2,
            "document": "年休假",
        },
        {
            "source": "员工手册.pdf",
            "path": "员工手册 > 3.4考勤管理制度 > 3.4.4休假类别 > 3.4.4.3婚假",
            "chunk_index": 3,
            "document": "婚假",
        },
        {
            "source": "员工手册.pdf",
            "path": "员工手册 > 3.4考勤管理制度 > 3.4.4休假类别 > 3.4.4.8事假",
            "chunk_index": 8,
            "document": "事假",
        },
    ]

    expanded = chat_router._expand_hierarchical_hits(hits, records)

    assert len(expanded) == 1
    assert expanded[0]["metadata"]["hierarchy_expanded"] is True
    assert expanded[0]["document"] == "年休假\n\n婚假\n\n事假"
    assert expanded[0]["rerank_score"] == 1.2


def test_expand_hierarchical_hits_supports_two_level_paths():
    hits = [
        {"document": "安装", "metadata": {"source_file": "guide.md", "hierarchy_path": "指南 > 安装"}},
        {"document": "升级", "metadata": {"source_file": "guide.md", "hierarchy_path": "指南 > 升级"}},
    ]
    records = [
        {"source": "guide.md", "path": "指南 > 安装", "chunk_index": 1, "document": "安装"},
        {"source": "guide.md", "path": "指南 > 配置", "chunk_index": 2, "document": "配置"},
        {"source": "guide.md", "path": "指南 > 升级", "chunk_index": 3, "document": "升级"},
    ]

    expanded = chat_router._expand_hierarchical_hits(hits, records)

    assert len(expanded) == 1
    assert expanded[0]["metadata"]["hierarchy_path"] == "指南"
    assert expanded[0]["document"] == "安装\n\n配置\n\n升级"


def test_expand_hierarchical_hits_is_bounded_and_keeps_disjoint_groups():
    original_chunks = chat_router.config.RAG_HIERARCHY_MAX_CHUNKS
    original_chars = chat_router.config.RAG_HIERARCHY_MAX_CHARS
    chat_router.config.RAG_HIERARCHY_MAX_CHUNKS = 3
    chat_router.config.RAG_HIERARCHY_MAX_CHARS = 30
    hits = []
    records = []
    for section in ("休假", "薪酬"):
        for index in range(8):
            path = f"手册 > 制度 > {section} > 条目{index}"
            record = {
                "collection": "default",
                "source": "手册.pdf",
                "path": path,
                "chunk_index": index,
                "document": section + str(index) * 20,
                "id": f"{section}-{index}",
            }
            records.append(record)
            if index in (1, 6):
                hits.append({
                    "collection": "default",
                    "id": record["id"],
                    "document": record["document"],
                    "score": 1.0,
                    "metadata": {
                        "source_file": "手册.pdf",
                        "hierarchy_path": path,
                    },
                })
    try:
        expanded = chat_router._expand_hierarchical_hits(hits, records)
    finally:
        chat_router.config.RAG_HIERARCHY_MAX_CHUNKS = original_chunks
        chat_router.config.RAG_HIERARCHY_MAX_CHARS = original_chars

    assert len(expanded) == 2
    assert all(len(item["document"]) <= 30 for item in expanded)
    assert all(len(item["metadata"]["child_ids"]) <= 3 for item in expanded)
    assert {item["metadata"]["hierarchy_path"] for item in expanded} == {
        "手册 > 制度 > 休假",
        "手册 > 制度 > 薪酬",
    }


def test_retrieve_documents_reserves_exact_keyword_candidates_before_rerank():
    exact = "公司员工迟到按考勤制度处理"
    irrelevant = [f"语义候选{i}" for i in range(40)]

    class FakeDB:
        def get_all_documents(self):
            return {
                "documents": [exact, *irrelevant],
                "metadatas": [{} for _ in range(41)],
                "ids": ["exact", *[f"v{i}" for i in range(40)]],
            }

        def query_documents(self, _queries, _top_k):
            return {
                "documents": [irrelevant],
                "distances": [[i / 100 for i in range(40)]],
                "metadatas": [[{} for _ in range(40)]],
                "ids": [[f"v{i}" for i in range(40)]],
            }

    original = chat_router.get_chroma_db
    chat_router.get_chroma_db = lambda _name: FakeDB()
    chat_router._RAG_INDEX_CACHE.clear()
    try:
        hits = chat_router.retrieve_documents(
            "员工迟到如何处理", ["test"], 20, {}, False, 20,
        )
        assert any(item["id"] == "exact" for item in hits)
    finally:
        chat_router.get_chroma_db = original
        chat_router._RAG_INDEX_CACHE.clear()


def test_retrieve_documents_marks_all_channel_failures_as_failed():
    class BrokenDB:
        def get_all_documents(self):
            raise RuntimeError("bm25 unavailable")

        def query_documents(self, _queries, _top_k):
            raise RuntimeError("vector unavailable")

    original = chat_router.get_chroma_db
    chat_router.get_chroma_db = lambda _name: BrokenDB()
    chat_router._RAG_INDEX_CACHE.clear()
    try:
        stats = {}
        assert chat_router.retrieve_documents("问题", ["broken"], 20, stats, False, 5) == []
        assert stats["status"] == "failed"
    finally:
        chat_router.get_chroma_db = original
        chat_router._RAG_INDEX_CACHE.clear()


def test_rag_prompt_respects_total_document_character_budget():
    original = chat_router.config.RAG_LLM_MAX_CHARS
    chat_router.config.RAG_LLM_MAX_CHARS = 12
    try:
        content = chat_router.build_rag_content(
            "问题", [{"document": "甲" * 10}, {"document": "乙" * 10}],
        )
        evidence = content.split("\n\n【当前问题】", 1)[0]
        assert "1. " + "甲" * 6 in evidence
        assert "2. " + "乙" * 6 in evidence
    finally:
        chat_router.config.RAG_LLM_MAX_CHARS = original


def test_retrieve_documents_searches_original_and_rewritten_questions():
    class FakeDB:
        def __init__(self):
            self.queries = []

        def get_all_documents(self):
            return {
                "documents": ["原问题知识", "独立问题知识"],
                "metadatas": [{}, {}],
                "ids": ["1", "2"],
            }

        def query_documents(self, queries, _top_k):
            self.queries = list(queries)
            return {
                "documents": [
                    ["原问题知识"] if i == 0 else ["独立问题知识"]
                    for i, _ in enumerate(queries)
                ],
                "distances": [[0.1] for _ in queries],
                "metadatas": [[{}] for _ in queries],
                "ids": [[str(i)] for i, _ in enumerate(queries)],
            }

    db = FakeDB()
    original_chroma = chat_router.get_chroma_db
    chat_router.get_chroma_db = lambda _name: db
    chat_router._RAG_INDEX_CACHE.clear()
    try:
        stats = {}
        result = chat_router.retrieve_documents(
            "原问题", ["test"], 5, stats, False, 5,
            ["补全后的独立问题"], "补全后的独立问题",
        )
        assert db.queries[:2] == ["原问题", "补全后的独立问题"]
        assert stats["query_variants"] == 2
        assert {item["document"] for item in result} == {"原问题知识", "独立问题知识"}
    finally:
        chat_router.get_chroma_db = original_chroma
        chat_router._RAG_INDEX_CACHE.clear()


def test_reranker_returns_top_n_even_when_scores_are_negative():
    from models.llm import reranker as reranker_service

    original_model = reranker_service._instance

    class FakeReranker:
        def score(self, _question, documents):
            return [-0.2, 0.3][:len(documents)]

    reranker_service._instance = FakeReranker()
    try:
        result = reranker_service.rerank_documents(
            "查询叶鑫的家庭成员",
            [{"document": "无关知识"}, {"document": "叶鑫的家庭成员信息"}],
            8,
            {},
        )
        assert [item["document"] for item in result] == ["叶鑫的家庭成员信息", "无关知识"]
    finally:
        reranker_service._instance = original_model


def test_reranker_abstains_below_calibrated_score():
    from models.llm import reranker as reranker_service

    original_model = reranker_service._instance
    original_threshold = reranker_service.config.RERANK_MIN_SCORE

    class FakeReranker:
        def score(self, _question, documents):
            return [-0.2 for _document in documents]

    reranker_service._instance = FakeReranker()
    reranker_service.config.RERANK_MIN_SCORE = "0.5"
    try:
        stats = {}
        result = reranker_service.rerank_documents(
            "不存在的知识", [{"document": "不相关内容"}], 5, stats,
        )
        assert result == []
        assert stats["rerank_acceptance"] == "calibrated"
        assert stats["answerable"] is False
        assert stats["rerank_rejected"] == 1
    finally:
        reranker_service._instance = original_model
        reranker_service.config.RERANK_MIN_SCORE = original_threshold


def test_candidate_identity_keeps_same_text_from_different_collections():
    class FakeDB:
        def get_all_documents(self):
            return {"documents": ["相同条款"], "metadatas": [{}], "ids": ["same-id"]}

        def query_documents(self, _queries, _top_k):
            return {
                "documents": [["相同条款"]],
                "distances": [[0.1]],
                "metadatas": [[{}]],
                "ids": [["same-id"]],
            }

    original = chat_router.get_chroma_db
    chat_router.get_chroma_db = lambda _name: FakeDB()
    chat_router._RAG_INDEX_CACHE.clear()
    try:
        hits = chat_router.retrieve_documents(
            "相同条款", ["one", "two"], 4, {}, False, 4,
        )
        assert {(hit["collection"], hit["id"]) for hit in hits} == {
            ("one", "same-id"), ("two", "same-id"),
        }
    finally:
        chat_router.get_chroma_db = original
        chat_router._RAG_INDEX_CACHE.clear()


def test_bm25_keeps_short_acronyms_and_ignores_internal_metadata():
    tokens = chat_router._tokenize("API ERP KPI HR")
    assert {"api", "erp", "kpi", "hr"}.issubset(set(tokens))
    index = chat_router._InvertedIndex(
        ["接口认证"],
        [{"title": "API规范", "content_hash": "INTERNALHASH", "created_at": "2099-01-01"}],
        ["1"],
    )
    assert "api" in index.postings
    assert "internalhash" not in index.postings
    assert "2099" not in index.postings


def test_bm25_keeps_domain_bearing_generic_nouns():
    tokens = set(chat_router._tokenize("查询公司编号和合同内容"))
    assert {"公司", "编号", "内容"}.issubset(tokens)


def test_rag_references_are_bounded_and_keep_source_metadata():
    original = chat_router.config.RAG_REFERENCE_MAX_CHARS
    chat_router.config.RAG_REFERENCE_MAX_CHARS = 5
    try:
        references = chat_router.build_rag_references([{
            "id": "doc-1",
            "collection": "manuals",
            "document": "abcdefghij",
            "metadata": {"source_file": "手册.pdf", "page": 7, "hierarchy_path": "制度 > 休假"},
            "rerank_score": 1.5,
        }])
    finally:
        chat_router.config.RAG_REFERENCE_MAX_CHARS = original
    assert references == [{
        "id": "doc-1",
        "document": "abcde",
        "collection": "manuals",
        "source": "手册.pdf",
        "page": 7,
        "hierarchy_path": "制度 > 休假",
        "rerank_score": 1.5,
    }]


@isolated_storage_test
def test_chat_config_validates_rerank_limits():
    class FakeRedis:
        def set(self, _key, _value):
            return True

    original_redis = chat_router.get_redis
    original_config = chat_router.get_chat_config
    chat_router.get_redis = lambda: FakeRedis()
    chat_router.get_chat_config = lambda: dict(chat_router.config.CHAT_ROUTER_DEFAULT_CONFIG)
    try:
        updated = chat_router.update_chat_config({
            "rag_top_k": 20,
            "rag_llm_top_n": 5,
            "rerank_enabled": True,
            "query_rewrite_history_rounds": 4,
        })
        assert updated["rag_top_k"] == 20
        assert updated["rag_llm_top_n"] == 5
        assert updated["rerank_enabled"] is True
        assert updated["query_rewrite_history_rounds"] == 4

        updated = chat_router.update_chat_config({"rag_top_k": 10, "rag_llm_top_n": 5})
        assert updated["rag_top_k"] == 10
        assert updated["rag_llm_top_n"] == 5
        updated = chat_router.update_chat_config({"rag_collection": []})
        assert updated["rag_enabled"] is False
        updated = chat_router.update_chat_config({"rag_collection": ["books"], "rag_enabled": False})
        assert updated["rag_enabled"] is True

        for patch in (
            {"rag_top_k": 1, "rag_llm_top_n": 1},
            {"rag_top_k": 51, "rag_llm_top_n": 10},
            {"rag_top_k": 20, "rag_llm_top_n": 11},
            {"query_rewrite_history_rounds": 0},
            {"sql_enabled": "true"},
            {"sql_table_scope": "demo*"},
            {"sql_enabled": True, "sql_table_scope": []},
        ):
            try:
                chat_router.update_chat_config(patch)
            except chat_router.InvalidRequestException:
                pass
            else:
                raise AssertionError(f"expected invalid config: {patch}")
    finally:
        chat_router.get_redis = original_redis
        chat_router.get_chat_config = original_config


@isolated_storage_test
def test_chat_config_recovers_rag_enabled_from_collection_scope():
    import models.chat.intent as chat_intent

    original_loader = chat_intent.load_setting
    original_cache = dict(chat_intent._config_cache)
    chat_intent._config_cache.update(ts=0.0, cfg=None)
    chat_intent.load_setting = lambda _key: {"rag_enabled": False, "rag_collection": ["books"]}
    try:
        assert chat_intent.get_chat_config()["rag_enabled"] is True
    finally:
        chat_intent.load_setting = original_loader
        chat_intent._config_cache.update(original_cache)


def test_default_chat_config_does_not_assume_a_business_table():
    defaults = chat_router.config.CHAT_ROUTER_DEFAULT_CONFIG
    assert defaults["sql_enabled"] is False
    assert defaults["sql_table_scope"] == []


@isolated_storage_test
def test_chat_config_scope_update_schedules_schema_refresh():
    import models.cache.schema as schema_cache

    original_redis = chat_router.get_redis
    original_config = chat_router.get_chat_config
    original_schedule = schema_cache.schedule_refresh
    scheduled = []
    chat_router.get_redis = lambda: type("FakeRedis", (), {"set": lambda *_args: True})()
    chat_router.get_chat_config = lambda: {
        **chat_router.config.CHAT_ROUTER_DEFAULT_CONFIG,
        "sql_table_scope": ["old_table"],
    }
    schema_cache.schedule_refresh = lambda reason: scheduled.append(reason)
    try:
        chat_router.update_chat_config({"sql_table_scope": ["new_table"]})
        assert scheduled == ["sql_table_scope_saved"]
    finally:
        chat_router.get_redis = original_redis
        chat_router.get_chat_config = original_config
        schema_cache.schedule_refresh = original_schedule


def test_manager_app_config_reads_and_writes_rerank_fields():
    class FakeRequest:
        def __init__(self, data):
            self.data = data

        async def json(self):
            return self.data

    originals = (
        manager_view._manager_permission,
        manager_view.aget_app_config,
        manager_view.update_app_config,
        manager_view.aget_chat_config,
        manager_view.aupdate_chat_config,
    )
    captured = []
    manager_view._manager_permission = lambda _request, _permission: True
    manager_view.aget_app_config = lambda **_: {"privacy_enabled": True, "rag_top_k": 5, "cookie_aes_key": "secret-value"}
    manager_view.update_app_config = lambda patch: {"privacy_enabled": True, "rag_top_k": int(patch["rag_top_k"])}
    manager_view.aget_chat_config = lambda: {
        "rag_top_k": 20,
        "rerank_enabled": True,
        "rag_llm_top_n": 5,
        "sql_enabled": False,
        "sql_table_scope": [],
        "rag_enabled": False,
        "rag_collection": [],
    }

    def fake_update(patch):
        captured.append(patch)
        return {**manager_view.aget_chat_config(), **patch, "rag_top_k": int(patch["rag_top_k"]), "rag_llm_top_n": int(patch["rag_llm_top_n"])}

    manager_view.aupdate_chat_config = fake_update
    try:
        read_result = asyncio.run(manager_view.manager_app_config(None))
        assert "cookie_aes_key" not in read_result["config"]
        assert read_result["config"]["cookie_aes_key_configured"] is True
        assert read_result["config"]["rerank_enabled"] is True
        assert read_result["config"]["rag_llm_top_n"] == 5
        assert read_result["config"]["rag_enabled"] is False

        enabled_request = FakeRequest({
            "cookie_aes_key": "1234567890abcdef",
            "sql_table_scope": ["personnel"],
            "rag_collection": ["knowledge"],
            "rag_top_k": "20",
            "rerank_enabled": True,
            "rag_llm_top_n": "5",
        })
        with patch("agent.agent_toolkit.database.validate_configured_table_scope"):
            write_result = asyncio.run(manager_view.manager_app_config_update(enabled_request))
        assert write_result["config"]["rerank_enabled"] is True
        assert write_result["config"]["rag_llm_top_n"] == 5
        assert write_result["config"]["rag_enabled"] is True
        assert captured[-1] == {
            "sql_table_scope": ["personnel"], "sql_enabled": True,
            "rag_collection": ["knowledge"], "rag_enabled": True,
            "rag_top_k": "20", "rerank_enabled": True, "rag_llm_top_n": "5",
        }
        disabled_request = FakeRequest({
            "sql_table_scope": [], "rag_collection": [], "rag_top_k": "20",
            "rerank_enabled": True, "rag_llm_top_n": "5",
        })
        with patch("agent.agent_toolkit.database.validate_configured_table_scope"):
            asyncio.run(manager_view.manager_app_config_update(disabled_request))
        assert captured[-1]["sql_enabled"] is False
        assert captured[-1]["rag_enabled"] is False
    finally:
        (
            manager_view._manager_permission,
            manager_view.aget_app_config,
            manager_view.update_app_config,
            manager_view.aget_chat_config,
            manager_view.aupdate_chat_config,
        ) = originals


if __name__ == "__main__":
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for fn in tests:
        fn()
    print(f"reranker tests passed: {len(tests)}")
