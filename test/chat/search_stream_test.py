import asyncio
import json

from models.chat.search_stream import build_search_stream_context, stream_search_answer


def test_precomputed_search_answer_is_sent_as_incremental_sse_deltas():
    answer = "员工画像分析结果。" * 12
    saved = []

    class Request:
        async def is_disconnected(self):
            return False

    class SessionService:
        def save_message(self, *args, **kwargs):
            saved.append((args, kwargs))

        def bind_user_session(self, *_args):
            return True

        def message_count(self, _session_id):
            return 2

    async def run_in_threadpool(function, *args, **kwargs):
        return function(*args, **kwargs)

    async def collect(result_tables=None):
        return [event async for event in stream_search_answer(
            Request(),
            {
                "content": answer,
                "rag_references": [],
                "sql_stats": {"status": "ok"},
                "rag_stats": {"status": "skipped"},
                "attachments": [],
                "result_tables": result_tables,
            },
            session_service=SessionService(),
            session_id="s1",
            namecode="u1",
            data={"session_name": "测试", "sql_mode": "toolkit"},
            attachments=[],
            default_name_code="default",
            started_at=0,
            get_client=lambda: (_ for _ in ()).throw(AssertionError("no LLM call expected")),
            run_in_threadpool=run_in_threadpool,
        )]

    events = asyncio.run(collect())
    deltas = [
        json.loads(event.split("\ndata: ", 1)[1].strip())['content']
        for event in events if event.startswith("event: delta\n")
    ]

    assert len(deltas) > 1
    assert "".join(deltas) == answer
    assert saved[0][0][2] == answer

    table_markdown = '| 项目 | 数量 |\n| --- | --- |\n| 样例 | 2 |'
    canonical = f'{answer}\n\n### 数据明细\n\n{table_markdown}'
    answer = canonical
    table = {'title': '数据明细', 'columns': ['项目', '数量'], 'rows': [['样例', 2]], 'truncated': False}
    events = asyncio.run(collect([{**table, '_markdown': table_markdown}]))
    frames = [(event.split('\n')[0], json.loads(event.split('\ndata: ', 1)[1])) for event in events]
    assert frames[0] == ('event: result_tables', {'tables': [table], 'overview': canonical.split('\n\n')[0]})
    assert '样例' not in ''.join(payload['content'] for event, payload in frames if event == 'event: delta')
    assert frames[-1][1]['content'] == canonical
    assert saved[-1][0][2] == canonical
    assert saved[-1][1]['extra']['result_tables'] == [table]
    assert saved[-1][1]['extra']['result_overview'] == canonical.split('\n\n')[0]


def test_precomputed_search_answer_skips_template_and_returns_message_count():
    calls = []

    class SessionService:
        def message_count(self, session_id):
            calls.append(("count", session_id))
            return 4

    async def run_in_threadpool(function, *args):
        return function(*args)

    async def unexpected(*_args, **_kwargs):
        raise AssertionError("precomputed SQL answer must skip template preparation")

    context = asyncio.run(build_search_stream_context(
        assistant_content="已验证的 SQL 事实",
        session_service=SessionService(),
        session_id="s1",
        hits=[{"id": "doc-1"}],
        sql_stats={"status": "ok"},
        rag_stats={"status": "ok"},
        combine_sql_and_rag=False,
        attachments=[{"file_id": "file-1"}],
        template_id="unused",
        llm_history=[],
        injected_content=None,
        rag_system_prompt="RAG规则",
        has_attachment_context=False,
        template_options={},
        requested_temperature=None,
        requested_top_p=None,
        presence_penalty=1,
        sql_answer="已验证的 SQL 事实",
        load_template=unexpected,
        add_attachment_policy=lambda messages: messages,
        build_rag_references=lambda hits: [{"id": hits[0]["id"]}],
        run_in_threadpool=run_in_threadpool,
    ))

    assert context == {
        "_stream_context": True,
        "content": "已验证的 SQL 事实",
        "sql_answer": "已验证的 SQL 事实",
        "session_id": "s1",
        "message_count": 4,
        "rag_references": [{"id": "doc-1"}],
        "_reference_hits": [],
        "sql_stats": {"status": "ok"},
        "rag_stats": {"status": "ok"},
        "combine_sql_and_rag": False,
        "attachments": [{"file_id": "file-1"}],
    }
    assert calls == [("count", "s1")]


def test_generated_search_context_preserves_template_options_and_evidence():
    calls = []

    async def load_template(template_id):
        calls.append(("template", template_id))
        return {"prompt": "模板提示", "temperature": 0.3, "top_p": 0.6}

    def add_attachment_policy(messages):
        calls.append(("attachment", messages))
        return [*messages, {"role": "system", "content": "附件规则"}]

    async def unexpected_threadpool(*_args):
        raise AssertionError("generated stream context must not query message count")

    context = asyncio.run(build_search_stream_context(
        assistant_content="",
        session_service=object(),
        session_id="s2",
        hits=[{"id": "doc-2", "collection": "manuals", "document": "当前检索证据"}],
        sql_stats={"status": "skipped"},
        rag_stats={"status": "ok"},
        combine_sql_and_rag=True,
        attachments=[{"file_id": "file-2"}],
        template_id="tpl-1",
        llm_history=[
            {"role": "system", "content": "旧系统"},
            {"role": "user", "content": "当前检索证据"},
        ],
        injected_content="当前检索证据",
        rag_system_prompt="RAG规则",
        has_attachment_context=True,
        template_options={"temperature": None},
        requested_temperature=0.4,
        requested_top_p=0.8,
        presence_penalty=0.2,
        sql_answer="SQL事实",
        load_template=load_template,
        add_attachment_policy=add_attachment_policy,
        build_rag_references=lambda hits: [{"id": hits[0]["id"]}],
        run_in_threadpool=unexpected_threadpool,
    ))

    assert context == {
        "_stream_context": True,
        "messages": [
            {"role": "system", "content": "模板提示\n\nRAG规则"},
            {"role": "user", "content": "当前检索证据"},
            {"role": "system", "content": "附件规则"},
        ],
        "temperature": None,
        "top_p": 0.6,
        "presence_penalty": 0.2,
        "session_id": "s2",
        "rag_references": [{"id": "doc-2"}],
        "_reference_hits": [{"id": "doc-2", "collection": "manuals", "metadata": None}],
        "sql_answer": "SQL事实",
        "combine_sql_and_rag": True,
        "sql_stats": {"status": "skipped"},
        "rag_stats": {"status": "ok"},
        "attachments": [{"file_id": "file-2"}],
    }
    assert [call[0] for call in calls] == ["template", "attachment"]


def test_search_keeps_supported_answer_and_reference_with_scope_caveat():
    from unittest.mock import AsyncMock, Mock, patch

    from models.chat import router
    from models.chat.search_outcome import finalize_search_answer

    reference = {"id": "deployment-standard", "collection": "ccdd"}
    caveat = "根据现有资料，无法确认中台是否有专属标准。"
    supported = "业务系统的通用部署方案采用 ECS、VPC 和 RDS。"

    async def run_in_threadpool(function, *args, **kwargs):
        return function(*args, **kwargs)

    async def collect(chunks, session):
        async def astream(*_args, **_kwargs):
            for chunk in chunks:
                yield {"type": "text", "content": chunk}

        with patch("models.chat.query_prompts.alog_query_retrieval_prompt", new_callable=AsyncMock):
            return [event async for event in stream_search_answer(
                Mock(is_disconnected=AsyncMock(return_value=False)),
                {"messages": [{"role": "user", "content": "中台应用上云部署标准"}],
                 "rag_references": [reference]},
                session_service=session, session_id="s1", namecode="u1",
                data={"content": "中台应用上云部署标准"}, attachments=[], default_name_code="u1", started_at=0,
                get_client=lambda: Mock(astream=astream, achat=AsyncMock(return_value={
                    "success": True, "data": {"choices": [{"message": {"content": general_answer}}]},
                })), run_in_threadpool=run_in_threadpool,
            )]

    general_answer = "可根据应用的容量和可用性要求选择云资源。"
    fallback = f"本次未能从数据库和知识库获取可用答案，以下是通用回答。\n\n{general_answer}"
    for chunks, expected, references in (
        ([caveat, supported], caveat + supported, [reference]),
        ([supported, caveat], supported + caveat, [reference]),
        ([router.RAG_NO_ANSWER_TOKEN[:6], router.RAG_NO_ANSWER_TOKEN[6:]], fallback, []),
        (["根据现有知识，无法确认相关信息，也未提供详细资料。"], fallback, []),
    ):
        session = Mock(message_count=Mock(return_value=2))
        events = asyncio.run(collect(chunks, session))
        assert not any(event.startswith("event: replace\n") for event in events)
        assert "".join(json.loads(event.split("\ndata: ", 1)[1])["content"]
                       for event in events if event.startswith("event: delta\n")) == expected
        assert json.loads(events[-1].split("\ndata: ", 1)[1])["rag_references"] == references
        assert session.save_message.call_args.args[2] == expected
        result = finalize_search_answer(
            assistant_content="".join(chunks), result={"success": True}, injected_content="evidence",
            hits=[reference], rag_stats={}, sql_answer=None, combine_sql_and_rag=False,
            no_search_result=False, is_rag_no_answer=router.is_rag_no_answer,
            empty_message=router.SEARCH_EMPTY_MESSAGE, combine_answers=router.combine_sql_and_rag_answer,
        )
        assert result["assistant_content"] == (expected if references else router.SEARCH_EMPTY_MESSAGE)
        assert result["hits"] == references
