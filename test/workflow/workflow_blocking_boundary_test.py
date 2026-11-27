"""Slow synchronous operations must retain ownership without blocking the loop."""
import asyncio
import threading
import unittest
from unittest.mock import patch

from utils.async_boundary import run_sync_complete


class BlockingBoundaryTest(unittest.IsolatedAsyncioTestCase):
    async def test_document_metadata_and_content_do_not_block_loop(self):
        from models.workflow.service import WorkflowService
        progressed = threading.Event()
        observed = []

        class Storage:
            def get_file(self, _file_id):
                observed.append(progressed.wait(0.2))
                return {'original_name': 'test.txt'}

            def read_bytes(self, _file_id):
                return b'content'

            def file_ref(self, file_id):
                return {'file_id': file_id}

        service = WorkflowService.__new__(WorkflowService)
        service.file_storage = Storage()

        async def progress():
            await asyncio.sleep(0.01)
            progressed.set()

        with patch('models.workflow.nodes.parse_document', return_value=([{'document': 'content'}], 'text')):
            result, _ = await asyncio.gather(service._parse_file({'file': {'file_id': 'test'}}, {}), progress())
        self.assertEqual(observed, [True])
        self.assertEqual(result['text'], 'content')

    async def test_independent_coroutine_progresses(self):
        progressed = threading.Event()
        task = asyncio.create_task(run_sync_complete(lambda: progressed.wait(1)))
        await asyncio.sleep(0.01)
        self.assertFalse(task.done())
        progressed.set()
        self.assertTrue(await task)

    async def test_cancel_waits_for_actual_completion_even_when_cancelled_twice(self):
        entered, release, finished = threading.Event(), threading.Event(), threading.Event()

        def operation():
            entered.set()
            release.wait(1)
            finished.set()

        task = asyncio.create_task(run_sync_complete(operation))
        while not entered.is_set():
            await asyncio.sleep(0)
        task.cancel()
        await asyncio.sleep(0.01)
        task.cancel()
        await asyncio.sleep(0.01)
        self.assertFalse(task.done())
        release.set()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertTrue(finished.is_set())

    async def test_operation_failure_is_preserved(self):
        def operation():
            raise ValueError('failure')
        with self.assertRaisesRegex(ValueError, 'failure'):
            await run_sync_complete(operation)
