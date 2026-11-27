"""Supervise the single-container multi-worker deployment."""

import os
import logging
import signal
import subprocess
import sys
import time
from urllib.request import urlopen

from config import config
from runtime.install_configuration import validate_install_configuration


def _start(command, env=None):
    return subprocess.Popen(command, env=env, start_new_session=True)


def _stop(processes):
    for process in reversed(processes):
        if process.poll() is None:
            try:
                os.killpg(process.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
    deadline = time.monotonic() + 30
    for process in reversed(processes):
        remaining = max(0, deadline - time.monotonic())
        try:
            process.wait(timeout=remaining)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()


def _wait_chroma(process, port):
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        if process.poll() is not None:
            raise RuntimeError('Chroma 服务启动失败')
        try:
            with urlopen(f'http://127.0.0.1:{port}/api/v1/heartbeat', timeout=1):
                return
        except OSError:
            time.sleep(0.25)
    raise RuntimeError('等待 Chroma 服务就绪超时')


def _dependencies_ready():
    validate_install_configuration()
    import pymysql
    import redis

    connection = pymysql.connect(
        host=config.MYSQL_HOST, port=config.MYSQL_PORT,
        user=config.MYSQL_USER, password=config.MYSQL_PASSWORD,
        database=config.MYSQL_DATABASE, connect_timeout=2,
        read_timeout=2, write_timeout=2,
    )
    try:
        with connection.cursor() as cursor:
            cursor.execute('SELECT 1')
    finally:
        connection.close()
    return bool(redis.Redis(
        host=config.REDIS_HOST, port=config.REDIS_PORT,
        password=config.REDIS_PASSWORD or None, db=config.REDIS_DB,
        socket_connect_timeout=2, socket_timeout=2,
    ).ping())


def healthcheck():
    """Liveness must not restart healthy HTTP workers for a background outage."""
    try:
        with urlopen(f'http://127.0.0.1:{config.APP_PORT}/myai/apijson/check', timeout=2) as response:
            return 0 if response.status == 200 else 1
    except Exception:
        return 1


def readinesscheck():
    try:
        with urlopen(f'http://127.0.0.1:{config.APP_PORT}/myai/apijson/check', timeout=2) as response:
            if response.status != 200:
                return 1
        if not _dependencies_ready():
            return 1
        if config.GUNICORN_WORKERS <= 1:
            return 0
        with open('/proc/1/task/1/children', encoding='ascii') as children_file:
            children = children_file.read().split()
        commands = []
        for pid in children:
            with open(f'/proc/{pid}/cmdline', 'rb') as command_file:
                commands.append(command_file.read().replace(b'\0', b' ').decode('utf-8'))
        if not all(any(name in command for command in commands)
                   for name in ('chroma run', 'runtime.scheduler_main',
                                'runtime.background_main', 'gunicorn')):
            return 1
        with urlopen(f'http://127.0.0.1:{config.CHROMA_SERVER_PORT}/api/v1/heartbeat', timeout=2):
            return 0
    except Exception:
        return 1


def main():
    validate_install_configuration()
    if config.GUNICORN_WORKERS <= 1:
        os.execvp('gunicorn', ['gunicorn', '-c', 'gunicorn.conf.py', 'wsgi:app'])

    from models.database_init import init_database
    from models.storage.database import get_database

    if os.getenv('MYAI_SCHEMA_INIT', '1') != '0':
        init_database()
    get_database().engine.dispose()

    processes = []
    stopping = False

    def request_stop(_signum, _frame):
        nonlocal stopping
        stopping = True

    signal.signal(signal.SIGTERM, request_stop)
    signal.signal(signal.SIGINT, request_stop)
    port = config.CHROMA_SERVER_PORT
    child_env = dict(os.environ, MYAI_CHROMA_SERVER_HOST='127.0.0.1', MYAI_CHROMA_SERVER_PORT=str(port))
    try:
        from utils.runtime_logs import log_directory

        log_dir = log_directory()
        log_dir.mkdir(parents=True, exist_ok=True)
        chroma = _start([
            'chroma', 'run', '--path', config.CHROMA_PERSIST_DIR,
            '--host', '127.0.0.1', '--port', str(port),
            '--log-path', os.path.join(log_dir, 'chroma.log'),
        ])
        processes.append(chroma)
        _wait_chroma(chroma, port)
        if stopping:
            return 0
        commands = [
            ([sys.executable, '-m', 'runtime.scheduler_main'], dict(child_env, MYAI_PROCESS_ROLE='scheduler')),
            ([sys.executable, '-m', 'runtime.background_main'], dict(child_env, MYAI_PROCESS_ROLE='job')),
            (['gunicorn', '-c', 'gunicorn.conf.py', 'wsgi:app'], dict(child_env, MYAI_PROCESS_ROLE='web')),
        ]
        for command, environment in commands:
            processes.append(_start(command, environment))
        failures = [0] * len(commands)
        retry_at = [None] * len(commands)
        while not stopping:
            # Chroma and background failures must not terminate healthy HTTP workers.
            for index, (command, environment) in enumerate(commands):
                process = processes[index + 1]
                if process.poll() is None:
                    continue
                if retry_at[index] is None:
                    failures[index] += 1
                    retry_at[index] = time.monotonic() + min(60, 2 ** min(failures[index], 6))
                    logging.error('服务进程退出，独立恢复: role=%s code=%s attempt=%s',
                                  environment['MYAI_PROCESS_ROLE'], process.returncode, failures[index])
                if failures[index] <= 5 and time.monotonic() >= retry_at[index]:
                    try:
                        processes[index + 1] = _start(command, environment)
                    except OSError:
                        logging.exception('无法恢复服务进程: role=%s', environment['MYAI_PROCESS_ROLE'])
                    retry_at[index] = None
            time.sleep(0.5)
        return 0
    finally:
        _stop(processes)


if __name__ == '__main__':
    sys.exit(healthcheck() if '--healthcheck' in sys.argv else
             readinesscheck() if '--readinesscheck' in sys.argv else main())
