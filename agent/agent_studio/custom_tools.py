"""Validate tool documents and bind their fixed implementations to a model."""

import asyncio
import json
import os
import re
from typing import Any

import httpx
from langchain_core.tools import StructuredTool, ToolException
from pydantic import BaseModel, ConfigDict, Field, create_model

from agent.agent_studio.custom_python import MAX_PYTHON_CODE_CHARS, parse_python, python_function_source, run_python


CUSTOM_TOOL_PREFIX = "custom_"
_TYPES = {"string": str, "integer": int, "number": float, "boolean": bool, "object": dict[str, Any]}
_PARAMETER_NAME = re.compile(r"[A-Za-z][A-Za-z0-9_]{0,63}")
_HTTP_TIMEOUT = 8
_HTTP_MAX_BYTES = 24576


def custom_tool_ids(tools):
    return [item for item in tools if isinstance(item, str) and item.startswith(CUSTOM_TOOL_PREFIX)]


def _required_text(value, label, limit):
    if not isinstance(value, str) or not value.strip() or len(value) > limit:
        raise ValueError(f"{label}不能为空且不能超过 {limit} 个字符")
    return value.strip()


def _input_model(name, schema):
    if (
        not isinstance(schema, dict) or schema.get("type") != "object"
        or schema.keys() - {"type", "properties", "required", "additionalProperties"}
        or schema.get("additionalProperties", False) is not False
    ):
        raise ValueError("参数文档必须是对象类型的 JSON Schema，且不允许额外参数")
    properties, required = schema.get("properties"), schema.get("required", [])
    if not isinstance(properties, dict) or len(properties) > 20:
        raise ValueError("参数文档需填写 properties，最多 20 个参数")
    if (not isinstance(required, list)
            or any(not isinstance(key, str) or key not in properties for key in required)
            or len(required) != len(set(required))):
        raise ValueError("required 必须是已声明参数组成的无重复数组")

    fields = {}
    for key, definition in properties.items():
        if (not _PARAMETER_NAME.fullmatch(key) or hasattr(BaseModel, key)
                or key in {"config", "callbacks", "run_manager"}):
            raise ValueError(f"参数名无效：{key[:64]}")
        if not isinstance(definition, dict) or definition.keys() - {"type", "description", "items"}:
            raise ValueError(f"参数 {key} 只支持 type、description 和数组的 items")
        description = _required_text(definition.get("description"), f"参数 {key} 的说明", 500)
        kind = definition.get("type")
        if kind == "array":
            items = definition.get("items", {})
            if not isinstance(items, dict) or items.keys() - {"type"}:
                raise ValueError(f"参数 {key} 的 items 只支持声明元素类型")
            item_type = items.get("type")
            if items and (not isinstance(item_type, str) or item_type not in _TYPES):
                raise ValueError(f"参数 {key} 的数组元素类型无效")
            annotation = list[_TYPES[item_type]] if items else list[Any]
        elif isinstance(kind, str) and kind in _TYPES and "items" not in definition:
            annotation = _TYPES[kind]
        else:
            raise ValueError(f"参数 {key} 的类型无效")
        fields[key] = (annotation, Field(... if key in required else None, description=description))
    return create_model(name, __config__=ConfigDict(extra="forbid", strict=True, allow_inf_nan=False), **fields)


def _endpoint_headers(endpoint, method):
    try:
        url = httpx.URL(endpoint)
        allowlist = json.loads(os.environ.get("MYAI_STUDIO_HTTP_ENDPOINTS", "{}"))
    except (httpx.InvalidURL, ValueError):
        raise ValueError("HTTP 接口地址或服务端登记配置无效") from None
    if (url.scheme not in {"http", "https"} or not url.host or url.userinfo or url.query or url.fragment
            or any(char in endpoint for char in ("?", "#", "\\"))
            or any(char.isspace() for char in endpoint)):
        raise ValueError("请填写完整的 HTTP(S) 地址，地址不能包含凭据、查询参数或片段")
    entry = allowlist.get(endpoint) if isinstance(allowlist, dict) else None
    headers = entry.get(method) if isinstance(entry, dict) else None
    if not isinstance(headers, dict) or any(
        not isinstance(value, str) or key.lower() in {"host", "content-length", "transfer-encoding", "accept-encoding"}
        for key, value in headers.items()
    ):
        raise ValueError("该 HTTP 接口地址和请求方法尚未在服务端登记")
    return headers


def normalize_custom_tool(data):
    if not isinstance(data, dict):
        raise ValueError("自定义工具配置必须是 JSON 对象")
    definition = {
        "name": _required_text(data.get("name"), "工具名称", 120),
        "description": _required_text(data.get("description"), "用途和调用条件", 1200),
        "returns": _required_text(data.get("returns"), "返回值说明", 1000),
        "parameters": data.get("parameters"),
        "kind": data.get("kind"),
    }
    _input_model("CustomToolInput", definition["parameters"])
    if definition["kind"] == "python":
        source = _required_text(data.get("code"), "Python 代码", MAX_PYTHON_CODE_CHARS)
        definition["code"] = _required_text(python_function_source(source), "Python 函数", MAX_PYTHON_CODE_CHARS)
    elif definition["kind"] == "http":
        method = data.get("method")
        if method not in ("GET", "POST"):
            raise ValueError("HTTP 方法仅支持 GET 或 POST")
        endpoint = _required_text(data.get("url"), "HTTP 接口地址", 1500)
        _endpoint_headers(endpoint, method)
        if method == "GET" and any(
            item["type"] in ("object", "array") for item in definition["parameters"]["properties"].values()
        ):
            raise ValueError("GET 工具的参数只支持字符串、数值和布尔值")
        definition.update(method=method, url=endpoint)
    else:
        raise ValueError("请选择 HTTP 接口或 Python 代码")
    return definition


def _encode(value, max_chars):
    parts = []
    length = 0
    for part in json.JSONEncoder(ensure_ascii=False, allow_nan=False, separators=(",", ":")).iterencode(value):
        length += len(part)
        if length > max_chars:
            raise ValueError("自定义工具的入参或结果超过允许长度")
        parts.append(part)
    return "".join(parts)


async def _call_http(definition, arguments, encoded):
    method, endpoint = definition["method"], definition["url"]
    headers = httpx.Headers(_endpoint_headers(endpoint, method))
    headers["Accept-Encoding"] = "identity"
    if method == "POST":
        headers["Content-Type"] = "application/json"
    request = httpx.Request(method, endpoint, headers=headers, params=arguments if method == "GET" else None,
                            content=encoded.encode("utf-8") if method == "POST" else None)
    async with asyncio.timeout(_HTTP_TIMEOUT), httpx.AsyncHTTPTransport(trust_env=False) as transport:
        response = await transport.handle_async_request(request)
        try:
            if not 200 <= response.status_code < 300:
                raise ValueError(f"HTTP 接口返回状态码 {response.status_code}")
            if response.headers.get("content-encoding", "identity").lower() != "identity":
                raise ValueError("HTTP 工具只接受未压缩响应")
            payload = bytearray()
            async for chunk in response.aiter_raw():
                if len(payload) + len(chunk) > _HTTP_MAX_BYTES:
                    raise ValueError("HTTP 接口响应超过 24 KiB")
                payload.extend(chunk)
            try:
                content = payload.decode("utf-8")
                if "json" in response.headers.get("content-type", "").lower() and content:
                    return json.loads(content)
                return content
            except (UnicodeError, ValueError, RecursionError):
                raise ValueError("HTTP 接口响应必须是有效的 UTF-8 文本或 JSON") from None
        finally:
            await response.aclose()


def _build_tool(definition):
    name = definition["id"]
    input_model = _input_model(name, definition["parameters"])
    statements = parse_python(definition["code"])[0] if definition["kind"] == "python" else None

    def execute(**arguments):
        try:
            arguments = {key: value for key, value in arguments.items() if value is not None}
            encoded = _encode(arguments, 16000)
            result = (run_python(statements, arguments) if statements is not None else
                      asyncio.run(_call_http(definition, arguments, encoded)))
            return _encode(result, 6000)
        except TimeoutError:
            raise ToolException("HTTP 接口调用超时，请核对执行状态后再试") from None
        except (httpx.HTTPError, UnicodeError, RecursionError):
            raise ToolException("接口连接失败或工具数据格式无效") from None
        except ValueError as exc:
            raise ToolException(str(exc)) from None

    return StructuredTool.from_function(
        execute, name=name, args_schema=input_model,
        description=f"{definition['name']}。{definition['description']}\n返回值：{definition['returns']}",
        handle_tool_error=True, handle_validation_error="自定义工具参数未通过文档校验",
    )


def build_custom_tools(profile):
    return [_build_tool(definition) for definition in profile.get("custom_tools", ())]
