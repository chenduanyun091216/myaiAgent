import unittest

from models.manager import config as app_config_service
from models.database_workbench.ai_sql_prompts import DEFAULT_AI_SQL_PROMPTS, DEFAULT_AI_SQL_PROMPTS_EN
from views.manager_view import _public_app_config


class AiSqlConfigTest(unittest.TestCase):
    def test_sqlai_settings_default_to_disabled_logging_and_accept_dialect_overrides(self):
        normalized = app_config_service._normalize_app_config(dict(app_config_service._FIELDS), {
            "database_workbench_ai_sql_prompts": {"mysql": "自定义 MySQL {top_k}"},
            "database_workbench_ai_sql_log_prompts": True,
            "agent_studio_chat_log_prompts": True,
        })

        self.assertIs(app_config_service._FIELDS["database_workbench_ai_sql_log_prompts"], False)
        self.assertIs(app_config_service._FIELDS["agent_studio_chat_log_prompts"], False)
        self.assertEqual(normalized["database_workbench_ai_sql_prompts"], {"mysql": "自定义 MySQL {top_k}"})
        self.assertIs(normalized["database_workbench_ai_sql_log_prompts"], True)
        self.assertIs(normalized["agent_studio_chat_log_prompts"], True)

    def test_sqlai_prompt_overrides_require_only_top_k_and_known_dialects(self):
        for prompts in (
            [],
            {"postgres": "未支持的数据库 {top_k}"},
            {"mysql": "缺少行数变量"},
            {"oracle": "未知变量 {schema} {top_k}"},
            {"mysql": "x" * 50001 + " {top_k}"},
        ):
            with self.subTest(prompts=prompts):
                with self.assertRaises(ValueError):
                    app_config_service._normalize_app_config(
                        dict(app_config_service._FIELDS), {"database_workbench_ai_sql_prompts": prompts}
                    )

    def test_public_app_config_resolves_both_sqlai_prompt_defaults_and_overrides(self):
        public = _public_app_config({"database_workbench_ai_sql_prompts": {"mysql": "My custom prompt {top_k}"}})

        self.assertEqual(public["database_workbench_ai_sql_prompt_defaults"], DEFAULT_AI_SQL_PROMPTS)
        self.assertEqual(public["database_workbench_ai_sql_prompt_defaults_en"], DEFAULT_AI_SQL_PROMPTS_EN)
        self.assertEqual(public["database_workbench_ai_sql_prompts"]["mysql"], "My custom prompt {top_k}")
        self.assertEqual(public["database_workbench_ai_sql_prompts"]["oracle"], DEFAULT_AI_SQL_PROMPTS["oracle"])
