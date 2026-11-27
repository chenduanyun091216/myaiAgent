from models.chat.modes import resolve_request_modes


def test_request_modes_normalize_supported_values():
    assert resolve_request_modes(
        {"mode": " SEARCH ", "sql_mode": " AGENT "},
        default_mode="llm",
        default_sql_mode="toolkit",
    ) == ("search", "agent")


def test_request_modes_use_configured_defaults_when_missing_or_invalid():
    assert resolve_request_modes(
        {}, default_mode="search", default_sql_mode="agent",
    ) == ("search", "agent")
    assert resolve_request_modes(
        {"mode": "unknown", "sql_mode": "unknown"},
        default_mode="llm",
        default_sql_mode="toolkit",
    ) == ("llm", "toolkit")


def test_invalid_request_modes_keep_existing_config_fallback_values():
    assert resolve_request_modes(
        {"mode": "unknown", "sql_mode": "unknown"},
        default_mode="SEARCH",
        default_sql_mode="AGENT",
    ) == ("SEARCH", "AGENT")
