"""HTTP route tests for authentication, typed multipart input and persisted traces."""
import asyncio
import json
import unittest
import warnings
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi import FastAPI
from config import config
from models.workflow.service import WorkflowCapacityError, WorkflowService, WorkflowValidationError
from views.workflow_view import workflow_router, workflow_manager_router


class MemoryDatabase:
    last_error = None
    def execute_update(self, *_args):
        return 1


class WorkflowApiTest(unittest.TestCase):
    def test_manager_run_reports_capacity_as_retryable_http_status(self):
        app = FastAPI()
        app.include_router(workflow_manager_router)

        class Service:
            def create_run(self, *_args, **_kwargs):
                raise WorkflowCapacityError("工作流任务繁忙，请稍后重试")

        async def check():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                response = await client.post("/jxai/apijson/manager/workflows/7/run", json={})
                self.assertEqual(response.status_code, 429)
                self.assertIn("繁忙", response.json()["error"])

        with patch("views.workflow_view._manager_workflow", return_value=({"id": 7}, {"username": "owner"}, None)), \
                patch("views.workflow_view._input_and_uploads", return_value=({}, [])), \
                patch("views.workflow_view._service", return_value=Service()):
            asyncio.run(check())

    def test_published_run_reports_capacity_as_retryable_http_status(self):
        app = FastAPI()
        app.include_router(workflow_router)

        class Service:
            def get_workflow(self, _workflow_id):
                return {"id": 7, "api_enabled": True, "api_method": "GET",
                        "definition": {"nodes": [{"id": "start", "type": "start", "config": {}}]}}

            def create_run(self, *_args, **_kwargs):
                raise WorkflowCapacityError("工作流任务繁忙，请稍后重试")

        async def check():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                response = await client.get("/jxai/apijson/workflows/7/run")
                self.assertEqual(response.status_code, 429)

        with patch("views.workflow_view._service", return_value=Service()):
            asyncio.run(check())

    def test_manager_workflow_create_runs_auth_and_database_work_off_the_event_loop(self):
        import threading

        app = FastAPI()
        app.include_router(workflow_manager_router)
        event_loop_thread = threading.get_ident()
        worker_threads = []

        class Service:
            def create_workflow(self, name, description, definition, username):
                worker_threads.append(threading.get_ident())
                return {"id": 9, "name": name, "created_by": username}

        def current_user(_request):
            worker_threads.append(threading.get_ident())
            return {"username": "owner"}

        async def check():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                response = await client.post("/jxai/apijson/manager/workflows", json={"name": "example"})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["workflow"], {"id": 9, "name": "example", "created_by": "owner"})

        with patch("views.workflow_view._current_user", side_effect=current_user), patch(
            "views.workflow_view._service", return_value=Service()
        ):
            asyncio.run(check())

        self.assertEqual(len(worker_threads), 2)
        self.assertTrue(all(thread_id != event_loop_thread for thread_id in worker_threads))

    def test_ai_builder_generation_endpoint_is_removed(self):
        app = FastAPI()
        app.include_router(workflow_manager_router)
        self.assertNotIn("/jxai/apijson/manager/workflows/generate", app.openapi()["paths"])

        async def check():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                response = await client.post("/jxai/apijson/manager/workflows/generate", json={"prompt": "生成流程"})
                self.assertEqual(response.status_code, 422)
        asyncio.run(check())

    def test_published_run_methods_have_unique_openapi_operation_ids(self):
        app = FastAPI()
        app.include_router(workflow_router)

        with warnings.catch_warnings(record=True) as captured:
            warnings.simplefilter("always")
            schema = app.openapi()

        operations = schema["paths"]["/jxai/apijson/workflows/{workflow_id}/run"]
        self.assertNotEqual(operations["get"]["operationId"], operations["post"]["operationId"])
        self.assertFalse(any("Duplicate Operation ID" in str(item.message) for item in captured))

    def test_publish_route_receives_editable_interface_metadata(self):
        app = FastAPI()
        app.include_router(workflow_manager_router)
        captured = {}
        class Service:
            def get_workflow(self, _id): return {'id': 9, 'created_by': 'owner'}
            def publish_workflow(self, workflow_id, api_name, api_method, api_description):
                captured.update(id=workflow_id, name=api_name, method=api_method, description=api_description)
        async def check():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
                with patch('views.workflow_view._current_user', return_value={'username': 'owner'}):
                    response = await client.post('/jxai/apijson/manager/workflows/9/publish', json={
                        'api_name': '查询接口', 'api_method': 'GET', 'api_description': '按组织查询',
                    })
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(captured, {'id': 9, 'name': '查询接口', 'method': 'GET', 'description': '按组织查询'})
        with patch('views.workflow_view._service', return_value=Service()):
            asyncio.run(check())

    def test_get_published_workflow_reads_typed_query_parameters(self):
        app = FastAPI()
        app.include_router(workflow_router)
        workflow = {'id': 8, 'api_enabled': True, 'api_method': 'GET', 'definition': {'nodes': [
            {'id': 'start', 'type': 'start', 'config': {'input_params': [
                {'name': 'question', 'type': 'String'}, {'name': 'count', 'type': 'Integer'},
            ]}},
        ]}}
        captured = {}
        class Service:
            def get_workflow(self, _id): return workflow
            def create_run(self, _workflow, payload, _username, _uploads, request_auth=None, synchronous=False):
                captured['input'] = payload
                captured['synchronous'] = synchronous
                return 'get-run'
            def get_run(self, _run_id): return {'status': 'succeeded', 'output': {'value': '查询完成'}}
        async def check():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
                with patch('views.workflow_view._current_user', return_value=None):
                    response = await client.get('/jxai/apijson/workflows/8/run?question=hello&count=2')
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(captured['input'], {'question': 'hello', 'count': 2})
                    self.assertTrue(captured['synchronous'])
                    self.assertEqual(response.json()['output'], '查询完成')
                    self.assertEqual((await client.post('/jxai/apijson/workflows/8/run', json={})).status_code, 405)
        with patch('views.workflow_view._service', return_value=Service()):
            asyncio.run(check())

    def test_file_generation_api_returns_binary_attachment_synchronously(self):
        app = FastAPI()
        app.include_router(workflow_router)
        workflow = {'id': 12, 'api_enabled': True, 'api_method': 'POST', 'definition': {'nodes': [
            {'id': 'document', 'type': 'document'},
        ]}}
        class Service:
            def get_workflow(self, _id): return workflow
            def create_run(self, *_args, **kwargs):
                if not kwargs.get('synchronous'):
                    raise AssertionError('文件生成必须在请求内同步执行')
                return 'file-run'
            def get_run(self, _run_id):
                return {'status': 'succeeded', 'output': {'value': {'output': {
                    'kind': 'generated_file', 'filename': '报告.md', 'media_type': 'text/markdown',
                    'content_base64': '5L2g5aW9',
                }}}}
        async def check():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
                with patch('views.workflow_view._current_user', return_value=None):
                    response = await client.post('/jxai/apijson/workflows/12/run', json={})
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.content, '你好'.encode())
                    self.assertEqual(response.headers['content-type'], 'text/markdown; charset=utf-8')
                    self.assertIn("filename*=UTF-8''%E6%8A%A5%E5%91%8A.md", response.headers['content-disposition'])
        with patch('views.workflow_view._service', return_value=Service()):
            asyncio.run(check())

    def test_file_generation_api_renders_content_in_memory_without_temp_artifact(self):
        app = FastAPI()
        app.include_router(workflow_router)
        workflow = {'id': 13, 'api_enabled': True, 'api_method': 'POST', 'definition': {'nodes': [
            {'id': 'document', 'type': 'document'},
        ]}}
        run_id = 'b' * 32
        artifact_id = 'c' * 32
        class Service:
            def get_workflow(self, _id): return workflow
            def create_run(self, *_args, **_kwargs): return run_id
            def get_run(self, _run_id):
                return {'status': 'succeeded', 'output': {'value': {
                    'kind': 'generated_file', 'artifact_id': artifact_id, 'format': 'markdown',
                    'content': 'temporary report', 'filename': 'report.md', 'media_type': 'text/markdown',
                }}}
            def render_document_artifact(self, artifact): return artifact['content'].encode()
        async def check():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
                with patch('views.workflow_view._current_user', return_value=None):
                    response = await client.post('/jxai/apijson/workflows/13/run', json={})
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.content, b'temporary report')
        with patch('views.workflow_view._service', return_value=Service()):
            asyncio.run(check())

    def test_trial_download_only_serves_artifacts_recorded_for_that_run(self):
        app = FastAPI()
        app.include_router(workflow_router)
        workflow_id = 14
        run_id = 'e' * 32
        artifact_id = 'f' * 32
        workflow = {'id': workflow_id, 'api_enabled': True}
        class Service:
            def get_workflow(self, _id): return workflow
            def get_run(self, _run_id):
                return {'workflow_id': workflow_id, 'output': {'nodes': {'doc': {
                    'kind': 'generated_file', 'artifact_id': artifact_id, 'format': 'markdown',
                    'content': 'temporary report', 'filename': 'report.md', 'media_type': 'text/markdown',
                }}}}
            def render_document_artifact(self, artifact): return artifact['content'].encode()
        async def check():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
                with patch('views.workflow_view._current_user', return_value=None):
                    url = f'/jxai/apijson/workflows/{workflow_id}/runs/{run_id}/files/{artifact_id}'
                    response = await client.get(url)
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.content, b'temporary report')
                    self.assertIn('filename*=UTF-8', response.headers['content-disposition'])
                    denied = await client.get(url.replace(artifact_id, 'not-in-run'))
                    self.assertEqual(denied.status_code, 404)
        with patch('views.workflow_view._service', return_value=Service()):
            asyncio.run(check())

    def test_published_api_catalog_includes_url_and_declared_inputs(self):
        app = FastAPI()
        app.include_router(workflow_manager_router)
        class Service:
            def list_workflows(self, *_args):
                return [{'id': 3, 'name': '查询', 'description': '测试', 'api_enabled': 1}]
            def get_workflow(self, _id):
                return {'definition': {'nodes': [
                    {'type': 'start', 'config': {'input_params': [{'name': 'question', 'type': 'String', 'required': True}]}}
                ]}}
        async def check():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
                with patch('views.workflow_view._current_user', return_value={'username': 'owner'}):
                    response = await client.post('/jxai/apijson/manager/workflows/published', json={})
                    self.assertEqual(response.status_code, 200)
                    item = response.json()['apis'][0]
                    self.assertEqual(item['url'], '/jxai/apijson/workflows/3/run')
                    self.assertEqual(item['method'], 'POST')
                    self.assertEqual(item['input_params'][0]['name'], 'question')
        with patch('views.workflow_view._service', return_value=Service()):
            asyncio.run(check())

    def test_named_file_uploads_bind_independently(self):
        workflow = {'id': 1, 'definition': {'nodes': [
            {'id': 'start', 'type': 'start', 'config': {'input_params': [
                {'name': 'first', 'type': 'file', 'required': True},
                {'name': 'second', 'type': 'file', 'required': True},
            ]}},
            {'id': 'end', 'type': 'end', 'config': {'output': '{{ nodes.start.first.filename }}'}},
        ], 'edges': [{'source': 'start', 'target': 'end'}]}}
        service = WorkflowService(MemoryDatabase())
        service.get_run = lambda _run_id: {'status': 'succeeded'}
        captured = {}
        service._run_in_worker = lambda _workflow, _run_id, inputs, runtime_files: captured.update(
            inputs=inputs, runtime_files=runtime_files,
        )
        with self.assertRaisesRegex(WorkflowValidationError, 'second'):
            service.create_run(workflow, {}, 'tester', [('same.txt', b'one', 'text/plain', 'first')])
        service.create_run(workflow, {}, 'tester', [('same.txt', b'one', 'text/plain', 'first'), ('same.txt', b'two', 'text/plain', 'second')], synchronous=True)
        inputs = captured['inputs']
        self.assertNotEqual(inputs['first']['file_id'], inputs['second']['file_id'])
        self.assertEqual(inputs['first']['filename'], 'same.txt')
        self.assertEqual(set(captured['runtime_files'].values()), {b'one', b'two'})

    def test_manager_catalog_requires_login_and_multipart_keeps_field_names(self):
        app = FastAPI()
        app.include_router(workflow_manager_router)
        app.include_router(workflow_router)
        workflow = {'id': 1, 'created_by': 'tester', 'api_enabled': False}
        captured = {}
        class Service:
            def get_workflow(self, _id): return workflow
            def create_run(self, workflow, payload, username, uploads, request_auth=None):
                captured.update(input=payload, uploads=uploads, username=username)
                return 'test-run'
            def get_run(self, _run_id): return {'workflow_id': 1, 'run_id': 'test-run', 'status': 'succeeded'}
        async def check():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
                with patch('views.workflow_view._current_user', return_value=None):
                    self.assertEqual((await client.post('/jxai/apijson/manager/workflows/node-types', json={})).status_code, 401)
                    # 未登录 + 未发布：身份由 run.py 中间件判（此测试未挂中间件），端点只判发布状态。
                    self.assertEqual((await client.post('/jxai/apijson/workflows/1/run', json={'input': {}})).status_code, 403)
                with patch('views.workflow_view._current_user', return_value={'username': 'tester'}):
                    outputs = (await client.post('/jxai/apijson/manager/workflows/node-types', json={})).json()['outputs']
                    self.assertIn('llm', outputs)
                    self.assertEqual([item['name'] for item in outputs['ocr']], ['text', 'lines', 'count', 'value', 'structured'])
                    response = await client.post('/jxai/apijson/manager/workflows/1/run', data={'input': json.dumps({'question': 'read this'})}, files={'report': ('notes.txt', b'hello', 'text/plain')})
                    self.assertEqual(response.status_code, 202)
                    self.assertEqual(response.json()['run_id'], 'test-run')
                    self.assertEqual(response.json()['status_url'], '/jxai/apijson/manager/workflows/1/runs/test-run')
                    self.assertEqual(captured['input'], {'question': 'read this'})
                    self.assertEqual(captured['uploads'][0][3], 'report')
                    self.assertEqual(captured['username'], 'tester')
                    status = await client.post('/jxai/apijson/manager/workflows/1/runs/test-run', json={})
                    self.assertEqual(status.status_code, 200)
        with patch('views.workflow_view._service', return_value=Service()):
            asyncio.run(check())

    def test_other_manager_users_can_trial_run_and_read_only_their_run(self):
        app = FastAPI()
        app.include_router(workflow_manager_router)
        workflow = {'id': 31, 'created_by': 'alice', 'api_enabled': False}
        captured = {}

        class Service:
            def get_workflow(self, _id): return workflow
            def create_run(self, current, payload, username, uploads, request_auth=None):
                captured.update(username=username, payload=payload)
                return 'bob-run'
            def get_run(self, _run_id):
                return {'workflow_id': 31, 'run_id': 'bob-run', 'created_by': captured.get('username'), 'status': 'succeeded'}

        async def check():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
                with patch('views.workflow_view._current_user', return_value={'username': 'bob'}):
                    started = await client.post('/jxai/apijson/manager/workflows/31/run', json={'input': {'question': 'test'}})
                    self.assertEqual(started.status_code, 202)
                    self.assertEqual(captured, {'username': 'bob', 'payload': {'question': 'test'}})
                    status = await client.post('/jxai/apijson/manager/workflows/31/runs/bob-run', json={})
                    self.assertEqual(status.status_code, 200)
                with patch('views.workflow_view._current_user', return_value={'username': 'carol'}):
                    denied = await client.post('/jxai/apijson/manager/workflows/31/runs/bob-run', json={})
                    self.assertEqual(denied.status_code, 403)

        with patch('views.workflow_view._service', return_value=Service()):
            asyncio.run(check())

    def test_multipart_accepts_multiple_files_for_one_input(self):
        app = FastAPI()
        app.include_router(workflow_manager_router)
        captured = {}

        class Service:
            def get_workflow(self, _id): return {"id": 2, "created_by": "tester"}
            def create_run(self, _workflow, payload, _username, uploads, request_auth=None):
                captured.update(payload=payload, uploads=uploads)
                return "multi-run"
            def get_run(self, _run_id): return {"run_id": "multi-run", "status": "succeeded"}

        async def check():
            files = [
                ("images", ("one.png", b"one", "image/png")),
                ("images", ("two.png", b"two", "image/png")),
            ]
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
                with patch("views.workflow_view._current_user", return_value={"username": "tester"}):
                    response = await client.post(
                        "/jxai/apijson/manager/workflows/2/run",
                        data={"input": "{}"},
                        files=files,
                    )
            self.assertEqual(response.status_code, 202)
            self.assertEqual(response.json()['run_id'], 'multi-run')
            self.assertEqual(response.json()['status_url'], '/jxai/apijson/manager/workflows/2/runs/multi-run')
            self.assertEqual([item[0] for item in captured["uploads"]], ["one.png", "two.png"])
            self.assertEqual([item[3] for item in captured["uploads"]], ["images", "images"])

        with patch("views.workflow_view._service", return_value=Service()):
            asyncio.run(check())

    def test_debug_run_is_independent_of_published_api_method(self):
        app = FastAPI()
        app.include_router(workflow_manager_router)
        app.include_router(workflow_router)
        workflow = {'id': 21, 'created_by': 'owner', 'api_enabled': True, 'api_method': 'GET', 'definition': {'nodes': [
            {'id': 'start', 'type': 'start', 'config': {'input_params': []}},
        ]}}
        captured = {}
        class Service:
            def get_workflow(self, _id): return workflow
            def create_run(self, _workflow, payload, username, uploads, request_auth=None, synchronous=False):
                captured.update(
                    payload=payload, username=username, uploads=uploads,
                    request_auth=request_auth, synchronous=synchronous,
                )
                return 'debug-run'
            def get_run(self, _run_id):
                return {'status': 'succeeded', 'output': {'value': 'done'}}
        async def check():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
                client.cookies.set(config.MANAGER_COOKIE_NAME, 'manager-session')
                with patch('views.workflow_view._current_user', return_value={'username': 'owner'}):
                    workflow['api_enabled'] = False
                    unpublished_debug = await client.post(
                        '/jxai/apijson/manager/workflows/21/run',
                        json={'input': {'org_no': '36401'}},
                    )
                    self.assertEqual(unpublished_debug.status_code, 202)
                    self.assertEqual(captured['username'], 'owner')
                    self.assertEqual(captured['request_auth'], {'origin': 'http://test'})
                    workflow['api_enabled'] = True
                    response = await client.post('/jxai/apijson/manager/workflows/21/run', json={'input': {'org_no': '36401'}})
                    self.assertEqual(response.status_code, 202)
                    self.assertEqual(response.json()['status_url'], '/jxai/apijson/manager/workflows/21/runs/debug-run')
                    self.assertEqual(captured['payload'], {'org_no': '36401'})
                    self.assertEqual((await client.post('/jxai/apijson/workflows/21/run', json={})).status_code, 405)
                    response = await client.get('/jxai/apijson/workflows/21/run')
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.json()['output'], 'done')
                    self.assertTrue(captured['synchronous'])
                    self.assertEqual(captured['request_auth'], {'origin': 'http://test'})
        with patch('views.workflow_view._service', return_value=Service()):
            asyncio.run(check())

    def test_manager_file_upload_run_returns_before_execution_finishes(self):
        app = FastAPI()
        app.include_router(workflow_manager_router)
        workflow = {'id': 22, 'created_by': 'owner', 'definition': {'nodes': [
            {'id': 'start', 'type': 'start', 'config': {'input_params': [{'name': 'file', 'type': 'file'}]}},
            {'id': 'end', 'type': 'end', 'config': {'output': '{{ input.file.filename }}'}},
        ], 'edges': [{'source': 'start', 'target': 'end'}]}}
        captured = {}

        class Service:
            def get_workflow(self, _id): return workflow
            def create_run(self, _workflow, payload, _username, uploads, request_auth=None):
                captured.update(payload=payload, uploads=uploads)
                return 'debug-file-run'
            def get_run(self, run_id):
                return {'workflow_id': 22, 'run_id': run_id, 'status': 'running', 'output': {
                    'trace': [{'node_id': 'start', 'status': 'succeeded'}],
                }}

        async def check():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
                with patch('views.workflow_view._current_user', return_value={'username': 'owner'}):
                    response = await client.post(
                        '/jxai/apijson/manager/workflows/22/run',
                        data={'input': '{}'},
                        files={'file': ('notes.txt', b'hello', 'text/plain')},
                    )
                    self.assertEqual(response.status_code, 202)
                    self.assertEqual(response.json()['run_id'], 'debug-file-run')
                    self.assertEqual(response.json()['status_url'], '/jxai/apijson/manager/workflows/22/runs/debug-file-run')
                    status = await client.post('/jxai/apijson/manager/workflows/22/runs/debug-file-run', json={})
                    self.assertEqual(status.json()['run']['output']['trace'][0]['status'], 'succeeded')

        with patch('views.workflow_view._service', return_value=Service()):
            asyncio.run(check())
        self.assertEqual(captured['uploads'][0][:3], ('notes.txt', b'hello', 'text/plain'))

    def test_history_is_only_visible_to_owner_or_admin(self):
        app = FastAPI()
        app.include_router(workflow_manager_router)
        class Service:
            def get_workflow(self, _id): return {'id': 2, 'created_by': 'owner', 'api_enabled': True}
            def list_runs(self, _id): return [{'run_id': 'history', 'workflow_id': 2}]
        async def check():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
                for user, expected in [(None, 401), ({'username': 'other'}, 403), ({'username': 'owner'}, 200), ({'username': 'admin', 'is_admin': True}, 200)]:
                    with patch('views.workflow_view._current_user', return_value=user):
                        response = await client.post('/jxai/apijson/manager/workflows/2/runs', json={})
                        self.assertEqual(response.status_code, expected)
                        if expected == 200:
                            self.assertEqual(response.json()['runs'][0]['run_id'], 'history')
        with patch('views.workflow_view._service', return_value=Service()):
            asyncio.run(check())

    def test_cancel_debug_run_requires_run_access_and_returns_updated_status(self):
        app = FastAPI()
        app.include_router(workflow_manager_router)
        workflow = {'id': 8, 'created_by': 'owner'}
        captured = {}

        class Service:
            def get_workflow(self, _id): return workflow
            def get_run(self, run_id): return {'workflow_id': 8, 'run_id': run_id, 'created_by': 'owner', 'status': 'running'}
            def request_run_cancellation(self, workflow_id, run_id):
                captured.update(workflow_id=workflow_id, run_id=run_id)
                return {'workflow_id': workflow_id, 'run_id': run_id, 'status': 'cancelling'}

        async def check():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
                with patch('views.workflow_view._current_user', return_value={'username': 'owner'}):
                    response = await client.post('/jxai/apijson/manager/workflows/8/runs/run-1/cancel', json={})
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.json()['run']['status'], 'cancelling')
                with patch('views.workflow_view._current_user', return_value={'username': 'other'}):
                    denied = await client.post('/jxai/apijson/manager/workflows/8/runs/run-1/cancel', json={})
                    self.assertEqual(denied.status_code, 403)
            self.assertEqual(captured, {'workflow_id': 8, 'run_id': 'run-1'})

        with patch('views.workflow_view._service', return_value=Service()):
            asyncio.run(check())

    def test_published_workflow_is_callable_after_middleware_authentication(self):
        """路由只负责发布状态；管理台会话或已配置 BDA 的鉴权由全局中间件负责。"""
        app = FastAPI()
        app.include_router(workflow_router)
        workflow = {'id': 2, 'created_by': 'owner', 'api_enabled': True, 'definition': {'nodes': [], 'edges': []}}
        captured = {}
        class Service:
            def get_workflow(self, _id): return workflow
            def get_run(self, _id): return {'workflow_id': 2, 'run_id': 'abc', 'status': 'succeeded', 'output': {'value': '运行完成'}}
            def create_run(self, workflow, payload, username, uploads, request_auth=None, synchronous=False):
                captured['username'] = username
                captured['synchronous'] = synchronous
                return 'test-run'
        async def check():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
                with patch('views.workflow_view._current_user', return_value=None):
                    response = await client.post('/jxai/apijson/workflows/2/run', json={'input': {'question': 'hi'}})
                    self.assertEqual(response.status_code, 200)
                    self.assertEqual(response.json()['output'], '运行完成')
                    self.assertEqual(captured['username'], 'api')
                    self.assertTrue(captured['synchronous'])
                    self.assertEqual((await client.post('/jxai/apijson/workflows/2/runs/abc', json={})).status_code, 200)
                # 别的用户（管理台会话）不能调未发布、也不属于自己的工作流。
                workflow['api_enabled'] = False
                with patch('views.workflow_view._current_user', return_value={'username': 'other'}):
                    self.assertEqual((await client.post('/jxai/apijson/workflows/2/run', json={'input': {}})).status_code, 403)
                    self.assertEqual((await client.post('/jxai/apijson/workflows/2/runs/abc', json={})).status_code, 403)
        with patch('views.workflow_view._service', return_value=Service()):
            asyncio.run(check())

    def test_published_ocr_workflow_returns_trial_json_synchronously(self):
        app = FastAPI()
        app.include_router(workflow_router)
        workflow = {'id': 24, 'api_enabled': True, 'api_method': 'POST', 'definition': {'nodes': [
            {'id': 'start', 'type': 'start', 'config': {'input_params': [{'name': 'image', 'type': 'File'}]}},
            {'id': 'ocr', 'type': 'ocr'},
            {'id': 'end', 'type': 'end'},
        ]}}
        captured = {}

        class Service:
            output_value = None
            def get_workflow(self, _id): return workflow
            def create_run(self, _workflow, payload, _username, _uploads, request_auth=None, synchronous=False):
                captured.update(payload=payload, synchronous=synchronous)
                return 'ocr-run'
            def get_run(self, _run_id):
                return {'status': 'succeeded', 'output': {'value': self.output_value}}

        async def check():
            expected = {'title': 'OCR 结果', 'items': ['甲', '乙']}
            cases = [
                ('```json\n{"title":"OCR 结果","items":["甲","乙"]}\n```', expected),
                (json.dumps(expected, ensure_ascii=False, indent=2), expected),
                (' [ {"text": "甲"}, {"text": "乙"} ] ', [{'text': '甲'}, {'text': '乙'}]),
                (expected, expected),
                ('识别完成', '识别完成'),
                ('{"title":', '{"title":'),
                ('123', '123'),
                ('"普通文本"', '"普通文本"'),
            ]
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
                with patch('views.workflow_view._current_user', return_value=None):
                    for value, expected_output in cases:
                        with self.subTest(value=value):
                            service.output_value = value
                            response = await client.post('/jxai/apijson/workflows/24/run', json={'input': {}})
                            self.assertEqual(response.status_code, 200)
                            self.assertEqual(response.json(), {
                                'success': True, 'run_id': 'ocr-run', 'status': 'succeeded',
                                'output': expected_output,
                            })
            self.assertTrue(captured['synchronous'])

        service = Service()
        with patch('views.workflow_view._service', return_value=service):
            asyncio.run(check())

    def test_published_json_workflow_normalizes_real_end_node_content_binding(self):
        from unittest.mock import AsyncMock

        app = FastAPI()
        app.include_router(workflow_router)
        workflow = {'id': 25, 'api_enabled': True, 'definition': {
            'version': 2,
            'nodes': [
                {'id': 'start', 'type': 'start', 'config': {}},
                {'id': 'llm', 'type': 'llm', 'config': {'prompt': '提取文字', 'output_format': 'json'}},
                {'id': 'end', 'type': 'end', 'config': {'output': '{{ nodes.llm.content }}'}},
            ],
            'edges': [{'source': 'start', 'target': 'llm'}, {'source': 'llm', 'target': 'end'}],
        }}
        expected = {'title': 'OCR 结果', 'data': [{'text': '甲', 'score': 0}]}
        llm = AsyncMock()
        llm.achat.return_value = {'success': True, 'data': {'choices': [
            {'message': {'content': '结果如下：```json\n' + json.dumps(expected, ensure_ascii=False) + '\n```'}},
        ]}, 'timings': {'http_ms': 20.0, 'completion_tokens': 15}}
        run = {}
        service = WorkflowService.__new__(WorkflowService)
        service.mysql_client = MemoryDatabase()
        service.get_workflow = lambda _id: workflow
        service.get_run = lambda _id: run
        service.get_run_status = lambda _id: run.get('status', 'running')

        def update_run(_id, status, **fields):
            run['status'] = status
            if 'output_json' in fields:
                run['output'] = fields['output_json']
            if 'error_text' in fields:
                run['error'] = fields['error_text']

        service._update_run = update_run

        async def check():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
                for binding in ('content', 'value', 'output'):
                    with self.subTest(binding=binding):
                        workflow['definition']['nodes'][-1]['config']['output'] = '{{ nodes.llm.' + binding + ' }}'
                        response = await client.post('/jxai/apijson/workflows/25/run', json={'input': {}})
                        self.assertEqual(response.status_code, 200)
                        self.assertEqual(response.json()['output'], expected)
                        self.assertEqual(run['output']['nodes']['llm']['value'], expected)
                        self.assertEqual(isinstance(run['output']['value'], str), binding == 'content')
                        trace = run['output']['trace']
                        llm_metrics = next(entry['metrics'] for entry in trace if entry['node_id'] == 'llm')
                        self.assertEqual(llm_metrics['retry_count'], 0)
                        self.assertEqual(llm_metrics['attempts'][0]['completion_tokens'], 15)
                        self.assertNotIn('metrics', response.json()['output'])

        with patch('views.workflow_view._service', return_value=service), patch(
            'views.workflow_view._current_user', return_value=None
        ), patch('models.workflow.service.get_llm_client', return_value=llm):
            asyncio.run(check())


if __name__ == '__main__':
    unittest.main()
