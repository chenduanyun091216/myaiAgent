"""Shared vector document table constants and validation helpers."""

from models.vector.entities import VectorDocument

import logging
import re

from config import config
from models.exceptions import InvalidRequestException

logger = logging.getLogger(__name__)
_REDIS_KEY_RE = re.compile(r'^[A-Za-z0-9_:\-.]+$')
_SYNC_BATCH_SIZE = config.VECTOR_SYNC_BATCH_SIZE


def _chunks(items, size=_SYNC_BATCH_SIZE):
    for index in range(0, len(items), size):
        yield items[index:index + size]


class VectorCoreMixin:
    def _init_table(self):
        if not self.orm.ensure_table_exists(VectorDocument):
            raise RuntimeError("初始化业务表失败")

    def _mysql_error_message(self, prefix):
        error = getattr(self.mysql_client, 'last_error', None)
        return f"{prefix}: {error}" if error else prefix

