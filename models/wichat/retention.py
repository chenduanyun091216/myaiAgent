"""Periodic cleanup for expired WiChat attachments."""
import logging
import threading

from models.wichat.service import WiChatService

logger = logging.getLogger(__name__)
_CLEANUP_INTERVAL_SECONDS = 24 * 60 * 60
_scheduler_lock = threading.Lock()
_scheduler_started = False
_scheduler_stop_event = None
_scheduler_thread = None


def cleanup_expired_wichat_attachments():
    return WiChatService().cleanup_expired_attachments()


def _cleanup_loop(stop_event):
    thread = threading.current_thread()
    try:
        while not stop_event.is_set():
            try:
                removed = cleanup_expired_wichat_attachments()
                from models.wichat.sync import cleanup_events
                cleanup_events(WiChatService().db)
                if removed:
                    logger.info("WiChat expired attachment cleanup removed %d files", removed)
            except Exception:
                logger.exception("WiChat expired attachment cleanup failed")
            stop_event.wait(_CLEANUP_INTERVAL_SECONDS)
    finally:
        _finish_scheduler(thread)


def start_wichat_attachment_retention():
    global _scheduler_started, _scheduler_stop_event, _scheduler_thread
    with _scheduler_lock:
        if _scheduler_thread is not None and _scheduler_thread.is_alive():
            return
        stop_event = threading.Event()
        thread = threading.Thread(
            target=_cleanup_loop,
            args=(stop_event,),
            name="jxai-wichat-retention",
            daemon=True,
        )
        _scheduler_stop_event = stop_event
        _scheduler_thread = thread
        _scheduler_started = True
        try:
            thread.start()
        except Exception:
            _scheduler_started = False
            _scheduler_stop_event = None
            _scheduler_thread = None
            raise


def stop_wichat_attachment_retention():
    with _scheduler_lock:
        stop_event = _scheduler_stop_event
        thread = _scheduler_thread
        if stop_event is not None:
            stop_event.set()
    if thread is not None and thread is not threading.current_thread():
        thread.join()


def _finish_scheduler(thread):
    global _scheduler_started, _scheduler_stop_event, _scheduler_thread
    with _scheduler_lock:
        if _scheduler_thread is thread:
            _scheduler_started = False
            _scheduler_stop_event = None
            _scheduler_thread = None
