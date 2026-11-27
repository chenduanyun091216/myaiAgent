"""Authenticated Manager endpoints for personal prediction scenarios."""
import json
import logging
from contextlib import asynccontextmanager

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from starlette.datastructures import UploadFile
from starlette.formparsers import MultiPartException, MultiPartParser

from agent.agent_studio.scenario_data import ScenarioLimit, unique_fields
from agent.agent_studio.scenario_import import RESULT_MAX_BYTES
from agent.agent_studio.scenario_service import ScenarioConflict, ScenarioService, uid
from config import config
from utils.async_boundary import call_service
from views.agent_studio_view import _current_user_async, _json_error, _service_error

logger = logging.getLogger(__name__)
router = APIRouter(prefix="/myai/apijson/manager/agent-studio/agents/{agent_id}/scenario")


async def _service(request):
    user = await _current_user_async(request)
    if not user:
        return None, None
    service = await call_service(ScenarioService)
    await call_service(service.initialize)
    return service, user


def _error(exc):
    if isinstance(exc, ScenarioLimit):
        return _json_error(str(exc), 413)
    if isinstance(exc, ScenarioConflict):
        return _json_error(str(exc), 409)
    if isinstance(exc, RuntimeError) and type(exc) is RuntimeError and str(exc).startswith(("版本 ", "生效模型")):
        return _json_error(str(exc), 503)
    if not isinstance(exc, ValueError):
        # Database exceptions may embed SQL parameters containing private features.
        from agent.agent_studio.service import AgentStudioNotFound, AgentStudioPermissionError
        if not isinstance(exc, (AgentStudioNotFound, AgentStudioPermissionError)):
            logger.warning("场景接口执行失败 kind=%s", type(exc).__name__)
            return _json_error("场景暂时不可用", 503)
    return _service_error(exc)


async def run_published_scenario(agent_id, user, payload):
    try:
        payload.setdefault("request_id", uid())
        service = await call_service(ScenarioService)
        result = await call_service(service.forecast_published, agent_id, user, payload)
        result = {key: result[key] for key in (
            "prediction_id", "model_id", "version_no", "target", "unit", "value", "target_time", "warnings",
        )}
        return {"success": True, **result}
    except Exception as exc:
        return _error(exc)


async def _apply(request, agent_id, method, resource=None, *, detail=False, status=200):
    try:
        service, user = await _service(request)
        if not user:
            return _json_error("未登录", 401)
        try:
            payload = json.loads(await request.body(), object_pairs_hook=unique_fields)
        except (json.JSONDecodeError, UnicodeError, RecursionError):
            return _json_error("请求体必须是 JSON 对象")
        if not isinstance(payload, dict):
            return _json_error("请求体必须是 JSON 对象")
        args = [agent_id, user]
        if resource is not None:
            args.append(resource)
        if not detail:
            args.append(payload)
        result = await call_service(getattr(service, method), *args)
        # The shared envelope reserves top-level "error" for transport failures.
        response = {"data": result} if "error" in result else result
        return JSONResponse({"success": True, **response}, status_code=status)
    except Exception as exc:
        return _error(exc)


@asynccontextmanager
async def _upload_form(request, file_limit):
    limit = file_limit + 65536
    too_large = False

    async def bounded_stream():
        size = 0
        nonlocal too_large
        async for chunk in request.stream():
            size += len(chunk)
            if size > limit:
                too_large = True
                raise MultiPartException("上传请求超过文件大小限制")
            yield chunk

    try:
        form = await MultiPartParser(request.headers, bounded_stream(), max_files=1, max_fields=0).parse()
    except MultiPartException as exc:
        if too_large:
            raise ScenarioLimit(exc.message) from None
        raise ValueError("请上传单个文件") from None
    try:
        yield form
    finally:
        await form.close()


async def _upload(request, agent_id, method, limit):
    try:
        service, user = await _service(request)
        if not user:
            return _json_error("未登录", 401)
        await call_service(service.authorize, agent_id, user)
        if request.headers.get("content-type", "").split(";", 1)[0].lower() != "multipart/form-data":
            return _json_error("上传须使用 multipart/form-data", 415)
        async with _upload_form(request, limit) as form:
            file = form.get("file")
            if not isinstance(file, UploadFile):
                return _json_error("请选择一个训练文件")
            result = await call_service(getattr(service, method), agent_id, user, file.file, file.filename)
        response = {"data": result} if "error" in result else result
        return JSONResponse({"success": True, **response}, status_code=201)
    except Exception as exc:
        return _error(exc)


@router.post("/datasets", status_code=201)
async def upload(request: Request, agent_id: int):
    return await _upload(request, agent_id, "upload", min(int(config.FILE_STORAGE_MAX_BYTES), 256 * 1024**2))


@router.post("/models/import", status_code=201)
async def import_model(request: Request, agent_id: int):
    return await _upload(request, agent_id, "import_model", RESULT_MAX_BYTES)


@router.post("/state/query")
async def state(request: Request, agent_id: int):
    return await _apply(request, agent_id, "state")


@router.post("/datasets/{dataset_id}/query")
async def dataset(request: Request, agent_id: int, dataset_id: str):
    return await _apply(request, agent_id, "dataset", dataset_id, detail=True)


@router.post("/models/train", status_code=202)
async def train(request: Request, agent_id: int):
    return await _apply(request, agent_id, "enqueue", status=202)


@router.post("/models/{model_id}/query")
async def model(request: Request, agent_id: int, model_id: str):
    return await _apply(request, agent_id, "model", model_id, detail=True)


@router.post("/models/{model_id}/activate")
async def activate(request: Request, agent_id: int, model_id: str):
    return await _apply(request, agent_id, "activate", model_id)


@router.post("/predict")
async def predict(request: Request, agent_id: int):
    return await _apply(request, agent_id, "forecast")


@router.post("/predictions/query")
async def predictions(request: Request, agent_id: int):
    return await _apply(request, agent_id, "predictions")


@router.post("/predictions/{prediction_id}/actual")
async def actual(request: Request, agent_id: int, prediction_id: str):
    return await _apply(request, agent_id, "actual", prediction_id)
