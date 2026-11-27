"""启动和初始化共用的安装配置校验。"""

import os
from pathlib import Path

from config import BASE_DIR, ENV, STATE_DIR, config


def validate_install_configuration():
    required = {
        'MYAI_MYSQL_HOST': config.MYSQL_HOST,
        'MYAI_MYSQL_USER': config.MYSQL_USER,
        'MYAI_MYSQL_DATABASE': config.MYSQL_DATABASE,
        'MYAI_REDIS_HOST': config.REDIS_HOST,
    }
    missing = [name for name, value in required.items() if not str(value).strip()]
    if missing:
        raise RuntimeError('缺少 MyAIAgent 安装参数：' + '、'.join(missing))
    prefix = 'MYAI_TEST_' if ENV == 'testing' else 'MYAI_'
    if len(config.COOKIE_AES_KEY.encode('utf-8')) not in (16, 24, 32):
        raise RuntimeError(f'{prefix}COOKIE_AES_KEY 必须是 16、24 或 32 字节')
    if len(config.MANAGER_SESSION_SECRET.encode('utf-8')) < 32:
        raise RuntimeError(f'{prefix}MANAGER_SESSION_SECRET 至少需要 32 字节')
    if config.ENABLE_ABAO and not config.ENABLE_WICHAT:
        raise RuntimeError('启用 A宝前须启用 WiChat')
    project = Path(BASE_DIR)
    inherited = tuple(path.resolve() for path in (
        project / 'chroma_db', project / 'logs', project.parent / 'jxaiAgent',
        project.parent / 'jxai-files', Path.home() / 'jxai-state',
    ))
    directories = {
        'MYAI_STATE_DIR': STATE_DIR,
        'MYAI_FILE_STORAGE_DIR': config.FILE_STORAGE_DIR,
        'MYAI_CHROMA_PERSIST_DIR': config.CHROMA_PERSIST_DIR,
        'MYAI_WORKFLOW_RUN_DIR': config.WORKFLOW_RUN_DIR,
        'MYAI_LOG_DIR': os.getenv('MYAI_LOG_DIR') or Path(STATE_DIR) / 'logs',
    }
    for name, path in directories.items():
        if any(Path(path).resolve().is_relative_to(directory) for directory in inherited):
            raise RuntimeError(f'{name} 指向原项目或继承运行目录，请指定 MyAIAgent 独立目录')
