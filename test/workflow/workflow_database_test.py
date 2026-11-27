"""Database-node parameter, result and transaction contracts."""
import asyncio
import threading
import unittest
from unittest.mock import Mock, patch

from client.database_operations import execute_database_operations
from models.workflow.contracts import WorkflowExecutionError
from models.workflow.database import prepare_database, split_sql
from models.workflow.execution import WorkflowExecutionMixin
from models.workflow.nodes import WorkflowNodeMixin


class DatabaseNodeTest(unittest.TestCase):
    def test_sql_split_preserves_strings_comments_and_oracle_quotes(self):
        sql = "SELECT ';' AS value; -- separator ;\nSELECT q'[a;b]' FROM dual; /* ; */"
        self.assertEqual(len(split_sql(sql)), 2)
        prepared = prepare_database({'sql': "SELECT ';' AS value; SELECT %s AS value"}, [[], [2]], 5)
        self.assertEqual(prepared[2], [("SELECT ';' AS value LIMIT 5", ()), ('SELECT %s AS value LIMIT 5', (2,))])

    def test_legacy_query_and_oracle_parameter_contracts(self):
        self.assertEqual(prepare_database({'sql': 'SELECT 1'}, [], 10)[1], 'query')
        statements = prepare_database({'database': 'oracle', 'operation': 'update', 'sql': 'UPDATE t SET v=:v; SELECT v FROM t'}, [{'v': 2}, {}], 10)[2]
        self.assertEqual(statements[0][1], {'v': 2})
        self.assertEqual(statements[1][0], 'SELECT * FROM (SELECT v FROM t) WHERE ROWNUM <= 10')

    def test_oracle_11g_rejects_12c_pagination_but_ignores_string_literals(self):
        for sql in (
            'SELECT * FROM t ORDER BY id OFFSET 10 ROWS FETCH NEXT 5 ROWS ONLY',
            'SELECT * FROM t OFFSET :page ROWS',
            'SELECT * FROM t LIMIT 5',
        ):
            with self.subTest(sql=sql), self.assertRaisesRegex(WorkflowExecutionError, 'Oracle 11g'):
                prepare_database({'database': 'oracle', 'sql': sql}, [], 5)

        sql = prepare_database(
            {'database': 'oracle', 'sql': "SELECT 'FETCH NEXT' AS value FROM dual"}, [], 5
        )[2][0][0]
        self.assertIn('ROWNUM <= 5', sql)

    def test_mysql_57_rejects_newer_query_syntax_but_ignores_string_literals(self):
        for sql in (
            'SELECT ROW_NUMBER() OVER (ORDER BY id) FROM users',
            'SELECT * FROM JSON_TABLE(doc, "$") AS jt',
            'SELECT * FROM users JOIN LATERAL (SELECT 1 AS id) AS x',
            'SELECT id FROM first_table INTERSECT SELECT id FROM second_table',
            'SELECT id FROM first_table EXCEPT SELECT id FROM second_table',
            'SELECT id FROM users WHERE id IN (WITH recent AS (SELECT id FROM users) SELECT id FROM recent)',
        ):
            with self.subTest(sql=sql), self.assertRaisesRegex(WorkflowExecutionError, 'MySQL 5.7'):
                prepare_database({'database': 'mysql', 'sql': sql}, [], 5)

        sql = prepare_database(
            {'database': 'mysql', 'sql': "SELECT 'OVER( JSON_TABLE LATERAL INTERSECT EXCEPT' AS hint"}, [], 5
        )[2][0][0]
        self.assertTrue(sql.endswith('LIMIT 5'))

    def test_mysql_57_accepts_native_json_and_derived_joins(self):
        sql = "SELECT JSON_EXTRACT(CAST('{}' AS JSON), '$.id') FROM t JOIN (SELECT %s AS id) d ON d.id=t.id"
        self.assertEqual(prepare_database({'sql': sql}, [7], 5)[2], [(sql + ' LIMIT 5', (7,))])

    def test_unsafe_sql_and_misaligned_params_fail_before_execution(self):
        for cfg, params in [
            ({'sql': 'DELETE FROM t'}, []),
            ({'operation': 'update', 'sql': 'UPDATE t SET v=1; COMMIT'}, []),
            ({'operation': 'insert', 'sql': 'CREATE TABLE t(v INT)'}, []),
            ({'sql': 'SELECT 1; SELECT 2'}, [[1]]),
            ({'sql': 'SELECT {{ params.value }}'}, []),
            ({'sql': 'SELECT 1 /*! INTO OUTFILE \'x\' */'}, []),
            ({'operation': 'procedure', 'procedure': 'p;DELETE FROM t'}, []),
            ({'sql': 'SELECT 1 FOR UPDATE'}, []),
        ]:
            with self.subTest(cfg=cfg), self.assertRaises(WorkflowExecutionError):
                prepare_database(cfg, params, 5)

    def connection(self, cursors):
        conn = Mock()
        conn.cursor.side_effect = cursors
        for cursor in cursors:
            cursor.__enter__ = Mock(return_value=cursor)
            cursor.__exit__ = Mock(return_value=False)
        return conn

    def cursor(self, rows=None, count=0):
        cursor = Mock(description=[('value',)] if rows is not None else None, rowcount=count)
        cursor.fetchmany.return_value = rows or []
        cursor.nextset.return_value = None
        return cursor

    def test_mixed_operations_commit_once_and_keep_all_statement_results(self):
        cursors = [self.cursor(count=2), self.cursor(rows=[{'value': 3}])]
        conn = self.connection(cursors)
        result = execute_database_operations(conn, 'mysql', 'update', [('UPDATE t SET v=%s', (3,)), ('SELECT v FROM t', ())], 5)
        conn.begin.assert_called_once()
        conn.commit.assert_called_once()
        conn.rollback.assert_not_called()
        self.assertEqual(result['affected_rows'], 2)
        self.assertEqual(result['rows'], [{'value': 3}])
        self.assertEqual(len(result['results']), 2)
        self.assertEqual(result['value'], 2)

    def test_second_statement_failure_rolls_back_without_commit(self):
        cursors = [self.cursor(count=1), self.cursor()]
        cursors[1].execute.side_effect = RuntimeError('second SQL failed')
        conn = self.connection(cursors)
        with self.assertRaisesRegex(RuntimeError, 'second SQL failed'):
            execute_database_operations(conn, 'mysql', 'insert', [('INSERT INTO t VALUES (%s)', (1,)), ('INSERT INTO t VALUES (%s)', (2,))], 5)
        conn.rollback.assert_called_once()
        conn.commit.assert_not_called()

    def test_mysql_procedure_consumes_multiple_result_sets(self):
        cursor = self.cursor(rows=[])
        cursor.fetchmany.side_effect = [[{'value': 1}], [{'value': 2}]]
        cursor.nextset.side_effect = [True, False]
        conn = self.connection([cursor])
        result = execute_database_operations(conn, 'mysql', 'procedure', [('demo', [7])], 5)
        cursor.callproc.assert_called_once_with('demo', [7])
        self.assertEqual(result['result_sets'], [[{'value': 1}], [{'value': 2}]])
        conn.commit.assert_called_once()

    def test_mysql_call_statement_executes_sql_and_reads_result_set(self):
        cursor = self.cursor(rows=[{'message': 'hello'}])
        conn = self.connection([cursor])

        result = execute_database_operations(conn, 'mysql', 'call_sql', [('CALL test_hello()', ())], 5)

        cursor.execute.assert_called_once_with('CALL test_hello()', ())
        cursor.callproc.assert_not_called()
        self.assertEqual(result['rows'], [{'message': 'hello'}])
        conn.commit.assert_called_once()

    def test_oracle_procedure_named_inputs_and_implicit_results(self):
        cursor = self.cursor()
        implicit = self.cursor(rows=[(4,)])
        cursor.getimplicitresults.return_value = [implicit]
        conn = self.connection([cursor])
        result = execute_database_operations(conn, 'oracle', 'procedure', [('pkg.demo', {'id': 4})], 5)
        cursor.callproc.assert_called_once_with('pkg.demo', keyword_parameters={'id': 4})
        implicit.close.assert_called_once()
        self.assertEqual(result['rows'], [{'value': 4}])
        conn.commit.assert_called_once()

    def test_oracle_call_statement_reads_implicit_results(self):
        cursor = self.cursor()
        implicit = self.cursor(rows=[(4,)])
        cursor.getimplicitresults.return_value = [implicit]
        conn = self.connection([cursor])

        result = execute_database_operations(conn, 'oracle', 'call_sql', [('CALL demo()', ())], 5)

        cursor.execute.assert_called_once_with('BEGIN demo(); END;', ())
        implicit.close.assert_called_once()
        self.assertEqual(result['rows'], [{'value': 4}])

    def test_oracle_call_statement_wraps_arguments_for_plsql_execution(self):
        cursor = self.cursor()
        class DriverError:
            full_code = 'DPY-1004'
        no_results_error = Exception()
        no_results_error.args = (DriverError(),)
        cursor.getimplicitresults.side_effect = no_results_error
        conn = self.connection([cursor])

        result = execute_database_operations(conn, 'oracle', 'call_sql', [('CALL demo(:1)', (7,))], 5)

        cursor.execute.assert_called_once_with('BEGIN demo(:1); END;', (7,))
        self.assertEqual(result['rows'], [])
        conn.commit.assert_called_once()

    def test_oracle_query_reads_lobs_before_closing_cursor(self):
        cursor = self.cursor(rows=[(Mock(),)])
        lob = cursor.fetchmany.return_value[0][0]
        lob.read.return_value = 'CLOB text'
        conn = self.connection([cursor])

        result = execute_database_operations(conn, 'oracle', 'query', [('SELECT text FROM notes', ())], 5)

        self.assertEqual(result['rows'], [{'value': 'CLOB text'}])
        lob.read.assert_called_once_with()
        cursor.__exit__.assert_called_once()

    def test_invalid_declared_output_rolls_back_before_commit(self):
        conn = self.connection([self.cursor(count=1)])
        node = {'type': 'database', 'config': {'output_params': [{'name': 'count', 'type': 'Array', 'source': '{{ result.affected_rows }}'}]}}
        with self.assertRaises(Exception):
            execute_database_operations(conn, 'mysql', 'insert', [('INSERT INTO t VALUES (%s)', (1,))], 5,
                                        validate_result=lambda result: WorkflowExecutionMixin._map_node_outputs(node, result))
        conn.rollback.assert_called_once()
        conn.commit.assert_not_called()

    def test_zero_affected_rows_is_success(self):
        conn = self.connection([self.cursor(count=0)])
        result = execute_database_operations(conn, 'oracle', 'delete', [('DELETE FROM t WHERE id=:id', {'id': 9})], 5)
        self.assertEqual(result['affected_rows'], 0)
        conn.commit.assert_called_once()

    def test_cancellation_after_execution_prevents_commit(self):
        event = threading.Event()
        cursor = self.cursor(count=1)
        cursor.execute.side_effect = lambda *args: event.set()
        conn = self.connection([cursor])
        with self.assertRaisesRegex(RuntimeError, '取消或超时'):
            execute_database_operations(conn, 'mysql', 'insert', [('INSERT INTO t VALUES (%s)', (1,))], 5, event)
        conn.rollback.assert_called_once()
        conn.commit.assert_not_called()

    def test_node_uses_native_client_and_renders_bound_parameter_values(self):
        runner = WorkflowNodeMixin()
        with patch('models.workflow.nodes.MySQLClient') as factory:
            factory.return_value.execute_operations.return_value = {'affected_rows': 1}
            runner._run_database({'operation': 'insert', 'sql': 'INSERT INTO t VALUES (%s)', 'params': ['{{ params.id }}']}, {'params': {'id': 7}})
            args = factory.return_value.execute_operations.call_args.args
            self.assertEqual(args[1], [('INSERT INTO t VALUES (%s)', (7,))])


class DatabaseCancellationTest(unittest.IsolatedAsyncioTestCase):
    async def test_cancelled_worker_finishes_rollback_before_node_returns(self):
        started, release, rolled_back = threading.Event(), threading.Event(), threading.Event()
        class Runner(WorkflowExecutionMixin):
            def _run_database(self, cfg, context):
                started.set()
                release.wait(2)
                if context['database_cancelled'].is_set():
                    rolled_back.set()
                    raise RuntimeError('rolled back')
        runner = Runner()
        task = asyncio.create_task(runner._execute_node_body({'type': 'database', 'config': {}}, {}))
        await asyncio.to_thread(started.wait, 1)
        task.cancel()
        await asyncio.sleep(0)
        self.assertFalse(task.done())
        release.set()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertTrue(rolled_back.is_set())


if __name__ == '__main__':
    unittest.main()
