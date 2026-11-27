"""Model client configuration comes from the saved connection."""
import unittest
from unittest.mock import patch

from client.llm_client import get_llm_client
from models.exceptions import InvalidRequestException
from models.manager.connections import Connection


class LLMConnectionTest(unittest.TestCase):
    def setUp(self):
        self.connection = Connection(
            id='fixture-connection',
            name='Fixture model',
            version=2,
            settings={
                'base_url': 'https://model.example.invalid/v1',
                'model': 'fixture-model',
                'provider': 'openai',
            },
            secret='fixture-key',
        )

    def test_default_chat_uses_saved_model_connection(self):
        with patch('models.manager.connections.resolve_model', return_value=self.connection) as resolve:
            client = get_llm_client()

        resolve.assert_called_once_with(None, role='chat')
        self.assertEqual(client.base_url + client.endpoint, 'https://model.example.invalid/v1/chat/completions')
        self.assertEqual(client.connection_id, self.connection.id)
        self.assertEqual(client.connection_version, self.connection.version)
        self.assertEqual(client._build_headers()['Authorization'], 'Bearer fixture-key')
        for stream in (False, True):
            with self.subTest(stream=stream):
                payload = client._build_payload([], stream, 0, 0.7, 1)
                self.assertEqual(payload['model'], 'fixture-model')
                self.assertEqual(payload.get('stream_options'), {'include_usage': True} if stream else None)

    def test_explicit_connection_id_and_role_are_forwarded(self):
        with patch('models.manager.connections.resolve_model', return_value=self.connection) as resolve:
            get_llm_client('fixture-connection', role='nl2sql')

        resolve.assert_called_once_with('fixture-connection', role='nl2sql')

    def test_missing_connection_returns_configuration_error(self):
        message = '此功能尚未配置可用模型'
        with patch('models.manager.connections.resolve_model', side_effect=ValueError(message)):
            with self.assertRaisesRegex(InvalidRequestException, message):
                get_llm_client()
