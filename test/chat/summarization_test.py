import asyncio

from models.chat.summarization import schedule_session_summary


def test_summary_is_not_scheduled_below_threshold():
    calls = []

    class Sessions:
        def message_count(self, _session_id):
            return 3

    class Thread:
        def __init__(self, **kwargs):
            calls.append(kwargs)

    async def run_in_threadpool(function, *args, **kwargs):
        return function(*args, **kwargs)

    asyncio.run(schedule_session_summary(
        Sessions(), object(), "s1", "u1", summarize_rounds=2,
        run_in_threadpool=run_in_threadpool, thread_factory=Thread,
    ))
    assert calls == []


def test_summary_keeps_recent_messages_and_uses_snapshot_guard():
    calls = []
    history = [
        {"role": "user", "content": f"old-{index}"} for index in range(3)
    ] + [{"role": "assistant", "content": "answer"}]

    class Sessions:
        def message_count(self, _session_id):
            return len(history)

        def get_history(self, _session_id):
            return list(history)

        def trim_to_summary(self, session_id, summary, recent, expected_history):
            calls.append((session_id, summary, recent, expected_history))
            return True

    class Client:
        def simple_chat(self, prompt, namecode):
            calls.append((prompt, namecode))
            return {"content": "压缩摘要"}

    class Thread:
        def __init__(self, target, daemon):
            assert daemon is True
            self.target = target

        def start(self):
            self.target()

    async def run_in_threadpool(function, *args, **kwargs):
        return function(*args, **kwargs)

    asyncio.run(schedule_session_summary(
        Sessions(), Client(), "s1", "u1", summarize_rounds=1,
        run_in_threadpool=run_in_threadpool, thread_factory=Thread,
    ))
    assert calls[0][1] == "u1"
    assert "user: old-0" in calls[0][0]
    session_id, summary, recent, snapshot = calls[1]
    assert session_id == "s1"
    assert summary == "压缩摘要"
    assert recent == history[-2:]
    assert snapshot == history
