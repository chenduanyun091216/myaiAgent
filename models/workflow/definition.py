"""Validation and normalization for persisted workflow definitions."""

import re

from models.workflow.contracts import (
    NODE_OUTPUTS,
    NODE_TYPES,
    WorkflowValidationError,
    check_value_type,
    node_output_schema,
    _PARAM_RE,
    _TYPE_ALIASES,
    _TYPES,
)
from models.workflow.values import json_text


_ID_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_-]{0,63}$")
_TEMPLATE_RE = re.compile(r"{{\s*([A-Za-z_][A-Za-z0-9_.-]*)\s*}}")
_SQL_RE = re.compile(r"^\s*SELECT\b", re.IGNORECASE)
_SQL_BLOCK_RE = re.compile(r";|--|#|/\*|\*/", re.IGNORECASE)
_WRITE_RE = re.compile(r"\b(INSERT|UPDATE|DELETE|DROP|ALTER|TRUNCATE|REPLACE|CREATE|GRANT|REVOKE|CALL|LOAD)\b", re.IGNORECASE)
_SQL_LITERAL_RE = re.compile(r"'(?:''|\\.|[^'])*'|\"(?:\"\"|\\.|[^\"])*\"|`(?:``|[^`])*`")
_SQL_LOCK_RE = re.compile(r"\b(?:INTO\s+(?:OUTFILE|DUMPFILE)|FOR\s+UPDATE)\b", re.IGNORECASE)


def retired_ocr_issues(definition):
    nodes = definition.get('nodes') or []
    by_id = {node['id']: node for node in nodes if node.get('type') == 'ocr'}
    issues = []
    for node in by_id.values():
        config = node.get('config', {})
        if str(config.get('mode') or 'text').lower() in {'structured', 'auto'}:
            issues.append(f"OCR 节点 {node['name']}（{node['id']}）使用了已退役的表格识别")
        for spec in config.get('output_params', []):
            path = str(spec.get('source') or '')
            if re.search(r'\.(?:structured|tables|pred_html)\b|\.value\.', path) or (
                    re.search(r'\.value\s*}}', path) and spec.get('type') in {'Object', 'Array'}):
                issues.append(f"OCR 节点 {node['name']}（{node['id']}）的输出 {spec['name']} 依赖已退役的表格结果")
    for node in nodes:
        config = node.get('config', {})
        references = _TEMPLATE_RE.findall(json_text({key: value for key, value in config.items() if key != 'code'}))
        for path in references:
            root, _, tail = path.partition('.')
            ident, _, field_path = tail.partition('.')
            parts = field_path.split('.') if field_path else []
            if root == 'nodes' and ident in by_id and parts and (
                    parts[0] in {'structured', 'tables', 'pred_html'} or len(parts) > 1 and parts[0] == 'value'):
                issues.append(f"{node['name']}（{node['id']}）引用已退役的 OCR 输出 {path}")
    return list(dict.fromkeys(issues))


def validate_definition(definition, runnable=True):
    if not isinstance(definition, dict):
        raise WorkflowValidationError("工作流定义必须是 JSON 对象")
    nodes = definition.get("nodes")
    edges = definition.get("edges", [])
    if not isinstance(nodes, list) or not nodes:
        raise WorkflowValidationError("nodes 必须是非空数组")
    if not isinstance(edges, list):
        raise WorkflowValidationError("edges 必须是数组")
    normalized = {"version": int(definition.get("version", 1)), "nodes": [], "edges": []}
    ids = set()
    start_count = end_count = 0
    for raw_node in nodes:
        if not isinstance(raw_node, dict):
            raise WorkflowValidationError("每个节点必须是 JSON 对象")
        node_id = str(raw_node.get("id", "")).strip()
        node_type = str(raw_node.get("type", "")).strip()
        if not _ID_RE.fullmatch(node_id):
            raise WorkflowValidationError("节点 id 必须以字母开头，且只能包含字母、数字、下划线和短横线")
        if node_id in ids:
            raise WorkflowValidationError(f"节点 id 重复：{node_id}")
        if node_type not in NODE_TYPES:
            raise WorkflowValidationError(f"不支持的节点类型：{node_type}")
        ids.add(node_id)
        start_count += node_type == "start"
        end_count += node_type == "end"
        position = raw_node.get("position") if isinstance(raw_node.get("position"), dict) else {}
        try:
            position_x = float(position.get("x", 100))
            position_y = float(position.get("y", 100))
        except (TypeError, ValueError) as exc:
            raise WorkflowValidationError(f"节点位置必须是数字：{node_id}") from exc
        normalized["nodes"].append({
            "id": node_id,
            "type": node_type,
            "name": str(raw_node.get("name") or node_id)[:100],
            "config": raw_node.get("config") if isinstance(raw_node.get("config"), dict) else {},
            "position": {"x": position_x, "y": position_y},
        })
    if start_count != 1 or end_count != 1:
        raise WorkflowValidationError("工作流必须且只能包含一个开始节点和一个结束节点")

    for node in normalized["nodes"]:
        for key in ("input_params", "inputs", "output_params"):
            specs = node["config"].get(key, [])
            if not isinstance(specs, list):
                raise WorkflowValidationError(f"{node['name']} 的 {key} 必须是参数数组")
            names = set()
            for spec in specs:
                if not isinstance(spec, dict) or not _PARAM_RE.fullmatch(str(spec.get("name", ""))):
                    raise WorkflowValidationError(f"{node['name']} 参数名需以字母开头，仅包含字母、数字、下划线")
                name = spec["name"]
                if name in names:
                    raise WorkflowValidationError(f"{node['name']} 参数名重复：{name}")
                names.add(name)
                if _TYPE_ALIASES.get(spec.get("type", "String"), spec.get("type", "String")) not in _TYPES:
                    raise WorkflowValidationError(f"{node['name']} 参数类型无效：{name}")
                if key == "inputs" and spec.get("mode", "reference") not in {"reference", "constant"}:
                    raise WorkflowValidationError(f"{node['name']} 输入绑定方式无效：{name}")

    adjacency = {node_id: [] for node_id in ids}
    for raw_edge in edges:
        if not isinstance(raw_edge, dict):
            raise WorkflowValidationError("每条连线必须是 JSON 对象")
        source = str(raw_edge.get("source", "")).strip()
        target = str(raw_edge.get("target", "")).strip()
        if source not in ids or target not in ids:
            raise WorkflowValidationError("连线 source/target 必须引用已存在的节点")
        if source == target:
            raise WorkflowValidationError("不允许节点连接自身")
        adjacency[source].append(target)
        edge = {"source": source, "target": target}
        if raw_edge.get("when") not in (None, ""):
            edge["when"] = str(raw_edge["when"])[:50]
        normalized["edges"].append(edge)

    start_id = next(node["id"] for node in normalized["nodes"] if node["type"] == "start")
    end_id = next(node["id"] for node in normalized["nodes"] if node["type"] == "end")
    if not runnable:
        return normalized
    if issues := retired_ocr_issues(normalized):
        raise WorkflowValidationError('；'.join(issues))
    if not adjacency[start_id]:
        raise WorkflowValidationError("开始节点没有后继节点")
    visited, active = set(), set()

    def visit(node_id):
        if node_id in active:
            raise WorkflowValidationError("工作流不能包含循环连线")
        if node_id in visited:
            return
        active.add(node_id)
        for child in adjacency[node_id]:
            visit(child)
        active.remove(node_id)
        visited.add(node_id)

    visit(start_id)
    if end_id not in visited:
        raise WorkflowValidationError("结束节点不可从开始节点到达")
    if len(visited) != len(ids):
        raise WorkflowValidationError("存在从开始节点不可达的节点")
    parents = {node_id: set() for node_id in ids}
    for edge in normalized["edges"]:
        parents[edge["target"]].add(edge["source"])
    ancestor_cache = {}

    def ancestors(node_id):
        if node_id not in ancestor_cache:
            ancestor_cache[node_id] = parents[node_id] | set().union(*(ancestors(parent) for parent in parents[node_id]))
        return ancestor_cache[node_id]

    by_id = {node["id"]: node for node in normalized["nodes"]}
    for node in normalized["nodes"]:
        outgoing = [edge for edge in normalized["edges"] if edge["source"] == node["id"]]
        if node["type"] == "end":
            if outgoing:
                raise WorkflowValidationError("结束节点不能连接下游节点")
        elif not outgoing:
            raise WorkflowValidationError(f"{node['name']} 需要至少连接一个下游节点")
        available = ancestors(node["id"])
        cfg = node["config"]
        for spec in cfg.get("inputs", []):
            if spec.get("mode", "reference") == "reference" and not _TEMPLATE_RE.fullmatch(str(spec.get("source", "")).strip()):
                raise WorkflowValidationError(f"{node['name']} 的输入 {spec['name']} 请选择上游变量或改用常量")
            if spec.get("mode") == "constant":
                check_value_type(spec.get("value"), spec.get("type", "Any"), f"{node['name']} 输入 {spec['name']}")
        binding_names = {spec["name"] for spec in cfg.get("inputs", [])}
        if node["type"] == "end":
            binding_names |= {str(spec.get("name", "")) for spec in (cfg.get("output_params") or cfg.get("outputs") or []) if isinstance(spec, dict)}
        reference_cfg = {key: value for key, value in cfg.items() if key not in {"code", "inputs"}}
        reference_cfg["inputs"] = [spec.get("source", "") for spec in cfg.get("inputs", []) if spec.get("mode", "reference") == "reference"]
        for path in _TEMPLATE_RE.findall(json_text(reference_cfg)):
            parts = path.split(".")
            if parts[0] == "nodes" and (len(parts) < 3 or parts[1] not in available):
                raise WorkflowValidationError(f"{node['name']} 引用了不可用的上游变量：{path}")
            if parts[0] == "nodes" and len(parts) >= 3:
                origin = by_id[parts[1]]
                declared = {spec["name"] for spec in node_output_schema(origin)}
                aliases = {name for name, _ in NODE_OUTPUTS.get(origin["type"], [])} | {"value", "output", "inputs", "outputs"}
                if origin["type"] == "start":
                    aliases |= {"rawQuery", "chatHistory", "files", "fileNames", "fileUrls", "request_id", "conversation_id", "end_user_id", "fields"}
                if (declared or origin["type"] != "start") and parts[2] not in declared | aliases:
                    raise WorkflowValidationError(f"{node['name']} 引用的上游输出未定义：{path}")
            if parts[0] == "params" and (len(parts) < 2 or parts[1] not in binding_names):
                raise WorkflowValidationError(
                    f"{node['name']} 未定义输入参数：{path}"
                    "（请在该节点「输入」中添加同名参数，或改用 {{ nodes.上游节点.字段 }} 形式引用）"
                )
    return normalized


def validate_read_only_sql(sql):
    text = str(sql or "").strip()
    check_text = _SQL_LITERAL_RE.sub(" ", text)
    if not _SQL_RE.match(text) or _SQL_BLOCK_RE.search(text) or _WRITE_RE.search(check_text) or _SQL_LOCK_RE.search(check_text):
        raise WorkflowValidationError("数据库节点只允许执行单条只读 SELECT 语句")
    return text
