"""Workflow node contracts and input type validation.

This module deliberately contains no persistence or execution code.  The
workflow service imports these contracts so validation stays separate from
persistence and execution.
"""

import re


NODE_TYPES = {
    "start", "end", "llm", "parse_file", "ocr", "python", "database", "rag",
    "http", "document", "condition", "branch",
}

# Public output names are shared with the editor; legacy value/content paths remain valid.
NODE_OUTPUTS = {
    "llm": [("output", "String"), ("content", "String")],
    "parse_file": [("text", "String"), ("records", "Array"), ("file", "Object"), ("files", "Array")],
    "ocr": [("text", "String"), ("lines", "Array"), ("count", "Integer"), ("value", "String")],
    "python": [("output", "Any"), ("stdout", "String")],
    "database": [("rows", "Array"), ("row_count", "Integer"), ("affected_rows", "Integer"), ("results", "Array"), ("result_sets", "Array")],
    "rag": [("hits", "Array"), ("stats", "Object")],
    "http": [("body", "Any"), ("status_code", "Integer"), ("headers", "Object")],
    "document": [
        ("file_id", "String"), ("download_url", "String"), ("filename", "String"),
        ("media_type", "String"), ("size_bytes", "Integer"), ("value", "Object"),
        ("format", "String"), ("content", "Any"),
    ],
    "condition": [("value", "Boolean")],
    "branch": [("route", "String")],
}

_PARAM_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,63}$")
_TYPE_ALIASES = {
    "text": "String", "number": "Float", "boolean": "Boolean",
    "array": "Array", "object": "Object", "file": "File", "image": "File",
}
_TYPES = {"String", "Integer", "Float", "Boolean", "Array", "Array<String>", "Object", "File", "Any"}


class WorkflowValidationError(ValueError):
    """The workflow definition or input does not satisfy its contract."""


class WorkflowExecutionError(RuntimeError):
    """A valid workflow could not be executed."""


class WorkflowCapacityError(WorkflowExecutionError):
    """This worker cannot admit another workflow run yet."""


def check_value_type(value, kind, label):
    kind = _TYPE_ALIASES.get(kind, kind)
    checks = {
        "String": lambda: isinstance(value, str),
        "Integer": lambda: isinstance(value, int) and not isinstance(value, bool),
        "Float": lambda: isinstance(value, (int, float)) and not isinstance(value, bool),
        "Boolean": lambda: isinstance(value, bool),
        "Array": lambda: isinstance(value, list),
        "Array<String>": lambda: isinstance(value, list) and all(isinstance(item, str) for item in value),
        "Object": lambda: isinstance(value, dict),
        "File": lambda: (
            isinstance(value, dict) and bool(value.get("file_id") or value.get("path"))
        ) or (
            isinstance(value, list) and bool(value)
            and all(isinstance(item, dict) and bool(item.get("file_id") or item.get("path")) for item in value)
        ),
        "Any": lambda: True,
    }
    if kind not in checks or not checks[kind]():
        raise WorkflowValidationError(f"{label} 类型必须是 {kind}")
    return value


def validate_inputs(specs, values):
    values = dict(values)
    for spec in specs:
        name = spec["name"]
        if name not in values and "default" in spec:
            values[name] = spec["default"]
        if name not in values or values[name] is None or values[name] == "":
            if spec.get("required"):
                raise WorkflowValidationError(f"请填写必填参数：{name}")
            values.setdefault(name, None)
            continue
        check_value_type(values[name], spec.get("type", "String"), f"输入参数 {name}")
    return values


def node_output_schema(node):
    cfg = node.get("config", {})
    if node["type"] == "start":
        return cfg.get("input_params", [])
    if "output_params" in cfg:
        return cfg["output_params"]
    return [
        {"name": name, "type": "Any" if node["type"] == "llm" and name == "output" and cfg.get("output_format") == "json" else kind}
        for name, kind in NODE_OUTPUTS.get(node["type"], [])
    ]
