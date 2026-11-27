import unittest

from sqlalchemy import create_engine, select

from client.orm_client import ORMClient
from common_tools.entities import SqlAudit
from common_tools.service import CommonToolsError, CommonToolsService, WriteConfirmationRequired
from models.storage.database import BusinessDatabase
from test.common_tools.common_tools_service_test import FakeClient


class SqlExecutionAuditTest(unittest.TestCase):
    def setUp(self):
        self.engine = create_engine("sqlite://")
        SqlAudit.__table__.create(self.engine)
        self.orm = ORMClient(BusinessDatabase(self.engine))
        self.client = FakeClient([{"id": 1}])
        self.service = CommonToolsService(self.client, self.client, orm_client=self.orm)

    def tearDown(self):
        self.engine.dispose()

    def logs(self):
        return self.orm.execute_query(select(SqlAudit.__table__).order_by(SqlAudit.id))

    def test_non_admin_crud_and_ddl_wait_for_confirmation_and_persist_results(self):
        statements = (
            ("mysql", "INSERT INTO staff(id) VALUES (1)"),
            ("mysql", "UPDATE staff SET id=2 WHERE id=1"),
            ("mysql", "DELETE FROM staff WHERE id=2"),
            ("mysql", "TRUNCATE TABLE staff"),
            ("mysql", "DROP TABLE staff"),
            ("mysql", "DROP VIEW staff_view"),
            ("mysql", "DROP PROCEDURE refresh_staff"),
            ("mysql", "ALTER TABLE staff ADD COLUMN note TEXT"),
            ("mysql", "CREATE TABLE staff(id INT)"),
            ("mysql", "CREATE OR REPLACE VIEW staff_view AS SELECT 1 AS id"),
            ("mysql", "CREATE PROCEDURE refresh_staff() BEGIN SELECT 1; END;"),
            ("mysql", "CREATE DEFINER=`root`@`localhost` PROCEDURE refresh_staff() BEGIN SELECT 1; END;"),
            ("mysql", "CREATE ALGORITHM=UNDEFINED DEFINER=`root`@`localhost` SQL SECURITY DEFINER VIEW staff_view AS SELECT 1 AS id"),
            ("oracle", "CREATE OR REPLACE PROCEDURE refresh_staff AS BEGIN NULL; END;"),
        )
        for database, sql in statements:
            with self.subTest(sql=sql):
                before = len(self.client.updates)
                with self.assertRaises(WriteConfirmationRequired):
                    self.service.execute_database("alice", False, database, sql)
                self.assertEqual(len(self.client.updates), before)
                self.service.execute_database("alice", False, database, sql, True)
                row = self.logs()[-1]
                self.assertEqual(row["username"], "alice")
                self.assertEqual(row["database_name"], database)
                self.assertEqual(row["success"], 1)
                self.assertIsNotNone(row["created_at"])
                self.assertIn(sql.rstrip(";"), row["sql_text"])

    def test_select_creates_one_completed_log(self):
        self.service.execute_database("alice", False, "mysql", "SELECT id FROM staff")
        rows = self.logs()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["statement_type"], "select")
        self.assertEqual(rows[0]["success"], 1)

    def test_failed_execution_updates_the_same_log(self):
        def fail(_sql):
            raise RuntimeError("target unavailable")
        self.client.execute_update = fail
        with self.assertRaises(CommonToolsError):
            self.service.execute_database("alice", False, "mysql", "DELETE FROM staff", True)
        rows = self.logs()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["success"], 0)
        self.assertIn("target unavailable", rows[0]["error_message"])

    def test_audit_failure_prevents_execution(self):
        SqlAudit.__table__.drop(self.engine)
        with self.assertRaisesRegex(CommonToolsError, "日志写入失败"):
            self.service.execute_database("alice", False, "mysql", "DROP TABLE staff", True)
        self.assertEqual(self.client.updates, [])

    def test_unrelated_ddl_and_multiple_statements_remain_rejected(self):
        for sql in ("DROP DATABASE business", "GRANT ALL ON staff TO alice", "DROP TABLE staff; SELECT 1", "TRUNCATE staff; DROP TABLE other"):
            with self.subTest(sql=sql), self.assertRaises(CommonToolsError):
                self.service.execute_database("alice", False, "mysql", sql, True)
        self.assertEqual(self.client.updates, [])

    def test_sql_tools_cannot_mutate_the_execution_log_table(self):
        for sql in ("DELETE FROM jxai_common_sql_audit", "TRUNCATE TABLE jxai_common_sql_audit", "DROP TABLE jxai_common_sql_audit", "ALTER TABLE jxai_common_sql_audit DROP COLUMN sql_text"):
            with self.subTest(sql=sql), self.assertRaisesRegex(CommonToolsError, "执行日志表"):
                self.service.execute_database("alice", False, "mysql", sql, True)
        self.assertEqual(self.client.updates, [])
        self.assertEqual(len(self.logs()), 4)
