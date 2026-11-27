"""Swagger contract, authentication and automatic route discovery regressions."""
import asyncio
import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest
from unittest.mock import patch

import httpx
from fastapi import Body, FastAPI
from fastapi.openapi.models import OpenAPI
from jinja2 import Environment, FileSystemLoader
from pydantic import BaseModel, Field

from utils.openapi_docs import CONTRACTS, HTTP_METHODS, PAGE_PATHS, install_openapi_details
from utils.openapi_workspaces import WORKFLOW_DEFINITION, TASK_INPUT

ROOT = Path(__file__).resolve().parents[2]


def create_documented_app():
    import run
    with patch.dict(os.environ, {'_DB_INIT_DONE': '1'}), patch('run.preload_clients'):
        return run.create_app()


class SwaggerDocsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = create_documented_app()
        cls.schema = cls.app.openapi()

    def test_scene_interfaces_share_category_and_business_names(self):
        expected = {
            '/jxai/apijson/scene/objs/search_cj': '数字鹰眼鹰眼速查',
            '/jxai/apijson/scene/ocr_evaluation/parse': '劳务驻点队伍评价ocr识别',
            '/jxai/apijson/scene/ocr_evaluation/parse_plus': '劳务驻点队伍评价 OCR 优化接口',
        }
        for path, summary in expected.items():
            operation = self.schema['paths'][path]['post']
            self.assertEqual(operation['tags'], ['场景接口'])
            self.assertEqual(operation['summary'], summary)
        ocr_path = '/jxai/apijson/scene/ocr_evaluation/parse'
        self.assertNotIn('/jxai/apijson/manager/scene/ocr_evaluation/parse', self.schema['paths'])
        self.assertEqual(self.schema['paths'][ocr_path]['post']['security'], [{'ManagerSession': []}])
        self.assertEqual(self.schema['paths'][ocr_path + '_plus']['post']['security'], [{'ManagerSession': []}])
        tag = next(item for item in self.schema['tags'] if item['name'] == '场景接口')
        self.assertIn('特定场景', tag['description'])
        self.assertIn('常规功能', tag['description'])

    def test_all_api_routes_have_descriptions_and_examples(self):
        OpenAPI.model_validate(self.schema)
        routes = {(method, path) for path, item in self.schema['paths'].items()
                  for method in item if method in HTTP_METHODS}
        self.assertEqual(routes, set(CONTRACTS))
        self.assertTrue(PAGE_PATHS.isdisjoint(self.schema['paths']))
        operation_ids = []
        for method, path in routes:
            with self.subTest(method=method, path=path):
                operation = self.schema['paths'][path][method]
                operation_ids.append(operation['operationId'])
                for key in ('summary', 'description', 'tags'):
                    self.assertTrue(operation[key])
                for parameter in operation.get('parameters', []):
                    self.assertTrue(parameter.get('description'), parameter)
                    self.assertIn('example', parameter)
                if method == 'get':
                    self.assertNotIn('requestBody', operation)
                for media in operation.get('requestBody', {}).get('content', {}).values():
                    self.assertIn('example', media)
                    self.assertTrue(media['schema'])
                for code, result in operation['responses'].items():
                    if code == '422':  # FastAPI's native validation model
                        continue
                    self.assertTrue(result['description'])
                    for media in result.get('content', {}).values():
                        self.assertTrue(media['schema'])
                        if media['schema'].get('format') != 'binary':
                            self.assertIn('example', media)
        self.assertEqual(len(operation_ids), len(set(operation_ids)))

    def test_http_media_and_async_contracts_match_handlers(self):
        paths = self.schema['paths']
        upload = paths['/jxai/apijson/chromadb/import']['post']
        self.assertIn('multipart/form-data', upload['requestBody']['content'])
        self.assertIn('202', upload['responses'])
        self.assertNotIn('200', upload['responses'])
        upload_response = upload['responses']['202']['content']['application/json']
        self.assertEqual(set(upload_response['example']), {'success', 'code', 'message', 'data'})
        self.assertEqual(upload_response['example']['code'], 0)
        self.assertEqual(upload_response['example']['data'], '<AES-ECB/PKCS7 Base64>')
        self.assertEqual(set(upload_response['x-business-response-example']),
                         {'success', 'task_id', 'status', 'file'})
        self.assertIn('201', paths['/jxai/apijson/manager/register']['post']['responses'])
        stream = paths['/jxai/apijson/manager/data-import/run']['post']['responses']['200']['content']
        self.assertIn('text/event-stream', stream)
        encrypted_stream = stream['text/event-stream']
        self.assertIn('data: <AES-ECB/PKCS7 Base64>', encrypted_stream['example'])
        self.assertIn('"stage":"writing"', encrypted_stream['x-business-response-example'])
        self.assertNotIn('/jxai/apijson/session/chat/stream', paths)
        encrypted_stream = paths['/jxai/apijson/sessions/chat/stream']['post']['responses']['200']['content']['text/event-stream']
        self.assertIn('data: <AES-ECB/PKCS7 Base64>', encrypted_stream['example'])
        self.assertIn('"content":"你好"', encrypted_stream['x-business-response-example'])
        download = paths['/jxai/apijson/files/{file_id}/download']['get']['responses']['200']
        self.assertEqual(download['content']['application/octet-stream']['schema']['format'], 'binary')
        self.assertIn('Content-Disposition', download['headers'])
        self.assertNotIn('/jxai/apijson/session/chat', paths)
        session = paths['/jxai/apijson/sessions/chat']['post']['requestBody']['content']['application/json']['schema']
        self.assertTrue({'session_id', 'content'}.issubset(session['required']))
        self.assertEqual(paths['/jxai/apijson/check']['get']['security'], [])
        self.assertEqual(paths['/jxai/apijson/manager/me']['post']['security'], [{'ManagerSession': []}])
        self.assertIn({'BdaCredential': []}, paths['/jxai/apijson/sessions/chat']['post']['security'])
        self.assertNotIn('get', paths['/jxai/apijson/agent/sql_search/tables'])
        self.assertIn('post', paths['/jxai/apijson/agent/sql_search/tables'])

    def test_common_tools_sql_pagination_is_documented(self):
        operation = self.schema['paths']['/jxai/apijson/manager/common-tools/r/01']['post']
        request_schema = operation['requestBody']['content']['application/json']['schema']
        self.assertEqual(request_schema['properties']['page']['default'], 1)
        response = operation['responses']['200']['content']['application/json']
        self.assertIn('has_more', response['x-business-response-schema']['properties'])
        self.assertIn('has_more', response['x-business-response-example'])

    def test_database_workbench_contracts_cover_encryption_and_write_confirmation(self):
        paths = self.schema['paths']
        path_names = (
            '/jxai/apijson/manager/r/01',
            '/jxai/apijson/manager/r/02',
            '/jxai/apijson/manager/r/13',
            '/jxai/apijson/manager/r/14',
            '/jxai/apijson/manager/r/03',
            '/jxai/apijson/manager/r/04',
            '/jxai/apijson/manager/r/05',
            '/jxai/apijson/manager/r/06',
            '/jxai/apijson/manager/r/07',
            '/jxai/apijson/manager/r/08',
            '/jxai/apijson/manager/r/09',
            '/jxai/apijson/manager/r/10',
        )
        for path in path_names:
            with self.subTest(path=path):
                operation = paths[path]['post']
                self.assertTrue(operation['requestBody']['x-request-encryption-required'])
                self.assertIn('401', operation['responses'])
        for path in (
            '/jxai/apijson/manager/r/05',
            '/jxai/apijson/manager/r/06',
            '/jxai/apijson/manager/r/10',
        ):
            with self.subTest(path=path):
                operation = paths[path]['post']
                self.assertIn('403', operation['responses'])
                confirmation = operation['responses']['409']['content']['application/json']['x-business-response-example']
                self.assertTrue(confirmation['requires_confirmation'])

        for path in (
            '/jxai/apijson/manager/common-tools/database/execute',
            '/jxai/apijson/manager/database-workbench/objects',
            '/jxai/apijson/manager/database-workbench/objects/detail',
            '/jxai/apijson/manager/database-workbench/query/editability',
            '/jxai/apijson/manager/database-workbench/schema/preview',
            '/jxai/apijson/manager/database-workbench/schema/apply',
            '/jxai/apijson/manager/database-workbench/data/update',
            '/jxai/apijson/manager/database-workbench/table/action',
            '/jxai/apijson/manager/database-workbench/data/export',
        ):
            self.assertNotIn(path, paths)

    def test_mandatory_request_encryption_and_swagger_plaintext_display_are_documented(self):
        paths = self.schema['paths']
        encrypted = paths['/jxai/apijson/llm/chat']['post']
        self.assertFalse(any(item.get('name') == 'X-Request-Encrypted' for item in encrypted.get('parameters', [])))
        self.assertEqual(encrypted['requestBody']['x-encrypted-wire-format']['type'], 'string')
        self.assertTrue(encrypted['requestBody']['x-request-encryption-required'])
        self.assertIn('Swagger Try it out 编辑明文业务 JSON，实际请求自动加密', encrypted['requestBody']['description'])
        self.assertIn('X-Request-Encrypted: AES', encrypted['requestBody']['description'])
        self.assertIn('application/json', encrypted['requestBody']['content'])
        self.assertEqual(encrypted['requestBody']['content']['application/json']['schema'].get('type'), 'object')
        for status in ('400', '415'):
            self.assertIn(status, paths['/jxai/apijson/manager/me']['post']['responses'])
        self.assertIn('Swagger Try it out 以明文编辑和展示，实际请求自动加密', self.schema['info']['description'])
        for path in ('/jxai/apijson/manager/files/query', '/jxai/apijson/manager/personal-favorites/query',
                     '/jxai/apijson/manager/scheduler/tasks/{task_id}/runs'):
            example = paths[path]['post']['responses']['200']['content']['application/json']['example']
            self.assertTrue({'pageSize', 'pageNum', 'total'}.issubset(example), path)
        for path, method in (
            ('/jxai/apijson/manager/login', 'post'),
            ('/jxai/apijson/manager/register', 'post'),
            ('/jxai/apijson/manager/users', 'post'),
            ('/jxai/apijson/manager/users/{username}', 'put'),
            ('/jxai/apijson/sessions/chat/config', 'post'),
        ):
            with self.subTest(path=path, method=method):
                self.assertFalse(any(item.get('name') == 'X-Request-Encrypted'
                                     for item in paths[path][method].get('parameters', [])))
        for path in (
            '/jxai/apijson/scene/objs/search_cj', '/jxai/apijson/templates/chat',
            '/jxai/apijson/sessions/chat', '/jxai/apijson/sessions/chat/config',
            '/jxai/apijson/sessions/chat/stream', '/jxai/apijson/sessions/get',
            '/jxai/apijson/sessions/list', '/jxai/apijson/sessions/user/delete',
            '/jxai/apijson/sessions/user/list', '/jxai/apijson/sessions/user/mode',
            '/jxai/apijson/sessions/user/rename',
        ):
            with self.subTest(path=path):
                self.assertEqual(paths[path]['post']['requestBody']['x-encrypted-wire-format']['type'], 'string')
                self.assertIn('X-Data-Encrypted', paths[path]['post']['responses']['200']['headers'])

    def test_manager_crypto_openapi_does_not_describe_returning_master_keys(self):
        paths = self.schema['paths']
        credentials = paths['/jxai/apijson/manager/login']['post']['requestBody']['content']['application/json']['schema']['properties']['credentials']
        self.assertEqual(credentials['type'], 'object')
        self.assertTrue({'version', 'key', 'iv', 'data', 'mac'}.issubset(credentials['required']))

        read_config = paths['/jxai/apijson/manager/app-config']['post']['responses']['200']['content']['application/json']['x-business-response-schema']['properties']['config']['properties']
        self.assertNotIn('cookie_aes_key', read_config)
        self.assertNotIn('bda_req_spell_aes_key', read_config)
        self.assertIn('cookie_aes_key_configured', read_config)
        self.assertIn('bda_req_spell_aes_key_configured', read_config)

        update_config = paths['/jxai/apijson/manager/app-config']['put']['requestBody']['content']['application/json']['schema']['properties']
        self.assertIn('cookie_aes_key', update_config)
        self.assertIn('bda_req_spell_aes_key', update_config)
        write_config = paths['/jxai/apijson/manager/app-config']['put']['responses']['200']['content']['application/json']['x-business-response-schema']['properties']['config']['properties']
        self.assertNotIn('cookie_aes_key', write_config)
        self.assertNotIn('bda_req_spell_aes_key', write_config)

    def test_new_native_route_preserves_models_and_examples(self):
        class RequestModel(BaseModel):
            name: str = Field(description='示例名称', examples=['demo'])
        class ResponseModel(BaseModel):
            message: str = Field(description='响应消息', examples=['hello demo'])
        app = FastAPI()
        @app.patch('/example', tags=['自动发现'], summary='新增接口', description='新路由无需修改管理台', response_model=ResponseModel,
                   responses={200: {'content': {'application/json': {'example': {'message': 'hello demo'}}}}})
        def example(payload: RequestModel = Body(openapi_examples={'demo': {'value': {'name': 'demo'}}})):
            return {'message': 'hello ' + payload.name}
        install_openapi_details(app)
        schema = app.openapi()
        op = schema['paths']['/example']['patch']
        self.assertEqual(op['description'], '新路由无需修改管理台')
        self.assertEqual(op['requestBody']['content']['application/json']['examples']['demo']['value'], {'name': 'demo'})
        self.assertEqual(op['responses']['200']['content']['application/json']['example'], {'message': 'hello demo'})
        self.assertEqual(schema['components']['schemas']['RequestModel']['properties']['name']['description'], '示例名称')
        self.assertIn('ResponseModel', schema['components']['schemas'])
        self.assertNotIn(('patch', '/example'), CONTRACTS)

    def test_docs_and_schema_keep_authentication(self):
        async def check():
            with patch('utils.cors_middleware.get_app_config', return_value={'cors_allowed_origins': []}), \
                 patch('run.has_valid_api_credential', return_value=False), \
                 patch('run.has_configured_proxy_route', return_value=False):
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url='http://test') as client:
                    with patch('run.parse_manager_session', return_value=None):
                        for path in ('/docs', '/openapi.json'):
                            result = await client.get(path)
                            self.assertEqual(result.status_code, 401)
                            self.assertEqual(result.json()['error_code'], 'COOKIE_AUTH_REQUIRED')
                    with patch('run.parse_manager_session', return_value={'username': 'demo'}):
                        with patch('views.api_docs_view.approved_manager_user', return_value={
                            'status': 'approved', 'allowed_menus': [],
                        }):
                            self.assertEqual((await client.get('/docs')).status_code, 403)
                        with patch('views.api_docs_view.approved_manager_user', return_value={
                            'status': 'approved', 'allowed_menus': ['tools:docs'],
                        }):
                            result = await client.get('/docs')
                        self.assertEqual(result.status_code, 200)
                        self.assertEqual(result.headers['cache-control'], 'no-store')
                        self.assertIn('data-openapi-url="/openapi.json"', result.text)
                        self.assertNotIn('https://', result.text)
                        self.assertEqual((await client.get('/openapi.json')).status_code, 200)
        asyncio.run(check())

    def test_manager_prefixed_docs_and_schema(self):
        async def check():
            with patch('utils.cors_middleware.get_app_config', return_value={'cors_allowed_origins': []}), \
                 patch('run.has_valid_api_credential', return_value=False), \
                 patch('run.has_configured_proxy_route', return_value=False):
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url='http://test') as client:
                    with patch('run.parse_manager_session', return_value=None):
                        for path in ('/jxai/manager/docs', '/jxai/manager/openapi.json',
                                     '/jxai/manager/openapi.json?index=true', '/jxai/manager/openapi.json?tag=ChromaDB'):
                            self.assertEqual((await client.get(path)).status_code, 401)
                    with patch('run.parse_manager_session', return_value={'username': 'demo'}), \
                         patch('views.api_docs_view.approved_manager_user', return_value={
                             'status': 'approved', 'allowed_menus': ['tools:docs'],
                         }):
                        docs = await client.get('/jxai/manager/docs')
                        self.assertEqual(docs.status_code, 200)
                        self.assertIn('data-openapi-url="/jxai/manager/openapi.json"', docs.text)
                        schema = await client.get('/jxai/manager/openapi.json')
                        self.assertEqual(schema.status_code, 200)
                        self.assertIn('paths', schema.json())
                        index = (await client.get('/jxai/manager/openapi.json?index=true')).json()
                        self.assertNotIn('paths', index)
                        self.assertTrue(index['categories'])
                        selected = (await client.get('/jxai/manager/openapi.json', params={'tag': 'ChromaDB'})).json()
                        self.assertLess(len(selected['paths']), len(self.schema['paths']))
                        self.assertTrue(all(operation['tags'] == ['ChromaDB']
                                            for item in selected['paths'].values()
                                            for method, operation in item.items() if method in HTTP_METHODS))
        asyncio.run(check())

    def test_all_category_schemas_are_valid_and_cover_full_document(self):
        from utils.openapi_sections import category_index, category_schema
        seen = set()
        for category in category_index(self.schema)['categories']:
            selected = category_schema(self.schema, category['name'])
            OpenAPI.model_validate(selected)
            seen.update((method, path) for path, item in selected['paths'].items()
                        for method in item if method in HTTP_METHODS)
        self.assertEqual(seen, {(method, path) for path, item in self.schema['paths'].items()
                                for method in item if method in HTTP_METHODS})

    def test_root_path_and_local_assets(self):
        from views.api_docs_view import api_docs_router
        app = FastAPI(root_path='/service', docs_url=None)
        app.include_router(api_docs_router)
        async def check():
            with patch('views.api_docs_view.approved_manager_user', return_value={
                'status': 'approved', 'allowed_menus': ['tools:docs'],
            }):
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url='http://test') as client:
                    result = await client.get('/docs')
                self.assertEqual(result.status_code, 200)
                self.assertIn('data-openapi-url="/service/openapi.json"', result.text)
                self.assertIn('/service/jxai/manager/assets/manager/api-docs/swagger-form-value.js?v=20261012-01', result.text)
                self.assertIn('/service/jxai/manager/assets/vendor/swagger-ui/swagger-ui-bundle.js', result.text)
                self.assertLess(result.text.index('swagger-form-value.js'), result.text.index('swagger-ui-bundle.js'))
        asyncio.run(check())
        async def check_asset():
            async with httpx.AsyncClient(transport=httpx.ASGITransport(app=self.app), base_url='http://test') as client:
                asset = await client.get('/jxai/manager/assets/manager/api-docs/swagger-form-value.js')
                self.assertEqual(asset.status_code, 200)
                self.assertIn('__jxaiSwaggerFormValue', asset.text)
        asyncio.run(check_asset())
        for name in ('swagger-ui.css', 'swagger-ui-bundle.js', 'LICENSE', 'NOTICE'):
            self.assertTrue((ROOT / 'static/vendor/swagger-ui' / name).is_file())
        self.assertTrue((ROOT / 'static/manager/api-docs/swagger-form-value.js').is_file())
        self.assertIn('validatorUrl: null', (ROOT / 'static/manager/api-docs/swagger.js').read_text())

    def test_json_text_multipart_contracts_remain_string_fields(self):
        fields = {
            '/jxai/apijson/workflows/{workflow_id}/run': 'input',
            '/jxai/apijson/manager/workflows/{workflow_id}/run': 'input',
            '/jxai/apijson/manager/common-tools/python/run': 'input',
            '/jxai/apijson/scene/ocr_evaluation/parse': 'columns',
            '/jxai/apijson/scene/ocr_evaluation/parse_plus': 'columns',
            '/jxai/apijson/manager/personal-favorites/upload': 'content',
            '/jxai/apijson/manager/files': 'remark',
            '/jxai/apijson/manager/data-import/run': 'delete_where',
        }
        for path, field in fields.items():
            with self.subTest(path=path, field=field):
                schema = self.schema['paths'][path]['post']['requestBody']['content']['multipart/form-data']['schema']
                self.assertEqual(schema['properties'][field]['type'], 'string')

    def test_repaired_route_contracts_match_handlers(self):
        paths = self.schema['paths']
        self.assertIn('delete', paths['/jxai/apijson/manager/wichat/favorites'])
        preview = paths['/jxai/apijson/manager/personal-favorites/{item_id}/preview']['get']
        self.assertEqual({parameter['name'] for parameter in preview['parameters']}, {'item_id', 'content'})
        self.assertTrue({'text/html', 'application/json', 'application/pdf', 'image/png'} <= set(preview['responses']['200']['content']))
        display_schema = paths['/jxai/apijson/manager/user-display-names']['post']['responses']['200']['content']['application/json']['x-business-response-schema']
        display_users = display_schema['properties']['users']['items']['properties']
        self.assertEqual(set(display_users), {'username', 'full_name'})
        session_example = paths['/jxai/apijson/manager/session-status']['post']['responses']['200']['content']['application/json']['x-business-response-example']
        self.assertEqual(session_example['authenticated'], True)
        forward_schema = paths['/jxai/apijson/manager/wichat/forward-targets']['post']['responses']['200']['content']['application/json']['x-business-response-schema']
        self.assertIn('groups', forward_schema['properties'])
        migrated = {
            '/jxai/apijson/manager/users/query': {'search', 'status'},
            '/jxai/apijson/manager/personal-favorites/query': {'q', 'kind', 'limit', 'offset'},
            '/jxai/apijson/manager/files/query': {'q', 'source', 'group_id', 'collection_name', 'file_type', 'common_download', 'created_by', 'limit', 'offset'},
            '/jxai/apijson/manager/wichat/{conversation_id}/messages/query': {'before', 'limit', 'after', 'ids', 'mark_read'},
        }
        for path, fields in migrated.items():
            with self.subTest(path=path):
                operation = paths[path]['post']
                schema = operation['requestBody']['content']['application/json']['schema']
                self.assertEqual(set(schema['properties']), fields)
                self.assertEqual(operation['requestBody']['x-encrypted-wire-format']['type'], 'string')
        self.assertNotIn('get', paths['/jxai/apijson/manager/users/query'])
        self.assertIn('post', paths['/jxai/apijson/manager/users'])
        self.assertIn('get', paths['/jxai/apijson/workflows/{workflow_id}/run'])
        self.assertNotIn('/jxai/apijson/manager/workflows/generate', paths)

    def test_workflow_example_is_valid(self):
        from models.workflow.definition import validate_definition
        validate_definition(WORKFLOW_DEFINITION['example'])

    def test_scheduler_example_is_valid(self):
        from models.scheduler.definitions import normalize_task_input
        payload = dict(TASK_INPUT['example'])
        payload['config_data'] = payload.pop('config')
        result = normalize_task_input(**payload)
        self.assertEqual(result['task_type'], 'sql')
        self.assertEqual(result['schedule_type'], 'interval')

    def test_compact_layout_theme_and_local_fonts(self):
        css = (ROOT / 'static/manager/api-docs/swagger.css').read_text()
        layout = (ROOT / 'static/manager/api-docs/api-docs.css').read_text()
        js = (ROOT / 'static/manager/api-docs/swagger.js').read_text()
        for theme in ('ocean', 'white', 'aurora', 'sunset', 'midnight'):
            self.assertIn(f'html[data-theme="{theme}"]', css)
        self.assertIn('font: 11px/1.45 var(--api-font)', css)
        self.assertIn('font-size: 12px', css)
        self.assertIn('min-height: 100px; height: 110px', css)
        self.assertIn('#shell #view-tools { padding-bottom: 0; }', layout)
        self.assertIn('flex-direction: column; gap: 10px', layout)
        self.assertIn('gap: 6px; padding: 0', layout)
        self.assertIn('grid-auto-rows: auto; align-items: stretch', layout)
        self.assertNotIn('grid-auto-rows: 410px', layout)
        self.assertIn('height: 56px; min-height: 56px; max-height: 56px', layout)
        self.assertIn(':is(.view-actions, button) { margin-top: auto; }', layout)
        self.assertIn('min-width: 0; width: 100%; box-sizing: border-box', layout)
        self.assertIn('margin: 4px 0; padding: 3px 7px', css)
        self.assertIn('grid-template-columns: repeat(3, minmax(0, 1fr))', layout)
        self.assertIn('overflow: hidden; padding-bottom: 0', layout)
        self.assertIn("document.documentElement.dataset.theme = theme || 'enterprise'", js)
        self.assertIn("host.querySelector('.scheme-container .schemes')", js)
        self.assertIn('swagger-usage-hint', js)
        self.assertIn('new MutationObserver(mountUsageHint)', js)
        self.assertIn('.swagger-ui .swagger-usage-hint { flex: 1;', css)
        for resource in re.findall(r"url\('([^']+)'\)", css):
            self.assertTrue((ROOT / 'static/manager/api-docs' / resource).resolve().is_file(), resource)

    def test_manager_script_dependency_and_rendered_syntax(self):
        index = (ROOT / 'templates/manager/index.html').read_text()
        docs_script = (ROOT / 'static/manager/api-docs/api-docs.js').read_text()
        self.assertLess(index.index('api-docs/api-docs.js'), index.index('{% include "manager/scripts.html" %}'))
        self.assertIn('function loadDocs(force = false)', docs_script)
        self.assertNotIn('warmDocsWhenIdle', docs_script)
        self.assertNotIn('allowInactive', docs_script)
        self.assertIn('new MutationObserver(syncTheme)', docs_script)
        self.assertIn('if (isDocs) requestAnimationFrame(() => { if (!panel.hidden) loadDocs(); });', docs_script)
        self.assertEqual(re.findall(r'data-api-tab="([^"]+)"', docs_script), ['help', 'docs', 'custom'])
        self.assertRegex(index, r'api-docs/api-docs\.js\?v=[^"\s]+')
        env = Environment(loader=FileSystemLoader(str(ROOT / 'templates')))
        for file in (ROOT / 'templates/manager').glob('*.html'):
            env.parse(file.read_text())
        rendered = env.get_template('manager/scripts.html').render(manager_chat_sql_mode='toolkit')
        scripts = re.findall(r'<script[^>]*>(.*?)</script>', rendered, re.S)
        with tempfile.TemporaryDirectory(prefix='jxai-swagger-') as directory:
            for i, script in enumerate(scripts):
                target = Path(directory) / f'script-{i}.js'
                target.write_text(script)
                subprocess.run(['node', '--check', str(target)], check=True, capture_output=True)
        script = (ROOT / 'static/manager/manager-core.js').read_text()
        self.assertNotIn('const apiDocData=', script)
        self.assertNotIn('initDynamicApiCalls', script)


if __name__ == '__main__':
    unittest.main()
