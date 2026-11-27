import logging
import ipaddress
import hmac
import hashlib
import time
from datetime import UTC, date, datetime
import uuid
import math
import os
import re
import json

from fastapi import APIRouter, BackgroundTasks, Body, Request
from fastapi.responses import JSONResponse, PlainTextResponse
from fastapi.templating import Jinja2Templates
from starlette.concurrency import run_in_threadpool

from views.manager_connections_view import router as connection_router
from config import ENV, Config, chat_model_options, config, VERSION
from models.manager.users import ManagerUserService
from models.manager.async_users import run_user_operation
from models.manager.async_activity import run_activity_operation
from client.async_resources import current_resources
from models.manager.password_policy import validate_password
from models.manager.activity import ManagerActivityService, MODULES
from models.llm.templates import PromptTemplateService
from models.llm.async_templates import AsyncPromptTemplateReader, run_template_operation
from utils.async_boundary import call_service
from models.llm.usage import LLMUsageService
from models.vector.service import VectorService
from models.manager.task_stats import DataTaskService, daily_summary_async
from models.manager.summary_cache import cached_summary, acached_summary
from models.manager.config import get_app_config, group_abao_options
from models.manager.async_config import get_app_config as aget_app_config, update_app_config
from models.chat.async_config import get_chat_config as aget_chat_config, update_chat_config as aupdate_chat_config
from models.chat import router as chat_router
from models.exceptions import InvalidRequestException, ServiceUnavailableException
from views import data_tasks_view
from utils.manager_auth import (
    approved_manager_user,
    aapproved_manager_user,
    create_manager_session,
    decrypt_manager_credentials,
    get_manager_login_public_key,
    manager_session_crypto_key,
    parse_manager_session_claims,
    manager_session_status,
    manager_session_error,
    manager_user_has_permission,
)


manager_page_router = APIRouter(prefix="/myai/manager")
manager_router = APIRouter(prefix="/myai/apijson/manager")
templates = Jinja2Templates(directory=f"{Config.BASE_DIR}/templates")
_USERNAME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9_]*$")
_USER_PROFILE_LIMITS = {"username": (64, "用户名"), "full_name": (100, "姓名"), "organization": (255, "单位"), "application_reason": (1000, "申请说明"), "abao_profile": (1000, "A宝用户画像"), "abao_style": (1000, "A宝表达偏好")}
_DEFAULT_HELP_DOCUMENT = "01-系统简介.md"
_DOCUMENT_NUMBER_RE = re.compile(r"^(\d+)-")
_DATA_QUERY_COOKIE = "jxai_data_query_verified"
_DATA_QUERY_TTL = 15 * 60
logger = logging.getLogger(__name__)


def _service():
    return ManagerUserService()


def _user_profile_length_error(data):
    for field, (limit, label) in _USER_PROFILE_LIMITS.items():
        value = data.get(field, "") or ""
        if not isinstance(value, str):
            return f"{label}必须是文本"
        if len(value.strip()) > limit:
            return f"{label}不能超过 {limit} 个字符"
    return None


def _json_error(message, status_code=400):
    return JSONResponse({"success": False, "error": message}, status_code=status_code)


def _web_scope():
    resources = current_resources()
    return resources is not None and resources.kind == 'web'


async def _user_operation(method, *args, **kwargs):
    def execute(service):
        return getattr(service, method)(*args, **kwargs)
    if _web_scope():
        return await run_user_operation(execute)
    return await call_service(lambda: execute(_service()))


async def _activity_operation(method, *args):
    def execute(service):
        return getattr(service, method)(*args)
    if _web_scope():
        return await run_activity_operation(execute)
    return await call_service(lambda: execute(ManagerActivityService()))


def _request_client_ip(request):
    client = request.client
    host = client.host if client else None
    if not isinstance(host, str):
        return None
    try:
        return ipaddress.ip_address(host).compressed
    except ValueError:
        return None


def _current_user(request):
    return approved_manager_user(request)


def _admin_user(request):
    user = _current_user(request)
    return user if user and user.get("is_admin") and user.get("status") == "approved" else None


def _manager_permission(request, permission):
    return manager_user_has_permission(_current_user(request), permission)


def _public_app_config(app_cfg):
    """Return editable settings without returning stored encryption secrets."""
    result = dict(app_cfg or {})
    result["abao_group"] = group_abao_options(result.get("abao_group"))
    result['cookie_aes_key_configured'] = bool(result.pop('cookie_aes_key', None))
    from models.chat.query_prompts import get_default_query_retrieval_prompts

    defaults = get_default_query_retrieval_prompts()
    english_defaults = get_default_query_retrieval_prompts("en")
    overrides = result.get('query_retrieval_prompts') or {}
    result['query_retrieval_prompt_defaults'] = defaults
    result['query_retrieval_prompt_defaults_en'] = english_defaults
    result['query_retrieval_prompts'] = {
        name: overrides.get(name, default) for name, default in defaults.items()
    }
    from agent.agent_studio.prompts import DEFAULT_WORK_CHAT_PROMPT, DEFAULT_WORK_CHAT_PROMPT_EN

    result['agent_studio_chat_prompt_default'] = DEFAULT_WORK_CHAT_PROMPT
    result['agent_studio_chat_prompt_default_en'] = DEFAULT_WORK_CHAT_PROMPT_EN
    result['agent_studio_chat_prompt'] = result.get('agent_studio_chat_prompt') or DEFAULT_WORK_CHAT_PROMPT
    result['agent_studio_chat_prompt_language'] = (
        'en' if result.get('agent_studio_chat_prompt_language') == 'en' else 'zh'
    )
    from models.wichat.abao import ABAO_BASE_PROMPTS

    abao_prompt_overrides = result.get('abao_prompts') or {}
    result['abao_prompt_defaults'] = dict(ABAO_BASE_PROMPTS)
    result['abao_prompts'] = {
        language: abao_prompt_overrides.get(language) or prompt
        for language, prompt in ABAO_BASE_PROMPTS.items()
    }
    result['abao_prompt_language'] = 'en' if result.get('abao_prompt_language') == 'en' else 'zh'
    from models.database_workbench.ai_sql_prompts import DEFAULT_AI_SQL_PROMPTS, DEFAULT_AI_SQL_PROMPTS_EN

    sql_prompt_overrides = result.get('database_workbench_ai_sql_prompts') or {}
    result['database_workbench_ai_sql_prompt_defaults'] = dict(DEFAULT_AI_SQL_PROMPTS)
    result['database_workbench_ai_sql_prompt_defaults_en'] = dict(DEFAULT_AI_SQL_PROMPTS_EN)
    result['database_workbench_ai_sql_prompts'] = {
        database: sql_prompt_overrides.get(database) or default
        for database, default in DEFAULT_AI_SQL_PROMPTS.items()
    }
    return result


def _logged_in_user(request):
    return _current_user(request)



async def _logged_in_user_async(request):
    if current_resources() is not None:
        return await aapproved_manager_user(request)
    return await call_service(_logged_in_user, request)


@manager_page_router.get("")
def manager_page(request: Request):
    app_cfg = get_app_config()
    from models.manager.connections import list_connections

    models = list_connections("model")
    response = templates.TemplateResponse(request, "manager/index.html", {
        "version": VERSION,
        "manager_chat_tokens_per_second": app_cfg["manager_chat_tokens_per_second"],
        "manager_chat_rewrite_enabled": app_cfg["manager_chat_rewrite_enabled"],
        "manager_chat_sql_mode": "agent_nl2sql",
        "manager_agent_models": {item["id"]: item["name"] for item in models["items"]
                                 if item["enabled"] and item.get("tools_verified")},
        "manager_chat_models": {item["id"]: item["name"] for item in models["items"] if item["enabled"]},
        "manager_chat_default_model": models["defaults"].get("chat"),
        "manager_login_public_key": get_manager_login_public_key(),
        "manager_session_crypto": True,
        "manager_registration_enabled": config.ENABLE_REGISTRATION,
        "manager_wichat_enabled": config.ENABLE_WICHAT,
    })
    response.headers["Cache-Control"] = "no-store"
    return response


@manager_router.post("/dashboard")
async def manager_dashboard(request: Request, payload: dict = Body(default={})):
    if not await call_service(_logged_in_user, request):
        return _json_error("未登录", 401)
    try:
        summary = (await acached_summary('tasks', 10, daily_summary_async) if _web_scope()
                   else await call_service(lambda: cached_summary('tasks', 10, DataTaskService().daily_summary)))
        return {"success": True, "data_tasks": summary}
    except RuntimeError as exc:
        logger.exception("读取工作台数据任务统计失败")
        return _json_error(str(exc), 503)
    except Exception:
        logger.exception("读取工作台数据任务统计失败")
        return _json_error("读取工作台数据任务统计失败", 500)


@manager_router.get("/readme")
def manager_readme(request: Request):
    user = _logged_in_user(request)
    if not user:
        return _json_error("未登录", 401)
    if not manager_user_has_permission(user, "help"):
        return _json_error("无权访问帮助手册", 403)
    document_name = request.query_params.get("name", _DEFAULT_HELP_DOCUMENT)
    if (
        not document_name
        or os.path.basename(document_name) != document_name
        or not document_name.lower().endswith(".md")
    ):
        return _json_error("文档名称无效")
    docs_path = os.path.realpath(os.path.join(Config.BASE_DIR, "docs"))
    readme_path = os.path.realpath(os.path.join(docs_path, document_name))
    if os.path.commonpath((docs_path, readme_path)) != docs_path:
        return _json_error("文档名称无效")
    try:
        with open(readme_path, encoding="utf-8") as readme_file:
            return PlainTextResponse(readme_file.read(), media_type="text/markdown")
    except (OSError, UnicodeError):
        logger.exception("读取项目 Markdown 文档失败")
        return _json_error("读取项目 Markdown 文档失败", 404 if not os.path.exists(readme_path) else 500)


@manager_router.post("/readme/documents")
def manager_readme_documents(request: Request, payload: dict = Body(default={})):
    user = _logged_in_user(request)
    if not user:
        return _json_error("未登录", 401)
    if not manager_user_has_permission(user, "help"):
        return _json_error("无权访问帮助手册", 403)
    docs_path = os.path.join(Config.BASE_DIR, "docs")
    try:
        documents = sorted(
            entry.name
            for entry in os.scandir(docs_path)
            if entry.is_file(follow_symlinks=False) and entry.name.lower().endswith(".md")
        )
        documents.sort(key=lambda name: (
            int(match.group(1)) if (match := _DOCUMENT_NUMBER_RE.match(name)) else math.inf,
            name,
        ))
        return {"success": True, "documents": documents, "default": _DEFAULT_HELP_DOCUMENT}
    except OSError:
        logger.exception("读取 Markdown 文档列表失败")
        return _json_error("读取 Markdown 文档列表失败", 500)


@manager_router.post("/vector-collections")
def manager_vector_collections(request: Request, payload: dict = Body(default={})):
    if not _logged_in_user(request):
        return _json_error("未登录", 401)
    try:
        return {"success": True, "collections": VectorService().list_collection_names()}
    except Exception:
        logger.exception("读取 myai_vector_documents collection_name 失败")
        return _json_error("读取 myai_vector_documents collection_name 失败", 500)


manager_router.include_router(connection_router)
manager_router.include_router(data_tasks_view.router)


def _data_query_signature(session_id, expires):
    message = f"data-query-entry:{session_id}:{expires}".encode("utf-8")
    return hmac.new(config.MANAGER_SESSION_SECRET.encode("utf-8"), message, hashlib.sha256).hexdigest()


@manager_router.post("/data-query/verify-password", summary="验证进入数据查询页的当前账号密码")
async def verify_data_query_entry(request: Request, data: dict = Body(default={})):
    user = await _logged_in_user_async(request)
    if not user:
        return _json_error("未登录", 401)
    if not manager_user_has_permission(user, "data:query"):
        return _json_error("当前角色无权访问数据查询", 403)
    claims = parse_manager_session_claims(request.cookies.get(config.MANAGER_COOKIE_NAME))
    if not claims or claims[0] != user["username"]:
        return _json_error("登录状态无效，请重新登录", 401)
    session_id = claims[1]
    if "credentials" not in data:
        expires, _, signature = request.cookies.get(_DATA_QUERY_COOKIE, "").partition(".")
        verified = (
            expires.isascii() and expires.isdecimal() and len(expires) <= 12
            and int(expires) > int(time.time())
            and signature.isascii()
            and hmac.compare_digest(signature, _data_query_signature(session_id, expires))
        )
        return JSONResponse({"success": True, "verified": verified}, headers={"Cache-Control": "no-store"})
    credentials = await call_service(decrypt_manager_credentials, data.get("credentials"))
    if not credentials or credentials["username"] != user["username"]:
        return _json_error("请输入当前账号密码")
    password = credentials["password"]
    if len(password.encode("utf-8")) > 72:
        return _json_error("密码错误")
    service = await call_service(_service)
    verified, state, _ = await service.aauthenticate_login(user["username"], password)
    if state == "paused":
        return _json_error("密码验证暂时锁定，请稍后重试", 429)
    if not verified:
        return _json_error("密码错误" if state == "invalid" else "账号当前不可验证")
    expires = int(time.time()) + _DATA_QUERY_TTL
    response = JSONResponse({"success": True}, headers={"Cache-Control": "no-store"})
    response.set_cookie(
        _DATA_QUERY_COOKIE, f"{expires}.{_data_query_signature(session_id, expires)}",
        max_age=_DATA_QUERY_TTL, httponly=True, samesite="lax",
        secure=request.url.scheme == "https",
        path="/myai/apijson/manager/data-query/verify-password",
    )
    return response


@manager_router.post("/login")
async def manager_login(request: Request):
    if request.headers.get('X-Manager-Crypto') == 'credentials-v2':
        request.state.response_encryption_bypass = True
    try:
        data = await request.json()
    except Exception:
        return _json_error("请求格式错误")
    credentials = await call_service(decrypt_manager_credentials, data.get("credentials")) if isinstance(data, dict) else None
    if not credentials:
        return _json_error("登录请求无效")
    username = credentials["username"]
    password = credentials["password"]
    if not username or not password:
        return _json_error("请输入用户名和密码")
    service = await call_service(_service)
    user, login_state, blocked_until = await service.aauthenticate_login(username, password)
    if not user:
        if login_state == 'paused':
            remaining = max(1, math.ceil((blocked_until - datetime.now(UTC).replace(tzinfo=None)).total_seconds() / 60)) if blocked_until else 10
            return _json_error(f'密码错误次数过多，请在约 {remaining} 分钟后重试', 429)
        if login_state == 'disabled':
            return _json_error('账号已停用，请联系管理员恢复', 403)
        if login_state == 'pending':
            return _json_error("账号正在等待管理员审批", 403)
        if login_state == 'rejected':
            return _json_error("账号申请未通过审批", 403)
        return _json_error("用户名或密码错误", 401)
    session_id = uuid.uuid4().hex
    if not await service.aset_active_session(user["username"], session_id):
        return _json_error("登录状态写入失败，请重试", 500)
    first_login_today = await _activity_operation(
        'record_login_and_check_daily', user, _request_client_ip(request),
    )
    background_tasks = BackgroundTasks()
    if config.ENABLE_ABAO and first_login_today:
        from models.wichat.proactive import send_abao_login_notice

        abao_user = {
            "id": user["id"],
            "username": user["username"],
            "full_name": user.get("full_name") or "",
            "name_code": user.get("name_code") or user["username"],
            "is_admin": bool(user.get("is_admin") or user.get("role_kind") in {"system", "admin"}),
            "allowed_menus": list(user.get("allowed_menus") or []),
        }
        if abao_user["is_admin"] or "wichat" in abao_user["allowed_menus"]:
            background_tasks.add_task(send_abao_login_notice, abao_user)
    response = JSONResponse({"success": True, "user": service.public_user(user)})
    response.background = background_tasks
    response.set_cookie(
        config.MANAGER_COOKIE_NAME,
        create_manager_session(user["username"], session_id=session_id),
        httponly=True,
        samesite="lax",
        path="/",
    )
    return response


@manager_router.post("/register")
async def manager_register(request: Request):
    if not config.ENABLE_REGISTRATION:
        return _json_error("此安装未启用公开注册", 403)
    if request.headers.get('X-Manager-Crypto') == 'credentials-v2':
        request.state.response_encryption_bypass = True
    try:
        data = await request.json()
    except Exception:
        return _json_error("请求格式错误")
    if not isinstance(data, dict):
        return _json_error("请求格式错误")
    if profile_error := _user_profile_length_error(data):
        return _json_error(profile_error)
    credentials = await call_service(decrypt_manager_credentials, data.get("credentials"))
    if not credentials:
        return _json_error("注册请求无效")
    username = credentials["username"]
    password = credentials["password"]
    if len(username) > 64:
        return _json_error("用户名不能超过 64 个字符")
    if not _USERNAME_RE.fullmatch(username):
        return _json_error("用户名只能包含字母、下划线和数字，且必须以字母开头")
    if password_error := validate_password(password, username):
        return _json_error(password_error)
    result, error = await _user_operation('register',
        username,
        password,
        str(data.get("full_name", "")).strip(),
        str(data.get("organization", "")).strip(),
        str(data.get("application_reason", "")).strip(),
    )
    if error:
        return _json_error("当前用户名已存在" if error == "用户名已存在" else error, 409 if error == "用户名已存在" else 400)
    return JSONResponse({"success": True, "message": "注册成功，请等待管理员审批", "user": result}, status_code=201)


@manager_router.get("/session-crypto-key", include_in_schema=False)
def manager_session_crypto_key_view(request: Request):
    token = request.cookies.get(config.MANAGER_COOKIE_NAME)
    user, _, error = manager_session_status(token)
    if error:
        return manager_session_error(error)
    if not user:
        return manager_session_error("MANAGER_SESSION_INVALID")
    key = manager_session_crypto_key(token)
    if not key:
        return manager_session_error("MANAGER_SESSION_INVALID")
    return JSONResponse({"authenticated": True, "key": key}, headers={"Cache-Control": "no-store"})


@manager_router.post("/user-display-names")
async def manager_user_display_names(request: Request, payload: dict = Body(default={})):
    if not await call_service(_logged_in_user, request):
        return _json_error("未登录", 401)
    return {"success": True, "users": await _user_operation('list_display_users')}


@manager_router.post("/me")
def manager_me(request: Request, payload: dict = Body(default={})):
    user = _current_user(request)
    if not user:
        return _json_error("未登录", 401)
    return {"success": True, "user": _service().public_user(user)}


@manager_router.post("/session-status")
def manager_session_check(request: Request, payload: dict = Body(default={})):
    user, _, error = manager_session_status(request.cookies.get(config.MANAGER_COOKIE_NAME))
    if error:
        return manager_session_error(error)
    return JSONResponse({"success": True, "authenticated": True}, headers={"Cache-Control": "no-store"})


@manager_router.post("/llm-usage")
async def manager_llm_usage(request: Request, payload: dict = Body(default={})):
    if not await _logged_in_user_async(request):
        return _json_error("未登录", 401)
    try:
        return {"success": True, **await acached_summary('usage', 10, LLMUsageService().adashboard)}
    except Exception:
        logger.exception("读取大模型用量失败")
        return _json_error("读取大模型用量失败", 500)


@manager_router.post("/app-config")
async def manager_app_config(request: Request, payload: dict = Body(default={})):
    if not await call_service(_manager_permission, request, 'system:app-config'):
        return _json_error("当前角色无权访问应用配置", 403)
    app_cfg = await call_service(aget_app_config, force_refresh=True)
    chat_cfg = await call_service(aget_chat_config)
    return {"success": True, "config": {**_public_app_config(app_cfg),
        "sql_table_scope": chat_cfg.get("sql_table_scope", []),
        "rag_collection": chat_cfg.get("rag_collection", [config.CHROMA_COLLECTION_NAME]),
        "rag_collection_default": config.CHAT_ROUTER_DEFAULT_CONFIG["rag_collection"],
        "rag_enabled": bool(chat_cfg.get("rag_collection")),
        "privacy_enabled": chat_cfg.get("privacy_enabled", app_cfg["privacy_enabled"]),
        "rag_top_k": chat_cfg.get("rag_top_k", app_cfg["rag_top_k"]),
        "rerank_enabled": chat_cfg.get("rerank_enabled", True),
        "rag_llm_top_n": chat_cfg.get("rag_llm_top_n", 8),
    }}


@manager_router.put("/app-config")
async def manager_app_config_update(request: Request):
    if not await run_in_threadpool(_manager_permission, request, 'system:app-config'):
        return _json_error("当前角色无权修改应用配置", 403)
    try:
        data = await request.json()
        app_cfg = await call_service(update_app_config, data)
        chat_patch = {key: data[key] for key in ("rag_collection", "privacy_enabled", "rag_top_k", "rerank_enabled", "rag_llm_top_n") if key in data}
        if "rag_collection" in data:
            chat_patch["rag_enabled"] = bool(data["rag_collection"])
        chat_cfg = (
            await call_service(aupdate_chat_config, chat_patch)
            if chat_patch else await call_service(aget_chat_config)
        )
        return {"success": True, "config": {**_public_app_config(app_cfg),
            "sql_enabled": chat_cfg.get("sql_enabled", False),
            "sql_table_scope": chat_cfg.get("sql_table_scope", []),
            "rag_enabled": chat_cfg.get("rag_enabled", False),
            "rag_collection": chat_cfg.get("rag_collection", [config.CHROMA_COLLECTION_NAME]),
            "privacy_enabled": chat_cfg.get("privacy_enabled", app_cfg["privacy_enabled"]),
            "rag_top_k": chat_cfg.get("rag_top_k", app_cfg["rag_top_k"]),
            "rerank_enabled": chat_cfg.get("rerank_enabled", True),
            "rag_llm_top_n": chat_cfg.get("rag_llm_top_n", 8),
        }}
    except InvalidRequestException as exc:
        return _json_error(exc.message)
    except ServiceUnavailableException as exc:
        return _json_error(exc.message, exc.status_code)
    except ValueError as exc:
        return _json_error(str(exc))
    except Exception:
        logger.exception("更新管理台应用配置失败")
        return _json_error("更新应用配置失败", 500)


async def _chat_embed_app_collections():
    from client.chromadb_client import get_chroma_db

    collections = await call_service(lambda: get_chroma_db().list_collections_with_counts())
    return sorted({item['name'] for item in collections if item.get('name')})


def _public_chat_embed_app(app):
    from models.chat.embed_applications import DEFAULT_CHAT_MODE

    result = {key: app.get(key) for key in ('app_id', 'name', 'origin', 'sql_table_scope', 'sql_data_source_id', 'rag_collection', 'enabled')}
    result['credential_configured'] = bool(app.get('credential_hash'))
    result['sql_table_scope'] = app.get('sql_table_rules', result['sql_table_scope'])
    result['default_chat_mode'] = app.get('default_chat_mode', DEFAULT_CHAT_MODE)
    return result


async def _validate_chat_embed_app_scopes(data, request):
    if not isinstance(data, dict):
        raise ValueError('应用配置必须是 JSON 对象')
    sql_scope = data.get('sql_table_scope', [])
    rag_scope = data.get('rag_collection', [])
    if not isinstance(sql_scope, list) or any(not isinstance(name, str) for name in sql_scope):
        raise ValueError('数据库表范围格式无效')
    if not isinstance(rag_scope, list) or any(not isinstance(name, str) for name in rag_scope):
        raise ValueError('向量 collection 范围格式无效')
    sql_rules = list(dict.fromkeys(name.strip() for name in sql_scope if name.strip()))
    rag_scope = list(dict.fromkeys(name.strip() for name in rag_scope if name.strip()))
    sql_scope = []
    source_id = data.get('sql_data_source_id') or None
    if sql_rules or source_id:
        from models.chat.embed_applications import resolve_embedded_sql_tables
        from models.manager.connections import resolve_data_source

        user = await _logged_in_user_async(request)
        try:
            source = await call_service(resolve_data_source, source_id, user=user, purpose='nl2sql')
        except (ValueError, PermissionError) as exc:
            raise ValueError(str(exc)) from None
        sql_scope = resolve_embedded_sql_tables(sql_rules, source.settings['tables'])
    if data.get('default_chat_mode') == 'search_sql' and not sql_scope:
        raise ValueError('默认开启数据库检索需要绑定数据源及业务表')
    if rag_scope:
        collections = await _chat_embed_app_collections()
        if unknown := sorted(set(rag_scope) - set(collections)):
            raise ValueError('向量 collection 不存在：' + '、'.join(unknown))
    return sql_scope, rag_scope, sql_rules, source_id


@manager_router.post('/chat-embed-apps/query')
async def manager_chat_embed_apps(request: Request, payload: dict = Body(default={})):
    if not await call_service(_manager_permission, request, 'system:app-config'):
        return _json_error('当前角色无权访问应用配置', 403)
    from models.chat.embed_applications import load_applications

    try:
        apps = await load_applications()
        return {'success': True, 'apps': [_public_chat_embed_app(app) for app in apps.values()]}
    except Exception:
        logger.exception('读取嵌入式对话应用失败')
        return _json_error('读取嵌入式对话应用失败', 500)


@manager_router.post('/chat-embed-apps')
async def manager_chat_embed_app_create(request: Request):
    if not await call_service(_manager_permission, request, 'system:app-config'):
        return _json_error('当前角色无权修改应用配置', 403)
    try:
        data = await request.json()
        from models.chat.embed_applications import DEFAULT_CHAT_MODE, create_application
        from utils.chat_embed_auth import valid_embed_origin

        sql_scope, rag_scope, sql_rules, source_id = await _validate_chat_embed_app_scopes(data, request)
        app = await create_application(data.get('app_id'), data.get('name'), data.get('origin'),
                                       sql_scope, rag_scope, valid_embed_origin,
                                       default_chat_mode=data.get('default_chat_mode', DEFAULT_CHAT_MODE),
                                       sql_table_rules=sql_rules, sql_data_source_id=source_id)
        return {'success': True, 'app': _public_chat_embed_app(app)}
    except ValueError as exc:
        return _json_error(str(exc))
    except Exception:
        logger.exception('创建嵌入式对话应用失败')
        return _json_error('创建嵌入式对话应用失败', 500)


@manager_router.put('/chat-embed-apps/{app_id}')
async def manager_chat_embed_app_update(request: Request, app_id: str):
    if not await call_service(_manager_permission, request, 'system:app-config'):
        return _json_error('当前角色无权修改应用配置', 403)
    try:
        data = await request.json()
        from models.chat.embed_applications import update_application
        from utils.chat_embed_auth import valid_embed_origin

        sql_scope, rag_scope, sql_rules, source_id = await _validate_chat_embed_app_scopes(data, request)
        app = await update_application(app_id, data.get('name'), data.get('origin', ...), sql_scope,
                                       rag_scope, data.get('enabled'), valid_embed_origin,
                                       default_chat_mode=data.get('default_chat_mode', ...), sql_table_rules=sql_rules, sql_data_source_id=source_id)
        return {'success': True, 'app': _public_chat_embed_app(app)}
    except ValueError as exc:
        return _json_error(str(exc))
    except Exception:
        logger.exception('更新嵌入式对话应用失败')
        return _json_error('更新嵌入式对话应用失败', 500)


@manager_router.post('/chat-embed-apps/{app_id}/credential')
async def manager_chat_embed_credential(request: Request, app_id: str):
    if not await call_service(_manager_permission, request, 'system:app-config'):
        return _json_error('当前角色无权修改应用配置', 403)
    from models.chat.embed_credentials import change_credential

    try:
        data = await request.json()
        if not isinstance(data, dict):
            raise ValueError('请求体必须是 JSON 对象')
        credential = await change_credential(app_id, data.get('action'))
        result = {'success': True, 'credential_configured': credential is not None}
        if credential:
            result['issued_credential'] = credential
        return JSONResponse(result, headers={'Cache-Control': 'no-store'})
    except ValueError as exc:
        return _json_error(str(exc))


@manager_router.delete('/chat-embed-apps/{app_id}')
async def manager_chat_embed_app_delete(request: Request, app_id: str):
    if not await call_service(_manager_permission, request, 'system:app-config'):
        return _json_error('当前角色无权修改应用配置', 403)
    from models.chat.embed_applications import delete_application

    try:
        await delete_application(app_id)
        return {'success': True}
    except ValueError as exc:
        return _json_error(str(exc), 404)
    except Exception:
        logger.exception('删除嵌入式对话应用失败')
        return _json_error('删除嵌入式对话应用失败', 500)


@manager_router.post("/logout")
async def manager_logout(request: Request):
    claims = parse_manager_session_claims(request.cookies.get(config.MANAGER_COOKIE_NAME))
    if claims:
        await _service().aclear_active_session(*claims)
    response = JSONResponse({"success": True})
    response.delete_cookie(config.MANAGER_COOKIE_NAME, path="/")
    return response


@manager_router.post("/users/query")
async def manager_users(request: Request, payload: dict = Body(default={})):
    user = await call_service(_current_user, request)
    if not user:
        return _json_error("未登录", 401)
    if not manager_user_has_permission(user, 'system:user-list'):
        return _json_error("当前角色无权查看用户列表", 403)
    if user.get('is_admin'):
        search = str(payload.get("search", "")).strip()
        status = str(payload.get("status", "")).strip()
        if status not in {"", "approved", "disabled"}:
            return _json_error("用户状态筛选无效")
        users = await _user_operation('list_users', search, status) if search or status else await _user_operation('list_users')
    else:
        users = [await _user_operation('public_user', user)]
    return {"success": True, "users": users}


@manager_router.get("/roles", include_in_schema=False)
@manager_router.post("/roles/query")
async def manager_roles(request: Request, payload: dict = Body(default={})):
    if not await call_service(_manager_permission, request, 'system:roles'):
        return _json_error("当前角色无权查看角色列表", 403)
    return {"success": True, "roles": await _user_operation('list_roles')}


@manager_router.post("/roles")
async def manager_role_save(request: Request):
    if not await call_service(_admin_user, request):
        return _json_error("仅管理员可操作", 403)
    try:
        data = await request.json()
    except Exception:
        return _json_error("请求格式错误")
    if not isinstance(data, dict):
        return _json_error("请求格式错误")
    saved, error = await _user_operation('save_role_detail', data.get('id'), data.get('name'), data.get('menus'))
    if not saved:
        return _json_error(error or "保存角色失败")
    return {"success": True}


@manager_router.delete("/roles/{role_id}")
async def manager_role_delete(request: Request, role_id: int):
    if not await call_service(_admin_user, request):
        return _json_error("仅管理员可操作", 403)
    return {"success": True} if await _user_operation('delete_role', role_id) else _json_error("系统管理员角色不可删除", 409)


@manager_router.put("/users/{username}/role")
async def manager_user_role_update(request: Request, username: str):
    if not await call_service(_admin_user, request):
        return _json_error("仅管理员可操作", 403)
    try:
        data = await request.json()
        role_id = int(data.get('role_id'))
    except (TypeError, ValueError, AttributeError):
        return _json_error("角色无效")
    return {"success": True} if await _user_operation('assign_role', username, role_id) else _json_error("系统管理员角色不可分配，或用户/角色不存在", 400)


@manager_router.post("/users")
async def manager_user_create(request: Request):
    if not await call_service(_admin_user, request):
        return _json_error("仅管理员可操作", 403)
    try:
        data = await request.json()
    except Exception:
        return _json_error("请求格式错误")
    if not isinstance(data, dict):
        return _json_error("请求格式错误")
    if profile_error := _user_profile_length_error(data):
        return _json_error(profile_error)
    credentials = await call_service(decrypt_manager_credentials, data.get("credentials"))
    if not credentials:
        return _json_error("创建用户请求无效")
    username = credentials["username"]
    password = credentials["password"]
    if len(username) > 64:
        return _json_error("用户名不能超过 64 个字符")
    if not _USERNAME_RE.fullmatch(username):
        return _json_error("用户名只能包含字母、下划线和数字，且必须以字母开头")
    if password_error := validate_password(password, username):
        return _json_error(password_error)
    create_args = [
        username,
        password,
        str(data.get("full_name", "")).strip(),
        str(data.get("organization", "")).strip(),
        str(data.get("application_reason", "")).strip(),
    ]
    if "role_id" in data:
        create_args.append(data.get("role_id"))
    result, error = await _user_operation('create_user', *create_args)
    if error:
        return _json_error("当前用户名已存在" if error == "用户名已存在" else error, 409 if error == "用户名已存在" else 400)
    return JSONResponse({"success": True, "message": "用户创建成功，可立即登录", "user": result}, status_code=201)


@manager_router.post("/user-activity/record")
async def manager_record_activity(request: Request, payload: dict = Body(default={})):
    user = await call_service(_current_user, request)
    if not user:
        return _json_error("未登录", 401)
    module = payload.get("module")
    if not isinstance(module, str) or module not in MODULES:
        return _json_error("模块无效")
    if module == 'app-config' and not user.get('is_admin'):
        return _json_error("仅管理员可访问", 403)
    if not await _activity_operation('record', user, 'module', module):
        return _json_error("使用记录写入失败", 503)
    return {"success": True}


@manager_router.post("/user-activity/query")
async def manager_query_activity(request: Request, payload: dict = Body(default={})):
    user = await call_service(_current_user, request)
    if not user:
        return _json_error("未登录", 401)
    username = payload.get('username', user['username'])
    if not isinstance(username, str):
        return _json_error("用户名无效")
    if username != user['username'] and not user.get('is_admin'):
        return _json_error("无权查看其他用户记录", 403)
    page = payload.get('page', 1)
    if type(page) is not int or not 1 <= page <= 1000000:
        return _json_error("页码无效")
    module = payload.get('module', '')
    if not isinstance(module, str) or module not in {'', 'login', *MODULES}:
        return _json_error("模块筛选无效")
    start_date, end_date = payload.get('start_date', ''), payload.get('end_date', '')
    try:
        for value in (start_date, end_date):
            if not isinstance(value, str) or (value and (not re.fullmatch(r'\d{4}-\d{2}-\d{2}', value) or date.fromisoformat(value).year >= 9999)):
                raise ValueError
        if start_date and end_date and start_date > end_date:
            raise ValueError
    except ValueError:
        return _json_error("日期范围无效，请使用 YYYY-MM-DD，开始日期不能晚于结束日期")
    target = user if username == user['username'] else await _user_operation('get_user', username) if username else None
    if username and not target:
        return _json_error("用户不存在", 404)
    result = await _activity_operation('query', target['id'] if target else None, page, module, start_date, end_date)
    result['users'] = await _user_operation('list_display_users') if user.get('is_admin') else [{'username': user['username'], 'full_name': user.get('full_name', '')}]
    result['modules'] = [{'value': 'login', 'label': '登录系统'}] + [{'value': key, 'label': label} for key, label in MODULES.items()]
    return result


@manager_router.post("/users/{username}/{action}")
async def manager_user_action(request: Request, username: str, action: str):
    if not await call_service(_admin_user, request):
        return _json_error("仅管理员可操作", 403)
    if action == "promote-admin":
        if not await _user_operation('promote_to_admin', username):
            return _json_error("用户不存在或已经是管理员", 404)
        return {"success": True}
    if action == "demote-admin":
        if not await _user_operation('demote_from_admin', username):
            return _json_error("用户不存在、不是管理员或系统管理员不可取消", 404)
        return {"success": True}
    status = {"approve": "approved", "reject": "rejected", "disable": "disabled", "restore": "approved"}.get(action)
    if not status:
        return _json_error("不支持的审批操作")
    if not await _user_operation('set_status', username, status):
        return _json_error("用户不存在或操作失败", 404)
    return {"success": True}


@manager_router.delete("/users/{username}")
async def manager_user_delete(request: Request, username: str):
    if not await call_service(_admin_user, request):
        return _json_error("仅管理员可操作", 403)
    if not await _user_operation('delete_user', username):
        return _json_error("管理员账号不可删除或用户不存在", 404)
    return {"success": True}


@manager_router.post("/employee-profiles/birthdays/{operation}")
async def manager_birthday_operations(request: Request, operation: str):
    if operation not in {'status', 'retry'}:
        return _json_error("操作不存在", 404)
    if not await call_service(_admin_user, request):
        return _json_error("仅管理员可管理生日私聊任务", 403)
    from models.storage.database import get_database
    from models.wichat.birthday import birthday_operations

    try:
        return await call_service(lambda: birthday_operations(get_database(), retry=operation == 'retry'))
    except ValueError as error:
        return _json_error(str(error))


@manager_router.post("/employee-profiles/query")
async def manager_employee_details(request: Request, payload: dict = Body(...)):
    if not await call_service(_admin_user, request):
        return _json_error("仅管理员可查看人员扩展信息", 403)
    username = payload.get("username")
    if not isinstance(username, str) or not username or len(username) > 64:
        return _json_error("请选择有效用户")
    details = await _user_operation('get_employee_details', username)
    if details is None:
        return _json_error("用户不存在", 404)
    return {"success": True, "details": details}


@manager_router.put("/users/{username}")
async def manager_user_update(request: Request, username: str):
    return await _update_manager_user(request, username, employee_edit=False)


@manager_router.post("/employee-profiles/{username}/upsert")
async def manager_employee_update(request: Request, username: str):
    return await _update_manager_user(request, username, employee_edit=True)


async def _update_manager_user(request, username, *, employee_edit):
    current_user = await call_service(_current_user, request)
    if not current_user:
        return _json_error("未登录", 401)
    if not (current_user.get("is_admin") and current_user.get("status") == "approved") and username != current_user.get("username"):
        return _json_error("只能修改自己的用户信息", 403)
    try:
        data = await request.json()
        if not isinstance(data, dict):
            return _json_error("请求格式错误")
        if profile_error := _user_profile_length_error(data):
            return _json_error(profile_error)
        if str(data.get("password") or "").strip():
            return _json_error("密码必须使用密文传输")
        credentials = await call_service(decrypt_manager_credentials, data.get("credentials")) if "credentials" in data else None
        if "credentials" in data and not credentials:
            return _json_error("密码修改请求无效")
        if credentials and credentials["username"] != username:
            return _json_error("用户信息不匹配")
        password = credentials["password"] if credentials else ""
        if password and (password_error := validate_password(password, username)):
            return _json_error(password_error)
        if username == current_user.get('username') and ManagerUserService.password_expired(current_user) and not password:
            return _json_error('密码已到期，请先修改密码', 403)
        if password:
            if credentials.get("password_confirm") != password:
                return _json_error("两次新密码不一致")
            is_admin = bool(current_user.get("is_admin") and current_user.get("status") == "approved")
            if not is_admin or username == current_user.get("username"):
                current_credentials = await call_service(decrypt_manager_credentials, data.get("current_credentials"))
                if not current_credentials or current_credentials["username"] != username:
                    return _json_error("请输入原密码")
                if not await _user_operation('authenticate', username, current_credentials["password"]):
                    return _json_error("原密码错误")
        role_options = {}
        if "role_id" in data:
            if not (current_user.get("is_admin") and current_user.get("status") == "approved"):
                return _json_error("仅管理员可配置角色", 403)
            if type(data["role_id"]) is not int or data["role_id"] <= 0:
                return _json_error("请选择有效角色")
            role_options["role_id"] = data["role_id"]
        assistant_options = {}
        if "abao_profile" in data or "abao_style" in data:
            if not (current_user.get("is_admin") and current_user.get("status") == "approved"):
                return _json_error("仅管理员可配置 A宝个性化资料", 403)
            if "abao_profile" in data:
                assistant_options["abao_profile"] = str(data.get("abao_profile") or "").strip()
            if "abao_style" in data:
                assistant_options["abao_style"] = str(data.get("abao_style") or "").strip()
            assistant_options["updated_by"] = current_user["username"]
        operation = 'update_user'
        if employee_edit:
            if not (current_user.get("is_admin") and current_user.get("status") == "approved"):
                return _json_error("仅管理员可修改人员扩展信息", 403)
            expected_user_id = data.get("employee_user_id")
            if type(expected_user_id) is not int or not 0 < expected_user_id < 2**63:
                return _json_error("请选择有效用户")
            operation = 'update_user_with_employee_details'
            assistant_options.update(details=data.get("employee_details"), actor=current_user["username"],
                                     expected_user_id=expected_user_id)
        elif "employee_details" in data:
            return _json_error("请使用人员扩展资料接口")
        if not await _user_operation(operation, username, data.get("full_name"), data.get("organization"), data.get("application_reason"), password or None, **role_options, **assistant_options):
            return _json_error("管理员账号不可在此修改或用户不存在", 404)
        return {"success": True}
    except ValueError as error:
        return _json_error(str(error))
    except Exception:
        logger.exception("更新管理台用户失败")
        return _json_error("更新用户失败", 500)


def _template_data(data):
    identifier = str(data.get("identifier", "")).strip()
    prompt = str(data.get("prompt", "")).strip()
    model = str(data.get("model", "")).strip()
    response_format = str(data.get("expected_response_format", "text")).strip() or "text"
    temperature = data.get("temperature")
    top_p = data.get("top_p")
    try:
        temperature = float(temperature) if temperature not in (None, "") else None
        top_p = float(top_p) if top_p not in (None, "") else None
    except (TypeError, ValueError):
        raise ValueError("temperature 和 top_p 必须是数字")
    if temperature is not None and (not math.isfinite(temperature) or not 0 <= temperature <= 2):
        raise ValueError("temperature 必须在 0 到 2 之间")
    if top_p is not None and (not math.isfinite(top_p) or not 0 <= top_p <= 1):
        raise ValueError("top_p 必须在 0 到 1 之间")
    if not identifier or not prompt:
        raise ValueError("模板标识符和提示词不能为空")
    if response_format not in {"text", "json"}:
        raise ValueError("返回格式只能是 text 或 json")
    return identifier, prompt, model, response_format, temperature, top_p


@manager_router.post("/templates/query")
async def manager_templates(request: Request, payload: dict = Body(default={})):
    if not await _logged_in_user_async(request):
        return _json_error("未登录", 401)
    if isinstance(payload, dict) and payload.get('count_only') is True:
        return {'success': True, 'count': await acached_summary('templates', 30, AsyncPromptTemplateReader().count_templates)}
    return {"success": True, "templates": await call_service(AsyncPromptTemplateReader().list_templates)}


async def _template_operation(method, *args, **kwargs):
    if current_resources() is not None:
        return await run_template_operation(method, *args, **kwargs)
    return await call_service(lambda: getattr(PromptTemplateService(), method)(*args, **kwargs))


@manager_router.post("/templates")
async def manager_template_create(request: Request):
    current_user = await _logged_in_user_async(request)
    if not current_user:
        return _json_error("未登录", 401)
    try:
        identifier, prompt, model, response_format, temperature, top_p = _template_data(await request.json())
        await _template_operation("create_template", identifier, prompt, model, response_format, temperature, top_p, current_user.get("username"))
        return {"success": True}
    except ValueError as e:
        return _json_error(str(e))
    except Exception:
        return _json_error("新增模板失败", 409)


@manager_router.put("/templates/{identifier}")
async def manager_template_update(request: Request, identifier: str):
    current_user = await _logged_in_user_async(request)
    if not current_user:
        return _json_error("未登录", 401)
    try:
        template = await _template_operation("get_template_by_identifier", identifier)
        if not template:
            return _json_error("模板不存在", 404)
        data = await request.json()
        new_identifier, prompt, model, response_format, temperature, top_p = _template_data(data)
        await _template_operation("update_template",
            identifier, prompt, model, response_format, temperature, top_p, new_identifier=new_identifier,
            updated_by=current_user.get("username")
        )
        return {"success": True, "updated_by": current_user.get("username")}
    except ValueError as e:
        return _json_error(str(e))
    except Exception:
        return _json_error("编辑模板失败", 404)


@manager_router.delete("/templates/{identifier}")
async def manager_template_delete(request: Request, identifier: str):
    current_user = await _logged_in_user_async(request)
    if not current_user:
        return _json_error("未登录", 401)
    try:
        template = await _template_operation("get_template_by_identifier", identifier)
        if not template:
            return _json_error("模板不存在", 404)
        if not current_user.get("is_admin") and template.get("created_by") != current_user.get("username"):
            return _json_error("无权删除其他用户创建的模板", 403)
        await _template_operation("delete_template", identifier)
        return {"success": True}
    except Exception:
        return _json_error("删除模板失败", 404)
