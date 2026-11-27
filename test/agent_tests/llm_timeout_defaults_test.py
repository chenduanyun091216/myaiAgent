import importlib.util
import os
from pathlib import Path
import unittest
from unittest.mock import patch

from client.llm_client import LLMClient


class LLMTimeoutDefaultsTest(unittest.TestCase):
    def load_config(self):
        spec = importlib.util.spec_from_file_location('timeout_test_config', Path('config.py'))
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    def test_all_environments_default_to_300_seconds(self):
        with patch.dict(os.environ):
            os.environ.pop('LLM_TIMEOUT', None)
            os.environ.pop('TEST_LLM_TIMEOUT', None)
            module = self.load_config()
        for cls in (module.Config, module.TestConfig, module.ProductionConfig):
            self.assertEqual(cls.LLM_TIMEOUT, 300)
        with patch('client.llm_client.CacheService'), patch('client.llm_client.PromptTemplateService'):
            self.assertEqual(LLMClient('https://example.test', 'unused', 'test').timeout, 300)

    def test_explicit_environment_timeouts_still_override_defaults(self):
        with patch.dict(os.environ, {'LLM_TIMEOUT': '420', 'TEST_LLM_TIMEOUT': '360'}):
            module = self.load_config()
        self.assertEqual(module.ProductionConfig.LLM_TIMEOUT, 420)
        self.assertEqual(module.TestConfig.LLM_TIMEOUT, 360)
