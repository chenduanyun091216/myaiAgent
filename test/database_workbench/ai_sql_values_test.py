import unittest

from models.database_workbench.ai_sql import AiSqlService
from models.database_workbench.ai_sql_values import AiSqlValueSampler, validate_sampled_values
from models.database_workbench.service import DatabaseWorkbenchService
from test.database_workbench.ai_sql_test import FakeIndex, FakeLlmClient
from test.database_workbench.ai_sql_index_test import FakeRedis


class SampleSource:
    def __init__(self, values):
        self.values = values
        self.calls = []

    def ai_sql_column_values(self, database, table, column):
        self.calls.append((database, table, column))
        return self.values


@unittest.mock.patch("models.manager.config.get_app_config", new=lambda: {})
class AiSqlValuesTest(unittest.TestCase):
    def test_four_column_count_ignores_unused_retrieved_employee_tables(self):
        objects = [{
            'name': name, 'type': 'TABLE', 'comment': '员工表', 'columns': [
                {'name': 'city_name', 'type': 'VARCHAR(40)', 'comment': '地市'},
                {'name': 'gender', 'type': 'VARCHAR(8)', 'comment': '性别：男、女'},
            ],
        } for name in ('staff', 'staff_import', 'staff_view')]
        sql = "SELECT city_name AS 地市, COUNT(*) AS 员工数, SUM(CASE WHEN gender='男' THEN 1 ELSE 0 END) AS 男性员工数, SUM(CASE WHEN gender='女' THEN 1 ELSE 0 END) AS 女性员工数 FROM staff GROUP BY city_name"
        service, _, source = self.service(sql, [], objects)
        result = service.generate('mysql', '各地市员工数量统计，四列：地市、员工数，男性员工数，女性员工数')
        self.assertTrue(result['can_insert'])
        self.assertEqual(result['tables'], ['staff'])
        self.assertTrue(all(column != 'gender' for _database, _table, column in source.calls))

    def test_scope_resolution_rejects_real_ambiguity_and_checks_only_used_values(self):
        objects = [dict(self.objects[0], name=name) for name in ('staff', 'archive')]
        with self.assertRaisesRegex(ValueError, '所属表无法唯一确认'):
            validate_sampled_values('mysql', "SELECT COUNT(*) FROM staff s JOIN archive a ON s.gender=a.gender WHERE gender='男'", self.question, objects, {})
        with self.assertRaisesRegex(ValueError, '取值与已观察样本不一致'):
            validate_sampled_values('mysql', "SELECT COUNT(*) FROM staff WHERE gender='1'", self.question, objects, {'staff': {'gender': ['男', '女']}})

    def test_derived_aggregate_output_is_not_a_gender_literal(self):
        sql = "SELECT male_count FROM (SELECT COUNT(CASE WHEN gender='男' THEN 1 END) AS male_count FROM staff) p WHERE male_count > 0"
        validate_sampled_values('mysql', sql, self.question, self.objects, {'staff': {'gender': ['男', '女']}})

    def test_aliases_are_local_to_their_query_scope(self):
        objects = [
            {'name': 'staff', 'columns': [{'name': 'gender', 'comment': '性别：男、女'}]},
            {'name': 'archive', 'columns': [{'name': 'gender', 'comment': '性别：M、F'}]},
        ]
        sql = "SELECT (SELECT COUNT(*) FROM archive s WHERE s.gender='M') AS archived FROM staff s WHERE s.gender='男'"
        validate_sampled_values('mysql', sql, '统计', objects, {'staff': {'gender': ['男', '女']}, 'archive': {'gender': ['M', 'F']}})

    def test_cte_renamed_gender_still_rejects_fabricated_codes(self):
        sql = "WITH people AS (SELECT gender AS sex FROM staff) SELECT COUNT(*) FROM people WHERE sex='1'"
        with self.assertRaisesRegex(ValueError, '取值与已观察样本不一致'):
            validate_sampled_values('mysql', sql, self.question, self.objects, {'staff': {'gender': ['男', '女']}})

    def test_correlated_predicate_cannot_hide_its_outer_gender_source(self):
        sql = "SELECT (SELECT CASE WHEN gender='1' THEN 1 ELSE 0 END) FROM staff"
        with self.assertRaisesRegex(ValueError, '取值与已观察样本不一致'):
            validate_sampled_values('mysql', sql, self.question, self.objects, {'staff': {'gender': ['男', '女']}})

    def setUp(self):
        self.objects = [{
            'name': 'staff', 'type': 'TABLE', 'comment': '员工',
            'columns': [{'name': 'gender', 'type': 'VARCHAR(8)', 'comment': '性别', 'nullable': True}],
        }]
        self.question = '查一下男性和女性员工人数分别是多少'

    def service(self, sql, values, objects=None):
        source = SampleSource(values)
        llm = FakeLlmClient(sql)
        sampler = AiSqlValueSampler(source, FakeRedis())
        service = AiSqlService(index=FakeIndex(objects or self.objects), llm_client_provider=lambda: llm, value_sampler=sampler)
        return service, llm, source

    def test_observed_gender_values_reach_the_prompt_and_the_formatted_commented_sql(self):
        service, llm, source = self.service("SELECT COUNT(CASE WHEN gender = '男' THEN 1 END) AS 男性人数, COUNT(CASE WHEN gender = '女' THEN 1 END) AS 女性人数 FROM staff", ['男', '女'])
        result = service.generate('mysql', self.question)
        self.assertTrue(result['sql'].startswith('-- ' + self.question + '\nSELECT\n'))
        self.assertIn("gender = '男'", result['sql'])
        self.assertIn('COUNT(', result['sql'])
        self.assertTrue(result['sql'].endswith(';'))
        self.assertEqual(source.calls, [('mysql', 'staff', 'gender')])
        prompt = llm.calls[0]['messages'][0]['content']
        self.assertIn('["男", "女"]', prompt)
        self.assertIn('禁止把男性/女性擅自编码', prompt)

    def test_invented_codes_are_rejected_even_when_a_stale_comment_suggests_them(self):
        for comment in ('性别', '性别：1=男，2=女'):
            objects = [{**self.objects[0], 'columns': [{**self.objects[0]['columns'][0], 'comment': comment}]}]
            with self.subTest(comment=comment), self.assertRaisesRegex(ValueError, '取值与已观察样本不一致'):
                validate_sampled_values('mysql', "SELECT COUNT(CASE WHEN gender = '1' THEN 1 END) FROM staff", self.question, objects, {'staff': {'gender': ['男', '女']}})

    def test_explicit_comment_enums_skip_business_reads_and_reach_model_prompt(self):
        for comment in ('性别：男、女', '性别（男、女）', "性别: '男', '女'", '性别：男、女。'):
            objects = [{**self.objects[0], 'columns': [{**self.objects[0]['columns'][0], 'comment': comment}]}]
            service, llm, source = self.service("SELECT COUNT(CASE WHEN gender = '男' THEN 1 END) FROM staff", [], objects)
            with self.subTest(comment=comment):
                result = service.generate('mysql', self.question)
                self.assertTrue(result['can_insert'])
                self.assertIn('["男", "女"]', llm.calls[0]['messages'][0]['content'])
                self.assertEqual(source.calls, [])

    def test_explicit_code_mappings_in_comments_also_skip_sampling(self):
        objects = [{**self.objects[0], 'columns': [{**self.objects[0]['columns'][0], 'comment': '性别：1=男，2=女'}]}]
        service, _, source = self.service("SELECT COUNT(CASE WHEN gender = '1' THEN 1 END) FROM staff", [], objects)
        self.assertTrue(service.generate('mysql', self.question)['can_insert'])
        self.assertEqual(source.calls, [])

    def test_descriptive_prose_without_a_definite_enum_still_samples(self):
        objects = [{**self.objects[0], 'columns': [{**self.objects[0]['columns'][0], 'comment': '性别：可为男、女等'}]}]
        source = SampleSource(['男', '女'])
        AiSqlValueSampler(source, FakeRedis()).sample('mysql', self.question, objects)
        self.assertEqual(len(source.calls), 1)

    def test_updated_comment_values_take_priority_over_existing_sample_cache(self):
        source = SampleSource(['1', '2'])
        sampler = AiSqlValueSampler(source, FakeRedis())
        sampler.sample('mysql', self.question, self.objects)
        objects = [{**self.objects[0], 'columns': [{**self.objects[0]['columns'][0], 'comment': '性别：男、女'}]}]
        self.assertEqual(sampler.sample('mysql', self.question, objects)['staff']['gender'], ['男', '女'])
        self.assertEqual(len(source.calls), 1)

    def test_numeric_samples_without_a_mapping_are_not_assumed_to_mean_male_or_female(self):
        service, _, _ = self.service("SELECT COUNT(CASE WHEN gender = '1' THEN 1 END) FROM staff", [1, 2])
        result = service.generate('mysql', self.question)
        self.assertTrue(result['can_insert'])
        self.assertIn('数字编码没有业务映射依据', result['sql'])

    def test_simple_case_and_oracle_decode_cannot_bypass_value_validation(self):
        for sql in (
            "SELECT COUNT(CASE gender WHEN '1' THEN 1 END) FROM staff",
            "SELECT SUM(DECODE(gender, '1', 1, '2', 0)) FROM staff",
        ):
            service, _, _ = self.service(sql, ['男', '女'])
            with self.subTest(sql=sql):
                result = service.generate('oracle', self.question)
                self.assertTrue(result['can_insert'])
                self.assertIn('取值与已观察样本不一致', result['sql'])

    def test_oracle_case_insensitive_identifiers_are_still_checked(self):
        objects = [{**self.objects[0], 'name': 'STAFF', 'columns': [{'name': 'GENDER', 'type': 'VARCHAR2(8)', 'comment': '性别'}]}]
        service, _, _ = self.service("SELECT COUNT(CASE WHEN s.gender = '1' THEN 1 END) FROM staff s", ['男', '女'], objects)
        result = service.generate('oracle', self.question)
        self.assertTrue(result['can_insert'])
        self.assertIn('取值与已观察样本不一致', result['sql'])

    def test_sampling_is_limited_to_three_columns_and_sixteen_short_values_each(self):
        source = SampleSource([str(index) for index in range(40)])
        objects = [{**self.objects[0], 'name': f'staff_{index}'} for index in range(5)]
        result = AiSqlValueSampler(source, FakeRedis()).sample('mysql', self.question, objects)
        self.assertEqual(len(source.calls), 3)
        self.assertEqual(len(result), 3)
        self.assertTrue(all(len(fields['gender']) == 16 for fields in result.values()))

    def test_empty_samples_do_not_allow_fabricated_codes(self):
        service, _, _ = self.service("SELECT COUNT(CASE WHEN gender = '1' THEN 1 END) FROM staff", [])
        result = service.generate('mysql', self.question)
        self.assertTrue(result['can_insert'])
        self.assertIn('条件取值缺少依据', result['sql'])

    def test_multiline_questions_are_all_line_comments(self):
        service, _, _ = self.service('SELECT COUNT(*) FROM staff', [])
        result = service.generate('mysql', '员工人数？\nDROP TABLE staff;')
        self.assertTrue(result['sql'].startswith('-- 员工人数？\n-- DROP TABLE staff;\nSELECT\n'))

    def test_samples_are_cached_and_declared_enums_need_no_business_read(self):
        source = SampleSource(['男', '女'])
        redis = FakeRedis()
        sampler = AiSqlValueSampler(source, redis)
        sampler.sample('mysql', self.question, self.objects)
        sampler.sample('mysql', self.question, self.objects)
        self.assertEqual(len(source.calls), 1)
        keys = [key for key in redis.values if ':values:' in key]
        self.assertTrue(all(key in redis.expires for key in keys))
        enum_objects = [{**self.objects[0], 'columns': [{'name': 'gender', 'type': "enum('男','女')", 'comment': '性别'}]}]
        self.assertEqual(sampler.sample('mysql', self.question, enum_objects)['staff']['gender'], ['男', '女'])
        self.assertEqual(len(source.calls), 1)

    def test_source_queries_bound_scanned_rows_before_distinct_for_both_dialects(self):
        source = DatabaseWorkbenchService.__new__(DatabaseWorkbenchService)
        source.mysql_client = object()
        source.oracle_client = object()
        calls = []
        source._query = lambda client, sql, params, label: calls.append(sql) or [{'enum_value': '男'}]
        for database in ('mysql', 'oracle'):
            self.assertEqual(source.ai_sql_column_values(database, 'staff', 'gender'), ['男'])
        self.assertIn('(SELECT `gender` FROM `staff` LIMIT 256)', calls[0])
        self.assertIn('LIMIT 17', calls[0])
        self.assertIn('(SELECT "gender" FROM "staff" WHERE ROWNUM <= 256)', calls[1])
        self.assertTrue(calls[1].endswith('WHERE ROWNUM <= 17'))
        self.assertIn('LEFT(CAST(`gender` AS CHAR), 65)', calls[0])
        self.assertIn('SUBSTR("gender", 1, 65)', calls[1])

    def test_views_and_large_text_fields_are_not_sampled(self):
        source = SampleSource(['男', '女'])
        sampler = AiSqlValueSampler(source, FakeRedis())
        self.assertEqual(sampler.sample('mysql', self.question, [{**self.objects[0], 'type': 'VIEW'}]), {})
        objects = [{**self.objects[0], 'columns': [{**self.objects[0]['columns'][0], 'type': 'CLOB'}]}]
        self.assertEqual(sampler.sample('oracle', self.question, objects), {})
        self.assertEqual(source.calls, [])


if __name__ == '__main__':
    unittest.main()
