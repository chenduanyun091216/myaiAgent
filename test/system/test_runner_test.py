"""Regression discovery must be complete and free of live smoke-test effects."""

import importlib.util
import json
from pathlib import Path
import unittest
from unittest.mock import Mock, patch


ROOT = Path(__file__).resolve().parents[2]


def load_module(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class TestRunnerTest(unittest.TestCase):
    def test_manual_smoke_import_does_not_read_images_or_send_requests(self):
        with patch('pathlib.Path.read_bytes', side_effect=AssertionError('image read during import')), \
                patch('requests.post', side_effect=AssertionError('HTTP during import')):
            load_module('manual_image_smoke', ROOT / 'test/test.py')

    def test_runner_discovers_every_existing_javascript_regression(self):
        runner = load_module('repository_runner', ROOT / 'scripts/run_tests.py')
        with patch.object(runner, 'run', side_effect=['timeout', *([0] * 1000)]) as run, \
                patch('sys.argv', ['run_tests.py']), patch('builtins.print') as output:
            self.assertEqual(runner.main(), 1)
        self.assertTrue(any(call.args[0].startswith('FAIL (timeout):') for call in output.call_args_list))
        executed = [Path(call.args[0][1]).resolve() for call in run.call_args_list
                    if call.args[0][0] == 'node' and call.args[0][1] != '--check']
        expected = sorted((ROOT / 'test').rglob('*test*.js'))
        self.assertCountEqual(executed, expected)
        self.assertEqual(len(executed), len(set(executed)))

    def test_manual_smoke_uses_encrypted_wire_body_and_decrypts_marked_response(self):
        from utils.request_decryption import decrypt_request_body
        from utils.response_encryption import encrypt_response_data
        key = b'0123456789abcdef'
        answer = {'choices': [{'message': {'content': 'fixture answer'}}]}
        response = Mock(headers={'X-Data-Encrypted': 'AES'})
        response.json.return_value = {'success': True, 'code': 0, 'message': '成功',
                                     'data': encrypt_response_data(json.dumps(answer).encode(), key).decode()}
        smoke = load_module('manual_image_smoke', ROOT / 'test/test.py')
        with patch.dict('os.environ', {'COOKIE_AES_KEY': key.decode(), 'JXAI_COOKIE': ''}), \
                patch.object(smoke, 'IMAGE_PATH', Path('fixture.png')), \
                patch('pathlib.Path.read_bytes', return_value=b'fixture image'), \
                patch('requests.post', return_value=response) as post, patch('builtins.print') as output:
            smoke.main()
        kwargs = post.call_args.kwargs
        self.assertNotIn('json', kwargs)
        self.assertEqual(kwargs['headers']['X-Request-Encrypted'], 'AES')
        payload = json.loads(decrypt_request_body(kwargs['data'], key))
        self.assertEqual(payload['messages'][1]['content'][1]['image_url']['url'],
                         'data:image/png;base64,Zml4dHVyZSBpbWFnZQ==')
        output.assert_called_once_with('fixture answer')

    def test_manual_smoke_rejects_invalid_key_before_io(self):
        smoke = load_module('manual_image_smoke', ROOT / 'test/test.py')
        with patch.dict('os.environ', {'COOKIE_AES_KEY': ''}), \
                patch('pathlib.Path.read_bytes') as read, patch('requests.post') as post:
            with self.assertRaisesRegex(RuntimeError, 'COOKIE_AES_KEY'):
                smoke.main()
        read.assert_not_called()
        post.assert_not_called()


if __name__ == '__main__':
    unittest.main()
