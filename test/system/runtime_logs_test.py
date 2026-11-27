import asyncio
import logging
import multiprocessing
import os
from pathlib import Path
import tempfile
import time
import unittest
from datetime import datetime, timezone
from unittest.mock import patch

from utils.runtime_logs import ApplicationLogHandler, RequestLogMiddleware, read_application_logs


def write_records(directory, worker):
    handler = ApplicationLogHandler(directory)
    for index in range(30):
        handler.emit(logging.LogRecord('worker', logging.INFO, '', 0, f'worker-{worker}-{index}', (), None))


class RuntimeLogsTest(unittest.TestCase):
    def test_application_log_timestamps_use_shanghai_time(self):
        previous_tz = os.environ.get('TZ')
        os.environ['TZ'] = 'UTC'
        time.tzset()
        try:
            with tempfile.TemporaryDirectory() as directory:
                handler = ApplicationLogHandler(directory)
                record = logging.LogRecord('test', logging.INFO, '', 0, 'timezone check', (), None)
                record.created = datetime(2026, 10, 19, 2, 25, 26, tzinfo=timezone.utc).timestamp()
                record.msecs = 0
                handler.emit(record)
                text = Path(directory, 'application.log').read_text()
                self.assertIn('2026-10-19 10:25:26,000', text)
        finally:
            if previous_tz is None:
                os.environ.pop('TZ', None)
            else:
                os.environ['TZ'] = previous_tz
            time.tzset()

    def test_startup_request_exception_and_redaction(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict('os.environ', {'JXAI_LOG_DIR': directory}):
            handler = ApplicationLogHandler(directory)
            logger = logging.getLogger('runtime-log-test')
            logger.addHandler(handler)
            logger.setLevel(logging.INFO)
            try:
                logger.info('startup complete')
                try:
                    raise ValueError('test failure')
                except ValueError:
                    logger.exception('password="example value" api_key=example-key MYSQL_PASSWORD=example-pass token=example-token')
                data = read_application_logs()
                self.assertIn('startup complete', data['text'])
                self.assertIn('Traceback', data['text'])
                self.assertNotIn('example value', data['text'])
                self.assertNotIn('example-key', data['text'])
                self.assertNotIn('example-pass', data['text'])
                self.assertNotIn('example-token', data['text'])
                self.assertFalse(data['truncated'])
            finally:
                logger.removeHandler(handler)

    def test_rotation_is_bounded_and_latest_records_survive(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict('os.environ', {'JXAI_LOG_DIR': directory}):
            handler = ApplicationLogHandler(directory, max_bytes=160)
            for index in range(50):
                handler.emit(logging.LogRecord('test', logging.INFO, '', 0, 'record-%s', (index,), None))
            files = list(Path(directory).glob('application.log*'))
            self.assertLessEqual(len(files), 4)
            self.assertTrue(all(path.stat().st_size <= 160 for path in files))
            self.assertIn('record-49', read_application_logs()['text'])

    def test_multiple_processes_share_file(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict('os.environ', {'JXAI_LOG_DIR': directory}):
            ctx = multiprocessing.get_context('spawn')
            processes = [ctx.Process(target=write_records, args=(directory, worker)) for worker in range(3)]
            for process in processes:
                process.start()
            for process in processes:
                process.join(15)
                self.assertEqual(process.exitcode, 0)
            text = read_application_logs()['text']
            for worker in range(3):
                for index in range(30):
                    self.assertEqual(text.count(f'worker-{worker}-{index}\n') + int(text.endswith(f'worker-{worker}-{index}')), 1)

    def test_tail_empty_limit_and_utf8(self):
        with tempfile.TemporaryDirectory() as directory, patch.dict('os.environ', {'JXAI_LOG_DIR': directory}):
            self.assertEqual(read_application_logs()['text'], '')
            Path(directory, 'application.log').write_text('中文日志\n' * 50000)
            data = read_application_logs()
            self.assertTrue(data['truncated'])
            self.assertEqual(len(data['text'].splitlines()), 1000)
            self.assertNotIn('\ufffd', data['text'])

    def test_request_log_excludes_query_and_records_errors(self):
        async def app(scope, receive, send):
            await send({'type': 'http.response.start', 'status': 403, 'headers': []})
            await send({'type': 'http.response.body', 'body': b''})
        async def send(message):
            pass
        scope = {'type': 'http', 'path': '/example', 'method': 'POST', 'query_string': b'token=private'}
        with patch('logging.Logger.info') as info:
            asyncio.run(RequestLogMiddleware(app)(scope, None, send))
            args = info.call_args.args
            self.assertEqual(args[1:4], ('POST', '/example', 403))
            self.assertNotIn('private', str(args))

    def test_successful_workflow_debug_status_polls_are_excluded_but_failures_are_logged(self):
        async def app(scope, receive, send):
            await send({'type': 'http.response.start', 'status': scope['response_status'], 'headers': []})
            await send({'type': 'http.response.body', 'body': b''})
        async def send(message):
            pass

        cases = (
            ('/jxai/apijson/manager/workflows/17/runs/360fe5af875e4bfc94773be75791daf2', 200, False),
            ('/jxai/apijson/manager/workflows/17/runs/360fe5af875e4bfc94773be75791daf2', 500, True),
            ('/jxai/apijson/manager/workflows/17/run', 202, True),
        )
        for path, response_status, should_log in cases:
            scope = {
                'type': 'http', 'path': path, 'method': 'POST',
                'response_status': response_status,
            }
            with self.subTest(path=path, response_status=response_status), patch('logging.Logger.info') as info:
                asyncio.run(RequestLogMiddleware(app)(scope, None, send))
                self.assertEqual(info.called, should_log)

    def test_snapshot_requests_are_excluded_from_access_logs(self):
        from utils.runtime_logs import RuntimeLogAccessFilter
        filter_ = RuntimeLogAccessFilter()
        for args in [('client', 'POST', '/jxai/apijson/manager/runtime-logs?x=1', '1.1', 200), {'U': '/jxai/apijson/manager/runtime-logs'}]:
            record = logging.LogRecord('access', logging.INFO, '', 0, '%s', (), None)
            record.args = args
            self.assertFalse(filter_.filter(record))
        record.args = ('client', 'POST', '/other', '1.1', 200)
        self.assertTrue(filter_.filter(record))
        async def app(scope, receive, send):
            pass
        with patch('logging.Logger.info') as info:
            asyncio.run(RequestLogMiddleware(app)({'type': 'http', 'method': 'POST', 'path': '/jxai/apijson/manager/runtime-logs'}, None, None))
            info.assert_not_called()

    def test_admin_authorization_and_no_store(self):
        from views.runtime_logs_view import runtime_logs
        with patch('views.runtime_logs_view.approved_manager_user', return_value=None):
            self.assertEqual(runtime_logs(None).status_code, 401)
        with patch('views.runtime_logs_view.approved_manager_user', return_value={'is_admin': False, 'status': 'approved'}):
            self.assertEqual(runtime_logs(None).status_code, 403)
        with patch('views.runtime_logs_view.approved_manager_user', return_value={'is_admin': True, 'status': 'approved'}), patch('views.runtime_logs_view.read_application_logs', return_value={'text': '<script>', 'truncated': False}):
            response = runtime_logs(None)
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers['cache-control'], 'no-store')

    def test_encrypted_http_route(self):
        import base64
        import json
        from cryptography.hazmat.primitives import padding
        from cryptography.hazmat.primitives.ciphers import Cipher, algorithms, modes
        from fastapi import FastAPI
        from fastapi.testclient import TestClient
        from utils.request_decryption import RequestDecryptionMiddleware
        from utils.response_encryption import ResponseEncryptionMiddleware
        from views.runtime_logs_view import runtime_logs_router
        key = b'0123456789abcdef'
        padder = padding.PKCS7(128).padder()
        plain = padder.update(b'{}') + padder.finalize()
        encryptor = Cipher(algorithms.AES(key), modes.ECB()).encryptor()
        encrypted = base64.b64encode(encryptor.update(plain) + encryptor.finalize())
        app = FastAPI()
        app.include_router(runtime_logs_router)
        app.add_middleware(RequestDecryptionMiddleware, application=app)
        app.add_middleware(ResponseEncryptionMiddleware)
        with patch('utils.request_decryption.get_app_config', return_value={'cookie_aes_key': key.decode()}), patch('utils.response_encryption.get_app_config', return_value={'cookie_aes_key': key.decode()}), patch('views.runtime_logs_view.approved_manager_user', return_value={'is_admin': True, 'status': 'approved'}), patch('views.runtime_logs_view.read_application_logs', return_value={'text': '启动完成', 'truncated': False}):
            client = TestClient(app)
            response = client.post('/jxai/apijson/manager/runtime-logs', content=encrypted, headers={'Content-Type': 'application/json', 'X-Request-Encrypted': 'AES'})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers['X-Data-Encrypted'], 'AES')
            self.assertEqual(response.headers['Cache-Control'], 'no-store')
            decryptor = Cipher(algorithms.AES(key), modes.ECB()).decryptor()
            padded = decryptor.update(base64.b64decode(response.json()['data'])) + decryptor.finalize()
            unpadder = padding.PKCS7(128).unpadder()
            data = json.loads(unpadder.update(padded) + unpadder.finalize())
            self.assertEqual(data['text'], '启动完成')
            self.assertEqual(client.post('/jxai/apijson/manager/runtime-logs', json={}).status_code, 400)

    def test_gunicorn_and_uvicorn_logging_install_is_idempotent(self):
        from utils.runtime_logs import configure_application_logging
        root = logging.getLogger()
        root_level = root.level
        targets = [logging.getLogger(name) for name in ('gunicorn.error', 'uvicorn')]
        old = [(target, target.handlers[:], target.propagate) for target in [root, *targets]]
        with tempfile.TemporaryDirectory() as directory, patch.dict('os.environ', {'JXAI_LOG_DIR': directory}):
            try:
                root.handlers = []
                root.setLevel(logging.INFO)
                for target in targets:
                    target.handlers = []
                    target.propagate = False
                handler = configure_application_logging()
                self.assertIs(configure_application_logging(), handler)
                self.assertEqual(len(root.handlers), 1)
                for target in targets:
                    target.warning('server startup')
                logging.getLogger('jxai.requests').info(
                    'POST /jxai/apijson/manager/wichat/sync 200 21.8ms'
                )
                self.assertEqual(read_application_logs()['text'].count('server startup'), 2)
                self.assertIn(
                    'jxai.requests: POST /jxai/apijson/manager/wichat/sync 200 21.8ms',
                    read_application_logs()['text'],
                )
            finally:
                for target, handlers, propagate in old:
                    target.handlers = handlers
                    target.propagate = propagate
                root.setLevel(root_level)

    def test_file_permission_failure_does_not_escape(self):
        handler = ApplicationLogHandler('/unused')
        with patch.object(Path, 'mkdir', side_effect=PermissionError), patch.object(handler, 'handleError') as error:
            handler.emit(logging.LogRecord('test', logging.ERROR, '', 0, 'error', (), None))
            error.assert_called_once()


if __name__ == '__main__':
    unittest.main()
