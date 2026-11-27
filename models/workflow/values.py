"""Safe value rendering used by workflow nodes and output serialization."""

import json
import re
from datetime import date, datetime
from pathlib import Path

from models.workflow.contracts import WorkflowExecutionError


_TEMPLATE_RE = re.compile(r"{{\s*([A-Za-z_][A-Za-z0-9_.-]*)\s*}}")


def _json_default(value):
    if isinstance(value, (datetime, date)):
        return value.isoformat(sep=" ") if isinstance(value, datetime) else value.isoformat()
    if isinstance(value, Path):
        return str(value)
    return str(value)


def json_safe(value):
    return json.loads(json.dumps(value, ensure_ascii=False, default=_json_default))


def json_text(value):
    return json.dumps(value, ensure_ascii=False, default=_json_default)


def _get_path(context, path):
    current = context
    for part in path.split("."):
        if isinstance(current, dict) and part in current:
            current = current[part]
        elif isinstance(current, list) and part.isdigit() and int(part) < len(current):
            current = current[int(part)]
        else:
            raise WorkflowExecutionError(f"变量 {path} 不存在，或来源节点未在当前分支执行")
    return current


def render_value(value, context):
    """Render ``{{ input.foo }}`` / ``{{ nodes.node_id.output }}`` without eval()."""
    if isinstance(value, dict):
        return {key: render_value(item, context) for key, item in value.items()}
    if isinstance(value, list):
        return [render_value(item, context) for item in value]
    if not isinstance(value, str):
        return value
    match = _TEMPLATE_RE.fullmatch(value.strip())
    if match:
        return _get_path(context, match.group(1))

    def substitute(item):
        result = _get_path(context, item.group(1))
        return json_text(result) if isinstance(result, (dict, list, bool)) or result is None else str(result)

    return _TEMPLATE_RE.sub(substitute, value)
