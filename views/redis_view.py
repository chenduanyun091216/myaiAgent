import json
import re

from fastapi import APIRouter, Request
from utils.async_boundary import await_complete, call_service

from client.async_resources import current_resources
from client.redis_client import get_async_redis, get_redis
from models.exceptions import InvalidRequestException
from models.vector.service import VectorService
from utils.request_validator import RequestValidator
from utils.manager_auth import aapproved_manager_user
from fastapi.responses import JSONResponse

redis_router = APIRouter(prefix='/myai/apijson/redis')
_REDIS_KEY_RE = re.compile(r'^[A-Za-z0-9_:\-.]+$')


def _redis_key(data):
    value = RequestValidator.required_str(data, 'key')
    if not _REDIS_KEY_RE.fullmatch(value):
        raise InvalidRequestException("key 只能包含字母、数字、下划线、冒号、点和中划线")
    return 'myai:tool:' + value


async def _redis_connection():
    if current_resources() is not None:
        return await get_async_redis()
    return await call_service(get_redis)


async def _redis_command(command, *args):
    if current_resources() is not None:
        return await command(*args)
    return await call_service(command, *args)


async def _redis_value(redis, key):
    key_type = await _redis_command(redis.type, key)
    if key_type == "none":
        return key_type, None
    if key_type == "string":
        return key_type, await _redis_command(redis.get, key)
    if key_type == "list":
        return key_type, await _redis_command(redis.lrange, key, 0, -1)
    if key_type == "set":
        return key_type, sorted(await _redis_command(redis.smembers, key))
    if key_type == "hash":
        return key_type, await _redis_command(redis.hgetall, key)
    raise InvalidRequestException(f"暂不支持读取 Redis 类型: {key_type}")


async def _save_redis_value(key, value, value_type, mode):
    redis = await _redis_connection()
    if mode == 'overwrite':
        await _redis_command(redis.delete, key)
    if value_type == 'string':
        if mode == 'append':
            raise InvalidRequestException("string 类型不支持 append")
        await _redis_command(redis.set, key, value if isinstance(value, str) else json.dumps(value, ensure_ascii=False))
    else:
        values = value if isinstance(value, list) else [value]
        values = [str(item).strip() for item in values if str(item).strip()]
        if not values:
            raise InvalidRequestException("value 不能为空")
        if value_type == 'list':
            await _redis_command(redis.rpush, key, *values)
        else:
            await _redis_command(redis.sadd, key, *values)
    return await _redis_value(redis, key)


@redis_router.post('/key/get')
async def get_key(request: Request):
    """查看 Redis key 的类型和值。"""
    user = await aapproved_manager_user(request)
    if not user or not user.get('is_admin'):
        return JSONResponse({'error': '只有管理员可使用 Redis 工具'}, status_code=403)
    data = await RequestValidator.json_body(request)
    key = _redis_key(data)
    key_type, value = await _redis_value(await _redis_connection(), key)
    return {
        "success": True,
        "key": key,
        "type": key_type,
        "exists": key_type != "none",
        "value": value,
    }


@redis_router.post('/key/set')
async def set_key(request: Request):
    """新增或更新 Redis key-value。"""
    user = await aapproved_manager_user(request)
    if not user or not user.get('is_admin'):
        return JSONResponse({'error': '只有管理员可使用 Redis 工具'}, status_code=403)
    data = await RequestValidator.json_body(request)
    key = _redis_key(data)
    value = RequestValidator.required_field(data, 'value')
    value_type = str(data.get('type', 'string')).strip().lower()
    mode = str(data.get('mode', 'overwrite')).strip().lower()
    if value_type not in ('string', 'list', 'set'):
        raise InvalidRequestException("type 只支持 string、list、set")
    if mode not in ('overwrite', 'append'):
        raise InvalidRequestException("mode 只支持 overwrite 或 append")

    key_type, saved_value = await await_complete(_save_redis_value(key, value, value_type, mode))
    return {
        "success": True,
        "key": key,
        "type": key_type,
        "mode": mode,
        "value": saved_value,
    }


@redis_router.post('/prepare_string')
async def prepare_string(request: Request):
    """
    将某个 collection 的文档字段拼接成单段文本并保存到 MySQL（接口路径保留）。

    接口地址:
        POST /myai/apijson/redis/prepare_string
        Content-Type: application/json

    功能:
        从 source_table（默认 myai_vector_documents）读取 collection_name 对应的记录，
        按 document_fields 提取每行内容并以换行符拼接；document_format 生成顶部
        格式说明；最终文本保存到 MySQL，Redis 仅保存短期缓存。

    请求参数:
        source_table: string，可选，默认 "myai_vector_documents"。来源表名。
        collection_name: string，必填。过滤条件，同时作为知识标识。
        document_format: string，必填。格式说明，拼接到文本首行。
        document_fields: string | string[] | object，必填。string 表示读取单个字段；
            列表/对象形式与 chromadb prepare 一致。

    请求示例:
        {
          "source_table": "myai_vector_documents",
          "collection_name": "110017_columns",
          "document_format": "指标名称|指标类型|指标字段|指标枚举值",
          "document_fields": "document"
        }

    响应示例:
        {
          "success": true,
          "key": "110017_columns",
          "rows": 3,
          "bytes": 136,
          "text": "格式为`指标名称|指标类型|指标字段|指标枚举值`，值如下：\\n不满意工单数|double|bmygds|\\n……"
        }
    """
    user = await aapproved_manager_user(request)
    if not user or not user.get('is_admin'):
        return JSONResponse({'error': '只有管理员可使用 Redis 工具'}, status_code=403)
    data = await RequestValidator.json_body(request)
    def prepare():
        from client.mysql_client import MySQLClient
        from models.manager.connections import resolve_data_source
        from models.storage.business_sql import require_table

        if not data.get('data_source_id') and data.get('source_table') in (None, '', 'myai_vector_documents'):
            return VectorService().prepare_string_to_redis(data)
        try:
            source = resolve_data_source(data.get('data_source_id'), user=user, purpose='vector')
            require_table(data.get('source_table'), source)
        except (ValueError, PermissionError) as exc:
            raise InvalidRequestException(str(exc)) from None
        with MySQLClient.for_source(source) as mysql:
            return VectorService(mysql_client=mysql).prepare_string_to_redis(data)

    result = await call_service(prepare)
    return {
        "success": True,
        "key": result["key"],
        "rows": result["rows"],
        "bytes": result["bytes"],
        "text": result["text"],
    }
