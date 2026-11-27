from unittest.mock import patch

from agent.agent_studio import service as agent_studio_service
from models.manager import config as app_config_service
from agent.agent_studio.prompts import (
    DEFAULT_WORK_CHAT_PROMPT,
    DEFAULT_WORK_CHAT_PROMPT_EN,
    WORK_CHAT_RUNTIME_PROTOCOL_EN,
)
from views.manager_view import _public_app_config


def test_agent_studio_application_defaults_are_validated_and_prompt_is_bounded():
    engine_key = "agent_studio_default_engine"
    prompt_key = "agent_studio_chat_prompt"

    assert app_config_service._FIELDS[engine_key] in {"agent", "chat"}
    assert app_config_service._FIELDS["agent_studio_chat_prompt_language"] == "zh"
    normalized = app_config_service._normalize_app_config(
        dict(app_config_service._FIELDS),
        {engine_key: "chat", prompt_key: "  先分析已有实现，再按要求修改。  "},
    )

    assert normalized[engine_key] == "chat"
    assert normalized[prompt_key] == "先分析已有实现，再按要求修改。"
    assert normalized["agent_studio_chat_prompt_language"] == "zh"

    for patch_value in (
        {engine_key: "tool"},
        {prompt_key: "x" * 16001},
        {"agent_studio_chat_prompt_language": "fr"},
    ):
        try:
            app_config_service._normalize_app_config(dict(app_config_service._FIELDS), patch_value)
        except ValueError:
            continue
        raise AssertionError(f"expected invalid Agent Studio app config to fail: {list(patch_value)}")


def test_agent_studio_default_engine_uses_application_setting_and_keeps_environment_fallback():
    with patch("models.manager.config.get_app_config", return_value={"agent_studio_default_engine": "chat"}):
        assert agent_studio_service.get_default_runtime_engine() == "chat"
        agent = agent_studio_service.normalize_agent_data({"name": "新智能体", "instructions": "直接回答"})
        assert agent["runtime_engine"] == "chat"

    with patch("models.manager.config.get_app_config", return_value={"agent_studio_default_engine": "invalid"}), patch.object(
        agent_studio_service.config, "AGENT_STUDIO_DEFAULT_ENGINE", "agent"
    ):
        assert agent_studio_service.get_default_runtime_engine() == "agent"


def test_public_app_config_resolves_the_work_chat_prompt_default():
    public = _public_app_config({"agent_studio_chat_prompt": ""})
    assert public["agent_studio_chat_prompt_default"] == DEFAULT_WORK_CHAT_PROMPT
    assert public["agent_studio_chat_prompt_default_en"] == DEFAULT_WORK_CHAT_PROMPT_EN
    assert public["agent_studio_chat_prompt"] == DEFAULT_WORK_CHAT_PROMPT
    assert public["agent_studio_chat_prompt_language"] == "zh"

    public = _public_app_config({"agent_studio_chat_prompt": "自定义工作方式"})
    assert public["agent_studio_chat_prompt"] == "自定义工作方式"


def test_english_work_chat_defaults_keep_sentence_spacing():
    assert "do not call functions or tools" in DEFAULT_WORK_CHAT_PROMPT_EN
    assert '{"answer":"Brief reply","changes":[operations]}' in DEFAULT_WORK_CHAT_PROMPT_EN
    assert "must be written in Chinese" in DEFAULT_WORK_CHAT_PROMPT_EN
    assert "text files. The answer field" in WORK_CHAT_RUNTIME_PROTOCOL_EN
    assert "processing may use any language. When the user" in WORK_CHAT_RUNTIME_PROTOCOL_EN
    assert "answer field shown to the user must be written in Chinese" in WORK_CHAT_RUNTIME_PROTOCOL_EN



if __name__ == "__main__":
    test_agent_studio_application_defaults_are_validated_and_prompt_is_bounded()
    test_agent_studio_default_engine_uses_application_setting_and_keeps_environment_fallback()
    test_public_app_config_resolves_the_work_chat_prompt_default()
    test_english_work_chat_defaults_keep_sentence_spacing()
    print("PASS Agent Studio application settings validation")
