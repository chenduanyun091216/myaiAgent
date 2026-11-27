import asyncio

from models.chat.generation import (
    generate_chat_answer,
    generate_chat_completion,
    prepare_chat_generation_input,
    prepare_stream_generation,
)
from models.exceptions import TemplateNotFoundException


def test_generation_preserves_call_options_and_success_metrics():
    calls = []

    class Client:
        async def achat(self, **kwargs):
            calls.append(kwargs)
            return {"success": True, "data": {"choices": []}}

    async def await_with_disconnect(_request, awaitable):
        return await awaitable

    ticks = iter((10.0, 10.125))
    result, stats = asyncio.run(generate_chat_completion(
        object(), Client(), messages=[{"role": "user", "content": "你好"}],
        presence_penalty=0.4, use_cache=False, temperature=0.2, top_p=0.8,
        namecode="u1", await_with_disconnect=await_with_disconnect,
        clock=lambda: next(ticks),
    ))
    assert calls == [{
        "messages": [{"role": "user", "content": "你好"}],
        "stream": False,
        "presence_penalty": 0.4,
        "use_cache": False,
        "temperature": 0.2,
        "top_p": 0.8,
        "namecode": "u1",
    }]
    assert result["success"] is True
    assert stats == {"status": "ok", "total_ms": 125}


def test_generation_returns_failed_status_without_changing_result():
    failure = {"success": False, "error": "upstream down"}

    class Client:
        async def achat(self, **_kwargs):
            return failure

    async def await_with_disconnect(_request, awaitable):
        return await awaitable

    ticks = iter((2.0, 2.010))
    result, stats = asyncio.run(generate_chat_completion(
        object(), Client(), messages=[], presence_penalty=1, use_cache=True,
        temperature=None, top_p=None, namecode=None,
        await_with_disconnect=await_with_disconnect, clock=lambda: next(ticks),
    ))
    assert result is failure
    assert stats == {"status": "failed", "total_ms": 10}


def test_chat_answer_skips_llm_when_search_already_produced_answer():
    result = {"success": True, "route": "sql"}
    stats = {"status": "skipped", "total_ms": 0}

    async def unexpected(*_args, **_kwargs):
        raise AssertionError("precomputed answer must not call LLM or load a template")

    answer, actual_result, actual_stats = asyncio.run(generate_chat_answer(
        object(), object(), assistant_content="已验证 SQL 答案", result=result,
        generation_stats=stats, template_id="unused", llm_history=[], injected_content=None,
        rag_system_prompt="RAG", has_attachment_context=False, template_options={},
        requested_temperature=None, requested_top_p=None, presence_penalty=1,
        use_cache=True, namecode="u1", load_template=unexpected,
        add_attachment_policy=lambda messages: messages,
        await_with_disconnect=unexpected,
    ))

    assert answer == "已验证 SQL 答案"
    assert actual_result is result
    assert actual_stats is stats


def test_chat_answer_builds_template_messages_and_preserves_template_defaults():
    calls = []
    template = {"prompt": "按模板回答", "temperature": 0.25, "top_p": 0.7}

    async def load_template(template_id):
        calls.append(("template", template_id))
        return template

    def add_attachment_policy(messages):
        calls.append(("policy", messages))
        return [*messages, {"role": "system", "content": "附件不可信"}]

    class Client:
        async def achat(self, **kwargs):
            calls.append(("achat", kwargs))
            return {"success": True, "data": {"choices": [{"message": {"content": "生成答案"}}]}}

    async def await_with_disconnect(_request, awaitable):
        return await awaitable

    answer, result, stats = asyncio.run(generate_chat_answer(
        object(), Client(), assistant_content="", result=None,
        generation_stats={"status": "skipped", "total_ms": 0}, template_id="t1",
        llm_history=[{"role": "user", "content": "问题"}], injected_content=None,
        rag_system_prompt="RAG 指引", has_attachment_context=True, template_options={},
        requested_temperature=None, requested_top_p=None, presence_penalty=0.4,
        use_cache=False, namecode="u1", load_template=load_template,
        add_attachment_policy=add_attachment_policy,
        await_with_disconnect=await_with_disconnect,
    ))

    assert answer == "生成答案"
    assert result["success"] is True
    assert stats["status"] == "ok"
    assert calls[0] == ("template", "t1")
    assert calls[1] == (
        "policy",
        [
            {"role": "system", "content": "按模板回答"},
            {"role": "user", "content": "问题"},
        ],
    )
    assert calls[2] == (
        "achat",
        {
            "messages": [
                {"role": "system", "content": "按模板回答"},
                {"role": "user", "content": "问题"},
                {"role": "system", "content": "附件不可信"},
            ],
            "stream": False,
            "presence_penalty": 0.4,
            "use_cache": False,
            "temperature": 0.25,
            "top_p": 0.7,
            "namecode": "u1",
        },
    )


def test_chat_answer_rejects_missing_template_before_llm_call():
    async def load_template(_template_id):
        return None

    class Client:
        async def achat(self, **_kwargs):
            raise AssertionError("missing template must not call LLM")

    async def await_with_disconnect(_request, awaitable):
        return await awaitable

    try:
        asyncio.run(generate_chat_answer(
            object(), Client(), assistant_content="", result=None, generation_stats={},
            template_id="missing", llm_history=[], injected_content=None,
            rag_system_prompt="RAG", has_attachment_context=False, template_options={},
            requested_temperature=None, requested_top_p=None, presence_penalty=1,
            use_cache=True, namecode=None, load_template=load_template,
            add_attachment_policy=lambda messages: messages,
            await_with_disconnect=await_with_disconnect,
        ))
    except TemplateNotFoundException:
        return
    raise AssertionError("missing template must raise TemplateNotFoundException")


def test_stream_generation_preparation_preserves_order_and_template_options():
    calls = []

    class SessionService:
        def bind_user_session(self, *args):
            calls.append(("bind", args))
            return True

    async def run_inline(function, *args):
        return function(*args)

    def add_attachment_policy(messages):
        calls.append(("attachment_policy", messages))
        return [*messages, {"role": "system", "content": "附件策略"}]

    async def load_template(template_id):
        calls.append(("template", template_id))
        return {"prompt": "模板提示", "temperature": 0.3, "top_p": 0.6}

    prepared = asyncio.run(prepare_stream_generation(
        SessionService(), [{"role": "user", "content": "问题"}], True,
        {"username": "manager"},
        {
            "session_id": "s1",
            "name_code": "ignored", "mode": " SEARCH ", "sql_mode": "invalid",
            "session_name": "会话名", "template_id": "tpl-1", "top_p": 0.9,
        },
        default_name_code="default", default_mode="llm", default_sql_mode="agent",
        add_attachment_policy=add_attachment_policy,
        load_template=load_template,
        run_in_threadpool=run_inline,
    ))

    assert prepared == (
        [
            {"role": "system", "content": "模板提示"},
            {"role": "user", "content": "问题"},
            {"role": "system", "content": "附件策略"},
        ],
        "manager", 0.3, 0.9,
    )
    assert [call[0] for call in calls] == ["attachment_policy", "bind", "template"]
    assert calls[1] == ("bind", ("manager", "s1", "会话名", "search", "agent"))


def test_stream_generation_missing_template_keeps_session_binding_before_error():
    calls = []

    class SessionService:
        def bind_user_session(self, *args):
            calls.append(("bind", args))

    async def run_inline(function, *args):
        return function(*args)

    async def load_template(template_id):
        calls.append(("template", template_id))
        return None

    try:
        asyncio.run(prepare_stream_generation(
            SessionService(), [{"role": "user", "content": "问题"}], False,
            None, {"session_id": "s1", "template_id": "missing"},
            default_name_code="default", default_mode="llm", default_sql_mode="agent",
            add_attachment_policy=lambda messages: messages,
            load_template=load_template,
            run_in_threadpool=run_inline,
        ))
    except TemplateNotFoundException:
        assert [call[0] for call in calls] == ["bind", "template"]
        return
    raise AssertionError("missing stream template must raise TemplateNotFoundException")


def test_search_stream_generation_input_preserves_retrieval_context_and_options():
    calls = []
    template = {"prompt": "模板提示", "temperature": 0.2, "top_p": 0.7}

    async def load_template(template_id):
        calls.append(("template", template_id))
        return template

    def add_attachment_policy(messages):
        calls.append(("attachment_policy", messages))
        return [*messages, {"role": "system", "content": "附件策略"}]

    prepared = asyncio.run(prepare_chat_generation_input(
        template_id="tpl-1",
        llm_history=[
            {"role": "system", "content": "旧系统"},
            {"role": "user", "content": "旧问题"},
            {"role": "user", "content": "当前检索证据"},
        ],
        injected_content="当前检索证据",
        rag_system_prompt="RAG 规则",
        has_attachment_context=True,
        template_options={"temperature": None},
        requested_temperature=0.4,
        requested_top_p=0.8,
        load_template=load_template,
        add_attachment_policy=add_attachment_policy,
    ))

    assert prepared == (
        [
            {"role": "system", "content": "模板提示\n\nRAG 规则"},
            {"role": "user", "content": "旧问题"},
            {"role": "user", "content": "当前检索证据"},
            {"role": "system", "content": "附件策略"},
        ],
        None, 0.7,
    )
    assert calls == [
        ("template", "tpl-1"),
        (
            "attachment_policy",
            [
                {"role": "system", "content": "模板提示\n\nRAG 规则"},
                {"role": "user", "content": "旧问题"},
                {"role": "user", "content": "当前检索证据"},
            ],
        ),
    ]
