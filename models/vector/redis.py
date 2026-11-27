"""Durable knowledge synchronization and text preparation."""

from models.vector.knowledge import KnowledgeRepository
from sqlalchemy import select
from models.vector.entities import VectorDocument

import json
import logging

from models.exceptions import InvalidRequestException
from models.vector.core import _REDIS_KEY_RE

logger = logging.getLogger(__name__)


class VectorRedisMixin:
    def sync_to_redis(self, collection_name=None, mode="upsert"):
        if mode not in ("upsert", "overwrite"):
            raise InvalidRequestException("mode 只支持 upsert 或 overwrite")
        documents = self.list_documents(collection_name)
        groups = {}
        for document in documents:
            groups.setdefault(document["collection_name"], []).append({
                "id": document["id"],
                "document": document["document"],
                "metadata": document["metadata"],
            })
        repository = KnowledgeRepository(self.orm.storage, self.redis_client)
        total = 0
        for target_collection, items in groups.items():
            repository.save(target_collection, json.dumps(items, ensure_ascii=False), merge=mode == 'upsert')
            total += len(items)
        return {
            "synced": total,
            "collections": list(groups.keys()),
            "source_table": "myai_vector_documents",
            "storage": "mysql",
        }

    def prepare_string_to_redis(self, data):
        """
        将某个 collection 的文档字段按换行拼接成单段文本并保存到 MySQL。

        从 source_table（默认 myai_vector_documents）读取 collection_name 对应的记录，
        按 document_fields 提取每行内容并以换行符拼接；document_format 用于生成
        顶部格式说明；最终文本保存在 MySQL，以 collection_name 标识；Redis 仅保存短期副本。

        请求参数:
            source_table: string，可选，默认 "myai_vector_documents"。来源表名，只允许字母、数字、下划线。
            collection_name: string，必填。过滤条件，同时作为知识标识。
            document_format: string，必填。格式说明，拼接到文本首行。
            document_fields: string | string[] | object，必填。
                string 表示读取单个字段；列表/对象形式与 chromadb prepare 一致。
        """
        collection_name = str(data.get('collection_name', '')).strip()
        if not collection_name:
            raise InvalidRequestException("缺少 collection_name")
        if not _REDIS_KEY_RE.fullmatch(collection_name):
            raise InvalidRequestException(
                "collection_name 只能包含字母、数字、下划线、冒号、点和中划线"
            )

        document_format = str(data.get('document_format', '')).strip()
        if not document_format:
            raise InvalidRequestException("缺少 document_format")

        source_table = str(data.get('source_table', 'myai_vector_documents')).strip()
        if not source_table:
            source_table = 'myai_vector_documents'
        source_table = self._safe_name(source_table, 'source_table')
        if source_table == 'myai_vector_documents' and not data.get('data_source_id'):
            self._init_table()

        document_field = data.get('document_fields')
        if document_field is None:
            raise InvalidRequestException("缺少 document_fields")
        if isinstance(document_field, str):
            document_field = document_field.strip()
            if not document_field:
                raise InvalidRequestException("document_fields 不能为空")
            document_fields = [
                (self._safe_name(document_field, 'document_fields'), document_field)
            ]
        else:
            document_fields = self._document_fields(document_field)

        if source_table == 'myai_vector_documents' and not data.get('data_source_id'):
            rows = self.orm.execute_query(select(*VectorDocument.__table__.c).where(VectorDocument.collection_name == collection_name).order_by(VectorDocument.id))
        else:
            rows = self.mysql_client.execute_query(
                f"SELECT * FROM `{source_table}` WHERE collection_name = %s ORDER BY id",
                (collection_name,),
            )
        if rows is None:
            raise InvalidRequestException(self._mysql_error_message("读取源数据失败"))
        if rows:
            self._validate_row_fields(
                rows[0],
                [field for field, _ in document_fields],
            )

        lines = []
        for row in rows:
            document = self._build_document(row, document_fields)
            if document:
                lines.append(document)

        text = f"格式为`{document_format}`，值如下：\n" + "\n".join(lines)

        knowledge_id = f"{data['data_source_id']}:{collection_name}" if data.get("data_source_id") else collection_name
        KnowledgeRepository(self.orm.storage, self.redis_client).save(knowledge_id, text)
        return {
            "key": knowledge_id,
            "storage": "mysql",
            "rows": len(lines),
            "bytes": len(text.encode("utf-8")),
            "text": text,
        }


