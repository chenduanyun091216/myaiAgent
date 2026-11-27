"""ChromaDB synchronization and verification."""

from sqlalchemy import select
from models.vector.entities import VectorDocument

import json
import logging

from client.chromadb_client import get_chroma_db
from models.exceptions import InvalidRequestException
from models.vector.core import _SYNC_BATCH_SIZE

logger = logging.getLogger(__name__)


class VectorChromaMixin:
    def sync(self, collection_name=None, mode="upsert", ids=None):
        """将 myai_vector_documents 表数据同步到 ChromaDB。

        ids: 可选，列表（对应接口入参 id）。传入后只同步（更新/覆盖）这些 id
             对应的记录，避免每次调用都全量重复同步；不传则保持原有行为。
             与 collection_name 为 AND 关系；传 id 时 mode 仅支持 upsert。
        """
        if mode not in ("upsert", "overwrite"):
            raise InvalidRequestException("mode 只支持 upsert 或 overwrite")
        if ids is not None and mode == "overwrite":
            raise InvalidRequestException(
                "传 id 时 mode 只能使用 upsert（overwrite 会清空整个 collection，与只同步指定 id 冲突）"
            )
        self._init_table()

        conditions = []
        params = []
        if collection_name:
            conditions.append(VectorDocument.__table__.c.collection_name == collection_name)
        if ids is not None:
            if not isinstance(ids, list) or not ids:
                raise InvalidRequestException("id 必须是非空列表")
            id_values = []
            for item in ids:
                if item is None:
                    raise InvalidRequestException("id 列表元素不能为空")
                value = str(item).strip()
                if not value:
                    raise InvalidRequestException("id 列表元素不能为空")
                self._validate_target_value(value, 'id')
                id_values.append(value)
            conditions.append(VectorDocument.__table__.c.id.in_(id_values))

        rows = self.orm.execute_query(select(*VectorDocument.__table__.c).where(*conditions))

        if rows is None:
            raise InvalidRequestException(self._mysql_error_message("读取 myai_vector_documents 失败"))
        if not rows:
            return {"synced": 0, "collections": []}

        from models.rag.scope import ABAO_COLLECTION_PREFIX, PUBLIC_COLLECTIONS

        rows = [row for row in rows if not row["collection_name"].lower().startswith(ABAO_COLLECTION_PREFIX)]
        if any(row["collection_name"] in PUBLIC_COLLECTIONS for row in rows):
            raise InvalidRequestException("请通过知识库维护该集合")
        groups = {}
        for row in rows:
            cn = row['collection_name']
            if cn not in groups:
                groups[cn] = {'documents': [], 'ids': [], 'metadatas': []}

            meta_str = row.get('metadata')
            metadata = {}
            if meta_str:
                try:
                    metadata = json.loads(meta_str)
                except (json.JSONDecodeError, TypeError):
                    logger.warning("metadata JSON 解析失败: id=%s", row['id'])
            if not isinstance(metadata, dict):
                logger.warning("metadata 不是 JSON 对象: id=%s", row['id'])
                metadata = {}
            if not metadata:
                metadata = {"_source": "myai_vector_documents"}

            groups[cn]['documents'].append(row['document'])
            groups[cn]['ids'].append(str(row['id']))
            groups[cn]['metadatas'].append(metadata)

        total = 0
        snapshots = {}
        touched = []
        try:
            for cn, batch in groups.items():
                chroma = get_chroma_db(cn)
                if mode == "overwrite":
                    snapshots[cn] = self._snapshot_collection(chroma)
                else:
                    snapshots[cn] = self._snapshot_collection(chroma, batch['ids'])

            for cn, batch in groups.items():
                chroma = get_chroma_db(cn)
                touched.append(cn)
                if mode == "overwrite":
                    chroma.delete_all_documents()
                for start in range(0, len(batch['ids']), _SYNC_BATCH_SIZE):
                    id_batch = batch['ids'][start:start + _SYNC_BATCH_SIZE]
                    if mode == "upsert":
                        chroma.delete_documents_by_ids(id_batch)
                    chroma.add_documents(
                        batch['documents'][start:start + _SYNC_BATCH_SIZE],
                        id_batch,
                        batch['metadatas'][start:start + _SYNC_BATCH_SIZE],
                    )
                self._validate_synced_documents(chroma, batch, cn)
                total += len(batch['documents'])
                logger.info("同步完成: collection=%s, 条数=%d", cn, len(batch['documents']))
        except Exception:
            logger.exception("同步失败，开始回滚 ChromaDB 数据")
            for cn in reversed(touched):
                chroma = get_chroma_db(cn)
                if mode == "overwrite":
                    self._restore_collection(chroma, snapshots[cn])
                else:
                    self._restore_upsert(chroma, groups[cn]['ids'], snapshots[cn])
            raise

        return {
            "synced": total,
            "collections": list(groups.keys()),
            "source_table": "myai_vector_documents",
        }


