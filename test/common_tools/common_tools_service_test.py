import os
import threading
import time
import unittest
from concurrent.futures import ThreadPoolExecutor
from test.storage.statements import record_statement
from unittest.mock import patch

from starlette.responses import JSONResponse

from common_tools.service import CommonToolsError, CommonToolsService, WriteConfirmationRequired


class FakeClient:
    def __init__(self, rows=None):
        self.rows = rows or []
        self.last_error = None
        self.updates = []
        self.queries = []

    def execute_query(self, sql, *_args):
        self.last_error = None
        self.queries.append(sql)
        return self.rows

    def execute_update(self, sql, params=None):
        self.last_error = None
        self.updates.append(record_statement(sql, params))
        return 1

    def execute_insert(self, *_args):
        self.last_error = None
        return 1

    def ensure_table_exists(self, *_args):
        return True


class MetadataClient(FakeClient):
    def __init__(self, rows=None, columns=None):
        super().__init__(rows)
        self.columns = columns or []

    def execute_query_with_columns(self, sql, *_args):
        self.last_error = None
        self.queries.append(sql)
        return self.rows, self.columns


class ProcedureClient(FakeClient):
    def __init__(self):
        super().__init__()
        self.operations = []

    def execute_operations(self, operation, statements, max_rows, **_kwargs):
        self.operations.append((operation, statements, max_rows))
        return {"rows": [{"message": "Hello from MySQL"}], "affected_rows": 0}


class CommonToolsServiceTest(unittest.TestCase):
    def test_mysql_query_results_with_binary_buffers_and_non_finite_floats_are_json_safe(self):
        mysql = MetadataClient([{
            'blob': b'\x02\xfd',
            'raw': bytearray(b'\x00\xff'),
            'view': memoryview(b'\x01\xfe'),
            'nan': float('nan'),
            'infinity': float('inf'),
            'negative_infinity': float('-inf'),
        }], ['blob', 'raw', 'view', 'nan', 'infinity', 'negative_infinity'])
        service = CommonToolsService(mysql, FakeClient(), orm_client=mysql)

        result = service.execute_database('admin', True, 'mysql', 'SELECT raw, view, nan, infinity FROM samples')

        self.assertEqual(result['rows'], [{
            'blob': 'Av0=',
            'raw': 'AP8=',
            'view': 'Af4=',
            'nan': 'nan',
            'infinity': 'inf',
            'negative_infinity': '-inf',
        }])
        JSONResponse(content=result)

    def test_sql_formatter_uses_selected_dialect_and_supports_multiple_statements(self):
        result = CommonToolsService.format_sql(
            'mysql',
            "-- report\nselect a.id,count(1) total from org_info a where a.name='A' group by a.id; select count(1) from org_info;",
        )
        self.assertTrue(result['success'])
        self.assertIn('SELECT\n', result['sql'])
        self.assertIn('GROUP BY\n', result['sql'])
        self.assertIn(';\n\nSELECT\n', result['sql'])
        self.assertIn('/* report */', result['sql'])
        self.assertTrue(result['sql'].endswith(';'))

    def test_sql_formatter_rejects_invalid_sql(self):
        with self.assertRaisesRegex(CommonToolsError, 'SQL 格式化失败'):
            CommonToolsService.format_sql('oracle', 'SELECT * FROM')

    def test_sql_formatter_accepts_sql_longer_than_twenty_thousand_characters(self):
        sql = 'SELECT 1 /*' + ('x' * 20001) + '*/'
        self.assertTrue(CommonToolsService.format_sql('mysql', sql)['success'])

    def test_sql_policy_accepts_sql_longer_than_twenty_thousand_characters(self):
        sql = 'SELECT 1 /*' + ('x' * 20001) + '*/'
        self.assertEqual(CommonToolsService.classify_sql(sql), ('select', 'SELECT 1'))

    def test_sql_policy_distinguishes_read_write_and_blocks_ddl(self):
        self.assertEqual(CommonToolsService.classify_sql('SELECT 1;'), ('select', 'SELECT 1'))
        self.assertEqual(CommonToolsService.classify_sql("UPDATE users SET name = 'x'"), ('update', "UPDATE users SET name = 'x'"))
        with self.assertRaises(CommonToolsError):
            CommonToolsService.classify_sql('SELECT 1; DELETE FROM users')
        self.assertEqual(CommonToolsService.classify_sql('DROP TABLE users')[0], 'drop')
        for sql in (
            'SELECT secret INTO OUTFILE \'/tmp/out\' FROM users',
            'SELECT secret INTO DUMPFILE \'/tmp/out\' FROM users',
        ):
            with self.subTest(sql=sql):
                with self.assertRaises(CommonToolsError):
                    CommonToolsService.classify_sql(sql)

    def test_call_requires_confirmation_and_returns_procedure_rows(self):
        mysql = ProcedureClient()
        service = CommonToolsService(mysql, FakeClient(), orm_client=FakeClient())
        sql = "CALL test_hello();"

        with self.assertRaises(WriteConfirmationRequired) as raised:
            service.execute_database("alice", False, "mysql", sql)

        self.assertEqual(raised.exception.statement_type, "call")
        self.assertEqual(mysql.operations, [])
        result = service.execute_database("alice", False, "mysql", sql, confirm_write=True)

        self.assertEqual(result["statement_type"], "call")
        self.assertEqual(result["rows"], [{"message": "Hello from MySQL"}])
        self.assertEqual(mysql.operations, [("call_sql", [("CALL test_hello()", ())], 50)])

    def test_call_rejects_multiple_statements(self):
        with self.assertRaises(CommonToolsError):
            CommonToolsService.classify_sql("CALL test_hello(); SELECT 1", "mysql")

    def test_create_mysql_procedure_accepts_parameter_modes_and_final_delimiter(self):
        sql = "CREATE PROCEDURE demo(IN P_ID INT) BEGIN UPDATE sample SET value = value + 1 WHERE id = P_ID; END;"

        statement_type, normalized = CommonToolsService.classify_sql(sql, "mysql")

        self.assertEqual(statement_type, "create procedure")
        self.assertEqual(normalized, sql)
        with self.assertRaises(CommonToolsError):
            CommonToolsService.classify_sql(sql + " SELECT 1", "mysql")
        with self.assertRaises(CommonToolsError):
            CommonToolsService.classify_sql(
                "CREATE PROCEDURE demo() BEGIN SELECT 1; END; DROP TABLE sample; END",
                "mysql",
            )

    def test_oracle_alter_table_modify_parenthesized_columns_is_supported(self):
        self.assertEqual(
            CommonToolsService.classify_sql("ALTER TABLE DBW_QA_1018_T MODIFY (NAME VARCHAR2(120))", "oracle"),
            ("alter", "ALTER TABLE DBW_QA_1018_T MODIFY (NAME VARCHAR2(120))"),
        )
        for sql in (
            "ALTER TABLE DBW_QA_1018_T MODIFY (NAME VARCHAR2(120)); DROP TABLE other",
            "ALTER TABLE DBW_QA_1018_T MODIFY (NAME VARCHAR2(120)) DROP TABLE other",
        ):
            with self.subTest(sql=sql), self.assertRaises(CommonToolsError):
                CommonToolsService.classify_sql(sql, "oracle")

    def test_oracle_modify_cannot_target_sql_audit_table(self):
        from common_tools.entities import SqlAudit

        oracle = FakeClient()
        service = CommonToolsService(FakeClient(), oracle, orm_client=FakeClient())
        with patch.object(service, "_audit", return_value=1):
            with self.assertRaisesRegex(CommonToolsError, "执行日志表不允许"):
                service.execute_database(
                    "admin", True, "oracle",
                    f"ALTER TABLE {SqlAudit.__tablename__} MODIFY (ID NUMBER(10))",
                    confirm_write=True,
                )
        self.assertEqual(oracle.updates, [])

    def test_sql_policy_does_not_treat_unsafe_keywords_in_literals_as_sql(self):
        queries = (
            ("SELECT 'FOR UPDATE' AS hint", 'mysql'),
            ("SELECT 'LOCK IN SHARE MODE' AS hint", 'mysql'),
            ("SELECT 'INTO OUTFILE' AS hint", 'mysql'),
            ('SELECT `FOR UPDATE` AS label', 'mysql'),
            ('SELECT `LOCK IN SHARE MODE` AS label', 'mysql'),
            ('SELECT `INTO OUTFILE` AS label', 'mysql'),
            ("SELECT q'[FOR UPDATE]' AS hint FROM dual", 'oracle'),
            ("SELECT q'[LOCK IN SHARE MODE]' AS hint FROM dual", 'oracle'),
            ("SELECT q'[INTO OUTFILE]' AS hint FROM dual", 'oracle'),
        )
        for sql, database_name in queries:
            with self.subTest(sql=sql, database_name=database_name):
                self.assertEqual(CommonToolsService.classify_sql(sql, database_name), ('select', sql))
        self.assertEqual(
            CommonToolsService.classify_sql('SELECT 1 /* comment */ -- trailing comment; DELETE FROM users\n', 'mysql'),
            ('select', 'SELECT 1'),
        )

    def test_mysql_backtick_identifiers_with_unsafe_words_execute_as_reads(self):
        for sql in (
            'SELECT `FOR UPDATE` AS label',
            'SELECT `LOCK IN SHARE MODE` AS label',
            'SELECT `INTO OUTFILE` AS label',
        ):
            with self.subTest(sql=sql):
                mysql = MetadataClient([{'label': sql}], ['label'])
                service = CommonToolsService(mysql, FakeClient(), orm_client=FakeClient())

                result = service.execute_database('admin', True, 'mysql', sql)

                self.assertEqual(result['rows'], [{'label': sql}])
                self.assertEqual(len(mysql.queries), 1)
                self.assertEqual(mysql.updates, [])

    def test_sql_policy_still_blocks_actual_file_output_and_select_locks(self):
        for sql, database_name in (
            ("SELECT id INTO OUTFILE 'staff.csv' FROM users", 'mysql'),
            ("SELECT id FROM users INTO DUMPFILE 'staff.csv'", 'mysql'),
            ('SELECT id FROM users FOR UPDATE', 'mysql'),
            ('SELECT id FROM users LOCK IN SHARE MODE', 'mysql'),
            ('SELECT id FROM users FOR UPDATE', 'oracle'),
        ):
            with self.subTest(sql=sql, database_name=database_name):
                with self.assertRaisesRegex(CommonToolsError, '查询不能写入文件或锁定数据库行'):
                    CommonToolsService.classify_sql(sql, database_name)

    def test_mysql_57_rejects_mysql_8_read_syntax_without_literal_false_positives(self):
        queries = (
            'WITH recent AS (SELECT id FROM users) SELECT id FROM recent',
            'SELECT ROW_NUMBER() OVER (ORDER BY id) AS row_num FROM users',
            'SELECT * FROM JSON_TABLE(doc, "$") AS jt',
            'SELECT * FROM users JOIN LATERAL (SELECT 1 AS id) AS x',
            'SELECT id FROM first_table INTERSECT SELECT id FROM second_table',
            'SELECT id FROM first_table EXCEPT SELECT id FROM second_table',
        )
        for sql in queries:
            with self.subTest(sql=sql), self.assertRaisesRegex(CommonToolsError, 'MySQL 5.7'):
                CommonToolsService.classify_sql(sql, 'mysql')

        sql = "SELECT 'WITH OVER JSON_TABLE LATERAL INTERSECT EXCEPT' AS hint"
        self.assertEqual(CommonToolsService.classify_sql(sql, 'mysql'), ('select', sql))

    def test_sql_policy_preserves_comment_and_statement_markers_inside_literals(self):
        queries = (
            "SELECT 'semi;colon' AS value",
            "SELECT '/* keep */' AS value",
            "SELECT 'left--right' AS value",
            "SELECT 'left#right' AS value",
        )
        for sql in queries:
            with self.subTest(sql=sql):
                self.assertEqual(CommonToolsService.classify_sql(sql, 'mysql'), ('select', sql))

    def test_read_cte_is_rejected_for_mysql_57_but_supported_for_oracle_11g(self):
        sql = "WITH action_value AS (SELECT 'delete' AS action) SELECT action FROM action_value"
        with self.assertRaisesRegex(CommonToolsError, 'MySQL 5.7'):
            CommonToolsService.classify_sql(sql, 'mysql')

        oracle_sql = "WITH action_value AS (SELECT 'delete' AS action FROM dual) SELECT action FROM action_value"
        oracle = MetadataClient([{'action': 'delete'}], ['action'])
        oracle_service = CommonToolsService(FakeClient(), oracle, orm_client=FakeClient())
        self.assertEqual(CommonToolsService.classify_sql(oracle_sql, 'oracle'), ('with', oracle_sql))
        oracle_result = oracle_service.execute_database('admin', True, 'oracle', oracle_sql)
        self.assertEqual(oracle_result['rows'], [{'action': 'delete'}])
        self.assertEqual(oracle.updates, [])

    def test_write_cte_is_rejected_as_non_read_only(self):
        sql = "WITH source AS (SELECT 1 AS id) UPDATE users SET name = 'x' WHERE id IN (SELECT id FROM source)"
        with self.assertRaisesRegex(CommonToolsError, 'WITH 语句只能用于只读查询'):
            CommonToolsService.classify_sql(sql, 'mysql')

    def test_sql_policy_allows_one_table_view_or_procedure_creation_statement(self):
        self.assertEqual(
            CommonToolsService.classify_sql('CREATE TABLE staff (id INT PRIMARY KEY);', 'mysql'),
            ('create table', 'CREATE TABLE staff (id INT PRIMARY KEY)'),
        )
        self.assertEqual(
            CommonToolsService.classify_sql("CREATE TABLE staff AS SELECT 'OR REPLACE' AS hint", 'mysql'),
            ('create table', "CREATE TABLE staff AS SELECT 'OR REPLACE' AS hint"),
        )
        self.assertEqual(
            CommonToolsService.classify_sql('CREATE OR REPLACE VIEW staff_view AS SELECT 1 id;', 'oracle'),
            ('create view', 'CREATE OR REPLACE VIEW staff_view AS SELECT 1 id'),
        )
        mysql_procedure = 'CREATE PROCEDURE refresh_staff() BEGIN SELECT 1; END;'
        self.assertEqual(CommonToolsService.classify_sql(mysql_procedure, 'mysql'), ('create procedure', mysql_procedure))
        oracle_procedure = 'CREATE OR REPLACE PROCEDURE refresh_staff AS BEGIN NULL; END;'
        self.assertEqual(CommonToolsService.classify_sql(oracle_procedure, 'oracle'), ('create procedure', oracle_procedure))
        for sql in ('CREATE TRIGGER staff_trigger BEFORE INSERT ON staff FOR EACH ROW SET @x = 1', 'CREATE FUNCTION staff_count() RETURNS INT RETURN 1'):
            with self.assertRaisesRegex(CommonToolsError, '仅允许通过 SQL 创建表、视图或存储过程'):
                CommonToolsService.classify_sql(sql, 'mysql')
        with self.assertRaises(CommonToolsError):
            CommonToolsService.classify_sql('CREATE TABLE staff (id INT); CREATE TABLE other (id INT)', 'mysql')
        with self.assertRaisesRegex(CommonToolsError, 'CREATE TABLE 不支持 OR REPLACE'):
            CommonToolsService.classify_sql('CREATE OR REPLACE TABLE staff (id INT)', 'mysql')

    def test_create_table_as_select_reports_invalid_select_and_confirms_valid_write(self):
        sql = (
            "CREATE TABLE staff_copy AS\n"
            "SELECT t.city AS city_name,\n"
            "       t.county AS county_name\n"
            "       t.dept AS org_name\n"
            "FROM `staff_source` t"
        )
        mysql = FakeClient()
        service = CommonToolsService(mysql, FakeClient(), file_storage_service=object(), orm_client=FakeClient())
        with self.assertRaisesRegex(CommonToolsError, 'SQL 解析失败.*第 4 行.*SELECT.*逗号'):
            service.execute_database('alice', False, 'mysql', sql)
        valid_sql = sql.replace('county_name\n', 'county_name,\n')
        with self.assertRaises(WriteConfirmationRequired) as confirmation:
            service.execute_database('alice', False, 'mysql', valid_sql)
        self.assertEqual(confirmation.exception.statement_type, 'create table')
        self.assertEqual(mysql.updates, [])
        result = service.execute_database('alice', False, 'mysql', valid_sql, confirm_write=True)
        self.assertTrue(result['success'])
        self.assertEqual(result['statement_type'], 'create table')
        self.assertEqual(mysql.updates[0][0], valid_sql)

    def test_sql_diagnostics_distinguish_parse_failures_from_operation_restrictions(self):
        cases = (
            ('mysql', 'CREATE TABLE staff (id INT) bogus', '无法解析 CREATE TABLE'),
            ('mysql', 'CREATE TABEL staff (id INT)', '无法解析 CREATE 语句'),
            ('mysql', 'CREATE VIEW staff_view AS\nSELECT a AS name b AS dept FROM staff', 'SQL 解析失败.*第 2 行.*SELECT.*逗号'),
            ('oracle', 'CREATE OR REPLACE VIEW staff_view AS\nSELECT a AS name b AS dept FROM staff', 'SQL 解析失败.*第 2 行.*SELECT.*逗号'),
            ('oracle', 'CREATE TABLE staff NOLOGGING AS SELECT * FROM source_staff', '无法解析 CREATE TABLE'),
            ('mysql', 'ALTER TABLE staff RENAME COLUM old TO new', '无法解析 ALTER TABLE'),
            ('mysql', 'TRUNCATE TABLE staff bogus', '无法解析 TRUNCATE TABLE'),
            ('mysql', 'DROP TABLE staff bogus', 'DDL 解析失败.*第 1 行.*列'),
            ('mysql', 'SELECT a AS name b AS dept FROM staff FOR UPDATE', 'SQL 解析失败.*第 1 行.*列'),
            ('mysql', 'SELECT a AS name b AS dept INTO OUTFILE \'staff.csv\' FROM staff', 'SQL 解析失败.*第 1 行.*列'),
            ('mysql', 'ALTER DATABASE staff CHARACTER SET utf8mb4', '只允许修改或删除表、视图、存储过程或函数'),
            ('oracle', 'ALTER SESSION SET CURRENT_SCHEMA = staff', '只允许修改或删除表、视图、存储过程或函数'),
        )
        for database, sql, message in cases:
            with self.subTest(sql=sql, database=database):
                with self.assertRaisesRegex(CommonToolsError, message) as error:
                    CommonToolsService.classify_sql(sql, database)
                self.assertNotIn('\x1b', str(error.exception))

    def test_create_statement_trailing_comment_does_not_count_as_a_second_statement(self):
        sql = 'CREATE TABLE staff_copy AS SELECT id FROM staff'
        for database in ('mysql', 'oracle'):
            for comment in ('-- note', '/* note */'):
                with self.subTest(comment=comment, database=database):
                    self.assertEqual(
                        CommonToolsService.classify_sql(f'{sql}; {comment}', database),
                        ('create table', sql),
                    )
            for extra in ('-- note\n SELECT 1', '/* note */;', '/*! SELECT 1 */'):
                with self.subTest(extra=extra, database=database):
                    with self.assertRaisesRegex(CommonToolsError, '只允许执行一条 CREATE SQL'):
                        CommonToolsService.classify_sql(f'{sql}; {extra}', database)

    def test_create_ddl_requires_user_confirmation_then_executes_and_audits(self):
        mysql = FakeClient()
        service = CommonToolsService(mysql, FakeClient(), orm_client=FakeClient())
        sql = 'CREATE PROCEDURE refresh_staff() BEGIN SELECT 1; END;'
        with self.assertRaises(WriteConfirmationRequired):
            service.execute_database('alice', False, 'mysql', sql)
        with self.assertRaises(WriteConfirmationRequired):
            service.execute_database('admin', True, 'mysql', sql)
        self.assertEqual(mysql.updates, [])
        result = service.execute_database('alice', False, 'mysql', sql, confirm_write=True)
        self.assertTrue(result['success'])
        self.assertEqual(result['statement_type'], 'create procedure')
        self.assertEqual(mysql.updates[0][0], sql)

    def test_aes_gcm_and_cbc_round_trip(self):
        service = CommonToolsService(FakeClient(), FakeClient(), orm_client=FakeClient())
        for mode in ('gcm', 'cbc'):
            encrypted = service.aes('encrypt', mode, '1234567890123456', '你好')
            decrypted = service.aes('decrypt', mode, '1234567890123456', encrypted['output'])
            self.assertEqual(decrypted['output'], '你好')

    def test_aes_ecb_matches_cryptojs_compatibility_vector(self):
        service = CommonToolsService(FakeClient(), FakeClient(), orm_client=FakeClient())
        encrypted = service.aes('encrypt', 'ecb', 'c5ce58b33c3a018d', '[]')
        self.assertEqual(encrypted['output'], 'nmUY4pzp6pR9G31PUs6wfA==')
        decrypted = service.aes('decrypt', 'ecb', 'c5ce58b33c3a018d', encrypted['output'])
        self.assertEqual(decrypted['output'], '[]')

    def test_database_writes_require_confirmation_for_all_users(self):
        mysql = FakeClient([{'id': 1, 'name': 'one'}])
        service = CommonToolsService(mysql, FakeClient(), orm_client=mysql)
        with self.assertRaises(WriteConfirmationRequired):
            service.execute_database('alice', False, 'mysql', "UPDATE users SET name = 'x'")
        with self.assertRaises(WriteConfirmationRequired):
            service.execute_database('admin', True, 'mysql', "UPDATE users SET name = 'x'")
        result = service.execute_database('alice', False, 'mysql', "UPDATE users SET name = 'x'", True)
        self.assertTrue(result['success'])
        self.assertEqual(result['affected_rows'], 1)
        self.assertTrue(any('jxai_common_sql_audit' in sql for sql, _ in mysql.updates))

    def test_database_read_preserves_columns_for_empty_result(self):
        mysql = MetadataClient(columns=['id', 'name'])
        service = CommonToolsService(mysql, FakeClient(), orm_client=mysql)
        result = service.execute_database('admin', True, 'mysql', 'SELECT id, name FROM users WHERE 1 = 0')
        self.assertEqual(result['rows'], [])
        self.assertEqual(result['columns'], ['id', 'name'])

    def test_database_read_limits_unbounded_select_to_first_page(self):
        rows = [{'id': index} for index in range(501)]
        mysql = MetadataClient(rows[:51], ['id'])
        service = CommonToolsService(mysql, FakeClient(), orm_client=mysql)
        result = service.execute_database('admin', True, 'mysql', 'SELECT id FROM users')
        self.assertEqual(len(result['rows']), 50)
        self.assertTrue(result['has_more'])
        self.assertEqual(mysql.queries, ['SELECT id FROM users LIMIT 51'])
        service.execute_database('admin', True, 'mysql', 'SELECT id FROM users', page=2)
        self.assertEqual(mysql.queries[-1], 'SELECT id FROM users LIMIT 51 OFFSET 50')
        self.assertNotIn('truncated', result)

    def test_database_read_exact_page_size_has_no_next_page(self):
        mysql = MetadataClient([{'id': index} for index in range(50)], ['id'])
        service = CommonToolsService(mysql, FakeClient(), orm_client=mysql)
        result = service.execute_database('admin', True, 'mysql', 'SELECT id FROM users')
        self.assertEqual(len(result['rows']), 50)
        self.assertFalse(result['has_more'])
        self.assertEqual(mysql.queries, ['SELECT id FROM users LIMIT 51'])

    def test_database_read_preserves_explicit_limits_and_adds_oracle_limit(self):
        mysql = MetadataClient([{'id': 1}], ['id'])
        service = CommonToolsService(mysql, FakeClient(), orm_client=mysql)
        service.execute_database('admin', True, 'mysql', 'SELECT id FROM users LIMIT 10')
        self.assertEqual(mysql.queries, ['SELECT id FROM users LIMIT 10'])
        service.execute_database('admin', True, 'mysql', 'SELECT id FROM users FETCH FIRST 10 ROWS ONLY')
        self.assertEqual(mysql.queries[-1], 'SELECT id FROM users LIMIT 10')

        oracle = MetadataClient([{'id': 1}], ['id'])
        service = CommonToolsService(FakeClient(), oracle, orm_client=oracle)
        service.execute_database('admin', True, 'oracle', 'SELECT id FROM users')
        self.assertEqual(oracle.queries, ['SELECT * FROM (SELECT id FROM users) WHERE ROWNUM <= 51'])
        service.execute_database('admin', True, 'oracle', 'SELECT id FROM users', page=2)
        self.assertEqual(oracle.queries[-1], 'SELECT * FROM (SELECT JXAI_DBW_Q.*, ROWNUM AS JXAI_DBW_RN FROM (SELECT id FROM users) JXAI_DBW_Q WHERE ROWNUM <= 101) WHERE JXAI_DBW_RN > 50')

    def test_database_read_preserves_oracle_rownum_limit(self):
        oracle = MetadataClient([{'id': 1}], ['id'])
        service = CommonToolsService(FakeClient(), oracle, orm_client=oracle)
        sql = 'SELECT id FROM users WHERE ROWNUM <= 10'
        service.execute_database('admin', True, 'oracle', sql)
        self.assertEqual(oracle.queries, ['SELECT * FROM (SELECT id FROM users WHERE ROWNUM <= 10) WHERE ROWNUM <= 10'])

    def test_mysql_56_does_not_silently_accept_ignored_check_constraint(self):
        statements = (
            'CREATE TABLE users (age INT, CHECK (age >= 0))',
            'ALTER TABLE users ADD CONSTRAINT ck_age CHECK (age >= 0)',
        )
        for sql in statements:
            mysql = MetadataClient([{'server_version': '5.6.51-log'}])
            service = CommonToolsService(mysql, FakeClient(), orm_client=mysql)

            with self.subTest(sql=sql), self.assertRaisesRegex(CommonToolsError, '至少需要 MySQL 8.0.16'):
                service.execute_database('admin', True, 'mysql', sql, True)

            self.assertEqual(mysql.queries, ['SELECT VERSION() AS server_version'])
            self.assertEqual(mysql.updates, [])

    def test_oracle_11g_pagination_removes_internal_row_number_column(self):
        oracle = MetadataClient([(51, 51)], ['ID', 'JXAI_DBW_RN'])
        service = CommonToolsService(FakeClient(), oracle, orm_client=oracle)

        result = service.execute_database('admin', True, 'oracle', 'SELECT id FROM users', page=2)

        self.assertEqual(result['columns'], ['ID'])
        self.assertEqual(result['rows'], [[51]])

    def test_python_runs_in_the_local_interpreter_and_returns_json(self):
        service = CommonToolsService(FakeClient(), FakeClient(), orm_client=FakeClient())
        result = service.run_python('import numpy as np\noutput = float(np.mean(input_data["values"]))', {'values': [1, 2, 3]})
        self.assertEqual(result['output'], 2)

    def test_python_rejects_file_network_and_system_operations(self):
        service = CommonToolsService(FakeClient(), FakeClient(), orm_client=FakeClient())
        with self.assertRaisesRegex(CommonToolsError, '不允许直接文件访问'):
            service.run_python('open("/etc/passwd")', {})

        for code in (
            'from pathlib import Path\noutput = Path("/etc/passwd").read_text()',
            'from pathlib import Path\nPath("/tmp/jxai-python-denied.txt").write_text("x")',
            'import os\nos.remove("/tmp/jxai-python-denied.txt")',
            'import socket\nsocket.create_connection(("example.com", 443))',
            'import subprocess\nsubprocess.run(["id"])',
        ):
            with self.subTest(code=code), self.assertRaisesRegex(CommonToolsError, 'Python 执行失败'):
                service.run_python(code, {})

        with self.assertRaisesRegex(CommonToolsError, '不允许导入'):
            service.run_python('import ctypes', {})

    def test_python_accepts_json_fields_named_file(self):
        service = CommonToolsService(FakeClient(), FakeClient(), orm_client=FakeClient())
        with self.assertRaisesRegex(CommonToolsError, '不支持文件输入'):
            service.run_python('output = 1', {}, [{'name': 'input.txt', 'content': b'x'}])
        result = service.run_python(
            'import io\nfrom pathlib import PurePosixPath\n'
            'output = {"filename": input_data["record"]["filename"], '
            '"file_id": input_data["record"]["file_id"], '
            '"api_key": input_data["record"]["api_key"], '
            '"text": io.StringIO("password token").read(), '
            '"path": str(PurePosixPath("reports/2026.json"))}',
            {'record': {
                'filename': 'report.pdf', 'file_id': 'a' * 32,
                'api_key': 'business-data',
            }},
        )
        self.assertEqual(result['output'], {
            'filename': 'report.pdf', 'file_id': 'a' * 32,
            'api_key': 'business-data', 'text': 'password token',
            'path': 'reports/2026.json',
        })

    def test_python_child_does_not_inherit_application_environment(self):
        service = CommonToolsService(FakeClient(), FakeClient(), orm_client=FakeClient())
        with patch.dict(os.environ, {'JXAI_PYTHON_NODE_TEST_SECRET': 'parent-secret'}):
            result = service.run_python(
                'import os\noutput = dict(os.environ)', {},
            )
        self.assertNotIn('JXAI_PYTHON_NODE_TEST_SECRET', result['output'])

    def test_python_timeout_terminates_execution(self):
        service = CommonToolsService(FakeClient(), FakeClient(), orm_client=FakeClient())
        with self.assertRaisesRegex(CommonToolsError, '超时'):
            service.run_python('while True: pass', {}, timeout=1)

    def test_python_cancellation_terminates_child_process(self):
        service = CommonToolsService(FakeClient(), FakeClient(), orm_client=FakeClient())
        cancel_event = threading.Event()
        with ThreadPoolExecutor(max_workers=1) as executor:
            task = executor.submit(service.run_python, 'while True: pass', {}, timeout=5, cancel_event=cancel_event)
            time.sleep(0.2)
            cancel_event.set()
            with self.assertRaisesRegex(CommonToolsError, '已取消'):
                task.result(timeout=2)


if __name__ == '__main__':
    unittest.main()
