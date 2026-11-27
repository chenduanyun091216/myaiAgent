import threading
import unittest
from unittest.mock import MagicMock, Mock

import pymysql

from client.mysql_client import MySQLClient


class CancellationSpy:
    cancel_requested = False

    def __init__(self):
        self.handler = None

    def check(self):
        if self.cancel_requested:
            raise RuntimeError('cancelled')

    def attach(self, handler):
        self.handler = handler
        return handler

    def detach(self, token):
        if self.handler is token:
            self.handler = None


class QueryCancellationClientTest(unittest.TestCase):
    def test_mysql_query_cancellation_uses_a_separate_kill_query_connection(self):
        client = object.__new__(MySQLClient)
        client._thread_state = threading.local()
        client._cancel_slot = threading.BoundedSemaphore(1)
        client._pool = Mock()
        connection = MagicMock()
        connection.thread_id.return_value = 417
        cursor = MagicMock()
        cursor.__enter__.return_value = cursor
        cursor.description = [('value',)]
        cursor.fetchall.return_value = [(1,)]
        connection.cursor.return_value = cursor
        client._pool.acquire.return_value = connection
        cancellation = CancellationSpy()
        cursor.execute.side_effect = lambda *_args: cancellation.handler()
        kill_cursor = MagicMock()
        kill_connection = MagicMock()
        kill_connection.cursor.return_value.__enter__.return_value = kill_cursor

        client._pool._create_connection.return_value = kill_connection
        rows, columns = client.execute_query_with_columns('SELECT 1', cancellation=cancellation)

        self.assertEqual((rows, columns), ([{'value': 1}], ['value']))
        kill_cursor.execute.assert_called_once_with('KILL QUERY 417')
        client._pool._create_connection.assert_called_once()
        kill_connection.close.assert_called_once()
        self.assertIsNone(cancellation.handler, 'the handler is detached before the pooled connection is released')



if __name__ == '__main__':
    unittest.main()
