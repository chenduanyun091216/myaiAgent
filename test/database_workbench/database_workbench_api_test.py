import asyncio
import io
import unittest
from unittest.mock import patch

import httpx
from fastapi import FastAPI

from models.database_workbench.service import DatabaseWorkbenchService, DatabaseWorkbenchWriteConfirmationRequired
from views.database_workbench_view import database_workbench_router


class Service:
    def list_objects(self, database):
        return {"database": database, "tables": [{"name": "staff", "type": "BASE TABLE"}], "views": [], "routines": []}

    def apply_table_changes(self, *args):
        raise DatabaseWorkbenchWriteConfirmationRequired("ALTER", "ALTER TABLE `staff` DROP COLUMN `old_value`")

    def get_oracle_table_properties(self, database, name):
        return {"database": database, "name": name, "properties_loaded": True, "indexes": []}

    def get_object(self, database, name, object_type, include_properties=True):
        return {
            "database": database, "name": name, "object_type": "TABLE",
            "columns": [], "unique_keys": [], "properties_loaded": include_properties,
            "indexes": [], "constraints": [], "foreign_keys": [], "partitions": {"items": []},
            "ddl": "", "ddl_loaded": False,
        }


class QueryClient:
    last_error = None

    def __init__(self):
        self.responses = [[], [{"table_name": "test_views1"}]]

    def execute_query(self, sql, params=None):
        self.last_error = None
        return self.responses.pop(0)


class DdlService:
    def get_object_ddl(self, database, name, object_type, table_detail=None):
        return {"database": database, "name": name, "object_type": object_type, "ddl": "CREATE TABLE STAFF (ID NUMBER)"}


class DatabaseWorkbenchApiTest(unittest.TestCase):
    def setUp(self):
        from views import database_workbench_view as view
        from models.database_workbench.metadata_cache import MetadataCache
        self.enterContext(patch.object(view, '_online_service', side_effect=lambda: view._service()))
        self.enterContext(patch.object(view, 'MetadataCache', MetadataCache))

    def test_large_table_export_requires_confirmation_before_csv_generation(self):
        app = FastAPI()
        app.include_router(database_workbench_router)
        exported = io.BytesIO(b'first 20000 rows')
        with patch('models.database_workbench.async_export.probe_export_data', return_value={'rows': 20_001, 'truncated': True}) as probe, \
             patch('models.database_workbench.async_export.export_data', return_value={'file': exported, 'filename': 'staff.csv', 'rows': 20_000, 'truncated': True}) as export:
            async def check():
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
                    with patch('views.database_workbench_view.approved_manager_user', return_value={'username': 'alice', 'status': 'approved', 'is_admin': True, 'allowed_menus': ['data-distribution:query']}), \
                         patch('views.database_workbench_view._service', return_value=Service()):
                        first = await client.post('/jxai/apijson/manager/r/08', json={'database': 'mysql', 'table': 'staff'})
                        self.assertEqual(first.json()['requires_confirmation'], True)
                        export.assert_not_called()
                        second = await client.post('/jxai/apijson/manager/r/08', json={
                            'database': 'mysql', 'table': 'staff', 'confirm_large_export': True,
                        })
                        self.assertEqual(second.status_code, 200)
                        self.assertEqual(second.headers['x-export-truncated'], 'true')
                        self.assertEqual(second.content, b'first 20000 rows')
                        export.assert_called_once()
            asyncio.run(check())
        probe.assert_called_once()

    def test_objects_route_requires_login_and_returns_metadata(self):
        read_patch = patch("models.database_workbench.metadata_cache.MetadataCache._read", return_value=None)
        claim_patch = patch("models.database_workbench.metadata_cache.MetadataCache._claim", return_value=None)
        read_patch.start()
        claim_patch.start()
        self.addCleanup(read_patch.stop)
        self.addCleanup(claim_patch.stop)
        app = FastAPI()
        app.include_router(database_workbench_router)
        request_body = app.openapi()["paths"]["/jxai/apijson/manager/r/01"]["post"]["requestBody"]
        self.assertIn("application/json", request_body["content"])

        async def check():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                with patch("views.database_workbench_view.approved_manager_user", return_value=None):
                    self.assertEqual((await client.post("/jxai/apijson/manager/r/01", json={"database": "mysql"})).status_code, 401)
                with patch("views.database_workbench_view.approved_manager_user", return_value={"username": "alice", "status": "approved", "allowed_menus": ["data-distribution:query"]}), \
                     patch("views.database_workbench_view._service", return_value=Service()):
                    response = await client.post("/jxai/apijson/manager/r/01", json={"database": "mysql"})
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.json()["tables"][0]["name"], "staff")

        asyncio.run(check())

    def test_objects_route_rejects_users_without_workbench_permission(self):
        app = FastAPI()
        app.include_router(database_workbench_router)

        async def check():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
                for allowed_menus in (['dashboard'], ['dashboard', 'data-distribution:database-workbench'], ['dashboard', 'common-tools:database-workbench'], ['dashboard', 'database-workbench']):
                    user = {'username': 'alice', 'status': 'approved', 'is_admin': False, 'allowed_menus': allowed_menus}
                    with patch('views.database_workbench_view.approved_manager_user', return_value=user), \
                         patch('views.database_workbench_view._service', side_effect=AssertionError('unauthorized request reached service')):
                        response = await client.post('/jxai/apijson/manager/r/01', json={'database': 'mysql'})
                    self.assertEqual(response.status_code, 403)
                    self.assertEqual(response.json()['error'], '当前角色无权访问数据工坊')

        asyncio.run(check())

    def test_all_workbench_routes_enforce_the_workbench_permission(self):
        app = FastAPI()
        app.include_router(database_workbench_router)
        paths = (
            '01', '02', '03', '04', '05', '06', '07', '08', '09', '10', '11', '12', '13', '14', '15',
            '16/status', '16/refresh',
        )

        async def check():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
                user = {'username': 'alice', 'status': 'approved', 'is_admin': False, 'allowed_menus': ['dashboard', 'data-distribution:database-workbench']}
                with patch('views.database_workbench_view.approved_manager_user', return_value=user), \
                     patch('views.database_workbench_view._service', side_effect=AssertionError('unauthorized request reached service')), \
                     patch('views.database_workbench_view._ai_sql_service', side_effect=AssertionError('unauthorized request reached AI SQL service')):
                    for path in paths:
                        response = await client.post('/jxai/apijson/manager/r/' + path, json={})
                        self.assertEqual(response.status_code, 403, path)

        asyncio.run(check())

    def test_schema_and_data_routes_document_json_bodies_and_schema_requires_confirmation(self):
        read_patch = patch("models.database_workbench.metadata_cache.MetadataCache._read", return_value=None)
        claim_patch = patch("models.database_workbench.metadata_cache.MetadataCache._claim", return_value=None)
        read_patch.start()
        claim_patch.start()
        self.addCleanup(read_patch.stop)
        self.addCleanup(claim_patch.stop)
        app = FastAPI()
        app.include_router(database_workbench_router)
        schema = app.openapi()["paths"]
        for path in (
            "/jxai/apijson/manager/r/02",
            "/jxai/apijson/manager/r/13",
            "/jxai/apijson/manager/r/14",
            "/jxai/apijson/manager/r/03",
            "/jxai/apijson/manager/r/04",
            "/jxai/apijson/manager/r/05",
            "/jxai/apijson/manager/r/06",
        ):
            self.assertIn("application/json", schema[path]["post"]["requestBody"]["content"])

        async def check():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                with patch("views.database_workbench_view.approved_manager_user", return_value={"username": "admin", "status": "approved", "is_admin": True, "allowed_menus": ["data-distribution:query"]}), \
                     patch("views.database_workbench_view._service", return_value=Service()):
                    response = await client.post(
                        "/jxai/apijson/manager/r/05",
                        json={"database": "mysql", "table": "staff", "proposed": {}, "confirm_write": False},
                    )
                    self.assertEqual(response.status_code, 409)
                    self.assertTrue(response.json()["requires_confirmation"])
                    self.assertIn("DROP COLUMN", response.json()["sql"])

                    properties = await client.post(
                        "/jxai/apijson/manager/r/14",
                        json={"database": "oracle", "name": "STAFF"},
                    )
                    self.assertEqual(properties.status_code, 200)
                    self.assertTrue(properties.json()["properties_loaded"])

        asyncio.run(check())

    def test_view_query_editability_route_returns_read_only_success(self):
        app = FastAPI()
        app.include_router(database_workbench_router)
        service = DatabaseWorkbenchService(mysql_client=QueryClient())

        async def check():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                with patch("views.database_workbench_view.approved_manager_user", return_value={"username": "admin", "status": "approved", "is_admin": True, "allowed_menus": ["data-distribution:query"]}), \
                     patch("views.database_workbench_view._service", return_value=service):
                    response = await client.post(
                        "/jxai/apijson/manager/r/03",
                        json={"database": "mysql", "sql": "SELECT * FROM `test_views1` LIMIT 50", "columns": ["id", "name"]},
                    )
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.json(), {"editable": False, "reason": "视图查询结果只读"})

        asyncio.run(check())

    def test_table_ddl_route_loads_script_on_demand_and_requires_login(self):
        read_patch = patch("models.database_workbench.metadata_cache.MetadataCache._read", return_value=None)
        claim_patch = patch("models.database_workbench.metadata_cache.MetadataCache._claim", return_value=None)
        read_patch.start()
        claim_patch.start()
        self.addCleanup(read_patch.stop)
        self.addCleanup(claim_patch.stop)
        app = FastAPI()
        app.include_router(database_workbench_router)

        async def check():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                with patch("views.database_workbench_view.approved_manager_user", return_value=None):
                    response = await client.post("/jxai/apijson/manager/r/13", json={})
                    self.assertEqual(response.status_code, 401)
                with patch("views.database_workbench_view.approved_manager_user", return_value={"username": "admin", "status": "approved", "allowed_menus": ["data-distribution:query"]}), \
                     patch("views.database_workbench_view._service", return_value=DdlService()):
                    response = await client.post(
                        "/jxai/apijson/manager/r/13",
                        json={"database": "oracle", "name": "STAFF", "object_type": "TABLE"},
                    )
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.json()["ddl"], "CREATE TABLE STAFF (ID NUMBER)")

        asyncio.run(check())

    def test_all_workbench_routes_reject_requests_without_a_manager_session(self):
        read_patch = patch("models.database_workbench.metadata_cache.MetadataCache._read", return_value=None)
        claim_patch = patch("models.database_workbench.metadata_cache.MetadataCache._claim", return_value=None)
        read_patch.start()
        claim_patch.start()
        self.addCleanup(read_patch.stop)
        self.addCleanup(claim_patch.stop)
        app = FastAPI()
        app.include_router(database_workbench_router)
        paths = (
            "/jxai/apijson/manager/r/01",
            "/jxai/apijson/manager/r/02",
            "/jxai/apijson/manager/r/13",
            "/jxai/apijson/manager/r/03",
            "/jxai/apijson/manager/r/04",
            "/jxai/apijson/manager/r/05",
            "/jxai/apijson/manager/r/06",
        )

        async def check():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                with patch("views.database_workbench_view.approved_manager_user", return_value=None), \
                     patch("views.database_workbench_view._service", side_effect=AssertionError("unauthenticated request reached service")):
                    for path in paths:
                        response = await client.post(path, json={})
                        self.assertEqual(response.status_code, 401, path)

        asyncio.run(check())
