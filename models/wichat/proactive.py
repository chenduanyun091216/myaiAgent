"""Login greetings and permission-aware feature recommendations for A Bao."""
import asyncio
import logging
import re
from contextlib import aclosing
from datetime import date

from sqlalchemy import or_, select
from starlette.concurrency import run_in_threadpool

from client.llm_client import get_llm_client
from client.orm_client import ORMClient
from models.manager.activity import ManagerActivityService, activity_now
from models.manager.entities import AbaoNotification
from models.manager.users import ManagerUserService
from models.wichat.abao import ABAO_USERNAME, build_abao_messages, log_abao_prompt, resolve_abao_prompt
from models.wichat.service import WiChatService

logger = logging.getLogger(__name__)
AbaoNotification_table = AbaoNotification.__table__

FEATURES = (
    {"module": "chat", "name": "智能对话", "description": "与大模型进行多轮对话，分析问题并继续追问。", "view": "chat"},
    {"module": "agent-studio", "name": "智能体工坊", "description": "创建和配置适合业务任务的智能体。", "view": "agent-studio"},
    {"module": "workflow", "name": "工作流", "description": "连接业务节点，把常用流程编排后运行。", "view": "workflow"},
    {"module": "knowledge-base", "name": "知识库", "description": "检索和查看团队沉淀的知识内容。", "view": "knowledge-base"},
    {"module": "vector", "name": "向量数据库", "description": "查看向量集合及已导入的文档。", "view": "vector"},
    {"module": "files", "name": "文件管理", "description": "整理项目文件并查看 WiChat 附件。", "view": "files"},
    {"module": "data-distribution", "name": "数据管理", "description": "按当前角色权限查看数据查询、集成、导入和调度功能。", "view": "data-distribution"},
    {"module": "common-tools", "name": "常用工具", "description": "使用 JSON、文本比对、Python 等管理台工具。", "view": "common-tools"},
    {"module": "template", "name": "模板管理", "description": "维护可复用的提示词模板。", "view": "template"},
    {"module": "tools", "name": "文档手册", "description": "查阅帮助手册和接口文档，维护补充接口文档。", "view": "tools"},
    {"module": "help", "name": "帮助手册", "description": "按章节查阅管理台功能和操作说明。", "view": "help"},
)

# 用户管理、系统管理等管理类功能不参与登录问候推荐，避免向无权限用户推送。
# 数据工坊从数据查询进入，不单列为日常问候的功能推荐。

_BROAD_PERMISSION_MODULES = {
    "data-distribution": {"data-distribution", "data:query", "data:integration", "data:import", "data:scheduler", "data:sql2api"},
    "common-tools": {"common-tools", "common-tools:aes", "common-tools:json", "common-tools:compare", "common-tools:python", "common-tools:database", "data:query"},
    "tools": {"tools", "tools:docs", "tools:custom", "tools:call"},
}


def _feature_permitted(user, module):
    if user.get("is_admin"):
        return True
    # 前端对已登录用户统一开放知识库（managerCanAccessPermission 特例），后端保持一致。
    if module == "knowledge-base":
        return True
    allowed = set(user.get("allowed_menus") or ())
    return module in allowed or bool(allowed.intersection(_BROAD_PERMISSION_MODULES.get(module, ())))


def choose_recommendation(user, used_modules=(), recommended_modules=(), usage=None):
    """优先推荐未使用过的功能；都已使用过时，推荐使用次数最少的功能。"""
    used_modules = {name.split(':', 1)[0] for name in used_modules}
    usage = {str(key).split(':', 1)[0]: int(value or 0) for key, value in (usage or {}).items()}
    candidates = [
        feature for feature in FEATURES
        if feature["module"] not in recommended_modules and _feature_permitted(user, feature["module"])
    ]
    # 知识库对已登录用户统一开放，只作为兜底，不抢占其他更具体的功能推荐。
    others = [feature for feature in candidates if feature["module"] != "knowledge-base"]
    fresh = [feature for feature in others if feature["module"] not in used_modules]
    if fresh:
        return fresh[0]
    knowledge_base = next((
        feature for feature in candidates
        if feature["module"] == "knowledge-base" and feature["module"] not in used_modules
    ), None)
    if knowledge_base:
        return knowledge_base
    if others:
        order = {feature["module"]: index for index, feature in enumerate(FEATURES)}
        return min(others, key=lambda feature: (usage.get(feature["module"], 0), order[feature["module"]]))
    return next((feature for feature in candidates if feature["module"] == "knowledge-base"), None)


def build_login_notice(kind, greeting, feature, user):
    parts = [str(greeting or "").strip()]
    if kind == "welcome":
        parts.append(
            "我是 A 宝，你的 WiChat 私人助手。系统包含智能对话、智能体工坊、工作流编排、提示词模板、知识库与向量检索、文件管理、数据管理、数据工坊、常用工具和文档手册；管理员还可使用用户管理与系统管理。你当前可访问的功能以左侧菜单为准，之后也可以直接在这里问我问题。"
        )
    if feature:
        parts.append(
            f"今日推荐：{feature['name']}。{feature['description']}\n\n"
            f"[快速打开：{feature['name']}](/myai/manager?view={feature['view']})"
        )
    return "\n\n".join(part for part in parts if part)


def _fallback_greeting(user, kind):
    name = str(user.get("full_name") or user.get("username") or "").strip()
    if kind == "welcome":
        return f"你好，{name}！我是 A 宝，很高兴认识你。" if name else "你好！我是 A 宝，很高兴认识你。"
    return f"你好，{name}！今天有需要随时找我。" if name else "你好！今天有需要随时找我。"


async def _personalized_greeting(user, profile, style, kind):
    fallback = _fallback_greeting(user, kind)
    first_login = kind == "welcome"
    prompt = (
        f"用户 {user.get('full_name') or user.get('username') or ''} 刚刚首次登录 MyAIAgent。"
        "请只写一句自然、简短的初次问候，最多 45 个汉字；不要介绍功能、网址或菜单路径。"
        if first_login else
        f"用户 {user.get('full_name') or user.get('username') or ''} 今天首次登录 MyAIAgent。"
        "请只写一句简单日常问候，最多 35 个汉字；不要介绍功能、网址或菜单路径。"
    )
    from models.manager.config import get_app_config
    app_config = await run_in_threadpool(get_app_config)
    messages = build_abao_messages(
        [{"role": "user", "content": prompt}], profile, style,
        system_prompt=resolve_abao_prompt(
            app_config.get("abao_prompt_language"), app_config.get("abao_prompts"),
        ),
    )
    log_abao_prompt(messages, app_config.get("abao_log_prompts") is True)
    answer = ""
    try:
        client = get_llm_client()
        async with asyncio.timeout(20):
            async with aclosing(client.astream(messages=messages, namecode=user.get("name_code") or user["username"])) as stream:
                async for chunk in stream:
                    if chunk.get("type") == "error":
                        raise RuntimeError(chunk.get("error") or "问候生成失败")
                    if chunk.get("type") == "text":
                        answer += str(chunk.get("content") or "")
                        if len(answer) >= 160:
                            break
    except Exception:
        logger.info("A宝个性化问候生成失败，将使用默认问候", exc_info=True)
        return fallback
    lines = re.sub(r"https?://\S+", "", answer).splitlines()
    answer = lines[0].strip(" \t\r\n\"'“”") if lines else ""
    limit = 45 if first_login else 35
    if len(answer) > limit:
        clipped = answer[:limit]
        answer = clipped.rsplit("，", 1)[0] if "，" in clipped else clipped
        answer = answer.rstrip("，。！？!? ") + "。"
    return answer or fallback


class AbaoNotificationStore:
    def __init__(self):
        self.database = ORMClient()

    def for_user(self, username, notification_date):
        return self.database.execute_query(
            select(AbaoNotification_table.c.username, AbaoNotification_table.c.notification_date, AbaoNotification_table.c.kind, AbaoNotification_table.c.module)
            .where((AbaoNotification_table.c.username == username) & or_(
                AbaoNotification_table.c.notification_date == notification_date,
                AbaoNotification_table.c.kind == "welcome",
                AbaoNotification_table.c.module != "",
            ))
            .order_by(AbaoNotification_table.c.notification_date.asc())
        ) or []

    def record(self, username, notification_date, kind, module):
        return self.database.insert_missing(AbaoNotification, {
            "username": username,
            "notification_date": notification_date,
            "kind": kind,
            "module": module or "",
        })


async def send_abao_login_notice(user, today: date | None = None):
    username = str(user.get("username") or "").strip()
    if not username or username == ABAO_USERNAME:
        return
    try:
        activity = ManagerActivityService()
        chat = WiChatService()
        notifications = AbaoNotificationStore()
        notification_date = today or activity_now().date()
        conversation_id = await run_in_threadpool(chat.ensure_abao_conversation, username)
        history = await run_in_threadpool(notifications.for_user, username, notification_date)
        if any(row.get("notification_date") == notification_date for row in history):
            return

        welcome_sent = any(row.get("kind") == "welcome" for row in history)
        welcome_client_id = f"abao-welcome-{user['id']}"
        existing_welcome = await run_in_threadpool(chat.find_message_by_client_id, conversation_id, ABAO_USERNAME, welcome_client_id)
        if existing_welcome:
            welcome_sent = True
        # 有历史登录记录的老用户不再发送“初次见面/首次登录”式欢迎，改为日常问候。
        returning_user = False if welcome_sent else await run_in_threadpool(activity.has_prior_login, user["id"])
        kind = "daily" if welcome_sent or returning_user else "welcome"
        client_id = f"abao-daily-{notification_date:%Y%m%d}" if kind == "daily" else welcome_client_id

        used_modules = await run_in_threadpool(activity.used_modules, user["id"])
        usage = await run_in_threadpool(activity.usage_counts, user["id"])
        recommended_modules = {str(row.get("module") or "") for row in history if row.get("module")}
        feature = choose_recommendation(user, used_modules, recommended_modules, usage)
        profile_service = ManagerUserService()
        profile = await run_in_threadpool(profile_service.get_abao_profile, username)
        greeting = await _personalized_greeting(user, profile.get("profile") or "", profile.get("style") or "", kind)
        body = build_login_notice(kind, greeting, feature, user)

        existing = await run_in_threadpool(chat.find_message_by_client_id, conversation_id, ABAO_USERNAME, client_id)
        if not existing:
            await run_in_threadpool(chat.send, conversation_id, ABAO_USERNAME, body, client_id)
        await run_in_threadpool(notifications.record, username, notification_date, kind, feature["module"] if feature else "")
    except Exception:
        logger.exception("A宝登录问候或功能推荐发送失败")
