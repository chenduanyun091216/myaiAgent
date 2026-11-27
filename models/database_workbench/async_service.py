"""Native MySQL adapter for the existing SQL-only Workbench rules."""
from client.async_mysql_bridge import MySQLBridge
from models.storage.business_sql import validate_select, validate_statement, require_table
from client.async_mysql_client import get_async_mysql_client
from client.orm_client import ORMClient
from models.database_workbench.service import DatabaseWorkbenchService
from models.storage.async_operation import run_orm_operation
from models.storage.database import get_async_database
from utils.async_boundary import call_service


class AsyncDatabaseWorkbenchService:
    def __init__(self, mysql=None, source=None):
        self.mysql = mysql
        self.source = source

    def _table(self, name):
        if self.source:
            require_table(name, self.source)

    async def _operate(self, database, operation):
        database = DatabaseWorkbenchService._database(database)
        mysql = self.mysql or await get_async_mysql_client()

        def execute(storage):
            source = DatabaseWorkbenchService(
                mysql_client=MySQLBridge(mysql, self.source), orm_client=ORMClient(storage),
                mysql_schema=self.source.settings['schema'] if self.source else None,
            )
            return operation(source)

        return await run_orm_operation(get_async_database(), execute)

    async def list_objects(self, database):
        result = await self._operate(database, lambda source: source.list_objects(database))
        if self.source:
            allowed = set(self.source.settings['tables'])
            for key in ('tables', 'views'):
                result[key] = [item for item in result[key] if item['name'] in allowed]
            result['routines'] = []
        return result

    async def get_object(self, database, name, object_type, include_properties=True):
        self._table(name)
        return await self._operate(database, lambda source: source.get_object(database, name, object_type, include_properties))

    async def get_object_ddl(self, database, name, object_type, **kwargs):
        self._table(name)
        return await self._operate(database, lambda source: source.get_object_ddl(database, name, object_type, **kwargs))

    async def completion_catalog(self, database, prefix='', table=None, tables_only=False):
        if self.source:
            from models.database_workbench.business_metadata import completion
            return await completion(self.mysql, self.source, prefix, table, tables_only)
        return await self._operate(database, lambda source: source.completion_catalog(database, prefix, table, tables_only))

    async def describe_query_editability(self, database, sql, result_columns, is_admin):
        if self.source:
            validate_select(sql, self.source)
            if 'workbench-write' not in self.source.settings['purposes']:
                return {'editable': False, 'reason': '当前数据源仅授权查询'}
        return await self._operate(database, lambda source: source.describe_query_editability(database, sql, result_columns, is_admin))

    async def preview_table_changes(self, database, table_name, proposed):
        self._table(table_name)
        return await self._operate(database, lambda source: source.preview_table_changes(database, table_name, proposed))

    async def apply_table_changes(self, username, is_admin, database, table_name, proposed, confirm_write=False):
        self._table(table_name)
        return await self._operate(database, lambda source: source.apply_table_changes(username, is_admin, database, table_name, proposed, confirm_write))

    async def update_rows(self, username, is_admin, database, table_name, key_columns, edits, confirm_write=False, inserts=None, deletes=None):
        self._table(table_name)
        return await self._operate(database, lambda source: source.update_rows(username, is_admin, database, table_name, key_columns, edits, confirm_write, inserts, deletes))

    async def ai_sql_schema(self, database, names=None):
        return await self._operate(database, lambda source: source.ai_sql_schema(database, names))

    async def ai_sql_column_values(self, database, table, column):
        self._table(table)
        return await self._operate(database, lambda source: source.ai_sql_column_values(database, table, column))

    async def change_table(self, username, is_admin, database, table, action, new_name=None, confirm=False, object_type='TABLE'):
        self._table(table)
        if self.source and action == 'rename':
            self._table(new_name)
        from common_tools.service import CommonToolsService
        from models.database_workbench.actions import change_table

        def execute(source):
            tools = CommonToolsService(mysql_client=source.mysql_client,
                                       file_storage_service=object(), orm_client=source.orm)
            return change_table(source, tools, username, is_admin, database, table, action, new_name, confirm, object_type)

        return await self._operate(database, execute)

    async def replace_mysql_procedure(self, username, is_admin, database, name, sql, confirm=False):
        from common_tools.service import CommonToolsService
        from models.database_workbench.actions import replace_mysql_procedure

        def execute(source):
            tools = CommonToolsService(mysql_client=source.mysql_client,
                                       file_storage_service=object(), orm_client=source.orm)
            return replace_mysql_procedure(source, tools, username, is_admin, database, name, sql, confirm)

        return await self._operate(database, execute)
