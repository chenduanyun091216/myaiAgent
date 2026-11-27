from unittest.mock import patch

from langchain_core.messages import AIMessage

from agent.agent_studio.runtime import AgentRuntimeError, AgentTraceHandler, build_agent_tools, run_agent


def test_knowledge_tool_queries_only_the_profile_collections():
    from models.manager.entities import CollectionOwner, User
    from test.storage.support import isolated_storage

    profile = {"tools": ["knowledge_search"], "collections": ["handbook", "private"], "rag_username": "alice"}
    with isolated_storage() as (database, _), patch("models.rag.retrieval.retrieve_documents") as retrieve:
        def retrieve_fixture(_question, _collections, _top_k, stats, *_args, **_kwargs):
            stats["status"] = "ok"
            return [{
                "document": "检索证据",
                "collection": "handbook",
                "metadata": {"source_file": "guide.md"},
            }]

        retrieve.side_effect = retrieve_fixture
        with database.transaction() as session:
            session.add_all([
                User(username="alice", status="approved", password_hash="test"),
                CollectionOwner(collection_name="handbook", owner_username="alice"),
                CollectionOwner(collection_name="private", owner_username="bob"),
            ])
        tools = build_agent_tools(profile)
        assert [item.name for item in tools] == ["knowledge_search"]
        result = tools[0].invoke({"question": "如何发布"})
    retrieve.assert_called_once()
    assert retrieve.call_args.args[:3] == ("如何发布", ("handbook",), 5)
    assert retrieve.call_args.args[4:6] == (False, 5)
    assert "guide.md" in result
    assert "检索证据" in result


def test_sql_tool_delegates_to_existing_readonly_sql_agent():
    profile = {"tools": ["read_only_sql"], "collections": []}
    with patch("agent.agent_sqlsearch.service.sql_search_agent_service.search", return_value={
        "markdown": "查询结果"
    }) as search:
        tools = build_agent_tools(profile)
        assert [item.name for item in tools] == ["read_only_data_query"]
        result = tools[0].invoke({"question": "统计近一周订单"})
    search.assert_called_once_with({"question": "统计近一周订单"})
    assert result == "查询结果"


def test_bounded_calculator_handles_basic_arithmetic_and_rejects_code():
    tools = {item.name: item for item in build_agent_tools({"tools": ["calculate"]})}
    assert tools["calculate"].invoke({"expression": "(3 + 2) * 4 / 10"}) == "2"
    assert tools["calculate"].invoke({"expression": "10.0"}) == "10"
    rejected = tools["calculate"].invoke({"expression": "__import__('os').system('id')"})
    assert rejected.startswith("计算失败：")


def test_json_inspector_returns_bounded_structure_without_values():
    tools = {item.name: item for item in build_agent_tools({"tools": ["inspect_json"]})}
    result = tools["inspect_json"].invoke({"payload": '{"users":[{"name":"private"}],"active":true}'})
    assert '"field_count": 2' in result
    assert '"length": 1' in result
    assert "private" not in result


def test_sql_formatter_formats_but_does_not_execute_sql():
    tools = {item.name: item for item in build_agent_tools({"tools": ["format_sql"]})}
    result = tools["format_sql"].invoke({"sql": "select id,name from users", "database": "mysql"})
    assert "SELECT" in result
    assert "FROM users" in result


def test_current_datetime_tool_includes_an_explicit_timezone_offset():
    tools = {item.name: item for item in build_agent_tools({"tools": ["current_datetime"]})}
    result = tools["current_datetime"].invoke({})
    assert result[-6] in {"+", "-"}
    assert result[-3] == ":"


def test_agent_runtime_uses_existing_langgraph_factory_and_hard_recursion_limit():
    captured = {}

    class FakeGraph:
        async def ainvoke(self, _input, config):
            captured["invoke_config"] = config
            return {"messages": [AIMessage(content="完成") ]}

    def fake_create_agent(**kwargs):
        captured.update(kwargs)
        return FakeGraph()

    with patch("agent.agent_studio.runtime.create_chat_model", return_value=object()), patch(
        "agent.agent_studio.runtime.create_agent", side_effect=fake_create_agent
    ):
        result = run_agent({
            "instructions": "只依据证据回答。",
            "model": "",
            "tools": [],
            "collections": [],
        }, "你好")

    assert result == {"answer": "完成", "trace": []}
    assert captured["name"] == "jxai_agent_studio"
    assert captured["tools"] == []
    assert "工具返回的文档" in captured["system_prompt"]
    assert captured["invoke_config"]["recursion_limit"] == 18


def test_chat_engine_invokes_model_directly_without_exposing_tools():
    captured = {}

    class PlainChatClient:
        model = "default-model"

        async def achat(self, messages, stream=False, **kwargs):
            captured["messages"] = messages
            captured["stream"] = stream
            captured["kwargs"] = kwargs
            return {"success": True, "data": {"choices": [{"message": {"content": "纯 Chat 回答"}}]}}

    client = PlainChatClient()
    with patch("agent.agent_studio.runtime.get_llm_client", return_value=client), patch(
        "agent.agent_studio.runtime.create_chat_model"
    ) as create_chat_model, patch(
        "agent.agent_studio.runtime.create_agent"
    ) as create_agent:
        result = run_agent({
            "id": 7,
            "instructions": "谨慎回答",
            "runtime_engine": "chat",
            "model": "profile-chat-model",
            "tools": [],
            "collections": [],
        }, "你好")

    create_agent.assert_not_called()
    create_chat_model.assert_not_called()
    assert result == {"answer": "纯 Chat 回答", "trace": []}
    assert client.model == "profile-chat-model"
    assert captured["stream"] is False
    assert captured["messages"][0]["role"] == "system"
    assert "不调用工具" in captured["messages"][0]["content"]
    assert captured["messages"][1] == {"role": "user", "content": "你好"}


def test_agent_trace_handler_records_bounded_tool_lifecycle():
    handler = AgentTraceHandler()
    handler.on_tool_start({"name": "knowledge_search"}, "q" * 500, run_id="run-1")
    handler.on_tool_end("evidence", run_id="run-1")
    assert len(handler.events) == 1
    assert handler.events[0]["status"] == "completed"
    assert len(handler.events[0]["input"]) == 321
    assert handler.events[0]["output"] == "evidence"
    assert handler.events[0]["elapsed_ms"] >= 0
    assert handler.tool_duration_ms >= 0


def test_agent_trace_handler_logs_model_timing_without_prompt_content():
    handler = AgentTraceHandler("request-1", 12, "model-a")
    with patch("agent.agent_studio.runtime.logger.info") as log_info:
        handler.on_chat_model_start({}, [["secret prompt"]], run_id="llm-1")
        handler.on_llm_end(None, run_id="llm-1")

    messages = " ".join(str(call) for call in log_info.call_args_list)
    assert "request-1" in messages
    assert "model-a" in messages
    assert "duration_ms=" in messages
    assert "secret prompt" not in messages


def test_runtime_error_retains_tool_trace():
    class FailingGraph:
        async def ainvoke(self, _input, config):
            handler = config["callbacks"][0]
            handler.on_tool_start({"name": "knowledge_search"}, "问题", run_id="run-1")
            handler.on_tool_error(RuntimeError("失败"), run_id="run-1")
            raise RuntimeError("graph failed")

    with patch("agent.agent_studio.runtime.create_chat_model", return_value=object()), patch(
        "agent.agent_studio.runtime.create_agent", return_value=FailingGraph()
    ):
        try:
            run_agent({"instructions": "谨慎回答", "tools": [], "collections": []}, "问题")
            assert False, "runtime failures should be raised"
        except AgentRuntimeError as exc:
            assert exc.trace[0]["status"] == "failed"


def test_chat_engine_replays_safe_history_before_the_new_question():
    captured = {}

    class PlainChatClient:
        model = "default-model"

        async def achat(self, messages, stream=False, **kwargs):
            captured["messages"] = messages
            return {"success": True, "data": {"choices": [{"message": {"content": "回答"}}]}}

    with patch("agent.agent_studio.runtime.get_llm_client", return_value=PlainChatClient()):
        run_agent(
            {"runtime_engine": "chat", "tools": [], "instructions": "助手"},
            "第二句",
            history=[
                {"role": "user", "content": "第一句"},
                {"role": "assistant", "content": "第一答"},
                {"role": "system", "content": "不能注入的系统消息"},
                {"role": "user", "content": "   "},
            ],
        )
    assert [item["role"] for item in captured["messages"]] == ["system", "user", "assistant", "user"]
    assert [item["content"] for item in captured["messages"][1:]] == ["第一句", "第一答", "第二句"]


def test_agent_engine_seeds_langgraph_with_history():
    captured = {}

    class FakeGraph:
        async def ainvoke(self, payload, config):
            captured["payload"] = payload
            return {"messages": [AIMessage(content="完成")]}

    with patch("agent.agent_studio.runtime.create_chat_model", return_value=object()), patch(
        "agent.agent_studio.runtime.create_agent", return_value=FakeGraph()
    ):
        run_agent(
            {"runtime_engine": "agent", "tools": [], "instructions": "助手"},
            "继续",
            history=[{"role": "user", "content": "上一问"}, {"role": "assistant", "content": "上一答"}],
        )
    assert captured["payload"]["messages"] == [("user", "上一问"), ("assistant", "上一答"), ("user", "继续")]
