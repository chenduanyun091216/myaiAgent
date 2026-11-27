from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from models.cache.service import CacheService
from config import config
from utils.request_validator import RequestValidator

cache_router = APIRouter(prefix='/myai/apijson/cache')


@cache_router.post('/delete')
async def delete_cache(request: Request):
    """删除指定 request_hash 对应的缓存记录。"""
    data = await RequestValidator.json_body(request, allow_empty=True)
    request_hash = RequestValidator.required_str(data, 'request_hash', "缺少 request_hash 参数")
    cs = CacheService()
    if await cs.adelete_cache(request_hash):
        return {"success": True, "message": f"缓存已删除: {request_hash[:16]}..."}
    return JSONResponse({"success": False, "error": "缓存删除失败或不存在"}, status_code=404)


@cache_router.post('/clear')
async def clear_all_cache():
    """清空 Redis 中全部 LLM 缓存。"""
    cs = CacheService()
    count = await cs.aclear_all_cache()
    return {"success": True, "message": f"已清空 {count} 条缓存"}


@cache_router.post('/get')
async def get_cache(request: Request):
    """查询指定缓存是否存在，并返回完整缓存内容。"""
    data = await RequestValidator.json_body(request, allow_empty=True)
    request_hash = RequestValidator.required_str(data, 'request_hash', "缺少 request_hash 参数")
    cs = CacheService()
    cached = await cs.aget_cache(request_hash)
    if cached:
        return {"success": True, "exists": True, "data": cached}
    return {"success": True, "exists": False}


@cache_router.post('/list')
async def list_cache(request: Request):
    """分页列出所有缓存记录，按缓存时间倒序。"""
    data = await RequestValidator.json_body(request, allow_empty=True)
    page_num = RequestValidator.bounded_int(data, 'page', 1, min_value=1)
    page_size = RequestValidator.bounded_int(
        data, 'page_size', config.CACHE_LIST_DEFAULT_PAGE_SIZE,
        min_value=1, max_value=config.CACHE_LIST_MAX_PAGE_SIZE,
    )
    cs = CacheService()
    records, total = await cs.alist_cache(page_num, page_size)
    return {
        "success": True,
        "data": records,
        "total": total,
        "page": page_num,
        "page_size": page_size,
    }
