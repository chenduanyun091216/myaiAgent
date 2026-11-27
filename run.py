import logging
import os
import time
from contextlib import asynccontextmanager

_default_log_level = 'INFO'
_configured_log_level = os.getenv('MYAI_LOG_LEVEL', '').strip().upper() or _default_log_level
_log_level = getattr(logging, _configured_log_level, logging.INFO)
logging.basicConfig(
    level=_log_level,
    format='%(asctime)s [%(levelname)s] %(name)s: %(message)s',
)
logging.getLogger().setLevel(_log_level)
from utils.runtime_logs import configure_application_logging, RequestLogMiddleware

logger = logging.getLogger(__name__)

# 屏蔽 ChromaDB 内部噪音日志
logging.getLogger('chromadb.telemetry.product').setLevel(logging.WARNING)
logging.getLogger('chromadb.telemetry.product.posthog').setLevel(logging.CRITICAL)
logging.getLogger('chromadb.segment.impl.vector.local_persistent_hnsw').setLevel(logging.ERROR)
logging.getLogger('httpx').setLevel(logging.WARNING)
logging.getLogger('httpcore').setLevel(logging.WARNING)

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from starlette.middleware.gzip import GZipMiddleware
from utils.manager_assets import ManagerStaticFiles
from utils.manager_summary_cache import ManagerSummaryInvalidationMiddleware
from starlette.exceptions import HTTPException

from views.chromadb_view import chroma_router
from views.llm_view import llm_router
from views.template_view import template_router, encrypted_template_router
from views.session_view import encrypted_session_router
from views.cache_view import cache_router
from views.chat_embed_view import router as chat_embed_router
from views.redis_view import redis_router
from views.manager_view import manager_page_router, manager_router
from views.runtime_logs_view import runtime_logs_router
from views.database_workbench_view import database_workbench_router
from views.sql2api_view import manager_router as sql2api_manager_router, public_router as sql2api_public_router
from views.scheduler_view import scheduler_manager_router
from views.workflow_view import workflow_manager_router, workflow_router
from views.agent_studio_scenario_view import router as scenario_router
from views.agent_studio_view import agent_studio_public_router, agent_studio_router
from views.file_view import file_manager_router, file_router
from views.personal_favorites_view import favorite_files_router, personal_favorites_router
from views.quick_access_view import quick_access_router
from common_tools.view import common_tools_router
from views.health_view import health_router
from views.api_docs_view import api_docs_router, api_docs_manager_router
from views.wichat_view import router as wichat_router
from views.abao_inbox_view import router as abao_inbox_router
from views.knowledge_base_view import router as knowledge_base_router

from config import ENV, config
from runtime.install_configuration import validate_install_configuration
from utils.chat_embed_auth import ChatEmbedAuthMiddleware, is_chat_embed_page, is_embed_ticket_path
from utils.cors_middleware import AppConfigCORSMiddleware, add_cors_exception_headers
from utils.response_encryption import ResponseEncryptionMiddleware, encrypt_exception_response
from utils.request_decryption import RequestDecryptionMiddleware
from utils.app_config_proxy import has_configured_proxy_route, proxy_configured_request
from utils.async_boundary import call_service
from utils.manager_auth import (parse_manager_session, amanager_session_status, manager_session_error,
                                manager_user_has_permission, renew_manager_session)
from utils.workflow_internal import workflow_internal_user
from starlette.concurrency import run_in_threadpool
from utils.openapi_docs import install_openapi_details


_startup_components = {}


def _start_optional(name, start):
    """Contain optional startup failures without hiding their health status."""
    try:
        result = start()
        if result is False:
            raise RuntimeError('初始化返回失败')
    except Exception:
        _startup_components[name] = 'degraded'
        logger.exception('可选组件启动失败，其他组件继续启动: %s', name)
        return False
    _startup_components[name] = 'ready'
    return True


def preload_clients():
    """Verify required Redis and check the independent vector store."""
    from client.chromadb_client import get_chroma_db
    from client.redis_client import get_redis

    get_redis(required=True)

    def warm_chroma():
        chroma = get_chroma_db()
        chroma.get_document_count()
    _start_optional('chroma', warm_chroma)


async def _stop_background_resources():
    import asyncio

    from models.data_integration.service import DataIntegrationService
    from models.scheduler.service import SchedulerService
    from models.wichat.retention import stop_wichat_attachment_retention
    from models.agent_studio.retention import stop_agent_workspace_retention
    from models.workflow.service import WorkflowService
    from models.vector.import_runtime import _stop_import_processes
    from models.knowledge_base.service import stop_worker
    from models.wichat.memory import AbaoMemoryService

    for stop in (
        stop_worker,
        AbaoMemoryService.stop_notification_worker,
        _stop_import_processes,
        stop_agent_workspace_retention,
        stop_wichat_attachment_retention,
        SchedulerService.stop_scheduler,
        DataIntegrationService.stop_scheduler,
        WorkflowService.shutdown_executor,
    ):
        try:
            await asyncio.to_thread(stop)
        except Exception:
            logger.exception("应用关闭时释放后台资源失败: %s", getattr(stop, "__qualname__", stop))


@asynccontextmanager
async def _application_lifespan(_app):
    """Run application startup tasks in order and release lifespan resources."""
    import asyncio
    import anyio.to_thread

    threads = config.APP_THREADPOOL_THREADS
    anyio.to_thread.current_default_thread_limiter().total_tokens = threads
    logger.info("FastAPI threadpool threads=%d", threads)

    role = os.getenv('MYAI_PROCESS_ROLE')

    if role == 'scheduler':
        from models.data_integration.service import DataIntegrationService, start_data_integration_scheduler
        from models.scheduler.service import SchedulerService, start_scheduler_scheduler
        from models.wichat.memory import AbaoMemoryService

        try:
            if config.ENABLE_ABAO:
                _start_optional('AbaoMemoryService.start_notification_worker',
                                lambda: AbaoMemoryService.start_notification_worker(run_scheduled_posts=True))
            _start_optional('start_data_integration_scheduler', start_data_integration_scheduler)
            _start_optional('start_scheduler_scheduler', start_scheduler_scheduler)
            yield
        finally:
            for stop in (AbaoMemoryService.stop_notification_worker, SchedulerService.stop_scheduler,
                         DataIntegrationService.stop_scheduler):
                try:
                    await asyncio.to_thread(stop)
                except Exception:
                    logger.exception('停止调度器失败: %s', getattr(stop, '__qualname__', stop))
        return

    if role == 'web':
        from models.vector.import_runtime import _start_import_processes, _stop_import_processes
        from models.workflow.service import WorkflowService
        from models.agent_studio.retention import start_agent_workspace_retention, stop_agent_workspace_retention

        from models.storage.database import get_database
        from models.wichat.service import WiChatService
        from models.wichat.memory import AbaoMemoryService

        await asyncio.to_thread(_start_optional, 'schema_comments', lambda: get_database().ensure_system_table_comments())
        if config.ENABLE_ABAO:
            await asyncio.to_thread(_start_optional, 'abao_identity', lambda: WiChatService().ensure_abao_identity())
            _start_optional('AbaoMemoryService.start_notification_worker', AbaoMemoryService.start_notification_worker)
        _start_optional('_start_import_processes', _start_import_processes)
        _start_optional('start_agent_workspace_retention', start_agent_workspace_retention)
        try:
            yield
        finally:
            for stop in (AbaoMemoryService.stop_notification_worker, stop_agent_workspace_retention, _stop_import_processes, WorkflowService.shutdown_executor):
                try:
                    await asyncio.to_thread(stop)
                except Exception:
                    logger.exception("应用关闭时释放后台资源失败: %s", getattr(stop, "__qualname__", stop))
        return

    try:
        from models.vector.import_runtime import _start_import_processes

        _start_optional('_start_import_processes', _start_import_processes)

        from models.ocr import warmup

        await asyncio.to_thread(_start_optional, 'warmup', warmup)


        from models.data_integration.service import start_data_integration_scheduler

        if role != 'job':
            _start_optional('start_data_integration_scheduler', start_data_integration_scheduler)

        from models.scheduler.service import start_scheduler_scheduler

        if role != 'job':
            _start_optional('start_scheduler_scheduler', start_scheduler_scheduler)

        from models.workflow.service import WorkflowService

        _start_optional('WorkflowService.start_recovery_monitor', WorkflowService.start_recovery_monitor)

        from models.wichat.retention import start_wichat_attachment_retention

        if config.ENABLE_WICHAT:
            _start_optional('start_wichat_attachment_retention', start_wichat_attachment_retention)

        from models.wichat.memory import AbaoMemoryService

        if config.ENABLE_ABAO:
            _start_optional('AbaoMemoryService.start_notification_worker',
                            lambda: AbaoMemoryService.start_notification_worker(run_scheduled_posts=role != 'job'))

        if role != 'job':
            from models.agent_studio.retention import start_agent_workspace_retention

            _start_optional('start_agent_workspace_retention', start_agent_workspace_retention)

        from models.knowledge_base.service import start_worker

        _start_optional('start_worker', start_worker)

        yield
    finally:
        await _stop_background_resources()


@asynccontextmanager
async def app_lifespan(app):
    from agent.agent_studio.scenario_worker import scenario_job_lifespan
    from client.async_resources import async_resource_scope

    async with async_resource_scope():
        async with _application_lifespan(app):
            if os.getenv('MYAI_PROCESS_ROLE'):
                yield
            else:
                async with scenario_job_lifespan():
                    yield


def create_app():
    validate_install_configuration()
    configure_application_logging()
    app = FastAPI(
        title="MyAIAgent",
        version="1.0.0",
        lifespan=app_lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_tags=[{
            "name": "ChromaDB",
            "description": "管理 ChromaDB collection 与文档，支持检索、导入、同步和维护。",
        }, {
            "name": "场景接口",
            "description": "为满足特定场景开发的专用功能，非 MyAIAgent 常规功能。",
        }],
    )
    app.mount("/myai/manager/assets", GZipMiddleware(ManagerStaticFiles(directory=f"{config.BASE_DIR}/static", extension_package_mode=ENV), minimum_size=1024, compresslevel=5), name="manager-assets")

    @app.middleware("http")
    async def cookie_auth_middleware(request: Request, call_next):
        path = request.url.path
        if path != '/myai' and not path.startswith('/myai/'):
            return JSONResponse({'detail': 'Not Found'}, status_code=404)
        if (getattr(request.state, 'chat_embed_access', None) is not None
                or (request.method == 'GET' and is_chat_embed_page(path))):
            return await call_next(request)
        if request.method == 'POST' and is_embed_ticket_path(path):
            return await call_next(request)
        if getattr(request.state, 'workflow_internal', False):
            if not await call_service(workflow_internal_user, request):
                return JSONResponse({'error': '工作流运行身份没有所需接口权限'}, status_code=403)
            return await call_next(request)
        is_manager_page = path == "/myai/manager" and request.method == "GET"
        is_manager_asset = path.startswith("/myai/manager/assets/")
        is_manager_public_api = path in {
            "/myai/apijson/manager/login",
            "/myai/apijson/manager/register",
        } and request.method == "POST"
        file_download_prefix = "/myai/apijson/files/"
        file_download_suffix = "/download"
        file_download_id = path[len(file_download_prefix):-len(file_download_suffix)]
        is_file_download = (
            request.method == "GET"
            and path.startswith(file_download_prefix)
            and path.endswith(file_download_suffix)
            and len(file_download_id) == 32
            and all(character in "0123456789abcdefABCDEF" for character in file_download_id)
        )
        is_health_check = path == "/myai/apijson/check" and request.method == "GET"
        manager_session = parse_manager_session(request.cookies.get(config.MANAGER_COOKIE_NAME))
        if is_manager_page or is_manager_asset or is_manager_public_api or is_health_check or is_file_download or path in {"/myai/apijson/manager/session-status", "/myai/apijson/manager/session-crypto-key"}:
            return await call_next(request)
        if path.startswith(('/myai/apijson/scene/', '/myai/apijson/agent/toolkit',
                            '/myai/apijson/manager/data-distribution', '/myai/apijson/agent/sql_search',
                            '/myai/agent/sql_search')):
            return JSONResponse({'detail': 'Not Found'}, status_code=404)
        if path.startswith("/myai/apijson/sql2api/"):
            return await call_next(request)  # The published route enforces its own exact app credential.
        token = request.cookies.get(config.MANAGER_COOKIE_NAME)
        request_started_at = time.time()
        claims = None
        if path.startswith("/myai/apijson/manager/") or token:
            user, claims, error = await amanager_session_status(token)
            if error:
                return manager_session_error(error)
            request.state.manager_user = user
            module = path.removeprefix('/myai/apijson/manager/').split('/', 1)[0]
            permission = {'data-integration': 'data:integration', 'data-import': 'data:import',
                          'scheduler': 'data:scheduler', 'sql2api': 'data:sql2api'}.get(module)
            if permission and not manager_user_has_permission(user, permission):
                return JSONResponse({'error': '当前角色无权访问此功能'}, status_code=403)
            if user:
                from models.manager.users import ManagerUserService
                from urllib.parse import quote
                change_path = '/myai/apijson/manager/users/' + quote(user['username'], safe='')
                allowed_for_expired = (path in {'/myai/apijson/manager/me', '/myai/apijson/manager/logout'}
                                       or (path == change_path and request.method == 'PUT'))
                if ManagerUserService.password_expired(user) and not allowed_for_expired:
                    return JSONResponse({'success': False, 'error': '密码已到期，请先修改密码', 'error_code': 'PASSWORD_EXPIRED'}, status_code=403)
        if not manager_session:
            return JSONResponse(
                {"error": "无效或缺失的鉴权 cookie", "error_code": "COOKIE_AUTH_REQUIRED", "status_code": 401},
                status_code=401,
            )
        if await call_service(has_configured_proxy_route, path):
            request.state.response_encryption_bypass = True
            return await proxy_configured_request(request, path)
        response = await call_next(request)
        if claims and request.headers.get("X-Manager-Activity") == "1" and path != "/myai/apijson/manager/logout":
            # Keep the active session ID: renewal must never undo another login.
            _, _, error = await amanager_session_status(token, request_started_at)
            if not error:
                renew_manager_session(response, *claims)
        return response

    # Install outside cookie auth so CORS preflight OPTIONS requests reach this layer.
    app.add_middleware(ManagerSummaryInvalidationMiddleware)
    app.add_middleware(RequestDecryptionMiddleware, application=app)
    app.add_middleware(ResponseEncryptionMiddleware)
    app.add_middleware(AppConfigCORSMiddleware)
    app.add_middleware(ChatEmbedAuthMiddleware)
    app.add_middleware(RequestLogMiddleware)

    from models.database_init import init_database, require_installed_database

    if os.getenv('MYAI_SCHEMA_INIT', '1') != '0' and os.getenv('MYAI_PROCESS_ROLE') != 'web':
        init_database()
    else:
        require_installed_database()

    preload_clients()

    @app.exception_handler(HTTPException)
    async def handle_http_exception(_request: Request, e: HTTPException):
        """HTTP 错误（如 404/405）直接返回 JSON，不 re-raise"""
        return JSONResponse({
            "error": e.detail,
            "error_code": "HTTP_ERROR",
            "status_code": e.status_code,
        }, status_code=e.status_code)

    from models.exceptions import BaseLLMException, format_error_response

    @app.exception_handler(BaseLLMException)
    async def handle_base_llm_exception(_request: Request, e: BaseLLMException):
        return JSONResponse(format_error_response(e), status_code=e.status_code)

    @app.exception_handler(Exception)
    async def handle_unexpected_error(_request: Request, e: Exception):
        logger.exception("未捕获的异常")
        response = JSONResponse({
            "error": "服务器内部错误",
            "error_code": "INTERNAL_ERROR",
            "status_code": 500,
        }, status_code=500)
        response = await encrypt_exception_response(_request, response)
        return await add_cors_exception_headers(_request, response)

    app.include_router(chroma_router, tags=["ChromaDB"])
    app.include_router(llm_router)
    app.include_router(template_router)
    app.include_router(encrypted_template_router)
    app.include_router(encrypted_session_router)
    app.include_router(cache_router)
    app.include_router(chat_embed_router)
    app.include_router(redis_router)
    app.include_router(manager_page_router)
    app.include_router(manager_router)
    app.include_router(runtime_logs_router)
    app.include_router(database_workbench_router)
    app.include_router(sql2api_manager_router)
    app.include_router(scheduler_manager_router)
    app.include_router(workflow_router)
    app.include_router(workflow_manager_router)
    app.include_router(agent_studio_router)
    app.include_router(agent_studio_public_router)
    app.include_router(scenario_router)
    app.include_router(file_manager_router)
    app.include_router(file_router)
    app.include_router(personal_favorites_router)
    app.include_router(favorite_files_router)
    app.include_router(quick_access_router)
    if config.ENABLE_WICHAT:
        app.include_router(wichat_router)
    if config.ENABLE_ABAO:
        app.include_router(abao_inbox_router)
    app.include_router(knowledge_base_router)
    app.include_router(common_tools_router)
    app.include_router(health_router)
    app.include_router(api_docs_router)
    app.include_router(api_docs_manager_router)
    app.include_router(sql2api_public_router)

    install_openapi_details(app)

    return app

if __name__ == '__main__':
    import uvicorn
    from runtime.dev_http import DevHTTPProtocol

    uvicorn.run(
        "run:create_app",
        factory=True,
        host=config.APP_HOST,
        port=config.APP_PORT,
        # port=28082,
        reload=(ENV != 'production'),
        http=DevHTTPProtocol if ENV != 'production' else 'auto',
        timeout_graceful_shutdown=3 if ENV != 'production' else None,
    )
