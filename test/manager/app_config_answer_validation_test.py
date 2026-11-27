from unittest.mock import patch

from models.manager import config as app_config_service


def test_answer_validation_config_defaults_off_and_can_be_enabled():
    key = "manager_chat_answer_validation_enabled"
    assert app_config_service._FIELDS[key] is False
    normalized = app_config_service._normalize_app_config(
        dict(app_config_service._FIELDS), {key: True}
    )
    assert normalized[key] is True


def test_legacy_saved_config_defaults_answer_validation_to_disabled():
    with patch.object(app_config_service, "_cache", {"ts": 0, "loaded_at": 0, "value": None}), patch.object(
        app_config_service, "load_setting", return_value={}
    ):
        assert app_config_service.get_app_config()["manager_chat_answer_validation_enabled"] is False
