"""Child process for the isolated database, manager and API smoke test."""
import base64
import json
import os
import secrets
import threading
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import padding
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from fastapi.testclient import TestClient

from config import config
from models.manager.users import ManagerUserService
from run import create_app
from utils.manager_auth import get_manager_login_public_key
from utils.request_decryption import decrypt_request_body
from utils.response_encryption import encrypt_response_data

if __name__ != '__main__':
    raise RuntimeError('Run this helper through scripts/migration_smoke.py')

username = os.environ['MYAI_QA_OWNER']
password = os.environ['MYAI_QA_PASSWORD']


class Stub(BaseHTTPRequestHandler):
    file_uploads = []
    images = []
    turns = []

    def do_POST(self):
        payload = self.rfile.read(int(self.headers['Content-Length']))
        marker = self.path.split('/')[1]
        if self.path == '/native/files':
            assert b'rich_layout_recognition' in payload and b'expires_after[seconds]' in payload
            self.file_uploads.append(payload)
            self.reply({'id': 'isolated-file'})
            return

        request = json.loads(payload)
        messages = request['messages']
        assert request['model'] == 'same-model'
        tools = {item['function']['name'] for item in request.get('tools', [])}
        calls = []
        content = marker
        blocks = [block for message in messages if isinstance(message['content'], list) for block in message['content']]
        if any(block.get('type') == 'image_url' for block in blocks):
            self.images.extend(block for block in blocks if block.get('type') == 'image_url')
            content = 'blue'
        if any(block.get('type') == 'file' for block in blocks):
            assert {'type': 'file', 'file_id': 'isolated-file'} in blocks
            content += ' document'
        if 'connection_probe' in tools:
            calls = [('connection_probe', {})]
        elif 'read_business_data' in tools:
            previous = [message for message in messages if message['role'] == 'tool']
            self.turns.append(messages)
            if not previous:
                calls = [('database_schema', {})]
            else:
                assert all(message['reasoning_content'] == 'private-test-reasoning' for message in messages
                           if message['role'] == 'assistant' and message.get('tool_calls'))
                assert all(message['tool_call_id'] for message in previous)
                if len(previous) == 1:
                    assert 'title' in previous[0]['content']
                    calls = [('read_business_data', {'sql': 'SELECT title FROM books'})]
                else:
                    assert content in ('native', 'blue', 'blue document', 'native document')
                    result = json.loads(previous[-1]['content'])
                    content = '已查询 ' + result['rows'][0]['title']
        elif messages[0]['role'] == 'system' and '拟定一条只读 SELECT' in messages[0]['content']:
            request_scope = json.loads(messages[-1]['content'])
            assert set(request_scope['tables']) == {'books', 'jxai_business_records'}
            if '请确认' in request_scope['question']:
                content = '{"clarification":"请提供书名"}'
            else:
                content = json.dumps({'sql': 'SELECT title FROM books WHERE title = ?', 'params': ['alpha']})
        elif 'SQL 生成器' in str(messages[0]['content']):
            prompt = json.dumps(messages, ensure_ascii=False)
            assert 'books' in prompt and 'private_notes' not in prompt
            content = 'SELECT title FROM books'
        message = {'role': 'assistant', 'content': content}
        if calls:
            message.update(content=None, reasoning_content='private-test-reasoning', tool_calls=[
                {'id': f'isolated-{name}', 'type': 'function',
                 'function': {'name': name, 'arguments': json.dumps(arguments)}} for name, arguments in calls])
        if request.get('stream'):
            chunk = {'choices': [{'index': 0, 'delta': {'content': content, 'role': 'assistant'}, 'finish_reason': None}]}
            body = ('data: ' + json.dumps(chunk) + '\n\ndata: [DONE]\n\n').encode()
            self.send_response(200)
            self.send_header('Content-Type', 'text/event-stream')
            self.send_header('Content-Length', str(len(body)))
            self.end_headers()
            self.wfile.write(body)
        else:
            self.reply({'id': 'isolated-model-response', 'object': 'chat.completion', 'created': 1,
                        'model': 'same-model', 'choices': [{'index': 0, 'message': message,
                            'finish_reason': 'tool_calls' if calls else 'stop'}],
                        'usage': {'prompt_tokens': 10, 'completion_tokens': 3, 'total_tokens': 13}})

    def reply(self, result):
        body = json.dumps(result).encode()
        self.send_response(200)
        self.send_header('Content-Type', 'application/json')
        self.send_header('Content-Length', str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def log_message(self, *_args):
        pass


def login(client, who, secret):
    private = serialization.load_pem_public_key(get_manager_login_public_key().encode())
    key, iv = os.urandom(32), os.urandom(12)
    wrapped = private.encrypt(key, padding.OAEP(mgf=padding.MGF1(algorithm=hashes.SHA256()),
                                                algorithm=hashes.SHA256(), label=None))
    data = AESGCM(key).encrypt(iv, json.dumps({'username': who, 'password': secret}).encode(), None)
    credentials = {field: base64.b64encode(value).decode()
                   for field, value in [('key', wrapped), ('iv', iv), ('data', data)]}
    response = client.post('/myai/apijson/manager/login', json={'credentials': {'version': 1, **credentials}},
                           headers={'X-Manager-Crypto': 'credentials-v2'})
    assert response.status_code == 200, response.text
    assert config.MANAGER_COOKIE_NAME in response.cookies


@contextmanager
def without_login(client):
    saved = dict(client.cookies)
    client.cookies.clear()
    try:
        yield client
    finally:
        client.cookies.update(saved)


def encrypted_request(client, path, payload):
    path = '/myai/apijson/manager/' + path if not path.startswith('/') else path
    key = config.COOKIE_AES_KEY.encode()
    response = client.post(path,
                           content=encrypt_response_data(json.dumps(payload).encode(), key),
                           headers={'Content-Type': 'application/json', 'X-Request-Encrypted': 'AES'})
    return response


def post(client, path, payload, status=200):
    key = config.COOKIE_AES_KEY.encode()
    response = encrypted_request(client, path, payload)
    assert response.status_code == status, (response.status_code, response.text)
    assert response.headers.get('X-Data-Encrypted') == 'AES', response.text
    envelope = response.json()
    data = json.loads(decrypt_request_body(envelope['data'].encode(), key))
    return {'success': envelope['success'], 'message': envelope['message'], **data}


with ThreadingHTTPServer(('127.0.0.1', 0), Stub) as model:
    threading.Thread(target=model.serve_forever, daemon=True).start()
    try:
        app = create_app()
        with TestClient(app) as client:
            assert client.get('/myai/manager').status_code == 200
            assert client.get('/jxai/manager').status_code == 404
            assert client.get('/myai/apijson/check').status_code == 200
            login(client, username, password)
            for module in ('scene/objs/search_cj', 'scene/ocr_evaluation/parse', 'agent/toolkit/query',
                           'agent/sql_search/query', 'manager/data-distribution/run', 'session/chat', 'template/chat'):
                for prefix in ('/myai/apijson/', '/jxai/apijson/'):
                    absent = encrypted_request(client, prefix + module, {})
                    assert absent.status_code == 404, (module, absent.status_code, absent.text)
            assert client.get('/myai/agent/sql_search').status_code == 404
            assert client.get('/myai/apijson/sql2api/scene/objs/search_cj').status_code == 404
            schema = client.get('/myai/manager/openapi.json').json()
            assert 'BdaCredential' not in schema['components']['securitySchemes']
            assert '/myai/apijson/manager/r/15' in schema['paths']
            from utils.workflow_internal import workflow_internal_token
            workflow_target = '/myai/apijson/sessions/user/list'
            scope_header = 'X-MYAI-Workflow-Internal'
            workflow_token = workflow_internal_token(username, workflow_target, 'POST')
            with without_login(client) as visitor:
                scoped = visitor.post(workflow_target, json={'namecode': 'other-user'}, headers={scope_header: workflow_token})
                assert scoped.status_code == 200 and scoped.json()['name_code'] == username, scoped.text
                assert visitor.post('/myai/apijson/sessions/get', json={}, headers={scope_header: workflow_token}).status_code == 400
            assert all(not any(retired in path for retired in ('data-distribution', 'sql_search', 'ocr_evaluation', 'toolkit'))
                       for path in schema['paths'])
            endpoint = 'connections/model'
            model_port = model.server_address[1]
            key = secrets.token_urlsafe(22)
            for marker in ('alpha', 'beta'):
                data = post(client, endpoint, {'action': 'save', 'name': marker, 'secret': key,
                            'provider': 'openai-compatible', 'base_url': f'http://127.0.0.1:{model_port}/{marker}',
                            'model': 'same-model'})
                assert key not in json.dumps(data)
            from client.llm_client import get_llm_client
            for item in data['items']:
                tested = post(client, endpoint, {'action': 'test', 'id': item['id'], 'version': item['version'],
                                                'capability': 'text'})
                updated = next(value for value in tested['items'] if value['id'] == item['id'])
                post(client, endpoint, {'action': 'set-default', 'role': 'chat', 'id': item['id'], 'version': updated['version']})
                answer = get_llm_client().chat([{'role': 'user', 'content': 'Probe'}], use_cache=True)
                assert answer['data']['choices'][0]['message']['content'] == item['name'], answer
                post(client, endpoint, {'action': 'save', 'id': item['id'], 'version': item['version'],
                                        'name': 'stale-write'}, 409)
            endpoint = 'connections/data-source'
            points = []
            for schema in ('myai_books_alpha', 'myai_books_beta'):
                data = post(client, endpoint, {'action': 'save', 'name': schema, 'secret': os.environ['MYAI_QA_DATA_SECRET'],
                    'host': config.MYSQL_HOST, 'port': config.MYSQL_PORT, 'schema': schema, 'username': 'reading_qa',
                    'purposes': ['query', 'sql2api', 'scheduler', 'integration-read', 'workflow-read', 'agent', 'nl2sql', 'vector'], 'tables': ['books', 'jxai_business_records']})
                entry = next(item for item in data['items'] if item['name'] == schema)
                points.append(entry)
                post(client, endpoint, {'action': 'test', 'id': entry['id'], 'version': entry['version']})
            for target, expected in zip(points, ['alpha', 'beta'], strict=True):
                response = post(client, 'common-tools/r/01', {'data_source_id': target['id'], 'sql': 'SELECT title FROM books'})
                assert response['rows'][0]['title'] == expected, response
                response = post(client, 'common-tools/r/01', {'data_source_id': target['id'], 'sql': 'SELECT title FROM jxai_business_records'})
                assert response['rows'][0]['title'] == expected, response
            for entry in points:
                source = {'data_source_id': entry['id']}
                metadata = post(client, 'r/01', source)
                assert {item['name'] for item in metadata['tables']} == {'books', 'jxai_business_records'}
                completion = post(client, 'r/09', {**source, 'table': 'books', 'prefix': 'tit'})
                assert completion['columns'][0]['name'] == 'title'
                exported = encrypted_request(client, '/myai/apijson/manager/r/08', {**source, 'sql': 'SELECT title FROM books'})
                assert exported.status_code == 200 and 'text/csv' in exported.headers['content-type'], exported.text
                assert ('alpha' if entry is points[0] else 'beta') in exported.text
                generated = post(client, 'r/15', {**source, 'question': '列出书名', 'context_table': 'books'})
                assert 'SELECT' in generated['sql'].upper() and 'books' in generated['sql'], generated
                post(client, 'r/12', {**source, 'queries': [{'id': 1, 'name': '查询', 'sql': entry['name']}], 'activeId': 1})
                assert post(client, 'r/11', source)['workspace']['queries'][0]['sql'] == entry['name']
            from concurrent.futures import ThreadPoolExecutor
            from time import sleep
            from common_tools.async_query_cancellation import _active as active_queries
            query_id = secrets.token_hex(16)
            with ThreadPoolExecutor(1) as jobs:
                running = jobs.submit(encrypted_request, client, 'common-tools/r/01', {
                    'data_source_id': points[1]['id'], 'query_id': query_id, 'sql': 'SELECT SLEEP(10) AS value FROM books',
                })
                for _ in range(100):
                    if any(key[-1] == query_id for key in list(active_queries)):
                        break
                    if running.done():
                        raise AssertionError(running.result().text)
                    sleep(.03)
                else:
                    raise AssertionError('source query was not registered')
                assert post(client, 'common-tools/r/01', {'cancel_query_id': query_id})['cancel_requested']
                stopped = running.result(timeout=5)
                assert stopped.status_code == 409 and 'SQL 已停止' in stopped.text, stopped.text
            followup = post(client, 'common-tools/r/01', {'data_source_id': points[1]['id'], 'sql': 'SELECT title FROM books'})
            assert followup['rows'] == [{'title': 'beta'}]

            for source in points:
                payload = {'collection_name': 'qa-books', 'data_source_id': source['id'], 'sync_after_prepare': False,
                           'query_sql': 'SELECT 1 AS id, title FROM books', 'id_field': 'id', 'document_field': 'title'}
                assert post(client, '/myai/apijson/chromadb/prepare', payload)['imported'] == 1
            from sqlalchemy import select
            from models.storage.database import get_database
            from models.vector.entities import VectorDocument
            with get_database().transaction() as session:
                staged = session.scalars(select(VectorDocument).where(VectorDocument.collection_name == 'qa-books')).all()
                assert {json.loads(item.metadata_json)['data_source_id'] for item in staged} == {item['id'] for item in points}
                assert len({item.id for item in staged}) == 2
            models_endpoint = 'connections/model'
            native_config = post(client, models_endpoint, {
                'action': 'save', 'name': 'native', 'secret': key, 'provider': 'deepseek', 'thinking': 'high',
                'base_url': f'http://127.0.0.1:{model_port}/native', 'model': 'same-model', 'tools': True,
                'vision': True, 'files': ['pdf'],
            })
            native = next(item for item in native_config['items'] if item['name'] == 'native')
            for capability in ('text', 'vision', 'tools'):
                tested = post(client, models_endpoint, {'action': 'test', 'id': native['id'],
                                                        'version': native['version'], 'capability': capability})
                native = next(item for item in tested['items'] if item['id'] == native['id'])
            for role in ('agent', 'nl2sql'):
                post(client, models_endpoint, {'action': 'set-default', 'role': role, 'id': native['id'], 'version': native['version']})
            chat_path = '/myai/apijson/sessions/chat'
            turn = {'mode': 'agent', 'content': '请读取所选书目', 'data_source_id': points[0]['id']}
            answer = post(client, chat_path, {**turn, 'session_id': 'isolated-native-test'})
            assert answer['success'] and 'alpha' in answer['content'] and 'private-test-reasoning' not in answer['content'], answer
            answer = post(client, chat_path, {**turn, 'data_source_id': points[1]['id'], 'session_id': 'isolated-native-test'})
            assert answer['success'] and 'beta' in answer['content'], answer
            assert all('alpha' not in str(message.get('content')) for message in Stub.turns[-3] if message['role'] == 'assistant')
            search = {'mode': 'search', 'database_search': True, 'structured_results': True}
            post(client, chat_path, {**search, 'session_id': 'isolated-sql', 'content': '请查书名'}, 400)
            response = post(client, chat_path, {**search, 'session_id': 'isolated-sql', 'content': '请查书名',
                                                'data_source_id': points[0]['id']})
            assert response['success'] and 'alpha' in response['content'], response
            response = post(client, chat_path, {**search, 'session_id': 'isolated-empty', 'content': '请查书名',
                                                'data_source_id': points[1]['id']})
            assert response['success'] and response['stats']['sql']['verified_empty'], response

            response = post(client, chat_path, {**search, 'session_id': 'isolated-clarify', 'content': '请确认',
                                                'data_source_id': points[0]['id']})
            assert '请提供书名' in response['content'], response

            from io import BytesIO
            from PIL import Image
            from unittest.mock import patch
            image = BytesIO()
            Image.new('RGB', (16, 16), '#124df2').save(image, 'PNG')
            pdf = BytesIO()
            Image.new('RGB', (16, 16), '#124df2').save(pdf, 'PDF')
            files = []
            for name, payload, mime in (('blue.png', image.getvalue(), 'image/png'),
                                        ('color.pdf', pdf.getvalue(), 'application/pdf')):
                uploaded = client.post('/myai/apijson/manager/files', data={'source': 'chat_upload'},
                                       files={'file': (name, payload, mime)})
                assert uploaded.status_code == 201, uploaded.text
                outcome = uploaded.json()
                if uploaded.headers.get('X-Data-Encrypted') == 'AES':
                    outcome = json.loads(decrypt_request_body(outcome['data'].encode(), config.COOKIE_AES_KEY.encode()))
                files.append(outcome['file']['file_id'])
            file_url = f'/myai/apijson/files/{files[0]}/download'
            assert client.get(file_url).content == image.getvalue()
            with without_login(client) as visitor:
                assert visitor.get(file_url).status_code == 401
            share_url = f'/myai/apijson/manager/files/{files[0]}/common-download'
            share_headers = {'Content-Type': 'application/json', 'X-Request-Encrypted': 'AES'}
            for enabled, expected in ((True, 200), (False, 401)):
                body = encrypt_response_data(json.dumps({'enabled': enabled}).encode(), config.COOKIE_AES_KEY.encode())
                assert client.put(share_url, content=body, headers=share_headers).status_code == 200
                with without_login(client) as visitor:
                    shared = visitor.get(file_url)
                    assert shared.status_code == expected, shared.text
                    if enabled:
                        assert shared.content == image.getvalue()
            assert not Stub.file_uploads
            with patch('views.session_view.extract_chat_text', side_effect=AssertionError('visual mode must not extract text')):
                chat_with_files = {'session_id': 'isolated-vision', 'content': '识别文件', 'model': native['id'], 'attachments': files}
                outcome = post(client, chat_path, {**chat_with_files, 'mode': 'llm'})
                assert outcome['success'] and outcome['content'] == 'blue document', outcome
                outcome = post(client, chat_path, {**chat_with_files, 'mode': 'agent', 'session_id': 'isolated-vision-agent'})
                assert outcome['success'] and outcome['content'] == 'blue document', outcome
                assert len(Stub.file_uploads) == 1
                from time import monotonic
                with patch('models.chat.native_attachments.monotonic', return_value=monotonic() + 3400):
                    refreshed = post(client, chat_path, {**chat_with_files, 'mode': 'llm', 'session_id': 'isolated-file-refresh'})
                    assert refreshed['content'] == 'blue document'
                assert len(Stub.file_uploads) == 2
                post(client, chat_path, {**chat_with_files, 'mode': 'llm', 'session_id': 'isolated-attachment-limit',
                                         'attachments': [files[0]] * 11}, 400)
                assert any(base64.b64decode(block['image_url']['url'].split(',', 1)[1]) == image.getvalue() for block in Stub.images)
            with patch('views.session_view.extract_chat_text', return_value='isolated-ocr-text') as extract:
                outcome = post(client, chat_path, {'mode': 'llm', 'session_id': 'isolated-ocr',
                                                  'content': '识别图片文字', 'attachments': files[:1]})
                assert outcome['success'] and extract.call_count == 1, outcome
            from PIL import ImageDraw, ImageFont
            from models.ocr import recognize_file
            scan = Image.new('RGB', (640, 170), 'white')
            ImageDraw.Draw(scan).text((25, 45), 'BOOK LIST 2026', font=ImageFont.load_default(size=56), fill='black')
            scan_file = BytesIO()
            scan.save(scan_file, 'PNG')
            assert '2026' in recognize_file('scan.png', scan_file.getvalue())['text']
            stream = encrypted_request(client, chat_path + '/stream', {
                **turn, 'session_id': 'isolated-agent-sse',
            })
            assert stream.status_code == 200, stream.text
            assert 'event: done' in stream.text and 'event: usage' in stream.text, stream.text
            stream_payloads = [decrypt_request_body(line[6:].encode(), config.COOKIE_AES_KEY.encode())
                               for line in stream.text.splitlines() if line.startswith('data: ')]
            assert any('alpha' in body.decode() for body in stream_payloads)
            assert all(b'private-test-reasoning' not in body for body in stream_payloads)
            studio = post(client, 'agent-studio/chat-agent/run', {
                'question': '识别图片与文档', 'runtime_engine': 'agent', 'tools': [], 'attachments': files,
            })
            assert studio['success'] and studio['answer'] == 'blue document', studio
            origin = 'https://embed.example'
            embed_app = post(client, 'chat-embed-apps', {
                'app_id': 'qa-books', 'name': '书目', 'origin': origin, 'sql_data_source_id': points[0]['id'],
                'sql_table_scope': ['books'], 'default_chat_mode': 'search_sql', 'rag_collection': [],
            })
            assert embed_app['app']['sql_data_source_id'] == points[0]['id'], embed_app
            issued = post(client, 'chat-embed-apps/qa-books/credential', {'action': 'issue'})['issued_credential']
            from urllib.parse import parse_qs, urlsplit
            from utils.chat_embed_auth import embed_crypto_key
            token_path = '/myai/apijson/chat-embed/qa-books/access'
            saved_cookies = dict(client.cookies)
            client.cookies.clear()
            anonymous = client
            token_request = {'namecode': 'reader-one', 'origin': origin}
            headers = {'Authorization': f'Bearer {issued}'}
            assert anonymous.post(token_path, json=token_request).status_code == 401
            assert anonymous.post(token_path, json={**token_request, 'origin': 'https://other.example'}, headers=headers).status_code == 403
            minted = anonymous.post(token_path, json=token_request, headers=headers)
            assert minted.status_code == 200, minted.text
            url = minted.json()['url']
            assert anonymous.get(url, headers={'Referer': 'https://other.example/'}).status_code == 403
            assert anonymous.get(url, headers={'Referer': origin + '/'}).status_code == 200
            from models.chat.embed_credentials import ACCESS_TTL
            from time import time
            with patch('models.chat.embed_credentials.time.time', return_value=time() + ACCESS_TTL + 1):
                assert anonymous.get(url, headers={'Referer': origin + '/'}).status_code == 401
            ticket = parse_qs(urlsplit(url).query)['ticket'][0]
            encrypted = encrypt_response_data(json.dumps({'namecode': 'reader-one'}).encode(), embed_crypto_key(ticket))
            embed_headers = {'X-MYAI-Chat-App': 'qa-books', 'X-MYAI-Chat-Namecode': 'reader-one', 'X-MYAI-Chat-Ticket': ticket,
                             'Content-Type': 'application/json', 'X-Request-Encrypted': 'AES'}
            list_path = '/myai/apijson/sessions/user/list'
            assert anonymous.post(list_path, content=encrypted, headers=embed_headers).status_code == 200
            assert anonymous.post(list_path, content=encrypted, headers={**embed_headers, 'X-MYAI-Chat-Namecode': 'reader-two'}).status_code == 401
            client.cookies.update(saved_cookies)
            post(client, 'chat-embed-apps/qa-books/credential', {'action': 'revoke'})
            client.cookies.clear()
            assert anonymous.post(list_path, content=encrypted, headers=embed_headers).status_code == 401
            assert anonymous.post(token_path, json=token_request, headers=headers).status_code == 401
            client.cookies.update(saved_cookies)
            post(client, 'r/01', {}, 400)
            post(client, 'r/02', {'data_source_id': points[0]['id'], 'name': 'private_notes', 'object_type': 'TABLE'}, 403)

            import asyncio
            from models.scheduler.business_sql import execute_scheduled_sql
            _, result = asyncio.run(execute_scheduled_sql({
                'created_by': username, 'config': {
                    'data_source_id': points[1]['id'], 'sql_text': 'SELECT title FROM books', 'mode': 'query',
                },
            }))
            assert result['preview'] == [{'title': 'beta'}]
            from models.workflow.nodes import WorkflowNodeMixin
            node = WorkflowNodeMixin()._run_database(
                {'data_source_id': points[0]['id'], 'sql': 'SELECT title FROM books WHERE title = %s', 'params': ['alpha']},
                {'run': {'created_by': username}},
            )
            assert node['rows'] == [{'title': 'alpha'}], node
            data = post(client, endpoint, {'action': 'save', 'name': 'write_beta', 'secret': os.environ['MYAI_QA_DATA_SECRET'],
                'host': config.MYSQL_HOST, 'port': config.MYSQL_PORT, 'schema': 'myai_books_beta', 'username': 'writing_qa',
                'purposes': ['scheduler-write', 'integration-write', 'import', 'workbench-write'],
                'tables': ['books', 'jxai_business_records']})
            writer = next(item for item in data['items'] if item['name'] == 'write_beta')
            write = asyncio.run(execute_scheduled_sql({
                'created_by': username,
                'config': {'data_source_id': writer['id'], 'sql_text': "INSERT INTO books VALUES ('scheduled')", 'mode': 'update'},
            }))
            assert write[1]['affected_rows'] == 1
            task = post(client, 'scheduler/tasks', {
                'task_name': '隔离写入调度', 'task_type': 'sql', 'enabled': False, 'schedule_type': 'interval',
                'schedule': {'interval_value': 60, 'interval_unit': 'second'},
                'config': {'data_source_id': writer['id'], 'sql_text': "INSERT INTO books VALUES ('worker')", 'mode': 'update'},
            })['task']
            run_id = post(client, f'scheduler/tasks/{task["id"]}/run', {}, 202)['run_id']
            from time import sleep
            for _ in range(50):
                run = post(client, f'scheduler/runs/{run_id}', {})['run']
                if run['status'] != 'running':
                    break
                sleep(.08)
            assert run['status'] == 'success', run
            from datetime import datetime
            from sqlalchemy import update
            from models.scheduler.entities import SchedulerTask

            post(client, f'scheduler/tasks/{task["id"]}/enabled', {'enabled': True})
            with get_database().transaction() as system:
                system.execute(update(SchedulerTask).where(SchedulerTask.id == task['id'])
                               .values(next_run_at=datetime(2020, 1, 1)))
            for _ in range(120):
                runs = post(client, f'scheduler/tasks/{task["id"]}/runs', {})['runs']
                timed = next((entry for entry in runs if entry['trigger_type'] == 'schedule'
                              and entry['status'] in ('success', 'failed')), None)
                if timed:
                    break
                sleep(.08)
            assert timed and timed['status'] == 'success', runs
            post(client, f'scheduler/tasks/{task["id"]}/enabled', {'enabled': False})
            assert post(client, 'connections/data-source', {'action': 'references', 'id': writer['id']})['items']
            integration = {'source_data_source_id': points[0]['id'], 'source_table': 'jxai_business_records',
                           'target_data_source_id': writer['id'], 'target_table': 'jxai_business_records',
                           'strategy_name': '样例集成', 'enabled': False}
            definition = post(client, 'data-integration/strategies', integration)['strategy']
            assert definition['source_data_source_id'] == points[0]['id'] and definition['target_data_source_id'] == writer['id']
            result = post(client, 'data-integration/run', integration)
            assert result['written_rows'] == 1
            post(client, 'data-integration/run', {**integration, 'source_data_source_id': points[1]['id']}, 400)
            upload = {'file': ('reading.csv', b'title\nimported\n', 'text/csv')}
            target = {'target_data_source_id': writer['id'], 'target_table': 'books'}
            preview = client.post('/myai/apijson/manager/data-import/preview', files=upload, data=target)
            assert preview.status_code == 200, preview.text
            if preview.headers.get('X-Data-Encrypted') == 'AES':
                preview_data = json.loads(decrypt_request_body(preview.json()['data'].encode(), config.COOKIE_AES_KEY.encode()))
            else:
                preview_data = preview.json()
            version = preview_data['target_data_source_version']
            imported = client.post('/myai/apijson/manager/data-import/run', files=upload, data={**target, 'target_data_source_version': version})
            assert imported.status_code == 200, imported.text
            events = [line[6:] for line in imported.text.splitlines() if line.startswith('data: ')]
            if imported.headers.get('X-Data-Encrypted') == 'AES':
                events = [decrypt_request_body(event.encode(), config.COOKIE_AES_KEY.encode()) for event in events]
            final = json.loads(events[-1])
            assert final['type'] == 'complete' and final['success'], final
            reading = post(client, 'common-tools/r/01', {'data_source_id': points[1]['id'], 'sql': 'SELECT title FROM books'})
            assert sorted(row['title'] for row in reading['rows']) == ['beta', 'imported', 'scheduled', 'worker', 'worker']
            post(client, 'common-tools/r/01', {'data_source_id': points[0]['id'], 'sql': 'SELECT title FROM myai_books_beta.books'}, 403)
            catalog = post(client, 'sql2api/catalog', {})
            assert len(catalog['sources']) == 2
            revision = catalog['revision']

            def change(action, **data):
                result = post(client, 'sql2api/change', {'action': action, 'revision': change.revision, **data})
                change.revision = result['revision']
                return result

            change.revision = revision
            catalog = change('create-folder', prefix='books', name='样例图书')
            folder = catalog['folders'][0]['id']
            catalog = change('create-api', folder_id=folder)
            api_id = catalog['folders'][0]['apis'][0]['id']
            draft = {'name': '图书接口', 'method': 'GET', 'path': '/titles', 'db': 'mysql',
                     'data_source_id': points[1]['id'], 'sql': 'SELECT title FROM books WHERE title = ${title}'}
            args = {'folder_id': folder, 'api_id': api_id}
            complete = post(client, 'sql2api/completion',
                            {'data_source_id': points[1]['id'], 'table': 'books', 'prefix': 'tit'})
            assert complete['columns'][0]['name'] == 'title', complete
            trial = post(client, 'sql2api/trial', {**args, 'definition': draft, 'values': {'title': 'beta'}})
            assert trial['rows'] == [{'title': 'beta'}], trial
            change('publish', **args, definition=draft)
            issued = change('issue-credential', **args)
            credential = issued['issued_credential']
            assert 'credential_hash' not in json.dumps(issued)
            url = '/myai/apijson/sql2api/books/titles?title=beta'
            with TestClient(app) as external:
                assert external.get(url).status_code == 403
                header = {'Authorization': 'Bearer ' + credential}
                response = external.get(url, headers=header)
                assert response.status_code == 200, response.text
                from utils.sql2api_crypto import sql2api_crypto_key
                data_key = sql2api_crypto_key(credential)
                public_data = json.loads(decrypt_request_body(response.json()['data'].encode(), data_key))
                assert public_data['rows'] == [{'title': 'beta'}], public_data
                assert external.get(url + '&data_source_id=' + points[0]['id'], headers=header).status_code == 400
                bound = points[1]
                switched = post(client, endpoint, {'action': 'save', 'id': bound['id'], 'version': bound['version'], 'enabled': False})
                disabled = next(item for item in switched['items'] if item['id'] == bound['id'])
                assert external.get(url, headers=header).status_code == 400
                post(client, endpoint, {'action': 'save', 'id': bound['id'], 'version': disabled['version'], 'enabled': True})
                assert external.get(url, headers=header).status_code == 200
                change('revoke-credential', **args)
                assert external.get(url, headers=header).status_code == 403
                change('unpublish', **args)
                assert external.get(url, headers=header).status_code == 404
            post(client, endpoint, {'action': 'save', 'id': points[0]['id'], 'version': points[0]['version'], 'enabled': False})
            post(client, 'common-tools/r/01', {'data_source_id': points[0]['id'], 'sql': 'SELECT title FROM books'}, 400)
            assert ManagerUserService().create_user('reader_qa', password)[0]
            client.cookies.clear()
            login(client, 'reader_qa', password)
            post(client, endpoint, {}, 403)
            post(client, 'common-tools/r/01', {'data_source_id': points[1]['id'], 'sql': 'SELECT title FROM books'}, 403)
        print('ASGI on isolated MySQL A/B: sources, CSV, cancellation, AI SQL, vector staging, scheduling, integration, import, native Agent, NL2SQL, images/files, basic OCR, private/shared files, embed credentials and SQL2API checks passed.')
    finally:
        model.shutdown()
