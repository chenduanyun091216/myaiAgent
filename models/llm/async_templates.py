"""Native online template reads and writes."""
import logging
from sqlalchemy import select, bindparam, func
from sqlalchemy.util.concurrency import await_only
from client.orm_client import AsyncORMClient, ORMClient
from client.redis_client import get_async_redis
from client.async_redis_bridge import RedisBridge
from models.storage.async_operation import run_orm_operation
from models.storage.database import get_async_database
from models.llm.templates import PromptTemplate_table, PromptTemplateService, _TEMPLATE_PREFIX

logger = logging.getLogger(__name__)


class AsyncPromptTemplateReader:

    def __init__(self, client=None):
        self.mysql_client = client or AsyncORMClient(get_async_database())

    async def get_template_by_identifier(self, identifier: str):
        sql = select(PromptTemplate_table.c.identifier, PromptTemplate_table.c.prompt, PromptTemplate_table.c.model, PromptTemplate_table.c.temperature, PromptTemplate_table.c.top_p, PromptTemplate_table.c.expected_response_format, PromptTemplate_table.c.created_by, PromptTemplate_table.c.updated_by).select_from(PromptTemplate_table).where(PromptTemplate_table.c.identifier == bindparam('p0')).limit(1)
        result = await self.mysql_client.execute_query(sql, (identifier,))
        if result is None:
            raise RuntimeError('查询提示词模板失败')
        if result:
            template = result[0]
            if template['temperature'] is not None:
                template['temperature'] = float(template['temperature'])
            if template['top_p'] is not None:
                template['top_p'] = float(template['top_p'])
            if template.get('expected_response_format') is None:
                template['expected_response_format'] = 'text'
            return template
        logger.warning('查询模板结果为空')
        return None

    async def count_templates(self):
        rows = await self.mysql_client.execute_query(select(func.count().label('total')).select_from(PromptTemplate_table))
        if rows is None:
            raise RuntimeError('查询模板数量失败')
        return int(rows[0]['total']) if rows else 0

    async def list_templates(self):
        sql = select(PromptTemplate_table.c.identifier, PromptTemplate_table.c.prompt, PromptTemplate_table.c.model, PromptTemplate_table.c.temperature, PromptTemplate_table.c.top_p, PromptTemplate_table.c.expected_response_format, PromptTemplate_table.c.created_by, PromptTemplate_table.c.updated_by, PromptTemplate_table.c.created_at, PromptTemplate_table.c.updated_at).select_from(PromptTemplate_table).order_by(PromptTemplate_table.c.created_at.asc(), PromptTemplate_table.c.identifier.asc())
        result = await self.mysql_client.execute_query(sql)
        if result is None:
            raise RuntimeError('查询模板列表失败')
        if not result:
            return []
        templates = []
        for row in result:
            if row['temperature'] is not None:
                row['temperature'] = float(row['temperature'])
            if row['top_p'] is not None:
                row['top_p'] = float(row['top_p'])
            if row.get('expected_response_format') is None:
                row['expected_response_format'] = 'text'
            if isinstance(row.get('created_at'), bytes):
                row['created_at'] = row['created_at'].decode('utf-8')
            if isinstance(row.get('updated_at'), bytes):
                row['updated_at'] = row['updated_at'].decode('utf-8')
            templates.append(row)
        return templates


class _NativePromptTemplateService(PromptTemplateService):
    def sync_template_to_redis(self, identifier):
        return super().sync_template_to_redis(identifier, redis=RedisBridge())


    @staticmethod
    def _invalidate_cache(identifier):
        async def invalidate():
            await (await get_async_redis()).delete(f"{_TEMPLATE_PREFIX}{identifier}")

        try:
            await_only(invalidate())
        except Exception:
            logger.warning("模板缓存清理失败: identifier=%s", identifier)


async def run_template_operation(method, *args, **kwargs):
    return await run_orm_operation(get_async_database(), lambda storage:
        getattr(_NativePromptTemplateService(ORMClient(storage)), method)(*args, **kwargs))
