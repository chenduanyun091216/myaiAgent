import asyncio
import os
import unittest
from unittest.mock import patch

import run


class MultiworkerLifespanTest(unittest.TestCase):
    def test_scheduler_role_starts_once_without_job_resources(self):
        async def exercise():
            with patch('models.wichat.memory.AbaoMemoryService.start_notification_worker'), patch('models.wichat.memory.AbaoMemoryService.stop_notification_worker'), patch.dict(os.environ, {'JXAI_PROCESS_ROLE': 'scheduler'}), \
                    patch('models.scheduler.service.start_scheduler_scheduler') as scheduler, \
                    patch('models.data_distribution.service.start_data_distribution_scheduler') as distribution, \
                    patch('models.data_integration.service.start_data_integration_scheduler') as integration, \
                    patch('models.scheduler.service.SchedulerService.stop_scheduler'), \
                    patch('models.data_distribution.service.DataDistributionService.stop_scheduler'), \
                    patch('models.data_integration.service.DataIntegrationService.stop_scheduler'), \
                    patch('models.ocr.warmup', side_effect=AssertionError('job only')):
                async with run.app_lifespan(None):
                    scheduler.assert_called_once_with()
                    distribution.assert_called_once_with()
                    integration.assert_called_once_with()

        asyncio.run(exercise())

    def test_web_worker_does_not_initialize_schema_or_start_periodic_jobs(self):
        with patch.dict(os.environ, {"JXAI_PROCESS_ROLE": "web"}), \
                patch("models.database_init.init_database", side_effect=AssertionError("schema init")), \
                patch("run.preload_clients"):
            app = run.create_app()

            async def exercise():
                with patch("models.wichat.service.WiChatService.ensure_abao_identity"), patch("models.wichat.memory.AbaoMemoryService.start_notification_worker"), patch("models.wichat.memory.AbaoMemoryService.stop_notification_worker"), patch("models.scheduler.service.start_scheduler_scheduler", side_effect=AssertionError("scheduler")), \
                        patch("models.data_distribution.service.start_data_distribution_scheduler", side_effect=AssertionError("distribution")), \
                        patch("models.data_integration.service.start_data_integration_scheduler", side_effect=AssertionError("integration")), \
                        patch("models.knowledge_base.service.start_worker", side_effect=AssertionError("knowledge")), \
                        patch("models.cache.schema.start_periodic_refresh", side_effect=AssertionError("cache")), \
                        patch("models.ocr.warmup", side_effect=AssertionError("ocr warmup")), \
                        patch("models.ocr.evaluation_wired.warmup") as wired_warmup, \
                        patch("models.storage.database.get_database") as get_database, \
                        patch("models.agent_studio.retention.start_agent_workspace_retention"), \
                        patch("models.agent_studio.retention.stop_agent_workspace_retention"), \
                        patch("models.vector.import_runtime._start_import_processes") as start_imports, \
                        patch("models.vector.import_runtime._stop_import_processes") as stop_imports:
                    async with app.router.lifespan_context(app):
                        get_database.return_value.ensure_system_table_comments.assert_called_once_with()
                        start_imports.assert_called_once_with()
                        wired_warmup.assert_called_once_with()
                    stop_imports.assert_called_once_with()

            asyncio.run(exercise())


if __name__ == "__main__":
    unittest.main()
