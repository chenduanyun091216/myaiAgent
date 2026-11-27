import asyncio
from unittest.mock import patch

from config import config
from views import manager_view


class JsonRequest:
    cookies = {config.MANAGER_COOKIE_NAME: "signed-session"}
    headers = {}

    def __init__(self, body=None):
        self.body = body or {}

    async def json(self):
        return self.body


def test_profile_fields_reject_values_over_storage_limits():
    cases = [
        ("full_name", 101, "姓名不能超过 100"),
        ("organization", 256, "单位不能超过 255"),
        ("application_reason", 1001, "申请说明不能超过 1000"),
        ("abao_profile", 1001, "A宝用户画像不能超过 1000"),
        ("abao_style", 1001, "A宝表达偏好不能超过 1000"),
    ]
    for field, size, message in cases:
        request = JsonRequest({field: "x" * size})
        with patch.object(manager_view, "_service", side_effect=AssertionError("must reject before persistence")):
            result = asyncio.run(manager_view.manager_register(request))
        assert result.status_code == 400
        assert message.encode() in result.body


def test_register_and_admin_create_reject_usernames_over_64_characters():
    with patch.object(manager_view, "decrypt_manager_credentials", return_value={"username": "u" * 65, "password": "Good!River82"}), patch.object(
        manager_view, "_service", side_effect=AssertionError("must reject before persistence")
    ):
        registered = asyncio.run(manager_view.manager_register(JsonRequest({"credentials": {}})))

    with patch.object(manager_view, "_admin_user", return_value={"username": "admin", "status": "approved", "is_admin": True}), patch.object(
        manager_view, "decrypt_manager_credentials", return_value={"username": "u" * 65, "password": "Good!River82"}
    ), patch.object(manager_view, "_service", side_effect=AssertionError("must reject before persistence")):
        created = asyncio.run(manager_view.manager_user_create(JsonRequest({"credentials": {}})))

    assert registered.status_code == 400
    assert created.status_code == 400


def test_register_and_admin_create_report_duplicate_usernames_explicitly():
    class UserService:
        def register(self, *_args):
            return None, "用户名已存在"

        def create_user(self, *_args):
            return None, "用户名已存在"

    with patch.object(manager_view, "decrypt_manager_credentials", return_value={"username": "alice", "password": "Good!River82"}), patch.object(
        manager_view, "_service", return_value=UserService()
    ):
        registered = asyncio.run(manager_view.manager_register(JsonRequest({"credentials": {}})))

    with patch.object(manager_view, "_admin_user", return_value={"username": "admin", "status": "approved", "is_admin": True}), patch.object(
        manager_view, "decrypt_manager_credentials", return_value={"username": "alice", "password": "Good!River82"}
    ), patch.object(manager_view, "_service", return_value=UserService()):
        created = asyncio.run(manager_view.manager_user_create(JsonRequest({"credentials": {}})))

    for response in (registered, created):
        assert response.status_code == 409
        assert "当前用户名已存在".encode() in response.body


def test_user_update_rejects_overlong_profile_before_persistence():
    user = {"username": "alice", "status": "approved", "is_admin": False}
    with patch.object(manager_view, "_current_user", return_value=user), patch.object(
        manager_view, "_service", side_effect=AssertionError("must reject before persistence")
    ):
        result = asyncio.run(manager_view.manager_user_update(JsonRequest({"application_reason": "x" * 1001}), "alice"))

    assert result.status_code == 400


def test_non_admin_cannot_set_another_users_abao_profile():
    user = {"username": "alice", "status": "approved", "is_admin": False}
    with patch.object(manager_view, "_current_user", return_value=user), patch.object(
        manager_view, "_service", side_effect=AssertionError("must reject before persistence")
    ):
        result = asyncio.run(manager_view.manager_user_update(JsonRequest({"abao_profile": "财务用户"}), "bob"))

    assert result.status_code == 403


def test_admin_profile_update_passes_personalization_fields_to_service():
    class UserService:
        saved = None

        def update_user(self, *args, **kwargs):
            self.saved = (args, kwargs)
            return True

    service = UserService()
    admin = {"username": "admin", "status": "approved", "is_admin": True}
    with patch.object(manager_view, "_current_user", return_value=admin), patch.object(
        manager_view, "_service", return_value=service
    ):
        result = asyncio.run(manager_view.manager_user_update(
            JsonRequest({"abao_profile": "负责财务核对", "abao_style": "简短分步回答"}), "alice"
        ))

    assert result == {"success": True}
    assert service.saved[1] == {
        "abao_profile": "负责财务核对",
        "abao_style": "简短分步回答",
        "updated_by": "admin",
    }


def test_admin_can_clear_abao_profile_with_null_values():
    class UserService:
        saved = None

        def update_user(self, *args, **kwargs):
            self.saved = kwargs
            return True

    service = UserService()
    admin = {"username": "admin", "status": "approved", "is_admin": True}
    with patch.object(manager_view, "_current_user", return_value=admin), patch.object(
        manager_view, "_service", return_value=service
    ):
        result = asyncio.run(manager_view.manager_user_update(
            JsonRequest({"abao_profile": None, "abao_style": None}), "alice"
        ))

    assert result == {"success": True}
    assert service.saved == {"abao_profile": "", "abao_style": "", "updated_by": "admin"}


def test_username_rule_for_registration_and_admin_creation():
    class UserService:
        def register(self, *_args):
            return None, "用户名已存在"

        def create_user(self, *_args):
            return None, "用户名已存在"

    for username, valid in [("Alice_01", True), ("a", True), ("1alice", False), ("_alice", False), ("张三", False), ("a-b", False)]:
        with patch.object(manager_view, "_admin_user", return_value={"is_admin": True}), patch.object(
            manager_view, "decrypt_manager_credentials", return_value={"username": username, "password": "Good!River82"}
        ), patch.object(manager_view, "_service", return_value=UserService()):
            for route in (manager_view.manager_register, manager_view.manager_user_create):
                result = asyncio.run(route(JsonRequest({"credentials": {}})))
                assert result.status_code == (409 if valid else 400), username
                if not valid:
                    assert "必须以字母开头".encode() in result.body
