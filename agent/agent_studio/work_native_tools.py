"""Run each validated workspace tool batch in the order supplied by the model."""

import asyncio
import json

from agent.native_tool_protocol import NativeToolGuard, NativeToolResponseError
from agent.agent_studio.workspace import (
    MAX_TOOL_READ_CHARS, decode_text_file, is_binary_document, validate_project_path,
)


def read_workspace_page(files, path, start_line, start_char):
    path = validate_project_path(path)
    if path not in files:
        raise ValueError("项目中不存在该文件")
    if is_binary_document(path):
        raise ValueError("此文件为生成的二进制文档，请下载查看")
    body = decode_text_file(path, files[path]["content"])
    lines = body.splitlines(keepends=True)
    if start_char is None:
        start_char = sum(len(line) for line in lines[:max(0, start_line - 1)])
    if not 0 <= start_char <= len(body):
        raise ValueError("start_char 超出文件正文范围")
    # JSON escapes can make a page longer than the source text.
    page = {
        "path": path, "start_char": start_char, "total_chars": len(body), "total_lines": len(lines),
    }
    content = body[start_char:start_char + MAX_TOOL_READ_CHARS]
    while True:
        end = start_char + len(content)
        page.update(content=content, next_start_char=end if end < len(body) else None)
        output = json.dumps(page, ensure_ascii=False, separators=(",", ":"))
        if len(output) <= MAX_TOOL_READ_CHARS:
            return page, output
        content = content[:len(content) * MAX_TOOL_READ_CHARS // len(output) - 1]


class WorkspaceToolGuard(NativeToolGuard):
    def __init__(self, tools, ensure_running):
        super().__init__(tools, batch_limit=16)
        self.ensure_running = ensure_running
        self.call_count = 0
        self.batch = {}

    async def awrap_model_call(self, request, handler):
        self.ensure_running()
        response = await handler(request)
        self.ensure_running()
        calls = self.validate(response)
        self.call_count += len(calls)
        if self.call_count > 64:
            raise NativeToolResponseError("工作区工具调用超过 64 次，请拆分任务")
        self.batch = {}
        previous = None
        for call in calls:
            completed = asyncio.Event()
            self.batch[call["id"]] = (previous, completed)
            previous = completed
        return response

    async def awrap_tool_call(self, request, handler):
        previous, completed = self.batch[request.tool_call["id"]]
        if previous is not None:
            await previous.wait()
        self.ensure_running()
        result = await handler(request)
        completed.set()
        return result
