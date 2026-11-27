import csv
import io
import unittest
from contextlib import contextmanager
from unittest.mock import Mock, patch

from common_tools.service import CommonToolsError, CommonToolsService, WriteConfirmationRequired
from models.database_workbench.actions import (
    MysqlProcedureReplaceError,
    change_table,
    export_data,
    probe_export_data,
    replace_mysql_procedure,
)
from models.database_workbench.service import DatabaseWorkbenchError


class ExportClient:
    @contextmanager
    def stream_query(self, sql):
        self.sql = sql
        yield ['id', 'text', 'id'], iter([(1, '中文,引号"\n下一行', 2), (3, None, 4)])


class WorkbenchActionsTest(unittest.TestCase):
    def source(self):
        source = Mock()
        from models.database_workbench.service import DatabaseWorkbenchService
        source._database = DatabaseWorkbenchService._database
        source._quote_identifier = DatabaseWorkbenchService._quote_identifier
        source._table_exists.return_value = True
        return source

    def test_csv_exports_full_query_without_paging_and_preserves_duplicate_columns(self):
        source = self.source()
        client = ExportClient()
        source._client.return_value = client
        result = export_data(source, 'alice', 'mysql', sql='SELECT id, text, id FROM staff LIMIT 125')
        try:
            rows = list(csv.reader(io.StringIO(result['file'].read().decode('utf-8-sig'))))
            self.assertEqual(rows, [['id', 'text', 'id'], ['1', '中文,引号"\n下一行', '2'], ['3', '', '4']])
            self.assertIn('LIMIT 125', client.sql)
            self.assertEqual(result['rows'], 2)
            self.assertEqual(source._audit.call_args.args[5], True)
        finally:
            result['file'].close()

    def test_export_rejects_writes_multistatements_locks_and_into_before_query(self):
        for sql in ('DELETE FROM staff', 'SELECT 1; SELECT 2', 'SELECT * FROM staff FOR UPDATE',
                    "SELECT * FROM staff INTO OUTFILE '/tmp/a'", 'WITH x AS (SELECT 1) DELETE FROM staff'):
            source = self.source()
            with self.subTest(sql=sql), self.assertRaises((DatabaseWorkbenchError, ValueError)):
                export_data(source, 'alice', 'mysql', sql=sql)
            source._client.assert_not_called()

    def test_export_table_quotes_exact_name_and_caps_to_20000_rows(self):
        source = self.source()
        client = ExportClient()
        source._client.return_value = client
        result = export_data(source, 'alice', 'mysql', table='a`b')
        result['file'].close()
        self.assertEqual(client.sql, 'SELECT * FROM `a``b` LIMIT 20001')

    def test_export_view_quotes_exact_name_and_has_no_preview_limit(self):
        source = self.source()
        source._view_exists.return_value = True
        client = ExportClient()
        source._client.return_value = client
        result = export_data(source, 'alice', 'mysql', view='a`b')
        result['file'].close()
        self.assertEqual(client.sql, 'SELECT * FROM `a``b` LIMIT 20001')

    def test_table_and_view_exports_stop_at_20000_rows_and_report_truncation(self):
        for database, target in (('mysql', {'table': 'staff'}), ('oracle', {'view': 'staff_view'})):
            source = self.source()
            source._view_exists.return_value = True
            class LargeClient:
                @contextmanager
                def stream_query(self, sql):
                    self.sql = sql
                    yield ['id'], ((index,) for index in range(20_001))
            client = LargeClient()
            source._client.return_value = client
            result = export_data(source, 'alice', database, **target)
            try:
                self.assertEqual(result['rows'], 20_000)
                self.assertTrue(result['truncated'])
                self.assertEqual(len(result['file'].read().splitlines()), 20_001)
                self.assertIn('20001', client.sql)
            finally:
                result['file'].close()

    def test_export_probe_checks_only_the_first_20001_table_rows(self):
        source = self.source()
        class ProbeClient:
            @contextmanager
            def stream_query(self, sql):
                self.sql = sql
                yield ['COUNT(*)'], iter([(20_001,)])
        client = ProbeClient()
        source._client.return_value = client
        result = probe_export_data(source, 'alice', 'mysql', table='staff')
        self.assertEqual(result, {'rows': 20_001, 'truncated': True})
        self.assertIn('COUNT(*)', client.sql)
        self.assertIn('LIMIT 20001', client.sql)

    def test_drop_view_and_procedure_use_confirmed_safe_ddl(self):
        source = self.source()
        source._view_exists.return_value = True
        source.list_objects.return_value = {'routines': [
            {'name': 'refresh_staff', 'type': 'PROCEDURE'},
            {'name': 'format_staff', 'type': 'FUNCTION'},
        ]}
        tools = Mock()
        change_table(source, tools, 'alice', False, 'mysql', 'staff_view', 'drop', object_type='VIEW')
        change_table(source, tools, 'alice', False, 'mysql', 'refresh_staff', 'drop', object_type='PROCEDURE')
        change_table(source, tools, 'alice', False, 'oracle', 'format_staff', 'drop', object_type='FUNCTION')
        calls = [call.args for call in tools.execute_database.call_args_list]
        self.assertEqual(calls[0][3], 'DROP VIEW `staff_view`')
        self.assertEqual(calls[1][3], 'DROP PROCEDURE `refresh_staff`')
        self.assertEqual(calls[2][3], 'DROP FUNCTION "format_staff"')

    def test_common_tools_confirms_drop_for_views_and_routines(self):
        for database, sql in (
            ('mysql', 'DROP VIEW `staff_view`'),
            ('mysql', 'DROP PROCEDURE `refresh_staff`'),
            ('mysql', 'DROP FUNCTION `format_staff`'),
            ('oracle', 'DROP VIEW "staff_view"'),
            ('oracle', 'DROP PROCEDURE "refresh_staff"'),
            ('oracle', 'DROP FUNCTION "format_staff"'),
        ):
            with self.subTest(database=database, sql=sql):
                self.assertEqual(CommonToolsService.classify_sql(sql, database)[0], 'drop')

    def test_routine_drop_requires_a_listed_object_and_rejects_rename(self):
        source = self.source()
        source.list_objects.return_value = {'routines': []}
        tools = Mock()
        with self.assertRaises(DatabaseWorkbenchError):
            change_table(source, tools, 'alice', True, 'mysql', 'missing', 'drop', object_type='PROCEDURE')
        with self.assertRaises(DatabaseWorkbenchError):
            change_table(source, tools, 'alice', True, 'mysql', 'process', 'rename', 'new_process', object_type='PROCEDURE')
        tools.execute_database.assert_not_called()

    def test_rename_and_drop_reuse_existing_write_confirmation_and_safe_identifiers(self):
        source = self.source()
        tools = Mock()
        change_table(source, tools, 'alice', False, 'mysql', 'a`b', 'rename', 'new`name', False)
        self.assertEqual(tools.execute_database.call_args.args, ('alice', False, 'mysql', 'ALTER TABLE `a``b` RENAME TO `new``name`', False))
        change_table(source, tools, 'alice', False, 'oracle', 'staff', 'drop', None, True)
        self.assertEqual(tools.execute_database.call_args.args[3], 'DROP TABLE "staff"')

    def test_oracle_11g_table_rename_rejects_names_over_thirty_bytes(self):
        source = self.source()
        tools = Mock()

        with self.assertRaisesRegex(DatabaseWorkbenchError, '30 个字节'):
            change_table(source, tools, 'alice', False, 'oracle', 'STAFF', 'rename', 'A' * 31, True)

        tools.execute_database.assert_not_called()

    def test_oracle_11g_table_rename_rejects_names_over_thirty_bytes(self):
        source = self.source()
        tools = Mock()

        with self.assertRaisesRegex(DatabaseWorkbenchError, '30 个字节'):
            change_table(source, tools, 'alice', False, 'oracle', 'STAFF', 'rename', 'A' * 31, True)

        tools.execute_database.assert_not_called()

    def test_audit_table_and_invalid_actions_are_rejected(self):
        for table, action, new_name in [('jxai_common_sql_audit', 'drop', None), ('staff', 'rename', 'jxai_common_sql_audit'), ('staff', 'truncate', None)]:
            source = self.source()
            tools = Mock()
            with self.assertRaises(DatabaseWorkbenchError):
                change_table(source, tools, 'alice', True, 'mysql', table, action, new_name, True)
            tools.execute_database.assert_not_called()

    def test_mysql_procedure_replacement_drops_then_creates_from_same_request(self):
        source = self.source()
        original = 'CREATE DEFINER=`user`@`host` PROCEDURE refresh_staff() SELECT 1'
        edited = 'CREATE DEFINER=`user`@`host` PROCEDURE refresh_staff() SELECT 2'
        source.get_object.return_value = {'ddl': original}
        tools = Mock()
        tools.execute_database.side_effect = [{'success': True}, {'success': True, 'duration_ms': 3}]

        result = replace_mysql_procedure(source, tools, 'alice', False, 'mysql', 'refresh_staff', edited, True)

        self.assertEqual(result['duration_ms'], 3)
        calls = [call.args for call in tools.execute_database.call_args_list]
        self.assertEqual(calls[0], ('alice', False, 'mysql', 'DROP PROCEDURE `refresh_staff`', True))
        self.assertEqual(calls[1], ('alice', False, 'mysql', edited, True))
        source.get_object.assert_called_once_with('mysql', 'refresh_staff', 'PROCEDURE')

    def test_mysql_procedure_create_failure_automatically_restores_original(self):
        source = self.source()
        original = 'CREATE PROCEDURE refresh_staff() SELECT 1'
        source.get_object.return_value = {'ddl': original}
        tools = Mock()
        tools.execute_database.side_effect = [
            {'success': True}, CommonToolsError('invalid body'), {'success': True},
        ]

        with self.assertRaises(MysqlProcedureReplaceError) as raised:
            replace_mysql_procedure(
                source, tools, 'alice', False, 'mysql', 'refresh_staff',
                'CREATE PROCEDURE refresh_staff() BROKEN', True,
            )

        self.assertTrue(raised.exception.restored)
        self.assertEqual(raised.exception.recovery_ddl, original)
        self.assertIn('旧过程已自动恢复', str(raised.exception))
        self.assertEqual(tools.execute_database.call_args_list[2].args[3], original)

    def test_mysql_procedure_restore_failure_returns_recovery_script(self):
        source = self.source()
        original = 'CREATE PROCEDURE refresh_staff() SELECT 1'
        source.get_object.return_value = {'ddl': original}
        tools = Mock()
        tools.execute_database.side_effect = [
            {'success': True}, CommonToolsError('invalid body'), CommonToolsError('restore denied'),
        ]

        with self.assertRaises(MysqlProcedureReplaceError) as raised:
            replace_mysql_procedure(
                source, tools, 'alice', False, 'mysql', 'refresh_staff',
                'CREATE PROCEDURE refresh_staff() BROKEN', True,
            )

        self.assertFalse(raised.exception.restored)
        self.assertEqual(raised.exception.recovery_ddl, original)
        self.assertIn('自动恢复原过程也失败', str(raised.exception))

    def test_mysql_procedure_replacement_confirms_before_drop_and_validates_target(self):
        source = self.source()
        original = 'CREATE PROCEDURE refresh_staff() SELECT 1'
        source.get_object.return_value = {'ddl': original}
        tools = Mock()
        tools.execute_database.side_effect = WriteConfirmationRequired('drop procedure', 'DROP PROCEDURE `refresh_staff`')
        with self.assertRaises(WriteConfirmationRequired):
            replace_mysql_procedure(
                source, tools, 'alice', False, 'mysql', 'refresh_staff',
                'CREATE PROCEDURE refresh_staff() SELECT 2', False,
            )
        self.assertFalse(tools.execute_database.call_args.args[-1])

        tools.reset_mock()
        with self.assertRaises(DatabaseWorkbenchError):
            replace_mysql_procedure(
                source, tools, 'alice', False, 'mysql', 'refresh_staff',
                'CREATE PROCEDURE another_procedure() SELECT 2', True,
            )
        tools.execute_database.assert_not_called()




class ExportFailureTest(unittest.TestCase):
    def test_partial_query_failure_does_not_return_a_download_and_records_failure(self):
        source = WorkbenchActionsTest().source()
        @contextmanager
        def failing_query(sql):
            def rows():
                yield (1,)
                raise RuntimeError('query interrupted')
            yield ['id'], rows()
        source._client.return_value.stream_query = failing_query
        output = io.BytesIO()
        with patch('models.database_workbench.actions.tempfile.SpooledTemporaryFile', return_value=output), self.assertRaisesRegex(DatabaseWorkbenchError, 'query interrupted'):
            export_data(source, 'alice', 'mysql', sql='SELECT id FROM staff')
        self.assertTrue(output.closed)
        self.assertEqual(source._audit.call_args.args[4:6], (1, False))

    def test_export_keeps_headers_for_empty_query(self):
        source = WorkbenchActionsTest().source()
        @contextmanager
        def empty(sql):
            yield ['id', 'text'], iter([])
        source._client.return_value.stream_query = empty
        result = export_data(source, 'alice', 'mysql', sql='SELECT id,text FROM staff WHERE 1=0')
        try:
            self.assertEqual(result['file'].read().decode('utf-8-sig'), 'id,text\r\n')
            self.assertEqual(result['rows'], 0)
        finally:
            result['file'].close()

    def test_large_csv_rolls_to_disk_and_audit_failure_closes_output(self):
        source = WorkbenchActionsTest().source()
        @contextmanager
        def large(sql):
            yield ['text'], (('x' * 1024,) for _ in range(1500))
        source._client.return_value.stream_query = large
        result = export_data(source, 'alice', 'mysql', sql='SELECT text FROM staff')
        try:
            self.assertEqual(result['rows'], 1500)
            self.assertTrue(result['file']._rolled)
        finally:
            result['file'].close()
        source = WorkbenchActionsTest().source()
        source._audit.side_effect = DatabaseWorkbenchError('audit unavailable')
        output = io.BytesIO()
        with patch('models.database_workbench.actions.tempfile.SpooledTemporaryFile', return_value=output), self.assertRaisesRegex(DatabaseWorkbenchError, 'audit unavailable'):
            export_data(source, 'alice', 'mysql', sql='SELECT 1')
        self.assertTrue(output.closed)
        source._client.assert_not_called()


if __name__ == '__main__':
    unittest.main()
