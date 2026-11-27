"""Periodic cleanup for unused Agent Studio server-side project files."""
import logging
import os
import threading
import uuid
from pathlib import Path

from config import config

from agent.agent_studio.service import AgentStudioService

logger = logging.getLogger(__name__)
_CLEANUP_INTERVAL_SECONDS = 6 * 60 * 60
_scheduler_lock = threading.Lock()
_scheduler_stop_event = None
_scheduler_thread = None


def cleanup_local_agent_workspaces_on_startup():
    root = Path(config.FILE_STORAGE_DIR) / "agent-workspaces"
    root.mkdir(parents=True, exist_ok=True)
    startup_id = os.getenv("MYAI_AGENT_STUDIO_STARTUP_ID") or f"{os.getpid()}-{uuid.uuid4().hex}"
    marker = root / ".local-workspaces-cleanup.json"
    lock_path = root / ".local-workspaces-cleanup.lock"
    with lock_path.open("a+b") as lock:
        import fcntl

        fcntl.flock(lock, fcntl.LOCK_EX)
        try:
            if marker.is_file() and marker.read_text("utf-8") == startup_id:
                return 0
            removed = AgentStudioService().cleanup_local_bound_workspaces()
            temporary = root / ".local-workspaces-cleanup.tmp"
            temporary.write_text(startup_id, encoding="utf-8")
            os.replace(temporary, marker)
            return removed
        finally:
            fcntl.flock(lock, fcntl.LOCK_UN)


def cleanup_expired_agent_workspaces():
    return AgentStudioService().cleanup_expired_workspaces()


def _cleanup_loop(stop_event):
    thread = threading.current_thread()
    try:
        while not stop_event.is_set():
            try:
                removed = cleanup_expired_agent_workspaces()
                if removed:
                    logger.info("Agent Studio expired workspace cleanup removed %d file sets", removed)
            except Exception:
                logger.exception("Agent Studio expired workspace cleanup failed")
            stop_event.wait(_CLEANUP_INTERVAL_SECONDS)
    finally:
        _finish_scheduler(thread)


def start_agent_workspace_retention():
    global _scheduler_stop_event, _scheduler_thread
    with _scheduler_lock:
        if _scheduler_thread is not None and _scheduler_thread.is_alive():
            return
        try:
            removed = cleanup_local_agent_workspaces_on_startup()
            if removed:
                logger.info("Agent Studio restart cleanup removed %d locally bound workspace sets", removed)
        except Exception:
            logger.exception("Agent Studio locally bound workspace startup cleanup failed")
        stop_event = threading.Event()
        thread = threading.Thread(
            target=_cleanup_loop,
            args=(stop_event,),
            name="jxai-agent-workspace-retention",
            daemon=True,
        )
        _scheduler_stop_event = stop_event
        _scheduler_thread = thread
        try:
            thread.start()
        except Exception:
            _scheduler_stop_event = None
            _scheduler_thread = None
            raise


def stop_agent_workspace_retention():
    with _scheduler_lock:
        stop_event = _scheduler_stop_event
        thread = _scheduler_thread
        if stop_event is not None:
            stop_event.set()
    if thread is not None and thread is not threading.current_thread():
        thread.join()


def _finish_scheduler(thread):
    global _scheduler_stop_event, _scheduler_thread
    with _scheduler_lock:
        if _scheduler_thread is thread:
            _scheduler_stop_event = None
            _scheduler_thread = None
