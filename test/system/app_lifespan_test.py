import asyncio
from contextlib import ExitStack
import os
import unittest
from types import SimpleNamespace
from unittest.mock import patch

import run


class AppLifespanTest(unittest.TestCase):
    def test_startup_order_and_cache_timer_cleanup(self):
        with patch.dict(os.environ, {"_DB_INIT_DONE": "1"}), patch("run.preload_clients"):
            app = run.create_app()

        events = []

        class ThreadLimiter:
            @property
            def total_tokens(self):
                return self._total_tokens

            @total_tokens.setter
            def total_tokens(self, value):
                self._total_tokens = value
                events.append("threadpool")

        async def inline_to_thread(function, *args, **kwargs):
            return function(*args, **kwargs)

        patches = [
            patch("models.wichat.retention.start_wichat_attachment_retention"),
            patch("models.wichat.memory.AbaoMemoryService.start_notification_worker"),
            patch("models.wichat.memory.AbaoMemoryService.stop_notification_worker"),
            patch("models.data_integration.service.start_data_integration_scheduler"),
            patch("models.scheduler.service.start_scheduler_scheduler"),
            patch("models.workflow.service.WorkflowService.start_recovery_monitor"),
            patch("models.agent_studio.retention.start_agent_workspace_retention"),
            patch("models.knowledge_base.service.start_worker"),
            patch("models.database_workbench.metadata_cache.start_metadata_warmup", side_effect=lambda: events.append("metadata_start")),
            patch("models.database_workbench.metadata_cache.stop_metadata_warmup", side_effect=lambda: events.append("metadata_stop")),
            patch("anyio.to_thread.current_default_thread_limiter", return_value=ThreadLimiter()),
            patch("asyncio.to_thread", side_effect=inline_to_thread),
            patch("models.ocr.warmup", side_effect=lambda: events.append("ocr")),
            patch("models.ocr.table_structure.warmup", side_effect=lambda: events.append("table")),
            patch("models.ocr.evaluation_wired.warmup", side_effect=lambda: events.append("wired")),
            patch("models.cache.schema.start_periodic_refresh", side_effect=lambda: events.append("cache_start")),
            patch("models.cache.schema.stop_periodic_refresh", side_effect=lambda: events.append("cache_stop")),
            patch("models.vector.import_runtime._start_import_processes", side_effect=lambda: events.append("imports_start")),
            patch("models.vector.import_runtime._stop_import_processes", side_effect=lambda: events.append("imports_stop")),
            patch("agent.agent_sqlsearch.service.sql_search_agent_service.warmup", side_effect=lambda: events.append("sql")),
            patch("models.data_distribution.service.start_data_distribution_scheduler", side_effect=lambda: events.append("distribution")),
            patch("models.data_integration.service.start_data_integration_scheduler", side_effect=lambda: events.append("integration")),
            patch("models.scheduler.service.start_scheduler_scheduler", side_effect=lambda: events.append("scheduler")),
            patch("models.workflow.service.WorkflowService.start_recovery_monitor", side_effect=lambda: events.append("workflow_monitor")),
            patch("models.agent_studio.retention.start_agent_workspace_retention"),
            patch("models.agent_studio.retention.stop_agent_workspace_retention"),
            patch("models.knowledge_base.service.start_worker"),
            patch("models.knowledge_base.service.stop_worker"),
            patch("models.wichat.retention.start_wichat_attachment_retention", side_effect=lambda: events.append("retention")),
            patch("models.wichat.retention.stop_wichat_attachment_retention", side_effect=lambda: events.append("retention_stop")),
            patch("models.scheduler.service.SchedulerService.stop_scheduler", side_effect=lambda: events.append("scheduler_stop")),
            patch("models.data_integration.service.DataIntegrationService.stop_scheduler", side_effect=lambda: events.append("integration_stop")),
            patch("models.data_distribution.service.DataDistributionService.stop_scheduler", side_effect=lambda: events.append("distribution_stop")),
            patch("models.workflow.service.WorkflowService.shutdown_executor", side_effect=lambda: events.append("workflow_executor_stop")),
        ]

        async def exercise_lifespan():
            with ExitStack() as stack:
                for active_patch in patches:
                    stack.enter_context(active_patch)
                async with app.router.lifespan_context(app):
                    self.assertEqual(events, [
                        "threadpool", "imports_start", "ocr", "table", "wired", "cache_start", "sql",
                        "distribution", "integration", "scheduler", "workflow_monitor", "retention", "metadata_start",
                    ])

        asyncio.run(exercise_lifespan())
        self.assertEqual(events[-8:], [
            "metadata_stop", "imports_stop", "retention_stop", "scheduler_stop", "integration_stop",
            "distribution_stop", "workflow_executor_stop", "cache_stop",
        ])
        self.assertEqual(app.router.on_startup, [])
        self.assertEqual(app.router.on_shutdown, [])

    def test_optional_startup_failure_keeps_serving_and_stops_resources(self):
        with patch.dict(os.environ, {"_DB_INIT_DONE": "1"}), patch("run.preload_clients"):
            app = run.create_app()

        events = []

        def fail_retention_stop():
            events.append("retention_stop")
            raise RuntimeError("retention stop failure")

        async def inline_to_thread(function, *args, **kwargs):
            return function(*args, **kwargs)

        patches = [
            patch("models.wichat.retention.start_wichat_attachment_retention"),
            patch("models.wichat.memory.AbaoMemoryService.start_notification_worker"),
            patch("models.wichat.memory.AbaoMemoryService.stop_notification_worker"),
            patch("models.data_integration.service.start_data_integration_scheduler"),
            patch("models.scheduler.service.start_scheduler_scheduler"),
            patch("models.workflow.service.WorkflowService.start_recovery_monitor"),
            patch("models.agent_studio.retention.start_agent_workspace_retention"),
            patch("models.knowledge_base.service.start_worker"),
            patch("models.database_workbench.metadata_cache.start_metadata_warmup", side_effect=lambda: events.append("metadata_start")),
            patch("models.database_workbench.metadata_cache.stop_metadata_warmup", side_effect=lambda: events.append("metadata_stop")),
            patch("anyio.to_thread.current_default_thread_limiter", return_value=SimpleNamespace(total_tokens=0)),
            patch("asyncio.to_thread", side_effect=inline_to_thread),
            patch("models.ocr.warmup"),
            patch("models.ocr.table_structure.warmup"),
            patch("models.ocr.evaluation_wired.warmup"),
            patch("models.cache.schema.start_periodic_refresh", side_effect=lambda: events.append("cache_start")),
            patch("models.cache.schema.stop_periodic_refresh", side_effect=lambda: events.append("cache_stop")),
            patch("models.vector.import_runtime._start_import_processes", side_effect=lambda: events.append("imports_start")),
            patch("models.vector.import_runtime._stop_import_processes", side_effect=lambda: events.append("imports_stop")),
            patch("agent.agent_sqlsearch.service.sql_search_agent_service.warmup"),
            patch("models.data_distribution.service.start_data_distribution_scheduler", side_effect=RuntimeError("startup failure")),
            patch("models.agent_studio.retention.stop_agent_workspace_retention"),
            patch("models.knowledge_base.service.stop_worker"),
            patch("models.wichat.retention.stop_wichat_attachment_retention", side_effect=fail_retention_stop),
            patch("models.scheduler.service.SchedulerService.stop_scheduler", side_effect=lambda: events.append("scheduler_stop")),
            patch("models.data_integration.service.DataIntegrationService.stop_scheduler", side_effect=lambda: events.append("integration_stop")),
            patch("models.data_distribution.service.DataDistributionService.stop_scheduler", side_effect=lambda: events.append("distribution_stop")),
            patch("models.workflow.service.WorkflowService.shutdown_executor", side_effect=lambda: events.append("workflow_executor_stop")),
        ]

        async def exercise_lifespan():
            with ExitStack() as stack:
                for active_patch in patches:
                    stack.enter_context(active_patch)
                async with app.router.lifespan_context(app):
                    self.assertEqual(run._startup_components['start_data_distribution_scheduler'], 'degraded')
                    self.assertIn('metadata_start', events)

        with self.assertLogs("run", level="ERROR"):
            asyncio.run(exercise_lifespan())
        self.assertEqual(events, [
            "imports_start", "cache_start", "metadata_start", "metadata_stop", "imports_stop", "retention_stop", "scheduler_stop", "integration_stop",
            "distribution_stop", "workflow_executor_stop", "cache_stop",
        ])


if __name__ == "__main__":
    unittest.main()
