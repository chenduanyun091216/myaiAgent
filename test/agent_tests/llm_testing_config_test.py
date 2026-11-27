"""Check client configuration without loading database or network dependencies."""
import ast
import importlib.util
import os
from pathlib import Path
import typing
import unittest
from unittest.mock import patch

from jinja2 import Environment, FileSystemLoader, select_autoescape


ROOT = Path(__file__).resolve().parents[2]


class LLMTestingConfigTest(unittest.TestCase):
    def setUp(self):
        self.load_config('deepseek')

    def load_config(self, provider, openai_key=''):
        spec = importlib.util.spec_from_file_location('config', ROOT / 'config.py')
        self.config_module = importlib.util.module_from_spec(spec)
        source = ast.parse((ROOT / 'config.py').read_text(encoding='utf-8'))
        for node in source.body:
            if isinstance(node, ast.Assign) and any(isinstance(target, ast.Name) and target.id == 'TEST_MODEL'
                                                    for target in node.targets):
                node.value = ast.copy_location(ast.Constant(provider), node.value)
        with patch.dict(os.environ, {'APP_ENV': 'testing', 'TEST_OPENAI_API_KEY': openai_key}):
            exec(compile(source, 'config.py', 'exec'), vars(self.config_module))
        self.config_module.ENV = 'testing'
        self.config_module.config = self.config_module.TestConfig()
        tree = ast.parse((ROOT / 'client/llm_client.py').read_text(encoding='utf-8'))
        tree.body = [node for node in tree.body if isinstance(node, (ast.ClassDef, ast.FunctionDef))]
        self.namespace = dict(vars(typing), config=self.config_module.config,
                              CacheService=lambda: None, PromptTemplateService=lambda: None)
        exec(compile(tree, 'client/llm_client.py', 'exec'), self.namespace)

    def client(self, **kwargs):
        with patch.dict('sys.modules', {'config': self.config_module}):
            return self.namespace['get_llm_client'](**kwargs)

    def test_testing_factory_uses_generic_config_without_deepseek_attributes(self):
        client = self.client()
        config = self.config_module.config
        self.assertFalse(hasattr(config, 'TEST_DEEPSEEK_BASE_URL'))
        self.assertEqual(client.base_url + client.endpoint,
                         config.LLM_BASE_URL + '/chat/completions')
        self.assertEqual(client.model, config.LLM_MODEL)
        self.assertEqual(client.api_key, config.LLM_API_KEY)
        self.assertEqual(client.timeout, config.LLM_TIMEOUT)

    def test_ollama_payload_uses_standard_chat_fields(self):
        self.load_config('ollama')
        client = self.client()
        payload = client._build_payload([{'role': 'user', 'content': 'hello'}], False, 1, 0.7, 1.0)
        self.assertEqual(payload['model'], self.config_module.config.LLM_MODEL)
        self.assertNotIn('thinking', payload)
        self.assertEqual(payload['reasoning_effort'], 'none')

    def test_local_ollama_bypasses_the_proxy_and_preserves_existing_exclusions(self):
        with patch.dict('os.environ', {'NO_PROXY': '127.*,example.test', 'no_proxy': '127.*,example.test'}):
            self.config_module.configure_ollama_proxy('http://127.0.0.1:11434/v1')
            for key in ('NO_PROXY', 'no_proxy'):
                self.assertEqual(os.environ[key], '127.*,example.test,127.0.0.1')

    def test_ollama_chat_shows_configured_default_and_both_local_models(self):
        self.load_config('ollama')
        self.config_module.config.LLM_MODEL = 'qwen3:14b'
        models = self.config_module.chat_model_options('testing')
        env = Environment(loader=FileSystemLoader(ROOT / 'templates'), autoescape=select_autoescape())
        html = env.get_template('manager/chat.html').render(
            manager_chat_models=models, manager_chat_default_model=self.config_module.config.LLM_MODEL,
        )
        self.assertIn('<option value="qwen3:14b" selected>qwen3:14b</option>', html)
        self.assertIn('<option value="qwen3:8b">qwen3:8b</option>', html)
        self.assertIn('<option value="qwen2.5:7b">qwen2.5:7b</option>', html)
        self.assertNotIn('DeepSeek', html)
        self.assertEqual(self.client()._build_payload([], True, 1, 0.7, 1.0)['model'], 'qwen3:14b')
        self.assertEqual(self.client(model='qwen2.5:7b')._build_payload([], True, 1, 0.7, 1.0)['model'],
                         'qwen2.5:7b')

    def test_deepseek_testing_selection_reaches_stream_and_json_payloads(self):
        self.config_module.config.LLM_MODEL = 'deepseek-flash'
        for model in ('deepseek-flash', 'deepseek-v4-pro'):
            client = self.client(model=model)
            self.assertEqual(client.base_url, self.config_module.config.LLM_BASE_URL)
            for stream in (False, True):
                self.assertEqual(client._build_payload([], stream, 1, 0.7, 1.0)['model'], model)
        self.assertEqual(self.client().model, 'deepseek-flash')

    def test_openai_selection_uses_its_own_endpoint_and_key(self):
        self.load_config('openai', openai_key='openai-test-key')
        models = self.config_module.chat_model_options('testing')
        self.assertEqual(list(models), ['gpt-6-luna', 'gpt-5.4-mini', 'gpt-6.1-terra'])
        self.assertTrue(models.keys().isdisjoint(self.config_module.chat_model_options('production')))
        env = Environment(loader=FileSystemLoader(ROOT / 'templates'), autoescape=select_autoescape())
        html = env.get_template('manager/chat.html').render(
            manager_chat_models=models, manager_chat_default_model=self.config_module.config.LLM_MODEL,
        )
        self.assertIn('<option value="gpt-6-luna" selected>OpenAI GPT-6 Luna</option>', html)
        self.assertIn('<option value="gpt-5.4-mini">OpenAI GPT-5.4 mini</option>', html)
        self.assertIn('<option value="gpt-6.1-terra">OpenAI GPT-6.1 Terra</option>', html)

        self.assertEqual(self.client().model, 'gpt-6-luna')
        for model in models:
            with self.subTest(model=model):
                openai = self.client(model=model)
                self.assertEqual(openai.base_url + openai.endpoint, 'https://api.openai.com/v1/chat/completions')
                self.assertEqual(openai._build_headers()['Authorization'], 'Bearer openai-test-key')
                for stream in (False, True):
                    payload = openai._build_payload([], stream, 1, 0.7, 1.0)
                    self.assertEqual(payload['model'], model)
                    self.assertEqual(payload['reasoning_effort'], 'none')
                    self.assertNotIn('thinking', payload)
                    self.assertEqual(payload.get('stream_options'), {'include_usage': True} if stream else None)

    def test_openai_is_unavailable_without_a_testing_key(self):
        self.load_config('openai')
        with self.assertRaisesRegex(ValueError, 'TEST_OPENAI_API_KEY'):
            self.client()

    def test_production_factory_keeps_gateway_endpoint(self):
        self.config_module.ENV = 'production'
        client = self.client()
        self.assertEqual(type(client).__name__, 'ProductionLLMClient')
        self.assertEqual(client.endpoint, '/lmp-cloud-ias-server/api/llm/chat/completions/V2')

    def test_production_override_only_changes_model_in_gateway_payload(self):
        self.config_module.ENV = 'production'
        self.config_module.config.LLM_MODEL = 'SGGM-NLP-80B'
        default = self.client()
        selected = self.client(model='SGGM-NLP-14B')
        self.assertEqual(selected.base_url + selected.endpoint, default.base_url + default.endpoint)
        self.assertEqual(selected._build_headers(), default._build_headers())
        for stream in (False, True):
            default_payload = default._build_payload([], stream, 1, 0.7, 1.0)
            self.assertEqual(default_payload['model'], 'SGGM-NLP-80B')
            self.assertEqual(selected._build_payload([], stream, 1, 0.7, 1.0),
                             dict(default_payload, model='SGGM-NLP-14B'))
        self.assertEqual(self.client().model, 'SGGM-NLP-80B')

    def test_ollama_requests_usage_only_for_streaming(self):
        self.load_config('ollama')
        client = self.client()
        payload = client._build_payload([], True, 1, 0.7, 1.0)
        self.assertEqual(payload.get('stream_options'), {'include_usage': True})
        payload = client._build_payload([], False, 1, 0.7, 1.0)
        self.assertNotIn('stream_options', payload)
