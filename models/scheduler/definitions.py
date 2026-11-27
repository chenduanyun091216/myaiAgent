"""定时任务的调度规则、输入校验与序列化基础函数。"""

import calendar
import json
import re
from datetime import datetime, timedelta
from urllib.parse import urlsplit

_TASK_TYPES = ("sql", "workflow", "http", "python")
_SCHEDULE_TYPES = ("interval", "daily", "weekly", "monthly", "cron")
_SQL_MODES = ("auto", "query", "update")
_HTTP_METHODS = ("GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS")
_INTERVAL_UNITS = {"second": (1, "秒"), "minute": (60, "分钟"), "hour": (3600, "小时"), "day": (86400, "天")}
_WEEKDAY_NAMES = ("周一", "周二", "周三", "周四", "周五", "周六", "周日")
_MIN_INTERVAL_SECONDS = 10
_MAX_INTERVAL_SECONDS = 30 * 24 * 3600
_MAX_TIMEOUT_SECONDS = 3600
_MAX_RETRY_TIMES = 5
_MAX_RETRY_INTERVAL_SECONDS = 600
_MAX_SQL_CHARS = 20000
_MAX_PYTHON_CODE_CHARS = 50000
_TIME_RE = re.compile(r"^(\d{1,2}):(\d{1,2})$")
_CRON_FIELD_RE = re.compile(r"^(\*|\d+)(?:-(\d+))?(?:/(\d+))?$")
_CRON_FIELDS = (
    ("分钟", 0, 59),
    ("小时", 0, 23),
    ("日", 1, 31),
    ("月", 1, 12),
    ("星期", 0, 7),
)


class SchedulerError(ValueError):
    """调度任务的配置或执行不符合要求。"""


def _json_value(value):
    """把数据库取出的值转成可以 json.dumps 的类型。"""
    if value is None or isinstance(value, (str, int, float, bool)):
        return value
    if isinstance(value, datetime):
        return value.isoformat(sep=" ")
    if isinstance(value, (list, tuple)):
        return [_json_value(item) for item in value]
    if isinstance(value, dict):
        return {str(key): _json_value(item) for key, item in value.items()}
    return str(value)


def _normalize_time(value, label="执行时间"):
    match = _TIME_RE.fullmatch(str(value or "").strip())
    if not match:
        raise SchedulerError(f"{label}必须是 HH:MM")
    hour, minute = int(match.group(1)), int(match.group(2))
    if hour > 23 or minute > 59:
        raise SchedulerError(f"{label}必须是 00:00 到 23:59 之间的时间")
    return f"{hour:02d}:{minute:02d}"

def normalize_schedule(schedule_type, schedule):
    """校验并归一化调度参数；返回值只保留当前定时方式需要的字段。"""
    schedule_type = str(schedule_type or "").strip().lower()
    if schedule_type not in _SCHEDULE_TYPES:
        raise SchedulerError("定时方式只能是固定间隔、每天、每周、每月或 Cron 表达式")
    data = schedule if isinstance(schedule, dict) else {}
    if schedule_type == "interval":
        try:
            value = int(data.get("interval_value"))
        except (TypeError, ValueError):
            raise SchedulerError("间隔时长必须是整数")
        unit = str(data.get("interval_unit", "minute")).strip().lower()
        if unit not in _INTERVAL_UNITS:
            raise SchedulerError("间隔单位只能是秒、分钟、小时或天")
        seconds = value * _INTERVAL_UNITS[unit][0]
        if seconds < _MIN_INTERVAL_SECONDS or seconds > _MAX_INTERVAL_SECONDS:
            raise SchedulerError("间隔时长必须在 10 秒到 30 天之间")
        return {"interval_value": value, "interval_unit": unit}
    if schedule_type == "cron":
        expression = " ".join(str(data.get("cron", "")).split())
        parse_cron(expression)
        return {"cron": expression}
    if schedule_type == "daily":
        return {"time": _normalize_time(data.get("time"))}
    if schedule_type == "weekly":
        try:
            weekday = int(data.get("weekday"))
        except (TypeError, ValueError):
            raise SchedulerError("请选择每周执行的具体星期")
        if not 1 <= weekday <= 7:
            raise SchedulerError("请选择每周执行的具体星期")
        return {"weekday": weekday, "time": _normalize_time(data.get("time"))}
    try:
        month_day = int(data.get("month_day"))
    except (TypeError, ValueError):
        raise SchedulerError("每月执行日期必须是 1 到 31 之间的整数")
    if not 1 <= month_day <= 31:
        raise SchedulerError("每月执行日期必须是 1 到 31 之间的整数")
    return {"month_day": month_day, "time": _normalize_time(data.get("time"))}

def _parse_cron_field(field, low, high, label):
    values = set()
    for token in field.split(","):
        match = _CRON_FIELD_RE.fullmatch(token)
        if not match:
            raise SchedulerError(f"Cron 表达式的{label}字段「{token}」无效")
        start, end, step = match.group(1), match.group(2), match.group(3)
        if start == "*":
            begin, finish = low, high
        else:
            begin = int(start)
            finish = int(end) if end else begin
        step = int(step) if step else 1
        if begin < low or finish > high or begin > finish or step < 1:
            raise SchedulerError(f"Cron 表达式的{label}字段「{token}」超出取值范围 {low}-{high}")
        values.update(range(begin, finish + 1, step))
    return values

def parse_cron(expression):
    """解析 5 段式 Cron（分 时 日 月 周），返回各字段的取值集合。"""
    fields = str(expression or "").split()
    if len(fields) != 5:
        raise SchedulerError("Cron 表达式必须是 5 段：分钟 小时 日 月 星期")
    parsed = []
    for index, (label, low, high) in enumerate(_CRON_FIELDS):
        values = _parse_cron_field(fields[index], low, high, label)
        if label == "星期":
            values = {value % 7 for value in values}
        parsed.append(values)
    return tuple(parsed)

def _cron_day_matches(moment, days, weekdays):
    days_wildcard = days == set(range(1, 32))
    weekdays_wildcard = weekdays == set(range(0, 7))
    if days_wildcard and weekdays_wildcard:
        return True
    weekday = moment.isoweekday() % 7
    if days_wildcard:
        return weekday in weekdays
    if weekdays_wildcard:
        return moment.day in days
    return moment.day in days or weekday in weekdays

def _next_cron_time(expression, after):
    minutes, hours, days, months, weekdays = parse_cron(expression)
    candidate = after.replace(second=0, microsecond=0) + timedelta(minutes=1)
    limit = candidate + timedelta(days=366)
    while candidate < limit:
        if (
            candidate.minute in minutes
            and candidate.hour in hours
            and candidate.month in months
            and _cron_day_matches(candidate, days, weekdays)
        ):
            return candidate
        candidate += timedelta(minutes=1)
    raise SchedulerError("Cron 表达式在一年内没有匹配的执行时间")

def next_run_time(schedule_type, schedule, after):
    """返回 after 之后（不含 after 本身）的下一次执行时间。"""
    if schedule_type == "interval":
        return after + timedelta(seconds=schedule["interval_value"] * _INTERVAL_UNITS[schedule["interval_unit"]][0])
    if schedule_type == "cron":
        return _next_cron_time(schedule["cron"], after)
    hour, minute = (int(part) for part in schedule["time"].split(":"))
    if schedule_type == "daily":
        candidate = after.replace(hour=hour, minute=minute, second=0, microsecond=0)
        return candidate if candidate > after else candidate + timedelta(days=1)
    if schedule_type == "weekly":
        candidate = after.replace(hour=hour, minute=minute, second=0, microsecond=0)
        candidate += timedelta(days=(schedule["weekday"] - candidate.isoweekday()) % 7)
        return candidate if candidate > after else candidate + timedelta(days=7)
    year, month = after.year, after.month
    for _ in range(48):
        month_days = calendar.monthrange(year, month)[1]
        if schedule["month_day"] <= month_days:
            candidate = datetime(year, month, schedule["month_day"], hour, minute)
            if candidate > after:
                return candidate
        month += 1
        if month > 12:
            year, month = year + 1, 1
    raise SchedulerError("按月调度的下一次执行时间计算失败")

def describe_schedule(schedule_type, schedule):
    """把调度参数转成列表里展示的中文描述。"""
    schedule = schedule if isinstance(schedule, dict) else {}
    if schedule_type == "interval":
        unit = _INTERVAL_UNITS.get(schedule.get("interval_unit"), (0, "分钟"))[1]
        return f"每 {schedule.get('interval_value')} {unit}"
    if schedule_type == "daily":
        return f"每天 {schedule.get('time', '')}"
    if schedule_type == "weekly":
        weekday = schedule.get("weekday")
        name = _WEEKDAY_NAMES[weekday - 1] if isinstance(weekday, int) and 1 <= weekday <= 7 else f"第 {weekday} 天"
        return f"每{name} {schedule.get('time', '')}"
    if schedule_type == "monthly":
        return f"每月 {schedule.get('month_day', '')} 日 {schedule.get('time', '')}"
    if schedule_type == "cron":
        return f"Cron {schedule.get('cron', '')}"
    return "未配置"

def normalize_config(task_type, config):
    config = config if isinstance(config, dict) else {}
    if task_type == "sql":
        target_db = str(config.get("target_db", "mysql")).strip().lower()
        if target_db != 'mysql':
            raise SchedulerError("请选择已授权的 MySQL 业务数据源")
        source_id = config.get('data_source_id')
        if not isinstance(source_id, str) or not re.fullmatch(r'[0-9a-f]{32}', source_id):
            raise SchedulerError('SQL 任务须绑定已授权的业务数据源')
        mode = str(config.get("mode", "auto")).strip().lower()
        if mode not in _SQL_MODES:
            raise SchedulerError("SQL 执行方式只能选择自动判断、查询或更新")
        sql_text = str(config.get("sql_text", "")).strip()
        if not sql_text:
            raise SchedulerError("请填写要执行的 SQL")
        if len(sql_text) > _MAX_SQL_CHARS:
            raise SchedulerError(f"SQL 内容不能超过 {_MAX_SQL_CHARS} 个字符")
        return {"target_db": target_db, "data_source_id": source_id, "mode": mode, "sql_text": sql_text}
    if task_type == "workflow":
        try:
            workflow_id = int(config.get("workflow_id") or 0)
        except (TypeError, ValueError):
            raise SchedulerError("请选择要执行的工作流")
        if workflow_id <= 0:
            raise SchedulerError("请选择要执行的工作流")
        raw = config.get("input")
        if raw is None or raw == "":
            payload = {}
        elif isinstance(raw, str):
            try:
                payload = json.loads(raw)
            except json.JSONDecodeError as exc:
                raise SchedulerError(f"工作流入参不是合法 JSON：{exc}") from exc
        else:
            payload = raw
        if not isinstance(payload, dict):
            raise SchedulerError("工作流入参必须是 JSON 对象")
        return {"workflow_id": workflow_id, "input": payload}
    if task_type == "http":
        url = str(config.get("url", "")).strip()
        parts = urlsplit(url)
        if parts.scheme not in ("http", "https") or not parts.netloc:
            raise SchedulerError("接口地址必须是完整的 http/https 地址")
        method = str(config.get("method", "GET")).strip().upper()
        if method not in _HTTP_METHODS:
            raise SchedulerError("请求方法不支持")
        headers = config.get("headers")
        if headers is None or headers == "":
            headers = {}
        elif isinstance(headers, str):
            try:
                headers = json.loads(headers)
            except json.JSONDecodeError as exc:
                raise SchedulerError(f"请求头不是合法 JSON：{exc}") from exc
        if not isinstance(headers, dict):
            raise SchedulerError("请求头必须是 JSON 对象")
        clean_headers = {}
        for key, value in headers.items():
            name = str(key).strip()
            if name:
                clean_headers[name] = str(value)
        body = config.get("body")
        if body is None:
            body = ""
        if not isinstance(body, str):
            body = json.dumps(body, ensure_ascii=False)
        return {"url": url, "method": method, "headers": clean_headers, "body": body}
    if task_type == "python":
        python_code = str(config.get("python_code", config.get("code", ""))).strip()
        if not python_code:
            raise SchedulerError("请填写要执行的 Python 代码")
        if len(python_code) > _MAX_PYTHON_CODE_CHARS:
            raise SchedulerError(f"Python 代码不能超过 {_MAX_PYTHON_CODE_CHARS} 个字符")
        return {"python_code": python_code}
    raise SchedulerError(f"不支持的任务类型：{task_type}")

def normalize_task_input(
    task_name,
    task_type,
    config_data,
    schedule_type,
    schedule,
    timeout_seconds=300,
    retry_times=0,
    retry_interval_seconds=10,
    enabled=True,
):
    task_type = str(task_type or "").strip().lower()
    if task_type not in _TASK_TYPES:
        raise SchedulerError("任务类型只能是 SQL、工作流、HTTP 接口或 Python 脚本")
    task_name = str(task_name or "").strip()
    if not task_name:
        raise SchedulerError("请填写任务名称")
    if len(task_name) > 128:
        raise SchedulerError("任务名称不能超过 128 个字符")
    try:
        timeout_seconds = int(timeout_seconds)
    except (TypeError, ValueError):
        raise SchedulerError("超时时间必须是整数秒")
    if not 5 <= timeout_seconds <= _MAX_TIMEOUT_SECONDS:
        raise SchedulerError(f"超时时间必须在 5 到 {_MAX_TIMEOUT_SECONDS} 秒之间")
    try:
        retry_times = int(retry_times)
    except (TypeError, ValueError):
        raise SchedulerError("重试次数必须是整数")
    if not 0 <= retry_times <= _MAX_RETRY_TIMES:
        raise SchedulerError(f"重试次数必须在 0 到 {_MAX_RETRY_TIMES} 之间")
    try:
        retry_interval_seconds = int(retry_interval_seconds)
    except (TypeError, ValueError):
        raise SchedulerError("重试间隔必须是整数秒")
    if not 0 <= retry_interval_seconds <= _MAX_RETRY_INTERVAL_SECONDS:
        raise SchedulerError(f"重试间隔必须在 0 到 {_MAX_RETRY_INTERVAL_SECONDS} 秒之间")
    if isinstance(enabled, str):
        enabled = enabled.strip().lower() in {"1", "true", "yes", "on"}
    normalized_schedule = normalize_schedule(schedule_type, schedule)
    normalized_schedule_type = str(schedule_type).strip().lower()
    # Cron 允许配置成一年内无匹配时间的形式，保存时先算一次下次执行时间兜底。
    next_run_time(normalized_schedule_type, normalized_schedule, datetime(2000, 1, 1))
    return {
        "task_name": task_name,
        "task_type": task_type,
        "config": normalize_config(task_type, config_data),
        "schedule_type": normalized_schedule_type,
        "schedule": normalized_schedule,
        "timeout_seconds": timeout_seconds,
        "retry_times": retry_times,
        "retry_interval_seconds": retry_interval_seconds,
        "enabled": bool(enabled),
    }
