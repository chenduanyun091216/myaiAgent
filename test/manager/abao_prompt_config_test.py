import unittest

from models.manager.config import _FIELDS, _normalize_app_config
from models.wichat.abao import ABAO_BASE_PROMPTS, build_abao_messages, log_abao_prompt, resolve_abao_prompt
from views.manager_view import _public_app_config


class AbaoPromptConfigTest(unittest.TestCase):
    def test_bilingual_prompts_are_normalized_and_bounded(self):
        normalized = _normalize_app_config(dict(_FIELDS), {
            "abao_prompts": {"zh": "  中文规则  ", "en": "  English rules  "},
            "abao_prompt_language": "en",
            "abao_log_prompts": True,
        })
        self.assertEqual(normalized["abao_prompts"], {"zh": "中文规则", "en": "English rules"})
        self.assertEqual(normalized["abao_prompt_language"], "en")
        self.assertTrue(normalized["abao_log_prompts"])

        for prompts in (
            {"fr": "unsupported"},
            {"zh": ""},
            {"en": "x" * 16001},
        ):
            with self.assertRaises(ValueError):
                _normalize_app_config(dict(_FIELDS), {"abao_prompts": prompts})
        with self.assertRaises(ValueError):
            _normalize_app_config(dict(_FIELDS), {"abao_prompt_language": "fr"})

    def test_public_app_config_returns_both_defaults_and_applies_overrides(self):
        public = _public_app_config({"abao_prompts": {"en": "Custom English rules"}})
        self.assertEqual(public["abao_prompt_defaults"], ABAO_BASE_PROMPTS)
        self.assertEqual(public["abao_prompts"]["zh"], ABAO_BASE_PROMPTS["zh"])
        self.assertEqual(public["abao_prompts"]["en"], "Custom English rules")

    def test_active_prompt_language_uses_admin_selection_and_english_prompt_requires_chinese(self):
        self.assertEqual(resolve_abao_prompt("en", {"en": "Custom English rules"}), "Custom English rules")
        self.assertEqual(resolve_abao_prompt("zh", {}), ABAO_BASE_PROMPTS["zh"])
        self.assertIn("final response shown to the user in Simplified Chinese", ABAO_BASE_PROMPTS["en"])

    def test_abao_message_builder_accepts_configured_system_prompt_with_context(self):
        messages = build_abao_messages(
            [{"role": "user", "content": "question"}],
            profile="profile",
            knowledge_context="reference",
            system_prompt="configured prompt",
        )
        self.assertTrue(messages[0]["content"].startswith("configured prompt"))
        self.assertIn("reference", messages[0]["content"])
        self.assertIn("profile", messages[0]["content"])

    def test_prompt_logging_only_emits_when_enabled(self):
        messages = [{"role": "system", "content": "synthetic confidential text"}]
        with self.assertNoLogs("models.wichat.abao", level="INFO"):
            log_abao_prompt(messages, enabled=False)
        with self.assertLogs("models.wichat.abao", level="INFO") as captured:
            log_abao_prompt(messages, enabled=True)
        self.assertIn('messages=1', captured.output[0])
        self.assertIn('prompt_chars=27', captured.output[0])
        self.assertNotIn(messages[0]['content'], captured.output[0])


if __name__ == "__main__":
    unittest.main()
