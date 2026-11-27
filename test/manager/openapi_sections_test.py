import json
import unittest
from copy import deepcopy
from types import SimpleNamespace

from utils.openapi_sections import category_index, category_schema
from views.api_docs_view import manager_openapi


class OpenApiSectionsTest(unittest.TestCase):
    def setUp(self):
        self.schema = {
            'openapi': '3.1.0', 'info': {'title': 'Example', 'version': '1'},
            'security': [{'Session': []}],
            'paths': {
                '/shared': {
                    'parameters': [{'$ref': '#/components/parameters/Id'}],
                    'post': {'tags': ['A', 'B'], 'requestBody': {'x-request-encryption-required': True},
                             'responses': {'200': {'$ref': '#/components/responses/Result'}}},
                    'get': {'tags': ['B'], 'responses': {'200': {'description': 'OK'}}},
                },
                '/default': {'get': {'responses': {'200': {'description': 'OK'}}}},
            },
            'components': {
                'securitySchemes': {'Session': {'type': 'apiKey', 'in': 'cookie', 'name': 'session'}},
                'parameters': {'Id': {'name': 'id', 'in': 'query', 'schema': {'type': 'string'}}},
                'responses': {'Result': {'description': 'OK', 'headers': {'X-Data-Encrypted': {'schema': {'type': 'string'}}},
                                        'content': {'application/json': {'schema': {'$ref': '#/components/schemas/A'},
                                                                      'x-business-response-example': {'data': 1}}}}},
                'schemas': {
                    'A': {'type': 'object', 'properties': {'child': {'$ref': '#/components/schemas/B'}},
                          'discriminator': {'propertyName': 'kind', 'mapping': {'c': '#/components/schemas/C'}}},
                    'B': {'type': 'object', 'properties': {'parent': {'$ref': '#/components/schemas/A'}}},
                    'C': {'type': 'string'}, 'Unused': {'type': 'string'},
                },
            },
        }

    def test_index_counts_default_and_multi_tag_operations(self):
        self.assertEqual(category_index(self.schema), {'categories': [
            {'name': 'A', 'count': 1}, {'name': 'B', 'count': 2}, {'name': 'default', 'count': 1}]})

    def test_category_keeps_recursive_references_and_contracts(self):
        original = deepcopy(self.schema)
        selected = category_schema(self.schema, 'A')
        self.assertEqual(set(selected['paths']['/shared']), {'parameters', 'post'})
        self.assertEqual(selected['paths']['/shared']['post']['tags'], ['A'])
        self.assertTrue(selected['paths']['/shared']['post']['requestBody']['x-request-encryption-required'])
        self.assertEqual(set(selected['components']['schemas']), {'A', 'B', 'C'})
        self.assertEqual(selected['security'], original['security'])
        self.assertEqual(selected['components']['responses'], original['components']['responses'])
        self.assertEqual(self.schema, original)
        with self.assertRaises(ValueError):
            category_schema(self.schema, 'missing')

    def test_response_cache_and_schema_replacement(self):
        app = SimpleNamespace(state=SimpleNamespace(), openapi=lambda: self.schema)
        request = SimpleNamespace(app=app, state=SimpleNamespace(
            manager_user={'status': 'approved', 'allowed_menus': ['tools:docs']},
        ))
        first = manager_openapi(request, tag='A')
        second = manager_openapi(request, tag='A')
        self.assertIs(first.body, second.body)
        self.assertEqual(first.headers['cache-control'], 'no-store')
        self.assertEqual(manager_openapi(request, tag='missing').status_code, 404)
        self.assertNotIn((False, 'missing'), app.state.openapi_sections['bodies'])
        self.assertEqual(json.loads(manager_openapi(request).body), self.schema)
        self.schema = {**self.schema, 'info': {'title': 'Changed', 'version': '2'}}
        self.assertEqual(json.loads(manager_openapi(request, tag='A').body)['info']['version'], '2')
