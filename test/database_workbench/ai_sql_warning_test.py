import unittest
from unittest.mock import patch
from types import SimpleNamespace

from models.database_workbench.ai_sql import AiSqlService
from models.database_workbench.ai_sql_draft_cache import AiSqlDraftCache
from test.database_workbench.ai_sql_test import FakeIndex, FakeLlmClient
from test.database_workbench.ai_sql_index_test import FakeRedis


@unittest.mock.patch("models.manager.config.get_app_config", new=lambda: {})
class AiSqlWarningTest(unittest.TestCase):
    def setUp(self):
        self.objects = [{'name': 'staff', 'type': 'TABLE', 'comment': '员工表', 'columns': [
            {'name': 'gender', 'type': 'VARCHAR(8)', 'comment': '性别：男、女'},
            {'name': 'city_name', 'type': 'VARCHAR(40)', 'comment': '地市'},
        ], 'unique_keys': [], 'foreign_keys': []}]

    def generate(self, sql, **kwargs):
        return AiSqlService(index=FakeIndex(self.objects), llm_client_provider=lambda: FakeLlmClient(sql), value_sampler=SimpleNamespace(sample=lambda *_args: {'staff': {'gender': ['男', '女']}}), **kwargs).generate('mysql', '统计各地市的男女人数，按最合理口径生成')

    def test_uncertain_enum_becomes_a_comment_and_insertable_draft(self):
        result = self.generate("SELECT COUNT(CASE WHEN gender='1' THEN 1 END) FROM staff")
        self.assertTrue(result['can_insert'])
        self.assertFalse(result['validation']['valid'])
        self.assertTrue(result['warnings'])
        self.assertIn('-- 注意：', result['sql'])
        self.assertIn('SELECT', result['sql'])
        self.assertIsNone(result['clarification'])

    def test_exact_reported_error_does_not_abort_generation_or_become_executable_text(self):
        with patch('models.database_workbench.ai_sql.validate_sampled_values', side_effect=ValueError('枚举条件所属表无法唯一确认，请补充字段所属表\nDROP TABLE staff;')):
            result = self.generate('SELECT COUNT(*) FROM staff')
        self.assertTrue(result['can_insert'])
        self.assertIn('-- 注意：枚举条件所属表无法唯一确认', result['sql'])
        self.assertNotIn('\nDROP TABLE', result['sql'])

    def test_unknown_field_is_an_annotated_assumption(self):
        result = self.generate('SELECT guessed_city, COUNT(*) FROM staff GROUP BY guessed_city')
        self.assertTrue(result['can_insert'])
        self.assertIn('未确认的字段', result['sql'])

    def test_true_enum_source_ambiguity_and_undeclared_join_return_annotated_sql(self):
        self.objects.append(dict(self.objects[0], name='archive'))
        result = self.generate("SELECT COUNT(CASE WHEN gender='男' THEN 1 END) FROM staff s JOIN archive a ON s.city_name=a.city_name")
        self.assertTrue(result['can_insert'])
        self.assertIn('-- 注意：枚举条件所属表无法唯一确认，请补充字段所属表', result['sql'])

    def test_sampling_and_optional_examples_failure_do_not_abort_draft(self):
        sampler = SimpleNamespace(sample=lambda *_args: (_ for _ in ()).throw(RuntimeError('unavailable')))
        with patch('models.database_workbench.ai_sql.load_examples', side_effect=ValueError('bad config')):
            result = AiSqlService(index=FakeIndex(self.objects), llm_client_provider=lambda: FakeLlmClient('SELECT COUNT(*) FROM staff'), value_sampler=sampler).generate('mysql', '员工复杂统计口径')
        self.assertTrue(result['can_insert'])
        self.assertEqual(len(result['warnings']), 2)

    def test_clarification_comment_with_sql_is_preserved_without_retry(self):
        result = self.generate('-- CLARIFICATION: 暂按全量统计，请确认\nSELECT COUNT(*) FROM staff')
        self.assertTrue(result['can_insert'])
        self.assertIn('-- 注意：暂按全量统计，请确认', result['sql'])

    def test_model_assumption_comments_are_preserved(self):
        result = self.generate('-- 注意：暂按全量员工统计，未限定在职\nSELECT COUNT(*) FROM staff')
        self.assertIn('-- 注意：暂按全量员工统计，未限定在职', result['sql'])
        self.assertTrue(result['warnings'])

    def test_warning_outside_sql_fence_is_preserved_and_fence_is_removed(self):
        result = self.generate('-- 注意：暂按全量统计\n\n```sql\nSELECT COUNT(*) FROM staff\n```')
        self.assertTrue(result['can_insert'])
        self.assertIn('-- 注意：暂按全量统计', result['sql'])
        self.assertNotIn('```', result['sql'])
        with self.assertRaises(ValueError):
            self.generate('DELETE FROM staff;\n```sql\nSELECT COUNT(*) FROM staff\n```')

    def test_uncertain_drafts_are_not_cached_as_confirmed_answers(self):
        redis = FakeRedis()
        self.generate("SELECT COUNT(CASE WHEN gender='1' THEN 1 END) FROM staff", draft_cache=AiSqlDraftCache(lambda: redis))
        self.assertEqual(redis.values, {})

    def test_dangerous_sql_and_unavailable_tables_remain_blocked(self):
        for sql in ('DELETE FROM staff', 'SELECT SLEEP(1) FROM staff', 'SELECT * FROM staff FOR UPDATE', 'SELECT * FROM staff; DROP TABLE staff', 'SELECT * FROM forbidden_table'):
            with self.subTest(sql=sql), self.assertRaises(ValueError):
                self.generate(sql)

    def test_comment_only_clarification_is_retried_once_as_draft_generation(self):
        class Client(FakeLlmClient):
            def chat(self, **kwargs):
                self.content = '-- CLARIFICATION: 请确认统计期间' if not self.calls else 'SELECT COUNT(*) FROM staff'
                return super().chat(**kwargs)
        client = Client('')
        service = AiSqlService(index=FakeIndex(self.objects), llm_client_provider=lambda: client, value_sampler=SimpleNamespace(sample=lambda *_args: {}))
        result = service.generate('mysql', '统计员工的复杂口径')
        self.assertTrue(result['can_insert'])
        self.assertIn('-- 注意：请确认统计期间', result['sql'])
        self.assertEqual(len(client.calls), 2)

    def test_plain_text_question_is_also_retried_as_a_draft(self):
        client = FakeLlmClient('SELECT COUNT(*) FROM staff')
        original = client.chat
        def chat(**kwargs):
            response = original(**kwargs)
            if len(client.calls) == 1:
                response['data']['choices'][0]['message']['content'] = '请确认使用哪张员工表'
            return response
        client.chat = chat
        result = AiSqlService(index=FakeIndex(self.objects), llm_client_provider=lambda: client, value_sampler=SimpleNamespace(sample=lambda *_args: {})).generate('mysql', '员工复杂统计')
        self.assertTrue(result['can_insert'])
        self.assertIn('-- 注意：请确认使用哪张员工表', result['sql'])
        self.assertEqual(len(client.calls), 2)


if __name__ == '__main__':
    unittest.main()
