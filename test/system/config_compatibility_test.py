"""启动配置的平铺访问与环境覆盖兼容性。"""
import os
import runpy
import unittest
from pathlib import Path
from unittest.mock import patch


_CONFIG = Path(__file__).resolve().parents[2] / 'config.py'


class ConfigCompatibilityTest(unittest.TestCase):
    def load_config(self, **env):
        with patch.dict(os.environ, env, clear=True):
            return runpy.run_path(str(_CONFIG))

    def test_production_shared_defaults_remain_accessible(self):
        namespace = self.load_config(APP_ENV='production')
        config = namespace['config']
        base = namespace['Config']
        for key in ('LLM_TEMPERATURE', 'LLM_TOP_P', 'LLM_TIMEOUT',
                    'REDIS_PORT', 'REDIS_PASSWORD', 'REDIS_DB',
                    'MYSQL_CHARSET', 'ORACLE_CONNECT_TIMEOUT'):
            with self.subTest(key=key):
                self.assertEqual(getattr(config, key), getattr(base, key))

    def test_production_environment_overrides(self):
        config = self.load_config(
            APP_ENV='production', LLM_TIMEOUT='123', LLM_TEMPERATURE='0.2',
            LLM_TOP_P='0.8', REDIS_PORT='16379', REDIS_PASSWORD='test-only',
            REDIS_DB='4', ORACLE_CONNECT_TIMEOUT='9')['config']
        for key, value in dict(LLM_TIMEOUT=123, LLM_TEMPERATURE=0.2,
                               LLM_TOP_P=0.8, REDIS_PORT=16379,
                               REDIS_PASSWORD='test-only', REDIS_DB=4,
                               ORACLE_CONNECT_TIMEOUT=9).items():
            self.assertEqual(getattr(config, key), value)

    def test_testing_uses_test_overrides(self):
        config = self.load_config(
            APP_ENV='testing', LLM_TIMEOUT='123', TEST_LLM_TIMEOUT='45',
            REDIS_PORT='16379', TEST_REDIS_PORT='26379')['config']
        self.assertEqual(config.LLM_TIMEOUT, 45)
        self.assertEqual(config.REDIS_PORT, 26379)
        self.assertEqual(config.MYSQL_CHARSET, 'utf8mb4')
