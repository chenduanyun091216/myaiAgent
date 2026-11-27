import unittest
from unittest.mock import MagicMock, patch
from client.sql2api_client import query


class ClientTest(unittest.TestCase):
    def test_mysql_readonly_bound_limit_and_connection_return(self):
        connection = MagicMock()
        connection._read_timeout = 60
        cursor = connection.cursor.return_value.__enter__.return_value
        cursor.description = [('id', 8)]
        cursor.fetchmany.return_value = [{'id': number} for number in range(1001)]
        pool = MagicMock()
        pool.acquire.return_value = connection
        with patch('client.mysql_client.MySQLClient') as client:
            client.return_value._pool = pool
            result = query('mysql', 'SELECT %(s2a_0)s AS id', {'s2a_0': 42})
        self.assertEqual(result['row_count'], 1000)
        self.assertTrue(result['has_more'])
        self.assertEqual(cursor.execute.call_args_list[0].args, ('START TRANSACTION READ ONLY',))
        self.assertIn('LIMIT 1001', cursor.execute.call_args_list[1].args[0])
        self.assertEqual(cursor.execute.call_args_list[1].args[1], {'s2a_0': 42})
        self.assertEqual(connection._read_timeout, 60)
        self.assertEqual(connection.rollback.call_count, 2)
        pool.release.assert_called_once_with(connection)

    def test_mysql_failure_discards_connection(self):
        pool = MagicMock()
        pool.acquire.return_value.cursor.return_value.__enter__.return_value.execute.side_effect = TimeoutError()
        with patch('client.mysql_client.MySQLClient') as client:
            client.return_value._pool = pool
            with self.assertRaises(TimeoutError): query('mysql', 'SELECT 1', {})
        pool._close_connection.assert_called_once()
        pool.release.assert_not_called()

    def test_oracle_empty_rows_keep_columns_and_reset_timeout(self):
        connection = MagicMock()
        connection.call_timeout = 2000
        connection.rollback.side_effect = lambda: self.assertEqual(connection.call_timeout, 15000)
        cursor = connection.cursor.return_value.__enter__.return_value
        cursor.description = [('ID', 'NUMBER')]
        cursor.fetchmany.return_value = []
        pool = MagicMock()
        pool.acquire.return_value = connection
        with patch('client.oracle_client.OracleClient') as client:
            client.return_value._ensure_pool.return_value = pool
            result = query('oracle', 'SELECT :s2a_0 AS id FROM dual', {'s2a_0': 42})
        self.assertEqual(result['columns'][0]['name'], 'ID')
        self.assertEqual(result['rows'], [])
        self.assertEqual(connection.call_timeout, 2000)
        self.assertIn('ROWNUM <= 1001', cursor.execute.call_args_list[1].args[0])
        pool.release.assert_called_once_with(connection)

    def test_result_scalar_serialization(self):
        from datetime import datetime, time, timedelta
        from decimal import Decimal
        from client.sql2api_client import json_value
        self.assertEqual(json_value(Decimal('1.000000000000000001')), '1.000000000000000001')
        self.assertEqual(json_value(time(12, 30)), '12:30:00')
        self.assertEqual(json_value(timedelta(hours=26)), '1 day, 2:00:00')
        self.assertEqual(json_value(b'abc'), 'YWJj')
        self.assertEqual(json_value(float('inf')), 'inf')
