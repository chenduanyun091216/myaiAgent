import asyncio
import json
import time
from unittest.mock import patch

import models.chat.sessions as session_service
from models.chat.sessions import SessionService
from models.chat import router as chat_router
from models.exceptions import ServiceUnavailableException
from views import session_view
from client.llm_client import _stream_chunks_from_payload, _stream_increment


from test.storage.support import isolated_storage_test


GENERAL_ANSWER_INTRO = "本次未能从数据库和知识库获取可用答案，以下是通用回答。\n\n"


@isolated_storage_test
def test_save_message_writes_updated_at():
    ss = SessionService()
    ss.save_message('s1', 'user', '你好')
    ss.bind_user_session('u1', 's1')
    row = ss.get_user_sessions('u1')[0]
    assert row['updated_at'] > 0
    assert ss.get_history('s1') == [{'role': 'user', 'content': '你好'}]


@isolated_storage_test
def test_user_session_chat_mode_roundtrips_and_is_removed_with_session():
    ss = SessionService()
    assert ss.bind_user_session('u1', 's1', '查询会话', 'search', 'agent')
    assert ss.get_user_sessions('u1')[0]['mode'] == 'search'
    assert ss.update_user_session_chat_mode('u1', 's1', 'llm', 'toolkit')
    assert ss.get_session_chat_mode('s1') == {'mode': 'llm', 'sql_mode': 'toolkit'}
    assert ss.update_user_session_chat_mode('u1', 's1', 'search', 'agent', True)
    assert ss.get_user_sessions('u1')[0]['database_search'] is True
    assert ss.update_user_session_chat_mode('u1', 's1', 'llm', 'agent', False)
    assert ss.bind_user_session('u1', 's1', 'query session', 'search', 'toolkit')
    assert ss.get_session_chat_mode('s1') == {'mode': 'llm', 'sql_mode': 'agent', 'database_search': False}
    assert ss.update_user_session_chat_mode('u1', 's1', 'search', 'agent')
    assert ss.get_user_sessions('u1')[0]['database_search'] is False
    ss.delete_session('s1')
    assert ss.get_session_chat_mode('s1') == {}
    assert ss.get_user_sessions('u1') == []


@isolated_storage_test
def test_trim_to_summary_keeps_history_in_chronological_order():
    ss = SessionService()
    ss.save_message('s1', 'user', '旧消息')
    keep = [{'role': 'user', 'content': '最近的问题'}, {'role': 'assistant', 'content': '最近的回答'}]
    assert ss.trim_to_summary('s1', '历史摘要', keep)
    assert ss.get_history('s1') == [{'role': 'system', 'content': '历史摘要'}, *keep]
    assert ss.get_full_history('s1') == [{'role': 'user', 'content': '旧消息'}]


@isolated_storage_test
def test_trim_to_summary_does_not_overwrite_messages_saved_during_summary():
    ss = SessionService()
    ss.save_message('s1', 'user', '旧问题')
    snapshot = ss.get_history('s1')
    ss.save_message('s1', 'assistant', '新消息')
    assert not ss.trim_to_summary('s1', '摘要', snapshot, expected_history=snapshot)
    assert ss.get_history('s1')[-1]['content'] == '新消息'


@isolated_storage_test
def test_save_message_with_extra_fields_roundtrips():
    ss = SessionService()
    ss.save_message('s1', 'assistant', '回答', extra={'elapsed_seconds': 12.34, 'sql_stats': {'status': 'ok'}})
    ss.save_message('s1', 'user', '你好')
    ss.save_message('s1', 'assistant', '防覆盖', extra={'role': 'hacker', 'content': '覆盖'})
    history = ss.get_full_history('s1')
    assert history[0]['elapsed_seconds'] == 12.34
    assert history[0]['sql_stats']['status'] == 'ok'
    assert history[1] == {'role': 'user', 'content': '你好'}
    assert history[2] == {'role': 'assistant', 'content': '防覆盖'}


@isolated_storage_test
def test_attachment_refs_resolve_canonical_file_metadata_for_history():
    class FakeStorage:
        def get_file(self, file_id):
            return self.file_ref(file_id)

        def file_ref(self, file_id):
            assert file_id == 'a' * 32
            return {
                'file_id': file_id,
                'filename': '说明.pdf',
                'media_type': 'application/pdf',
                'size_bytes': 12,
                'sha256': 'b' * 64,
                'download_url': f'/jxai/apijson/files/{file_id}/download',
            }

    original_storage = session_view.FileStorageService
    session_view.FileStorageService = lambda: FakeStorage()
    try:
        refs = session_view._attachment_refs([{'file_id': 'a' * 32}])
        assert refs[0]['filename'] == '说明.pdf'
        assert refs[0]['download_url'].endswith('/' + 'a' * 32 + '/download')
    finally:
        session_view.FileStorageService = original_storage


@isolated_storage_test
def test_session_chat_returns_verified_sql_answer_without_second_llm_call():
    class FakeRequest:
        async def json(self):
            return {"session_id": "s1", "content": "南昌有多少员工", "mode": "search"}

        async def is_disconnected(self):
            return False

    class FakeSession:
        def __init__(self):
            self.messages = []

        def get_history(self, _session_id):
            return []

        def save_message(self, _session_id, role, content, extra=None):
            self.messages.append({"role": role, "content": content, "extra": extra})
            return True

        def message_count(self, _session_id):
            return len(self.messages)

        def bind_user_session(self, *_args):
            return True

    class NeverCalledClient:
        async def achat(self, **_kwargs):
            raise AssertionError("SQL 成稿不应再调用普通 LLM 改写")

    fake_session = FakeSession()
    original_session = session_view._session_service
    original_client = session_view.get_llm_client
    original_config = chat_router.get_chat_config
    original_sql = chat_router.search_sql_agent
    session_view._session_service = lambda: fake_session
    session_view.get_llm_client = lambda: NeverCalledClient()
    chat_router.get_chat_config = lambda: {
        "sql_enabled": True, "rag_enabled": False,
        "sql_table_scope": [], "sql_history_rounds": 2,
    }
    def verified_sql_answer(*args):
        args[4]["has_data"] = True
        return "员工总数 2347 人，男性 1741 人，女性 606 人。"

    chat_router.search_sql_agent = verified_sql_answer
    try:
        response = asyncio.run(session_view.session_chat(FakeRequest()))
        assert response["success"] is True
        assert response["route"] == "sql"
        assert response["content"] == "员工总数 2347 人，男性 1741 人，女性 606 人。"
        assert fake_session.messages[-1]["content"] == response["content"]
    finally:
        session_view._session_service = original_session
        session_view.get_llm_client = original_client
        chat_router.get_chat_config = original_config
        chat_router.search_sql_agent = original_sql


@isolated_storage_test
def test_rag_search_uses_resolved_question_without_full_chat_history():
    class FakeRequest:
        async def json(self):
            return {"session_id": "s1", "content": "这个怎么办", "mode": "search"}

        async def is_disconnected(self):
            return False

    class FakeSession:
        def __init__(self):
            self.messages = []

        def get_history(self, _session_id):
            return [
                {"role": "user", "content": "如何申请居民用电"},
                {"role": "assistant", "content": "旧回答不得进入本轮生成。"},
            ]

        def save_message(self, _session_id, role, content, extra=None):
            self.messages.append({"role": role, "content": content, "extra": extra})
            return True

        def message_count(self, _session_id):
            return len(self.messages)

        def bind_user_session(self, *_args):
            return True

    class IsolatedClient:
        def __init__(self):
            self.calls = 0

        async def achat(self, messages, **_kwargs):
            self.calls += 1
            if self.calls == 1:
                assert "如何申请居民用电" in messages[-1]["content"]
                assert "旧回答不得进入本轮生成" in messages[-1]["content"]
                return {
                    "success": True,
                    "data": {"choices": [{"message": {"content": (
                        '{"requires_context":true,"standalone_query":'
                        '"如何申请居民用电，应当怎么办","confidence":0.96}'
                    )}}]},
                }
            assert len(messages) == 2
            assert messages[0] == {"role": "system", "content": chat_router.RAG_SYSTEM_PROMPT}
            assert "旧回答不得进入本轮生成" not in messages[1]["content"]
            assert "【当前问题】\n这个怎么办" in messages[1]["content"]
            assert "【指代补全后的独立问题】\n如何申请居民用电，应当怎么办" in messages[1]["content"]
            return {"success": True, "data": {"choices": [{"message": {"content": "办理说明"}}]}}

    captured = {}
    fake_session = FakeSession()
    original_session = session_view._session_service
    original_client = session_view.get_llm_client
    original_app_config = session_view.get_app_config
    original_config = chat_router.get_chat_config
    original_sql = chat_router.search_sql_agent
    original_rag = chat_router.retrieve_authorized_documents
    session_view._session_service = lambda: fake_session
    session_view.get_llm_client = lambda: IsolatedClient()
    session_view.get_app_config = lambda: {"manager_chat_rewrite_enabled": True}
    chat_router.get_chat_config = lambda: {
        "sql_enabled": True, "rag_enabled": True,
        "sql_table_scope": ["any_table"],
        "rag_collection": ["books"], "rag_top_k": 20,
        "rerank_enabled": True, "rag_llm_top_n": 5,
    }
    def sql_must_not_run(*_args):
        raise AssertionError("知识型问题不应启动 SQL")

    chat_router.search_sql_agent = sql_must_not_run

    def retrieve(_username, question, _collections, _top_k, _stats, _rerank, _top_n, variants, rerank_question, **_kwargs):
        captured.update({
            "question": question,
            "variants": variants,
            "rerank_question": rerank_question,
        })
        return [{"document": "居民用电申请应提交身份证明。"}]

    chat_router.retrieve_authorized_documents = retrieve
    try:
        response = asyncio.run(session_view.session_chat(FakeRequest()))
        assert captured == {
            "question": "这个怎么办",
            "variants": ["如何申请居民用电，应当怎么办"],
            "rerank_question": "如何申请居民用电，应当怎么办",
        }
        assert response["route"] == "rag"
        assert response["content"] == "办理说明"
        assert "数据库" not in fake_session.messages[-1]["content"]
        assert response["stats"]["query_rewrite"]["context_used"] is True
        assert response["stats"]["query_rewrite"]["intent"] == "knowledge"
        assert response["stats"]["query_rewrite"]["sql_selected"] is False
        assert response["stats"]["query_rewrite"]["total_ms"] >= 0
        assert response["stats"]["generation"]["status"] == "ok"
        assert response["stats"]["generation"]["total_ms"] >= 0
    finally:
        session_view._session_service = original_session
        session_view.get_llm_client = original_client
        session_view.get_app_config = original_app_config
        chat_router.get_chat_config = original_config
        chat_router.search_sql_agent = original_sql
        chat_router.retrieve_authorized_documents = original_rag


@isolated_storage_test
def test_contextual_followup_with_verified_sql_history_requires_query():
    class FakeRequest:
        async def json(self):
            return {
                "session_id": "s1",
                "content": "基于这批人，做一个详细的画像分析报告吧",
                "mode": "search",
                "sql_mode": "toolkit",
            }

        async def is_disconnected(self):
            return False

    class FakeSession:
        def __init__(self):
            self.messages = []

        def get_history(self, _session_id):
            return [
                {"role": "user", "content": "查一下茨坪所人员清单"},
                {
                    "role": "assistant",
                    "content": "查询到 21 人。",
                    "sql_stats": {"status": "ok", "has_data": True},
                },
            ]

        def save_message(self, _session_id, role, content, extra=None):
            self.messages.append({"role": role, "content": content, "extra": extra})
            return True

        def message_count(self, _session_id):
            return len(self.messages)

        def bind_user_session(self, *_args):
            return True

    class RewriteClient:
        async def achat(self, messages, **_kwargs):
            assert "茨坪所人员清单" in messages[-1]["content"]
            return {
                "success": True,
                "data": {"choices": [{"message": {"content": (
                    '{"requires_context":true,"standalone_query":'
                    '"基于茨坪供电所21人人员清单做详细画像分析","confidence":0.99}'
                )}}]},
            }

    captured = {}
    fake_session = FakeSession()
    originals = (
        session_view._session_service, session_view.get_llm_client,
        session_view.get_app_config, chat_router.get_chat_config,
        chat_router.search_sql_agent,
    )
    session_view._session_service = lambda: fake_session
    session_view.get_llm_client = lambda: RewriteClient()
    session_view.get_app_config = lambda: {"manager_chat_rewrite_enabled": True}
    chat_router.get_chat_config = lambda: {
        "sql_enabled": True, "rag_enabled": False,
        "sql_table_scope": [], "sql_history_rounds": 3,
        "query_rewrite_history_rounds": 3,
    }

    def search_sql(*args):
        captured["require_query"] = args[-1]
        stats = args[4]
        stats.update({"status": "ok", "has_data": True})
        return "画像报告"

    chat_router.search_sql_agent = search_sql
    try:
        response = asyncio.run(session_view.session_chat(FakeRequest()))
        assert captured["require_query"] is True
        assert response["content"] == "画像报告"
        assert response["stats"]["query_rewrite"]["requires_sql_query"] is True
    finally:
        (
            session_view._session_service, session_view.get_llm_client,
            session_view.get_app_config, chat_router.get_chat_config,
            chat_router.search_sql_agent,
        ) = originals


@isolated_storage_test
def test_sql_agent_answer_without_query_data_falls_back_to_rag():
    from agent.agent_toolkit.service import toolkit_chat_service

    original_search = toolkit_chat_service.search
    original_config = chat_router.get_chat_config
    toolkit_chat_service.search = lambda _payload: {
        "markdown": "数据库中没有关于佰聆的资料。",
        "timing": {"events": [], "total_ms": 1},
        "has_data": False,
    }
    chat_router.get_chat_config = lambda: {"privacy_enabled": True}
    try:
        stats = {}
        assert chat_router.search_sql_agent("佰聆是一家什么公司", stats=stats, sql_mode="toolkit") == ""
        assert stats["has_data"] is False
        assert stats["tool_calls"] == 0
    finally:
        toolkit_chat_service.search = original_search
        chat_router.get_chat_config = original_config


@isolated_storage_test
def test_required_sql_query_without_query_event_is_failure():
    from agent.agent_toolkit.service import toolkit_chat_service

    original_search = toolkit_chat_service.search
    original_config = chat_router.get_chat_config
    toolkit_chat_service.search = lambda _payload: {
        "markdown": "我无法从数据库获取该信息。",
        "timing": {"events": [{"type": "llm"}], "total_ms": 1},
        "has_data": False,
    }
    chat_router.get_chat_config = lambda: {"privacy_enabled": False}
    try:
        stats = {}
        try:
            chat_router.search_sql_agent(
                "基于这批人做画像分析",
                stats=stats,
                sql_mode="toolkit",
                require_query=True,
            )
        except ServiceUnavailableException:
            pass
        else:
            raise AssertionError("必须查询的请求不应将零查询结果当作空数据")
        assert stats["status"] == "failed"
        assert stats["error_kind"] == "required_query_not_executed"
    finally:
        toolkit_chat_service.search = original_search
        chat_router.get_chat_config = original_config


@isolated_storage_test
def test_sql_search_agent_does_not_append_raw_session_history():
    from agent.agent_toolkit.service import toolkit_chat_service

    captured = {}
    original_search = toolkit_chat_service.search
    original_config = chat_router.get_chat_config

    def search(payload):
        captured.update(payload)
        return {
            "markdown": "当前问题结果",
            "timing": {"events": [], "total_ms": 1},
            "has_data": True,
        }

    toolkit_chat_service.search = search
    chat_router.get_chat_config = lambda: {"privacy_enabled": True}
    try:
        answer = chat_router.search_sql_agent(
            "独立改写后的当前问题",
            history=[
                {"role": "user", "content": "历史旧问题"},
                {"role": "assistant", "content": "历史旧答案"},
            ],
            history_rounds=2,
            sql_mode="toolkit",
            model="qwen2.5:7b",
        )
        assert answer == "当前问题结果"
        assert captured["question"] == "独立改写后的当前问题"
        assert captured["model"] == "qwen2.5:7b"
        assert "历史旧问题" not in captured["question"]
        assert "历史旧答案" not in captured["question"]
    finally:
        toolkit_chat_service.search = original_search
        chat_router.get_chat_config = original_config


@isolated_storage_test
def test_sql_question_keeps_current_query_ahead_of_contextual_rewrite():
    question = chat_router.build_sql_question(
        "这些人中只查询2026年8月的数据",
        "查询九江公司员工中2026年8月的数据",
    )

    assert "【当前问题】\n这些人中只查询2026年8月的数据" in question
    assert "【指代补全后的独立问题】\n查询九江公司员工中2026年8月的数据" in question
    assert "当前问题中明确出现的实体、时间、数字、指标和过滤条件优先" in question


@isolated_storage_test
def test_sql_irrelevant_result_text_falls_back_to_rag():
    answer = (
        "根据查询结果，无法提供关于“小粽粽”和“糖糖”的详细信息。"
        "查询结果仅包含用户ID为11316、姓名为谢宗杰的用户信息及其工作经历，"
        "未涉及“小粽粽”或“糖糖”的相关内容。"
    )

    assert chat_router._is_no_result_answer(answer) is True


@isolated_storage_test
def test_sql_verified_data_is_not_discarded_by_partial_no_result_text():
    """SQL 已返回真实行时，成稿中的局部“未查询到”不能覆盖 has_data。"""
    from agent.agent_toolkit.service import toolkit_chat_service

    original_search = toolkit_chat_service.search
    original_config = chat_router.get_chat_config
    toolkit_chat_service.search = lambda _payload: {
        "markdown": (
            "根据系统数据，未查询到美国求学记录。\n"
            "教育经历：中南林业科技大学，通信工程，2009-2013。"
        ),
        "timing": {"events": [], "total_ms": 1},
        "has_data": True,
        "answer_source": "llm_redacted",
        "validation": {"resolution": "redacted", "output_status": "passed", "partial_answer": True,
                       "raw_answer": "test-only data must not enter stats"},
    }
    chat_router.get_chat_config = lambda: {"privacy_enabled": True}
    try:
        stats = {}
        answer = chat_router.search_sql_agent("查询教育经历", stats=stats, sql_mode="toolkit")
        assert "中南林业科技大学" in answer
        assert stats["has_data"] is True
        assert stats["answer_source"] == "llm_redacted"
        assert stats["validation"]["resolution"] == "redacted"
        assert stats["validation"]["output_status"] == "passed"
        assert stats["validation"]["partial_answer"] is True
        assert "raw_answer" not in stats["validation"]
    finally:
        toolkit_chat_service.search = original_search
        chat_router.get_chat_config = original_config


@isolated_storage_test
def test_search_mode_generates_general_answer_from_the_original_question():
    """SQL 与 RAG 都无结果时，用原始问题生成通用说明。"""
    class FakeRequest:
        async def json(self):
            return {"session_id": "s1", "content": "查询不存在的人员", "mode": "search"}

        async def is_disconnected(self):
            return False

    class FakeSession:
        def __init__(self):
            self.messages = []

        def get_history(self, _session_id):
            return []

        def save_message(self, _session_id, role, content, extra=None):
            self.messages.append({"role": role, "content": content, "extra": extra})
            return True

        def message_count(self, _session_id):
            return len(self.messages)

        def bind_user_session(self, *_args):
            return True

    class GeneralAnswerClient:
        async def achat(self, messages, **_kwargs):
            assert messages[1:] == [{"role": "user", "content": "查询不存在的人员"}]
            return {"success": True, "data": {"choices": [{"message": {"content": "可向人事部门核实人员名册。"}}]}}

    fake_session = FakeSession()
    original_session = session_view._session_service
    original_client = session_view.get_llm_client
    original_config = chat_router.get_chat_config
    original_sql = chat_router.search_sql_agent
    original_rag = chat_router.retrieve_authorized_documents
    session_view._session_service = lambda: fake_session
    session_view.get_llm_client = lambda: GeneralAnswerClient()
    chat_router.get_chat_config = lambda: {
        "sql_enabled": True, "rag_enabled": True,
        "sql_table_scope": [], "sql_history_rounds": 2,
        "rag_collection": ["books"], "rag_top_k": 20,
        "rerank_enabled": True, "rag_llm_top_n": 5,
    }
    chat_router.search_sql_agent = lambda *args: ""
    chat_router.retrieve_authorized_documents = lambda *_args, **_kwargs: []
    try:
        response = asyncio.run(session_view.session_chat(FakeRequest()))
        assert response["success"] is True
        assert response["content"] == GENERAL_ANSWER_INTRO + "可向人事部门核实人员名册。"
    finally:
        session_view._session_service = original_session
        session_view.get_llm_client = original_client
        chat_router.get_chat_config = original_config
        chat_router.search_sql_agent = original_sql
        chat_router.retrieve_authorized_documents = original_rag


@isolated_storage_test
def test_search_mode_preserves_rag_failure_in_diagnostics_after_general_answer():
    class FakeRequest:
        async def json(self):
            return {"session_id": "s1", "content": "查询资料", "mode": "search"}

        async def is_disconnected(self):
            return False

    class FakeSession:
        def __init__(self):
            self.messages = []

        def get_history(self, _session_id):
            return []

        def save_message(self, _session_id, role, content, extra=None):
            self.messages.append({"role": role, "content": content, "extra": extra})
            return True

        def message_count(self, _session_id):
            return len(self.messages)

        def bind_user_session(self, *_args):
            return True

    class GeneralAnswerClient:
        async def achat(self, messages, **_kwargs):
            assert messages[1:] == [{"role": "user", "content": "查询资料"}]
            return {"success": True, "data": {"choices": [{"message": {"content": "请提供要查询的主题。"}}]}}

    fake_session = FakeSession()
    originals = (
        session_view._session_service, session_view.get_llm_client,
        chat_router.get_chat_config, chat_router.retrieve_authorized_documents,
    )
    session_view._session_service = lambda: fake_session
    session_view.get_llm_client = lambda: GeneralAnswerClient()
    chat_router.get_chat_config = lambda: {
        "sql_enabled": False, "rag_enabled": True,
        "rag_collection": ["broken"], "rag_top_k": 20,
        "rerank_enabled": True, "rag_llm_top_n": 5,
    }

    def failed_retrieve(_username, _question, _collections, _top_k, stats, *_args, **_kwargs):
        stats["status"] = "failed"
        return []

    chat_router.retrieve_authorized_documents = failed_retrieve
    try:
        response = asyncio.run(session_view.session_chat(FakeRequest()))
        assert response["success"] is True
        assert response["route"] == "search-empty"
        assert response["content"] == GENERAL_ANSWER_INTRO + "请提供要查询的主题。"
        assert response["error"] is None
        assert response["stats"]["rag"]["status"] == "failed"
    finally:
        (
            session_view._session_service, session_view.get_llm_client,
            chat_router.get_chat_config, chat_router.retrieve_authorized_documents,
        ) = originals


@isolated_storage_test
def test_session_chat_combines_verified_sql_and_rag_evidence():
    class FakeRequest:
        async def json(self):
            return {"session_id": "s1", "content": "佰聆员工有多少人，员工制度是什么", "mode": "search",
                    "model": "SGGM-NLP-14B"}

        async def is_disconnected(self):
            return False

    class FakeSession:
        def __init__(self):
            self.messages = []

        def get_history(self, _session_id):
            return []

        def save_message(self, _session_id, role, content, extra=None):
            self.messages.append({"role": role, "content": content, "extra": extra})
            return True

        def message_count(self, _session_id):
            return len(self.messages)

        def bind_user_session(self, *_args):
            return True

    class CombiningClient:
        async def achat(self, messages, **_kwargs):
            assert messages[0] == {"role": "system", "content": chat_router.RAG_SYSTEM_PROMPT}
            assert "【向量知识检索】\n1. RAG 事实" in messages[-1]["content"]
            assert "SQL 事实" not in messages[-1]["content"]
            return {"success": True, "data": {"choices": [{"message": {"content": "综合回答"}}]}}

    fake_session = FakeSession()
    original_session = session_view._session_service
    original_client = session_view.get_llm_client
    original_config = chat_router.get_chat_config
    original_sql = chat_router.search_sql_agent
    original_rag = chat_router.retrieve_authorized_documents
    session_view._session_service = lambda: fake_session
    def get_client(*, model):
        assert model == "SGGM-NLP-14B"
        return CombiningClient()

    session_view.get_llm_client = get_client
    chat_router.get_chat_config = lambda: {
        "sql_enabled": True, "rag_enabled": True,
        "sql_table_scope": [], "sql_history_rounds": 2,
        "rag_collection": ["books"], "rag_top_k": 20,
        "rerank_enabled": True, "rag_llm_top_n": 5,
    }

    def verified_sql_answer(*args):
        args[4]["has_data"] = True
        return "SQL 事实"

    chat_router.search_sql_agent = verified_sql_answer
    def retrieve_with_rerank_config(
        _username, _question, _collections, top_k, _stats, rerank_enabled, llm_top_n, _variants, _rerank_question, **_kwargs
    ):
        assert top_k == 20
        assert rerank_enabled is True
        assert llm_top_n == 5
        return [{"document": "RAG 事实"}]

    chat_router.retrieve_authorized_documents = retrieve_with_rerank_config
    try:
        with patch.object(session_view, "ENV", "production"):
            response = asyncio.run(session_view.session_chat(FakeRequest()))
        assert response["success"] is True
        assert response["route"] == "sql+rag"
        assert response["content"] == "SQL 事实\n\n### 知识说明\n综合回答"
        assert response["rag_references"] == [{"id": "", "document": "RAG 事实"}]
        assert fake_session.messages[-1]["extra"]["rag_references"] == response["rag_references"]
    finally:
        session_view._session_service = original_session
        session_view.get_llm_client = original_client
        chat_router.get_chat_config = original_config
        chat_router.search_sql_agent = original_sql
        chat_router.retrieve_authorized_documents = original_rag


@isolated_storage_test
def test_search_intent_routes_knowledge_away_from_sql():
    assert chat_router.classify_search_intent("佰聆是一家什么公司") == "knowledge"
    assert chat_router.classify_search_intent("南昌有多少员工") == "structured"
    assert chat_router.classify_search_intent("查一下员工龙景") == "structured"
    assert chat_router.classify_search_intent("员工有多少人，迟到制度怎么处理") == "hybrid"
    assert chat_router.classify_search_intent("请帮我看看") == "unknown"


@isolated_storage_test
def test_choose_search_evidence_can_format_rag_hits():
    class EvidenceClient:
        async def achat(self, messages, **_kwargs):
            assert "知识检索结果：\n1. RAG 事实" in messages[0]["content"]
            return {
                "success": True,
                "data": {"choices": [{"message": {"content": "both"}}]},
            }

    choice = asyncio.run(session_view._choose_search_evidence(
        EvidenceClient(), "问题", "SQL 事实", [{"document": "RAG 事实"}]
    ))
    assert choice == "both"


@isolated_storage_test
def test_session_chat_drops_rag_no_result_explanation_when_sql_has_facts():
    """SQL 有事实时，不展示 RAG 分支单独生成的未命中说明。"""
    class FakeRequest:
        async def json(self):
            return {"session_id": "s1", "content": "查询陈瞻云的基本信息", "mode": "search"}

        async def is_disconnected(self):
            return False

    class FakeSession:
        def __init__(self):
            self.messages = []

        def get_history(self, _session_id):
            return []

        def save_message(self, _session_id, role, content, extra=None):
            self.messages.append({"role": role, "content": content, "extra": extra})
            return True

        def message_count(self, _session_id):
            return len(self.messages)

        def bind_user_session(self, *_args):
            return True

    class NoResultRagClient:
        async def achat(self, messages, **_kwargs):
            assert "【向量知识检索】\n1. 无关知识" in messages[-1]["content"]
            return {
                "success": True,
                "data": {"choices": [{"message": {"content": (
                    "根据现有知识，无法确认该员工工龄最长的是谁，也未提供该员工的详细信息。"
                )}}]},
            }

    fake_session = FakeSession()
    original_session = session_view._session_service
    original_client = session_view.get_llm_client
    original_config = chat_router.get_chat_config
    original_sql = chat_router.search_sql_agent
    original_rag = chat_router.retrieve_authorized_documents
    session_view._session_service = lambda: fake_session
    session_view.get_llm_client = lambda: NoResultRagClient()
    chat_router.get_chat_config = lambda: {
        "sql_enabled": True, "rag_enabled": True,
        "sql_table_scope": [], "sql_history_rounds": 2,
        "rag_collection": ["books"], "rag_top_k": 20,
        "rerank_enabled": True, "rag_llm_top_n": 5,
    }
    chat_router.search_sql_agent = lambda *args: "姓名：陈瞻云\n性别：男"
    chat_router.retrieve_authorized_documents = lambda *_args, **_kwargs: [{"document": "无关知识"}]
    try:
        response = asyncio.run(session_view.session_chat(FakeRequest()))
        assert response["content"] == "姓名：陈瞻云\n性别：男"
        assert response["route"] == "sql"
        assert response["rag_references"] == []
        assert "知识说明" not in response["content"]
    finally:
        session_view._session_service = original_session
        session_view.get_llm_client = original_client
        chat_router.get_chat_config = original_config
        chat_router.search_sql_agent = original_sql
        chat_router.retrieve_authorized_documents = original_rag


@isolated_storage_test
def test_sql_facts_drop_rag_unqueryable_explanation():
    """覆盖实际页面中的“无法查询某人的家庭成员”空结果话术。"""
    assert chat_router.combine_sql_and_rag_answer(
        "已查询到叶鑫的家庭成员信息，共 2 条。",
        "根据提供的知识，无法查询叶鑫的家庭成员。",
    ) == "已查询到叶鑫的家庭成员信息，共 2 条。"


@isolated_storage_test
def test_rag_only_unanswerable_hit_returns_unified_empty_message():
    """候选存在但无法支持答案时，识别为 RAG 未命中。"""
    assert chat_router.is_rag_no_answer(chat_router.RAG_NO_ANSWER_TOKEN) is True
    assert chat_router.is_rag_no_answer(
        "根据现有知识，无法确认相关信息，也未提供详细资料。"
    ) is True


@isolated_storage_test
def test_session_chat_replaces_rag_internal_abstention_with_general_answer():
    class FakeRequest:
        async def json(self):
            return {"session_id": "s1", "content": "询问未知内容", "mode": "search"}

        async def is_disconnected(self):
            return False

    class FakeSession:
        def __init__(self):
            self.messages = []

        def get_history(self, _session_id):
            return []

        def save_message(self, _session_id, role, content, extra=None):
            self.messages.append({"role": role, "content": content, "extra": extra})
            return True

        def message_count(self, _session_id):
            return len(self.messages)

        def bind_user_session(self, *_args):
            return True

    class AbstainingClient:
        async def achat(self, messages, **_kwargs):
            answer = (
                "请补充你要了解的具体主题。" if messages[-1]["content"] == "询问未知内容"
                else chat_router.RAG_NO_ANSWER_TOKEN
            )
            return {
                "success": True,
                "data": {"choices": [{"message": {"content": answer}}]},
            }

    fake_session = FakeSession()
    originals = (
        session_view._session_service, session_view.get_llm_client,
        chat_router.get_chat_config, chat_router.search_sql_agent,
        chat_router.retrieve_authorized_documents,
    )
    session_view._session_service = lambda: fake_session
    session_view.get_llm_client = lambda: AbstainingClient()
    chat_router.get_chat_config = lambda: {
        "sql_enabled": True, "rag_enabled": True,
        "sql_table_scope": ["any_table"], "sql_history_rounds": 2,
        "rag_collection": ["knowledge"], "rag_top_k": 20,
        "rerank_enabled": True, "rag_llm_top_n": 5,
    }
    chat_router.search_sql_agent = lambda *_args: ""
    chat_router.retrieve_authorized_documents = lambda *_args, **_kwargs: [{"id": "irrelevant", "document": "无关候选"}]
    try:
        response = asyncio.run(session_view.session_chat(FakeRequest()))
        assert response["success"] is True
        assert response["route"] == "search-empty"
        assert response["content"] == GENERAL_ANSWER_INTRO + "请补充你要了解的具体主题。"
        assert response["rag_references"] == []
        assert chat_router.RAG_NO_ANSWER_TOKEN not in fake_session.messages[-1]["content"]
    finally:
        (
            session_view._session_service, session_view.get_llm_client,
            chat_router.get_chat_config, chat_router.search_sql_agent,
            chat_router.retrieve_authorized_documents,
        ) = originals


@isolated_storage_test
def test_stream_payload_parser_supports_openai_and_production_v2_shapes():
    event, chunks = _stream_chunks_from_payload('{"choices":[{"delta":{"content":"你好"}}]}')
    assert event["choices"][0]["delta"]["content"] == "你好"
    assert chunks == [{"type": "text", "content": "你好"}]

    event, chunks = _stream_chunks_from_payload('{"eventdata":"{\\"content\\": \\"世界\\"}"}')
    assert event["eventdata"]
    assert chunks == [{"type": "text", "content": "世界"}]


@isolated_storage_test
def test_stream_increment_accepts_delta_and_cumulative_frames():
    assert _stream_increment("你好", "") == "你好"
    assert _stream_increment("你好，世界", "你好") == "，世界"
    assert _stream_increment("！", "你好，世界") == "！"


@isolated_storage_test
def test_direct_chat_streams_deltas_and_binds_session():
    class FakeRequest:
        async def json(self):
            return {
                "session_id": "stream-s1", "content": "你好", "mode": "llm", "model": "SGGM-NLP-14B",
                "name_code": "manager", "session_name": "流式对话",
            }

        async def is_disconnected(self):
            return False

    class FakeSession:
        def __init__(self):
            self.messages = []
            self.bound = []

        def get_history(self, _session_id):
            return []

        def save_message(self, _session_id, role, content, extra=None):
            self.messages.append({"role": role, "content": content, "extra": extra})
            return True

        def bind_user_session(self, *args):
            self.bound.append(args)
            return True

        def message_count(self, _session_id):
            return len(self.messages)

    class StreamingClient:
        async def astream(self, messages, **_kwargs):
            assert messages == [{"role": "user", "content": "你好"}]
            yield {"type": "text", "content": "你"}
            yield {"type": "text", "content": "好"}

    fake_session = FakeSession()
    original_session = session_view._session_service
    original_client = session_view.get_llm_client
    session_view._session_service = lambda: fake_session
    def get_client(*, model):
        assert model == "SGGM-NLP-14B"
        return StreamingClient()

    session_view.get_llm_client = get_client
    try:
        with patch.object(session_view, "ENV", "production"):
            response = asyncio.run(session_view.session_chat_stream(FakeRequest()))

        async def read_body():
            return ''.join([chunk async for chunk in response.body_iterator])

        body = asyncio.run(read_body())
        assert body.count('event: delta') == 2
        assert '你' in body
        assert '好' in body
        assert 'event: done' in body
        assert fake_session.messages[0]["content"] == "你好"
        assert fake_session.messages[1]["content"] == "你好"
        assert fake_session.bound == [("manager", "stream-s1", "流式对话", "llm", "toolkit")]
    finally:
        session_view._session_service = original_session
        session_view.get_llm_client = original_client


@isolated_storage_test
def test_direct_chat_stream_saves_partial_answer_when_client_stops():
    class FakeRequest:
        scope = {"type": "http"}

        def __init__(self):
            self.disconnect_checks = 0

        async def json(self):
            return {
                "session_id": "stream-stop-s1", "content": "你好", "mode": "llm",
                "name_code": "manager", "session_name": "停止流式对话",
            }

        async def is_disconnected(self):
            self.disconnect_checks += 1
            return self.disconnect_checks > 1

    class FakeSession:
        def __init__(self):
            self.messages = []

        def get_history(self, _session_id):
            return []

        def save_message(self, _session_id, role, content, extra=None):
            self.messages.append({"role": role, "content": content, "extra": extra})
            return True

        def bind_user_session(self, *_args):
            return True

        def message_count(self, _session_id):
            return len(self.messages)

    class StreamingClient:
        async def astream(self, _messages, **_kwargs):
            yield {"type": "text", "content": "已生成的"}
            yield {"type": "text", "content": "中间内容"}

    fake_session = FakeSession()
    originals = session_view._session_service, session_view.get_llm_client
    session_view._session_service = lambda: fake_session
    session_view.get_llm_client = lambda: StreamingClient()
    try:
        response = asyncio.run(session_view.session_chat_stream(FakeRequest()))

        async def read_body():
            return ''.join([chunk async for chunk in response.body_iterator])

        body = asyncio.run(read_body())
        assert body.count('event: delta') == 1
        assert 'event: done' not in body
        assert fake_session.messages[-1]["content"] == "已生成的"
        assert fake_session.messages[-1]["extra"]["stopped"] is True
    finally:
        session_view._session_service, session_view.get_llm_client = originals


@isolated_storage_test
def test_direct_chat_stream_stops_on_generation_error_without_saving_answer():
    class FakeRequest:
        async def json(self):
            return {
                "session_id": "stream-error-s1", "content": "你好", "mode": "llm",
                "name_code": "manager", "session_name": "中断对话",
            }

        async def is_disconnected(self):
            return False

    class FakeSession:
        def __init__(self):
            self.messages = []

        def get_history(self, _session_id):
            return []

        def save_message(self, _session_id, role, content, extra=None):
            self.messages.append({"role": role, "content": content, "extra": extra})
            return True

        def bind_user_session(self, *_args):
            return True

        def message_count(self, _session_id):
            return len(self.messages)

    class FailingClient:
        async def astream(self, _messages, **_kwargs):
            yield {"type": "text", "content": "不应持久化"}
            yield {"type": "error", "error": "模型服务中断"}

    fake_session = FakeSession()
    originals = session_view._session_service, session_view.get_llm_client
    session_view._session_service = lambda: fake_session
    session_view.get_llm_client = lambda: FailingClient()
    try:
        response = asyncio.run(session_view.session_chat_stream(FakeRequest()))

        async def read_body():
            return "".join([chunk async for chunk in response.body_iterator])

        body = asyncio.run(read_body())
        assert 'event: error\ndata: {"message": "模型服务中断"}\n\n' in body
        assert "event: done" not in body
        assert [message["role"] for message in fake_session.messages] == ["user"]
    finally:
        session_view._session_service, session_view.get_llm_client = originals


@isolated_storage_test
def test_search_chat_streams_deltas_at_manager_configured_speed():
    class FakeRequest:
        scope = {"type": "http"}

        async def json(self):
            return {
                "session_id": "search-stream-s1", "content": "查询", "mode": "search",
                "name_code": "manager", "session_name": "查询流式对话",
            }

        async def is_disconnected(self):
            return False

    class FakeSession:
        def get_history(self, _session_id):
            return []

        def save_message(self, *_args, **_kwargs):
            return True

        def bind_user_session(self, *_args, **_kwargs):
            return True

        def message_count(self, _session_id):
            return 2

    async def fake_session_chat(_request):
        callback = _request.state.chat_progress_callback
        callback({"text": "SQL Agent 第1轮模型分析", "status": "running"})
        await asyncio.sleep(0.01)
        callback({"text": "数据库查询完成", "status": "completed"})
        return {"_stream_context": True, "content": "测试答案", "message_count": 2}

    original_session = session_view._session_service
    original_chat = session_view.session_chat
    original_config = session_view.get_app_config
    session_view._session_service = lambda: FakeSession()
    session_view.session_chat = fake_session_chat
    session_view.get_app_config = lambda: {"manager_chat_tokens_per_second": 20}
    try:
        response = asyncio.run(session_view.session_chat_stream(FakeRequest()))

        async def read_body():
            chunks = []
            async for chunk in response.body_iterator:
                chunks.append((time.perf_counter(), chunk))
            return chunks

        chunks = asyncio.run(read_body())
        deltas = [(timestamp, chunk) for timestamp, chunk in chunks if "event: delta" in chunk]
        assert len(deltas) == 1
        assert deltas[-1][0] - deltas[0][0] < 0.12
        body = "".join(chunk for _, chunk in chunks)
        assert body.count("event: progress") == 2
        assert body.index('"text": "SQL Agent 第1轮模型分析"') < body.index("event: delta")
        assert body.index('"text": "数据库查询完成"') < body.index("event: delta")
        assert "event: done" in body
    finally:
        session_view._session_service = original_session
        session_view.session_chat = original_chat
        session_view.get_app_config = original_config


@isolated_storage_test
def test_search_chat_stream_hides_internal_rag_no_answer_token():
    class FakeRequest:
        scope = {"type": "http"}

        async def json(self):
            return {"session_id": "search-empty-stream-s1", "content": "查询", "mode": "search"}

        async def is_disconnected(self):
            return False

    class FakeSession:
        def get_history(self, _session_id):
            return []

        def save_message(self, *_args, **_kwargs):
            return True

        def bind_user_session(self, *_args, **_kwargs):
            return True

        def message_count(self, _session_id):
            return 2

    class AbstainingClient:
        async def achat(self, messages, **_kwargs):
            assert messages[1:] == [{"role": "user", "content": "查询"}]
            return {"success": True, "data": {"choices": [{"message": {"content": "请提供具体的查询对象。"}}]}}

        async def astream(self, *_args, **_kwargs):
            yield {"type": "text", "content": "__RAG_"}
            yield {"type": "text", "content": "NO_ANSWER"}
            yield {"type": "text", "content": "__"}

    async def fake_session_chat(_request):
        return {
            "_stream_context": True,
            "messages": [{"role": "user", "content": "检索证据"}],
            "rag_references": [{"id": "irrelevant"}],
            "sql_answer": "",
        }

    originals = (
        session_view._session_service, session_view.session_chat,
        session_view.get_llm_client,
    )
    session_view._session_service = lambda: FakeSession()
    session_view.session_chat = fake_session_chat
    session_view.get_llm_client = lambda: AbstainingClient()
    try:
        response = asyncio.run(session_view.session_chat_stream(FakeRequest()))

        async def read_body():
            return ''.join([chunk async for chunk in response.body_iterator])

        body = asyncio.run(read_body())
        assert chat_router.RAG_NO_ANSWER_TOKEN not in body
        assert chat_router.SEARCH_EMPTY_MESSAGE not in body
        expected = json.dumps({"content": GENERAL_ANSWER_INTRO + "请提供具体的查询对象。"}, ensure_ascii=False)
        assert f"event: delta\ndata: {expected}\n\n" in body
        assert '"rag_references": []' in body
    finally:
        (
            session_view._session_service, session_view.session_chat,
            session_view.get_llm_client,
        ) = originals


@isolated_storage_test
def test_search_chat_streams_rag_chunks_as_they_arrive():
    class FakeRequest:
        scope = {"type": "http"}

        async def json(self):
            return {"session_id": "search-stream-chunks-s1", "content": "查询", "mode": "search",
                    "model": "SGGM-NLP-80B"}

        async def is_disconnected(self):
            return False

    class FakeSession:
        def get_history(self, _session_id):
            return []

        def save_message(self, *_args, **_kwargs):
            return True

        def bind_user_session(self, *_args, **_kwargs):
            return True

        def message_count(self, _session_id):
            return 2

    class StreamingClient:
        async def astream(self, *_args, **_kwargs):
            yield {"type": "text", "content": "第一"}
            await asyncio.sleep(0.01)
            yield {"type": "text", "content": "部分"}

    async def fake_session_chat(request):
        assert (await request.json())["model"] == "SGGM-NLP-80B"
        return {
            "_stream_context": True,
            "messages": [{"role": "user", "content": "检索证据"}],
            "rag_references": [],
            "sql_answer": "",
        }

    originals = (
        session_view._session_service, session_view.session_chat,
        session_view.get_llm_client,
    )
    session_view._session_service = lambda: FakeSession()
    session_view.session_chat = fake_session_chat
    def get_client(*, model):
        assert model == "SGGM-NLP-80B"
        return StreamingClient()

    session_view.get_llm_client = get_client
    try:
        with patch.object(session_view, "ENV", "production"):
            response = asyncio.run(session_view.session_chat_stream(FakeRequest()))

        async def read_body():
            return "".join([chunk async for chunk in response.body_iterator])

        body = asyncio.run(read_body())
        assert body.count("event: delta") == 2
        assert '"content": "第一"' in body
        assert '"content": "部分"' in body
        assert 'event: done' in body
    finally:
        (
            session_view._session_service, session_view.session_chat,
            session_view.get_llm_client,
        ) = originals


@isolated_storage_test
def test_chat_stream_reports_unreadable_attachment_and_finishes():
    class FakeRequest:
        async def json(self):
            return {
                "session_id": "stream-unreadable-file-s1", "content": "总结这个文件", "mode": "llm",
                "attachments": ["file1"],
            }

        async def is_disconnected(self):
            return False

    class FakeSession:
        def __init__(self):
            self.messages = []

        def get_history(self, _session_id):
            return []

        def save_message(self, _session_id, role, content, extra=None):
            self.messages.append({"role": role, "content": content, "extra": extra})
            return True

        def bind_user_session(self, *_args):
            return True

        def message_count(self, _session_id):
            return len(self.messages)

    class FakeFileStorage:
        def get_file(self, _file_id):
            return {
                "source": "chat_upload", "created_by": "manager", "original_name": "扫描件.pdf",
            }

        def read_bytes(self, _file_id):
            return b"pdf-bytes"

    fake_session = FakeSession()
    originals = (
        session_view._session_service,
        session_view._manager_chat_user_async,
        session_view._attachment_refs,
        session_view._manager_session_access_error,
        session_view.FileStorageService,
        session_view.extract_chat_text,
    )
    session_view._session_service = lambda: fake_session
    async def manager_chat_user(_request):
        return {"username": "manager", "is_admin": False}, None
    session_view._manager_chat_user_async = manager_chat_user
    session_view._attachment_refs = lambda *_args: [{"file_id": "file1"}]
    async def allow_session_access(*_args):
        return None

    session_view._manager_session_access_error = allow_session_access
    session_view.FileStorageService = FakeFileStorage

    def unreadable_pdf(_filename, _contents):
        raise session_view.InvalidRequestException("文件没有可读取的文字")

    session_view.extract_chat_text = unreadable_pdf
    try:
        response = asyncio.run(session_view.session_chat_stream(FakeRequest()))

        async def read_body():
            return "".join([chunk async for chunk in response.body_iterator])

        body = asyncio.run(read_body())
        assert "event: start" in body
        assert "event: error" in body
        assert "扫描件.pdf" in body
        assert "OCR" in body
        assert "event: done" not in body
        assert len(fake_session.messages) == 1
        assert fake_session.messages[0]["role"] == "user"
    finally:
        (
            session_view._session_service,
            session_view._manager_chat_user_async,
            session_view._attachment_refs,
            session_view._manager_session_access_error,
            session_view.FileStorageService,
            session_view.extract_chat_text,
        ) = originals


@isolated_storage_test
def test_search_chat_stream_replaces_interrupted_rag_with_general_answer():
    class FakeRequest:
        scope = {"type": "http"}

        async def json(self):
            return {"session_id": "search-stream-error-s1", "content": "查询", "mode": "search"}

        async def is_disconnected(self):
            return False

    class FakeSession:
        def __init__(self):
            self.messages = []

        def get_history(self, _session_id):
            return []

        def save_message(self, _session_id, role, content, extra=None):
            self.messages.append({"role": role, "content": content, "extra": extra})
            return True

        def bind_user_session(self, *_args, **_kwargs):
            return True

        def message_count(self, _session_id):
            return len(self.messages)

    class FailingClient:
        async def astream(self, *_args, **_kwargs):
            yield {"type": "text", "content": "不应持久化"}
            yield {"type": "error", "error": "模型服务中断"}

        async def achat(self, messages, **_kwargs):
            assert messages[1:] == [{"role": "user", "content": "查询"}]
            return {"success": True, "data": {"choices": [{"message": {"content": "请说明查询对象。"}}]}}

    async def fake_session_chat(_request):
        return {
            "_stream_context": True,
            "messages": [{"role": "user", "content": "检索证据"}],
            "rag_references": [],
            "sql_answer": "",
        }

    fake_session = FakeSession()
    originals = (
        session_view._session_service,
        session_view.session_chat,
        session_view.get_llm_client,
    )
    session_view._session_service = lambda: fake_session
    session_view.session_chat = fake_session_chat
    session_view.get_llm_client = lambda: FailingClient()
    try:
        response = asyncio.run(session_view.session_chat_stream(FakeRequest()))

        async def read_body():
            return "".join([chunk async for chunk in response.body_iterator])

        body = asyncio.run(read_body())
        expected = GENERAL_ANSWER_INTRO + "请说明查询对象。"
        replacement = json.dumps({"content": expected, "rag_references": []}, ensure_ascii=False)
        assert f"event: replace\ndata: {replacement}\n\n" in body
        assert "event: error" not in body
        assert "event: done" in body
        assert [message["content"] for message in fake_session.messages] == [expected]
    finally:
        (
            session_view._session_service,
            session_view.session_chat,
            session_view.get_llm_client,
        ) = originals


if __name__ == "__main__":
    tests = [value for name, value in sorted(globals().items()) if name.startswith("test_")]
    for fn in tests:
        fn()
    print(f"session tests passed: {len(tests)}")
