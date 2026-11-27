"""Manager application settings persisted in MySQL with a short local cache."""

import logging
import re
import string
import threading
import time
from urllib.parse import urlsplit

from config import config
from client.redis_client import get_redis
from models.manager.settings import load_setting, save_setting
from models.database_workbench.ai_sql_prompts import DEFAULT_AI_SQL_PROMPTS

logger = logging.getLogger(__name__)

_KEY = "myai:manager:app_config"
_GROUP_ABAO_DEFAULTS = {"auto_answer": True, "offwork_time": "17:30"}
_LEGACY_GROUP_ABAO_KEYS = {"offwork_reminder", "offwork_game", "game_leaderboard", "quiet_start", "quiet_end"}


def group_active_time(clock):
    return "09:00" <= clock < "12:00" or "14:00" <= clock < "18:00"


def group_abao_options(value):
    value = value if isinstance(value, dict) else {}
    options = {key: value.get(key, default) for key, default in _GROUP_ABAO_DEFAULTS.items()}
    if "offwork_time" not in value and value.get("offwork_reminder") is False:
        options["offwork_time"] = ""
    return options


def normalize_group_abao(value):
    if not isinstance(value, dict) or value.keys() - (_GROUP_ABAO_DEFAULTS.keys() | _LEGACY_GROUP_ABAO_KEYS):
        raise ValueError("群聊 A宝设置格式无效")
    value = group_abao_options(value)
    if type(value["auto_answer"]) is not bool:
        raise ValueError("群聊 A宝开关必须为布尔值")
    clock = value["offwork_time"]
    if not isinstance(clock, str) or (clock and (
        not re.fullmatch(r"(?:[01][0-9]|2[0-3]):[0-5][0-9]", clock)
        or not (group_active_time(clock) or clock == "18:00")
    )):
        raise ValueError("下班时间须在 09:00–12:00 或 14:00–18:00 内，留空关闭打卡")
    return value


_QUERY_RETRIEVAL_PROMPT_FIELDS = {
    "conversation_rewrite": set(),
    "evidence_selector": {"question", "sql_answer", "rag_lines"},
    "rag_answer_system": set(),
    "nl2sql_knowledge": set(),
    "nl2sql_plan": set(),
}
_AI_SQL_PROMPT_FIELDS = {"top_k"}
_FIELDS = {
    "manager_chat_tokens_per_second": config.MANAGER_CHAT_TOKENS_PER_SECOND,
    "manager_chat_rewrite_enabled": config.MANAGER_CHAT_REWRITE_ENABLED,
    "manager_chat_answer_validation_enabled": False,
    "cors_allowed_origins": [],
    "proxy_routes": [],
    "system_prompt": "",
    "query_retrieval_prompts": {},
    "query_retrieval_log_prompts": False,
    "database_workbench_ai_sql_prompts": {},
    "database_workbench_ai_sql_log_prompts": False,
    "agent_studio_default_engine": config.AGENT_STUDIO_DEFAULT_ENGINE,
    "agent_studio_chat_prompt": "",
    "agent_studio_chat_prompt_language": "zh",
    "agent_studio_chat_log_prompts": False,
    "abao_prompts": {},
    "abao_prompt_language": "zh",
    "abao_log_prompts": False,
    "abao_group": _GROUP_ABAO_DEFAULTS,
    "cookie_aes_key": config.COOKIE_AES_KEY,
    "privacy_enabled": True,
    "rag_top_k": 20,
    "import_batch_size": 4,
    "import_max_file_bytes": config.IMPORT_MAX_FILE_BYTES,
    "import_task_timeout": config.IMPORT_TASK_TIMEOUT,
    "llm_temperature": config.LLM_TEMPERATURE,
    "llm_top_p": config.LLM_TOP_P,
}
_cache = {"ts": 0.0, "loaded_at": 0.0, "value": None}
_lock = threading.Lock()
_cache_generation = 0
_TTL = 5.0
_STALE_TTL = 60.0


def _with_valid_cookie_aes_key(value):
    key = str(value.get("cookie_aes_key") or "")
    default_key = config.COOKIE_AES_KEY
    if len(key.encode("utf-8")) not in (16, 24, 32) and len(default_key.encode("utf-8")) in (16, 24, 32):
        logger.warning("运行时 Cookie AES 密钥长度无效，回退到 COOKIE_AES_KEY 默认值")
        value["cookie_aes_key"] = default_key
    return value


def get_app_config(force_refresh=False):
    with _lock:
        now = time.time()
        if not force_refresh and _cache["value"] is not None and now - _cache["ts"] < _TTL:
            cached = dict(_cache["value"])
            return _with_valid_cookie_aes_key(cached)
        value = dict(_FIELDS)
        try:
            stored = load_setting(_KEY)
        except Exception as exc:
            logger.warning("读取运行配置失败，使用最近成功配置: %s", type(exc).__name__)
            if _cache["value"] is not None and now - _cache["loaded_at"] <= _STALE_TTL:
                _cache["value"] = dict(_cache["value"])

                _cache["value"] = _with_valid_cookie_aes_key(_cache["value"])
                _cache["ts"] = now
                return dict(_cache["value"])
            value = _with_valid_cookie_aes_key(value)
            _cache.update(ts=now, value=value)
            return value
        if isinstance(stored, dict):
            value.update({key: stored[key] for key in _FIELDS if key in stored})
        value = _with_valid_cookie_aes_key(value)
        value["import_task_timeout"] = max(60, min(600, int(value["import_task_timeout"])))
        _cache.update(ts=now, loaded_at=now, value=value)
        return dict(value)


def _normalize_cors_allowed_origins(value):
    if isinstance(value, str):
        origins = [item.strip() for item in value.replace(",", "\n").splitlines() if item.strip()]
    elif isinstance(value, (list, tuple)):
        origins = [item.strip() for item in value if isinstance(item, str) and item.strip()]
        if len(origins) != len(value):
            raise ValueError("CORS 来源列表只能包含非空字符串")
    else:
        raise ValueError("CORS 来源必须是来源列表")

    normalized = []
    for origin in origins:
        origin = origin.rstrip("/")
        if origin == "*":
            if len(origins) != 1:
                raise ValueError("CORS 使用 * 时不能再填写其他来源")
            return ["*"]
        parsed = urlsplit(origin)
        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or not parsed.netloc
            or parsed.path
            or parsed.query
            or parsed.fragment
            or parsed.username
            or parsed.password
        ):
            raise ValueError("CORS 来源必须是完整 Origin，例如 http://localhost:8080，不能包含路径")
        try:
            port = parsed.port
        except ValueError as exc:
            raise ValueError("CORS 来源端口无效") from exc
        scheme = parsed.scheme.lower()
        host = parsed.hostname.lower()
        if ":" in host and not host.startswith("["):
            host = f"[{host}]"
        if port and not (scheme == "http" and port == 80 or scheme == "https" and port == 443):
            host = f"{host}:{port}"
        canonical = f"{scheme}://{host}"
        if canonical not in normalized:
            normalized.append(canonical)
    return normalized


def _normalize_proxy_routes(value):
    if not isinstance(value, list):
        raise ValueError("接口转发规则必须是列表")
    if len(value) > 100:
        raise ValueError("接口转发规则最多 100 条")

    normalized = []
    request_paths = set()
    for item in value:
        if not isinstance(item, dict):
            raise ValueError("接口转发规则格式无效")
        request_route = str(item.get("request_route") or "").strip()
        upstream_route = str(item.get("upstream_route") or "").strip()
        request_url = _parse_proxy_route(request_route, "请求路由")
        upstream_url = _parse_proxy_route(upstream_route, "映射路由")
        request_path = request_url.path.rstrip("/") or "/"
        protected_paths = ("/myai/manager", "/myai/apijson/manager")
        if any(
            request_path == protected
            or request_path.startswith(protected + "/")
            or protected.startswith(request_path + "/")
            for protected in protected_paths
        ):
            raise ValueError("请求路由不能覆盖管理台路径")
        if request_url.hostname.lower() == upstream_url.hostname.lower() and request_url.port == upstream_url.port:
            raise ValueError("请求路由与映射路由不能使用相同的主机和端口")
        if request_path in request_paths:
            raise ValueError("请求路由路径不能重复")
        request_paths.add(request_path)
        normalized.append({
            "request_route": request_route,
            "upstream_route": upstream_route,
        })
    return normalized


def _parse_proxy_route(value, label):
    if not value or "?" in value or "#" in value:
        raise ValueError(f"{label}必须是 host:port/path 格式，不能包含查询参数或片段")
    route = value if "://" in value else f"http://{value}"
    parsed = urlsplit(route)
    try:
        port = parsed.port
    except ValueError as exc:
        raise ValueError(f"{label}端口无效") from exc
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.hostname
        or not parsed.netloc
        or parsed.username
        or parsed.password
        or not parsed.path.startswith("/")
        or not parsed.path.strip("/")
        or port is None
    ):
        raise ValueError(f"{label}必须是 host:port/path 格式，例如 127.0.0.1:28081/zhuanfa")
    return parsed


def _normalize_app_config(value, patch):
    for key in _FIELDS:
        if key in patch:
            if key == "cookie_aes_key" and not str(patch[key] or "").strip():
                continue

            value[key] = patch[key]
    value["cors_allowed_origins"] = _normalize_cors_allowed_origins(value.get("cors_allowed_origins", []))
    value["proxy_routes"] = _normalize_proxy_routes(value.get("proxy_routes", []))
    if patch.get("cookie_aes_key_reset") is True:
        value["cookie_aes_key"] = config.COOKIE_AES_KEY

    value["system_prompt"] = str(value.get("system_prompt") or "").strip()
    value["agent_studio_default_engine"] = str(value.get("agent_studio_default_engine") or "").strip().lower()
    if value["agent_studio_default_engine"] not in {"agent", "chat"}:
        raise ValueError("智能体工坊默认引擎仅支持 Agent 或 Chat")
    chat_prompt = value.get("agent_studio_chat_prompt")
    if not isinstance(chat_prompt, str):
        raise ValueError("智能体工坊 Chat 提示词必须是文本")
    value["agent_studio_chat_prompt"] = chat_prompt.strip()
    if len(value["agent_studio_chat_prompt"]) > 16000:
        raise ValueError("智能体工坊 Chat 提示词不能超过 16000 个字符")
    prompt_language = str(value.get("agent_studio_chat_prompt_language") or "zh").strip().lower()
    if prompt_language not in {"zh", "en"}:
        raise ValueError("智能体工坊 Chat 提示词语言仅支持 zh 或 en")
    value["agent_studio_chat_prompt_language"] = prompt_language
    abao_prompts = value.get("abao_prompts") or {}
    if not isinstance(abao_prompts, dict) or set(abao_prompts) - {"zh", "en"}:
        raise ValueError("A宝提示词配置只支持中文和英文版本")
    normalized_abao_prompts = {}
    for language, prompt in abao_prompts.items():
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError("A宝提示词不能为空")
        if len(prompt) > 16000:
            raise ValueError("A宝提示词不能超过 16000 个字符")
        normalized_abao_prompts[language] = prompt.strip()
    value["abao_prompts"] = normalized_abao_prompts
    abao_prompt_language = str(value.get("abao_prompt_language") or "zh").strip().lower()
    if abao_prompt_language not in {"zh", "en"}:
        raise ValueError("A宝提示词调用版本仅支持中文或英文")
    value["abao_prompt_language"] = abao_prompt_language
    value["abao_log_prompts"] = bool(value["abao_log_prompts"])
    value["abao_group"] = normalize_group_abao(value["abao_group"])
    ai_sql_prompts = value.get("database_workbench_ai_sql_prompts")
    if ai_sql_prompts is None:
        ai_sql_prompts = {}
    if not isinstance(ai_sql_prompts, dict) or set(ai_sql_prompts) - set(DEFAULT_AI_SQL_PROMPTS):
        raise ValueError("SQLAI 提示词配置格式无效")
    total_ai_sql_prompt_chars = 0
    normalized_ai_sql_prompts = {}
    for database, prompt in ai_sql_prompts.items():
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError("SQLAI 提示词不能为空")
        total_ai_sql_prompt_chars += len(prompt)
        if len(prompt) > 50000 or total_ai_sql_prompt_chars > 100000:
            raise ValueError("SQLAI 提示词总长度不能超过 10 万字符，单项不能超过 5 万字符")
        try:
            fields = {
                field_name.split(".", 1)[0].split("[", 1)[0]
                for _, field_name, _, _ in string.Formatter().parse(prompt)
                if field_name is not None
            }
        except ValueError as exc:
            raise ValueError("SQLAI 提示词中的花括号格式无效；字面花括号请写成 {{ 和 }}") from exc
        if fields != _AI_SQL_PROMPT_FIELDS:
            raise ValueError("SQLAI 提示词必须保留变量：top_k")
        normalized_ai_sql_prompts[database] = prompt
    value["database_workbench_ai_sql_prompts"] = normalized_ai_sql_prompts
    prompts = value.get("query_retrieval_prompts") or {}
    if not isinstance(prompts, dict):
        raise ValueError("查询检索提示词配置格式无效")
    total_prompt_chars = 0
    normalized_prompts = {}
    for name, prompt in prompts.items():
        if name not in _QUERY_RETRIEVAL_PROMPT_FIELDS:
            continue
        if not isinstance(prompt, str) or not prompt.strip():
            raise ValueError("查询检索提示词不能为空")
        total_prompt_chars += len(prompt)
        if len(prompt) > 50000 or total_prompt_chars > 200000:
            raise ValueError("查询检索提示词总长度不能超过 20 万字符，单项不能超过 5 万字符")
        expected = _QUERY_RETRIEVAL_PROMPT_FIELDS[name]
        if expected:
            try:
                fields = {
                    field_name.split(".", 1)[0].split("[", 1)[0]
                    for _, field_name, _, _ in string.Formatter().parse(prompt)
                    if field_name is not None
                }
            except ValueError as exc:
                raise ValueError(f"{name} 提示词中的花括号格式无效；字面花括号请写成 {{{{ 和 }}}}") from exc
            if fields != expected:
                raise ValueError(f"{name} 提示词变量必须保留：{', '.join(sorted(expected))}")
        normalized_prompts[name] = prompt
    value["query_retrieval_prompts"] = normalized_prompts
    value["cookie_aes_key"] = str(value.get("cookie_aes_key") or "").strip()
    if len(value["cookie_aes_key"].encode("utf-8")) not in (16, 24, 32):
        raise ValueError("Cookie AES 加密密钥必须是 16、24 或 32 个字节")

    try:
        value["manager_chat_tokens_per_second"] = max(1, min(1000, int(value["manager_chat_tokens_per_second"])))
        value["rag_top_k"] = max(2, min(50, int(value["rag_top_k"])))
        value["import_batch_size"] = max(1, min(8, int(value["import_batch_size"])))
        value["import_max_file_bytes"] = max(1, min(200, int(value["import_max_file_bytes"]) // (1024 * 1024))) * 1024 * 1024
        value["import_task_timeout"] = max(60, min(600, int(value["import_task_timeout"])))
        value["llm_temperature"] = max(0.0, min(2.0, float(value["llm_temperature"])))
        value["llm_top_p"] = max(0.0, min(1.0, float(value["llm_top_p"])))
    except (TypeError, ValueError):
        raise ValueError("非流式输出速度、RAG Top-K、导入资源控制、温度和 Top-P 必须是有效数字")
    value["manager_chat_rewrite_enabled"] = bool(value["manager_chat_rewrite_enabled"])
    value["manager_chat_answer_validation_enabled"] = bool(value["manager_chat_answer_validation_enabled"])
    value["query_retrieval_log_prompts"] = bool(value["query_retrieval_log_prompts"])
    value["database_workbench_ai_sql_log_prompts"] = bool(value["database_workbench_ai_sql_log_prompts"])
    value["agent_studio_chat_log_prompts"] = bool(value["agent_studio_chat_log_prompts"])

    value["privacy_enabled"] = bool(value["privacy_enabled"])
    return value


def update_app_config(patch):
    if not isinstance(patch, dict):
        raise ValueError("配置必须是 JSON 对象")
    value = save_setting(_KEY, patch, get_redis, defaults=_FIELDS, normalize=_normalize_app_config)
    _invalidate_app_config_cache()
    return value


def _invalidate_app_config_cache():
    global _cache_generation
    with _lock:
        _cache_generation += 1
        _cache.update(ts=0.0, loaded_at=0.0, value=None)
