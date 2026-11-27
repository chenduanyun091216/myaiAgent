"""Public facade for vector staging, ChromaDB and durable knowledge synchronization."""

from client.chromadb_client import get_chroma_db
from client.mysql_client import MySQLClient
from client.orm_client import ORMClient
from config import config
from models.exceptions import InvalidRequestException
from models.vector.chroma import VectorChromaMixin
from models.vector.core import (
    _REDIS_KEY_RE,
    _SYNC_BATCH_SIZE,
    _chunks,
)
from models.vector.documents import VectorDocumentsMixin
from models.vector.field_mapping import (
    build_document,
    build_source_sql,
    document_fields,
    field_list,
    metadata_fields,
    optional_name,
    required_name,
    required_value,
    safe_name,
    validate_row_fields,
    validate_target_value,
    _document_field_map,
    _SAFE_NAME_RE,
    _select_sql,
)
from models.vector.importer import VectorImportMixin
from models.vector.redis import VectorRedisMixin
from models.vector.rollback import VectorRollbackMixin
from models.vector.core import VectorCoreMixin


class VectorService(
    VectorImportMixin,
    VectorChromaMixin,
    VectorRedisMixin,
    VectorDocumentsMixin,
    VectorRollbackMixin,
    VectorCoreMixin,
):
    """myai_vector_documents 生成与同步服务。"""

    def __init__(self, mysql_client=None, redis_client=None, orm_client=None):
        self.mysql_client = mysql_client or MySQLClient()
        self.orm = orm_client or ORMClient()
        self.redis_client = redis_client

    def sync(self, collection_name=None, mode="upsert", ids=None):
        # Preserve the historic service-module injection point for Chroma clients.
        from models.vector import chroma as chroma_module
        chroma_module.get_chroma_db = get_chroma_db
        return super().sync(collection_name, mode, ids)

    _build_source_sql = staticmethod(build_source_sql)
    _select_sql = staticmethod(_select_sql)
    _metadata_fields = staticmethod(metadata_fields)
    _document_fields = staticmethod(document_fields)
    _document_field_map = staticmethod(_document_field_map)
    _field_list = staticmethod(field_list)
    _required_name = staticmethod(required_name)
    _optional_name = staticmethod(optional_name)
    _safe_name = staticmethod(safe_name)
    _validate_row_fields = staticmethod(validate_row_fields)
    _required_value = staticmethod(required_value)
    _validate_target_value = staticmethod(validate_target_value)
    _build_document = staticmethod(build_document)
