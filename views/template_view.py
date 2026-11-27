import logging

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from utils.async_boundary import call_service

from models.llm.templates import PromptTemplateService
from models.llm.async_templates import AsyncPromptTemplateReader, run_template_operation
from client.async_resources import current_resources
from client.llm_client import get_llm_client
from models.exceptions import TemplateNotFoundException
from utils.request_validator import RequestValidator
from utils.manager_auth import approved_manager_user, aapproved_manager_user

logger = logging.getLogger(__name__)

template_router = APIRouter(prefix='/myai/apijson/template')
encrypted_template_router = APIRouter(prefix='/myai/apijson/templates')


def _template_service():
    """获取模板服务实例。"""
    return PromptTemplateService()


async def template_chat(request: Request):
    """基于模板提示词执行对话，并返回模板使用信息。"""
    data = await RequestValidator.json_body(request)

    template_id = data.get('template_id')
    content = RequestValidator.required_str(data, 'content')
    use_cache = data.get('use_cache', False)

    if template_id:
        template_data = await AsyncPromptTemplateReader().get_template_by_identifier(template_id)
        if not template_data:
            raise TemplateNotFoundException(template_id)
    else:
        template_data = None

    kwargs = RequestValidator.optional_kwargs(data, 'temperature', 'top_p', 'presence_penalty', 'namecode')
    result = await get_llm_client().achat_with_template(
        user_input=content, template_id=template_id, template_data=template_data,
        use_cache=use_cache, **kwargs)

    response_data = {
        "success": result.get('success', False),
        "error": result.get('error'),
        "from_cache": result.get('from_cache', False),
        "template_used": result.get('template_used', False),
    }
    if result.get('template_used'):
        response_data["template_identifier"] = result.get('template_identifier')
        response_data["expected_format"] = result.get('expected_format', 'text')

    if result.get('success'):
        choices = (result.get('data', {}) or {}).get('choices', [])
        response_data["content"] = choices[0]['message']['content'] if choices else ""
    else:
        response_data["content"] = f"错误: {result.get('error', '未知错误')}"

    return response_data


encrypted_template_router.add_api_route(
    '/chat', template_chat, methods=['POST'], name='encrypted_template_chat',
)


@template_router.post('/list')
async def list_templates():
    """列出所有提示词模板及其基础元数据。"""
    try:
        templates = await AsyncPromptTemplateReader().list_templates()
        return {"success": True, "data": templates}
    except Exception as e:
        logger.error("模板列表查询失败: %s", e)
        return JSONResponse({"success": False, "error": "模板列表查询失败"}, status_code=500)


@template_router.post('/sync')
def sync_templates(request: Request):
    """强制将 MySQL 中的模板全量同步到 Redis。"""
    if not approved_manager_user(request):
        return JSONResponse({"success": False, "error": "未登录"}, status_code=401)
    try:
        ts = _template_service()
        count = ts.sync_to_redis()
        return {"success": True, "message": f"已同步 {count} 条模板到 Redis"}
    except Exception as e:
        logger.error("模板同步失败: %s", e)
        return JSONResponse({"success": False, "error": "模板同步失败"}, status_code=500)


@template_router.post('/sync-one')
async def sync_one_template(request: Request):
    """将单个 MySQL 模板更新到 Redis，不影响其他模板缓存。"""
    native = current_resources() is not None
    if not await call_service(aapproved_manager_user if native else approved_manager_user, request):
        return JSONResponse({"success": False, "error": "未登录"}, status_code=401)
    try:
        data = await request.json()
    except Exception:
        return JSONResponse({"success": False, "error": "模板标识符无效"}, status_code=400)
    identifier = data.get("identifier") if isinstance(data, dict) else None
    if not isinstance(identifier, str) or not identifier.strip():
        return JSONResponse({"success": False, "error": "模板标识符无效"}, status_code=400)
    identifier = identifier.strip()
    try:
        if native:
            await run_template_operation('sync_template_to_redis', identifier)
        else:
            await call_service(lambda: _template_service().sync_template_to_redis(identifier))
        return {"success": True, "message": f"已同步模板 {identifier} 到 Redis"}
    except ValueError as e:
        return JSONResponse({"success": False, "error": str(e)}, status_code=404)
    except Exception as e:
        logger.error("单个模板同步失败: identifier=%s, error=%s", identifier, e)
        return JSONResponse({"success": False, "error": "单个模板同步失败"}, status_code=500)

    
