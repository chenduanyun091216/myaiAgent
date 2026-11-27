import json
import unittest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient
from unittest.mock import patch
from test.auth.response_encryption_test import KEY, decrypt
from utils.response_encryption import ResponseEncryptionMiddleware


class JSONResponseContractTest(unittest.TestCase):
    def response(self, payload, status=200, query=''):
        app = FastAPI()
        app.add_middleware(ResponseEncryptionMiddleware)
        @app.get('/jxai/apijson/manager/example')
        def example():
            return JSONResponse(payload, status_code=status)
        with patch('utils.response_encryption.get_app_config', return_value={'cookie_aes_key': KEY}):
            return TestClient(app).get('/jxai/apijson/manager/example' + query)

    def test_only_business_data_encrypted(self):
        response = self.response({'success': True, 'message': '查询成功', 'items': [{'name': '中文'}]})
        wire = response.json()
        self.assertEqual(response.headers['content-type'], 'application/json')
        self.assertEqual(response.headers['X-Data-Encrypted'], 'AES')
        self.assertEqual(set(wire), {'success', 'code', 'message', 'data'})
        self.assertEqual(wire['code'], 0)
        self.assertTrue(wire['success'])
        self.assertEqual(wire['message'], '成功')
        self.assertEqual(json.loads(decrypt(wire['data'])), {'items': [{'name': '中文'}]})

    def test_existing_data_and_metadata_not_lost(self):
        wire = self.response({'success': True, 'data': {'ids': ['1']}, 'collection_name': 'docs'}).json()
        self.assertEqual(json.loads(decrypt(wire['data'])), {'data': {'ids': ['1']}, 'collection_name': 'docs'})
        wire = self.response({'success': True, 'data': []}).json()
        self.assertEqual(json.loads(decrypt(wire['data'])), [])

    def test_pagination_and_offset_lists(self):
        wire = self.response({'success': True, 'data': [], 'page': 2, 'page_size': 10, 'total': 25}).json()
        self.assertEqual([wire['pageSize'], wire['pageNum'], wire['total']], [10, 2, 25])
        wire = self.response({'files': [], 'total': 25}, query='?limit=10&offset=20').json()
        self.assertEqual([wire['pageSize'], wire['pageNum'], wire['total']], [10, 3, 25])
        wire = self.response({'total': 25, 'stats': {}}).json()
        self.assertNotIn('total', wire)
        self.assertEqual(json.loads(decrypt(wire['data']))['total'], 25)

    def test_business_failure_and_validation(self):
        wire = self.response({'success': False, 'error': '无权访问', 'error_code': 'DENIED'}, 403).json()
        self.assertEqual((wire['success'], wire['code'], wire['message']), (False, -1, '无权访问'))
        self.assertEqual(json.loads(decrypt(wire['data']))['error_code'], 'DENIED')
        wire = self.response({'detail': [{'loc': ['body'], 'msg': 'required'}]}, 422).json()
        self.assertFalse(wire['success'])
        self.assertEqual(wire['code'], -1)
        self.assertEqual(json.loads(decrypt(wire['data']))['detail'][0]['msg'], 'required')
        wire = self.response({'success': False, 'error': '业务失败'}).json()
        self.assertFalse(wire['success'])
        self.assertNotEqual(wire['code'], 0)
