"""Vector staging-table listing and deletion operations."""

import json
import logging

from models.exceptions import InvalidRequestException


from sqlalchemy import select, delete, bindparam
from models.vector.entities import VectorDocument


VectorDocument_table = VectorDocument.__table__

logger = logging.getLogger(__name__)


class VectorDocumentsMixin:
    def list_documents(self, collection_name=None):
        self._init_table()
        if collection_name:
            collection_name = self._safe_name(
                str(collection_name).strip(),
                'collection_name',
            )
            rows = self.orm.execute_query(
                select(VectorDocument_table.c.id, VectorDocument_table.c.collection_name, VectorDocument_table.c.document, VectorDocument_table.c.metadata).select_from(VectorDocument_table).where((VectorDocument_table.c.collection_name == bindparam('p0'))).order_by(VectorDocument_table.c.id.asc()),
                (collection_name,),
            )
        else:
            rows = self.orm.execute_query(
                select(VectorDocument_table.c.id, VectorDocument_table.c.collection_name, VectorDocument_table.c.document, VectorDocument_table.c.metadata).select_from(VectorDocument_table).order_by(VectorDocument_table.c.collection_name.asc(), VectorDocument_table.c.id.asc())
            )
        if rows is None:
            raise InvalidRequestException(
                self._mysql_error_message("读取 myai_vector_documents 失败")
            )
        documents = []
        for row in rows:
            metadata = {}
            if row.get("metadata"):
                try:
                    metadata = json.loads(row["metadata"])
                except (json.JSONDecodeError, TypeError):
                    logger.warning("metadata JSON 解析失败: id=%s", row["id"])
            if not isinstance(metadata, dict):
                metadata = {}
            documents.append({
                "id": str(row["id"]),
                "collection_name": str(row["collection_name"]),
                "document": str(row["document"]),
                "metadata": metadata,
            })
        return documents

    def list_collection_names(self):
        self._init_table()
        rows = self.orm.execute_query(
            select(VectorDocument_table.c.collection_name).select_from(VectorDocument_table).order_by(VectorDocument_table.c.collection_name.asc()).distinct()
        )
        if rows is None:
            raise InvalidRequestException(
                self._mysql_error_message("读取 myai_vector_documents collection_name 失败")
            )
        return [str(row["collection_name"]) for row in rows if row.get("collection_name")]

    def delete_documents(self, collection_name, ids):
        """删除指定 collection 中与 Chroma 文档同 ID 的中间表记录。"""
        self._init_table()
        collection_name = self._safe_name(str(collection_name or '').strip(), 'collection_name')
        if not isinstance(ids, list) or not ids:
            raise InvalidRequestException("id 必须是非空列表")
        values = []
        for item in ids:
            value = str(item or '').strip()
            if not value:
                raise InvalidRequestException("id 列表元素不能为空")
            self._validate_target_value(value, 'id')
            values.append(value)
        affected = self.orm.execute_update(delete(VectorDocument_table).where(VectorDocument_table.c.collection_name == collection_name, VectorDocument_table.c.id.in_(values)))
        if not affected and self.orm.last_error:
            raise InvalidRequestException(self._mysql_error_message("删除 myai_vector_documents 失败"))
        return int(affected or 0)


