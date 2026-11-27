import unittest
from unittest.mock import Mock, patch

from common_tools.query_cancellation import SqlQueryCancelled
from common_tools.service import CommonToolsService


class QueryClient:
    def __init__(self):
        self.last_error = None
        self.cancellation = None
        self.updates = []

    def execute_query_with_columns(self, sql, cancellation=None):
        self.cancellation = cancellation
        self.last_error = None
        return [], []

    def execute_update(self, sql):
        self.last_error = None
        self.updates.append(sql)
        return 1


class SqlQueryExecutionCancellationTest(unittest.TestCase):
    def test_select_execution_receives_a_cancellation_context(self):
        client = QueryClient()
        service = CommonToolsService(client, QueryClient(), orm_client=client)
        service._audit = Mock()

        with patch('common_tools.query_cancellation.get_redis', side_effect=RuntimeError('Redis unavailable')):
            result = service.execute_database('alice', False, 'mysql', 'SELECT 1', query_id='a' * 32)

        self.assertTrue(result['success'])
        self.assertIsNotNone(client.cancellation)

    def test_write_execution_does_not_create_a_cancellation_context(self):
        client = QueryClient()
        service = CommonToolsService(client, QueryClient(), orm_client=client)
        service._audit = Mock()

        with patch('common_tools.service.SqlQueryCancellation') as cancellation:
            service.execute_database('alice', False, 'mysql', 'UPDATE t SET a=1', True, query_id='b' * 32)

        cancellation.assert_not_called()
        self.assertEqual(client.updates, ['UPDATE t SET a=1'])

    def test_other_read_statement_types_do_not_create_a_cancellation_context(self):
        client = QueryClient()
        service = CommonToolsService(client, QueryClient(), orm_client=client)
        service._audit = Mock()

        with patch('common_tools.service.SqlQueryCancellation') as cancellation:
            service.execute_database('alice', False, 'mysql', 'SHOW TABLES', query_id='d' * 32)

        cancellation.assert_not_called()

    def test_stop_during_select_is_reported_as_cancellation(self):
        client = QueryClient()
        service = CommonToolsService(client, QueryClient(), orm_client=client)
        service._audit = Mock()

        def cancel(sql, cancellation=None):
            cancellation.request_local_cancel()
            return [], []

        client.execute_query_with_columns = cancel
        with patch('common_tools.query_cancellation.get_redis', side_effect=RuntimeError('Redis unavailable')):
            with self.assertRaisesRegex(SqlQueryCancelled, 'SQL 已停止'):
                service.execute_database('alice', False, 'mysql', 'SELECT 1', query_id='c' * 32)


if __name__ == '__main__':
    unittest.main()
