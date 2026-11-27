"""Implementations of workflow node types and execution helpers."""

import asyncio
import ipaddress
import io
import json
import logging
import os
import re
import uuid
from pathlib import Path
from urllib.parse import urlparse

import httpx

from client.llm_client import get_llm_client
from client.mysql_client import MySQLClient
from config import config
from models.document_import.service import parse_document
from models.files.storage import FileStorageError
from models.ocr import OCR_DOCUMENT_EXTENSIONS, OCR_IMAGE_EXTENSIONS, recognize_file
from models.chat import router as chat_router
from models.workflow.artifacts import chart_svg, safe_filename
from models.workflow.contracts import WorkflowExecutionError, validate_inputs
from models.workflow.values import json_safe, json_text, render_value
from utils.workflow_internal import WORKFLOW_INTERNAL_HEADER, workflow_api_permission, workflow_internal_token
from utils.async_boundary import run_sync_complete
from client.async_resources import async_http_client

_json_text = json_text
_safe_filename = safe_filename
_chart_svg = chart_svg
logger = logging.getLogger(__name__)


def _same_origin(url, origin):
    try:
        target = urlparse(str(url))
        trusted = urlparse(str(origin))
        target_port = target.port if target.port is not None else (443 if target.scheme == "https" else 80)
        trusted_port = trusted.port if trusted.port is not None else (443 if trusted.scheme == "https" else 80)
    except ValueError:
        return False
    return bool(
        target.scheme in {"http", "https"}
        and trusted.scheme in {"http", "https"}
        and target.scheme.lower() == trusted.scheme.lower()
        and target.hostname
        and trusted.hostname
        and target.hostname.lower() == trusted.hostname.lower()
        and target_port == trusted_port
    )


def _same_system_origin(url, origin):
    if _same_origin(url, origin):
        return True
    try:
        target = urlparse(str(url))
        port = target.port if target.port is not None else (443 if target.scheme == "https" else 80)
    except ValueError:
        return False
    if target.scheme not in {"http", "https"} or port != int(config.APP_PORT):
        return False
    target_host = (target.hostname or "").lower()
    app_host = str(config.APP_HOST).lower()
    if target_host == app_host:
        return True
    try:
        target_ip = ipaddress.ip_address(target_host)
    except ValueError:
        target_ip = None
    try:
        app_ip = ipaddress.ip_address(app_host)
    except ValueError:
        app_ip = None
    target_is_loopback = target_host == "localhost" or bool(target_ip and target_ip.is_loopback)
    app_is_loopback = app_host == "localhost" or bool(app_ip and app_ip.is_loopback)
    app_listens_on_all = app_host in {"0.0.0.0", "::"}
    return target_is_loopback and (app_is_loopback or app_listens_on_all)


_PYTHON_TAIL = (
    "def __jxai_entry():\n"
    "    found={name:item for name,item in globals().items() if inspect.isfunction(item) and item.__module__=='__main__' and item.__code__.co_name==name and not name.startswith('_')}\n"
    "    if 'main' in found:\n"
    "        return found['main']\n"
    "    if len(found)==1:\n"
    "        return next(iter(found.values()))\n"
    "    if len(found)>1:\n"
    "        raise NameError('代码里有多个函数，请把入口函数命名为 main')\n"
    "    return None\n"
    "def __jxai_call(entry):\n"
    "    parameters=inspect.signature(entry).parameters\n"
    "    if any(item.kind is inspect.Parameter.VAR_KEYWORD for item in parameters.values()):\n"
    "        return entry(**inputs)\n"
    "    named=[name for name,item in parameters.items() if item.kind in (inspect.Parameter.POSITIONAL_OR_KEYWORD,inspect.Parameter.KEYWORD_ONLY)]\n"
    "    missing=[name for name in named if parameters[name].default is inspect.Parameter.empty and name not in inputs]\n"
    "    if missing:\n"
    "        raise NameError('入口函数的参数缺少同名输入：'+', '.join(missing))\n"
    "    return entry(**{name:inputs[name] for name in named if name in inputs})\n"
    "_jxai_entry=__jxai_entry()\n"
    "if _jxai_entry is not None:\n"
    "    output=__jxai_call(_jxai_entry)\n"
)


class WorkflowNodeMixin:
    def _read_stored_file(self, file_id):
        stored = self.file_storage.get_file(file_id)
        data = self.file_storage.read_bytes(file_id)
        return stored, data

    def _read_document_file(self, file_id):
        stored, data = self._read_stored_file(file_id)
        reference = self.file_storage.file_ref(file_id) if stored and data is not None else None
        return stored, data, reference

    def _read_legacy_file(self, value):
        path = self._run_file_path(value)
        return path, path.read_bytes()

    async def _parse_file(self, cfg, context):
        file_info = render_value(cfg.get("file", "{{ input.files }}"), context)
        if isinstance(file_info, list):
            if not file_info:
                raise WorkflowExecutionError("解析文档节点没有收到文件")
            if len(file_info) > 20:
                raise WorkflowExecutionError("解析文档节点单次最多处理 20 个文件")
            parsed = [await self._parse_file({**cfg, "file": item}, context) for item in file_info]
            text = "\n\n".join(item["text"] for item in parsed)[:int(config.WORKFLOW_MAX_OUTPUT_CHARS)]
            return {"kind": "document", "text": text, "records": [record for item in parsed for record in item["records"]], "file": file_info[0], "files": file_info, "value": text}
        if not isinstance(file_info, dict):
            raise WorkflowExecutionError("解析文档节点需要 input.file 或 config.file.file_id")
        if file_info.get("file_id") and file_info["file_id"] in context.get("runtime_files", {}):
            data = context["runtime_files"][file_info["file_id"]]
            filename = file_info.get("filename") or "upload.bin"
        elif file_info.get("file_id"):
            try:
                stored, data, reference = await run_sync_complete(self._read_document_file, file_info["file_id"])
            except FileStorageError as exc:
                raise WorkflowExecutionError(str(exc)) from exc
            if not stored or data is None:
                raise WorkflowExecutionError("工作流文件不存在")
            filename = stored["original_name"]
            suffix = Path(filename).suffix.lower()
            file_info = reference or file_info
        elif file_info.get("path"):
            # 仅兼容旧定义中的只读路径；新工作流不会在项目目录创建该路径。
            path, data = await run_sync_complete(self._read_legacy_file, file_info["path"])
            filename = path.name
            suffix = path.suffix.lower()
        else:
            raise WorkflowExecutionError("解析文档节点需要 input.file 或 config.file.file_id")
        suffix = Path(filename).suffix.lower()
        if len(data) > int(config.WORKFLOW_MAX_FILE_BYTES):
            raise WorkflowExecutionError("工作流文件超过大小限制")
        if suffix in OCR_IMAGE_EXTENSIONS:
            raise WorkflowExecutionError("图片识别由工作流 OCR 节点提供，请使用 OCR 节点")
        records, file_type = await run_sync_complete(parse_document, filename, data, ocr_scanned_pdf=True)
        text = "\n\n".join(str(record.get("document", "")) for record in records)
        text = text[:int(config.WORKFLOW_MAX_OUTPUT_CHARS)]
        return {"kind": "document", "file_type": file_type, "filename": filename, "text": text, "records": records, "file": file_info, "files": [file_info], "value": text}

    async def _ocr(self, cfg, context, _source=None):
        mode = cfg.get("mode", "text") or "text"
        if not isinstance(mode, str) or mode.lower() != "text":
            raise WorkflowExecutionError("OCR 识别模式仅支持文字，表格 OCR 已退役")
        file_info = render_value(cfg.get("file", "{{ input.files }}"), context)
        if isinstance(file_info, list):
            if not file_info:
                raise WorkflowExecutionError("OCR 节点没有收到文件")
            if len(file_info) > 20:
                raise WorkflowExecutionError("OCR 节点单次最多识别 20 个文件")
            sources = await run_sync_complete(lambda: [self._load_ocr_file(item, context) for item in file_info])
            slots = asyncio.Semaphore(config.OCR_MAX_CONCURRENCY)
            async def recognize_one(item, source):
                async with slots:
                    return await self._ocr({**cfg, "file": item, "mode": "text"}, context, _source=source)
            tasks = [asyncio.create_task(recognize_one(item, source)) for item, source in zip(file_info, sources)]
            try:
                recognized = await asyncio.gather(*tasks)
            except asyncio.CancelledError:
                for task in tasks:
                    task.cancel()
                await asyncio.gather(*tasks, return_exceptions=True)
                raise
            except Exception:
                # Drain workers on failure before the run is finalized.
                await asyncio.gather(*tasks, return_exceptions=True)
                raise
            lines = [
                {"filename": item["filename"], **line}
                for item in recognized for line in item["lines"]
            ]
            text = "\n\n".join(item["text"] for item in recognized)
            return {
                "kind": "ocr", "text": text[:int(config.WORKFLOW_MAX_OUTPUT_CHARS)],
                "lines": lines, "count": len(lines), "file": file_info[0], "files": file_info,
                "value": text[:int(config.WORKFLOW_MAX_OUTPUT_CHARS)],
            }
        source = _source if _source is not None else await run_sync_complete(self._load_ocr_file, file_info, context)
        filename, data, file_info = source
        stats = {}
        context.setdefault("metrics", {}).setdefault("files", []).append(stats)
        result = await run_sync_complete(recognize_file, filename, data, stats=stats)
        text = result["text"][:int(config.WORKFLOW_MAX_OUTPUT_CHARS)]
        return {
            "kind": "ocr", "filename": filename, "text": text,
            "lines": result["lines"], "count": result["count"],
            "file": file_info, "files": [file_info], "value": text,
        }

    def _load_ocr_file(self, file_info, context):
        if not isinstance(file_info, dict):
            raise WorkflowExecutionError("OCR 节点需要图片或文档文件引用")
        if file_info.get("file_id") and file_info["file_id"] in context.get("runtime_files", {}):
            data = context["runtime_files"][file_info["file_id"]]
            filename = file_info.get("filename") or "upload.bin"
        elif file_info.get("file_id"):
            storage = getattr(self, "file_storage", None)
            if storage is None:
                raise WorkflowExecutionError("工作流文件存储不可用")
            try:
                stored = storage.get_file(file_info["file_id"])
                data = storage.read_bytes(file_info["file_id"])
            except FileStorageError as exc:
                raise WorkflowExecutionError(str(exc)) from exc
            if not stored or data is None:
                raise WorkflowExecutionError("工作流文件不存在")
            filename = stored["original_name"]
            file_info = storage.file_ref(file_info["file_id"]) or file_info
        elif file_info.get("path"):
            path = self._run_file_path(file_info["path"])
            data = path.read_bytes()
            filename = path.name
        else:
            raise WorkflowExecutionError("OCR 节点需要图片或文档文件引用")
        if len(data) > int(config.WORKFLOW_MAX_FILE_BYTES):
            raise WorkflowExecutionError("工作流文件超过大小限制")
        if Path(filename).suffix.lower() not in OCR_DOCUMENT_EXTENSIONS:
            raise WorkflowExecutionError("OCR 节点不支持此文件格式")
        return filename, data, file_info

    @staticmethod
    def _run_file_path(value):
        path = Path(str(value)).resolve()
        root = Path(config.WORKFLOW_RUN_DIR).resolve()
        if os.path.commonpath((str(root), str(path))) != str(root):
            raise WorkflowExecutionError("工作流只能读取本次运行目录中的文件")
        if not path.is_file():
            raise WorkflowExecutionError("工作流文件不存在")
        return path

    @staticmethod
    def _materialize_python_files(value, file_storage, files=None, used_names=None, runtime_files=None):
        files = files if files is not None else []
        used_names = used_names if used_names is not None else set()
        if isinstance(value, list):
            return [WorkflowNodeMixin._materialize_python_files(item, file_storage, files, used_names, runtime_files) for item in value]
        if not isinstance(value, dict):
            return value
        result = {key: WorkflowNodeMixin._materialize_python_files(item, file_storage, files, used_names, runtime_files) for key, item in value.items()}
        file_id = result.get("file_id")
        if file_id and runtime_files and file_id in runtime_files:
            filename = _safe_filename(result.get("filename", "input.bin"))
            stem, suffix = os.path.splitext(filename)
            candidate = filename
            index = 2
            while candidate in used_names:
                candidate = f"{stem}_{index}{suffix}"
                index += 1
            used_names.add(candidate)
            files.append({"name": candidate, "content": runtime_files[file_id], "media_type": result.get("media_type")})
            result["path"] = f"/sandbox/input/{candidate}"
            return result
        if file_id and file_storage:
            try:
                metadata = file_storage.get_file(file_id)
                data = file_storage.read_bytes(file_id)
            except FileStorageError as exc:
                raise WorkflowExecutionError(str(exc)) from exc
            if not metadata or data is None:
                raise WorkflowExecutionError("Python 节点引用的文件不存在")
            filename = _safe_filename(metadata.get("original_name", "input.bin"))
            stem, suffix = os.path.splitext(filename)
            candidate = filename
            index = 2
            while candidate in used_names:
                candidate = f"{stem}_{index}{suffix}"
                index += 1
            used_names.add(candidate)
            files.append({"name": candidate, "content": data, "media_type": metadata.get("mime_type")})
            result["path"] = f"/sandbox/input/{candidate}"
            result.setdefault("filename", metadata.get("original_name", candidate))
        return result

    @staticmethod
    def _strip_python_file_refs(value):
        if isinstance(value, list):
            return [WorkflowNodeMixin._strip_python_file_refs(item) for item in value]
        if not isinstance(value, dict):
            return value
        if value.get("file_id"):
            return None
        result = {}
        for key, item in value.items():
            if key in {"file", "files"}:
                items = item if isinstance(item, list) else [item]
                if any(isinstance(child, dict) and child.get("file_id") for child in items):
                    continue
            result[key] = WorkflowNodeMixin._strip_python_file_refs(item)
        return result

    @staticmethod
    def _run_python(code, context, file_storage=None, runtime_files=None, cancel_event=None):
        if not code.strip():
            raise WorkflowExecutionError("Python 节点代码不能为空")
        from common_tools.service import CommonToolsService

        safe_context = {key: value for key, value in context.items() if key not in {"runtime_files", "workflow_cancelled"}}
        runtime_context = json_safe(safe_context)
        for key in ("input", "nodes"):
            if key in runtime_context:
                runtime_context[key] = WorkflowNodeMixin._strip_python_file_refs(runtime_context[key])
        sandbox_code = "inputs=input_data.get('params', {})\n" + code + "\n" + _PYTHON_TAIL
        try:
            sandbox = CommonToolsService(
                mysql_client=object(), file_storage_service=file_storage or object(),
            )
            sandbox_result = sandbox.run_python(
                sandbox_code, input_data=runtime_context,
                created_by="workflow", persist_outputs=False,
                timeout=config.WORKFLOW_PYTHON_TIMEOUT,
                validation_code=code,
                cancel_event=cancel_event,
            )
        except Exception as exc:
            raise WorkflowExecutionError(f"Python 节点失败：{exc}") from exc
        if sandbox_result.get("output") is None:
            return {"value": None, "stdout": sandbox_result.get("stdout", "")[-int(config.WORKFLOW_MAX_OUTPUT_CHARS):]}
        returned = sandbox_result.get("output")
        stdout = sandbox_result.get("stdout", "").rstrip()
        # 函数返回 dict 时：value 取其中的 output（没有就整体返回），其余键名同时作为节点输出字段。
        result = {"value": returned.get("output", returned) if isinstance(returned, dict) else returned, "stdout": stdout}
        if isinstance(returned, dict):
            for key, item in returned.items():
                if isinstance(key, str) and key.isidentifier() and key not in result:
                    result[key] = item
        return result

    def _run_database(self, cfg, context):
        from models.workflow.database import prepare_database

        params = render_value(cfg.get("params", []), context)
        max_rows = max(1, int(config.WORKFLOW_MAX_DB_ROWS))
        database, operation, statements = prepare_database(cfg, params, max_rows)
        if database != 'mysql' or operation == 'procedure':
            raise WorkflowExecutionError('数据库节点仅支持已授权的 MySQL 表读写')
        from models.manager.connections import resolve_data_source
        from models.manager.users import ManagerUserService
        from models.storage.business_sql import validate_generated_sql
        from utils.manager_auth import manager_user_has_permission

        username = (context.get('run') or {}).get('created_by')
        user = ManagerUserService().get_user(username) if username else None
        if not manager_user_has_permission(user, 'workflow'):
            raise WorkflowExecutionError('执行用户无权使用工作流数据库节点')
        try:
            purpose = 'workflow-read' if operation == 'query' else 'workflow-write'
            source = resolve_data_source(cfg.get('data_source_id'), user=user, purpose=purpose)
            for statement, _ in statements:
                validate_generated_sql(statement, source)
            with MySQLClient.for_source(source) as client:
                return client.execute_operations(operation, statements, max_rows, context.get("database_cancelled"), context.get("database_validate_result"))
        except Exception as exc:
            raise WorkflowExecutionError(f"数据库操作失败：{exc}") from exc

    async def _run_http(self, cfg, context, request_auth=None):
        url = str(render_value(cfg.get("url", ""), context)).strip()
        parsed = urlparse(url)
        if parsed.scheme not in {"http", "https"} or not parsed.hostname:
            raise WorkflowExecutionError("HTTP 节点 URL 必须是 http/https 地址")
        method = str(cfg.get("method", "GET")).upper()
        if method not in {"GET", "POST", "PUT", "PATCH"}:
            raise WorkflowExecutionError("HTTP 节点只支持 GET/POST/PUT/PATCH")
        headers = render_value(cfg.get("headers", {}), context)
        body_type = str(cfg.get("body_type", "json")).lower()
        if body_type not in {"json", "multipart"}:
            raise WorkflowExecutionError("HTTP 节点请求体类型仅支持 JSON 或 multipart/form-data")
        request_origin = request_auth.get("origin", "") if isinstance(request_auth, dict) else ""
        internal_workflow_api = (
            workflow_api_permission(parsed.path)
            and _same_system_origin(url, request_origin)
        )
        if internal_workflow_api:
            headers = dict(headers) if isinstance(headers, dict) else {}
            headers = {
                key: value for key, value in headers.items()
                if str(key).lower() not in {
                    "cookie", "authorization",
                    "x-manager-crypto", "x-request-encrypted",
                    WORKFLOW_INTERNAL_HEADER.decode("ascii"),
                }
            }
            try:
                headers[WORKFLOW_INTERNAL_HEADER.decode('ascii')] = workflow_internal_token(
                    context.get('run', {}).get('created_by'), parsed.path, method,
                )
            except ValueError as exc:
                raise WorkflowExecutionError(str(exc)) from None
        async with async_http_client('workflow', timeout=max(1, int(config.WORKFLOW_NODE_TIMEOUT))) as client:
            body = render_value(cfg.get("body", cfg.get("json")), context)
            if body_type == "multipart":
                if method == "GET":
                    raise WorkflowExecutionError("GET 请求不支持 multipart/form-data")
                if isinstance(body, str):
                    try:
                        body = json.loads(body)
                    except json.JSONDecodeError as exc:
                        raise WorkflowExecutionError("multipart 请求体必须是合法 JSON 对象") from exc
                if not isinstance(body, dict):
                    raise WorkflowExecutionError("multipart 请求体必须是对象，包含 fields 和 files")
                unexpected_keys = set(body) - {"fields", "files"}
                if unexpected_keys:
                    raise WorkflowExecutionError(
                        "multipart 请求体格式错误：顶层仅支持 fields 和 files；"
                        "文件字段请放在 files 对象中，例如 files.file"
                    )
                form_fields = body.get("fields", {})
                file_fields = body.get("files", {})
                if not isinstance(form_fields, dict) or not isinstance(file_fields, dict):
                    raise WorkflowExecutionError("multipart 的 fields 和 files 必须是对象")
                data = {}
                for name, value in form_fields.items():
                    if not isinstance(name, str) or not name:
                        raise WorkflowExecutionError("multipart 表单字段名不能为空")
                    if isinstance(value, str):
                        data[name] = value
                    elif isinstance(value, (dict, list, bool)) or value is None:
                        data[name] = json_text(value)
                    else:
                        data[name] = str(value)
                files = [(name, (None, value)) for name, value in data.items()]
                total_size = 0
                for name, refs in file_fields.items():
                    if not isinstance(name, str) or not name:
                        raise WorkflowExecutionError("multipart 文件字段名不能为空")
                    refs = refs if isinstance(refs, list) else [refs]
                    for file_info in refs:
                        if (
                            not isinstance(file_info, dict)
                            or not isinstance(file_info.get("file_id"), str)
                            or not file_info["file_id"]
                        ):
                            raise WorkflowExecutionError(f"multipart 文件字段 {name} 必须引用工作流文件")
                        file_id = file_info["file_id"]
                        if file_id in context.get("runtime_files", {}):
                            content = context["runtime_files"][file_id]
                            filename = file_info.get("filename") or "upload.bin"
                            media_type = file_info.get("media_type") or "application/octet-stream"
                        else:
                            storage = getattr(self, "file_storage", None)
                            if storage is None:
                                raise WorkflowExecutionError("工作流文件存储不可用")
                            try:
                                stored, content = await run_sync_complete(self._read_stored_file, file_id)
                            except FileStorageError as exc:
                                raise WorkflowExecutionError(str(exc)) from exc
                            if not stored or content is None:
                                raise WorkflowExecutionError("工作流文件不存在")
                            filename = stored.get("original_name") or "upload.bin"
                            media_type = stored.get("media_type") or "application/octet-stream"
                        total_size += len(content)
                        if total_size > int(config.WORKFLOW_MAX_FILE_BYTES):
                            raise WorkflowExecutionError("multipart 文件总大小超过工作流文件限制")
                        files.append((name, (filename, content, media_type)))
                if isinstance(headers, dict):
                    headers = {
                        key: value for key, value in headers.items()
                        if str(key).lower() not in {"content-type", "x-request-encrypted"}
                    }
                payload = {"files": files}
            else:
                payload = {"json": body} if not isinstance(body, str) else {"content": body}
                if internal_workflow_api:
                    headers = {
                        key: value for key, value in headers.items()
                        if str(key).lower() != "content-type"
                    }
                    headers["Content-Type"] = "application/json"
            response = await client.request(
                method, url, params=render_value(cfg.get("query_params", cfg.get("params", {})), context),
                headers=headers, timeout=max(1, int(config.WORKFLOW_NODE_TIMEOUT)), **payload,
            )
        try:
            body = response.json()
        except ValueError:
            body = response.text[:int(config.WORKFLOW_MAX_OUTPUT_CHARS)]
        if response.status_code >= 400:
            raise WorkflowExecutionError(f"HTTP 节点返回 {response.status_code}: {body}")
        return {"status_code": response.status_code, "headers": dict(response.headers), "body": body, "value": body}

    def _generate_document(self, cfg, context):
        fmt = str(cfg.get("format", "markdown")).lower()
        content = json_safe(render_value(cfg.get("content", "{{ input }}"), context))
        basename = _safe_filename(render_value(cfg.get("filename", "workflow-output"), context))
        if fmt in {"markdown", "md"}:
            fmt, filename, media_type = "markdown", _safe_filename(basename, ".md"), "text/markdown"
            content = str(content) if isinstance(content, str) else _json_text(content)
        elif fmt in {"word", "docx"}:
            fmt, filename = "word", _safe_filename(basename, ".docx")
            media_type = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
        elif fmt in {"excel", "xlsx"}:
            fmt, filename = "excel", _safe_filename(basename, ".xlsx")
            media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
        elif fmt in {"image", "svg"}:
            fmt, filename, media_type = "image", _safe_filename(basename, ".svg"), "image/svg+xml"
            content = json_safe(render_value(cfg.get("chart", {}), context))
        else:
            raise WorkflowExecutionError("文档节点 format 仅支持 markdown、word、excel、image")
        run_id = str(context.get("run", {}).get("id") or "")
        if not re.fullmatch(r"[a-f0-9]{32}", run_id):
            raise WorkflowExecutionError("工作流运行 ID 无效，无法生成下载地址")
        artifact_id = uuid.uuid4().hex
        workflow_id = context.get("run", {}).get("workflow_id")
        generated = {
            "kind": "generated_file", "artifact_id": artifact_id, "format": fmt,
            "content": content, "filename": filename, "media_type": media_type,
            "download_url": f"/myai/apijson/workflows/{workflow_id}/runs/{run_id}/files/{artifact_id}",
        }
        return {**generated, "value": dict(generated)}

    @staticmethod
    def render_document_artifact(artifact):
        content = artifact.get("content")
        fmt = artifact.get("format")
        if fmt == "markdown":
            payload = (content if isinstance(content, str) else _json_text(content)).encode("utf-8")
        elif fmt == "word":
            from docx import Document
            document = Document()
            document.add_paragraph(str(content) if isinstance(content, str) else _json_text(content))
            stream = io.BytesIO()
            document.save(stream)
            payload = stream.getvalue()
        elif fmt == "excel":
            from openpyxl import Workbook
            workbook = Workbook()
            sheet = workbook.active
            rows = content if isinstance(content, list) else [content]
            if rows and all(isinstance(row, dict) for row in rows):
                headers = list(dict.fromkeys(key for row in rows for key in row))
                sheet.append(headers)
                for row in rows:
                    sheet.append([_json_text(row.get(key)) if isinstance(row.get(key), (dict, list)) else row.get(key) for key in headers])
            else:
                sheet.append([str(content) if not isinstance(content, (list, tuple)) else _json_text(content)])
            for row in sheet:
                for cell in row:
                    if cell.data_type == 'f':
                        cell.data_type = 's'
            stream = io.BytesIO()
            workbook.save(stream)
            workbook.close()
            payload = stream.getvalue()
        elif fmt == "image":
            payload = _chart_svg(content or {}).encode("utf-8")
        else:
            raise WorkflowExecutionError("工作流生成文件格式无效")
        if len(payload) > int(config.WORKFLOW_MAX_FILE_BYTES):
            raise WorkflowExecutionError("工作流生成文件超过大小限制")
        return payload

    @staticmethod
    def _evaluate_condition(cfg, context):
        left = render_value(cfg.get("left", "{{ input }}"), context)
        operator = str(cfg.get("operator", "truthy")).lower()
        right = render_value(cfg.get("right"), context)
        if operator == "truthy":
            return bool(left)
        if operator in {"equals", "=="}:
            return left == right
        if operator in {"not_equals", "!="}:
            return left != right
        if operator == "contains":
            return right in left
        try:
            if operator in {"gt", ">"}:
                return left > right
            if operator in {"gte", ">="}:
                return left >= right
            if operator in {"lt", "<"}:
                return left < right
            if operator in {"lte", "<="}:
                return left <= right
        except TypeError as exc:
            raise WorkflowExecutionError("条件节点左右值不可比较") from exc
        raise WorkflowExecutionError(f"不支持的条件运算符：{operator}")
