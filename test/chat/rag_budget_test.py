import asyncio
import threading
import unittest
from unittest.mock import AsyncMock, Mock, patch

import anyio
from starlette.concurrency import run_in_threadpool

from models.rag.budget import RetrievalBudget, await_retrieval
from models.rag.retrieval import retrieve_documents


class RetrievalBudgetTest(unittest.IsolatedAsyncioTestCase):
    async def test_queued_retrieval_times_out_without_entering_worker(self):
        limiter = anyio.CapacityLimiter(1)
        operation = Mock()

        async def submit(function, *args):
            return await anyio.to_thread.run_sync(function, *args, limiter=limiter)

        with patch("models.rag.budget.config.RAG_TIMEOUT_SECONDS", 0.04):
            async with limiter:
                with self.assertRaises(TimeoutError):
                    await await_retrieval(RetrievalBudget(), submit, operation)
        operation.assert_not_called()

    async def test_timeout_retains_capacity_and_skips_vector_after_bm25(self):
        await self.assert_stopped_retrieval(cancel=False)

    async def test_request_cancellation_skips_vector_after_bm25(self):
        await self.assert_stopped_retrieval(cancel=True)

    async def test_http_disconnect_stops_following_retrieval_stage(self):
        from views.session_view import ClientDisconnectError, _await_with_disconnect

        await self.assert_stopped_retrieval(
            cancel=False,
            disconnect=_await_with_disconnect,
            disconnect_error=ClientDisconnectError,
        )

    async def assert_stopped_retrieval(self, *, cancel, disconnect=None, disconnect_error=None):
        from models.rag.index import _extract_keywords
        _extract_keywords("fixture")  # Keep this test focused on the blocked recall stage.
        db = Mock()
        rerank = Mock()
        entered = threading.Event()
        release = threading.Event()
        exited = threading.Event()

        def slow_documents():
            entered.set()
            if not release.wait(5):
                raise RuntimeError("test did not release the worker")
            return {"documents": ["fixture"], "metadatas": [{}], "ids": ["1"]}

        db.get_all_documents.side_effect = slow_documents
        limiter = anyio.CapacityLimiter(1)

        async def submit(function, *args):
            return await anyio.to_thread.run_sync(function, *args, limiter=limiter)

        def operation():
            try:
                return retrieve_documents("fixture", ["budget-test"], db_getter=lambda _: db, rerank_fn=rerank)
            finally:
                exited.set()

        with patch("models.rag.budget.config.RAG_TIMEOUT_SECONDS", 5 if cancel or disconnect else 0.25):
            retrieval = await_retrieval(RetrievalBudget(), submit, operation)
            if disconnect:
                request = Mock(is_disconnected=AsyncMock(side_effect=entered.is_set))
                retrieval = disconnect(request, retrieval)
            task = asyncio.create_task(retrieval)
            try:
                self.assertTrue(await run_in_threadpool(entered.wait, 2))
                if cancel:
                    task.cancel()
                expected = asyncio.CancelledError if cancel else (disconnect_error or TimeoutError)
                with self.assertRaises(expected):
                    await asyncio.wait_for(task, 2)
                self.assertEqual(limiter.borrowed_tokens, 1)
            finally:
                release.set()
                self.assertTrue(await run_in_threadpool(exited.wait, 2))
        db.query_documents.assert_not_called()
        rerank.assert_not_called()
