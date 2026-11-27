"""Run the explicit async migration regression set with isolated services."""

import importlib
from pathlib import Path
import unittest
from unittest.mock import patch

from scripts.run_tests import run_function_tests
from test.storage.network_guard import network_guard
from test.storage.support import isolated_storage

names = """
test.system.async_resources_test test.system.multiworker_lifespan_test test.system.app_lifespan_test
test.storage.async_mysql_test.AsyncMySQLTest
test.manager.async_cache_redis_test test.auth.api_response_integration_test
test.auth.manager_session_lifecycle_test test.auth.response_encryption_test
test.auth.request_encryption_test test.auth.manager_auth_test
test.workflow.workflow_api_test test.workflow.workflow_service_test test.workflow.workflow_contract_test
test.workflow.workflow_iteration_test test.workflow.workflow_blocking_boundary_test
test.scheduler.scheduler_service_test test.scheduler.scheduler_api_test
test.chat.session_turn_state_test test.chat.session_stream_memory_test test.chat.session_pinning_test
test.chat.search_stream_test test.chat.chromadb_view_test test.chat.test_search_parallel_reliability
test.files.file_storage_service_test test.files.file_view_test test.files.file_preview_test
test.manager.common_download_retention_test test.manager.manager_summary_cache_test
test.manager.manager_light_stats_test test.manager.llm_usage_service_test
test.manager.wichat_service_test test.manager.wichat_sync_service_test
test.manager.abao_memory_test test.manager.abao_proactive_test
test.agent_tests.test_async_llm_transport test.agent_tests.test_llm_transport
test.agent_tests.test_llm_stream test.agent_tests.llm_client_performance_test test.agent_tests.llm_gate_async_test
test.sql2api.sql2api_api_test test.database_workbench.async_export_test
test.database_workbench.database_workbench_actions_api_test
test.database_workbench.database_workbench_api_test test.database_workbench.database_workbench_cache_api_test
test.database_workbench.database_workbench_editing_test test.database_workbench.database_workbench_workspace_test
test.database_workbench.database_workbench_query_cancellation_clients_test
test.database_workbench.ai_sql_api_test test.database_workbench.ai_sql_multiworker_test
test.database_workbench.ai_sql_index_test test.database_workbench.ai_sql_draft_cache_test
test.agent_studio.agent_studio_file_operations_test
""".split()
excluded = {
}

def flatten(suite):
    for item in suite:
        if isinstance(item, unittest.TestSuite):
            yield from flatten(item)
        else:
            yield item

function_paths = """
test/chat/session_service_test.py test/chat/ocr_chat_context_test.py
test/redis_tests/redis_key_view_test.py test/redis_tests/redis_prepare_string_test.py
test/manager/app_config_proxy_test.py test/manager/app_config_sql_scope_test.py
test/manager/cors_config_test.py test/manager/query_retrieval_prompts_test.py
test/agent_studio/agent_studio_api_test.py test/agent_studio/agent_studio_trial_stream_test.py
test/agent_studio/agent_studio_work_runtime_test.py test/agent_studio/agent_studio_runtime_test.py
test/agent_studio/agent_studio_work_progress_test.py test/agent_studio/agent_studio_productivity_test.py
""".split()

with network_guard(), isolated_storage(), patch('models.wichat.sync.notify'), patch('models.wichat.proactive.send_abao_login_notice'):
    original = unittest.defaultTestLoader.loadTestsFromNames(names)
    suite = unittest.TestSuite(test for test in flatten(original) if test.id() not in excluded)
    outcome = unittest.TextTestRunner(verbosity=1).run(suite)
    for path in function_paths:
        run_function_tests(Path(path))
    checks = importlib.import_module('test.manager.manager_permissions_test')
    for name in ('test_template_list_is_visible_and_foreign_template_can_be_updated_but_not_deleted',
                 'test_shared_template_update_preserves_creator_and_delete_permissions'):
        getattr(checks, name)()
        print('PASS', name)
    raise SystemExit(not outcome.wasSuccessful())
