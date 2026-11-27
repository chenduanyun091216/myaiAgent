import os
import subprocess
import sys
from unittest.mock import patch

from models import database_init
import run


def test_gunicorn_preload_is_disabled_by_default_for_worker_local_clients():
    env = os.environ.copy()
    env.pop("GUNICORN_PRELOAD_APP", None)
    env["APP_ENV"] = "testing"
    result = subprocess.run(
        [sys.executable, "-c", "from config import config; assert config.GUNICORN_PRELOAD_APP is False"],
        cwd=os.path.dirname(os.path.dirname(os.path.dirname(__file__))),
        env=env,
        capture_output=True,
        text=True,
    )
    assert result.returncode == 0, result.stderr


def test_database_init_emits_one_mysql_summary():
    with patch.object(database_init, "get_database"), \
            patch.object(database_init.PromptTemplateService, "_init_prompt_template_table"), \
            patch.object(database_init.ManagerUserService, "init_user_table"), \
            patch.object(database_init.ManagerUserService, "init_collection_owner_table"), \
            patch.object(database_init.DataDistributionService, "init_strategy_table"), \
            patch.object(database_init.DataIntegrationService, "init_strategy_table"), \
            patch.object(database_init.WorkflowService, "init_tables"), \
            patch.object(database_init.FileStorageService, "init_table"), \
            patch.object(database_init.PersonalFavoritesService, "init_table") as init_favorites, \
            patch.object(database_init.WiChatService, "init_tables"), \
            patch.object(database_init.CommonToolsService, "init_tables"), \
            patch.object(database_init.SchedulerService, "init_tables"), \
            patch.object(database_init.logger, "info") as info:
        assert database_init.init_database() is True

    init_favorites.assert_called_once_with()

    info.assert_called_once()
    message, tables = info.call_args.args
    assert message == "MySQL 表初始化完成: tables=%s"
    names = tables.split(',')
    assert len(names) == len(set(names))
    assert {'jxai_user', 'jxai_workflow', 'jxai_file', 'jxai_personal_favorite',
            'jxai_chat_session', 'jxai_knowledge_item'} <= set(names)


def test_preload_clients_reports_required_clients_and_schedules_chroma():
    mysql = type("FakeMySQL", (), {"execute_query": lambda self, _sql: [{"health": 1}]})()
    oracle = type("FakeOracle", (), {
        "dsn": "oracle.example:1521/APP",
        "health_check": lambda self, **_kwargs: True,
    })()
    chroma = type("FakeChroma", (), {
        "get_document_count": lambda self: 3,
        "collection_name": "default",
    })()

    with patch("client.mysql_client.MySQLClient", return_value=mysql), \
            patch("client.redis_client.get_redis"), \
            patch("client.chromadb_client.get_chroma_db", return_value=chroma) as get_chroma, \
            patch("client.oracle_client.OracleClient", return_value=oracle), \
            patch.object(run.config, "ORACLE_HOST", "oracle.example"), \
            patch.object(run.config, "ORACLE_USER", "tester"), \
            patch.object(run.config, "ORACLE_PASSWORD", "secret"), \
            patch.object(run, "logger") as logger, \
            patch.object(run, "_start_optional", side_effect=lambda _name, fn: fn()) as start_optional:
        run.preload_clients()

    messages = [call.args[0] for call in logger.info.call_args_list]
    assert any(message.startswith("MySQL connect ok:") for message in messages)
    assert any(message.startswith("Oracle connect ok:") for message in messages)
    start_optional.assert_called_once()
    assert start_optional.call_args.args[0] == 'chroma'
    get_chroma.assert_called_once_with()


if __name__ == "__main__":
    test_database_init_emits_one_mysql_summary()
    test_preload_clients_reports_required_clients_and_schedules_chroma()
    print("ALL STARTUP LOGGING TESTS PASSED")
