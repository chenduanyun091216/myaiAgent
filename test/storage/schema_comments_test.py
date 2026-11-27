import re
import unittest
from unittest.mock import patch

from sqlalchemy.dialects.mysql import dialect
from sqlalchemy.schema import CreateTable

from models.storage.database import Base, _register_system_entities
from models.storage.schema_comments import (
    _alter_statement,
    _create_table_columns,
    _missing_comments,
    apply_system_comments,
    synchronize_system_comments,
)


class SystemSchemaCommentsTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        _register_system_entities()

    def test_all_registered_system_tables_and_columns_have_chinese_comments(self):
        apply_system_comments(Base.metadata)
        tables = [table for table in Base.metadata.tables.values() if table.name.startswith("jxai_")]
        self.assertIn("jxai_user_abao_notification", {table.name for table in tables})
        for table in tables:
            self.assertRegex(table.comment, r"[\u3400-\u9fff]")
            for column in table.columns:
                self.assertRegex(column.comment, r"[\u3400-\u9fff]", f"{table.name}.{column.name}")

    def test_existing_nonempty_comments_are_preserved(self):
        table_comment, columns = _missing_comments(
            "已有表说明",
            [
                {"name": "id", "comment": "已有字段说明"},
                {"name": "title", "comment": ""},
            ],
            "新的表说明",
            {"id": "记录编号", "title": "标题"},
        )
        self.assertIsNone(table_comment)
        self.assertEqual(columns, {"title": "标题"})

    def test_alter_uses_full_existing_column_definitions(self):
        create_sql = """CREATE TABLE `sample` (
          `key` varchar(255) NOT NULL,
          `id` bigint NOT NULL AUTO_INCREMENT,
          `name` varchar(40) NOT NULL DEFAULT 'a,b',
          `comment` text COMMENT '',
          PRIMARY KEY (`id`),
          UNIQUE KEY `uk_name` (`name`)
        ) ENGINE=InnoDB"""
        definitions = _create_table_columns(create_sql)
        self.assertEqual(set(definitions), {"key", "id", "name", "comment"})

        statement = _alter_statement(
            "sample",
            None,
            {"key": "配置键", "name": "名称", "comment": "备注"},
            create_sql,
            dialect(),
        )
        self.assertIn("ALTER TABLE `sample`", statement)
        self.assertIn("`key` varchar(255) NOT NULL COMMENT '配置键'", statement)
        self.assertIn("`name` varchar(40) NOT NULL DEFAULT 'a,b' COMMENT '名称'", statement)
        self.assertIn("`comment` text COMMENT '备注'", statement)
        self.assertNotIn("AUTO_INCREMENT COMMENT", statement)
        self.assertIsNone(_alter_statement("sample", None, {}, create_sql, dialect()))

    def test_new_tables_compile_with_mysql_table_and_field_comments(self):
        _register_system_entities()
        apply_system_comments(Base.metadata)
        ddl = str(CreateTable(Base.metadata.tables["jxai_user"]).compile(dialect=dialect()))
        self.assertTrue(re.search(r"COMMENT", ddl, re.IGNORECASE))
        self.assertIn("管理台用户账户", ddl)
        self.assertIn("COMMENT '用户名'", ddl)

    def test_startup_sync_generates_only_missing_comments(self):
        mysql_dialect = dialect()

        class Inspector:
            def get_table_names(self):
                return ["jxai_runtime_config"]

            def get_table_comment(self, _table_name):
                return {"text": ""}

            def get_columns(self, _table_name):
                return [{"name": "key", "comment": ""}]

        class Result:
            def first(self):
                return ("jxai_runtime_config", "CREATE TABLE `jxai_runtime_config` (`key` varchar(255) NOT NULL) ENGINE=InnoDB")

        class Connection:
            def __init__(self, statements):
                self.statements = statements
                self.dialect = mysql_dialect

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                return False

            def exec_driver_sql(self, statement):
                self.statements.append(statement)
                return Result()

        class Engine:
            dialect = mysql_dialect

            def __init__(self):
                self.url = type("Url", (), {"database": "test"})()
                self.statements = []

            def begin(self):
                return Connection(self.statements)

        engine = Engine()
        with patch("models.storage.schema_comments.inspect", return_value=Inspector()):
            result = synchronize_system_comments(engine, Base.metadata)

        self.assertEqual(result, {"tables_updated": 1, "columns_updated": 1})
        self.assertEqual(len(engine.statements), 2)
        self.assertIn("SHOW CREATE TABLE jxai_runtime_config", engine.statements[0])
        self.assertIn("COMMENT = '应用运行配置'", engine.statements[1])
        self.assertIn("MODIFY COLUMN `key` varchar(255) NOT NULL COMMENT '配置键'", engine.statements[1])


if __name__ == "__main__":
    unittest.main()
