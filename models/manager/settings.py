"""Authoritative runtime settings; Redis copies are optional and expire."""

import json
import logging

from sqlalchemy import BigInteger, select
from sqlalchemy.dialects.mysql import LONGTEXT
from sqlalchemy.orm import Mapped, load_only, mapped_column
from sqlalchemy.types import Text

from client.redis_client import get_redis
from models.storage.database import Base, get_database, identifier_type, insert_missing

logger = logging.getLogger(__name__)


class RuntimeSetting(Base):
    __tablename__ = 'myai_runtime_config'
    key: Mapped[str] = mapped_column(identifier_type(191), primary_key=True)
    value_json: Mapped[str] = mapped_column(Text().with_variant(LONGTEXT(), 'mysql'))
    revision: Mapped[int] = mapped_column(BigInteger, default=0, server_default="0")


def load_setting(key, *, database=None, redis_getter=None):
    database = database or get_database()
    redis_getter = redis_getter or get_redis
    with database.transaction() as session:
        row = session.scalar(select(RuntimeSetting).options(load_only(RuntimeSetting.revision)).where(RuntimeSetting.key == key))
        revision = row.revision if row else None
    if revision is None:
        return {}
    cache_key = 'myai:cache:settings:' + key
    try:
        cached = json.loads(redis_getter().get(cache_key) or 'null')
        if isinstance(cached, dict) and cached.get('revision') == revision and isinstance(cached.get('value'), dict):
            return cached['value']
    except Exception:
        pass
    with database.transaction() as session:
        row = session.get(RuntimeSetting, key)
        if row is None:
            return {}
        value = json.loads(row.value_json)
        revision = row.revision
    try:
        redis_getter().setex(cache_key, 60, json.dumps({'revision': revision, 'value': value}, ensure_ascii=False))
    except Exception:
        pass
    return value


def get_or_create_setting(key, factory):
    """Create one durable setting value while holding the row lock."""
    with get_database().transaction() as session:
        insert_missing(session, RuntimeSetting, {'key': key, 'value_json': '{}', 'revision': 0})
        row = session.scalar(select(RuntimeSetting).where(RuntimeSetting.key == key).with_for_update())
        value = json.loads(row.value_json)
        if not value:
            value = factory()
            row.value_json = json.dumps(value, ensure_ascii=False)
            row.revision += 1
        return value


def save_setting(key, value, redis_getter=None, *, defaults=None, normalize=None, database=None):
    # Create then lock the row so concurrent first edits cannot lose fields.
    with (database or get_database()).transaction() as session:
        insert_missing(session, RuntimeSetting, {'key': key, 'value_json': '{}', 'revision': 0})
        row = session.scalar(select(RuntimeSetting).where(RuntimeSetting.key == key).with_for_update())
        current = {**(defaults or {}), **json.loads(row.value_json)}
        if normalize:
            current = normalize(current, value)
        else:
            current.update(value)
        row.value_json = json.dumps(current, ensure_ascii=False)
        row.revision += 1
    try:
        (redis_getter or get_redis)().setex('myai:cache:settings:' + key, 60,
                                        json.dumps({'revision': row.revision, 'value': current}, ensure_ascii=False))
    except Exception:
        logger.warning('运行配置缓存更新失败，MySQL 已保存')
    return current
