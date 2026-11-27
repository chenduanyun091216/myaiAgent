import unittest

from models.database_workbench.ai_sql_context import build_sql_messages, render_mschema
from models.database_workbench.vendor.mschema import MSchema


class AiSqlContextTest(unittest.TestCase):
    def test_real_upstream_serializer_is_used_without_database_access(self):
        objects = [{'name': 'staff', 'type': 'TABLE', 'comment': '员工', 'columns': [
            {'name': 'id', 'type': 'INT', 'nullable': False, 'comment': '编号'},
            {'name': 'gender', 'type': 'VARCHAR(80)', 'nullable': True, 'comment': '性别：男、女'},
        ], 'unique_keys': [{'primary': True, 'columns': ['id']}]}]
        text = render_mschema('mysql', objects, {'staff': {'gender': ['男', '女']}})
        self.assertIn('【DB_ID】 mysql', text)
        self.assertIn('# Table: staff, 员工', text)
        self.assertIn('(id:INT, 编号; NOT NULL, Primary Key)', text)
        self.assertIn('(gender:VARCHAR(80), 性别：男、女)', text)
        self.assertIn('["男", "女"]', text)
        self.assertIsInstance(MSchema().tables, dict)

    def test_foreign_keys_composites_unique_keys_and_long_values_are_preserved(self):
        objects = [
            {'name': 'child', 'columns': [{'name': 'a', 'type': 'VARCHAR(80)'}], 'unique_keys': [{'columns': ['a', 'b']}],
             'foreign_keys': [{'columns': ['a', 'b'], 'referenced_table': 'parent', 'referenced_columns': ['x', 'y']}]},
            {'name': 'parent', 'columns': []},
        ]
        text = render_mschema('oracle', objects, {'child': {'a': ['x' * 64]}})
        self.assertIn('child.a=parent.x', text)
        self.assertIn('child.b=parent.y', text)
        self.assertIn('UNIQUE child(a, b)', text)
        self.assertIn('x' * 64, text)
        with self.assertRaises(ValueError):
            render_mschema('mysql', [{'name': 'unsafe\nname', 'columns': []}])

    def test_vanna_non_agent_messages_keep_schema_separate_from_question(self):
        messages = build_sql_messages('只读规则', '各地市员工数统计', '结构', [
            {'question': '已确认的问题', 'sql': 'SELECT 1'},
        ])
        self.assertEqual([item['role'] for item in messages], ['system', 'user', 'assistant', 'user'])
        self.assertEqual(messages[-1]['content'], '各地市员工数统计')
        self.assertIn('结构', messages[0]['content'])
        self.assertNotIn('intermediate_sql', str(messages))
        with self.assertRaises(ValueError):
            build_sql_messages('规则', '问题', 'x' * 32000)
        messages = build_sql_messages('规则', '问题', 'x' * 31000, [{'question': 'x' * 2000, 'sql': 'SELECT 1'}])
        self.assertEqual([item['role'] for item in messages], ['system', 'user'])


if __name__ == '__main__':
    unittest.main()
