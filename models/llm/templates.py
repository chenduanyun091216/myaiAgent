from models.llm.entities import PromptTemplate
import json
import logging

from client.orm_client import ORMClient
from client.redis_client import get_redis
from config import config


from sqlalchemy import select, insert, update, delete, bindparam, func


PromptTemplate_table = PromptTemplate.__table__

logger = logging.getLogger(__name__)

_TEMPLATE_PREFIX = config.TEMPLATE_CACHE_PREFIX
_TEMPLATE_CACHE_TTL = 3600


class PromptTemplateService:
    """提示词模板服务类，处理提示词模板的存储和检索"""

    def __init__(self, mysql_client=None):
        self.mysql_client = mysql_client or ORMClient()

    def _init_prompt_template_table(self):
        if not self.mysql_client.ensure_table_exists(PromptTemplate):
            raise RuntimeError("初始化业务表失败")

    def get_template_by_identifier(self, identifier: str):
        # MySQL is authoritative; stale or historical Redis copies cannot restore a template.
        sql = select(
            PromptTemplate_table.c.identifier,
            PromptTemplate_table.c.prompt,
            PromptTemplate_table.c.model,
            PromptTemplate_table.c.temperature,
            PromptTemplate_table.c.top_p,
            PromptTemplate_table.c.expected_response_format,
            PromptTemplate_table.c.created_by,
            PromptTemplate_table.c.updated_by,
        ).select_from(
            PromptTemplate_table,
        ).where(
            PromptTemplate_table.c.identifier == bindparam('p0'),
        ).limit(
            1,
        )
        result = self.mysql_client.execute_query(sql, (identifier,))
        if result is None:
            raise RuntimeError(self._mysql_error_message("查询提示词模板失败"))
        if result:
            template = result[0]
            if template['temperature'] is not None:
                template['temperature'] = float(template['temperature'])
            if template['top_p'] is not None:
                template['top_p'] = float(template['top_p'])
            if template.get('expected_response_format') is None:
                template['expected_response_format'] = 'text'
            return template
        logger.warning("查询模板结果为空: identifier=%s", identifier)
        return None

    def count_templates(self):
        rows = self.mysql_client.execute_query(
            select(func.count().label('total')).select_from(PromptTemplate_table),
        )
        if rows is None:
            raise RuntimeError(self._mysql_error_message('查询模板数量失败'))
        return int(rows[0]['total']) if rows else 0

    def list_templates(self):
        sql = select(
            PromptTemplate_table.c.identifier,
            PromptTemplate_table.c.prompt,
            PromptTemplate_table.c.model,
            PromptTemplate_table.c.temperature,
            PromptTemplate_table.c.top_p,
            PromptTemplate_table.c.expected_response_format,
            PromptTemplate_table.c.created_by,
            PromptTemplate_table.c.updated_by,
            PromptTemplate_table.c.created_at,
            PromptTemplate_table.c.updated_at,
        ).select_from(
            PromptTemplate_table,
        ).order_by(
            PromptTemplate_table.c.created_at.asc(),
            PromptTemplate_table.c.identifier.asc(),
        )
        result = self.mysql_client.execute_query(sql)
        if result is None:
            raise RuntimeError(self._mysql_error_message("查询模板列表失败"))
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

    def sync_template_to_redis(self, identifier: str, redis=None) -> bool:
        template = self.get_template_by_identifier(identifier)
        if not template:
            raise ValueError("模板不存在")

        key = f"{_TEMPLATE_PREFIX}{identifier}"
        value = json.dumps(template, ensure_ascii=False)
        redis = get_redis() if redis is None else redis
        if not redis.setex(key, _TEMPLATE_CACHE_TTL, value):
            raise RuntimeError("Redis 模板写入失败")
        if redis.get(key) != value:
            raise RuntimeError("Redis 模板写入后读回不一致")
        logger.info("模板同步完成: identifier=%s", identifier)
        return True

    def sync_to_redis(self) -> int:
        """从 MySQL 全量同步模板到 Redis（先清空旧缓存，保证与 MySQL 一致）"""
        redis = get_redis()

        sql = select(
            PromptTemplate_table.c.identifier,
            PromptTemplate_table.c.prompt,
            PromptTemplate_table.c.model,
            PromptTemplate_table.c.temperature,
            PromptTemplate_table.c.top_p,
            PromptTemplate_table.c.expected_response_format,
            PromptTemplate_table.c.created_by,
            PromptTemplate_table.c.updated_by,
        ).select_from(
            PromptTemplate_table,
        )
        result = self.mysql_client.execute_query(sql)
        if result is None:
            raise RuntimeError(self._mysql_error_message("读取 MySQL 模板失败"))

        # 清空 Redis 中所有旧的模板缓存
        cursor = 0
        while True:
            cursor, keys = redis.scan(cursor, match=f"{_TEMPLATE_PREFIX}*", count=config.CACHE_SCAN_COUNT)
            if keys:
                redis.delete(*keys)
            if cursor == 0:
                break

        if not result:
            return 0

        count = 0
        failed_identifiers = []
        for row in result:
            if row['temperature'] is not None:
                row['temperature'] = float(row['temperature'])
            if row['top_p'] is not None:
                row['top_p'] = float(row['top_p'])
            if row.get('expected_response_format') is None:
                row['expected_response_format'] = 'text'
            try:
                key = f"{_TEMPLATE_PREFIX}{row['identifier']}"
                value = json.dumps(row, ensure_ascii=False)
                if not redis.setex(key, _TEMPLATE_CACHE_TTL, value):
                    raise RuntimeError("redis.set 返回失败")
                if redis.get(key) != value:
                    raise RuntimeError("Redis 写入后读回不一致")
                count += 1
            except Exception as e:
                failed_identifiers.append(row.get('identifier'))
                logger.error("模板同步到 Redis 失败: identifier=%s, error=%s", row.get('identifier'), e)
        if failed_identifiers:
            raise RuntimeError(
                "模板同步不完整: 成功 %d/%d 条，失败 identifier=%s" %
                (count, len(result), failed_identifiers[:5])
            )
        logger.info("模板同步完成: 共 %d 条", count)
        return count

    def create_template(self, identifier, prompt, model=None, expected_response_format='text', temperature=None, top_p=None, created_by='__system__'):
        sql = insert(PromptTemplate_table).values(
            identifier=bindparam('p0'),
            prompt=bindparam('p1'),
            model=bindparam('p2'),
            temperature=bindparam('p3'),
            top_p=bindparam('p4'),
            expected_response_format=bindparam('p5'),
            created_by=bindparam('p6'),
            updated_by=bindparam('p6'),
        )
        if not self.mysql_client.execute_update(sql, (identifier, prompt, model or None, temperature, top_p, expected_response_format, created_by or '__system__')):
            if self._is_duplicate_identifier_error():
                raise ValueError("模板标识符不能重复")
            raise RuntimeError(self._mysql_error_message("新增提示词模板失败"))
        return True

    def update_template(self, identifier, prompt, model=None, expected_response_format='text', temperature=None, top_p=None, new_identifier=None, updated_by=None):
        new_identifier = (new_identifier or identifier).strip()
        sql = update(PromptTemplate_table).values(
            identifier=bindparam('p0'),
            prompt=bindparam('p1'),
            model=bindparam('p2'),
            temperature=bindparam('p3'),
            top_p=bindparam('p4'),
            expected_response_format=bindparam('p5'),
            **({'updated_by': bindparam('p7')} if updated_by else {}),
        ).where(
            PromptTemplate_table.c.identifier == bindparam('p6'),
        )
        self.mysql_client.execute_update(sql, (new_identifier, prompt, model or None, temperature, top_p, expected_response_format, identifier) + ((updated_by,) if updated_by else ()))
        if self.mysql_client.last_error:
            raise RuntimeError(self._mysql_error_message("编辑提示词模板失败"))
        if not self.get_template_by_identifier(new_identifier):
            raise RuntimeError("提示词模板不存在")
        self._invalidate_cache(identifier)
        if new_identifier != identifier:
            self._invalidate_cache(new_identifier)
        return True

    def delete_template(self, identifier):
        affected = self.mysql_client.execute_update(
            delete(PromptTemplate_table).where((PromptTemplate_table.c.identifier == bindparam('p0'))), (identifier,)
        )
        if not affected:
            raise RuntimeError("提示词模板不存在")
        self._invalidate_cache(identifier)
        return True

    @staticmethod
    def _invalidate_cache(identifier):
        try:
            get_redis().delete(f"{_TEMPLATE_PREFIX}{identifier}")
        except Exception:
            logger.warning("模板缓存清理失败: identifier=%s", identifier)

    def _mysql_error_message(self, prefix):
        error = getattr(self.mysql_client, 'last_error', None)
        if not error:
            return prefix
        return f"{prefix}: {error}"

    def _is_duplicate_identifier_error(self):
        error = getattr(self.mysql_client, 'last_error', None)
        error = getattr(error, 'orig', error)
        return 1062 in getattr(error, 'args', ()) or 'duplicate entry' in str(error).lower() or 'unique constraint failed: myai_prompt_templates.identifier' in str(error).lower()
