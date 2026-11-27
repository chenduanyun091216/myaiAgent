import json
import tempfile
import unittest
from pathlib import Path

from models.database_workbench.ai_sql_examples import load_examples
from models.database_workbench.ai_sql_index import AiSqlSchemaIndex


class AiSqlExamplesTest(unittest.TestCase):
    def test_examples_require_connection_and_dialect_and_similarity(self):
        with tempfile.TemporaryDirectory(prefix='aisql-examples-') as folder:
            path = Path(folder) / 'examples.json'
            example = {'database': 'mysql', 'connection_id': AiSqlSchemaIndex._connection_identity('mysql'),
                       'question': '各地市员工数统计', 'sql': 'SELECT city, COUNT(*) FROM staff GROUP BY city'}
            path.write_text(json.dumps([example, dict(example, database='oracle'), dict(example, connection_id='other')]))
            self.assertEqual(load_examples(str(path), 'mysql', '各地市员工数量统计'), [example])
            self.assertEqual(load_examples(str(path), 'mysql', '订单总金额'), [])

    def test_invalid_or_oversized_config_is_rejected_without_logging_contents(self):
        with tempfile.TemporaryDirectory(prefix='aisql-examples-') as folder:
            path = Path(folder) / 'examples.json'
            for text in ('{}', '[1]', 'invalid json', 'x' * 524289):
                path.write_text(text)
                with self.assertRaisesRegex(ValueError, '示例配置'):
                    load_examples(str(path), 'mysql', '问题')
        self.assertEqual(load_examples('', 'mysql', '问题'), [])
