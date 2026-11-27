"""Workflow editor APIs and the published workflow API."""

import json
import logging
import os
import base64
import shutil
from pathlib import Path
from urllib.parse import quote

from fastapi import APIRouter, Body, Request
from fastapi.responses import FileResponse, JSONResponse, Response
from starlette.datastructures import UploadFile

from client.async_resources import current_resources
from client.orm_client import ORMClient
from config import config
from models.storage.async_operation import run_orm_operation
from models.storage.database import get_async_database
from models.workflow.service import (
    WorkflowExecutionError,
    WorkflowCapacityError,
    WorkflowService,
    WorkflowValidationError,
    NODE_OUTPUTS,
)
from models.files.storage import FileStorageError
from utils.async_boundary import call_service
from utils.manager_auth import approved_manager_user, aapproved_manager_user

logger = logging.getLogger(__name__)
workflow_router = APIRouter()
workflow_manager_router = APIRouter(prefix="/myai/apijson/manager/workflows")


def _service():
    return WorkflowService()


def _json_error(message, status_code=400):
    return JSONResponse({"success": False, "error": message}, status_code=status_code)


def _find_generated_file(value):
    if isinstance(value, dict):
        if value.get("kind") == "generated_file":
            return value
        for item in value.values():
            artifact = _find_generated_file(item)
            if artifact:
                return artifact
    elif isinstance(value, list):
        for item in value:
            artifact = _find_generated_file(item)
            if artifact:
                return artifact
    return None


def _workflow_api_output(value):
    if not isinstance(value, str):
        return value
    try:
        parsed = json.loads(value)
        if isinstance(parsed, (dict, list)):
            return parsed
    except json.JSONDecodeError:
        pass
    lines = value.strip().splitlines()
    if len(lines) < 3 or lines[0].strip().lower() != "```json" or lines[-1].strip() != "```":
        return value
    try:
        return json.loads("\n".join(lines[1:-1]))
    except json.JSONDecodeError:
        return value


def _current_user(request):
    return approved_manager_user(request)


def _workflow_request_auth(request):
    server = request.scope.get("server")
    if not server:
        return {}
    host, port = server
    host = f"[{host}]" if ":" in host and not host.startswith("[") else host
    scheme = request.scope.get("scheme", "http")
    port = port or (443 if scheme == "https" else 80)
    default_port = 443 if scheme == "https" else 80
    suffix = f":{port}" if port != default_port else ""
    return {"origin": f"{scheme}://{host}{suffix}"}


async def _workflow_user(request):
    if current_resources() is not None:
        return await aapproved_manager_user(request)
    return await call_service(_current_user, request)


async def workflow_metadata(method, *args, **kwargs):
    if current_resources() is None:
        return await call_service(lambda: getattr(_service(), method)(*args, **kwargs))
    return await run_orm_operation(get_async_database(), lambda storage:
        getattr(WorkflowService(ORMClient(storage)), method)(*args, **kwargs))


async def _workflow_definition(workflow_id):
    try:
        return await workflow_metadata("get_workflow", workflow_id)
    except (TypeError, ValueError):
        return None


async def _manager_workflow(request, workflow_id, require_owner=True):
    user = await _workflow_user(request)
    if not user:
        return None, None, _json_error("未登录", 401)
    workflow = await _workflow_definition(workflow_id)
    if not workflow:
        return None, user, _json_error("工作流不存在", 404)
    if require_owner and not WorkflowService.can_edit(workflow, user):
        return None, user, _json_error("无权操作其他用户创建的工作流", 403)
    return workflow, user, None


async def _input_and_uploads(request):
    content_type = request.headers.get("content-type", "").lower()
    if content_type.startswith("multipart/form-data"):
        async with request.form() as form:
            raw_input = form.get("input") or form.get("variables") or "{}"
            if isinstance(raw_input, str):
                try:
                    payload = json.loads(raw_input)
                except json.JSONDecodeError as exc:
                    raise WorkflowValidationError("multipart 的 input 必须是合法 JSON") from exc
            else:
                payload = raw_input
            uploads = []
            for field_name, item in form.multi_items():
                if not isinstance(item, UploadFile):
                    continue
                data = await item.read(int(config.WORKFLOW_MAX_FILE_BYTES) + 1)
                if len(data) > int(config.WORKFLOW_MAX_FILE_BYTES):
                    raise WorkflowValidationError(f"文件超过大小限制：{item.filename}")
                uploads.append((item.filename or "upload.bin", data, item.content_type, field_name))
            return payload, uploads
    try:
        body = await request.json()
    except json.JSONDecodeError as exc:
        raise WorkflowValidationError("请求体必须是 JSON 或 multipart/form-data") from exc
    if isinstance(body, dict) and isinstance(body.get("input"), dict):
        return body["input"], []
    return body, []


@workflow_manager_router.post("/query")
async def list_workflows(request: Request, payload: dict = Body(default={})):
    user = await _workflow_user(request)
    if not user:
        return _json_error("未登录", 401)
    return {"success": True, "workflows": await workflow_metadata("list_workflows", None, True)}


@workflow_manager_router.post("/published")
async def list_published_workflows(request: Request, payload: dict = Body(default={})):
    user = await _workflow_user(request)
    if not user:
        return _json_error("未登录", 401)
    workflows = await workflow_metadata("list_workflows", None, True)
    apis = []
    for item in workflows:
        if not item.get("api_enabled"):
            continue
        workflow = await _workflow_definition(item["id"])
        if not workflow:
            continue
        start = next((node for node in workflow.get("definition", {}).get("nodes", []) if node.get("type") == "start"), {})
        inputs = start.get("config", {}).get("input_params", [])
        apis.append({
            "id": item["id"], "name": item.get("api_name") or item.get("name"),
            "description": item.get("api_description", item.get("description", "")),
            "url": f"/myai/apijson/workflows/{item['id']}/run", "method": item.get("api_method") or "POST",
            "input_params": inputs if isinstance(inputs, list) else [],
        })
    return {"success": True, "apis": apis}


@workflow_manager_router.post("/node-types")
async def workflow_node_types(request: Request, payload: dict = Body(default={})):
    if not await _workflow_user(request):
        return _json_error("未登录", 401)
    return {"success": True, "outputs": {key: [{"name": name, "type": kind} for name, kind in fields] for key, fields in NODE_OUTPUTS.items()}}


@workflow_manager_router.post("")
async def create_workflow(request: Request):
    user = await _workflow_user(request)
    if not user:
        return _json_error("未登录", 401)
    try:
        body = await request.json()
        workflow = await workflow_metadata(
            "create_workflow",
            body.get("name"), body.get("description", ""), body.get("definition", {}), user.get("username")
        )
        return {"success": True, "workflow": workflow}
    except WorkflowValidationError as exc:
        return _json_error(str(exc))
    except Exception:
        logger.exception("创建工作流失败")
        return _json_error("创建工作流失败", 500)


@workflow_manager_router.post("/{workflow_id}")
async def get_workflow(request: Request, workflow_id: int, payload: dict = Body(default={})):
    workflow, _, error = await call_service(_manager_workflow, request, workflow_id, require_owner=False)
    if error:
        return error
    return {"success": True, "workflow": workflow}


@workflow_manager_router.put("/{workflow_id}")
async def update_workflow(request: Request, workflow_id: int):
    old, _, error = await call_service(_manager_workflow, request, workflow_id)
    if error:
        return error
    try:
        body = await request.json()
        workflow = await workflow_metadata(
            "update_workflow",
            workflow_id, body.get("name"), body.get("description", ""), body.get("definition", {})
        )
        return {"success": True, "workflow": workflow}
    except WorkflowValidationError as exc:
        return _json_error(str(exc))
    except Exception:
        logger.exception("保存工作流失败: %s", old.get("id"))
        return _json_error("保存工作流失败", 500)


@workflow_manager_router.delete("/{workflow_id}")
async def delete_workflow(request: Request, workflow_id: int):
    _, _, error = await call_service(_manager_workflow, request, workflow_id)
    if error:
        return error
    if not await call_service(lambda: _service().delete_workflow(workflow_id)):
        return _json_error("删除工作流失败", 500)
    return {"success": True}


@workflow_manager_router.post("/{workflow_id}/runs")
async def workflow_runs(request: Request, workflow_id: int, payload: dict = Body(default={})):
    _, _, error = await call_service(_manager_workflow, request, workflow_id)
    if error:
        return error
    return {"success": True, "runs": await workflow_metadata("list_runs", workflow_id)}


@workflow_manager_router.post("/{workflow_id}/run")
async def debug_workflow(request: Request, workflow_id: int):
    workflow, user, error = await call_service(_manager_workflow, request, workflow_id, False)
    if error:
        return error
    try:
        payload, uploads = await _input_and_uploads(request)
        request_auth = _workflow_request_auth(request)
        run_options = {"request_auth": request_auth} if request_auth else {}
        run_id = await call_service(
            (await call_service(_service)).create_run, workflow, payload, user.get("username"), uploads, **run_options,
        )
        return JSONResponse({
            "success": True, "run_id": run_id, "status": "queued",
            "status_url": f"/myai/apijson/manager/workflows/{workflow_id}/runs/{run_id}",
        }, status_code=202)
    except WorkflowCapacityError as exc:
        return _json_error(str(exc), 429)
    except (WorkflowValidationError, WorkflowExecutionError) as exc:
        return _json_error(str(exc))
    except Exception:
        logger.exception("试运行工作流失败")
        return _json_error("试运行工作流失败", 500)


@workflow_manager_router.post("/{workflow_id}/runs/{run_id}")
async def debug_workflow_run(request: Request, workflow_id: int, run_id: str, payload: dict = Body(default={})):
    workflow, user, error = await call_service(_manager_workflow, request, workflow_id, require_owner=False)
    if error:
        return error
    run = await workflow_metadata("get_run", run_id)
    if not run or int(run.get("workflow_id")) != int(workflow_id):
        return _json_error("工作流运行记录不存在", 404)
    if not WorkflowService.can_edit(workflow, user) and run.get("created_by") != user.get("username"):
        return _json_error("无权查看其他用户的工作流运行记录", 403)
    return {"success": True, "run": run}


@workflow_manager_router.post("/{workflow_id}/runs/{run_id}/cancel")
async def cancel_debug_workflow_run(request: Request, workflow_id: int, run_id: str, payload: dict = Body(default={})):
    workflow, user, error = await call_service(_manager_workflow, request, workflow_id, require_owner=False)
    if error:
        return error
    run = await workflow_metadata("get_run", run_id)
    if not run or int(run.get("workflow_id")) != int(workflow_id):
        return _json_error("工作流运行记录不存在", 404)
    if not WorkflowService.can_edit(workflow, user) and run.get("created_by") != user.get("username"):
        return _json_error("无权停止其他用户的工作流运行", 403)
    return {"success": True, "run": await call_service(lambda: _service().request_run_cancellation(workflow_id, run_id))}


@workflow_manager_router.post("/{workflow_id}/publish")
async def publish_workflow(request: Request, workflow_id: int):
    _, _, error = await call_service(_manager_workflow, request, workflow_id)
    if error:
        return error
    try:
        try:
            body = await request.json()
        except json.JSONDecodeError:
            body = {}
        await workflow_metadata(
            "publish_workflow",
            workflow_id,
            body.get("api_name"),
            body.get("api_method"),
            body.get("api_description"),
        )
        return {"success": True, "message": "已发布；调用需要 MyAIAgent 会话或已授权的内部任务身份"}
    except WorkflowValidationError as exc:
        return _json_error(str(exc))
    except Exception:
        logger.exception("发布工作流 API 失败")
        return _json_error("发布工作流 API 失败", 500)


@workflow_manager_router.delete("/{workflow_id}/publish")
async def unpublish_workflow(request: Request, workflow_id: int):
    _, _, error = await call_service(_manager_workflow, request, workflow_id)
    if error:
        return error
    try:
        await workflow_metadata("unpublish_workflow", workflow_id)
        return {"success": True}
    except Exception:
        logger.exception("撤销工作流 API 发布失败")
        return _json_error("撤销工作流 API 发布失败", 500)


@workflow_router.get("/myai/apijson/workflows/{workflow_id}/run")
async def run_workflow_get(request: Request, workflow_id: int):
    return await _run_workflow(request, workflow_id)


@workflow_router.post("/myai/apijson/workflows/{workflow_id}/run")
async def run_workflow_post(request: Request, workflow_id: int):
    return await _run_workflow(request, workflow_id)


async def _run_workflow(request: Request, workflow_id: int):
    service = await call_service(_service)
    workflow = await _workflow_definition(workflow_id)
    if not workflow:
        return _json_error("工作流不存在", 404)
    user = await _workflow_user(request)
    if not (WorkflowService.can_edit(workflow, user) or workflow.get("api_enabled")):
        return _json_error("工作流未发布", 403)
    expected_method = str(workflow.get("api_method") or "POST").upper() if workflow.get("api_enabled") else "POST"
    if request.method != expected_method:
        return _json_error(f"此接口请求方式为 {expected_method}", 405)
    try:
        if request.method == "GET":
            start = next(node for node in workflow.get("definition", {}).get("nodes", []) if node.get("type") == "start")
            input_specs = start.get("config", {}).get("input_params", [])
            input_types = {spec.get("name"): spec.get("type", "String") for spec in input_specs}
            payload = {}
            for key, raw in request.query_params.multi_items():
                if key not in input_types:
                    payload[key] = raw
                elif input_types[key] in {"String", "text"}:
                    payload[key] = raw
                else:
                    try:
                        payload[key] = json.loads(raw)
                    except json.JSONDecodeError as exc:
                        raise WorkflowValidationError(f"GET 参数 {key} 必须使用合法 JSON 表示 {input_types[key]} 类型") from exc
            uploads = []
        else:
            payload, uploads = await _input_and_uploads(request)
        has_file_generation = any(node.get("type") == "document" for node in workflow.get("definition", {}).get("nodes", []))
        request_auth = _workflow_request_auth(request)
        run_options = {"request_auth": request_auth} if request_auth else {}
        run_id = await call_service(
            service.create_run,
            workflow,
            payload,
            user.get("username") if user else "api",
            uploads,
            synchronous=True,
            **run_options,
        )
        run = await workflow_metadata("get_run", run_id)
        if not run or run.get("status") != "succeeded":
            return _json_error("工作流没有返回成功结果", 500)
        output = run.get("output") or {}
        if has_file_generation:
            artifact = _find_generated_file(output.get("value")) if isinstance(output, dict) else None
            if artifact:
                try:
                    if artifact.get("artifact_id") and artifact.get("format"):
                        content = await call_service(service.render_document_artifact, artifact)
                    elif artifact.get("storage_filename"):
                        content = await call_service(_read_run_file, run_id, artifact["storage_filename"])
                    elif artifact.get("file_id"):
                        content = await call_service(
                            lambda: service.file_storage.read_bytes(artifact["file_id"])
                        )
                    else:
                        content = base64.b64decode(artifact["content_base64"], validate=True)
                except (FileStorageError, WorkflowExecutionError, KeyError, TypeError, ValueError):
                    return _json_error("工作流生成文件内容无效", 500)
                if content is None:
                    return _json_error("工作流生成文件不存在", 500)
                filename = str(artifact.get("filename") or "workflow-output")
                return Response(
                    content=content, media_type=artifact.get("media_type") or "application/octet-stream",
                    headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(filename)}"},
                )
        return {
            "success": True, "run_id": run_id, "status": run["status"],
            "output": _workflow_api_output(output.get("value")),
        }
    except WorkflowCapacityError as exc:
        return _json_error(str(exc), 429)
    except (WorkflowValidationError, WorkflowExecutionError) as exc:
        return _json_error(str(exc))
    except Exception:
        logger.exception("提交工作流运行失败")
        return _json_error("提交工作流运行失败", 500)


def _run_file_path(run_id, filename):
    root = Path(config.WORKFLOW_RUN_DIR).expanduser().resolve()
    path = (root / run_id / filename).resolve()
    if os.path.commonpath((str(root), str(path))) != str(root) or not path.is_file():
        return None
    return path


def _read_run_file(run_id, filename):
    path = _run_file_path(run_id, filename)
    if path is None:
        return None
    content = path.read_bytes()
    shutil.rmtree((Path(config.WORKFLOW_RUN_DIR).expanduser().resolve() / run_id).resolve(), ignore_errors=True)
    return content


async def _run_access(request, workflow_id, run_id):
    workflow = await _workflow_definition(workflow_id)
    run = await workflow_metadata("get_run", run_id)
    if not workflow or not run or int(run.get("workflow_id")) != int(workflow_id):
        return None, _json_error("工作流运行记录不存在", 404)
    user = await _workflow_user(request)
    if workflow.get("api_enabled") or WorkflowService.can_edit(workflow, user) or (
        user and run.get("created_by") == user.get("username")
    ):
        return run, None
    return run, _json_error("工作流未发布", 403)


@workflow_router.post("/myai/apijson/workflows/{workflow_id}/runs/{run_id}")
async def workflow_run_status(request: Request, workflow_id: int, run_id: str, payload: dict = Body(default={})):
    run, error = await _run_access(request, workflow_id, run_id)
    if error:
        return error
    return {"success": True, "run": run}


@workflow_router.get("/myai/apijson/workflows/{workflow_id}/runs/{run_id}/files/{filename}")
async def workflow_run_file(request: Request, workflow_id: int, run_id: str, filename: str):
    run, error = await _run_access(request, workflow_id, run_id)
    if error:
        return error
    if os.path.basename(filename) != filename:
        return _json_error("文件名无效", 400)
    artifact = _find_generated_file((run or {}).get("output"))
    if artifact and artifact.get("artifact_id") == filename and artifact.get("format"):
        try:
            content = await call_service(lambda: _service().render_document_artifact(artifact))
        except (WorkflowExecutionError, TypeError, ValueError):
            return _json_error("工作流生成文件内容无效", 500)
        return Response(
            content=content, media_type=artifact.get("media_type") or "application/octet-stream",
            headers={"Content-Disposition": f"attachment; filename*=UTF-8''{quote(str(artifact.get('filename') or 'workflow-output'))}"},
        )
    if not artifact or artifact.get("storage_filename") != filename:
        return _json_error("文件不存在", 404)
    path = await call_service(_run_file_path, run_id, filename)
    if path is None:
        return _json_error("文件不存在", 404)
    return FileResponse(path, filename=artifact.get("filename") or path.name)
