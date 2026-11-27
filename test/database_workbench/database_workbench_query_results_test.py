import unittest
import threading
from contextlib import contextmanager
from unittest.mock import MagicMock, Mock

import pymysql

from client.mysql_client import MySQLClient
from client.query_columns import unique_column_names
from common_tools.service import CommonToolsService
from test.common_tools.common_tools_service_test import FakeClient, MetadataClient


class QueryResultsTest(unittest.TestCase):


    def test_mysql_duplicate_columns_keep_both_values(self):
        client = object.__new__(MySQLClient)
        client._pool = Mock()
        client._thread_state = threading.local()
        cursor = MagicMock()
        cursor.__enter__.return_value = cursor
        cursor.description = [('id',), ('id',), ('id_2',)]
        cursor.fetchall.return_value = [(1, 2, 3)]
        client._pool.acquire.return_value.cursor.return_value = cursor
        rows, columns = client.execute_query_with_columns('SELECT a.id,b.id,b.id_2 FROM a JOIN b ON a.id=b.id')
        self.assertEqual(columns, ['id', 'id_3', 'id_2'])
        self.assertEqual(rows, [{'id': 1, 'id_3': 2, 'id_2': 3}])
        client._pool.acquire.return_value.cursor.assert_called_once_with(pymysql.cursors.Cursor)

    def test_names_avoid_existing_suffixes_and_case_collisions(self):
        self.assertEqual(unique_column_names(['id', 'id', 'id_2', 'ID']), ['id', 'id_3', 'id_2', 'ID_4'])


    def test_requested_total_counts_full_query_and_preserves_limit_offset(self):
        class CountClient(MetadataClient):
            def execute_query(self, sql, *args):
                self.queries.append(sql)
                return [{'JXAI_DBW_TOTAL': 160}]
        mysql = CountClient([{'id': index} for index in range(51)], ['id'])
        service = CommonToolsService(mysql, FakeClient(), orm_client=mysql)
        result = service.execute_database('admin', True, 'mysql', 'SELECT id FROM users LIMIT 80 OFFSET 100', include_total=True)
        self.assertEqual(result['total_count'], 60)
        self.assertIn('COUNT(*)', mysql.queries[-1])
        self.assertNotIn('LIMIT', mysql.queries[-1])

    def test_first_page_uses_observed_total_when_no_more_rows(self):
        mysql = MetadataClient([{'id': 4}], ['id'])
        service = CommonToolsService(mysql, FakeClient(), orm_client=mysql)
        result = service.execute_database('admin', True, 'mysql', 'SELECT id FROM users LIMIT 50 OFFSET 3', include_total=True)
        self.assertFalse(result['has_more'])
        self.assertEqual(result['total_count'], 1)
        self.assertEqual(len(mysql.queries), 1)

    def test_batch_keeps_fifty_row_page_coordinates(self):
        for dialect in ('mysql',):
            with self.subTest(dialect=dialect):
                client = MetadataClient([{'id': index} for index in range(56, 307)], ['id'])
                service = CommonToolsService(client, client, orm_client=client)
                result = service.execute_database('admin', True, dialect, 'SELECT id FROM users ORDER BY id LIMIT 800 OFFSET 5',
                                                  page=2, page_count=5)
                self.assertTrue(result['has_more'])
                self.assertEqual(len(result['rows']), 250)
                self.assertEqual(result['rows'][0], {'id': 56})
                self.assertEqual(result['rows'][-1], {'id': 305})
                self.assertEqual(len(client.queries), 1)
                sql = client.queries[0]
                self.assertIn('LIMIT 251 OFFSET 55', sql)

    def test_batch_respects_original_limit_and_rejects_invalid_sizes(self):
        mysql = MetadataClient([{'id': index} for index in range(51, 71)], ['id'])
        service = CommonToolsService(mysql, FakeClient(), orm_client=mysql)
        result = service.execute_database('admin', True, 'mysql', 'SELECT id FROM users ORDER BY id LIMIT 70',
                                          page=2, page_count=5)
        self.assertEqual(len(result['rows']), 20)
        self.assertFalse(result['has_more'])
        self.assertIn('LIMIT 20 OFFSET 50', mysql.queries[-1])
        for page_count in (0, 41, True, 2.5, '5'):
            with self.subTest(page_count=page_count):
                with self.assertRaisesRegex(ValueError, '批量页数'):
                    service.execute_database('admin', True, 'mysql', 'SELECT id FROM users', page_count=page_count)

    def test_workbench_twenty_row_pages_and_batches_keep_the_same_offset(self):
        for dialect in ('mysql',):
            with self.subTest(dialect=dialect):
                first = MetadataClient([{'id': index} for index in range(1, 22)], ['id'])
                result = CommonToolsService(first, first, orm_client=first).execute_database(
                    'admin', True, dialect, 'SELECT id FROM users ORDER BY id', page_size=20)
                self.assertEqual(len(result['rows']), 20)
                self.assertEqual(result['page_size'], 20)
                self.assertTrue(result['has_more'])
                batch = MetadataClient([{'id': index} for index in range(21, 122)], ['id'])
                result = CommonToolsService(batch, batch, orm_client=batch).execute_database(
                    'admin', True, dialect, 'SELECT id FROM users ORDER BY id', page=2, page_count=5, page_size=20)
                self.assertEqual([row['id'] for row in result['rows']], list(range(21, 121)))
                self.assertTrue(result['has_more'])
                self.assertIn('LIMIT 101 OFFSET 20', batch.queries[0])

    def test_workbench_batch_cap_and_lookahead(self):
        for dialect, expected_sql in (('mysql', 'LIMIT 1981 OFFSET 20'),):
            with self.subTest(dialect=dialect):
                client = MetadataClient([{'id': index} for index in range(21, 2002)], ['id'])
                service = CommonToolsService(client, client, orm_client=client)
                sql = 'SELECT id FROM users ORDER BY id'
                first_batch = service.execute_database('admin', True, dialect, sql, page=2, page_count=99, page_size=20)
                self.assertEqual(len(first_batch['rows']), 1980)
                self.assertEqual(first_batch['rows'][-1]['id'], 2000)
                self.assertTrue(first_batch['has_more'])
                self.assertIn(expected_sql, client.queries[0])
                with self.assertRaisesRegex(ValueError, '每批最多 2000 行'):
                    service.execute_database('admin', True, dialect, sql, page_count=101, page_size=20)
                self.assertEqual(len(client.queries), 1)


if __name__ == '__main__':
    unittest.main()
