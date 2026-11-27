"""Request-level mode selection for session chat."""


def resolve_request_modes(data, *, default_mode, default_sql_mode):
    mode = str(data.get("mode") or default_mode).strip().lower()
    if mode not in ("llm", "search", "agent"):
        mode = "llm"
    return mode, "agent_nl2sql"
