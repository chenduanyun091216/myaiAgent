import json
import unittest
from unittest.mock import patch

from agent.agent_studio.work_runtime import _review_empty_chat_result, run_work_agent


class PlainChatClient:
    model = "test-model"

    def chat(self, messages, **kwargs):
        return {"success": True, "data": {"choices": [{"message": {"content": json.dumps({
            "answer": "已创建 note.md。",
            "changes": [{"path": "note.md", "content": "new"}],
        }, ensure_ascii=False)}}]}}


class WorkChatPromptLoggingTest(unittest.TestCase):
    def _run_with_prompt_logging(self, enabled):
        with patch("agent.agent_studio.work_runtime.get_llm_client", return_value=PlainChatClient()), patch(
            "models.manager.config.get_app_config", return_value={"agent_studio_chat_log_prompts": enabled}
        ), self.assertLogs("agent.agent_studio.work_runtime", level="INFO") as captured:
            run_work_agent(
                {"runtime_engine": "chat"},
                [{"role": "user", "content": "PRIVATE_CHAT_PROMPT_SENTINEL"}],
                {},
                request_id="prompt-log-test",
            )
        return "\n".join(captured.output)

    def test_chat_prompt_logging_is_opt_in(self):
        disabled_logs = self._run_with_prompt_logging(False)
        enabled_logs = self._run_with_prompt_logging(True)

        self.assertNotIn("PRIVATE_CHAT_PROMPT_SENTINEL", disabled_logs)
        self.assertIn("PRIVATE_CHAT_PROMPT_SENTINEL", enabled_logs)

    def test_chat_review_prompt_is_logged_when_enabled(self):
        class ReviewClient:
            def chat(self, messages, **kwargs):
                return {"success": True, "data": {"choices": [{"message": {
                    "content": '{"verdict":"answer_complete"}',
                }}]}}

        review_messages = [{"role": "user", "content": "PRIVATE_REVIEW_PROMPT_SENTINEL"}]
        with patch("agent.agent_studio.work_runtime.budget_settings", return_value=(100, 32)), patch(
            "agent.agent_studio.work_runtime.fit_context", return_value=(review_messages, {}, {})
        ), self.assertLogs("agent.agent_studio.work_runtime", level="INFO") as captured:
            _review_empty_chat_result(
                ReviewClient(), [], {}, "candidate", request_id="review-prompt-log-test", log_prompts=True
            )

        self.assertIn("PRIVATE_REVIEW_PROMPT_SENTINEL", "\n".join(captured.output))
