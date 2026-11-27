"""Durable prepared knowledge; Redis holds only an expiring copy."""
import json
import logging

from sqlalchemy import BigInteger, Text, select
from sqlalchemy.dialects.mysql import LONGTEXT
from sqlalchemy.orm import mapped_column, load_only
from client.redis_client import get_redis
from models.storage.database import Base, get_database, identifier_type, insert_missing

logger = logging.getLogger(__name__)


class KnowledgePayload(Base):
    __tablename__ = 'myai_knowledge_payload'
    collection_name = mapped_column(identifier_type(191), primary_key=True)
    payload = mapped_column(Text().with_variant(LONGTEXT(), 'mysql'), nullable=False)
    revision = mapped_column(BigInteger, nullable=False, default=0)


class KnowledgeRepository:
    def __init__(self, database=None, redis_client=None):
        self.database = database
        self.redis_client = redis_client

    @property
    def storage(self):
        return self.database or get_database()

    def read(self, name):
        # MySQL is authoritative, including the absence of a record.
        with self.storage.transaction() as session:
            row = session.scalar(select(KnowledgePayload).options(load_only(KnowledgePayload.revision)).where(KnowledgePayload.collection_name == name))
            if row is None:
                return None
            cache_key = 'myai:cache:knowledge:' + name
            try:
                redis = self.redis_client or get_redis()
                cached = json.loads(redis.get(cache_key) or 'null')
                if isinstance(cached, dict) and cached.get('revision') == row.revision and isinstance(cached.get('payload'), str):
                    return cached['payload']
            except Exception:
                pass
            return row.payload

    def save(self, name, payload, merge=False):
        with self.storage.transaction() as session:
            insert_missing(session, KnowledgePayload, {'collection_name': name, 'payload': '', 'revision': 0})
            row = session.scalar(select(KnowledgePayload).where(KnowledgePayload.collection_name == name).with_for_update())
            if merge:
                existing = json.loads(row.payload or '[]')
                if not isinstance(existing, list):
                    raise ValueError('知识文档不能与文本混合，请使用覆盖模式')
                documents = {str(item['id']): item for item in existing if isinstance(item, dict) and item.get('id') is not None}
                documents.update({str(item['id']): item for item in json.loads(payload)})
                payload = json.dumps(list(documents.values()), ensure_ascii=False)
            row.payload = payload
            row.revision += 1
        try:
            redis = self.redis_client or get_redis()
            redis.setex('myai:cache:knowledge:' + name, 600, json.dumps({'revision': row.revision, 'payload': payload}, ensure_ascii=False))
        except Exception:
            logger.warning('知识缓存更新失败，MySQL 已保存')
        return payload
