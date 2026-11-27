"""聊天查询意图与动态路由配置。

该模块只负责轻量、无请求状态的路由判断和持久化配置读写；检索实现位于
``models.chat.rag_index``，业务编排仍由 ``models.chat.router`` 保持兼容。
"""

import logging
import re
import time

from config import config
from client.redis_client import get_redis
from models.manager.settings import load_setting, save_setting
from models.exceptions import InvalidRequestException

logger = logging.getLogger(__name__)

CHAT_ROUTER_CONFIG_KEY = "myai:chat:router:config"

_STRUCTURED_QUERY_RE = re.compile(
    r"多少|几(?:个|人|次|条|项|名|家)|数量|总数|统计|名单|清单|明细|记录|"
    r"排名|排行|占比|比例|平均|最大|最小|最高|最低|金额|费用|工资|薪资|余额|"
    r"状态|是否|有没有|今年|本年|本月|今日|昨天|去年|截至|最新|最近|"
    r"(?:查询|查(?:一下|下|一查|找|出)?).*(?:人员|员工|部门|数据|信息|记录)|基本信息",
    re.IGNORECASE,
)
_KNOWLEDGE_QUERY_RE = re.compile(
    r"什么是|是什么|什么|为什么|如何|怎么|怎样|怎么办|说明|介绍|解释|定义|"
    r"规定|政策|制度|流程|步骤|要求|标准|规范|注意事项|依据|手册|文档|"
    r"指南|规则|适用|申请|办理|处理|资料|知识|原理",
    re.IGNORECASE,
)


def classify_search_intent(question):
    """提供意图标签；上层仅用明确的 knowledge 跳过无意义的 SQL 查询。"""
    text = str(question or "").strip()
    has_structured = bool(_STRUCTURED_QUERY_RE.search(text))
    has_knowledge = bool(_KNOWLEDGE_QUERY_RE.search(text))
    if has_structured and has_knowledge:
        return "hybrid"
    if has_structured:
        return "structured"
    if has_knowledge:
        return "knowledge"
    return "unknown"


# 允许通过配置接口更新的字段白名单（存 MySQL 运行配置，热更新生效）
_CONFIG_FIELDS = (
    "sql_enabled", "sql_table_scope", "sql_history_rounds", "query_rewrite_history_rounds",
    "rag_enabled", "rag_collection", "rag_top_k", "rerank_enabled", "rag_llm_top_n",
    "privacy_enabled",
)

# 配置内存缓存（5s TTL），避免每个请求都读数据库
_config_cache = {"ts": 0.0, "cfg": None}
_config_generation = 0
_CONFIG_TTL = config.CHAT_ROUTER_CONFIG_TTL


def _merge_chat_config(stored):
    cfg = dict(config.CHAT_ROUTER_DEFAULT_CONFIG)
    if isinstance(stored, dict):
        cfg.update({k: v for k, v in stored.items() if k in _CONFIG_FIELDS})
        if stored.get('rag_collection') == ['default'] and not stored.get('rag_scope_explicit'):
            cfg['rag_collection'] = list(config.CHAT_ROUTER_DEFAULT_CONFIG['rag_collection'])
    cfg['rag_enabled'] = bool(cfg.get('rag_collection'))
    return cfg


def get_chat_config():
    """读取 /myai/chat 混合路由配置；Redis 故障不改变持久化配置。"""
    now = time.time()
    if _config_cache["cfg"] is not None and now - _config_cache["ts"] < _CONFIG_TTL:
        return _config_cache["cfg"]
    stored = load_setting(CHAT_ROUTER_CONFIG_KEY)
    cfg = _merge_chat_config(stored)
    _config_cache["cfg"] = cfg
    _config_cache["ts"] = now
    return cfg


def _normalize_chat_config(merged, patch):
    for key in _CONFIG_FIELDS:
        if key in patch:
            merged[key] = patch[key]
    if 'rag_collection' in patch:
        merged['rag_scope_explicit'] = True
    try:
        merged["rag_top_k"] = int(merged.get("rag_top_k", 20))
        merged["rag_llm_top_n"] = int(merged.get("rag_llm_top_n", 8))
        merged["query_rewrite_history_rounds"] = int(merged.get("query_rewrite_history_rounds", 3))
    except (TypeError, ValueError):
        raise InvalidRequestException("RAG 数量和查询改写历史轮数必须是整数")
    if not 2 <= merged["rag_top_k"] <= 50:
        raise InvalidRequestException("RAG 召回候选数必须在 2 到 50 之间")
    max_llm_top_n = merged["rag_top_k"] // 2
    if not 1 <= merged["rag_llm_top_n"] <= max_llm_top_n:
        raise InvalidRequestException(
            f"送入 LLM 条数必须在 1 到召回候选数的 50% 之间（当前最多 {max_llm_top_n} 条）"
        )
    if not 1 <= merged["query_rewrite_history_rounds"] <= 10:
        raise InvalidRequestException("查询改写历史轮数必须在 1 到 10 之间")
    for key in ("sql_enabled", "rag_enabled", "rerank_enabled", "privacy_enabled"):
        if not isinstance(merged.get(key), bool):
            raise InvalidRequestException(f"{key} 必须是布尔值")
    for key in ("sql_table_scope", "rag_collection"):
        values = merged.get(key)
        if not isinstance(values, list) or any(
            not isinstance(value, str) or not value.strip() for value in values
        ):
            raise InvalidRequestException(f"{key} 必须是字符串列表")
    merged["rag_enabled"] = bool(merged.get("rag_collection"))
    if merged.get("rag_enabled") and not merged.get("rag_collection"):
        raise InvalidRequestException("启用 RAG 时 rag_collection 不能为空")
    if merged.get("sql_enabled") and not merged.get("sql_table_scope"):
        raise InvalidRequestException("启用 SQL 查询时 sql_table_scope 不能为空")
    return merged


def update_chat_config(patch, *, config_reader=None, redis_getter=None):
    """Validate and merge partial edits under a MySQL row lock."""
    if not isinstance(patch, dict):
        raise InvalidRequestException("配置必须是 JSON 对象")
    current = (config_reader or get_chat_config)()
    merged = save_setting(CHAT_ROUTER_CONFIG_KEY, patch,
                          redis_getter or get_redis, defaults=current, normalize=_normalize_chat_config)
    _invalidate_chat_config_cache()
    return merged


def _invalidate_chat_config_cache():
    global _config_generation
    _config_generation += 1
    _config_cache.update(cfg=None, ts=0.0)
