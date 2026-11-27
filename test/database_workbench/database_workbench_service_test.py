import unittest
from datetime import datetime
from unittest.mock import patch

from models.database_workbench.service import (
    DatabaseWorkbenchError,
    DatabaseWorkbenchService,
    DatabaseWorkbenchWriteConfirmationRequired,
)


class FakeClient:
    last_error = None

    def __init__(self, responses):
        self.responses = list(responses)
        self.calls = []

    def execute_query(self, sql, params=None):
        self.calls.append((sql, params))
        self.last_error = None
        return self.responses.pop(0)


class Oracle11gClient(FakeClient):
    def execute_query(self, sql, params=None):
        if "IDENTITY_COLUMN" in sql:
            self.calls.append((sql, params))
            self.last_error = RuntimeError('ORA-00904: "C"."IDENTITY_COLUMN": invalid identifier')
            return None
        return super().execute_query(sql, params)


class UpdateClient(FakeClient):
    def __init__(self):
        super().__init__([])
        self.operations = []

    def execute_operations(self, operation, statements, max_rows, validate_result=None):
        self.operations.append((operation, statements, max_rows))
        result = {"results": [{"affected_rows": 1} for _ in statements]}
        if validate_result is not None:
            validate_result(result)
        return result

    def execute_update(self, sql, params=None):
        self.calls.append((sql, params))
        self.last_error = None
        return 1


class AuditClient:
    last_error = None

    def execute_insert(self, sql, params=None):
        return self.execute_update(sql, params)

    def __init__(self):
        self.calls = []

    def execute_update(self, statement, params):
        self.calls.append((statement, params))
        return 1


class DatabaseWorkbenchServiceTest(unittest.TestCase):
    def test_ai_sql_schema_reads_catalogs_in_three_bounded_queries(self):
        mysql = FakeClient([
            [{"object_name": "orders", "object_type": "BASE TABLE", "table_comment": "订单"}],
            [{"table_name": "orders", "column_name": "amount", "column_type": "DECIMAL(10,2)", "nullable": "NO", "column_comment": "金额", "ordinal_position": 1}],
            [
                {"table_name": "orders", "constraint_name": "PRIMARY", "constraint_type": "PRIMARY KEY", "column_name": "id", "key_position": 1},
                {"table_name": "orders", "constraint_name": "fk_customer", "constraint_type": "FOREIGN KEY", "column_name": "customer_id", "key_position": 1, "referenced_table": "customers", "referenced_column": "id"},
            ],
        ])
        with patch("models.database_workbench.service.config.MYSQL_DATABASE", "jxai_test"):
            result = DatabaseWorkbenchService(mysql_client=mysql).ai_sql_schema("mysql")

        self.assertEqual(len(mysql.calls), 3)
        self.assertTrue(all("information_schema" in sql.lower() for sql, _ in mysql.calls))
        self.assertTrue(all("SELECT *" not in sql.upper() for sql, _ in mysql.calls))
        self.assertTrue(all("jxai_test" in params for _, params in mysql.calls))
        self.assertEqual(result["objects"][0]["columns"][0]["comment"], "金额")
        self.assertEqual(result["objects"][0]["unique_keys"][0]["columns"], ["id"])
        self.assertEqual(result["objects"][0]["foreign_keys"][0]["referenced_table"], "customers")

    def test_ai_sql_schema_rechecks_only_requested_oracle_objects_in_batches(self):
        oracle = FakeClient([
            [{"object_name": "ORDERS", "object_type": "TABLE", "table_comment": "订单"}],
            [{"table_name": "ORDERS", "column_name": "AMOUNT", "data_type": "NUMBER", "data_precision": 10, "data_scale": 2, "nullable": "N", "column_comment": "金额", "column_id": 1}],
            [{"table_name": "ORDERS", "constraint_name": "FK_CUSTOMER", "constraint_type": "R", "column_name": "CUSTOMER_ID", "key_position": 1, "referenced_table": "CUSTOMERS", "referenced_column": "ID"}],
        ])
        result = DatabaseWorkbenchService(oracle_client=oracle).ai_sql_schema("oracle", ["ORDERS"])

        self.assertEqual(len(oracle.calls), 3)
        self.assertEqual(oracle.calls[0][1], ("ORDERS",))
        self.assertIn("USER_TAB_COLUMNS", oracle.calls[1][0])
        self.assertIn("USER_CONSTRAINTS", oracle.calls[2][0])
        self.assertEqual(result["objects"][0]["columns"][0]["type"], "NUMBER(10,2)")
        self.assertEqual(result["objects"][0]["foreign_keys"][0]["columns"], ["CUSTOMER_ID"])

    def test_mysql_objects_are_grouped_and_schema_uses_bound_parameters(self):
        mysql = FakeClient([
            [
                {"object_name": "staff", "object_type": "BASE TABLE"},
                {"object_name": "staff_summary", "object_type": "VIEW"},
            ],
            [
                {"object_name": "rebuild_staff", "object_type": "PROCEDURE"},
                {"object_name": "staff_count", "object_type": "FUNCTION"},
            ],
        ])
        with patch("models.database_workbench.service.config.MYSQL_DATABASE", "jxai_test"):
            result = DatabaseWorkbenchService(mysql_client=mysql).list_objects("mysql")

        self.assertEqual([item["name"] for item in result["tables"]], ["staff"])
        self.assertEqual([item["name"] for item in result["views"]], ["staff_summary"])
        self.assertEqual([item["type"] for item in result["routines"]], ["PROCEDURE", "FUNCTION"])
        self.assertEqual(mysql.calls[0][1], ("jxai_test",))
        self.assertEqual(mysql.calls[1][1], ("jxai_test",))

    def test_oracle_lists_current_schema_objects(self):
        oracle = FakeClient([
            [
                {"OBJECT_NAME": "STAFF", "OBJECT_TYPE": "TABLE"},
                {"OBJECT_NAME": "STAFF_SUMMARY", "OBJECT_TYPE": "VIEW"},
            ],
            [{"OBJECT_NAME": "REBUILD_STAFF", "OBJECT_TYPE": "PROCEDURE"}],
        ])
        result = DatabaseWorkbenchService(oracle_client=oracle).list_objects("oracle")

        self.assertEqual([item["name"] for item in result["tables"]], ["STAFF"])
        self.assertEqual([item["name"] for item in result["views"]], ["STAFF_SUMMARY"])
        self.assertEqual([item["name"] for item in result["routines"]], ["REBUILD_STAFF"])
        self.assertIn("USER_OBJECTS", oracle.calls[0][0])

    def test_view_and_routine_details_return_creation_scripts_for_mysql_and_oracle(self):
        mysql_view = FakeClient([
            [{"object_name": "staff_summary", "object_type": "VIEW"}],
            [],
            [{"Create View": "CREATE VIEW staff_summary AS SELECT 1 AS id"}],
        ])
        mysql_view_detail = DatabaseWorkbenchService(mysql_client=mysql_view).get_object("mysql", "staff_summary", "VIEW")
        self.assertEqual(mysql_view_detail["ddl"], "CREATE VIEW staff_summary AS SELECT 1 AS id")
        self.assertIn("SHOW CREATE VIEW", mysql_view.calls[-1][0])

        mysql_procedure = FakeClient([
            [],
            [{"object_name": "rebuild_staff", "object_type": "PROCEDURE"}],
            [{"Create Procedure": "CREATE PROCEDURE rebuild_staff() BEGIN SELECT 1; END"}],
        ])
        mysql_procedure_detail = DatabaseWorkbenchService(mysql_client=mysql_procedure).get_object("mysql", "rebuild_staff", "PROCEDURE")
        self.assertIn("CREATE PROCEDURE", mysql_procedure_detail["ddl"])
        self.assertIn("SHOW CREATE PROCEDURE", mysql_procedure.calls[-1][0])

        oracle_view = FakeClient([
            [{"OBJECT_NAME": "STAFF_SUMMARY", "OBJECT_TYPE": "VIEW"}],
            [],
            [{"ddl": "CREATE VIEW STAFF_SUMMARY AS SELECT 1 ID FROM DUAL"}],
        ])
        oracle_view_detail = DatabaseWorkbenchService(oracle_client=oracle_view).get_object("oracle", "STAFF_SUMMARY", "VIEW")
        self.assertEqual(oracle_view_detail["ddl"], "CREATE VIEW STAFF_SUMMARY AS SELECT 1 ID FROM DUAL")
        self.assertEqual(oracle_view.calls[-1][1], ("VIEW", "STAFF_SUMMARY"))

        oracle_procedure = FakeClient([
            [],
            [{"OBJECT_NAME": "REBUILD_STAFF", "OBJECT_TYPE": "PROCEDURE"}],
            [{"ddl": "CREATE PROCEDURE REBUILD_STAFF AS BEGIN NULL; END;"}],
        ])
        oracle_procedure_detail = DatabaseWorkbenchService(oracle_client=oracle_procedure).get_object("oracle", "REBUILD_STAFF", "PROCEDURE")
        self.assertIn("CREATE PROCEDURE REBUILD_STAFF", oracle_procedure_detail["ddl"])
        self.assertEqual(oracle_procedure.calls[-1][1], ("PROCEDURE", "REBUILD_STAFF"))

    def test_oracle_view_ddl_falls_back_to_user_views_when_metadata_fails(self):
        class DdlFailureClient(FakeClient):
            def execute_query(self, sql, params=None):
                if "DBMS_METADATA.GET_DDL" in sql:
                    self.calls.append((sql, params))
                    self.last_error = "ORA-00600: unable to load XDB library"
                    return None
                return super().execute_query(sql, params)

        oracle = DdlFailureClient([
            [{"OBJECT_NAME": "STAFF_SUMMARY", "OBJECT_TYPE": "VIEW"}],
            [],
            [{"ddl": "SELECT ID FROM STAFF"}],
        ])

        detail = DatabaseWorkbenchService(oracle_client=oracle).get_object("oracle", "STAFF_SUMMARY", "VIEW")

        self.assertEqual(detail["ddl"], 'CREATE OR REPLACE VIEW "STAFF_SUMMARY" AS\nSELECT ID FROM STAFF')
        self.assertIn("USER_VIEWS", oracle.calls[-1][0])

    def test_oracle_routine_ddl_falls_back_to_user_source_when_metadata_fails(self):
        class DdlFailureClient(FakeClient):
            def execute_query(self, sql, params=None):
                if "DBMS_METADATA.GET_DDL" in sql:
                    self.calls.append((sql, params))
                    self.last_error = "ORA-00600: unable to load XDB library"
                    return None
                return super().execute_query(sql, params)

        oracle = DdlFailureClient([
            [],
            [{"OBJECT_NAME": "REBUILD_STAFF", "OBJECT_TYPE": "PROCEDURE"}],
            [{"source": "CREATE OR REPLACE PROCEDURE REBUILD_STAFF AS\\n"}, {"source": "BEGIN NULL; END;\\n"}],
        ])

        detail = DatabaseWorkbenchService(oracle_client=oracle).get_object("oracle", "REBUILD_STAFF", "PROCEDURE")

        self.assertIn("CREATE OR REPLACE PROCEDURE REBUILD_STAFF", detail["ddl"])
        self.assertIn("USER_SOURCE", oracle.calls[-1][0])

    def test_oracle_constraint_metadata_without_position_does_not_break_table_detail(self):
        oracle = FakeClient([
            [{"table_name": "STAFF"}],
            [{"table_name": "STAFF", "tablespace_name": "USERS", "table_comment": ""}],
            [{"column_name": "ID", "data_type": "NUMBER", "nullable": "N", "identity_column": "NO"}],
            [{"constraint_name": "STAFF_PK", "constraint_type": "P", "column_name": "ID", "key_position": 1}],
            [{"index_name": "STAFF_PK", "uniqueness": "UNIQUE", "column_name": "ID", "key_position": 1}],
            [{"constraint_name": "SYS_C1", "constraint_type": "C", "column_name": "ID", "key_position": None}],
            [],
            [],
        ])

        detail = DatabaseWorkbenchService(oracle_client=oracle).get_object("oracle", "STAFF", "TABLE")

        self.assertEqual(detail["constraints"][0]["columns"], ["ID"])

    def test_oracle_11g_table_detail_retries_without_identity_column_metadata(self):
        oracle = Oracle11gClient([
            [{"table_name": "STAFF"}],
            [{"table_name": "STAFF", "tablespace_name": "USERS", "table_comment": ""}],
            [{"column_name": "ID", "data_type": "NUMBER", "data_length": 22, "nullable": "N", "data_default": None, "column_comment": ""}],
            [{"constraint_name": "STAFF_PK", "constraint_type": "P", "column_name": "ID", "key_position": 1}],
        ])

        detail = DatabaseWorkbenchService(oracle_client=oracle)._table_metadata("oracle", "STAFF")

        self.assertEqual(detail["columns"][0]["auto_increment"], False)
        self.assertIn("C.IDENTITY_COLUMN", oracle.calls[2][0])
        self.assertNotIn("IDENTITY_COLUMN", oracle.calls[3][0])

    def test_oracle_single_table_query_with_primary_key_is_editable_candidate(self):
        oracle = FakeClient([
            [{"table_name": "STAFF"}],
            [{"table_name": "STAFF", "tablespace_name": "USERS", "table_comment": ""}],
            [
                {"column_name": "ID", "data_type": "NUMBER", "data_length": 22, "data_precision": 10, "data_scale": 0, "nullable": "N", "data_default": None, "identity_column": "NO", "column_comment": ""},
                {"column_name": "NAME", "data_type": "VARCHAR2", "data_length": 80, "data_precision": None, "data_scale": None, "nullable": "Y", "data_default": None, "identity_column": "NO", "column_comment": ""},
            ],
            [{"constraint_name": "PK_STAFF", "constraint_type": "P", "column_name": "ID", "key_position": 1}],
        ])

        result = DatabaseWorkbenchService(oracle_client=oracle).describe_query_editability(
            "oracle", "SELECT ID, NAME FROM STAFF", ["ID", "NAME"], True,
        )

        self.assertTrue(result["editable"])
        self.assertEqual(result["key_columns"], ["ID"])
        self.assertEqual(oracle.calls[0][1], ("STAFF",))
        self.assertIn("USER_CONSTRAINTS", oracle.calls[3][0])

    def test_oracle_table_detail_preserves_character_length_semantics(self):
        oracle = FakeClient([
            [{"table_name": "STAFF"}],
            [{"table_name": "STAFF", "tablespace_name": "USERS", "table_comment": ""}],
            [{"column_name": "NAME", "data_type": "VARCHAR2", "data_length": 80, "char_length": 20, "char_used": "C", "data_precision": None, "data_scale": None, "nullable": "Y", "data_default": None, "identity_column": "NO", "column_comment": ""}],
            [],
            [],
            [],
            [],
            [],
        ])

        detail = DatabaseWorkbenchService(oracle_client=oracle).get_object("oracle", "STAFF", "TABLE")

        self.assertEqual(detail["columns"][0]["type"], "VARCHAR2(20 CHAR)")
        self.assertIn("C.CHAR_LENGTH", oracle.calls[2][0])
        self.assertFalse(detail["ddl_loaded"])
        self.assertFalse(any("DBMS_METADATA.GET_DDL" in sql for sql, _ in oracle.calls))

    def test_oracle_table_properties_load_before_creation_script(self):
        class DdlFailureClient(FakeClient):
            def execute_query(self, sql, params=None):
                if "DBMS_METADATA.GET_DDL" in sql:
                    self.calls.append((sql, params))
                    self.last_error = "ORA-00600: internal error code"
                    return None
                return super().execute_query(sql, params)

        oracle = DdlFailureClient([
            [{"table_name": "STAFF"}],
            [{"table_name": "STAFF", "tablespace_name": "USERS", "table_comment": "Staff"}],
            [{"column_name": "ID", "data_type": "NUMBER", "data_length": 22, "data_precision": 10, "data_scale": 0, "nullable": "N", "data_default": None, "identity_column": "NO", "column_comment": ""}],
            [],
            [],
            [],
            [],
            [],
            [{"table_name": "STAFF"}],
            [{"table_name": "STAFF"}],
            [{"table_name": "STAFF", "tablespace_name": "USERS", "table_comment": "Staff"}],
            [{"column_name": "ID", "data_type": "NUMBER", "data_precision": 10, "data_scale": 0, "nullable": "N", "data_default": None, "identity_column": "NO"}],
            [],
        ])

        detail = DatabaseWorkbenchService(oracle_client=oracle).get_object("oracle", "STAFF", "TABLE")

        self.assertEqual(detail["columns"][0]["name"], "ID")
        self.assertFalse(detail["ddl_loaded"])
        self.assertFalse(any("DBMS_METADATA.GET_DDL" in sql for sql, _ in oracle.calls))

        ddl = DatabaseWorkbenchService(oracle_client=oracle).get_object_ddl("oracle", "STAFF", "TABLE")

        self.assertNotIn("ddl_error", ddl)
        self.assertIn('CREATE TABLE "STAFF"', ddl["ddl"])
        self.assertTrue(any("DBMS_METADATA.GET_DDL" in sql and params == ("TABLE", "STAFF") for sql, params in oracle.calls))

    def test_oracle_table_ddl_falls_back_to_data_dictionary_when_metadata_fails(self):
        class DdlFailureClient(FakeClient):
            def __init__(self, responses, metadata_error):
                super().__init__(responses)
                self.metadata_error = metadata_error

            def execute_query(self, sql, params=None):
                if "DBMS_METADATA.GET_DDL" in sql:
                    self.calls.append((sql, params))
                    self.last_error = self.metadata_error
                    return None
                if "IDENTITY_COLUMN" in sql:
                    self.calls.append((sql, params))
                    self.last_error = 'ORA-00904: "C"."IDENTITY_COLUMN": invalid identifier'
                    return None
                return super().execute_query(sql, params)

        for metadata_error in (
            "DPY-4011: the database or network closed the connection; ORA-00600: unable to load XDB library",
            "ORA-01031: insufficient privileges",
        ):
            with self.subTest(metadata_error=metadata_error):
                oracle = DdlFailureClient([
                    [{"table_name": "TEST_CLOB"}],
                    [{"table_name": "TEST_CLOB"}],
                    [{"table_name": "TEST_CLOB", "tablespace_name": "USERS", "table_comment": ""}],
                    [
                        {"column_name": "ID", "data_type": "NUMBER", "data_precision": 10, "data_scale": 0, "nullable": "N", "data_default": None, "identity_column": "NO"},
                        {"column_name": "BODY", "data_type": "CLOB", "nullable": "Y", "data_default": None, "identity_column": "NO"},
                    ],
                    [{"constraint_name": "PK_TEST_CLOB", "constraint_type": "P", "column_name": "ID", "key_position": 1}],
                ], metadata_error)

                ddl = DatabaseWorkbenchService(oracle_client=oracle).get_object_ddl("oracle", "TEST_CLOB", "TABLE")

                self.assertNotIn("ddl_error", ddl)
                self.assertIn('CREATE TABLE "TEST_CLOB"', ddl["ddl"])
                self.assertIn('"BODY" CLOB', ddl["ddl"])
                self.assertIn('CONSTRAINT "PK_TEST_CLOB" PRIMARY KEY ("ID")', ddl["ddl"])
                self.assertIn("IDENTITY_COLUMN", oracle.calls[-3][0])
                self.assertNotIn("IDENTITY_COLUMN", oracle.calls[-2][0])
                fallback_sql = [sql for sql, _ in oracle.calls if "DBMS_METADATA.GET_DDL" not in sql]
                self.assertTrue(any("USER_TAB_COLUMNS" in sql for sql in fallback_sql))
                self.assertTrue(any("USER_CONSTRAINTS" in sql and "USER_CONS_COLUMNS" in sql for sql in fallback_sql))
                self.assertFalse(any("DBA_" in sql or "ALL_" in sql for sql in fallback_sql))

    def test_oracle_table_ddl_reuses_cached_user_metadata_on_fallback(self):
        class DdlFailureClient(FakeClient):
            def execute_query(self, sql, params=None):
                self.calls.append((sql, params))
                self.last_error = "ORA-00600: unable to load XDB library"
                return None

        oracle = DdlFailureClient([])
        cached_detail = {
            "name": "TEST_CLOB",
            "columns": [
                {"name": "ID", "type": "NUMBER(10)", "nullable": False, "default": None},
                {"name": "BODY", "type": "CLOB", "nullable": True, "default": None},
            ],
            "unique_keys": [{"name": "PK_TEST_CLOB", "primary": True, "columns": ["ID"]}],
        }

        ddl = DatabaseWorkbenchService(oracle_client=oracle).get_object_ddl(
            "oracle", "TEST_CLOB", "TABLE", table_detail=cached_detail,
        )

        self.assertIn('CREATE TABLE "TEST_CLOB"', ddl["ddl"])
        self.assertEqual(len(oracle.calls), 1)
        self.assertIn("DBMS_METADATA.GET_DDL", oracle.calls[0][0])

    def test_mysql_table_properties_include_indexes_constraints_and_partitions(self):
        mysql = FakeClient([
            [{"TABLE_NAME": "staff"}],
            [{"table_name": "staff", "table_comment": "Staff", "engine": "InnoDB", "table_collation": "utf8mb4_0900_ai_ci"}],
            [{"column_name": "id", "column_type": "int", "is_nullable": "NO", "column_default": None, "extra": "", "column_comment": "", "generation_expression": ""}],
            [{"index_name": "PRIMARY", "column_name": "id", "key_position": 1}],
            [
                {"index_name": "PRIMARY", "non_unique": 0, "index_type": "BTREE", "column_name": "id", "key_position": 1},
                {"index_name": "ix_staff_name", "non_unique": 1, "index_type": "BTREE", "column_name": "name", "key_position": 1},
            ],
            [
                {"constraint_name": "PRIMARY", "constraint_type": "PRIMARY KEY", "column_name": "id", "key_position": 1},
                {"constraint_name": "fk_staff_org", "constraint_type": "FOREIGN KEY", "column_name": "org_id", "key_position": 1, "referenced_table": "org", "referenced_column": "id"},
            ],
            [{"partition_name": "p2026", "partition_method": "RANGE", "partition_expression": "id", "partition_position": 1, "partition_description": "1000", "table_rows": 12}],
            [{"Create Table": "CREATE TABLE staff (id int)"}],
        ])
        with patch("models.database_workbench.service.config.MYSQL_DATABASE", "jxai_test"):
            detail = DatabaseWorkbenchService(mysql_client=mysql).get_object("mysql", "staff", "TABLE")

        self.assertEqual([(item["name"], item["columns"]) for item in detail["indexes"]], [
            ("ix_staff_name", ["name"]), ("PRIMARY", ["id"]),
        ])
        self.assertEqual(detail["foreign_keys"][0]["references"], ["org.id"])
        self.assertEqual(detail["partitions"]["method"], "RANGE")
        self.assertEqual(detail["partitions"]["items"][0]["name"], "p2026")

    def test_oracle_table_properties_include_index_constraint_and_partition_metadata(self):
        oracle = FakeClient([
            [{"TABLE_NAME": "STAFF"}],
            [{"table_name": "STAFF", "tablespace_name": "USERS", "table_comment": "Staff"}],
            [{"column_name": "ID", "data_type": "NUMBER", "data_length": 22, "data_precision": 10, "data_scale": 0, "nullable": "N", "data_default": None, "identity_column": "NO", "column_comment": ""}],
            [{"constraint_name": "PK_STAFF", "constraint_type": "P", "column_name": "ID", "key_position": 1}],
            [{"index_name": "PK_STAFF", "uniqueness": "UNIQUE", "index_type": "NORMAL", "status": "VALID", "column_name": "ID", "key_position": 1}],
            [{"constraint_name": "PK_STAFF", "constraint_type": "P", "status": "ENABLED", "column_name": "ID", "key_position": 1}],
            [{"partition_name": "P2026", "partition_position": 1, "tablespace_name": "USERS", "table_rows": 4}],
            [{"partition_method": "RANGE", "subpartition_method": "NONE", "partition_count": 1}],
        ])

        detail = DatabaseWorkbenchService(oracle_client=oracle).get_object("oracle", "STAFF", "TABLE")

        self.assertEqual(detail["indexes"][0]["columns"], ["ID"])
        self.assertEqual(detail["constraints"][0]["type"], "主键")
        self.assertEqual(detail["partitions"]["method"], "RANGE")
        self.assertEqual(detail["partitions"]["items"][0]["name"], "P2026")
        self.assertFalse(detail["ddl_loaded"])
        self.assertFalse(any("DBMS_METADATA.GET_DDL" in sql for sql, _ in oracle.calls))

    def test_oracle_table_open_can_defer_heavy_metadata_and_load_it_on_demand(self):
        oracle = FakeClient([
            [{"table_name": "STAFF"}],
            [{"table_name": "STAFF", "tablespace_name": "USERS", "table_comment": "Staff"}],
            [{"column_name": "ID", "data_type": "NUMBER", "nullable": "N", "identity_column": "NO"}],
            [{"constraint_name": "PK_STAFF", "constraint_type": "P", "column_name": "ID", "key_position": 1}],
        ])
        service = DatabaseWorkbenchService(oracle_client=oracle)

        detail = service.get_object("oracle", "STAFF", "TABLE", include_properties=False)

        self.assertFalse(detail["properties_loaded"])
        self.assertEqual(len(oracle.calls), 4)
        self.assertFalse(any("USER_INDEXES" in sql or "USER_TAB_PARTITIONS" in sql for sql, _ in oracle.calls))

        properties_oracle = FakeClient([
            [{"table_name": "STAFF"}],
            [{"index_name": "PK_STAFF", "uniqueness": "UNIQUE", "index_type": "NORMAL", "status": "VALID", "column_name": "ID", "key_position": 1}],
            [{"constraint_name": "PK_STAFF", "constraint_type": "P", "status": "ENABLED", "column_name": "ID", "key_position": 1}],
            [],
            [],
        ])
        properties = DatabaseWorkbenchService(oracle_client=properties_oracle).get_oracle_table_properties("oracle", "STAFF")

        self.assertTrue(properties["properties_loaded"])
        self.assertEqual(properties["indexes"][0]["columns"], ["ID"])
        self.assertEqual(len(properties_oracle.calls), 5)
        self.assertIn("USER_PART_TABLES", properties_oracle.calls[-1][0])

    def test_invalid_database_is_rejected(self):
        with self.assertRaisesRegex(DatabaseWorkbenchError, "仅支持 mysql 或 oracle"):
            DatabaseWorkbenchService().list_objects("postgres")

    def test_query_editability_requires_primary_key_in_result(self):
        mysql = FakeClient([
            [{"TABLE_NAME": "staff"}],
            [{"table_name": "staff", "table_comment": "", "engine": "InnoDB", "auto_increment": None, "table_collation": "utf8mb4_0900_ai_ci"}],
            [
                {"column_name": "staff_id", "column_type": "int", "is_nullable": "NO", "column_default": None, "extra": "", "column_comment": "", "generation_expression": ""},
                {"column_name": "name", "column_type": "varchar(20)", "is_nullable": "YES", "column_default": None, "extra": "", "column_comment": "员工姓名", "generation_expression": ""},
            ],
            [{"index_name": "PRIMARY", "column_name": "staff_id", "key_position": 1}],
        ])
        with patch("models.database_workbench.service.config.MYSQL_DATABASE", "jxai_test"):
            result = DatabaseWorkbenchService(mysql_client=mysql).describe_query_editability(
                "mysql", "SELECT staff_id AS id, name FROM staff", ["id", "name"], True,
            )

        self.assertTrue(result["editable"])
        self.assertEqual(result["key_columns"], ["staff_id"])
        self.assertEqual(result["key_result_columns"], ["id"])
        self.assertTrue(result["can_insert"])
        self.assertTrue(result["can_delete"])
        self.assertEqual(result["columns"][1]["description"], "员工姓名")
        self.assertNotIn("GENERATION_EXPRESSION", mysql.calls[2][0])

    def test_mysql_view_query_is_read_only(self):
        mysql = FakeClient([
            [],
            [{"table_name": "test_views1"}],
        ])
        with patch("models.database_workbench.service.config.MYSQL_DATABASE", "jxai_test"):
            result = DatabaseWorkbenchService(mysql_client=mysql).describe_query_editability(
                "mysql", "SELECT * FROM `test_views1` LIMIT 50", ["id", "name"], True,
            )

        self.assertFalse(result["editable"])
        self.assertEqual(result["reason"], "视图查询结果只读")
        self.assertIn("information_schema.VIEWS", mysql.calls[-1][0])
        self.assertEqual(mysql.calls[-1][1], ("jxai_test", "test_views1"))

    def test_mysql_56_rejects_newer_table_features_before_building_ddl(self):
        cases = (
            ({"columns": [{"name": "PAYLOAD", "type": "JSON"}]}, "JSON"),
            ({"columns": [{"name": "NOTE", "type": "TEXT", "invisible": True}]}, "隐形列"),
            ({"columns": [], "add_constraints": [{"kind": "check", "expression": "ID > 0"}]}, "检查约束"),
        )
        for proposed, feature in cases:
            mysql = FakeClient([[{"server_version": "5.6.51-log"}]])
            with self.subTest(feature=feature), self.assertRaisesRegex(DatabaseWorkbenchError, feature):
                DatabaseWorkbenchService(mysql_client=mysql)._assert_mysql_feature_compatibility("mysql", proposed)

    def test_mysql_check_constraint_requires_enforcing_server_version(self):
        proposed = {"columns": [], "add_constraints": [{"kind": "check", "expression": "ID > 0"}]}
        mysql = FakeClient([[{"server_version": "8.0.15"}]])
        with self.assertRaisesRegex(DatabaseWorkbenchError, "8.0.16"):
            DatabaseWorkbenchService(mysql_client=mysql)._assert_mysql_feature_compatibility("mysql", proposed)

        mysql = FakeClient([[{"server_version": "8.0.16"}]])
        DatabaseWorkbenchService(mysql_client=mysql)._assert_mysql_feature_compatibility("mysql", proposed)

    def test_oracle_view_query_is_read_only(self):
        oracle = FakeClient([
            [],
            [{"view_name": "STAFF_SUMMARY"}],
        ])

        result = DatabaseWorkbenchService(oracle_client=oracle).describe_query_editability(
            "oracle", "SELECT * FROM STAFF_SUMMARY", ["ID"], True,
        )

        self.assertFalse(result["editable"])
        self.assertEqual(result["reason"], "视图查询结果只读")
        self.assertIn("USER_VIEWS", oracle.calls[-1][0])
        self.assertEqual(oracle.calls[-1][1], ("STAFF_SUMMARY",))

    def test_missing_table_editability_error_is_preserved(self):
        mysql = FakeClient([[], []])
        with patch("models.database_workbench.service.config.MYSQL_DATABASE", "jxai_test"):
            with self.assertRaisesRegex(DatabaseWorkbenchError, "只支持编辑当前连接下的普通表"):
                DatabaseWorkbenchService(mysql_client=mysql).describe_query_editability(
                    "mysql", "SELECT * FROM missing_table", ["id"], True,
                )

    def test_query_without_unique_key_still_allows_insert_only(self):
        mysql = FakeClient([
            [{"TABLE_NAME": "notes"}],
            [{"table_name": "notes", "table_comment": "", "engine": "InnoDB", "auto_increment": None, "table_collation": "utf8mb4_0900_ai_ci"}],
            [{"column_name": "body", "column_type": "text", "is_nullable": "YES", "column_default": None, "extra": "", "column_comment": "", "generation_expression": ""}],
            [],
        ])
        with patch("models.database_workbench.service.config.MYSQL_DATABASE", "jxai_test"):
            result = DatabaseWorkbenchService(mysql_client=mysql).describe_query_editability(
                "mysql", "SELECT body FROM notes", ["body"], True,
            )

        self.assertTrue(result["editable"])
        self.assertTrue(result["can_insert"])
        self.assertFalse(result["can_update"])
        self.assertFalse(result["can_delete"])
        self.assertEqual(result["key_columns"], [])

    def test_mysql_default_generated_extra_is_not_a_generated_column(self):
        mysql = FakeClient([
            [{"TABLE_NAME": "staff"}],
            [{"table_name": "staff", "table_comment": "", "engine": "InnoDB", "auto_increment": None, "table_collation": "utf8mb4_0900_ai_ci"}],
            [{"column_name": "created_at", "column_type": "timestamp", "is_nullable": "NO", "column_default": "CURRENT_TIMESTAMP", "extra": "DEFAULT_GENERATED", "column_comment": "", "generation_expression": ""}],
            [],
        ])
        with patch("models.database_workbench.service.config.MYSQL_DATABASE", "jxai_test"):
            metadata = DatabaseWorkbenchService(mysql_client=mysql)._table_metadata("mysql", "staff")

        self.assertFalse(metadata["columns"][0]["generated"])

    def test_null_key_is_rejected_before_a_row_update(self):
        mysql = UpdateClient()
        service = DatabaseWorkbenchService(mysql_client=mysql, orm_client=AuditClient())
        metadata = {
            "name": "staff",
            "columns": [
                {"name": "staff_id", "generated": False},
                {"name": "name", "generated": False},
            ],
            "unique_keys": [{"name": "PRIMARY", "primary": True, "columns": ["staff_id"]}],
        }
        with patch.object(service, "_table_metadata", return_value=metadata):
            with self.assertRaisesRegex(DatabaseWorkbenchError, "行定位字段不能为空"):
                service.update_rows(
                    "admin", True, "mysql", "staff", ["staff_id"],
                    [{"key_values": {"staff_id": None}, "changes": [{"column": "name", "original": "old", "value": "new"}]}],
                    True,
                )

        self.assertEqual(mysql.operations, [])

    def test_row_update_waits_for_confirmation_then_uses_bound_values(self):
        mysql = UpdateClient()
        audit = AuditClient()
        service = DatabaseWorkbenchService(mysql_client=mysql, orm_client=audit)
        metadata = {
            "name": "staff",
            "columns": [
                {"name": "staff_id", "generated": False},
                {"name": "name", "generated": False},
            ],
            "unique_keys": [{"name": "PRIMARY", "primary": True, "columns": ["staff_id"]}],
        }
        edits = [{
            "key_values": {"staff_id": 7},
            "changes": [{"column": "name", "original": "old", "value": "new' OR 1=1 --"}],
        }]
        with patch.object(service, "_table_metadata", return_value=metadata):
            with self.assertRaises(DatabaseWorkbenchWriteConfirmationRequired):
                service.update_rows("admin", True, "mysql", "staff", ["staff_id"], edits, False)
            self.assertEqual(mysql.operations, [])
            result = service.update_rows("admin", True, "mysql", "staff", ["staff_id"], edits, True)

        self.assertEqual(result["affected_rows"], 1)
        self.assertEqual(mysql.operations[0][1][0][1], ("new' OR 1=1 --", 7, "old"))
        self.assertNotIn("new' OR 1=1", mysql.operations[0][1][0][0])

    def test_oracle_row_update_passes_each_positional_bind_occurrence(self):
        oracle = UpdateClient()
        service = DatabaseWorkbenchService(oracle_client=oracle, orm_client=AuditClient())
        metadata = {
            "name": "STAFF",
            "columns": [
                {"name": "ID", "type": "NUMBER", "generated": False},
                {"name": "NAME", "type": "VARCHAR2(80)", "generated": False},
                {"name": "BODY", "type": "CLOB", "generated": False},
            ],
            "unique_keys": [{"name": "PK_STAFF", "primary": True, "columns": ["ID"]}],
        }
        edits = [{
            "key_values": {"ID": 7},
            "changes": [
                {"column": "NAME", "original": "old name", "value": "new name"},
                {"column": "BODY", "original": "old body", "value": "new body"},
            ],
        }]
        with patch.object(service, "_table_metadata", return_value=metadata):
            result = service.update_rows("admin", True, "oracle", "STAFF", ["ID"], edits, True)

        self.assertEqual(result["affected_rows"], 1)
        sql, params = oracle.operations[0][1][0]
        self.assertIn('"NAME" = :1, "BODY" = :2', sql)
        self.assertIn('"ID" = :3', sql)
        self.assertIn('"NAME" = :4 OR ("NAME" IS NULL AND :5 IS NULL)', sql)
        self.assertIn('DBMS_LOB.COMPARE("BODY", :6) = 0', sql)
        self.assertIn('("BODY" IS NULL AND :7 IS NULL)', sql)
        self.assertEqual(params[0], "new name")
        self.assertEqual((params[1].type_name, params[1].value), ("CLOB", "new body"))
        self.assertEqual(params[2:5], (7, "old name", "old name"))
        self.assertEqual([(item.type_name, item.value) for item in params[5:]], [
            ("CLOB", "old body"), ("CLOB", "old body"),
        ])

    def test_oracle_row_update_converts_json_date_values_before_binding(self):
        oracle = UpdateClient()
        service = DatabaseWorkbenchService(oracle_client=oracle, orm_client=AuditClient())
        metadata = {
            "name": "STAFF",
            "columns": [
                {"name": "ID", "type": "NUMBER", "generated": False},
                {"name": "CREATED_AT", "type": "DATE", "generated": False},
                {"name": "UPDATED_AT", "type": "DATE", "generated": False},
            ],
            "unique_keys": [{"name": "UK_STAFF_CREATED_AT", "primary": False, "columns": ["CREATED_AT"]}],
        }
        edits = [{
            "key_values": {"CREATED_AT": "2026-10-17 09:00:00"},
            "changes": [{"column": "UPDATED_AT", "original": "2026-10-17 10:00:00", "value": "2026-10-18 12:30:00"}],
        }]
        with patch.object(service, "_table_metadata", return_value=metadata):
            service.update_rows("admin", True, "oracle", "STAFF", ["CREATED_AT"], edits, True)

        params = oracle.operations[0][1][0][1]
        self.assertEqual(params, (
            datetime(2026, 10, 18, 12, 30), datetime(2026, 10, 17, 9, 0),
            datetime(2026, 10, 17, 10, 0), datetime(2026, 10, 17, 10, 0),
        ))

    def test_binary_and_long_fields_are_readonly_in_both_workbench_dialects(self):
        for database, type_names in (("mysql", ("BLOB", "VARBINARY(16)")), ("oracle", ("BLOB", "RAW(16)", "LONG", "LONG RAW"))):
            columns = [{"name": "ID", "type": "NUMBER" if database == "oracle" else "INT", "generated": False}]
            columns.extend({"name": f"VALUE_{index}", "type": type_name, "generated": False} for index, type_name in enumerate(type_names))
            columns.append({"name": "TEXT_VALUE", "type": "CLOB" if database == "oracle" else "LONGTEXT", "generated": False})
            metadata = {
                "name": "DATA_ROWS", "columns": columns,
                "unique_keys": [{"name": "PK_DATA_ROWS", "primary": True, "columns": ["ID"]}],
            }
            service = DatabaseWorkbenchService(mysql_client=UpdateClient(), oracle_client=UpdateClient(), orm_client=AuditClient())
            with patch.object(service, "_table_metadata", return_value=metadata):
                result = service.describe_query_editability(database, "SELECT * FROM DATA_ROWS", [item["name"] for item in columns], True)

            by_name = {item["source_name"]: item for item in result["columns"]}
            self.assertTrue(by_name["TEXT_VALUE"]["editable"])
            for index in range(len(type_names)):
                self.assertFalse(by_name[f"VALUE_{index}"]["editable"])

    def test_binary_field_update_is_rejected_before_execution(self):
        oracle = UpdateClient()
        service = DatabaseWorkbenchService(oracle_client=oracle, orm_client=AuditClient())
        metadata = {
            "name": "STAFF",
            "columns": [
                {"name": "ID", "type": "NUMBER", "generated": False},
                {"name": "PHOTO", "type": "BLOB", "generated": False},
            ],
            "unique_keys": [{"name": "PK_STAFF", "primary": True, "columns": ["ID"]}],
        }
        edits = [{"key_values": {"ID": 7}, "changes": [{"column": "PHOTO", "original": "b2xk", "value": "bmV3"}]}]
        with patch.object(service, "_table_metadata", return_value=metadata):
            with self.assertRaisesRegex(DatabaseWorkbenchError, "当前不支持编辑该字段类型"):
                service.update_rows("admin", True, "oracle", "STAFF", ["ID"], edits, True)

        self.assertEqual(oracle.operations, [])

    def test_binary_unique_key_disables_row_writes_and_rejects_forged_requests(self):
        for database, key_type, label_type, key_value in (
            ("mysql", "VARBINARY(16)", "VARCHAR(40)", "AQI="),
            ("oracle", "RAW(16)", "VARCHAR2(40)", "AQI="),
        ):
            client = UpdateClient()
            service = DatabaseWorkbenchService(mysql_client=client, oracle_client=client, orm_client=AuditClient())
            metadata = {
                "name": "DATA_ROWS",
                "columns": [
                    {"name": "ROW_KEY", "type": key_type, "generated": False},
                    {"name": "LABEL", "type": label_type, "generated": False},
                ],
                "unique_keys": [{"name": "PK_DATA_ROWS", "primary": True, "columns": ["ROW_KEY"]}],
            }
            with patch.object(service, "_table_metadata", return_value=metadata):
                editability = service.describe_query_editability(database, "SELECT * FROM DATA_ROWS", ["ROW_KEY", "LABEL"], True)
                self.assertFalse(editability["can_update"])
                self.assertFalse(editability["can_delete"])
                with self.assertRaisesRegex(DatabaseWorkbenchError, "不支持使用该字段类型定位"):
                    service.update_rows(
                        "admin", True, database, "DATA_ROWS", ["ROW_KEY"],
                        [{"key_values": {"ROW_KEY": key_value}, "changes": [{"column": "LABEL", "original": "old", "value": "new"}]}],
                        True,
                    )
            self.assertEqual(client.operations, [])

    def test_row_insert_and_delete_use_bound_values_and_confirmation(self):
        mysql = UpdateClient()
        service = DatabaseWorkbenchService(mysql_client=mysql, orm_client=AuditClient())
        metadata = {
            "name": "staff",
            "columns": [
                {"name": "staff_id", "generated": False},
                {"name": "name", "generated": False},
            ],
            "unique_keys": [{"name": "PRIMARY", "primary": True, "columns": ["staff_id"]}],
        }
        inserts = [{"staff_id": 8, "name": "O'Reilly"}]
        deletes = [{"key_values": {"staff_id": 7}}]
        with patch.object(service, "_table_metadata", return_value=metadata):
            with self.assertRaises(DatabaseWorkbenchWriteConfirmationRequired):
                service.update_rows("admin", True, "mysql", "staff", ["staff_id"], [], False, inserts, deletes)
            self.assertEqual(mysql.operations, [])
            result = service.update_rows("admin", True, "mysql", "staff", ["staff_id"], [], True, inserts, deletes)

        self.assertEqual(result["affected_rows"], 2)
        statements = mysql.operations[0][1]
        self.assertEqual(statements[0][1], (8, "O'Reilly"))
        self.assertEqual(statements[1][1], (7,))
        self.assertNotIn("O'Reilly", statements[0][0])

    def test_oracle_insert_and_delete_keep_bind_order_with_lob_and_date_values(self):
        oracle = UpdateClient()
        service = DatabaseWorkbenchService(oracle_client=oracle, orm_client=AuditClient())
        metadata = {
            "name": "STAFF",
            "columns": [
                {"name": "ID", "type": "NUMBER", "generated": False},
                {"name": "BODY", "type": "CLOB", "generated": False},
                {"name": "CREATED_AT", "type": "DATE", "generated": False},
            ],
            "unique_keys": [{"name": "PK_STAFF", "primary": True, "columns": ["ID"]}],
        }
        inserts = [{"ID": 8, "BODY": "new body", "CREATED_AT": "2026-10-18 12:30:00"}]
        deletes = [{"key_values": {"ID": 7}}]
        with patch.object(service, "_table_metadata", return_value=metadata):
            service.update_rows("admin", True, "oracle", "STAFF", ["ID"], [], True, inserts, deletes)

        insert_sql, insert_params = oracle.operations[0][1][0]
        delete_sql, delete_params = oracle.operations[0][1][1]
        self.assertIn('VALUES (:1, :2, :3)', insert_sql)
        self.assertEqual(insert_params[0], 8)
        self.assertEqual((insert_params[1].type_name, insert_params[1].value), ("CLOB", "new body"))
        self.assertEqual(insert_params[2], datetime(2026, 10, 18, 12, 30))
        self.assertIn('"ID" = :1', delete_sql)
        self.assertEqual(delete_params, (7,))

    def test_insert_only_does_not_require_a_unique_key(self):
        mysql = UpdateClient()
        service = DatabaseWorkbenchService(mysql_client=mysql, orm_client=AuditClient())
        metadata = {
            "name": "notes",
            "columns": [{"name": "body", "generated": False}],
            "unique_keys": [],
        }
        with patch.object(service, "_table_metadata", return_value=metadata):
            with self.assertRaises(DatabaseWorkbenchWriteConfirmationRequired):
                service.update_rows("admin", True, "mysql", "notes", [], [], False, [{"body": "hello"}])
            result = service.update_rows("admin", True, "mysql", "notes", [], [], True, [{"body": "hello"}])

        self.assertEqual(result["affected_rows"], 1)
        self.assertEqual(mysql.operations[0][1][0][1], ("hello",))

    def test_mysql_completion_catalog_returns_bounded_prefix_matches(self):
        mysql = FakeClient([
            [{"object_name": "staff", "description": "员工信息"}],
            [{"column_name": "staff_id", "description": "员工编号"}, {"column_name": "staff_name", "description": "员工姓名"}],
        ])
        with patch("models.database_workbench.service.config.MYSQL_DATABASE", "jxai_test"):
            result = DatabaseWorkbenchService(mysql_client=mysql).completion_catalog("mysql", "sta")
        self.assertEqual(result["tables"], [{"name": "staff", "type": "表", "description": "员工信息"}])
        self.assertEqual(result["columns"], [{"name": "staff_id", "type": "字段", "description": "员工编号"}, {"name": "staff_name", "type": "字段", "description": "员工姓名"}])
        self.assertEqual(mysql.calls[0][1], ("jxai_test", "STA", "STA"))
        self.assertEqual(mysql.calls[1][1], ("jxai_test", "STA", "STA"))
        self.assertIn("TABLE_COMMENT AS description", mysql.calls[0][0])
        self.assertIn("MAX(C.COLUMN_COMMENT) AS description", mysql.calls[1][0])
        self.assertIn("LIMIT 12", mysql.calls[0][0])
        self.assertIn("LIMIT 12", mysql.calls[1][0])

    def test_completion_catalog_never_loads_all_columns_without_prefix(self):
        mysql = FakeClient([])
        result = DatabaseWorkbenchService(mysql_client=mysql).completion_catalog("mysql")
        self.assertEqual(result, {"database": "mysql", "tables": [], "columns": []})
        self.assertEqual(mysql.calls, [])

    def test_mysql_completion_catalog_filters_columns_to_qualified_table(self):
        mysql = FakeClient([[{"column_name": "staff_id", "description": "员工编号"}]])
        with patch("models.database_workbench.service.config.MYSQL_DATABASE", "jxai_test"):
            result = DatabaseWorkbenchService(mysql_client=mysql).completion_catalog("mysql", "id", table="staff")
        self.assertEqual(result["columns"], [{"name": "staff_id", "type": "字段", "description": "员工编号"}])
        self.assertEqual(mysql.calls[0][1], ("jxai_test", "ID", "ID", "STAFF"))
        self.assertIn("TABLE_NAME", mysql.calls[0][0])

    def test_mysql_completion_catalog_returns_bounded_columns_for_empty_prefix(self):
        mysql = FakeClient([[{"column_name": "staff_id", "description": "员工编号"}, {"column_name": "staff_name", "description": "员工姓名"}]])
        with patch("models.database_workbench.service.config.MYSQL_DATABASE", "jxai_test"):
            result = DatabaseWorkbenchService(mysql_client=mysql).completion_catalog("mysql", table="import_test")
        self.assertEqual([item["name"] for item in result["columns"]], ["staff_id", "staff_name"])
        self.assertEqual([item["description"] for item in result["columns"]], ["员工编号", "员工姓名"])
        self.assertEqual(mysql.calls[0][1], ("jxai_test", "IMPORT_TEST"))
        self.assertIn("LIMIT 12", mysql.calls[0][0])

    def test_oracle_completion_catalog_limits_table_and_column_suggestions(self):
        oracle = FakeClient([
            [{"object_name": "STAFF", "description": "员工信息"}],
            [{"column_name": "STAFF_ID", "description": "员工编号"}],
        ])
        result = DatabaseWorkbenchService(oracle_client=oracle).completion_catalog("oracle", "staff")
        self.assertEqual(result["tables"], [{"name": "STAFF", "type": "表", "description": "员工信息"}])
        self.assertEqual(result["columns"], [{"name": "STAFF_ID", "type": "字段", "description": "员工编号"}])
        self.assertEqual(oracle.calls[0][1], ("STAFF", "STAFF"))
        self.assertEqual(oracle.calls[1][1], ("STAFF", "STAFF"))
        self.assertIn("USER_TAB_COMMENTS", oracle.calls[0][0])
        self.assertIn("USER_COL_COMMENTS", oracle.calls[1][0])
        self.assertIn("ROWNUM <= 12", oracle.calls[0][0])
        self.assertIn("ROWNUM <= 12", oracle.calls[1][0])

    def test_tables_only_completion_does_not_query_column_metadata(self):
        mysql = FakeClient([[{"object_name": "staff"}]])
        with patch("models.database_workbench.service.config.MYSQL_DATABASE", "jxai_test"):
            result = DatabaseWorkbenchService(mysql_client=mysql).completion_catalog("mysql", "sta", tables_only=True)
        self.assertEqual(result["tables"], [{"name": "staff", "type": "表", "description": ""}])
        self.assertEqual(result["columns"], [])
        self.assertEqual(len(mysql.calls), 1)

    def test_oracle_completion_catalog_filters_columns_to_qualified_table(self):
        oracle = FakeClient([[{"column_name": "STAFF_ID", "description": "员工编号"}]])
        result = DatabaseWorkbenchService(oracle_client=oracle).completion_catalog("oracle", "id", table="staff")
        self.assertEqual(result["columns"], [{"name": "STAFF_ID", "type": "字段", "description": "员工编号"}])
        self.assertEqual(oracle.calls[0][1], ("ID", "ID", "STAFF"))
        self.assertIn("TABLE_NAME = :3", oracle.calls[0][0])

    def test_oracle_completion_catalog_returns_bounded_columns_for_empty_prefix(self):
        oracle = FakeClient([[{"column_name": "STAFF_ID", "description": "员工编号"}]])
        result = DatabaseWorkbenchService(oracle_client=oracle).completion_catalog("oracle", table="staff")
        self.assertEqual(result["columns"], [{"name": "STAFF_ID", "type": "字段", "description": "员工编号"}])
        self.assertEqual(oracle.calls[0][1], ("STAFF",))
        self.assertIn("TABLE_NAME = :1", oracle.calls[0][0])

    def test_completion_catalog_rejects_unbounded_or_non_identifier_prefixes(self):
        mysql = FakeClient([])
        result = DatabaseWorkbenchService(mysql_client=mysql).completion_catalog("mysql", "%")
        self.assertEqual(result, {"database": "mysql", "tables": [], "columns": []})
        self.assertEqual(mysql.calls, [])

    def test_ddl_requires_user_confirmation_before_execution(self):
        mysql = UpdateClient()
        audit = AuditClient()
        service = DatabaseWorkbenchService(mysql_client=mysql, orm_client=audit)
        metadata = {"name": "staff", "comment": "", "columns": [], "unique_keys": []}
        proposed = {"name": "staff", "comment": "Staff's table", "columns": []}
        with patch.object(service, "_table_metadata", return_value=metadata):
            with self.assertRaises(DatabaseWorkbenchWriteConfirmationRequired):
                service.apply_table_changes("admin", True, "mysql", "staff", proposed, False)
            self.assertEqual(mysql.calls, [])
            result = service.apply_table_changes("admin", True, "mysql", "staff", proposed, True)

        self.assertTrue(result["success"])
        self.assertEqual(mysql.calls[0][1], ("Staff's table",))
        self.assertNotIn("Staff's table", mysql.calls[0][0])

    def test_non_admin_write_paths_retain_metadata_validation(self):
        mysql = UpdateClient()
        service = DatabaseWorkbenchService(mysql_client=mysql, orm_client=AuditClient())

        with patch.object(service, '_table_metadata', return_value={"name": "staff", "columns": [], "unique_keys": []}):
            with self.assertRaises(DatabaseWorkbenchError):
                service.apply_table_changes("user", False, "mysql", "staff", {}, True)
            with self.assertRaises(DatabaseWorkbenchError):
                service.update_rows("user", False, "mysql", "staff", [], [], True)

        self.assertEqual(mysql.calls, [])
        self.assertEqual(mysql.operations, [])
