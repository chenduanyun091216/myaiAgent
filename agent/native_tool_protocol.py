"""Validate native model responses before LangGraph dispatches a tool batch."""

from langchain.agents.middleware import AgentMiddleware
from langchain_core.messages import AIMessage
from pydantic import ValidationError


class NativeToolResponseError(ValueError):
    pass


def rejects_native_tools(error):
    if getattr(error, "status_code", None) not in {400, 422}:
        return False
    detail = str(error).casefold()
    return any(marker in detail for marker in (
        "does not support tool", "does not support function call", "tools are not supported",
        "unsupported tool", "tool_calls not supported", "unrecognized request argument supplied: tools",
        "不支持工具调用",
    ))


def check_native_reply(message):
    finish = message.response_metadata.get("finish_reason")
    if finish in {"length", "max_tokens"}:
        raise NativeToolResponseError("模型输出被长度限制截断，请拆分任务")
    if finish in {"content_filter", "refusal"} or message.additional_kwargs.get("refusal"):
        raise NativeToolResponseError("模型拒绝完成本轮请求")
    if message.invalid_tool_calls or (finish in {"tool_calls", "function_call"} and not message.tool_calls):
        raise NativeToolResponseError("模型返回了不完整或无效的工具调用")


def final_native_text(message):
    if getattr(message, "type", None) != "ai":
        return ""
    check_native_reply(message)
    return "" if message.tool_calls else message.text.strip()


class NativeToolGuard(AgentMiddleware):
    def __init__(self, tools, batch_limit):
        self.schemas = {tool.name: tool.get_input_schema() for tool in tools}
        self.batch_limit = batch_limit

    def validate(self, response):
        message = response.result[-1] if response.result else None
        if not isinstance(message, AIMessage):
            raise NativeToolResponseError("模型响应格式无效")
        check_native_reply(message)
        calls = message.tool_calls
        if len(calls) > self.batch_limit:
            raise NativeToolResponseError(f"单轮工具调用超过 {self.batch_limit} 个，请拆分任务")
        ids = set()
        for call in calls:
            call_id = call.get("id")
            schema = self.schemas.get(call.get("name"))
            arguments = call.get("args")
            if not call_id or call_id in ids or schema is None or not isinstance(arguments, dict):
                raise NativeToolResponseError("模型返回了重复、未授权或无效的工具调用")
            if arguments.keys() - schema.model_fields.keys():
                raise NativeToolResponseError("模型工具调用含未知参数")
            try:
                schema.model_validate(arguments, strict=True)
            except ValidationError:
                raise NativeToolResponseError("模型工具调用参数无效") from None
            ids.add(call_id)
        return calls

    def wrap_model_call(self, request, handler):
        response = handler(request)
        self.validate(response)
        return response

    async def awrap_model_call(self, request, handler):
        response = await handler(request)
        self.validate(response)
        return response
