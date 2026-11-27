"""Native MySQL execution with unchanged SQL policy and audit boundaries."""
from client.async_mysql_bridge import MySQLBridge
from client.async_mysql_client import get_async_mysql_client
from client.orm_client import ORMClient
from common_tools.async_query_cancellation import AsyncSqlQueryCancellation
from common_tools.service import CommonToolsService, _SQL_DEFAULT_PAGE_SIZE
from models.storage.async_operation import run_orm_operation
from models.storage.database import get_async_database


async def execute_database(username, is_admin, database_name, sql, confirm_write=False, page=1, include_total=False, query_id=None, *, page_count=1, page_size=_SQL_DEFAULT_PAGE_SIZE, client=None):
    if str(database_name or '').strip().lower() != 'mysql':
        raise ValueError('Native SQL execution only supports MySQL')
    client = client or await get_async_mysql_client()

    def execute(storage):
        # File storage dependencies are deliberately inert: this audited method
        # only uses MySQL, ORM audit writes and pure SQL/JSON processing.
        service = CommonToolsService(mysql_client=MySQLBridge(client),
                                     file_storage_service=object(), orm_client=ORMClient(storage))
        return service.execute_database(username, is_admin, database_name, sql, confirm_write,
                                        page, include_total, query_id, page_count=page_count, page_size=page_size,
                                        cancellation_factory=AsyncSqlQueryCancellation)

    return await run_orm_operation(get_async_database(), execute)
