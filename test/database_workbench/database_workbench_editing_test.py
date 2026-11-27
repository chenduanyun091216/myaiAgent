import unittest
from unittest.mock import Mock, patch

from models.database_workbench.service import DatabaseWorkbenchError, DatabaseWorkbenchService, DatabaseWorkbenchWriteConfirmationRequired


class DatabaseWorkbenchEditingTest(unittest.TestCase):
    def test_simple_single_table_projection_is_editable_candidate(self):
        target = DatabaseWorkbenchService._parse_editable_query(
            "mysql",
            "SELECT s.id, s.name AS display_name FROM staff s WHERE s.active = 1 ORDER BY s.id",
        )

        self.assertEqual(target["table"], "staff")
        self.assertEqual(
            target["columns"],
            [
                {"result_name": "id", "source_name": "id"},
                {"result_name": "display_name", "source_name": "name"},
            ],
        )

    def test_star_projection_is_deferred_until_result_columns_are_known(self):
        target = DatabaseWorkbenchService._parse_editable_query("mysql", "SELECT * FROM staff")

        self.assertEqual(target, {"table": "staff", "schema": None, "columns": None})

    def test_joins_aggregates_and_expressions_are_not_editable_candidates(self):
        queries = (
            "SELECT s.id, o.name FROM staff s JOIN org o ON o.id = s.org_id",
            "SELECT COUNT(*) AS total FROM staff",
            "SELECT id + 1 AS next_id FROM staff",
            "SELECT DISTINCT id FROM staff",
        )
        for sql in queries:
            with self.subTest(sql=sql):
                self.assertIsNone(DatabaseWorkbenchService._parse_editable_query("mysql", sql))

    def test_row_update_sql_quotes_identifiers_and_binds_values(self):
        sql, params, preview = DatabaseWorkbenchService._build_row_update(
            "mysql",
            "staff",
            ["staff_id"],
            {"staff_id": 8},
            [{"column": "display_name", "original": "A", "value": "B' OR 1=1 --"}],
        )

        self.assertIn("`staff`", sql)
        self.assertIn("`display_name` = %s", sql)
        self.assertNotIn("B' OR 1=1", sql)
        self.assertEqual(params, ("B' OR 1=1 --", 8, "A"))
        self.assertIn("B'' OR 1=1 --", preview)

    def test_invalid_column_type_is_rejected_before_ddl_is_built(self):
        current = {"name": "staff", "comment": "", "columns": []}
        proposed = {
            "name": "staff",
            "comment": "",
            "columns": [{"original_name": None, "name": "payload", "type": "TEXT); DROP TABLE staff; --"}],
        }

        with self.assertRaises(DatabaseWorkbenchError):
            DatabaseWorkbenchService._build_table_ddl_plan("mysql", current, proposed)

    def test_table_ddl_preview_quotes_comment_and_dropped_column(self):
        current = {
            "name": "staff",
            "comment": "old",
            "columns": [
                {"name": "staff_id", "type": "INT", "nullable": False, "default": None, "comment": "", "auto_increment": True},
                {"name": "obsolete", "type": "VARCHAR(12)", "nullable": True, "default": None, "comment": "", "auto_increment": False},
            ],
        }
        proposed = {
            "name": "staff_archive",
            "comment": "owner's table",
            "columns": [
                {"original_name": "staff_id", "name": "staff_id", "type": "INT", "nullable": False, "default": None, "comment": "", "auto_increment": True},
                {"original_name": "obsolete", "deleted": True},
            ],
        }

        plan = DatabaseWorkbenchService._build_table_ddl_plan("mysql", current, proposed)
        preview = "\n".join(item["preview"] for item in plan)

        self.assertIn("RENAME TO `staff_archive`", preview)
        self.assertIn("owner''s table", preview)
        self.assertIn("DROP COLUMN `obsolete`", preview)

    def test_table_ddl_rejects_direct_drop_or_rename_of_unique_key_column(self):
        current = {
            "name": "staff",
            "comment": "",
            "columns": [
                {"name": "staff_id", "type": "INT", "nullable": False, "default": None, "comment": "", "auto_increment": False},
                {"name": "name", "type": "VARCHAR(20)", "nullable": True, "default": None, "comment": "", "auto_increment": False},
            ],
            "unique_keys": [{"name": "PRIMARY", "primary": True, "columns": ["staff_id"]}],
        }
        dropped = {"name": "staff", "comment": "", "columns": [{"original_name": "staff_id", "deleted": True}, {"original_name": "name", "name": "name", "type": "VARCHAR(20)"}]}
        renamed = {"name": "staff", "comment": "", "columns": [{"original_name": "staff_id", "name": "id", "type": "INT"}, {"original_name": "name", "name": "name", "type": "VARCHAR(20)"}]}

        for proposed in (dropped, renamed):
            with self.subTest(proposed=proposed), self.assertRaisesRegex(DatabaseWorkbenchError, "主键或唯一键"):
                DatabaseWorkbenchService._build_table_ddl_plan("mysql", current, proposed)


    def test_mysql_functional_unique_index_is_not_treated_as_partial_key(self):
        keys = DatabaseWorkbenchService._mysql_key_sets([
            {"index_name": "uq_staff", "column_name": "name", "key_position": 1},
            {"index_name": "uq_staff", "column_name": None, "key_position": 2},
            {"index_name": "uq_id", "column_name": "staff_id", "key_position": 1},
        ])

        self.assertEqual([item["name"] for item in keys], ["uq_id"])

    def test_existing_database_type_can_be_kept_when_only_comment_changes(self):
        current = {
            "name": "staff",
            "comment": "",
            "columns": [
                {"name": "kind", "type": "enum('a','b')", "nullable": False, "default": None, "comment": "old", "auto_increment": False},
            ],
        }
        proposed = {
            "name": "staff",
            "comment": "",
            "columns": [
                {"original_name": "kind", "name": "kind", "type": "enum('a','b')", "nullable": False, "default": None, "comment": "new"},
            ],
        }

        plan = DatabaseWorkbenchService._build_table_ddl_plan("mysql", current, proposed)

        self.assertIn("CHANGE COLUMN `kind` `kind` enum('a','b')", plan[0]["sql"])

    def test_empty_default_value_does_not_generate_a_noop_column_change(self):
        current = {
            "name": "staff",
            "comment": "",
            "columns": [
                {"name": "name", "type": "VARCHAR(20)", "nullable": True, "default": None, "comment": "", "auto_increment": False},
            ],
        }
        proposed = {
            "name": "staff",
            "comment": "",
            "columns": [
                {"original_name": "name", "name": "name", "type": "VARCHAR(20)", "nullable": True, "default": "", "comment": "", "auto_increment": False},
            ],
        }

        self.assertEqual(DatabaseWorkbenchService._build_table_ddl_plan("mysql", current, proposed), [])

    def test_mysql_column_change_preserves_on_update_and_invisible_attributes(self):
        current = {
            "name": "staff",
            "comment": "",
            "columns": [
                {
                    "name": "updated_at", "type": "timestamp", "nullable": False,
                    "default": "CURRENT_TIMESTAMP", "comment": "old", "auto_increment": False,
                    "on_update": "CURRENT_TIMESTAMP", "invisible": True,
                },
            ],
        }
        proposed = {
            "name": "staff",
            "comment": "",
            "columns": [
                {
                    "original_name": "updated_at", "name": "updated_at", "type": "timestamp",
                    "nullable": False, "default": "CURRENT_TIMESTAMP", "comment": "new",
                    "auto_increment": False, "on_update": "CURRENT_TIMESTAMP", "invisible": True,
                },
            ],
        }

        plan = DatabaseWorkbenchService._build_table_ddl_plan("mysql", current, proposed)

        self.assertIn("ON UPDATE CURRENT_TIMESTAMP", plan[0]["sql"])
        self.assertIn("INVISIBLE", plan[0]["sql"])

    def test_mysql_empty_string_default_is_visible_and_preserved(self):
        current = {
            "name": "staff",
            "comment": "",
            "columns": [
                {"name": "nickname", "type": "VARCHAR(20)", "nullable": True, "default": "", "comment": "", "auto_increment": False},
            ],
        }
        unchanged = {
            "name": "staff",
            "comment": "",
            "columns": [
                {"original_name": "nickname", "name": "nickname", "type": "VARCHAR(20)", "nullable": True, "default": "''", "comment": "", "auto_increment": False},
            ],
        }
        changed_comment = {
            "name": "staff",
            "comment": "",
            "columns": [
                {"original_name": "nickname", "name": "nickname", "type": "VARCHAR(20)", "nullable": True, "default": "''", "comment": "Nickname", "auto_increment": False},
            ],
        }

        self.assertEqual(DatabaseWorkbenchService._build_table_ddl_plan("mysql", current, unchanged), [])
        self.assertIn("DEFAULT ''", DatabaseWorkbenchService._build_table_ddl_plan("mysql", current, changed_comment)[0]["sql"])

    def test_text_default_named_current_timestamp_is_quoted_as_text(self):
        sql = DatabaseWorkbenchService._column_sql(
            "mysql", {"name": "label", "type": "VARCHAR(30)", "nullable": True, "default": "CURRENT_TIMESTAMP"}
        )

        self.assertIn("DEFAULT 'CURRENT_TIMESTAMP'", sql)






    def test_mysql_text_row_update_uses_null_safe_comparison(self):
        sql, params, _ = DatabaseWorkbenchService._build_row_update(
            "mysql", "notes", ["id"], {"id": 8},
            [{"column": "body", "type": "LONGTEXT", "original": None, "value": "new"}],
        )

        self.assertIn("BINARY `body` <=> BINARY %s", sql)
        self.assertEqual(params, ("new", 8, None))

        numeric_sql, numeric_params, _ = DatabaseWorkbenchService._build_row_update(
            "mysql", "notes", ["id"], {"id": 8},
            [{"column": "count", "type": "INT", "original": 1, "value": 2}],
        )
        self.assertIn("`count` <=> %s", numeric_sql)
        self.assertNotIn("BINARY", numeric_sql)
        self.assertEqual(numeric_params, (2, 8, 1))


if __name__ == "__main__":
    unittest.main()


class DatabaseWorkbenchSchemaPermissionTest(unittest.TestCase):
    def test_non_admin_schema_change_requires_confirmation_before_execution(self):
        service = DatabaseWorkbenchService()
        client = Mock(last_error=None)
        plan = [{"sql": "ALTER TABLE `staff` ADD COLUMN `note` TEXT", "params": (), "preview": "ALTER TABLE `staff` ADD COLUMN `note` TEXT"}]
        with patch.object(service, '_table_metadata', return_value={}), \
             patch.object(service, '_build_table_ddl_plan', return_value=plan), \
             patch.object(service, '_client', return_value=client), \
             patch.object(service, '_audit') as audit:
            with self.assertRaises(DatabaseWorkbenchWriteConfirmationRequired) as raised:
                service.apply_table_changes('alice', False, 'mysql', 'staff', {}, False)
            self.assertIn('ADD COLUMN', raised.exception.sql)
            client.execute_update.assert_not_called()
            result = service.apply_table_changes('alice', False, 'mysql', 'staff', {}, True)
            self.assertEqual(result['affected_statements'], 1)
            client.execute_update.assert_called_once_with(plan[0]['sql'], None)
            self.assertEqual(audit.call_args.args[0], 'alice')
            self.assertTrue(audit.call_args.args[5])

    def test_non_admin_no_change_executes_no_ddl(self):
        service = DatabaseWorkbenchService()
        with patch.object(service, '_table_metadata', return_value={}), \
             patch.object(service, '_build_table_ddl_plan', return_value=[]), \
             patch.object(service, '_client') as client:
            result = service.apply_table_changes('alice', False, 'mysql', 'staff', {}, False)
            self.assertEqual(result['affected_statements'], 0)
            client.assert_not_called()

    def test_mysql_schema_plan_adds_primary_index_and_constraints(self):
        current = {
            "name": "staff", "comment": "", "columns": [
                {"name": "id", "type": "INT", "nullable": False},
                {"name": "org_id", "type": "INT", "nullable": False},
                {"name": "age", "type": "INT", "nullable": True},
            ],
            "unique_keys": [], "indexes": [], "constraints": [],
        }
        proposed = {
            "name": "staff", "comment": "", "columns": [
                {"original_name": name, "name": name, "type": column_type, "nullable": nullable}
                for name, column_type, nullable in (("id", "INT", False), ("org_id", "INT", False), ("age", "INT", True))
            ],
            "add_indexes": [{"name": "ix_staff_age", "columns": ["age"], "unique": False}],
            "add_constraints": [
                {"kind": "primary", "columns": ["id"]},
                {"kind": "unique", "name": "uq_staff_org", "columns": ["org_id"]},
                {"kind": "check", "name": "ck_staff_age", "expression": "age >= 0"},
                {"kind": "foreign_key", "name": "fk_staff_org", "columns": ["org_id"], "references_table": "org", "references_columns": ["id"]},
            ],
        }
        references = {"org": {"name": "org", "columns": [{"name": "id"}], "unique_keys": [{"columns": ["id"]}]}}

        plan = DatabaseWorkbenchService._build_table_ddl_plan("mysql", current, proposed, references)
        sql = "\n".join(item["sql"] for item in plan)

        self.assertIn("ALTER TABLE `staff` ADD PRIMARY KEY (`id`)", sql)
        self.assertIn("CREATE INDEX `ix_staff_age` ON `staff` (`age`)", sql)
        self.assertIn("ADD CONSTRAINT `uq_staff_org` UNIQUE (`org_id`)", sql)
        self.assertIn("CHECK (`age` >= 0)", sql)
        self.assertIn("REFERENCES `org` (`id`)", sql)



    def test_check_constraint_expression_rejects_functions_and_unknown_columns(self):
        for expression in ("SLEEP(1) = 0", "unknown_column > 0", "age > 0; DROP TABLE staff", "age > 0 -- comment", "age > 0 /* comment */", "age > " + chr(39)):
            with self.subTest(expression=expression), self.assertRaises(DatabaseWorkbenchError):
                DatabaseWorkbenchService._build_check_expression(
                    "mysql", expression, [{"name": "age"}],
                )

    def test_check_constraint_expression_keeps_comment_markers_inside_string_values(self):
        expression = DatabaseWorkbenchService._build_check_expression(
            "mysql", "name <> 'x--y/*z*/'", [{"name": "name"}],
        )
        self.assertEqual(expression, "`name` <> 'x--y/*z*/'")

    def test_schema_plan_rejects_duplicate_primary_missing_columns_and_non_unique_fk_target(self):
        current = {
            "name": "staff", "comment": "", "columns": [{"name": "id", "type": "INT", "nullable": False}],
            "unique_keys": [{"name": "PRIMARY", "primary": True, "columns": ["id"]}], "indexes": [], "constraints": [],
        }
        columns = [{"original_name": "id", "name": "id", "type": "INT", "nullable": False}]
        for constraint, refs in (
            ({"kind": "primary", "columns": ["id"]}, {}),
            ({"kind": "unique", "name": "uq_missing", "columns": ["missing"]}, {}),
            ({"kind": "foreign_key", "name": "fk_staff", "columns": ["id"], "references_table": "org", "references_columns": ["id"]}, {"org": {"name": "org", "columns": [{"name": "id"}], "unique_keys": []}}),
        ):
            proposed = {"name": "staff", "comment": "", "columns": columns, "add_constraints": [constraint]}
            with self.subTest(constraint=constraint), self.assertRaises(DatabaseWorkbenchError):
                DatabaseWorkbenchService._build_table_ddl_plan("mysql", current, proposed, refs)

    def test_constraint_ddl_stays_behind_existing_write_confirmation(self):
        service = DatabaseWorkbenchService()
        client = Mock(last_error=None)
        metadata = {
            "name": "staff", "comment": "", "columns": [{"name": "id", "type": "INT", "nullable": False}],
            "unique_keys": [], "indexes": [], "constraints": [],
        }
        proposed = {
            "name": "staff", "comment": "", "columns": [{"original_name": "id", "name": "id", "type": "INT", "nullable": False}],
            "add_indexes": [{"name": "ix_staff_id", "columns": ["id"], "unique": False}],
        }
        with patch.object(service, "_table_metadata", return_value=metadata), patch.object(service, "_client", return_value=client), patch.object(service, "_audit"):
            with self.assertRaises(DatabaseWorkbenchWriteConfirmationRequired):
                service.apply_table_changes("alice", False, "mysql", "staff", proposed, False)
            client.execute_update.assert_not_called()
            result = service.apply_table_changes("alice", False, "mysql", "staff", proposed, True)
        self.assertEqual(result["affected_statements"], 1)
        client.execute_update.assert_called_once_with("CREATE INDEX `ix_staff_id` ON `staff` (`id`)", None)
