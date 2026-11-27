import json
import os
import unittest
from unittest.mock import patch

import httpx
from fastapi import FastAPI
from fastapi.testclient import TestClient
from langchain_core.language_models.fake_chat_models import FakeMessagesListChatModel
from langchain_core.messages import AIMessage, ToolMessage

from agent.agent_studio.custom_tools import build_custom_tools, normalize_custom_tool
from client.orm_client import ORMClient
from models.agent_studio.entities import StudioCustomTool
from sqlalchemy import insert
from test.storage.support import isolated_storage
from views import agent_studio_view


PREFIX = "/jxai/apijson/manager/agent-studio"
PYTHON_TOOL = {
    "kind": "python", "name": "订单金额", "description": "用户提供订单数量时计算金额",
    "returns": "amount 字段为元",
    "parameters": {"type": "object", "properties": {
        "quantity": {"type": "integer", "description": "订单数量"},
    }, "required": ["quantity"]},
    "code": 'def run(input_data):\n    quantity = input_data["quantity"]\n    return {"amount": quantity * 7}',
}


def tool_call(tool_id):
    return {"type": "tool_call", "id": "order-total", "name": tool_id, "args": {"quantity": 6}}


class CustomToolsTest(unittest.TestCase):
    def test_owner_crud_binding_and_both_model_runtime_paths(self):
        app = FastAPI()
        app.include_router(agent_studio_view.agent_studio_router)
        owner = {"username": "alice"}
        with isolated_storage(), TestClient(app) as client, patch.object(
            agent_studio_view, "_current_user", return_value=None,
        ) as current_user:
            self.assertEqual(client.post(PREFIX + "/custom-tools/query", json={}).status_code, 401)
            current_user.return_value = owner
            created = client.post(PREFIX + "/custom-tools", json={**PYTHON_TOOL, "created_by": "bob"})
            self.assertEqual(created.status_code, 200, created.text)
            tool = created.json()["tool"]
            tool_id = tool["id"]
            tool_url = PREFIX + "/custom-tools/" + tool_id
            catalog = client.post(PREFIX + "/tools", json={}).json()["tools"]
            item = next(item for item in catalog if item["id"] == tool_id)
            self.assertEqual(item["name"], "订单金额")
            self.assertNotIn("code", item)
            self.assertEqual(client.post(PREFIX + "/custom-tools/query", json={}).json()["tools"], [tool])

            config = {"name": "业务助手", "instructions": "用工具计算", "tools": [tool_id], "runtime_engine": "agent"}
            created = client.post(PREFIX + "/agents", json=config)
            self.assertEqual(created.status_code, 200, created.text)
            agent_url = PREFIX + "/agents/" + str(created.json()["agent"]["id"])

            current_user.return_value = {"username": "bob", "is_admin": True}
            self.assertEqual(client.post(PREFIX + "/custom-tools/query", json={}).json()["tools"], [])
            self.assertEqual(client.put(tool_url, json=PYTHON_TOOL).status_code, 404)
            self.assertEqual(client.delete(tool_url).status_code, 404)
            self.assertEqual(client.post(PREFIX + "/agents", json=config).status_code, 400)
            self.assertEqual(client.post(agent_url + "/run", json={"question": "计算金额"}).status_code, 403)
            self.assertEqual(client.post(PREFIX + "/chat-agent/run", json={
                "question": "计算金额", "runtime_engine": "agent", "tools": [tool_id],
            }).status_code, 400)
            current_user.return_value = owner
            self.assertEqual(client.post(agent_url + "/publish").status_code, 400)

            case = self

            class NativeModel(FakeMessagesListChatModel):
                def bind_tools(self, tools, **kwargs):
                    case.assertEqual([tool.name for tool in tools], [tool_id])
                    case.assertIn("amount 字段为元", tools[0].description)
                    return self

                def _generate(self, messages, stop=None, run_manager=None, **kwargs):
                    if isinstance(messages[-1], ToolMessage):
                        case.assertEqual(json.loads(messages[-1].content), {"amount": 42})
                    return super()._generate(messages, stop=stop, run_manager=run_manager, **kwargs)

            question = {"question": "6 个的金额是多少"}
            with patch("agent.agent_studio.runtime.create_chat_model", return_value=NativeModel(responses=[
                AIMessage(content="", tool_calls=[tool_call(tool_id)]), AIMessage(content="金额是 42 元"),
            ])):
                native = client.post(agent_url + "/run", json=question)
            self.assertEqual(native.status_code, 200, native.text)
            self.assertEqual(native.json()["trace"][0]["tool"], tool_id)
            self.assertEqual(native.json()["trace"][0]["status"], "completed")
            self.assertEqual(native.json()["answer"], "金额是 42 元")

            # An edit to the definition affects the existing binding on the next run.
            changed = {**PYTHON_TOOL, "code": PYTHON_TOOL["code"].replace("* 7", "* 9")}
            self.assertEqual(client.put(tool_url, json=changed).json()["tool"]["id"], tool_id)
            self.assertEqual(client.put(agent_url, json={**config, "runtime_engine": "chat"}).status_code, 200)

            class ChatModel:
                async def achat(self, messages, **kwargs):
                    case.assertIn('订单数量', messages[0]["content"])
                    if messages[-1]["content"] == question["question"]:
                        content = json.dumps({"tool_calls": [{"id": "order-total", "type": "function",
                            "function": {"name": tool_id, "arguments": '{"quantity":6}'}}]})
                    else:
                        result = json.loads(messages[-1]["content"])
                        case.assertEqual(json.loads(result["output"]), {"amount": 54})
                        content = "金额是 54 元"
                    return {"success": True, "data": {"choices": [{"message": {"content": content}}]}}

            with patch("agent.agent_studio.runtime.get_llm_client", return_value=ChatModel()):
                chat = client.post(agent_url + "/run", json=question)
                system_chat = client.post(PREFIX + "/chat-agent/run", json={
                    **question, "tools": [tool_id], "runtime_engine": "chat",
                })
            self.assertEqual(chat.status_code, 200, chat.text)
            self.assertEqual(chat.json()["trace"][0]["status"], "completed")
            self.assertEqual(chat.json()["answer"], "金额是 54 元")
            self.assertEqual(system_chat.status_code, 200, system_chat.text)
            self.assertEqual(system_chat.json()["trace"][0]["tool"], tool_id)

            self.assertEqual(client.delete(tool_url).status_code, 200)
            missing = client.post(agent_url + "/run", json=question)
            self.assertEqual(missing.status_code, 400)
            self.assertIn("重新选择工具", missing.json()["error"])
            self.assertEqual(client.put(agent_url, json={**config, "tools": []}).status_code, 200)
            self.assertEqual(client.post(agent_url + "/publish").status_code, 200)

    def test_python_requires_complete_doc_and_only_runs_supported_data_syntax(self):
        for patch_doc in [
            {"returns": ""}, {"code": "def run(input_data):\n    return input_data.keys()"},
            {"code": "def run(input_data):\n    import math\n    return 1"},
            {"code": "def run(input_data):\n    while True:\n        return 1"},
            {"code": "def run(input_data, extra=1):\n    return extra"},
            {"code": "def run(input_data):\n    if input_data:\n        return 1"},
            {"code": "def run(input_data):\n    def helper():\n        return 1\n    return helper()"},
            {"parameters": {"type": "object", "properties": {"quantity": {"type": "integer"}}}},
        ]:
            with self.subTest(patch_doc=patch_doc), self.assertRaises(ValueError):
                normalize_custom_tool({**PYTHON_TOOL, **patch_doc})
        tool_id = "custom_" + "a" * 32
        tool, = build_custom_tools({"custom_tools": [{"id": tool_id, **normalize_custom_tool(PYTHON_TOOL)}]})
        self.assertEqual(tool.invoke({"quantity": 0}), '{"amount":0}')
        rejected = tool.invoke({**tool_call(tool_id), "args": {"quantity": "6"}})
        self.assertEqual(rejected.status, "error")
        rejected = tool.invoke({**tool_call(tool_id), "args": {"quantity": 6, "extra": 1}})
        self.assertEqual(rejected.status, "error")
        optional_doc = {**PYTHON_TOOL, "parameters": {**PYTHON_TOOL["parameters"], "required": []},
                        "code": 'def run(input_data):\n    return len(input_data)'}
        optional, = build_custom_tools({"custom_tools": [{"id": tool_id, **normalize_custom_tool(optional_doc)}]})
        self.assertEqual(optional.invoke({}), "0")

    def test_function_can_return_from_a_branch_or_return_explicit_null(self):
        code = 'def run(input_data):\n    if input_data["quantity"] > 0:\n        return "有结果"\n    return None'
        tool_id = "custom_" + "c" * 32
        tool, = build_custom_tools({"custom_tools": [{"id": tool_id, **normalize_custom_tool({**PYTHON_TOOL, "code": code})}]})
        self.assertEqual(tool.invoke({"quantity": 1}), '"有结果"')
        self.assertEqual(tool.invoke({"quantity": 0}), "null")

    def test_existing_python_tool_opens_as_function_without_changing_its_output(self):
        tool_id = "custom_" + "d" * 32
        legacy = {**PYTHON_TOOL, "code": '# 原有说明\noutput = """第一行\n第二行"""'}
        app = FastAPI()
        app.include_router(agent_studio_view.agent_studio_router)
        with isolated_storage() as (database, _), TestClient(app) as client, patch.object(
            agent_studio_view, "_current_user", return_value={"username": "alice"},
        ):
            ORMClient(database).execute_insert(
                insert(StudioCustomTool.__table__).values(
                    id=tool_id, created_by="alice", definition_json=json.dumps(legacy),
                ), (),
            )
            old, = build_custom_tools({"custom_tools": [{"id": tool_id, **legacy}]})
            self.assertEqual(json.loads(old.invoke({"quantity": 6})), "第一行\n第二行")
            editable, = client.post(PREFIX + "/custom-tools/query", json={}).json()["tools"]
            self.assertTrue(editable["code"].startswith("def run(input_data):\n"))
            self.assertIn("# 原有说明", editable["code"])
            saved = client.put(PREFIX + "/custom-tools/" + tool_id, json=editable)
            self.assertEqual(saved.status_code, 200, saved.text)
            tool, = build_custom_tools({"custom_tools": [saved.json()["tool"]]})
            self.assertEqual(tool.invoke({"quantity": 6}), old.invoke({"quantity": 6}))

    def test_http_tool_checks_endpoint_and_method_sends_arguments_and_bounds_response(self):
        endpoint = "https://api.example.test/orders"
        payload = {**PYTHON_TOOL, "kind": "http", "method": "POST", "url": endpoint}
        requests = []
        responses = iter([
            (200, b'{"amount":42}', {"Content-Type": "application/json"}),
            (302, b"", {"Location": "https://redirect.example.test"}),
            (200, b"x" * (24 * 1024 + 1), {}),
            (200, b"ok", {}),
        ])

        async def respond(request):
            requests.append(request)
            status, content, headers = next(responses)
            return httpx.Response(status, headers=headers, stream=httpx.ByteStream(content))

        tool_id = "custom_" + "b" * 32
        allowlist = json.dumps({endpoint: {"POST": {"X-Service-Token": "test-token"}, "GET": {}}})
        with patch.dict(os.environ, {"JXAI_STUDIO_HTTP_ENDPOINTS": allowlist}), patch(
            "agent.agent_studio.custom_tools.httpx.AsyncHTTPTransport", return_value=httpx.MockTransport(respond),
        ):
            for changes in [{"url": endpoint + "/extra"}, {"method": "DELETE"}, {"url": endpoint + "?page=1"}]:
                with self.subTest(changes=changes), self.assertRaises(ValueError):
                    normalize_custom_tool({**payload, **changes})
            tool, = build_custom_tools({"custom_tools": [{"id": tool_id, **normalize_custom_tool(payload)}]})
            self.assertEqual(tool.invoke(tool_call(tool_id)).content, '{"amount":42}')
            for expected in ["302", "24 KiB"]:
                result = tool.invoke(tool_call(tool_id))
                self.assertEqual(result.status, "error")
                self.assertIn(expected, result.content)
            get, = build_custom_tools({"custom_tools": [{"id": tool_id, **normalize_custom_tool({**payload, "method": "GET"})}]})
            self.assertEqual(get.invoke(tool_call(tool_id)).content, '"ok"')
            with patch.dict(os.environ, {"JXAI_STUDIO_HTTP_ENDPOINTS": "{}"}):
                self.assertEqual(tool.invoke(tool_call(tool_id)).status, "error")
        self.assertEqual(len(requests), 4)
        self.assertEqual(requests[0].headers["X-Service-Token"], "test-token")
        self.assertEqual(json.loads(requests[0].content), {"quantity": 6})
        self.assertEqual(requests[3].url.params["quantity"], "6")
