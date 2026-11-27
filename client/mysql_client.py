import os
import pymysql
import logging
import threading
from contextlib import contextmanager
from queue import Queue, Empty
from config import config
from client.query_columns import unique_column_names

logger = logging.getLogger(__name__)

MYSQL_CHARSET = 'utf8mb4'


class _ConnectionPool:
    """轻量级 MySQL 连接池，线程安全"""

    def __init__(self, min_size=1, max_size=2, options=None):
        self.options = options
        self._min_size = min_size
        self._max_size = max_size
        self._pool = Queue(maxsize=max_size)
        self._created = 0
        self._lock = threading.Lock()
        # 不在此处创建连接，改为 acquire 时按需创建
        # 避免 MySQL 不可用时 app 无法启动

    def _new_connection(self):
        with self._lock:
            if self._created >= self._max_size:
                return None
            self._created += 1
        try:
            return self._create_connection()
        except Exception:
            with self._lock:
                self._created -= 1
            raise

    def _close_connection(self, conn):
        try:
            conn.close()
        except Exception:
            pass
        with self._lock:
            if self._created > 0:
                self._created -= 1

    def _create_connection(self):
        options = self.options or {
            'host': config.MYSQL_HOST, 'port': config.MYSQL_PORT, 'user': config.MYSQL_USER,
            'password': config.MYSQL_PASSWORD, 'database': config.MYSQL_DATABASE,
        }
        timeout = int(os.getenv('MYAI_MYSQL_IO_TIMEOUT', '60'))
        return pymysql.connect(**options, charset=MYSQL_CHARSET, autocommit=True, connect_timeout=5,
                               read_timeout=timeout, write_timeout=timeout, cursorclass=pymysql.cursors.DictCursor)

    def close(self):
        while True:
            try:
                self._close_connection(self._pool.get_nowait())
            except Empty:
                return

    def _check_connection(self, conn):
        try:
            conn.ping(reconnect=True)
            return conn
        except Exception:
            logger.warning("数据库连接失效，重新创建")
            self._close_connection(conn)
            new_conn = self._new_connection()
            if new_conn is None:
                raise RuntimeError("数据库连接池耗尽，无法重新创建连接")
            return new_conn

    def acquire(self, timeout=5):
        # 按需创建初始连接（懒加载）
        while self._pool.qsize() < self._min_size:
            try:
                conn = self._new_connection()
                if conn is None:
                    break
                self._pool.put_nowait(conn)
            except Exception as e:
                logger.warning("预创建连接失败: %s", e)
                break

        try:
            conn = self._pool.get(block=False)
            return self._check_connection(conn)
        except Empty:
            conn = self._new_connection()
            if conn is not None:
                return self._check_connection(conn)
            try:
                conn = self._pool.get(timeout=timeout)
                return self._check_connection(conn)
            except Empty:
                raise RuntimeError("数据库连接池耗尽，无法获取连接")

    def release(self, conn):
        try:
            self._pool.put(conn, block=False)
        except Exception:
            self._close_connection(conn)

class MySQLClient:
    _instance = None
    _lock = threading.Lock()

    def __new__(cls):
        if cls._instance is None:
            with cls._lock:
                if cls._instance is None:
                    cls._instance = super().__new__(cls)
                    cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if self._initialized:
            return
        self._initialized = True
        self._thread_state = threading.local()
        self.last_error = None
        self._pool = _ConnectionPool(min_size=1, max_size=2)
        self._cancel_slot = threading.BoundedSemaphore(1)

    @classmethod
    @contextmanager
    def for_source(cls, source):
        settings = source.settings
        client = object.__new__(cls)
        client._initialized = False
        client.__init__()
        client._pool = _ConnectionPool(min_size=0, max_size=1, options={
            'host': settings['host'], 'port': settings['port'], 'user': settings['username'],
            'password': source.secret, 'database': settings['schema'],
        })
        try:
            yield client
        finally:
            client._pool.close()

    @property
    def last_error(self):
        return getattr(self._thread_state, 'last_error', None)

    @last_error.setter
    def last_error(self, error):
        self._thread_state.last_error = error

    def execute_operations(self, operation, statements, max_rows, cancelled=None, validate_result=None):
        """Execute a database node atomically; never reuse a connection after failure."""
        from client.database_operations import execute_database_operations

        pool = self._pool
        conn = pool.acquire()
        succeeded = False
        try:
            result = execute_database_operations(conn, operation, statements, max_rows, cancelled, validate_result)
            succeeded = True
            return result
        except BaseException:
            pool._close_connection(conn)
            raise
        finally:
            if succeeded:
                pool.release(conn)

    def execute_query(self, sql, params=None, cancellation=None):
        """执行查询语句"""
        conn = None
        cancel_token = None
        self.last_error = None
        try:
            if cancellation:
                cancellation.check()
            conn = self._pool.acquire()
            if cancellation:
                cancel_token = cancellation.attach(lambda: self._cancel_query(conn.thread_id()))
                cancellation.check()
            with conn.cursor() as cursor:
                cursor.execute(sql, params)
                result = cursor.fetchall()
            return result
        except Exception as e:
            self.last_error = e
            logger.error("查询执行失败: %s", e)
            return None
        finally:
            if cancellation and cancel_token:
                cancellation.detach(cancel_token)
            if conn:
                self._pool.release(conn)

    def _cancel_query(self, thread_id):
        if not self._cancel_slot.acquire(timeout=5):
            raise RuntimeError('MySQL cancellation control connection is busy')
        try:
            connection = self._pool._create_connection()
            try:
                with connection.cursor() as cursor:
                    cursor.execute(f'KILL QUERY {int(thread_id)}')
            finally:
                connection.close()
        finally:
            self._cancel_slot.release()

    def execute_query_with_columns(self, sql, params=None, cancellation=None):
        """执行查询并返回结果列名，支持空结果集保留表头。"""
        conn = None
        cancel_token = None
        self.last_error = None
        try:
            if cancellation:
                cancellation.check()
            conn = self._pool.acquire()
            if cancellation:
                cancel_token = cancellation.attach(lambda: self._cancel_query(conn.thread_id()))
                cancellation.check()
            with conn.cursor(pymysql.cursors.Cursor) as cursor:
                cursor.execute(sql, params)
                result = cursor.fetchall()
                columns = unique_column_names(item[0] for item in (cursor.description or ()))
                result = [dict(zip(columns, row)) for row in result]
            return result, columns
        except Exception as e:
            self.last_error = e
            logger.error("查询执行失败: %s", e)
            return None, []
        finally:
            if cancellation and cancel_token:
                cancellation.detach(cancel_token)
            if conn:
                self._pool.release(conn)

    @contextmanager
    def stream_query(self, sql):
        """Yield ordered columns and unbuffered rows; discard failed connections."""
        conn = self._pool.acquire()
        succeeded = False
        try:
            with conn.cursor(pymysql.cursors.SSCursor) as cursor:
                cursor.execute(sql)
                columns = [item[0] for item in (cursor.description or ())]

                def rows():
                    while True:
                        batch = cursor.fetchmany(1000)
                        if not batch:
                            return
                        yield from batch

                yield columns, rows()
            succeeded = True
        finally:
            if succeeded:
                self._pool.release(conn)
            else:
                self._pool._close_connection(conn)

    def execute_update(self, sql, params=None):
        """执行更新语句（INSERT, UPDATE, DELETE）"""
        conn = None
        self.last_error = None
        try:
            conn = self._pool.acquire()
            with conn.cursor() as cursor:
                affected_rows = cursor.execute(sql, params)
            conn.commit()
            return affected_rows
        except Exception as e:
            self.last_error = e
            logger.error("更新执行失败: %s", e)
            if conn:
                try:
                    conn.rollback()
                except Exception:
                    pass
            return 0
        finally:
            if conn:
                self._pool.release(conn)

    def execute_insert(self, sql, params=None):
        """执行 INSERT 并返回自增主键。"""
        conn = None
        self.last_error = None
        try:
            conn = self._pool.acquire()
            with conn.cursor() as cursor:
                cursor.execute(sql, params)
                inserted_id = cursor.lastrowid
            conn.commit()
            return inserted_id
        except Exception as e:
            self.last_error = e
            logger.error("插入执行失败: %s", e)
            if conn:
                try:
                    conn.rollback()
                except Exception:
                    pass
            return 0
        finally:
            if conn:
                self._pool.release(conn)

    def execute_many(self, sql, params):
        """批量执行 INSERT / UPDATE / MERGE 类语句。"""
        conn = None
        self.last_error = None
        try:
            conn = self._pool.acquire()
            with conn.cursor() as cursor:
                affected_rows = cursor.executemany(sql, params)
            conn.commit()
            return affected_rows
        except Exception as e:
            self.last_error = e
            logger.error("批量更新执行失败: %s", e)
            if conn:
                try:
                    conn.rollback()
                except Exception:
                    pass
            return 0
        finally:
            if conn:
                self._pool.release(conn)

    def ensure_table_exists(self, table_schema):
        """根据提供的表结构创建表（如果不存在）"""
        conn = None
        self.last_error = None
        try:
            conn = self._pool.acquire()
            with conn.cursor() as cursor:
                cursor.execute(table_schema)
            conn.commit()
            return True
        except Exception as e:
            self.last_error = e
            logger.error("数据库表初始化失败: %s", e)
            return False
        finally:
            if conn:
                self._pool.release(conn)
