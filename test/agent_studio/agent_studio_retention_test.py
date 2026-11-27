import os
import tempfile
import unittest
from unittest.mock import patch

from models.agent_studio import retention


class AgentWorkspaceStartupCleanupTest(unittest.TestCase):
    def test_cleanup_runs_once_for_a_shared_gunicorn_startup_id(self):
        with tempfile.TemporaryDirectory() as directory, \
                patch.object(retention.config, "FILE_STORAGE_DIR", directory), \
                patch.dict(os.environ, {"JXAI_AGENT_STUDIO_STARTUP_ID": "startup-a"}), \
                patch.object(retention, "AgentStudioService") as service_class:
            service_class.return_value.cleanup_local_bound_workspaces.return_value = 2

            self.assertEqual(retention.cleanup_local_agent_workspaces_on_startup(), 2)
            self.assertEqual(retention.cleanup_local_agent_workspaces_on_startup(), 0)
            service_class.assert_called_once_with()

            os.environ["JXAI_AGENT_STUDIO_STARTUP_ID"] = "startup-b"
            self.assertEqual(retention.cleanup_local_agent_workspaces_on_startup(), 2)
            self.assertEqual(service_class.call_count, 2)


if __name__ == "__main__":
    unittest.main()
