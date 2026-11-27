from array import array
import threading
import unittest
from unittest.mock import MagicMock, Mock

import pymysql

from client.mysql_client import MySQLClient


class ExportClientsTest(unittest.TestCase):
    def cursor(self):
        cursor = MagicMock()
        cursor.__enter__.return_value = cursor
        cursor.description = [('id',), ('text',)]
        cursor.fetchmany.side_effect = [[(1, 'first'), (2, 'second')], []]
        return cursor

    def test_mysql_uses_unbuffered_batches_and_releases_connection(self):
        client = object.__new__(MySQLClient)
        client._pool = Mock()
        cursor = self.cursor()
        client._pool.acquire.return_value.cursor.return_value = cursor
        with client.stream_query('SELECT id,text FROM staff') as (columns, rows):
            self.assertEqual(columns, ['id', 'text'])
            self.assertEqual(list(rows), [(1, 'first'), (2, 'second')])
        client._pool.acquire.return_value.cursor.assert_called_once_with(pymysql.cursors.SSCursor)
        cursor.fetchall.assert_not_called()
        client._pool.release.assert_called_once()
        client._pool._close_connection.assert_not_called()

    def test_mysql_failed_fetch_discards_connection(self):
        client = object.__new__(MySQLClient)
        client._pool = Mock()
        cursor = self.cursor()
        cursor.fetchmany.side_effect = RuntimeError('fetch failed')
        client._pool.acquire.return_value.cursor.return_value = cursor
        with self.assertRaisesRegex(RuntimeError, 'fetch failed'):
            with client.stream_query('SELECT 1') as (_, rows):
                list(rows)
        client._pool.release.assert_not_called()
        client._pool._close_connection.assert_called_once()







if __name__ == '__main__':
    unittest.main()
