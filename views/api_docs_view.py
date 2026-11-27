"""Authenticated API documentation views and custom Markdown documents."""

import json

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile
from fastapi.templating import Jinja2Templates

from config import Config
from models.manager.api_documents import ApiDocumentError, ApiDocumentService
from utils.manager_auth import approved_manager_user, manager_user_has_permission
from utils.openapi_sections import category_index, category_schema


api_docs_router = APIRouter()
api_docs_manager_router = APIRouter(prefix="/myai/apijson/manager/api-documents", include_in_schema=False)
templates = Jinja2Templates(directory=f"{Config.BASE_DIR}/templates")


def _document_response(data, status_code=200):
    return JSONResponse(data, status_code=status_code, headers={"Cache-Control": "no-store"})


def _document_error(error):
    if isinstance(error, ApiDocumentError):
        return _document_response({"success": False, "error": str(error)}, error.status_code)
    import logging
    logging.getLogger(__name__).exception("自定义接口文档操作失败")
    return _document_response({"success": False, "error": "自定义接口文档操作失败"}, 500)


def _api_docs_permission(request, permission):
    user = approved_manager_user(request)
    return user if manager_user_has_permission(user, permission) else None


@api_docs_manager_router.post("/query")
def list_api_documents(request: Request):
    user = approved_manager_user(request)
    if not user:
        return _document_response({"success": False, "error": "未登录"}, 401)
    if not manager_user_has_permission(user, 'tools:custom'):
        return _document_response({"success": False, "error": "当前角色无权查看用户自定义接口文档"}, 403)
    try:
        return _document_response({"success": True, "documents": ApiDocumentService().list()})
    except Exception as error:
        return _document_error(error)


@api_docs_manager_router.get("/{document_id}")
def get_api_document(request: Request, document_id: str):
    user = approved_manager_user(request)
    if not user:
        return _document_response({"success": False, "error": "未登录"}, 401)
    if not manager_user_has_permission(user, 'tools:custom'):
        return _document_response({"success": False, "error": "当前角色无权查看用户自定义接口文档"}, 403)
    try:
        return _document_response({"success": True, "document": ApiDocumentService().get(document_id)})
    except Exception as error:
        return _document_error(error)


@api_docs_manager_router.post("")
async def create_api_document(request: Request):
    user = await run_in_threadpool(approved_manager_user, request)
    if not user:
        return _document_response({"success": False, "error": "未登录"}, 401)
    if not manager_user_has_permission(user, 'tools:custom'):
        return _document_response({"success": False, "error": "当前角色无权维护用户自定义接口文档"}, 403)
    try:
        try:
            payload = await request.json()
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise ApiDocumentError("请求内容必须是有效 JSON")
        document = await run_in_threadpool(ApiDocumentService().save, payload, user["username"])
        return _document_response({"success": True, "document": document}, 201)
    except Exception as error:
        return _document_error(error)


@api_docs_manager_router.post("/upload")
async def upload_api_document(request: Request):
    user = await run_in_threadpool(approved_manager_user, request)
    if not user:
        return _document_response({"success": False, "error": "未登录"}, 401)
    if not manager_user_has_permission(user, 'tools:custom'):
        return _document_response({"success": False, "error": "当前角色无权维护用户自定义接口文档"}, 403)
    if not request.headers.get("content-type", "").lower().startswith("multipart/form-data"):
        return _document_response({"success": False, "error": "文件上传必须使用 multipart/form-data"}, 415)
    try:
        async with request.form() as form:
            upload = form.get("file")
            if not isinstance(upload, UploadFile):
                raise ApiDocumentError("请选择 Markdown 文件")
            data = await upload.read(ApiDocumentService.MAX_BYTES + 1)
            document = await run_in_threadpool(
                ApiDocumentService().upload, data, upload.filename or "", user["username"]
            )
        return _document_response({"success": True, "document": document}, 201)
    except Exception as error:
        return _document_error(error)


@api_docs_manager_router.put("/{document_id}")
async def update_api_document(request: Request, document_id: str):
    user = await run_in_threadpool(approved_manager_user, request)
    if not user:
        return _document_response({"success": False, "error": "未登录"}, 401)
    if not manager_user_has_permission(user, 'tools:custom'):
        return _document_response({"success": False, "error": "当前角色无权维护用户自定义接口文档"}, 403)
    try:
        try:
            payload = await request.json()
        except (json.JSONDecodeError, UnicodeDecodeError):
            raise ApiDocumentError("请求内容必须是有效 JSON")
        if not isinstance(payload, dict):
            raise ApiDocumentError("文档格式无效")
        payload["id"] = document_id
        document = await run_in_threadpool(ApiDocumentService().save, payload, user["username"])
        return _document_response({"success": True, "document": document})
    except Exception as error:
        return _document_error(error)


@api_docs_manager_router.delete("/{document_id}")
async def delete_api_document(request: Request, document_id: str):
    user = await run_in_threadpool(approved_manager_user, request)
    if not user:
        return _document_response({"success": False, "error": "未登录"}, 401)
    if not manager_user_has_permission(user, 'tools:custom'):
        return _document_response({"success": False, "error": "当前角色无权维护用户自定义接口文档"}, 403)
    try:
        document = await run_in_threadpool(ApiDocumentService().delete, document_id)
        return _document_response({"success": True, "document": document})
    except Exception as error:
        return _document_error(error)


@api_docs_router.get("/docs", include_in_schema=False)
@api_docs_router.get("/myai/manager/docs", include_in_schema=False)
def swagger_docs(request: Request):
    if not _api_docs_permission(request, 'tools:docs'):
        return _document_response({"success": False, "error": "当前角色无权访问 Swagger 文档"}, 403)
    root_path = request.scope.get("root_path", "").rstrip("/")
    openapi_path = "/myai/manager/openapi.json" if request.url.path.endswith("/myai/manager/docs") else request.app.openapi_url
    return templates.TemplateResponse(request, "manager/swagger.html", {
        "root_path": root_path,
        "openapi_url": root_path + openapi_path,
        "openapi_sections_url": root_path + "/myai/manager/openapi.json",
        "manager_session_crypto": True,
    }, headers={"Cache-Control": "no-store"})


@api_docs_router.get("/myai/manager/openapi.json", include_in_schema=False)
def manager_openapi(request: Request, index: bool = False, tag: str = ""):
    if not _api_docs_permission(request, 'tools:docs'):
        return _document_response({"success": False, "error": "当前角色无权访问 Swagger 文档"}, 403)
    schema = request.app.openapi()
    cached = getattr(request.app.state, "openapi_sections", None)
    if cached is None or cached["schema"] is not schema:
        cached = {"schema": schema, "bodies": {}}
        request.app.state.openapi_sections = cached
    key = (index, tag if not index else "")
    if key not in cached["bodies"]:
        try:
            document = category_index(schema) if index else category_schema(schema, tag) if tag else schema
        except ValueError as error:
            return JSONResponse({"error": str(error)}, status_code=404, headers={"Cache-Control": "no-store"})
        cached["bodies"][key] = JSONResponse(document).body
    return Response(cached["bodies"][key], media_type="application/json", headers={"Cache-Control": "no-store"})
