"""Opt-in; creates its own socket-only MySQL, never reads application credentials."""
import asyncio
import os
import shutil
import subprocess
import tempfile
import time
import unittest
from pathlib import Path

import pymysql
from sqlalchemy import insert, select, text
from sqlalchemy.engine import URL
from sqlalchemy.ext.asyncio import create_async_engine

from client.orm_client import AsyncORMClient
from models.storage.database import AsyncBusinessDatabase
from test.storage import async_database_test as contract
from test.storage.network_guard import network_guard, allow_unix_socket

Entry, Tables = contract.Entry, contract.Tables


@unittest.skipUnless(os.getenv('JXAI_TEST_ASYNC_MYSQL') == '1' and shutil.which('mysqld'),
                     'requires opt-in and a local mysqld; creates a fresh isolated instance')
class AsyncMySQLTest(contract.AsyncDatabaseTest):
    async def test_release_schema_initializes_long_indexes_and_resumes_text_backfill(self):
        from datetime import datetime
        from sqlalchemy import Column, Integer, LargeBinary, MetaData, Table, Text, create_engine, event, inspect
        from models.agent_studio.entities import StudioWorkspaceFile
        from models.knowledge_base.entities import KnowledgeQuery, KnowledgeSearchHistory
        from models.llm.entities import PromptTemplate
        from models.manager.entities import ManagerRole
        from models.storage.database import Base, BusinessDatabase
        from models.storage.schema_columns import ensure_missing_columns
        from models.vector.version import VectorCollectionVersion

        url = URL.create('mysql+pymysql', username='root', database='async_qa', query={'unix_socket': self.socket})
        engine = create_engine(url, connect_args={'init_command': "SET SESSION sql_mode = 'STRICT_TRANS_TABLES'"})
        self.addCleanup(engine.dispose)
        BusinessDatabase(engine).init_tables()
        self.assertTrue(set(Base.metadata.tables) <= set(inspect(engine).get_table_names()))
        keys = lambda length: ['中' * (length - 2) + '😀' + ending for ending in ('甲', '乙')]
        long_queries = keys(500)
        paths = [('项目/' * 170) + ending for ending in ('😀甲', '😀乙')]
        indexes = [
            (KnowledgeQuery, KnowledgeQuery.query, long_queries, {}),
            (KnowledgeSearchHistory, KnowledgeSearchHistory.query, long_queries, {'username': 'qa', 'searched_at': datetime(2026, 11, 11)}),
            (PromptTemplate, PromptTemplate.identifier, keys(255), {'prompt': 'fixture'}),
            (VectorCollectionVersion, VectorCollectionVersion.collection_name, keys(255), {}),
            (StudioWorkspaceFile, StudioWorkspaceFile.relative_path, paths, {'agent_id': 1, 'content': b'fixture', 'content_sha256': 'fixture'}),
        ]
        with engine.begin() as connection:
            for model, field, values, defaults in indexes:
                connection.execute(insert(model), [{**defaults, field.key: value} for value in values])
                stored = connection.execute(select(field).where(field.in_(values))).scalars()
                self.assertCountEqual(stored, values)

        metadata = MetaData()
        old = Table('release_legacy_lob', metadata, Column('id', Integer, primary_key=True),
                    Column('context', Text, nullable=False, default='中文😀'),
                    Column('attachment', LargeBinary, nullable=False, default=b'\x00\x01'))
        with engine.begin() as connection:
            connection.execute(text('CREATE TABLE release_legacy_lob (id INT PRIMARY KEY, extra VARCHAR(20)) DEFAULT CHARSET=utf8mb4'))
            connection.execute(text("INSERT INTO release_legacy_lob VALUES (1, 'keep')"))

        def interrupt(_connection, _cursor, statement, *_args):
            if 'MODIFY COLUMN' in statement:
                raise RuntimeError('injected interruption before final ALTER')

        event.listen(engine, 'before_cursor_execute', interrupt)
        try:
            with self.assertRaisesRegex(RuntimeError, 'injected interruption'):
                ensure_missing_columns(engine, metadata)
        finally:
            event.remove(engine, 'before_cursor_execute', interrupt)
        ensure_missing_columns(engine, metadata)
        event.listen(engine, 'before_cursor_execute', interrupt)
        try:
            ensure_missing_columns(engine, metadata)
        finally:
            event.remove(engine, 'before_cursor_execute', interrupt)
        with engine.connect() as connection:
            self.assertEqual(connection.execute(select(old.c.context, old.c.attachment)).one(), ('中文😀', b'\x00\x01'))
            self.assertEqual(connection.scalar(text('SELECT extra FROM release_legacy_lob')), 'keep')
        columns = {c['name']: c for c in inspect(engine).get_columns(old.name)}
        for name in ('context', 'attachment'):
            self.assertFalse(columns[name]['nullable'])
            self.assertIsNone(columns[name]['default'])

        role_table = ManagerRole.__tablename__
        with engine.begin() as connection:
            connection.execute(text(f'ALTER TABLE {role_table} DROP COLUMN menus_json'))
            connection.execute(text(f'INSERT INTO {role_table} (name, kind) VALUES (:name, :kind)'),
                               {'name': '旧角色', 'kind': 'regular'})

        event.listen(engine, 'before_cursor_execute', interrupt)
        try:
            with self.assertRaisesRegex(RuntimeError, 'injected interruption'):
                BusinessDatabase(engine).init_tables()
        finally:
            event.remove(engine, 'before_cursor_execute', interrupt)
        self.assertTrue(next(column for column in inspect(engine).get_columns(role_table)
                             if column['name'] == 'menus_json')['nullable'])
        engine.dispose()
        BusinessDatabase(engine).init_tables()

        event.listen(engine, 'before_cursor_execute', interrupt)
        try:
            BusinessDatabase(engine).init_tables()
        finally:
            event.remove(engine, 'before_cursor_execute', interrupt)
        with engine.connect() as connection:
            row = connection.execute(select(ManagerRole.kind, ManagerRole.menus_json)
                                     .where(ManagerRole.name == '旧角色')).one()
            self.assertEqual(row, ('regular', '[]'))
        self.assertFalse(next(column for column in inspect(engine).get_columns(role_table)
                              if column['name'] == 'menus_json')['nullable'])

    async def test_native_studio_and_template_metadata_keep_permissions(self):
        from unittest.mock import AsyncMock, patch
        from sqlalchemy import create_engine
        from client.async_resources import async_resource_scope
        from models.llm.async_templates import run_template_operation
        from models.llm.entities import PromptTemplate
        from models.manager.settings import RuntimeSetting
        from models.storage.database import BusinessDatabase
        from agent.agent_studio.async_metadata import run_metadata_operation
        from agent.agent_studio.service import AgentStudioPermissionError

        async with self.database.engine.begin() as connection:
            for model in (PromptTemplate, RuntimeSetting):
                await connection.run_sync(model.__table__.create, checkfirst=True)
        url = URL.create('mysql+pymysql', username='root', database='async_qa', query={'unix_socket': self.socket})
        engine = create_engine(url, pool_size=2, max_overflow=0)
        async with async_resource_scope() as resources:
            resources.database = self.database
            resources.redis = AsyncMock(get=AsyncMock(return_value=None))
            try:
                with patch('client.orm_client.get_database', return_value=BusinessDatabase(engine)):
                    owner = {'username': 'qa-studio-owner'}
                    other = {'username': 'qa-studio-other'}
                    created = await run_metadata_operation('create_agent', {
                        'name': 'QA studio', 'instructions': 'QA instructions', 'agent_type': 'work',
                        'project_name': 'QA local folder',
                    }, owner)
                    self.assertEqual(created['created_by'], owner['username'])
                    conversation = await run_metadata_operation('create_work_conversation', created['id'], owner)
                    with self.assertRaises(AgentStudioPermissionError):
                        await run_metadata_operation('get_work_conversation', created['id'], conversation['id'], other)
                    result = await run_metadata_operation('rename_work_conversation', created['id'], conversation['id'], 'QA renamed', owner)
                    self.assertEqual(result['title'], 'QA renamed')
                self.assertTrue(await run_template_operation('create_template', 'qa-template', 'QA prompt', created_by='qa-owner'))
                with self.assertRaisesRegex(ValueError, '不能重复'):
                    await run_template_operation('create_template', 'qa-template', 'QA duplicate')
                await run_template_operation('update_template', 'qa-template', 'QA updated', new_identifier='qa-renamed', updated_by='qa-editor')
                row = await run_template_operation('get_template_by_identifier', 'qa-renamed')
                self.assertEqual((row['created_by'], row['updated_by']), ('qa-owner', 'qa-editor'))
                self.assertTrue(await run_template_operation('delete_template', 'qa-renamed'))
                self.assertEqual(resources.redis.delete.await_count, 3)
            finally:
                resources.database = None
                await asyncio.to_thread(engine.dispose)

    async def test_workflow_and_scheduler_online_routes_use_owned_mysql(self):
        import httpx
        from fastapi import FastAPI, Request
        from unittest.mock import patch
        from client.async_resources import async_resource_scope
        from models.scheduler.entities import SchedulerRun, SchedulerTask
        from models.workflow.entities import Workflow, WorkflowRun
        from views.scheduler_view import scheduler_manager_router
        from views.workflow_view import workflow_manager_router

        async with self.database.engine.begin() as connection:
            for model in (Workflow, WorkflowRun, SchedulerTask, SchedulerRun):
                await connection.run_sync(model.__table__.create, checkfirst=True)
        app = FastAPI()
        app.include_router(workflow_manager_router)
        app.include_router(scheduler_manager_router)

        @app.middleware('http')
        async def actor(request: Request, call_next):
            request.state.manager_user = {'username': 'qa-owner'}
            return await call_next(request)

        workflow_prefix = '/jxai/apijson/manager/workflows'
        scheduler_prefix = '/jxai/apijson/manager/scheduler'
        async with async_resource_scope() as resources:
            resources.database = self.database
            try:
                with patch.dict(os.environ, {'JXAI_PROCESS_ROLE': 'web'}):
                    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://qa') as api:
                        response = await api.post(workflow_prefix, json={'name': 'QA workflow', 'definition': {
                            'nodes': [{'id': 'start', 'type': 'start'}, {'id': 'end', 'type': 'end'}],
                            'edges': [{'source': 'start', 'target': 'end'}],
                        }})
                        self.assertEqual(response.status_code, 200, response.text)
                        workflow_id = response.json()['workflow']['id']
                        self.assertEqual((await api.post(f'{workflow_prefix}/{workflow_id}')).json()['workflow']['created_by'], 'qa-owner')
                        self.assertEqual((await api.post(f'{scheduler_prefix}/options')).json()['workflows'][0]['id'], workflow_id)
                        response = await api.post(f'{scheduler_prefix}/tasks', json={
                            'task_name': 'QA schedule', 'task_type': 'workflow', 'config': {'workflow_id': workflow_id},
                            'schedule_type': 'interval', 'schedule': {'interval_value': 1, 'interval_unit': 'minute'},
                        })
                        self.assertEqual(response.status_code, 200, response.text)
                        task_id = response.json()['task']['id']
                        started = await api.post(f'{scheduler_prefix}/tasks/{task_id}/run')
                        self.assertEqual(started.status_code, 202, started.text)
                        run_id = started.json()['run_id']
                        self.assertEqual((await api.post(f'{scheduler_prefix}/tasks/{task_id}/run')).status_code, 409)
                        runs = (await api.post(f'{scheduler_prefix}/tasks/{task_id}/runs')).json()
                        self.assertEqual(runs['runs'][0]['id'], run_id)
                        self.assertEqual((await api.post(f'{scheduler_prefix}/runs/{run_id}')).json()['run']['triggered_by'], 'qa-owner')
            finally:
                resources.database = None

    async def test_native_vector_durable_state_is_visible_to_worker(self):
        from client.async_resources import async_resource_scope
        from models.vector import import_queue
        from models.vector.async_import_state import AsyncImportState
        from models.storage.async_operation import run_orm_operation

        async with self.database.engine.begin() as connection:
            await connection.run_sync(import_queue.VectorImportTask.__table__.create, checkfirst=True)
        task_id = 'qa-vector-durable'
        state = AsyncImportState('test', 'test-slot', 60, durable=True)
        async with async_resource_scope() as resources:
            resources.database = self.database
            try:
                await state.create(task_id, {'status': 'queued', 'collection_name': 'qa_docs'},
                                   chunk_size=123, chunk_overlap=17)
                worker_row = await run_orm_operation(self.database, lambda storage: import_queue.get_task(task_id, storage=storage))
                self.assertEqual(worker_row, {'status': 'queued', 'collection_name': 'qa_docs'})
                await state.update(task_id, status='failed', error='QA')
                await state.update(task_id, status='processing')
                self.assertEqual(await state.get(task_id), {**worker_row, 'status': 'failed', 'error': 'QA'})
            finally:
                resources.database = None

    async def test_native_sql_agent_graph_queries_owned_mysql_with_mock_model(self):
        import json
        import httpx
        from unittest.mock import AsyncMock, patch
        from agent import llm
        from agent.agent_sqlsearch.async_service import search
        from client.async_resources import async_resource_scope
        from client.async_mysql_client import AsyncMySQLClient
        from config import config
        from models.exceptions import ServiceUnavailableException
        from models.manager.settings import RuntimeSetting
        from models.manager.async_settings import save_setting

        async with self.database.engine.begin() as connection:
            await connection.run_sync(RuntimeSetting.__table__.create, checkfirst=True)
        await self.client.execute_insert(insert(Entry).values(id=1, value='owned agent SQL evidence'))
        requests = []
        question = {'question': '查询记录值', 'table_scope': ['async_entries'], 'model': 'qa'}

        def upstream(request):
            payload = json.loads(request.content)
            requests.append(payload)
            count = len(requests)
            if count % 2:
                query = ('SELECT missing FROM async_entries' if count == 5 else
                         f'SELECT value FROM async_entries WHERE id = {0 if count == 7 else 1}')
                message = {'role': 'assistant', 'content': None, 'tool_calls': [{
                    'id': 'qa-call', 'type': 'function', 'function': {'name': 'sql_db_query',
                    'arguments': json.dumps({'query': query})},
                }]}
            else:
                message = {'role': 'assistant', 'content': '查询结果是 owned agent SQL evidence。' if count == 2 else '不可靠成稿'}
            finish_reason = 'tool_calls' if count % 2 else 'length' if count == 4 else 'stop'
            return httpx.Response(200, json={'id': 'qa-response', 'object': 'chat.completion', 'created': 0, 'model': 'qa',
                                            'choices': [{'index': 0, 'message': message,
                                                         'finish_reason': finish_reason}]})

        async with async_resource_scope() as resources:
            resources.database = self.database
            resources.redis = AsyncMock(get=AsyncMock(return_value=None))
            resources.mysql = await AsyncMySQLClient.create(unix_socket=self.socket, user='root', db='async_qa')
            await resources.http_client('agent-llm-upstream:sqlsearch', transport=httpx.MockTransport(upstream))
            try:
                await save_setting(config.CHAT_ROUTER_CONFIG_KEY, {'sql_table_scope': ['async_entries']})
                with patch.object(llm, 'ENV', 'development'), patch.object(llm, '_SQL_LLM_BASE_URL', 'https://example.invalid/v1'), \
                        patch.object(llm, '_SQL_LLM_PATH_PREFIX', ''), patch.object(llm, '_SQL_LLM_API_KEY', 'qa-only'), \
                        patch.object(llm, '_SQL_LLM_USE_V2', '0'), patch.object(llm, '_SQL_LLM_MAX_RETRIES', 0), \
                        patch.object(llm, '_SQL_LLM_MIN_INTERVAL', 0), \
                        patch('agent.async_llm_transport.arecord_llm_usage', new=AsyncMock()) as usage:
                    result = await search(question)
                    self.assertTrue(result['has_data'])
                    self.assertTrue(result['query_executed'])
                    self.assertIn('owned agent SQL evidence', result['markdown'])
                    self.assertTrue(any('owned agent SQL evidence' in str(message.get('content'))
                                        for message in requests[1]['messages'] if message.get('role') == 'tool'))
                    fallback = await search(question)
                    self.assertEqual(fallback['answer_source'], 'database_fallback')
                    self.assertIn('owned agent SQL evidence', fallback['markdown'])
                    self.assertNotIn('不可靠成稿', fallback['markdown'])
                    with self.assertRaisesRegex(ServiceUnavailableException, '数据库查询未执行成功'):
                        await search(question)
                    empty = await search(question)
                    self.assertTrue(empty['query_executed'])
                    self.assertFalse(empty['has_data'])
                    self.assertEqual(empty['markdown'], '未查询到任何数据')
                    self.assertEqual(usage.await_count, 8)
                    self.assertEqual(len(resources.sql_agents), 1)
            finally:
                resources.database = None

    async def test_native_manager_activity_serializes_first_visit_and_preserves_status_filter(self):
        from client.async_resources import async_resource_scope
        from models.manager.async_users import run_user_operation
        from models.manager.async_activity import run_activity_operation
        from models.manager.entities import User, UserActivity, ManagerRole, AbaoUserProfile

        async with self.database.engine.begin() as connection:
            for model in (ManagerRole, User, UserActivity, AbaoUserProfile):
                await connection.run_sync(model.__table__.create, checkfirst=True)
        user_id = await self.client.execute_insert(insert(User).values(username='qa-native-activity', password_hash='unused', status='approved'))
        user = {'id': user_id, 'username': 'qa-native-activity'}
        async with async_resource_scope() as resources:
            resources.database = self.database
            try:
                saved = await asyncio.gather(*(run_activity_operation(lambda service: service.record(user, 'module', 'wichat')) for _ in range(8)))
                self.assertEqual(saved, [True] * 8)
                counts = await self.client.execute_query(select(UserActivity.visit_count).where(UserActivity.user_id == user_id))
                self.assertEqual(counts, [{'visit_count': 8}])
                listed = await run_user_operation(lambda service: service.list_users('qa-native-activity', 'approved'))
                self.assertEqual(len(listed), 1)
                self.assertNotIn('password_hash', listed[0])
                self.assertTrue(await run_user_operation(lambda service: service.set_status(user['username'], 'disabled')))
                self.assertEqual(await run_user_operation(lambda service: service.list_users('qa-native-activity', 'approved')), [])
                self.assertEqual((await run_user_operation(lambda service: service.get_user(user['username'])))['status'], 'disabled')
            finally:
                resources.database = None

    async def test_toolkit_reflection_and_query_share_native_engine_and_scope(self):
        import json
        from unittest.mock import AsyncMock, patch
        from config import config
        from agent.agent_toolkit import async_database, database as legacy
        from client.async_resources import async_resource_scope
        from client.async_mysql_client import AsyncMySQLClient
        from models.manager.settings import RuntimeSetting
        from models.manager.async_settings import save_setting

        async with self.database.engine.begin() as connection:
            await connection.run_sync(RuntimeSetting.__table__.create, checkfirst=True)
        await self.client.execute_insert(insert(Entry).values(id=1, value='isolated'))
        async with async_resource_scope() as resources:
            resources.database = self.database
            resources.redis = AsyncMock(get=AsyncMock(return_value=None))
            resources.mysql = await AsyncMySQLClient.create(unix_socket=self.socket, user='root', db='async_qa')
            try:
                await save_setting(config.CHAT_ROUTER_CONFIG_KEY, {'sql_table_scope': ['async_entries']})
                selected, _, scope = await async_database.resolve_table_scope({'table_prefix': 'async_entr'})
                self.assertEqual(selected, ['async_entries'])
                self.assertEqual(scope['mode'], 'filtered')
                database = await async_database.get_database(selected)
                self.assertIs(database, await async_database.get_database(selected))
                self.assertIs(database.reflected._db._engine, self.database.engine.sync_engine)
                self.assertIn('CREATE TABLE', await database.schema(selected))
                result = await database.query('SELECT id, value FROM async_entries')
                self.assertEqual(json.loads(result), [{'id': 1, 'value': 'isolated'}])
                self.assertTrue((await database.query('SELECT missing FROM async_entries')).startswith('Error:'))
                legacy.invalidate_schema_cache(dispose=False)
                self.assertIsNot(database, await async_database.get_database(selected))
                self.assertEqual(json.loads(await database.query('SELECT id FROM async_entries')), [{'id': 1}])

                from agent.agent_toolkit.async_service import online_toolkit_chat_service
                from models.chat.sql import asearch_sql_agent

                llm = AsyncMock()
                llm.complete.side_effect = [
                    json.dumps({'action': 'query', 'query': 'SELECT value FROM async_entries WHERE id = 1'}),
                    json.dumps({'action': 'final', 'answer': '查询结果是 isolated。'}),
                ]
                stats = {}
                with patch.object(online_toolkit_chat_service, '_llm_factory', return_value=llm):
                    answer = await asearch_sql_agent('查询编号为 1 的记录值', selected, stats=stats, sql_mode='toolkit', require_query=True)
                self.assertIn('isolated', answer)
                self.assertTrue(stats['has_data'])
                self.assertEqual(stats['mode'], 'toolkit')
                self.assertEqual(llm.complete.await_count, 2)
            finally:
                resources.database = None

    async def test_online_workbench_common_tools_and_drafts_routes_use_native_mysql(self):
        import httpx
        from fastapi import FastAPI
        from unittest.mock import AsyncMock, patch
        from config import config
        from client.async_resources import async_resource_scope
        from client.async_mysql_client import AsyncMySQLClient
        from common_tools.entities import SqlAudit
        from common_tools.view import common_tools_router
        from models.manager.settings import RuntimeSetting
        from views.database_workbench_view import database_workbench_router

        async with self.database.engine.begin() as connection:
            for model in (SqlAudit, RuntimeSetting):
                await connection.run_sync(model.__table__.create, checkfirst=True)
        app = FastAPI()
        app.include_router(database_workbench_router)
        app.include_router(common_tools_router)
        user = {'username': 'qa-api', 'is_admin': True, 'status': 'approved',
                'allowed_menus': ['data-distribution:database-workbench']}
        async with async_resource_scope() as resources:
            resources.database = self.database
            resources.redis = AsyncMock(get=AsyncMock(return_value=None), set=AsyncMock(return_value=False))
            resources.mysql = await AsyncMySQLClient.create(unix_socket=self.socket, user='root', db='async_qa')
            try:
                with patch.object(config, 'MYSQL_DATABASE', 'async_qa'), \
                        patch('views.database_workbench_view.approved_manager_user', return_value=user), \
                        patch('common_tools.view.approved_manager_user', return_value=user):
                    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://qa') as client:
                        response = await client.post('/jxai/apijson/manager/r/01', json={'database': 'mysql'})
                        self.assertEqual(response.status_code, 200, response.text)
                        self.assertIn('async_entries', [row['name'] for row in response.json()['tables']])
                        response = await client.post('/jxai/apijson/manager/common-tools/r/01', json={
                            'database': 'mysql', 'sql': 'SELECT 1 AS value, 2 AS value',
                        })
                        self.assertEqual(response.status_code, 200, response.text)
                        self.assertEqual(len(response.json()['columns']), 2)
                        self.assertEqual(list(response.json()['rows'][0].values()), [1, 2])
                        draft = {'database': 'mysql', 'queries': [{'id': 1, 'name': 'QA', 'sql': 'SELECT 7'}], 'activeId': 1}
                        response = await client.post('/jxai/apijson/manager/r/12', json=draft)
                        self.assertEqual(response.status_code, 200, response.text)
                        response = await client.post('/jxai/apijson/manager/r/11', json={})
                        self.assertEqual(response.status_code, 200, response.text)
                        self.assertEqual(response.json()['workspace']['queries'][0]['sql'], 'SELECT 7')
            finally:
                resources.database = None

    async def test_workbench_native_export_streams_csv_and_discards_unconsumed_query(self):
        import csv
        import io
        from unittest.mock import patch
        from config import config
        from client.async_resources import async_resource_scope
        from client.async_mysql_client import AsyncMySQLClient
        from models.database_workbench.async_export import export_data, probe_export_data
        from common_tools.entities import SqlAudit

        async with self.database.engine.begin() as connection:
            await connection.run_sync(SqlAudit.__table__.create, checkfirst=True)
            await connection.execute(insert(Entry), [{'id': number, 'value': f'row,{number}'} for number in range(1, 1506)])
        async with async_resource_scope() as resources:
            resources.database = self.database
            resources.mysql = await AsyncMySQLClient.create(unix_socket=self.socket, user='root', db='async_qa')
            try:
                with patch.object(config, 'MYSQL_DATABASE', 'async_qa'):
                    result = await export_data('qa-export', 'mysql', sql='SELECT id, value FROM async_entries ORDER BY id')
                    try:
                        rows = list(csv.reader(io.StringIO(result['file'].read().decode('utf-8-sig'))))
                    finally:
                        result['file'].close()
                    self.assertEqual(result['rows'], 1505)
                    self.assertFalse(result['truncated'])
                    self.assertEqual(rows[0], ['id', 'value'])
                    self.assertEqual(rows[-1], ['1505', 'row,1505'])
                    with patch('models.database_workbench.actions.MAX_TABLE_EXPORT_ROWS', 3):
                        probe = await probe_export_data('qa-export', 'mysql', table='async_entries')
                        self.assertEqual(probe, {'rows': 4, 'truncated': True})
                        limited = await export_data('qa-export', 'mysql', table='async_entries')
                        limited['file'].close()
                        self.assertTrue(limited['truncated'])
                        self.assertEqual(limited['rows'], 3)
                    async with resources.mysql.stream_query('SELECT * FROM async_entries') as (columns, stream):
                        self.assertEqual(columns, ['id', 'value'])
                        async for row in stream:
                            self.assertEqual(row[0], 1)
                            break
                    self.assertEqual(await resources.mysql.execute_query('SELECT 7 AS value'), [{'value': 7}])
            finally:
                resources.database = None

    async def test_workbench_native_metadata_and_atomic_optimistic_row_edits(self):
        from unittest.mock import patch
        from config import config
        from client.async_resources import async_resource_scope
        from client.async_mysql_client import AsyncMySQLClient
        from models.database_workbench.async_service import AsyncDatabaseWorkbenchService
        from models.database_workbench.service import DatabaseWorkbenchError, DatabaseWorkbenchWriteConfirmationRequired
        from common_tools.entities import SqlAudit

        async with self.database.engine.begin() as connection:
            await connection.run_sync(SqlAudit.__table__.create, checkfirst=True)
        await self.client.execute_insert(insert(Entry).values(id=1, value='before'))
        async with async_resource_scope() as resources:
            resources.database = self.database
            resources.mysql = await AsyncMySQLClient.create(unix_socket=self.socket, user='root', db='async_qa')
            try:
                service = AsyncDatabaseWorkbenchService()
                with patch.object(config, 'MYSQL_DATABASE', 'async_qa'):
                    listed = await service.list_objects('mysql')
                    self.assertIn('async_entries', [row['name'] for row in listed['tables']])
                    detail = await service.get_object('mysql', 'async_entries', 'TABLE')
                    self.assertEqual([column['name'] for column in detail['columns']], ['id', 'value'])
                    edit = {'key_values': {'id': 1}, 'changes': [{'column': 'value', 'original': 'before', 'value': 'after'}]}
                    with self.assertRaises(DatabaseWorkbenchWriteConfirmationRequired):
                        await service.update_rows('qa-workbench', True, 'mysql', 'async_entries', ['id'], [edit])
                    result = await service.update_rows('qa-workbench', True, 'mysql', 'async_entries', ['id'], [edit], True)
                    self.assertEqual(result['affected_rows'], 1)
                    valid = {'key_values': {'id': 1}, 'changes': [{'column': 'value', 'original': 'after', 'value': 'rollback'}]}
                    stale = {'key_values': {'id': 2}, 'changes': [{'column': 'value', 'original': 'missing', 'value': 'bad'}]}
                    with self.assertRaises(DatabaseWorkbenchError):
                        await service.update_rows('qa-workbench', True, 'mysql', 'async_entries', ['id'], [valid, stale], True)
                    self.assertEqual((await self.client.execute_query(select(Entry.__table__)))[0]['value'], 'after')
            finally:
                resources.database = None

    async def test_common_tools_native_policy_audit_pagination_and_cancel(self):
        from unittest.mock import AsyncMock
        from client.async_mysql_client import AsyncMySQLClient
        from client.async_resources import async_resource_scope
        from common_tools.async_service import execute_database
        from common_tools.async_query_cancellation import request_query_cancellation, _active
        from common_tools.entities import SqlAudit
        from common_tools.query_cancellation import SqlQueryCancelled
        from common_tools.service import WriteConfirmationRequired

        async with self.database.engine.begin() as connection:
            await connection.run_sync(SqlAudit.__table__.create, checkfirst=True)
        async with async_resource_scope() as resources:
            resources.database = self.database
            resources.redis = AsyncMock(get=AsyncMock(return_value=None))
            resources.mysql = await AsyncMySQLClient.create(unix_socket=self.socket, user='root', db='async_qa')
            try:
                result = await execute_database('qa-native', True, 'mysql', 'SELECT 1 AS value', include_total=True)
                self.assertEqual(result['rows'], [{'value': 1}])
                self.assertEqual(result['total_count'], 1)
                with self.assertRaises(WriteConfirmationRequired):
                    await execute_database('qa-native', True, 'mysql', 'DELETE FROM async_entries')
                query_id = 'a' * 32
                slow = asyncio.create_task(execute_database('qa-native', True, 'mysql', 'SELECT SLEEP(5) AS value', query_id=query_id))
                try:
                    for _ in range(100):
                        entry = _active.get((asyncio.get_running_loop(), 'qa-native', query_id))
                        if entry is not None and entry.operation_task is not None:
                            break
                        await asyncio.sleep(0.01)
                    else:
                        self.fail('native query did not start')
                    await request_query_cancellation('qa-native', query_id)
                    with self.assertRaises(SqlQueryCancelled):
                        await asyncio.wait_for(slow, 3)
                    self.assertEqual((await execute_database('qa-native', True, 'mysql', 'SELECT 2 AS value'))['rows'], [{'value': 2}])
                    self.assertNotIn((asyncio.get_running_loop(), 'qa-native', query_id), _active)
                finally:
                    if not slow.done():
                        slow.cancel()
                        await asyncio.gather(slow, return_exceptions=True)
                audits = await self.client.execute_query(select(SqlAudit.__table__).where(SqlAudit.username == 'qa-native'))
                self.assertEqual(len(audits), 4)
                self.assertEqual(sum(bool(row['success']) for row in audits), 2)
            finally:
                resources.database = None

    async def test_external_client_columns_types_batch_rollback_and_empty_headers(self):
        from client.async_mysql_client import AsyncMySQLClient
        from decimal import Decimal

        client = await AsyncMySQLClient.create(unix_socket=self.socket, user='root', db='async_qa')
        try:
            await client.execute_update('CREATE TABLE native_edit (id INT PRIMARY KEY, amount DECIMAL(10,2))')
            result = await client.execute_operations('update', [('INSERT INTO native_edit VALUES (%s,%s)', (1, '2.50'))], 50)
            self.assertEqual(result['affected_rows'], 1)
            rows, columns = await client.execute_query_with_columns('SELECT id, amount FROM native_edit WHERE 1=0')
            self.assertEqual(rows, [])
            self.assertEqual(columns, ['id', 'amount'])
            rows = await client.execute_query('SELECT amount FROM native_edit')
            self.assertEqual(rows[0]['amount'], Decimal('2.50'))
            with self.assertRaises(Exception):
                await client.execute_operations('update', [
                    ('INSERT INTO native_edit VALUES (%s,%s)', (2, '4.00')),
                    ('INSERT INTO native_edit VALUES (%s,%s)', (1, '5.00')),
                ], 50)
            self.assertEqual(await client.execute_query('SELECT id FROM native_edit ORDER BY id'), [{'id': 1}])
        finally:
            await client.execute_update('DROP TABLE IF EXISTS native_edit')
            await client.aclose()

    async def test_orm_bridge_uses_native_driver_on_loop_thread(self):
        import threading
        from sqlalchemy import func
        from client.orm_client import ORMClient
        from models.storage.async_operation import run_orm_operation

        owner = threading.get_ident()

        def operation(storage):
            self.assertEqual(threading.get_ident(), owner)
            self.assertEqual(storage.engine.dialect.driver, 'aiomysql')
            return ORMClient(storage).execute_query(select(func.sleep(0.1).label('slept')))

        task = asyncio.create_task(run_orm_operation(self.database, operation))
        await asyncio.sleep(0.02)
        self.assertFalse(task.done())
        self.assertEqual(await task, [{'slept': 0}])

    async def test_wichat_native_commits_journal_and_notifies_after_commit(self):
        import json
        from unittest.mock import AsyncMock
        from client.async_resources import async_resource_scope
        from models.wichat import entities as e
        from models.wichat.async_service import AsyncWiChatService
        from models.manager.entities import User
        from models.files.entities import StoredFile

        models = [User, StoredFile, e.ChatConversation, e.ChatMember, e.ChatMessage, e.ChatFavorite,
                  e.ChatHidden, e.ChatAttachment, e.ChatSyncClock, e.ChatSyncEvent]
        async with self.database.engine.begin() as connection:
            for model in models:
                await connection.run_sync(model.__table__.create, checkfirst=True)
        async with self.database.transaction() as session:
            session.add_all([User(username=name, password_hash='unused', status='approved') for name in ('wi-qa-a', 'wi-qa-b')])
        async with async_resource_scope() as resources:
            resources.database = self.database
            async def published(channel, recipients):
                self.assertEqual(channel, 'jxai:wichat:changes')
                self.assertEqual(json.loads(recipients), ['wi-qa-a', 'wi-qa-b'])
                # A different Session must already observe the committed journal.
                async with self.database.transaction() as session:
                    self.assertIsNotNone(await session.scalar(select(e.ChatSyncEvent.revision).limit(1)))
                return 1
            resources.redis = AsyncMock(publish=AsyncMock(side_effect=published))
            service = AsyncWiChatService()
            cid = await service.direct('wi-qa-a', 'wi-qa-b')
            ids = await asyncio.gather(*[service.send(cid, 'wi-qa-a', f'QA {index}', f'qa-{index}') for index in range(4)])
            self.assertEqual(len(set(ids)), 4)
            self.assertEqual(await service.send(cid, 'wi-qa-a', 'QA 0', 'qa-0'), ids[0])
            with self.assertRaises(PermissionError):
                await service.send(cid, 'outsider', 'blocked', 'blocked')
            rows = await service.messages(cid, 'wi-qa-b')
            self.assertEqual({row['body'] for row in rows}, {f'QA {index}' for index in range(4)})
            await resources.notifications.queue.join()
            self.assertGreater(resources.redis.publish.await_count, 0)
        self.assertTrue(resources.notifications.worker.done())

    @classmethod
    def setUpClass(cls):
        cls.network = network_guard()
        cls.network.__enter__()
        cls.directory = tempfile.TemporaryDirectory(prefix='jxai-async-mysql-qa.', dir='/private/tmp')
        directory = Path(cls.directory.name)
        cls.socket = str(directory / 'mysql.sock')
        cls.permission = allow_unix_socket(cls.socket)
        cls.permission.__enter__()
        cls.server = None
        try:
            mysqld = Path(shutil.which('mysqld')).resolve()
            command = [str(mysqld), '--no-defaults', f'--basedir={mysqld.parent.parent}']
            subprocess.run([*command, '--initialize-insecure',
                            f'--datadir={directory / "data"}', f'--log-error={directory / "mysql.log"}'],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, check=True, timeout=60)
            cls.server = subprocess.Popen([
                *command, f'--datadir={directory / "data"}', f'--socket={cls.socket}',
                '--skip-networking', '--loose-mysqlx=0', '--max-connections=12',
                f'--pid-file={directory / "mysql.pid"}', f'--log-error={directory / "mysql.log"}',
            ], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            for _ in range(200):
                # This PyMySQL version leaks its newly allocated Unix socket if
                # connect fails before __enter__. Wait for our server first.
                log = directory / 'mysql.log'
                if not log.exists() or 'ready for connections' not in log.read_text():
                    if cls.server.poll() is not None:
                        raise RuntimeError('isolated MySQL exited during startup')
                    time.sleep(0.05)
                    continue
                try:
                    with pymysql.connect(unix_socket=cls.socket, user='root', connect_timeout=1) as connection:
                        with connection.cursor() as cursor:
                            cursor.execute('CREATE DATABASE async_qa CHARACTER SET utf8mb4')
                    break
                except pymysql.MySQLError:
                    if cls.server.poll() is not None:
                        raise RuntimeError('isolated MySQL exited during startup')
                    time.sleep(0.05)
            else:
                raise RuntimeError('isolated MySQL startup timed out')
        except BaseException:
            cls.tearDownClass()
            raise

    @classmethod
    def tearDownClass(cls):
        if cls.server is not None:
            cls.server.terminate()
            try:
                cls.server.wait(timeout=20)
            except subprocess.TimeoutExpired:
                cls.server.kill()
                cls.server.wait(timeout=5)
        cls.directory.cleanup()
        cls.permission.__exit__(None, None, None)
        cls.network.__exit__(None, None, None)

    async def asyncSetUp(self):
        url = URL.create('mysql+aiomysql', username='root', database='async_qa', query={'unix_socket': self.socket})
        self.database = AsyncBusinessDatabase(create_async_engine(url, pool_size=2, max_overflow=0, pool_timeout=0.1))
        async with self.database.engine.begin() as connection:
            await connection.run_sync(Tables.metadata.drop_all)
            await connection.run_sync(Tables.metadata.create_all)
        self.client = AsyncORMClient(self.database)

    async def test_row_lock_serializes_writes_without_blocking_loop(self):
        await self.client.execute_insert(insert(Entry).values(id=1, value='before'))
        acquired, release = asyncio.Event(), asyncio.Event()

        async def holder():
            async with self.database.transaction() as session:
                await session.scalar(select(Entry).where(Entry.id == 1).with_for_update())
                acquired.set()
                await release.wait()

        async def waiter():
            async with self.database.transaction() as session:
                entry = await session.scalar(select(Entry).where(Entry.id == 1).with_for_update())
                entry.value = 'after'

        first = asyncio.create_task(holder())
        await acquired.wait()
        second = asyncio.create_task(waiter())
        await asyncio.sleep(0.05)
        self.assertFalse(second.done())
        release.set()
        await asyncio.gather(first, second)
        self.assertEqual((await self.client.execute_query(select(Entry.__table__)))[0]['value'], 'after')

    async def test_cancelled_query_does_not_poison_next_connection(self):
        async def slow_query():
            async with self.database.transaction() as session:
                await session.execute(text('SELECT SLEEP(2)'))

        task = asyncio.create_task(slow_query())
        await asyncio.sleep(0.05)
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual(await self.client.execute_query(select(Entry.__table__)), [])

    async def test_query_deadline_discards_connection_without_replaying(self):
        with self.assertRaises(TimeoutError):
            async with self.database.transaction() as session:
                session.info['jxai_io_timeout'] = 0.05
                await session.execute(text('SELECT SLEEP(2)'))
        self.assertEqual(await self.client.execute_query(select(Entry.__table__)), [])

    async def test_connection_budget_enforces_acquisition_timeout(self):
        from sqlalchemy.exc import TimeoutError

        async with self.database.engine.connect(), self.database.engine.connect():
            with self.assertRaises(TimeoutError):
                await self.client.execute_query(select(Entry.__table__))

    async def test_native_sql2api_is_read_only_bounded_and_preserves_headers(self):
        from client.async_mysql_client import AsyncMySQLClient
        from client.async_resources import async_resource_scope
        from client.sql2api_client import aquery

        async with async_resource_scope() as resources:
            resources.mysql = await AsyncMySQLClient.create(unix_socket=self.socket, user='root', db='async_qa')
            result = await aquery('mysql', 'SELECT %(value)s AS item WHERE 1=0', {'value': 42})
            self.assertEqual(result['rows'], [])
            self.assertEqual(result['columns'][0]['name'], 'item')
            with self.assertRaises(pymysql.OperationalError) as duplicate:
                await aquery('mysql', 'SELECT 1 AS item, 2 AS item', {})
            self.assertEqual(duplicate.exception.args[0], 1060)
            result = await aquery('mysql', 'SELECT %(value)s AS item', {'value': "a' OR 1=1 --"})
            self.assertEqual(result['rows'], [{'item': "a' OR 1=1 --"}])

    async def test_native_cancel_stops_server_query_before_slot_reuse(self):
        from client.async_mysql_client import AsyncMySQLClient
        from client.async_resources import async_resource_scope
        from client.sql2api_client import aquery

        async with async_resource_scope() as resources:
            resources.mysql = await AsyncMySQLClient.create(unix_socket=self.socket, user='root', db='async_qa')
            task = asyncio.create_task(aquery('mysql', 'SELECT SLEEP(10) AS sleeping', {}))
            await asyncio.sleep(0.05)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            self.assertEqual((await aquery('mysql', 'SELECT 1 AS ok', {}))['rows'], [{'ok': 1}])
            async with self.database.engine.connect() as connection:
                sleeping = (await connection.execute(text("SELECT COUNT(*) FROM information_schema.PROCESSLIST WHERE INFO LIKE 'SELECT %SLEEP(10)%' AND ID <> CONNECTION_ID()"))).scalar()
                self.assertEqual(sleeping, 0)

    async def test_usage_events_and_counters_commit_atomically_and_deduplicate(self):
        from datetime import date
        from models.llm.usage_repository import AsyncUsageRepository, UsageEvent, UsageDaily

        async with self.database.engine.begin() as connection:
            for model in (UsageEvent, UsageDaily):
                await connection.run_sync(model.__table__.create, checkfirst=True)
        repository = AsyncUsageRepository(self.database)
        event = {'event_id': 'qa-event', 'request_date': date.today().isoformat(), 'namecode': None,
                 'model': 'qa', 'input_tokens': 3, 'output_tokens': 2, 'total_tokens': 5,
                 'success': 1, 'created_at': time.time()}
        self.assertTrue(await repository.record(event))
        self.assertFalse(await repository.record(event))
        await asyncio.gather(*[repository.record({**event, 'event_id': f'qa-event-{index}'}) for index in range(3)])
        result = await repository.dashboard(14)
        self.assertEqual(result['summary'], {'calls': 4, 'input_tokens': 12, 'output_tokens': 8, 'total_tokens': 20})

    @unittest.skipUnless(shutil.which('redis-server'), 'requires a fresh local Redis')
    async def test_chat_mysql_revision_and_real_redis_cache_agree(self):
        import json
        from redis import asyncio as redis
        from client.async_resources import async_resource_scope
        from models.chat.async_sessions import AsyncSessionService
        from models.chat.repository import ChatSession, ChatMessage, UserSession

        async with self.database.engine.begin() as connection:
            for model in (ChatSession, ChatMessage, UserSession):
                await connection.run_sync(model.__table__.create, checkfirst=True)
        with tempfile.TemporaryDirectory(prefix='jxai-async-chat-redis-qa.', dir='/private/tmp') as directory:
            socket = str(Path(directory) / 'redis.sock')
            self.enterContext(allow_unix_socket(socket))
            server = subprocess.Popen(['redis-server', '--port', '0', '--unixsocket', socket,
                                       '--save', '', '--appendonly', 'no', '--dir', directory],
                                      stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            try:
                async with async_resource_scope() as resources:
                    resources.database = self.database
                    resources.redis = redis.Redis(unix_socket_path=socket, decode_responses=True)
                    for _ in range(100):
                        try:
                            if await resources.redis.ping():
                                break
                        except redis.ConnectionError:
                            await asyncio.sleep(0.02)
                    else:
                        self.fail('owned chat Redis did not start')
                    service = AsyncSessionService()
                    await service.bind_user_session('qa', 'real-cache', 'QA')
                    await service.save_message('real-cache', 'user', 'question')
                    snapshot = await service.get_history('real-cache')
                    await asyncio.gather(*[service.save_message('real-cache', 'assistant', str(index)) for index in range(6)])
                    await resources.redis.setex('jxai:cache:chat:real-cache', 600, json.dumps({'revision': snapshot.revision, 'messages': list(snapshot)}))
                    history = await service.get_history('real-cache')
                    self.assertEqual(len(history), 7)
                    self.assertEqual({item['content'] for item in history[1:]}, {str(index) for index in range(6)})
                    cached = json.loads(await resources.redis.get('jxai:cache:chat:real-cache'))
                    self.assertEqual(cached['revision'], history.revision)
                    self.assertFalse(await service.trim_to_summary('real-cache', 'stale', [], expected_history=snapshot))
            finally:
                server.terminate()
                await asyncio.to_thread(server.wait, 5)

    async def test_sql2api_real_catalog_public_api_and_native_query(self):
        from unittest.mock import patch
        import httpx
        from fastapi import FastAPI
        from client.async_mysql_client import AsyncMySQLClient
        from client.async_resources import async_resource_scope
        from models.manager.settings import RuntimeSetting
        from models.sql2api.repository import AsyncRepository, Conflict
        from models.sql2api.service import AsyncService
        from views.sql2api_view import public_router, manager_router

        async with self.database.engine.begin() as connection:
            await connection.run_sync(RuntimeSetting.__table__.create, checkfirst=True)
        async with async_resource_scope() as resources:
            resources.database = self.database
            resources.mysql = await AsyncMySQLClient.create(unix_socket=self.socket, user='root', db='async_qa')
            service = AsyncService(AsyncRepository(self.database))
            user = {'username': 'qa', 'is_admin': False}
            catalog = await service.change(user, {'action': 'create-folder', 'name': 'QA', 'prefix': 'qa_api', 'revision': 0})
            folder = catalog['folders'][0]['id']
            with self.assertRaises(Conflict):
                await service.change(user, {'action': 'create-api', 'folder_id': folder, 'revision': 0})
            catalog = await service.change(user, {'action': 'create-api', 'folder_id': folder, 'revision': 1})
            item = catalog['folders'][0]['apis'][0]['id']
            await service.change(user, {'action': 'publish', 'folder_id': folder, 'api_id': item, 'revision': 2,
                                       'definition': {'name': 'QA', 'method': 'POST', 'path': '/list', 'db': 'mysql',
                                                      'sql': 'SELECT ${id} AS id', 'params': {}, 'outputs': []}})
            app = FastAPI()
            app.include_router(manager_router)
            app.include_router(public_router)
            with patch('views.sql2api_view.aapproved_manager_user', return_value=user):
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://qa.test') as client:
                    response = await client.post('/jxai/apijson/manager/sql2api/catalog', json={})
                    self.assertEqual(response.status_code, 200)
                    response = await client.post('/jxai/apijson/sql2api/qa_api/list', json={'id': "quoted ' value"})
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.json()['rows'], [{'id': "quoted ' value"}])
