"""Workflow graph scheduling and node dispatch."""

import asyncio
import json
import logging
import threading
import time
from datetime import datetime

from client.llm_client import get_llm_client
from config import config
from functools import partial

from starlette.concurrency import run_in_threadpool

from models.rag.budget import RetrievalBudget, await_retrieval
from models.workflow.contracts import WorkflowExecutionError, check_value_type, validate_inputs
from models.workflow.definition import validate_definition
from models.workflow.values import json_safe, json_text, render_value
from models.chat import router as chat_router
from models.llm.json_format import JsonFormatValidator
from utils.async_boundary import await_complete, run_sync_complete

_json_text = json_text
logger = logging.getLogger(__name__)
_MAX_PARALLEL_NODES = 8


class WorkflowCancelledError(Exception):
    """Raised after a workflow stop request has interrupted the active node batch."""


class WorkflowExecutionMixin:
    def _cancellation_requested(self, run_id):
        try:
            return self.get_run_status(run_id) in {"cancelling", "cancelled"}
        except Exception:
            logger.exception("查询工作流停止状态失败: %s", run_id)
            return False

    def _run_in_worker(self, workflow, run_id, input_data, runtime_files=None, request_auth=None):
        if not self._claim_run(run_id):
            logger.info("workflow run already claimed: %s", run_id)
            return
        try:
            if request_auth:
                output = asyncio.run(self._execute(workflow, run_id, input_data, runtime_files or {}, request_auth))
            else:
                output = asyncio.run(self._execute(workflow, run_id, input_data, runtime_files or {}))
            updated = self._update_run(run_id, "succeeded", output_json=output, current_node="", finished_at=datetime.now())
            if not updated and self._cancellation_requested(run_id):
                self.finish_cancelled_run(run_id)
        except WorkflowCancelledError:
            self.finish_cancelled_run(run_id)
        except Exception as exc:
            if self._cancellation_requested(run_id):
                self.finish_cancelled_run(run_id)
                return
            logger.exception("workflow run failed: %s", run_id)
            self._update_run(run_id, "failed", error_text=str(exc)[:4000], finished_at=datetime.now())

    async def _execute(self, workflow, run_id, input_data, runtime_files=None, request_auth=None):
        from client.async_resources import async_resource_scope

        async with async_resource_scope(kind='workflow'):
            return await self._execute_graph(workflow, run_id, input_data, runtime_files, request_auth)

    async def _execute_graph(self, workflow, run_id, input_data, runtime_files=None, request_auth=None):
        definition = validate_definition(workflow["definition"])
        nodes = {node["id"]: node for node in definition["nodes"]}
        edges = definition["edges"]
        start_id = next(node["id"] for node in definition["nodes"] if node["type"] == "start")
        outputs = {}
        node_values = {}
        trace = []
        context = {
            "input": input_data,
            "nodes": node_values,
            "run": {"id": run_id, "workflow_id": workflow["id"], "created_by": input_data.get("_created_by", "workflow")},
            "runtime_files": runtime_files or {},
            "workflow_cancelled": threading.Event(),
        }
        incoming = {node_id: [] for node_id in nodes}
        outgoing = {node_id: [] for node_id in nodes}
        for index, edge in enumerate(edges):
            incoming[edge["target"]].append(index)
            outgoing[edge["source"]].append(index)
        # 入线状态：None 未决定、True 走这条线、False 不走（上游没跑或路由不匹配）。
        # 一个节点的入线全部确定后才轮到自己：有入线被激活就执行一次（多上游汇合时等齐再跑），全没激活就跳过。
        edge_state = [None] * len(edges)
        done, skipped = set(), set()
        while True:
            if await run_sync_complete(self._cancellation_requested, run_id):
                await run_sync_complete(self.record_cancellation_progress, run_id, json_safe({"nodes": outputs, "trace": trace}))
                raise WorkflowCancelledError()
            ready = [node_id for node_id in nodes if node_id not in done and node_id not in skipped and self._node_ready(node_id, start_id, incoming, edge_state)][: _MAX_PARALLEL_NODES]
            if not ready:
                break
            wave_contexts = {node_id: {**context} for node_id in ready}
            serialized_outputs = {}

            async def execute_node(current_id):
                node = nodes[current_id]
                node_context = wave_contexts[current_id]
                node_context["metrics"] = {}
                started = time.monotonic()
                entry = {"node_id": current_id, "name": node["name"], "type": node["type"], "status": "running", "inputs": {}, "started_at": datetime.now().isoformat(), "metrics": node_context["metrics"]}
                trace.append(entry)
                try:
                    node_context["params"] = self._resolve_inputs(node, node_context)
                    if "inputs" in node["config"]:
                        actual_inputs = node_context["params"]
                    elif node["type"] == "end" and ("output_params" in node["config"] or "outputs" in node["config"]):
                        actual_inputs = {spec["name"]: spec.get("value") if spec.get("mode") == "constant" else render_value(spec.get("source", ""), node_context) for spec in node["config"].get("output_params", node["config"].get("outputs", []))}
                    elif node["type"] == "start":
                        actual_inputs = {key: value for key, value in input_data.items() if not key.startswith("_")}
                    else:
                        actual_inputs = render_value({key: value for key, value in node["config"].items() if key not in {"code", "output_params", "outputs", "template"}}, node_context)
                    entry["inputs"] = json_safe(actual_inputs)
                    write_started = time.perf_counter()
                    if await run_sync_complete(self._update_run, run_id, "running", current_node=current_id, output_json=json_safe({"nodes": outputs, "trace": trace})) == 0:
                        if await run_sync_complete(self._cancellation_requested, run_id):
                            raise WorkflowCancelledError()
                        raise WorkflowExecutionError("工作流运行租约已失效，请手动重新运行")
                    node_context["metrics"]["trace_write_ms"] = round((time.perf_counter() - write_started) * 1000, 2)
                    node_timeout = max(1, int(config.WORKFLOW_NODE_TIMEOUT))
                    if node["type"] == "llm":
                        node_timeout = max(node_timeout, int(config.LLM_TIMEOUT) + 5)
                    if request_auth and node["type"] == "http":
                        node_result = self._execute_node(node, node_context, request_auth)
                    else:
                        node_result = self._execute_node(node, node_context)
                    result = await asyncio.wait_for(node_result, timeout=node_timeout)
                    serialized_outputs[current_id] = self._serialize_node_outputs(node, result)
                    entry.update(status="succeeded", outputs=serialized_outputs[current_id], duration_ms=round((time.monotonic() - started) * 1000))
                    return result
                except asyncio.CancelledError:
                    entry.update(status="cancelled", duration_ms=round((time.monotonic() - started) * 1000))
                    await run_sync_complete(self._update_run, run_id, "running", current_node=current_id, output_json=json_safe({"nodes": outputs, "trace": trace}))
                    raise
                except WorkflowCancelledError:
                    entry.update(status="cancelled", duration_ms=round((time.monotonic() - started) * 1000))
                    raise
                except Exception as exc:
                    message = f"节点执行超过 {config.WORKFLOW_NODE_TIMEOUT} 秒" if isinstance(exc, asyncio.TimeoutError) else str(exc)
                    entry.update(status="failed", error=message, duration_ms=round((time.monotonic() - started) * 1000))
                    await run_sync_complete(self._update_run, run_id, "running", current_node=current_id, output_json=json_safe({"nodes": outputs, "trace": trace}))
                    raise WorkflowExecutionError(f"{node['name']}：{message}") from exc

            node_tasks = [asyncio.create_task(execute_node(node_id)) for node_id in ready]

            async def watch_cancellation():
                while not context["workflow_cancelled"].is_set():
                    await asyncio.sleep(0.25)
                    if await run_sync_complete(self._cancellation_requested, run_id):
                        context["workflow_cancelled"].set()
                        for task in node_tasks:
                            if not task.done():
                                task.cancel()
                        return

            watcher = asyncio.create_task(watch_cancellation())
            try:
                results = await asyncio.gather(*node_tasks, return_exceptions=True)
            finally:
                watcher.cancel()
                await asyncio.gather(watcher, return_exceptions=True)
            failures = []
            cancellations = []
            for node_id, result in zip(ready, results):
                if isinstance(result, asyncio.CancelledError):
                    cancellations.append(result)
                elif isinstance(result, BaseException):
                    failures.append(result)
                else:
                    node_values[node_id] = json_safe(result)
                    outputs[node_id] = serialized_outputs[node_id]
                    done.add(node_id)
                    if nodes[node_id]["type"] == "start":
                        context["input"] = wave_contexts[node_id]["input"]
            context["nodes"] = node_values
            if context["workflow_cancelled"].is_set():
                await run_sync_complete(self.record_cancellation_progress, run_id, json_safe({"nodes": outputs, "trace": trace}))
                raise WorkflowCancelledError()
            if cancellations or failures:
                if any(isinstance(result, WorkflowCancelledError) for result in failures):
                    await run_sync_complete(self.record_cancellation_progress, run_id, json_safe({"nodes": outputs, "trace": trace}))
                    raise WorkflowCancelledError()
                failed_node = next((node_id for node_id, result in zip(ready, results) if isinstance(result, BaseException) and not isinstance(result, asyncio.CancelledError)), ready[0])
                await run_sync_complete(self._update_run, run_id, "running", current_node=failed_node, output_json=json_safe({"nodes": outputs, "trace": trace}))
                if cancellations:
                    raise cancellations[0]
                raise failures[0]

            if await run_sync_complete(self._cancellation_requested, run_id):
                await run_sync_complete(self.record_cancellation_progress, run_id, json_safe({"nodes": outputs, "trace": trace}))
                raise WorkflowCancelledError()

            for node_id, result in zip(ready, results):
                node = nodes[node_id]
                if node["type"] == "end":
                    return {"value": result.get("value", result), "nodes": outputs, "trace": trace}
                active = self._next_edges(node, result, edges)
                for index in outgoing[node_id]:
                    edge_state[index] = index in active
            self._settle_skips(incoming, outgoing, edge_state, done, skipped)
        raise WorkflowExecutionError("工作流未正常结束")

    @staticmethod
    def _node_ready(node_id, start_id, incoming, edge_state):
        """入线全部确定、且至少有一条被激活的节点可以执行。"""
        if node_id == start_id:
            return True
        states = [edge_state[index] for index in incoming[node_id]]
        return bool(states) and all(state is not None for state in states) and any(states)

    @staticmethod
    def _serialize_node_outputs(node, result):
        """Keep one public OCR value while retaining aliases for internal bindings."""
        serialized = json_safe(result)
        if node.get("type") != "ocr" or not isinstance(serialized, dict):
            return serialized

        canonical = serialized.get("value")
        duplicate_keys = {"structured", "output", "text"}
        for spec in node.get("config", {}).get("output_params", []):
            if not isinstance(spec, dict):
                continue
            name = str(spec.get("name", "")).strip()
            if name != "value" and name in serialized and serialized[name] == canonical:
                duplicate_keys.add(name)
        for name in duplicate_keys:
            serialized.pop(name, None)
        return serialized

    @staticmethod
    def _settle_skips(incoming, outgoing, edge_state, done, skipped):
        """入线全部确定、却没有一条被激活的节点不会执行，它的出线也一并作废，直到没有新的可跳过节点。"""
        changed = True
        while changed:
            changed = False
            for node_id in incoming:
                if node_id in done or node_id in skipped:
                    continue
                states = [edge_state[index] for index in incoming[node_id]]
                if not states or any(state is None for state in states) or any(states):
                    continue
                skipped.add(node_id)
                changed = True
                for index in outgoing[node_id]:
                    edge_state[index] = False

    @staticmethod
    def _next_edges(node, result, edges):
        """本次要走的出线索引：普通节点扇出到所有下游，条件 / 分支按路由匹配，匹配不到时走没写路由的默认线。"""
        out_indexes = [index for index, edge in enumerate(edges) if edge["source"] == node["id"]]
        if node["type"] not in {"condition", "branch"}:
            return out_indexes
        if node["type"] == "condition":
            route = "true" if result.get("value") else "false"
            matched = [index for index in out_indexes if str(edges[index].get("when", "")).lower() == route]
        else:
            route = str(result.get("route", ""))
            matched = [index for index in out_indexes if str(edges[index].get("when", "")) == route]
        return matched or [index for index in out_indexes if not edges[index].get("when")]

    @staticmethod
    def _resolve_inputs(node, context):
        values = {}
        for spec in node.get("config", {}).get("inputs", []):
            value = spec.get("value") if spec.get("mode", "reference") == "constant" else render_value(spec.get("source", ""), context)
            values[spec["name"]] = check_value_type(value, spec.get("type", "Any"), f"输入参数 {spec['name']}")
        return values

    async def _execute_node(self, node, context, request_auth=None):
        request_auth = request_auth if node["type"] == "http" else None
        context["params"] = self._resolve_inputs(node, context)
        if node["type"] == "database":
            context = {**context, "database_validate_result": lambda result: self._map_node_outputs(node, result)}
            return await self._execute_node_body(node, context)
        if request_auth:
            result = await self._execute_node_body(node, context, request_auth)
        else:
            result = await self._execute_node_body(node, context)
        self._map_node_outputs(node, result)
        return result

    @staticmethod
    def _map_node_outputs(node, result):
        if node["type"] not in {"start", "end"}:
            if "value" in result:
                result.setdefault("output", result["value"])
            mapped = {}
            for spec in node.get("config", {}).get("output_params", []):
                value = render_value(spec.get("source", "{{ result.value }}"), {"result": result})
                mapped[spec["name"]] = check_value_type(value, spec.get("type", "Any"), f"输出参数 {spec['name']}")
            result.update(mapped)

    async def _execute_node_body(self, node, context, request_auth=None):
        node_type, cfg = node["type"], node["config"]
        if node_type == "start":
            input_data = validate_inputs(cfg.get("input_params", []), context["input"])
            files = input_data.get("files", [])
            files = files if isinstance(files, list) else [files] if isinstance(files, dict) else []
            input_data.setdefault("rawQuery", input_data.get("question", input_data.get("content", input_data.get("input", ""))))
            input_data.setdefault("chatHistory", [])
            input_data.setdefault(
                "fileUrls",
                [item.get("download_url", "") for item in files if isinstance(item, dict)],
            )
            input_data.setdefault("fileNames", [item.get("filename", "") for item in files if isinstance(item, dict)])
            input_data.setdefault("end_user_id", "")
            input_data.setdefault("conversation_id", "")
            input_data.setdefault("request_id", "")
            input_data.setdefault("fields", [])
            context["input"] = input_data
            public_input = {key: value for key, value in input_data.items() if not key.startswith("_")}
            return {**public_input, "value": public_input, "inputs": public_input}
        if node_type == "end":
            output_values = {}
            for spec in cfg.get("output_params") or cfg.get("outputs") or []:
                if not isinstance(spec, dict):
                    continue
                name = str(spec.get("name", "")).strip()
                if not name:
                    continue
                source = spec.get("source", "")
                value = spec.get("value") if spec.get("mode") == "constant" else render_value(source, context) if source else ""
                output_values[name] = check_value_type(value, spec.get("type", "Any"), f"输出参数 {name}")
            if "output" in cfg:
                selected = render_value(cfg["output"], context)
            elif cfg.get("response_mode") == "object":
                selected = output_values
            elif cfg.get("response_mode") == "template":
                template_context = {**context, **output_values, "outputs": output_values, "params": {**(context.get("params") or {}), **output_values}}
                template_context.setdefault("output", next(iter(output_values.values()), ""))
                selected = render_value(str(cfg.get("template") or "{{ output }}"), template_context)
                if not isinstance(selected, str):
                    selected = _json_text(selected)
            elif output_values:
                selected = next(iter(output_values.values()))
            else:
                selected = next((value for key, value in reversed(list(context["nodes"].items())) if key != node["id"]), context["input"])
            return {**output_values, "value": selected, "outputs": output_values}
        if node_type == "llm":
            prompt = render_value(cfg.get("prompt", "{{ input }}"), context)
            messages = []
            if cfg.get("system_prompt"):
                messages.append({"role": "system", "content": str(render_value(cfg["system_prompt"], context))})
            messages.append({"role": "user", "content": str(prompt)})
            json_mode = str(cfg.get("output_format", "text")).lower() == "json"
            if json_mode:
                instruction = "输出格式要求：只输出一个合法的 JSON 值，不要 Markdown 代码围栏、解释或其他文本。使用紧凑 JSON，不添加排版换行或缩进；保留要求的全部字段和信息。"
                if messages[0]["role"] == "system":
                    messages[0]["content"] = f"{messages[0]['content']}\n\n{instruction}"
                else:
                    messages.insert(0, {"role": "system", "content": instruction})
            model_id = cfg.get('model_config_id')
            llm_client = await run_sync_complete(get_llm_client, model_id) if model_id else await run_sync_complete(get_llm_client)
            metrics = context.setdefault("metrics", {})
            metrics.update(retry_count=0, attempts=[])
            if connection := getattr(llm_client, 'connection', None):
                metrics.update(model_config_id=connection.id, model_config_version=connection.version)
            result = await llm_client.achat(
                messages=messages, stream=False, use_cache=bool(cfg.get("use_cache", False)),
                temperature=cfg.get("temperature"), top_p=cfg.get("top_p"),
            )
            metrics["attempts"].append(result.get("timings") or {})
            if not result.get("success"):
                raise WorkflowExecutionError(result.get("error") or "大模型调用失败")
            data = result.get("data") or {}
            choices = data.get("choices") or []
            content = (choices[0].get("message") or {}).get("content", "") if choices else ""
            output = {"content": content, "value": content}
            if json_mode:
                def parse_json_content(value):
                    raw = str(value).strip()
                    parse_started = time.perf_counter()
                    try:
                        return json.loads(raw)
                    except json.JSONDecodeError:
                        sanitized = JsonFormatValidator.sanitize_json_string(raw)
                        return json.loads(sanitized)
                    finally:
                        metrics["json_parse_ms"] = round(metrics.get("json_parse_ms", 0.0) + (time.perf_counter() - parse_started) * 1000, 2)

                try:
                    output["value"] = parse_json_content(content)
                except (TypeError, ValueError):
                    metrics["retry_count"] = 1
                    retry_messages = [
                        *messages,
                        {"role": "assistant", "content": str(content)},
                        {"role": "user", "content": "上一次回复不是合法 JSON。请保留原有信息，将它改写为一个合法 JSON 值，只返回 JSON，不要添加解释或 Markdown。"},
                    ]
                    retry = await llm_client.achat(
                        messages=retry_messages, stream=False, use_cache=bool(cfg.get("use_cache", False)),
                        temperature=cfg.get("temperature"), top_p=cfg.get("top_p"),
                    )
                    metrics["attempts"].append(retry.get("timings") or {})
                    if not retry.get("success"):
                        raise WorkflowExecutionError("大模型返回内容不是合法 JSON，自动重试失败")
                    retry_data = retry.get("data") or {}
                    retry_choices = retry_data.get("choices") or []
                    content = (retry_choices[0].get("message") or {}).get("content", "") if retry_choices else ""
                    try:
                        output["value"] = parse_json_content(content)
                    except (TypeError, ValueError) as exc:
                        raise WorkflowExecutionError("大模型返回内容不是合法 JSON，自动重试后仍未通过校验") from exc
                output["content"] = json.dumps(output["value"], ensure_ascii=False, separators=(",", ":"))
            logger.info("Workflow LLM performance run=%s node=%s metrics=%s", context.get("run", {}).get("id"), node["id"], metrics)
            return output
        if node_type == "parse_file":
            return await self._parse_file(cfg, context)
        if node_type == "ocr":
            return await self._ocr(cfg, context)
        if node_type == "python":
            cancelled = context.get("workflow_cancelled")
            task = asyncio.create_task(asyncio.to_thread(
                lambda: self._run_python(str(cfg.get("code", "")), context, getattr(self, "file_storage", None),
                                         context.get("runtime_files"), cancelled),
            ))
            try:
                return await asyncio.shield(task)
            except asyncio.CancelledError:
                if cancelled:
                    cancelled.set()
                try:
                    await await_complete(task)
                except Exception:
                    pass
                raise
        if node_type == "database":
            cancelled = threading.Event()
            task = asyncio.create_task(asyncio.to_thread(self._run_database, cfg, {**context, "database_cancelled": cancelled}))
            try:
                return await asyncio.shield(task)
            except asyncio.CancelledError:
                cancelled.set()
                # A cancelled to_thread call keeps running. Wait for its rollback before returning.
                try:
                    await await_complete(task)
                except Exception:
                    pass
                raise
        if node_type == "rag":
            question = str(render_value(cfg.get("query", "{{ input }}"), context))
            stats = {}
            run_id = context["run"]["id"]
            run = await run_sync_complete(self.get_run, run_id)
            username = run.get("created_by") if run else None
            if username in {"api", "scheduler", "workflow"}:
                username = None
            lookup = partial(
                chat_router.retrieve_authorized_documents, username, question,
                render_value(cfg.get("collections", ["default"]), context),
                int(cfg.get("top_k", 5)), stats, bool(cfg.get("rerank", True)), int(cfg.get("llm_top_n", 5)),
            )
            try:
                hits = await await_retrieval(RetrievalBudget(), run_in_threadpool, lookup)
            except TimeoutError:
                hits, stats = [], {"status": "failed", "scope_status": "timeout", "hits": 0}
            return {"hits": hits, "stats": stats, "value": hits}
        if node_type == "http":
            if request_auth:
                return await self._run_http(cfg, context, request_auth)
            return await self._run_http(cfg, context)
        if node_type == "document":
            return await run_sync_complete(self._generate_document, cfg, context)
        if node_type == "condition":
            return {"value": self._evaluate_condition(cfg, context)}
        if node_type == "branch":
            return {"route": str(render_value(cfg.get("route", "default"), context))}
        raise WorkflowExecutionError(f"不支持的节点类型：{node_type}")
