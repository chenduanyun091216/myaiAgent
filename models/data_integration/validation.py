"""数据集成策略的输入校验与标识符安全处理。"""

import re

_IDENTIFIER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_$]{0,63}$")
_TIME_RE = re.compile(r"^(?:[01]\d|2[0-3]):[0-5]\d(?::[0-5]\d)?$")
_FORBIDDEN_WHERE_RE = re.compile(r";|--|#|/\*|\*/|\x00")
_MUTATING_SQL_RE = re.compile(
    r"\b(?:insert|update|delete|drop|alter|create|truncate|replace|grant|revoke|call|load|merge)\b",
    re.IGNORECASE,
)
_MAX_INTERVAL_MINUTES = 7 * 24 * 60
_DATABASES = {"mysql"}


class DataIntegrationError(ValueError):
    """数据集成输入或表结构不符合要求。"""


def _normalize_database(value, label="数据库"):
    value = str(value or "").strip().lower()
    if value not in _DATABASES:
        raise DataIntegrationError(f"{label}只能选择 mysql")
    return value

def normalize_table(value, label="表名"):
    value = str(value or "").strip()
    parts = value.split(".")
    if len(parts) not in (1, 2) or not all(_IDENTIFIER_RE.fullmatch(part) for part in parts):
        raise DataIntegrationError(
            f"{label}必须以字母或下划线开头，只能包含字母、数字、下划线，可选模式名.表名"
        )
    return ".".join(parts)

def _normalize_where(value, label):
    value = str(value or "").strip()
    if value.lower().startswith("where "):
        value = value[6:].strip()
    if value and (_FORBIDDEN_WHERE_RE.search(value) or _MUTATING_SQL_RE.search(value)):
        raise DataIntegrationError(f"{label}必须是安全的 SQL 条件，不能包含多语句、注释或修改语句")
    return value or None

def _normalize_daily_time(value):
    value = str(value or "").strip()
    if not _TIME_RE.fullmatch(value):
        raise DataIntegrationError("执行时间必须是 HH:MM 或 HH:MM:SS")
    return value if len(value) == 8 else f"{value}:00"

def _normalize_month_day(value):
    try:
        month_day = int(value)
    except (TypeError, ValueError):
        raise DataIntegrationError("每月执行日期必须是 1 到 31 之间的整数")
    if not 1 <= month_day <= 31:
        raise DataIntegrationError("每月执行日期必须是 1 到 31 之间的整数")
    return month_day

def normalize_input(
    strategy_name,
    source_db,
    source_table,
    target_db,
    target_table,
    source_where=None,
    delete_before_write=False,
    delete_where=None,
    schedule_type="polling",
    poll_interval_minutes=60,
    daily_time=None,
    enabled=True,
    month_day=None,
):
    source_db = _normalize_database(source_db, "源数据库")
    target_db = _normalize_database(target_db, "目标数据库")
    source_table = normalize_table(source_table, "源表名")
    target_table = normalize_table(target_table, "目标表名")
    source_where = _normalize_where(source_where, "源表过滤条件")
    delete_where = _normalize_where(delete_where, "目标表删除条件")
    if isinstance(delete_before_write, str):
        delete_before_write = delete_before_write.strip().lower() in {"1", "true", "yes", "on"}
    if delete_where and not delete_before_write:
        raise DataIntegrationError("填写目标表删除条件前，请先启用执行前删除")
    strategy_name = str(strategy_name or "").strip() or f"{source_db}.{source_table} → {target_db}.{target_table}"
    if len(strategy_name) > 128:
        raise DataIntegrationError("策略名称不能超过 128 个字符")
    try:
        poll_interval_minutes = int(poll_interval_minutes)
    except (TypeError, ValueError):
        raise DataIntegrationError("轮询周期必须是整数分钟")
    if not 1 <= poll_interval_minutes <= _MAX_INTERVAL_MINUTES:
        raise DataIntegrationError("轮询周期必须在 1 到 10080 分钟之间")
    schedule_type = str(schedule_type or "polling").strip().lower()
    if schedule_type not in {"polling", "daily", "monthly"}:
        raise DataIntegrationError("调度方式只能是轮询、每天固定时间或每月固定日期")
    if schedule_type in {"daily", "monthly"}:
        daily_time = _normalize_daily_time(daily_time)
    else:
        daily_time = None
    month_day = _normalize_month_day(month_day) if schedule_type == "monthly" else None
    if isinstance(enabled, str):
        enabled = enabled.strip().lower() in {"1", "true", "yes", "on"}
    return {
        "strategy_name": strategy_name,
        "source_db": source_db,
        "source_table": source_table,
        "target_db": target_db,
        "target_table": target_table,
        "source_where": source_where,
        "delete_before_write": bool(delete_before_write),
        "delete_where": delete_where,
        "schedule_type": schedule_type,
        "poll_interval_minutes": poll_interval_minutes,
        "daily_time": daily_time,
        "month_day": month_day,
        "enabled": bool(enabled),
    }
