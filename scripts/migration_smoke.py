"""Create disposable MySQL and Redis instances and test only their synthetic data."""
import os
import base64
import secrets
import socket
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from textwrap import dedent
from time import monotonic, sleep

import pymysql
import redis

def free_port():
    with socket.socket() as sock:
        sock.bind(('127.0.0.1', 0))
        return sock.getsockname()[1]

def wait_until(check, process):
    deadline = monotonic() + 20
    while monotonic() < deadline and process.poll() is None:
        try:
            if check():
                return
        except (OSError, pymysql.MySQLError, redis.RedisError):
            sleep(0.15)
    raise RuntimeError('isolated service failed to start')

def check(qa_dir):
    port, redis_port = free_port(), free_port()
    mysql = subprocess.Popen([
        'mysqld', '--no-defaults', '--datadir=' + str(qa_dir), '--bind-address=127.0.0.1',
        '--port=' + str(port), '--mysqlx=OFF', '--socket=' + str(qa_dir / 'mysqld.sock'),
        '--log-error=' + str(qa_dir / 'mysqld.log'), '--pid-file=' + str(qa_dir / 'mysqld.pid'),
    ])
    redis_process = None
    try:
        redis_process = subprocess.Popen([
            'redis-server', '--port', str(redis_port), '--bind', '127.0.0.1',
            '--dir', str(qa_dir), '--save', '', '--appendonly', 'no',
            '--logfile', str(qa_dir / 'redis.log'),
        ])
        wait_until(lambda: redis.Redis(port=redis_port).ping(), redis_process)

        def mysql_ready():
            with pymysql.connect(host='127.0.0.1', port=port, user='root', connect_timeout=1):
                return True

        wait_until(mysql_ready, mysql)
        data_secret = secrets.token_hex(20)
        initial_password = 'Q!5' + secrets.token_hex(15)
        with pymysql.connect(host='127.0.0.1', port=port, user='root', autocommit=True) as connection:
            with connection.cursor() as cursor:
                for name in ('myai_install_config_qa', 'myai_old_config_qa', 'myai_unknown_config_qa'):
                    cursor.execute('CREATE DATABASE IF NOT EXISTS ' + name)
                cursor.execute('CREATE TABLE IF NOT EXISTS myai_old_config_qa.jxai_example (id INT)')
                cursor.execute('CREATE TABLE IF NOT EXISTS myai_unknown_config_qa.other_example (id INT)')

                for schema, title in [('myai_books_alpha', 'alpha'), ('myai_books_beta', 'beta')]:
                    cursor.execute('CREATE DATABASE IF NOT EXISTS ' + schema)
                    for table in ('books', 'jxai_business_records'):
                        cursor.execute(f'CREATE TABLE IF NOT EXISTS {schema}.{table} (title VARCHAR(20))')
                        cursor.execute(f'DELETE FROM {schema}.{table}')
                        cursor.execute(f'INSERT INTO {schema}.{table} VALUES (%s)', (title,))
                cursor.execute("CREATE USER IF NOT EXISTS 'reading_qa'@'127.0.0.1'")
                cursor.execute("ALTER USER 'reading_qa'@'127.0.0.1' IDENTIFIED BY %s", (data_secret,))
                for schema in ('myai_books_alpha', 'myai_books_beta'):
                    cursor.execute(f"GRANT SELECT ON {schema}.* TO 'reading_qa'@'127.0.0.1'")
                cursor.execute("CREATE USER 'writing_qa'@'127.0.0.1' IDENTIFIED BY %s", (data_secret,))
                cursor.execute("GRANT SELECT, INSERT, UPDATE, DELETE ON myai_books_beta.* TO 'writing_qa'@'127.0.0.1'")

        env = {key: value for key, value in os.environ.items() if not key.startswith(('MYAI_', 'JXAI_'))}
        env.update(MYAI_MYSQL_HOST='127.0.0.1', MYAI_MYSQL_PORT=str(port),
                   MYAI_MYSQL_USER='root', MYAI_REDIS_HOST='127.0.0.1', MYAI_REDIS_PORT=str(redis_port),
                   MYAI_COOKIE_AES_KEY=secrets.token_hex(16), MYAI_MANAGER_SESSION_SECRET=secrets.token_hex(32),
                   MYAI_STATE_DIR=str(qa_dir / 'config-state'), MYAI_QA_PASSWORD=initial_password,
                   MYAI_QA_DATA_SECRET=data_secret, MYAI_CONFIG_MASTER_KEY=base64.b64encode(os.urandom(32)).decode(),
                   MYAI_SCHEDULER_POLL_SECONDS='1', HF_HUB_OFFLINE='1')
        def worker(db, code, timeout=100):
            return subprocess.run([sys.executable, '-c', dedent(code)], env=dict(env, MYAI_MYSQL_DATABASE=db),
                                  capture_output=True, text=True, timeout=timeout)
        init = '''
    import os
    from models.database_init import init_database
    init_database(first_admin=(USERNAME, os.environ["MYAI_QA_PASSWORD"]))
    '''
        with ThreadPoolExecutor(2) as jobs:
            futures = [jobs.submit(worker, 'myai_install_config_qa', init.replace('USERNAME', repr(name)))
                       for name in ('reader', 'owner')]
            for future in futures:
                result = future.result()
                if result.returncode:
                    raise RuntimeError(result.stdout + result.stderr)
        result = worker('myai_install_config_qa', '''
    from sqlalchemy import inspect, select
    from models.database_init import require_installed_database
    from models.manager.entities import User
    db = require_installed_database()
    assert all(name.startswith('myai_') for name in inspect(db.engine).get_table_names())
    with db.transaction() as session:
        rows = session.scalars(select(User)).all()
        assert len(rows) == 1, len(rows)
        assert rows[0].username in ('reader', 'owner') and rows[0].is_admin == 1
    print('concurrent bootstrap:', len(inspect(db.engine).get_table_names()), 'owned tables, one administrator')
    ''')
        assert not result.returncode, result.stdout + result.stderr
        print(result.stdout.strip())
        for db, expected in [('myai_old_config_qa', '存在原项目表'), ('myai_unknown_config_qa', '归属未确认')]:
            result = worker(db, 'from models.database_init import init_database; init_database()')
            assert result.returncode and expected in result.stderr, result.stderr
        with pymysql.connect(host='127.0.0.1', port=port, user='root') as connection:
            with connection.cursor() as cursor:
                for db, table in [('myai_old_config_qa', 'jxai_example'), ('myai_unknown_config_qa', 'other_example')]:
                    cursor.execute('SHOW TABLES FROM ' + db)
                    assert cursor.fetchall() == ((table,),)
        print('foreign schema cases: 2 rejected without new tables')
        with pymysql.connect(host='127.0.0.1', port=port, user='root') as connection:
            with connection.cursor() as cursor:
                cursor.execute('SELECT username FROM myai_install_config_qa.myai_user')
                admin = cursor.fetchone()[0]
        result = subprocess.run([sys.executable, str(Path(__file__).with_name('migration_api_smoke.py'))],
                                env=dict(env, MYAI_MYSQL_DATABASE='myai_install_config_qa', MYAI_QA_OWNER=admin),
                                capture_output=True, text=True, timeout=130)
        if result.returncode:
            raise RuntimeError(result.stdout + result.stderr)
        print(result.stdout.strip())
        restore_schema = 'myai_restore_qa'
        mysql_options = ['--no-defaults', '--host=127.0.0.1', '--port=' + str(port), '--user=root']
        dump = subprocess.run(['mysqldump', *mysql_options, '--single-transaction', '--no-tablespaces',
                               'myai_install_config_qa'], capture_output=True, check=True).stdout
        with pymysql.connect(host='127.0.0.1', port=port, user='root', autocommit=True) as connection:
            with connection.cursor() as cursor:
                cursor.execute('CREATE DATABASE myai_restore_qa')
        subprocess.run(['mysql', *mysql_options, restore_schema], input=dump, capture_output=True, check=True)
        from shutil import copytree

        restore_state = qa_dir / 'restored-state'
        copytree(qa_dir / 'config-state', restore_state)
        (qa_dir / 'config-state').rename(qa_dir / 'backed-up-state')
        restored = subprocess.run([sys.executable, '-c', dedent("""
            import os
            from models.database_init import require_installed_database
            from models.files.storage import FileStorageService
            from models.manager.connections import resolve_model, list_user_sources, resolve_data_source
            from models.manager.users import ManagerUserService

            require_installed_database()
            owner = ManagerUserService().get_user(os.environ['MYAI_QA_OWNER'])
            assert owner['is_admin'] and owner['status'] == 'approved'
            model = resolve_model(role='agent')
            assert model.settings['tools_verified'] and model.secret
            source = list_user_sources(owner, 'scheduler-write')[0]
            resolved = resolve_data_source(source['id'], user=owner, purpose='scheduler-write')
            assert resolved.secret == os.environ['MYAI_QA_DATA_SECRET']
            from sqlalchemy import select
            from models.files.entities import StoredFile
            from models.scheduler.entities import SchedulerTask
            from models.storage.database import get_database
            with get_database().transaction() as db:
                file_id = db.scalar(select(StoredFile.file_id).where(StoredFile.original_name == 'blue.png'))
                assert db.scalar(select(SchedulerTask.enabled)) == 0
            assert FileStorageService().read_bytes(file_id).startswith(bytes.fromhex('89504e47'))
        """)], env=dict(env, MYAI_MYSQL_DATABASE=restore_schema, MYAI_QA_OWNER=admin,
                        MYAI_STATE_DIR=str(restore_state)), capture_output=True, text=True, timeout=30)
        if restored.returncode:
            raise RuntimeError(restored.stderr)
        print('isolated restore: installation marker, admin, model and database credentials, local attachment and disabled task verified')


    finally:
        for process in (redis_process, mysql):
            if process is not None and process.poll() is None:
                process.terminate()
                process.wait(timeout=15)

if __name__ == '__main__':
    with tempfile.TemporaryDirectory(prefix='myai-migration-qa-') as directory:
        qa_dir = Path(directory)
        subprocess.run(['mysqld', '--no-defaults', '--initialize-insecure', '--datadir=' + directory,
                        '--log-error=' + str(qa_dir / 'init.log')], check=True)
        check(qa_dir)
