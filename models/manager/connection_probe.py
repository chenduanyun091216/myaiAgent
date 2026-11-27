"""Small, synthetic checks of a saved connection's declared capabilities."""

import base64
from io import BytesIO

import httpx
import pymysql
from PIL import Image

from models.manager.connections import inspect_connection, record_model_test


def _probe_model(connection, capability):
    settings = connection.settings
    message = {'role': 'user', 'content': 'Reply with the word ready.'}
    body = {'model': settings['model'], 'messages': [message]}
    if capability == 'vision':
        if not settings.get('vision'):
            raise ValueError('该配置未启用视觉输入')
        image = BytesIO()
        Image.new('RGB', (32, 32), '#124df2').save(image, format='PNG')
        data = base64.b64encode(image.getvalue()).decode()
        message['content'] = [
            {'type': 'text', 'text': 'What color is the image? Answer one English word.'},
            {'type': 'image_url', 'image_url': {'url': 'data:image/png;base64,' + data}},
        ]
    if capability == 'tools':
        if not settings.get('tools'):
            raise ValueError('该配置未启用工具调用')
        message['content'] = 'Call the connection_probe function now.'
        body['tools'] = [{'type': 'function', 'function': {
            'name': 'connection_probe', 'description': 'Confirm native tool support.',
            'parameters': {'type': 'object', 'properties': {}},
        }}]
        body['tool_choice'] = 'required'
    if settings['provider'] == 'deepseek':
        thinking = settings['thinking']
        body['thinking'] = {'type': 'disabled' if thinking == 'disabled' else 'enabled'}
        if thinking != 'disabled':
            body['reasoning_effort'] = thinking
    try:
        response = httpx.post(settings['base_url'] + '/chat/completions',
                              headers={'Authorization': 'Bearer ' + connection.secret},
                              json=body, timeout=25)
        if response.status_code >= 300:
            raise ValueError(f'模型端返回 HTTP {response.status_code}')
        answer = response.json()['choices'][0]['message']
    except httpx.RequestError as exc:
        raise ValueError(f'模型连接失败（{type(exc).__name__}）') from None
    except (KeyError, IndexError, TypeError):
        raise ValueError('模型返回格式与 Chat Completions 约定不符') from None
    if capability == 'tools':
        if not any(call.get('id') and call.get('function', {}).get('name') == 'connection_probe'
                   for call in answer.get('tool_calls') or []):
            raise ValueError('模型未返回原生工具调用')
    else:
        content = answer.get('content')
        if not isinstance(content, str) or not content.strip():
            raise ValueError('模型未返回可读文本')
        if capability == 'vision' and 'blue' not in content.lower():
            raise ValueError('模型未识别合成图的蓝色')


def _probe_data_source(connection):
    settings = connection.settings
    try:
        with pymysql.connect(host=settings['host'], port=settings['port'], database=settings['schema'],
                             user=settings['username'], password=connection.secret,
                             connect_timeout=5, read_timeout=5, write_timeout=5) as db:
            with db.cursor() as cursor:
                cursor.execute('SELECT 1')
                cursor.execute('SELECT TABLE_NAME FROM information_schema.TABLES WHERE TABLE_SCHEMA = %s',
                               (settings['schema'],))
                visible = {row[0] for row in cursor.fetchall()}
                if not set(settings['tables']) <= visible:
                    raise ValueError('存在当前账号不可见的授权表')
                cursor.execute('START TRANSACTION READ ONLY')
                for table in settings['tables']:
                    cursor.execute(f'SELECT 1 FROM `{table}` LIMIT 0')
                db.rollback()
    except pymysql.MySQLError as exc:
        code = exc.args[0] if exc.args and type(exc.args[0]) is int else '未知'
        raise ValueError(f'MySQL 连接或读取测试失败（错误码 {code}）') from None


def test_connection(kind, connection_id, version, capability=None):
    connection = inspect_connection(kind, connection_id, version=version)
    if kind == 'model':
        if capability not in ('text', 'vision', 'tools'):
            raise ValueError('请选择文本、视觉或工具调用测试')
        _probe_model(connection, capability)
        record_model_test(connection, capability)
        return {'capability': capability, 'passed': True}
    _probe_data_source(connection)
    return {'connection': True, 'metadata': True, 'read_sql': True}
