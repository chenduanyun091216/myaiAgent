import asyncio
from unittest.mock import MagicMock, patch

from models.wichat import proactive


class FakeActivity:
    def __init__(self, used_modules=(), prior_login=False, usage=None):
        self.modules = set(used_modules)
        self.prior_login = prior_login
        self.usage = dict(usage or {})

    def used_modules(self, _user_id):
        return self.modules

    def usage_counts(self, _user_id):
        return self.usage

    def has_prior_login(self, _user_id):
        return self.prior_login


class FakeChat:
    def __init__(self):
        self.sent = []

    def ensure_abao_conversation(self, _username):
        return "conversation-1"

    def find_message_by_client_id(self, _conversation_id, _sender, client_id):
        return next((row for row in self.sent if row[3] == client_id), None)

    def send(self, conversation_id, sender, body, client_id):
        self.sent.append((conversation_id, sender, body, client_id))
        return len(self.sent)


class FakeNotificationStore:
    def __init__(self, rows=()):
        self.rows = list(rows)

    def for_user(self, _username, _notification_date):
        return list(self.rows)

    def record(self, username, notification_date, kind, module):
        self.rows.append({
            "username": username,
            "notification_date": notification_date,
            "kind": kind,
            "module": module,
        })
        return True


def test_recommendation_prefers_unused_features():
    user = {"is_admin": False, "allowed_menus": ["chat", "workflow", "vector", "knowledge-base"]}

    feature = proactive.choose_recommendation(
        user,
        used_modules={"chat"},
        recommended_modules={"workflow"},
    )

    assert feature["module"] == "vector"
    assert proactive.choose_recommendation(
        user,
        used_modules={"chat", "vector"},
        recommended_modules={"workflow"},
    )["module"] == "knowledge-base"


def test_recommendation_falls_back_to_least_used_feature():
    admin = {"is_admin": True, "allowed_menus": []}
    used = {feature["module"] for feature in proactive.FEATURES}
    usage = {module: 10 for module in used}
    usage["help"] = 1
    usage["template"] = 3

    assert proactive.choose_recommendation(admin, used_modules=used, usage=usage)["module"] == "help"

    # 并列最少时按 FEATURES 顺序取靠前的一个
    usage["help"] = 3
    assert proactive.choose_recommendation(admin, used_modules=used, usage=usage)["module"] == "template"

    # 完全没有使用统计时，也不会返回空，按顺序取第一个
    assert proactive.choose_recommendation(admin, used_modules=used)["module"] == "chat"


def test_recommendation_never_includes_user_system_management_or_workbench():
    modules = {feature["module"] for feature in proactive.FEATURES}
    assert modules.isdisjoint({"users", "app-config", "database-workbench"})

    admin = {"is_admin": True, "allowed_menus": []}
    used = {feature["module"] for feature in proactive.FEATURES}
    assert proactive.choose_recommendation(admin, used_modules=used)["module"] not in {"users", "app-config", "database-workbench"}


def test_recommendation_respects_permissions_for_every_feature():
    user = {"is_admin": False, "allowed_menus": ["data-distribution:query", "common-tools:json"]}

    modules = []
    used = set()
    for module in ("data-distribution", "common-tools"):
        feature = proactive.choose_recommendation(user, used_modules=used)
        modules.append(feature["module"] if feature else None)
        used.add(module)
    modules.append(proactive.choose_recommendation(user, used_modules=used)["module"])

    # 知识库对已登录用户统一开放，因此最后兜底到知识库
    assert modules == ["data-distribution", "common-tools", "knowledge-base"]


def test_welcome_message_introduces_system_and_contains_a_quick_jump_button():
    body = proactive.build_login_notice(
        "welcome",
        "你好，小林！",
        {"module": "workflow", "name": "经纬工作流", "description": "编排业务流程。", "view": "workflow"},
        {"is_admin": False},
    )

    assert "智能对话" in body
    assert "知识库" in body
    assert "你好，小林" in body
    assert "[快速打开：经纬工作流](/jxai/manager?view=workflow)" in body


def test_daily_notice_is_personalized_once_and_records_recommendation():
    async def run():
        user = {
            "id": 42,
            "username": "alice",
            "full_name": "Alice",
            "is_admin": False,
            "allowed_menus": ["chat", "workflow", "vector"],
        }
        chat = FakeChat()
        activity = FakeActivity({"chat"})
        store = FakeNotificationStore([{
            "username": "alice",
            "notification_date": proactive.date(2026, 11, 3),
            "kind": "welcome",
            "module": "workflow",
        }])
        profile = object()
        profile_service = MagicMock()

        with patch.object(proactive, "WiChatService", return_value=chat), \
                patch.object(proactive, "ManagerActivityService", return_value=activity), \
                patch.object(proactive, "AbaoNotificationStore", return_value=store), \
                patch.object(proactive, "ManagerUserService", return_value=profile_service), \
                patch.object(proactive, "_personalized_greeting", return_value="早上好，Alice！") as greeting, \
                patch.object(profile_service, "get_abao_profile", return_value={"profile": "财务人员", "style": "简短"}):
            await proactive.send_abao_login_notice(user, proactive.date(2026, 11, 4))
            await proactive.send_abao_login_notice(user, proactive.date(2026, 11, 4))

        assert len(chat.sent) == 1
        conversation_id, sender, body, client_id = chat.sent[0]
        assert conversation_id == "conversation-1"
        assert sender == "abao"
        assert "早上好，Alice" in body
        assert "[快速打开：向量数据库](/jxai/manager?view=vector)" in body
        assert client_id == "abao-daily-20261104"
        assert store.rows[-1]["kind"] == "daily"
        assert store.rows[-1]["module"] == "vector"
        assert greeting.await_args.args[1] == "财务人员"
        assert greeting.await_args.args[2] == "简短"

    asyncio.run(run())


def test_first_contact_sends_welcome_instead_of_daily_greeting():
    async def run():
        user = {
            "id": 7,
            "username": "bob",
            "full_name": "Bob",
            "is_admin": True,
            "allowed_menus": [],
        }
        chat = FakeChat()
        activity = FakeActivity({"chat"})
        store = FakeNotificationStore()
        profile_service = MagicMock()

        with patch.object(proactive, "WiChatService", return_value=chat), \
                patch.object(proactive, "ManagerActivityService", return_value=activity), \
                patch.object(proactive, "AbaoNotificationStore", return_value=store), \
                patch.object(proactive, "ManagerUserService", return_value=profile_service), \
                patch.object(proactive, "_personalized_greeting", return_value="欢迎回来！"), \
                patch.object(profile_service, "get_abao_profile", return_value={"profile": "", "style": ""}):
            await proactive.send_abao_login_notice(user, proactive.date(2026, 11, 4))

        assert len(chat.sent) == 1
        assert chat.sent[0][3] == "abao-welcome-7"
        assert store.rows[0]["kind"] == "welcome"
        assert "系统管理" in chat.sent[0][2]
        assert store.rows[0]["module"] == "agent-studio"

    asyncio.run(run())


def test_returning_user_without_welcome_history_gets_daily_greeting():
    async def run():
        user = {
            "id": 99,
            "username": "carol",
            "full_name": "Carol",
            "is_admin": False,
            "allowed_menus": ["chat"],
        }
        chat = FakeChat()
        activity = FakeActivity({"chat"}, prior_login=True)
        store = FakeNotificationStore()
        profile_service = MagicMock()

        with patch.object(proactive, "WiChatService", return_value=chat), \
                patch.object(proactive, "ManagerActivityService", return_value=activity), \
                patch.object(proactive, "AbaoNotificationStore", return_value=store), \
                patch.object(proactive, "ManagerUserService", return_value=profile_service), \
                patch.object(proactive, "_personalized_greeting", return_value="上午好，Carol！") as greeting, \
                patch.object(profile_service, "get_abao_profile", return_value={"profile": "", "style": ""}):
            await proactive.send_abao_login_notice(user, proactive.date(2026, 11, 4))

        conversation_id, sender, body, client_id = chat.sent[0]
        assert client_id == "abao-daily-20261104"
        assert store.rows[0]["kind"] == "daily"
        assert "上午好，Carol" in body
        assert "你的 WiChat 私人助手" not in body
        assert greeting.await_args.args[3] == "daily"

    asyncio.run(run())


def test_notification_store_reads_only_welcome_recommendations_and_current_day():
    from models.wichat.proactive import AbaoNotificationStore
    from test.storage.orm_support import MemoryDatabase

    database = MemoryDatabase()
    store = object.__new__(AbaoNotificationStore)
    store.database = database
    yesterday = proactive.date(2026, 11, 3)
    today = proactive.date(2026, 11, 4)
    store.record("alice", yesterday, "welcome", "")
    store.record("alice", proactive.date(2026, 11, 2), "daily", "workflow")
    store.record("alice", proactive.date(2026, 11, 1), "daily", "")
    store.record("bob", today, "daily", "vector")

    rows = store.for_user("alice", today)

    assert [(row["notification_date"], row["kind"], row["module"]) for row in rows] == [
        (proactive.date(2026, 11, 2), "daily", "workflow"),
        (yesterday, "welcome", ""),
    ]
    database.storage.engine.dispose()


def test_abao_identity_always_uses_the_dedicated_avatar():
    from sqlalchemy import insert, select
    from models.manager.entities import User
    from models.wichat.service import WiChatService
    from test.storage.orm_support import MemoryDatabase

    database = MemoryDatabase()
    database.execute_update(insert(User).values(
        username="abao", password_hash="unused", full_name="A宝", organization="智能助手",
        status="approved", is_admin=0, avatar_mode="preset", avatar_preset="cartoon_01",
    ))

    WiChatService(database).ensure_abao_identity()

    row = database.execute_query(select(User.avatar_mode, User.avatar_preset, User.avatar_file_id).where(User.username == "abao"))[0]
    assert row == {"avatar_mode": "preset", "avatar_preset": "abao", "avatar_file_id": None}
    database.storage.engine.dispose()
