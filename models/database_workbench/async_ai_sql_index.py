"""Online index operations use native SQL/Redis; Chroma stays isolated."""
from sqlalchemy.util.concurrency import await_only

from client.async_mysql_bridge import MySQLBridge
from client.async_mysql_client import get_async_mysql_client
from client.async_redis_bridge import RedisBridge
from client.orm_client import ORMClient
from models.database_workbench.ai_sql_index import AiSqlSchemaIndex
from models.database_workbench.service import DatabaseWorkbenchService
from models.storage.async_operation import run_orm_operation
from models.storage.database import get_async_database
from utils.async_boundary import call_service


class _VectorBridge:
    def __init__(self, collection):
        self.collection = collection

    def get(self, **kwargs):
        return await_only(call_service(self.collection.get, **kwargs))

    def query(self, **kwargs):
        return await_only(call_service(self.collection.query, **kwargs))

    def upsert(self, **kwargs):
        return await_only(call_service(self.collection.upsert, **kwargs))

    def delete(self, **kwargs):
        return await_only(call_service(self.collection.delete, **kwargs))


class _NativeIndex(AiSqlSchemaIndex):
    def _vector(self, database):
        collection = await_only(call_service(super()._vector, database))
        return _VectorBridge(collection)


async def with_index(database, operation, *, vector_provider=None):
    database = DatabaseWorkbenchService._database(database)
    mysql = await get_async_mysql_client()

    def execute(storage):
        source = DatabaseWorkbenchService(mysql_client=MySQLBridge(mysql), orm_client=ORMClient(storage))
        redis = RedisBridge()
        index = _NativeIndex(source.ai_sql_schema, redis_client=redis, vector_provider=vector_provider)
        return operation(source, index, redis)

    return await run_orm_operation(get_async_database(), execute)


class AsyncAiSqlSchemaIndex:
    _status_payload = staticmethod(AiSqlSchemaIndex._status_payload)

    async def get_status(self, database, check_freshness=True):
        return await with_index(database, lambda source, index, redis: index.get_status(database, check_freshness))

    async def claim_build(self, database, force=False):
        return await with_index(database, lambda source, index, redis: index.claim_build(database, force))

    async def begin_refresh(self, database, reason='用户请求刷新 AI SQL 元数据', cooldown_seconds=30):
        return await with_index(database, lambda source, index, redis: index.begin_refresh(database, reason, cooldown_seconds))

    async def abandon_claim(self, database, token):
        return await with_index(database, lambda source, index, redis: index.abandon_claim(database, token))

    async def refresh_object(self, database, name, old_name=None):
        return await with_index(database, lambda source, index, redis: index.refresh_object(database, name, old_name))

    def build_claimed(self, database, token, epoch):
        # This is intentionally a synchronous background entry. It constructs
        # fresh background dependencies and captures no Web resources.
        return AiSqlSchemaIndex(DatabaseWorkbenchService().ai_sql_schema).build_claimed(database, token, epoch)
