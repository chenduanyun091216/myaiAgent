"""Session message-state operations shared by streamed and ordinary chat routes."""

from models.exceptions import ServiceUnavailableException


def append_user_turn(history, content, attachments):
    previous_history = history[:]
    history.append({
        'role': 'user',
        'content': content,
        **({'attachments': attachments} if attachments else {}),
    })
    return previous_history, history


async def save_user_turn(session_service, session_id, content, attachments, *, run_in_threadpool):
    return await run_in_threadpool(
        session_service.save_message,
        session_id,
        'user',
        content,
        extra={'attachments': attachments} if attachments else None,
    )


async def complete_non_stream_turn(
    session_service,
    client,
    session_id,
    assistant_content,
    assistant_extra,
    namecode,
    *,
    summarize_rounds,
    run_in_threadpool,
    schedule_summary,
):
    if assistant_content:
        saved = await run_in_threadpool(
            session_service.save_message,
            session_id,
            'assistant',
            assistant_content,
            extra=assistant_extra,
        )
        if not saved:
            raise ServiceUnavailableException('会话存储服务暂时不可用')

    await schedule_summary(
        session_service,
        client,
        session_id,
        namecode,
        summarize_rounds=summarize_rounds,
        run_in_threadpool=run_in_threadpool,
    )
    return await run_in_threadpool(session_service.message_count, session_id)
