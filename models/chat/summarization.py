"""会话历史的后台摘要压缩。"""

import logging
import threading
from models.chat.async_sessions import AsyncSessionService
from models.chat.sessions import SessionService


logger = logging.getLogger(__name__)

SESSION_SUMMARIZE_ROUNDS = 10


async def schedule_session_summary(
    session_service, client, session_id, namecode, *, summarize_rounds,
    run_in_threadpool, thread_factory=threading.Thread,
):
    """超过保留轮数时异步压缩旧历史，并用快照避免覆盖并发新消息。"""
    if summarize_rounds <= 0:
        return
    if await run_in_threadpool(session_service.message_count, session_id) <= summarize_rounds * 2:
        return

    full = await run_in_threadpool(session_service.get_history, session_id)
    keep_count = summarize_rounds * 2
    if len(full) <= keep_count:
        return

    old_msgs = full[:-keep_count]
    recent_msgs = full[-keep_count:]
    if len(old_msgs) == 1 and old_msgs[0].get("role") == "system":
        return

    # The existing summary thread owns synchronous clients, never the Web pool.
    summary_service = getattr(session_service, 'summary_service', None)
    if summary_service is None:
        summary_service = SessionService() if isinstance(session_service, AsyncSessionService) else session_service

    def summarize():
        old_text = "\n".join(f"{message['role']}: {message['content']}" for message in old_msgs)
        summary_prompt = (
            "请将以下对话历史总结为一段简洁的摘要（200字以内），"
            "保留关键事实、决策和上下文信息：\n\n" + old_text
        )
        summary_result = client.simple_chat(summary_prompt, namecode=namecode)
        summary = summary_result.get("content", "")
        if summary and summary_service.trim_to_summary(
            session_id, summary, recent_msgs, expected_history=full,
        ):
            logger.info("session=%s summarized, from %d to %d msgs", session_id, len(full), len(recent_msgs) + 1)

    thread_factory(target=summarize, daemon=True).start()
