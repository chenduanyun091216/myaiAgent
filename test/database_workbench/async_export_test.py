"""CSV ownership remains with the cancelled caller until file work finishes."""
import asyncio
import threading
import unittest
from unittest.mock import patch

from models.database_workbench.async_export import _open_output
from test.storage.network_guard import network_guard


class AsyncExportTest(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.enterContext(network_guard())

    async def test_cancel_during_file_creation_waits_and_closes_the_created_file(self):
        started, release = threading.Event(), threading.Event()
        closed = []

        class Output:
            def close(self):
                closed.append(True)

        def create():
            started.set()
            if not release.wait(3):
                raise AssertionError('test did not release file creation')
            return Output()

        with patch('models.database_workbench.async_export._CSVOutput', side_effect=create):
            task = asyncio.create_task(_open_output())
            try:
                self.assertTrue(await asyncio.to_thread(started.wait, 2))
                task.cancel()
                await asyncio.sleep(0.02)
                task.cancel()
                await asyncio.sleep(0.02)
                self.assertFalse(task.done())
            finally:
                release.set()
            with self.assertRaises(asyncio.CancelledError):
                await task
        self.assertEqual(closed, [True])
