"""Local installer and server entry point, invoked from the project directory."""
import base64
from getpass import getpass
import os
from pathlib import Path
import secrets
import sys
import tempfile

from dotenv import dotenv_values


def prompt(label, default):
    return input(f'{label} [{default}]：').strip() or default


def write_new_config(path):
    values = {
        'MYSQL_HOST': prompt('MySQL 主机', '127.0.0.1'),
        'MYSQL_PORT': prompt('MySQL 端口', '3306'),
        'MYSQL_DATABASE': prompt('MySQL 专用空库', 'myai'),
        'MYSQL_USER': prompt('MySQL 专用账号', 'myai'),
        'MYSQL_PASSWORD': getpass('MySQL 密码：'),
        'REDIS_HOST': prompt('Redis 主机', '127.0.0.1'),
        'REDIS_PORT': prompt('Redis 端口', '6379'),
        'REDIS_DB': prompt('Redis DB', '0'),
        'REDIS_PASSWORD': getpass('Redis 密码（未启用密码时回车）：'),
        'COOKIE_AES_KEY': secrets.token_hex(16),
        'MANAGER_SESSION_SECRET': secrets.token_hex(32),
        'CONFIG_MASTER_KEY': base64.b64encode(secrets.token_bytes(32)).decode(),
    }
    # Publish the complete private file without replacing another installer's keys.
    with tempfile.NamedTemporaryFile(mode='w', dir=path.parent, encoding='utf-8') as tmp:
        for key, value in values.items():
            escaped = value.replace('\\', '\\\\').replace("'", "\\'")
            tmp.write(f"MYAI_{key}='{escaped}'\n")
        tmp.flush()
        os.link(tmp.name, path)
    print('已生成私有 .env。请与数据库一起备份。')


def main():
    init = sys.argv[1:] == ['--init']
    path = Path('.env')
    if init and not path.exists() and not os.getenv('MYAI_MYSQL_HOST'):
        write_new_config(path)
    if path.is_file():
        values = dotenv_values(path, interpolate=False)
        legacy_test = values.get('MYAI_APP_ENV') == 'testing'
        for key, value in values.items():
            if value is None or not key.startswith('MYAI_'):
                continue
            if legacy_test and os.getenv('MYAI_APP_ENV', 'testing') != 'testing':
                continue
            if legacy_test and key == 'MYAI_APP_PORT':
                continue  # Existing trial installations use TestConfig's local port.
            if legacy_test and key[5:].startswith(('MYSQL_', 'REDIS_', 'COOKIE_AES_KEY',
                    'MANAGER_SESSION_SECRET', 'CONFIG_MASTER_KEY', 'FILE_STORAGE_DIR')):
                key = 'MYAI_TEST_' + key[5:]
            os.environ.setdefault(key, value)
    from config import config
    if init:
        from client.redis_client import get_redis
        from runtime.install_configuration import validate_install_configuration
        validate_install_configuration()
        get_redis(required=True)
        from scripts.init_database import main as initialize
        initialize([])
        return
    os.execv(sys.executable, [sys.executable, '-m', 'uvicorn', 'run:create_app', '--factory',
                              '--host', config.APP_HOST, '--port', str(config.APP_PORT), *sys.argv[1:]])


if __name__ == '__main__':
    main()
