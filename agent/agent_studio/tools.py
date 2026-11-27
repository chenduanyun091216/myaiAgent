"""Bounded document and data tools for Agent Studio."""

import base64
import json
import re
import threading
from datetime import datetime, timedelta

from langchain_core.tools import tool
from agent.agent_studio.generated_files import bounded_text as _text, table_rows as _rows
from agent.agent_studio.generated_files import render_document, render_spreadsheet
from agent.agent_studio.workspace import workspace_media_type


def build_productivity_tools(profile, files):
    selected = set(profile.get("tools") or [])
    tools = []
    file_lock = threading.Lock()

    def save(payload, filename, suffix, media_type):
        name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", filename).strip(" .")[:100] or "agent-output"
        if not name.lower().endswith(suffix):
            name += suffix
        # LangGraph can execute several tool calls concurrently in one turn.
        with file_lock:
            if len(files) >= 4:
                raise ValueError("单轮最多生成 4 个文件")
            file = {"filename": name, "media_type": media_type, "size_bytes": len(payload),
                    "content_base64": base64.b64encode(payload).decode("ascii")}
            files.append(file)
        return json.dumps({key: file[key] for key in ("filename", "media_type", "size_bytes")}, ensure_ascii=False)

    if "generate_document" in selected:
        @tool("generate_document")
        def generate_document(content: str, filename: str = "report", format: str = "docx") -> str:
            """Generate a Word (docx), Markdown (md), or PDF (pdf) file for download. Content supports headings and bullet lists; PDF supports Chinese."""
            fmt = {"word": "docx", "markdown": "md"}.get(format.lower(), format.lower())
            payload = render_document(content, fmt)
            return save(payload, filename, "." + fmt, workspace_media_type("output." + fmt))

        tools.append(generate_document)

    if "generate_spreadsheet" in selected:
        @tool("generate_spreadsheet")
        def generate_spreadsheet(rows_json: str, filename: str = "table", format: str = "xlsx") -> str:
            """Generate an Excel (xlsx) or CSV file from a JSON array of objects or row arrays. Object keys become headers; values are literal data, never formulas. Return it for direct download."""
            fmt = format.lower()
            payload = render_spreadsheet(rows_json, fmt)
            return save(payload, filename, "." + fmt, workspace_media_type("output." + fmt))

        tools.append(generate_spreadsheet)

    if "transform_json" in selected:
        @tool("transform_json")
        def transform_json(payload: str, action: str = "format", path: str = "") -> str:
            """Format JSON, extract a value using a dot-separated object key/array index path, or convert an object array to rows (action=to_rows). Returns JSON, never executes strings."""
            value = json.loads(_text(payload))
            if action == "extract":
                for key in path.split(".") if path else []:
                    value = value[int(key)] if isinstance(value, list) else value[key]
            elif action == "to_rows":
                value = _rows(payload)
            elif action != "format":
                raise ValueError("action 仅支持 format、extract、to_rows")
            result = json.dumps(value, ensure_ascii=False, indent=2)
            if len(result) > 120000:
                raise ValueError("转换结果超过 120000 个字符，请缩小输入")
            return result

        tools.append(transform_json)

    if "process_text" in selected:
        @tool("process_text")
        def process_text(text: str, action: str = "count", search: str = "", replacement: str = "") -> str:
            """Count characters/lines/words, find literal text, replace literal text, or deduplicate lines (actions count/find/replace/dedupe). No regular expressions or code execution."""
            _text(text)
            _text(search)
            _text(replacement)
            if action == "count":
                return json.dumps({"characters": len(text), "lines": len(text.splitlines()), "words": len(text.split())})
            if action == "dedupe":
                return "\n".join(dict.fromkeys(text.splitlines()))
            if action not in {"find", "replace"} or not search:
                raise ValueError("action 仅支持 count、find、replace、dedupe；查找和替换需要非空 search")
            if action == "find":
                return json.dumps({"count": text.count(search), "first_index": text.find(search)})
            if len(text) + text.count(search) * max(0, len(replacement) - len(search)) > 120000:
                raise ValueError("替换结果超过 120000 个字符")
            return text.replace(search, replacement)

        tools.append(process_text)

    if "calculate_date" in selected:
        @tool("calculate_date")
        def calculate_date(date: str, action: str = "add", days: int = 0, other_date: str = "") -> str:
            """Add integer days to an ISO date/datetime or calculate difference (other_date minus date) in days and seconds. Use consistent timezone offsets."""
            start = datetime.fromisoformat(date)
            if action == "diff":
                delta = datetime.fromisoformat(other_date) - start
                return json.dumps({"days": delta.total_seconds() / 86400, "seconds": delta.total_seconds()})
            if action != "add" or abs(days) > 365000:
                raise ValueError("action 仅支持 add、diff；偏移不能超过 365000 天")
            result = start + timedelta(days=days)
            return result.date().isoformat() if len(date) == 10 else result.isoformat()

        tools.append(calculate_date)

    return tools
