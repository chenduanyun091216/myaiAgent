import json
import logging

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from starlette.datastructures import UploadFile

from config import config
from utils.manager_auth import approved_manager_user, manager_user_has_permission
from utils.async_boundary import call_service

from .query_cancellation import QueryCancellationUnavailable, SqlQueryCancelled
from .async_query_cancellation import request_query_cancellation
from .service import CommonToolsError, CommonToolsService, WriteConfirmationRequired

logger = logging.getLogger(__name__)
common_tools_router = APIRouter(prefix="/myai/apijson/manager/common-tools")


def _service():
    return CommonToolsService()


def _error(message, status_code=400, **extra):
    return JSONResponse({"success": False, "error": message, **extra}, status_code=status_code)


def _current_user(request):
    return approved_manager_user(request)


def _json_body(data):
    if not isinstance(data, dict):
        raise CommonToolsError("请求体必须是 JSON 对象")
    return data


def _user_or_error(request):
    user = _current_user(request)
    return user if user else None


def _database_query_user(request):
    user = _current_user(request)
    if not user:
        return None, _error("未登录", 401)
    if not manager_user_has_permission(user, 'data:query'):
        return None, _error("当前角色无权访问数据查询", 403)
    return user, None


def _tool_input(data, label):
    input_data = data.get("input", {})
    if isinstance(input_data, str):
        try:
            input_data = input_data.strip() and json.loads(input_data) or {}
        except json.JSONDecodeError as exc:
            raise CommonToolsError(f"{label}入参不是有效 JSON") from exc
    if not isinstance(input_data, (dict, list)):
        raise CommonToolsError(f"{label}入参必须是 JSON 对象或数组")
    return input_data


@common_tools_router.post("/crypto/aes")
async def aes(request: Request):
    if not await call_service(_user_or_error, request):
        return _error("未登录", 401)
    try:
        data = _json_body(await request.json())
        key = data.get("key")
        key_encoding = data.get("key_encoding", "utf8")
        if not str(key or "").strip():
            key = config.COOKIE_AES_KEY
            key_encoding = "utf8"
        result = await call_service(
            (await call_service(_service)).aes,
            data.get("operation"), data.get("mode"), key, data.get("data"),
            key_encoding, data.get("iv", ""),
        )
        return result
    except CommonToolsError as exc:
        return _error(str(exc))
    except Exception:
        logger.exception("常用工具 AES 操作失败")
        return _error("AES 操作失败", 500)


@common_tools_router.post("/r/01")
async def execute_database(request: Request):
    user, auth_error = await call_service(_database_query_user, request)
    if auth_error:
        return auth_error
    try:
        data = _json_body(await request.json())
        if "cancel_query_id" in data:
            await call_service(request_query_cancellation, user["username"], data.get("cancel_query_id"))
            return {"success": True, "cancel_requested": True}
        execute_kwargs = {}
        if data.get("query_id"):
            execute_kwargs["query_id"] = data["query_id"]
        if "page_count" in data:
            execute_kwargs["page_count"] = data["page_count"]
        if "page_size" in data:
            execute_kwargs["page_size"] = data["page_size"]
        from client.business_mysql import business_mysql
        from common_tools.async_service import execute_database as execute_read
        from models.storage.business_sql import validate_select, validate_statement

        sql = data.get('sql')
        statement_type, normalized = CommonToolsService.classify_sql(sql, 'mysql')
        is_query = statement_type in {'select', 'with'}
        purpose = 'query' if is_query else 'workbench-write'
        async with business_mysql(data.get('data_source_id'), user=user, purpose=purpose) as (client, source):
            if is_query:
                validate_select(normalized, source)
            else:
                validate_statement(normalized, source, ddl=True)
            expected_version = data.get('data_source_version')
            if expected_version is not None and expected_version != source.version:
                return _error('数据源已更新，请重新执行并确认', 409)
            try:
                result = await execute_read(
                    user['username'], bool(user.get('is_admin')), 'mysql', normalized,
                    confirm_write=data.get('confirm_write') is True,
                    page=data.get('page', 1), include_total=bool(data.get('include_total')),
                    client=client, **execute_kwargs,
                )
            except WriteConfirmationRequired as exc:
                return _error('写操作需要二次确认', 409, requires_confirmation=True, statement_type=exc.statement_type,
                              sql=exc.sql, data_source_version=source.version)
        result.update(data_source_id=source.id, data_source_version=source.version)
        return result
    except WriteConfirmationRequired as exc:
        return _error("写操作需要二次确认", 409, requires_confirmation=True, statement_type=exc.statement_type, sql=exc.sql)
    except SqlQueryCancelled as exc:
        return _error(str(exc), 409, cancelled=True)
    except QueryCancellationUnavailable as exc:
        return _error(str(exc), 503)
    except PermissionError as exc:
        return _error(str(exc), 403)
    except CommonToolsError as exc:
        return _error(str(exc))
    except ValueError as exc:
        return _error(str(exc))
    except Exception:
        logger.exception("常用工具数据库操作失败")
        return _error("数据库操作失败", 500)


@common_tools_router.post("/database/format")
async def format_database_sql(request: Request):
    if not await call_service(_user_or_error, request):
        return _error("未登录", 401)
    try:
        data = _json_body(await request.json())
        return await call_service((await call_service(_service)).format_sql, data.get("database"), data.get("sql"))
    except CommonToolsError as exc:
        return _error(str(exc))
    except Exception:
        logger.exception("常用工具 SQL 格式化失败")
        return _error("SQL 格式化失败", 500)


@common_tools_router.post("/python/run")
async def run_python(request: Request):
    user = await call_service(_user_or_error, request)
    if not user:
        return _error("未登录", 401)
    try:
        files = []
        if request.headers.get("content-type", "").lower().startswith("multipart/form-data"):
            async with request.form() as form:
                code = str(form.get("code") or "")
                input_data = _tool_input({"input": form.get("input", "{}")}, "Python ")
                for _, upload in form.multi_items():
                    if not isinstance(upload, UploadFile):
                        continue
                    raise CommonToolsError("Python 代码不支持文件输入或文件操作")
        else:
            data = _json_body(await request.json())
            code = data.get("code")
            input_data = _tool_input(data, "Python ")
        result = await call_service(
            (await call_service(_service)).run_python, code, input_data, files, user.get("username")
        )
        return result
    except CommonToolsError as exc:
        return _error(str(exc))
    except RuntimeError as exc:
        return _error(str(exc), 503)
    except Exception:
        logger.exception("常用工具 Python 执行失败")
        return _error("Python 执行失败", 500)
