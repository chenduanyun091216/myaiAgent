from test.storage.support import isolated_storage_test

import asyncio
import json

from views import manager_view
import agent.agent_toolkit.database as toolkit_database


@isolated_storage_test
def test_missing_mysql_table_is_rejected_before_app_config_is_saved():
    class FakeRequest:
        async def json(self):
            return {"sql_table_scope": ["test"]}

    originals = (
        manager_view._manager_permission,
        manager_view.update_app_config,
        manager_view.aupdate_chat_config,
        toolkit_database.list_table_names,
    )
    saved = []
    chat_saved = []
    manager_view._manager_permission = lambda _request, _permission: True
    manager_view.update_app_config = lambda patch: saved.append(patch) or {
        "privacy_enabled": True,
        "rag_top_k": 20,
    }
    manager_view.aupdate_chat_config = lambda patch: chat_saved.append(patch) or {
        **manager_view.chat_router.config.CHAT_ROUTER_DEFAULT_CONFIG, **patch,
    }
    toolkit_database.list_table_names = lambda: ["personnel", "jxai_user"]
    try:
        result = asyncio.run(manager_view.manager_app_config_update(FakeRequest()))
        assert result.status_code == 400
        body = json.loads(result.body)
        assert body["success"] is False
        assert "test" in body["error"]
        assert saved == [], "invalid table scope must be rejected before app settings are written"
        assert chat_saved == [], "invalid table scope must be rejected before chat settings are written"
    finally:
        (
            manager_view._manager_permission,
            manager_view.update_app_config,
            manager_view.aupdate_chat_config,
            toolkit_database.list_table_names,
        ) = originals


@isolated_storage_test
def test_existing_wildcard_mysql_scope_is_saved():
    class FakeRequest:
        async def json(self):
            return {"sql_table_scope": ["person*"]}

    originals = (
        manager_view._manager_permission,
        manager_view.update_app_config,
        manager_view.aupdate_chat_config,
        toolkit_database.list_table_names,
    )
    saved = []
    manager_view._manager_permission = lambda _request, _permission: True
    manager_view.update_app_config = lambda patch: saved.append(patch) or {
        "privacy_enabled": True,
        "rag_top_k": 20,
    }
    manager_view.aupdate_chat_config = lambda patch: {
        **manager_view.chat_router.config.CHAT_ROUTER_DEFAULT_CONFIG,
        **patch,
    }
    toolkit_database.list_table_names = lambda: ["personnel", "jxai_user"]
    try:
        result = asyncio.run(manager_view.manager_app_config_update(FakeRequest()))
        assert result["success"] is True
        assert result["config"]["sql_table_scope"] == ["person*"]
        assert len(saved) == 1
    finally:
        (
            manager_view._manager_permission,
            manager_view.update_app_config,
            manager_view.aupdate_chat_config,
            toolkit_database.list_table_names,
        ) = originals


if __name__ == "__main__":
    test_missing_mysql_table_is_rejected_before_app_config_is_saved()
    test_existing_wildcard_mysql_scope_is_saved()
    print("PASS MySQL table scope validation and app config save")
