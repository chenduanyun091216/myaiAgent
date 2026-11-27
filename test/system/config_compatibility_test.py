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
        namespace = self.load_config(MYAI_APP_ENV='production')
        config = namespace['config']
        base = namespace['Config']
        for key in ('LLM_TEMPERATURE', 'LLM_TOP_P', 'LLM_TIMEOUT',
                    'REDIS_PORT', 'REDIS_PASSWORD', 'REDIS_DB',
                    'MYSQL_DATABASE'):
            with self.subTest(key=key):
                self.assertEqual(getattr(config, key), getattr(base, key))

    def test_production_environment_overrides(self):
        config = self.load_config(
            MYAI_APP_ENV='production', MYAI_LLM_TIMEOUT='123', MYAI_LLM_TEMPERATURE='0.2',
            MYAI_LLM_TOP_P='0.8', MYAI_REDIS_PORT='16379', MYAI_REDIS_PASSWORD='test-only',
            MYAI_REDIS_DB='4', MYAI_MYSQL_DATABASE='fixture_system')['config']
        for key, value in dict(LLM_TIMEOUT=123, LLM_TEMPERATURE=0.2,
                               LLM_TOP_P=0.8, REDIS_PORT=16379,
                               REDIS_PASSWORD='test-only', REDIS_DB=4,
                               MYSQL_DATABASE='fixture_system').items():
            self.assertEqual(getattr(config, key), value)

    def test_testing_uses_test_settings_without_reading_credentials_file(self):
        overrides = dict(
            MYSQL_HOST='127.0.0.1', MYSQL_PORT=58983, MYSQL_USER='fixture-user',
            MYSQL_DATABASE='fixture-system', MYSQL_PASSWORD='test-mysql', REDIS_PASSWORD='test-redis',
            COOKIE_AES_KEY='test-aes', MANAGER_SESSION_SECRET='test-session',
            CONFIG_MASTER_KEY='test-master', MANAGER_LOGIN_PRIVATE_KEY='test-rsa',
            FILE_STORAGE_DIR='/tmp/myai-test-files',
        )
        production_env = {f'MYAI_{name}': 'production-value' for name in overrides}
        production_env['MYAI_MYSQL_PORT'] = '3306'
        testing_env = {f'MYAI_TEST_{name}': str(value) for name, value in overrides.items()}
        with patch.object(Path, 'read_text', side_effect=AssertionError('unexpected configuration file access')):
            namespace = self.load_config(
                MYAI_APP_ENV='testing', MYAI_REDIS_PORT='26379',
                **production_env, **testing_env,
            )
        config = namespace['config']
        self.assertIsInstance(config, namespace['TestConfig'])
        self.assertEqual(config.MYSQL_HOST, '127.0.0.1')
        self.assertEqual(config.MYSQL_PORT, 58983)
        self.assertEqual(config.REDIS_PORT, 58984)
        for key, value in overrides.items():
            with self.subTest(key=key):
                self.assertEqual(getattr(config, key), value)

    def test_testing_uses_local_defaults_without_production_overrides(self):
        production = dict(
            MYSQL_PASSWORD='production-mysql', REDIS_PASSWORD='production-redis',
            COOKIE_AES_KEY='production-aes', MANAGER_SESSION_SECRET='production-session',
            CONFIG_MASTER_KEY='production-master', MANAGER_LOGIN_PRIVATE_KEY='production-rsa',
            FILE_STORAGE_DIR='/tmp/production-files',
        )
        namespace = self.load_config(MYAI_APP_ENV='testing',
                                     **{f'MYAI_{name}': value for name, value in production.items()})
        config = namespace['config']
        for name, value in production.items():
            with self.subTest(name=name):
                self.assertNotEqual(getattr(config, name), value)
