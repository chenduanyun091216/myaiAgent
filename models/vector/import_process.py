"""Process lifecycle helpers for isolated vector import workers."""

import threading


def run_import_worker(
    task_id, filename, file_data, collection_name, chunk_size, chunk_overlap, *,
    timeout_getter, run_sync, invalid_request_exception, update_task, release_slot,
    logger, signal_module,
):
    def timeout_handler(_signum, _frame):
        raise TimeoutError(f'导入超时（超过 {timeout_getter()} 秒）')

    previous_handler = None
    handler_installed = False
    try:
        previous_handler = signal_module.signal(signal_module.SIGALRM, timeout_handler)
        handler_installed = True
        signal_module.setitimer(signal_module.ITIMER_REAL, timeout_getter())
        run_sync(task_id, filename, file_data, collection_name, chunk_size, chunk_overlap)
    except invalid_request_exception as exc:
        logger.warning("文档导入任务失败：task_id=%s file=%s error=%s", task_id, filename, exc)
        update_task(task_id, status='failed', error=str(exc))
    except Exception as exc:
        logger.exception("文档导入任务异常：task_id=%s file=%s", task_id, filename)
        update_task(task_id, status='failed', error=f'{type(exc).__name__}: {exc}')
    finally:
        try:
            if handler_installed:
                signal_module.setitimer(signal_module.ITIMER_REAL, 0)
        finally:
            try:
                if handler_installed:
                    signal_module.signal(signal_module.SIGALRM, previous_handler)
            finally:
                release_slot(task_id)


def reap_finished_processes(processes, lock):
    with lock:
        finished = [task_id for task_id, process in processes.items() if not process.is_alive()]
        for task_id in finished:
            processes.pop(task_id).join(timeout=0)


def start_import_process(
    task_id,
    filename,
    file_data,
    collection_name,
    chunk_size,
    chunk_overlap,
    *,
    process_context,
    worker,
    processes,
    lock,
    watcher,
    thread_factory,
    watchers=None,
    accepting=None,
):
    reap_finished_processes(processes, lock)
    process = process_context.Process(
        target=worker,
        args=(task_id, filename, file_data, collection_name, chunk_size, chunk_overlap),
        daemon=False,
        name=f'jxai-import-{task_id[:8]}',
    )
    watcher_thread = thread_factory(
        target=watcher, args=(task_id, process), daemon=True,
        name=f'jxai-import-watch-{task_id[:8]}',
    )
    process_started = False
    with lock:
        if accepting is not None and not accepting['value']:
            raise RuntimeError('应用正在关闭，拒绝启动新的文档导入任务')
        try:
            process.start()
            process_started = True
            processes[task_id] = process
            watcher_thread.start()
            if watchers is not None:
                watchers[task_id] = watcher_thread
        except Exception:
            try:
                if process_started and process.is_alive():
                    process.terminate()
                    process.join(timeout=10)
            finally:
                processes.pop(task_id, None)
                if watchers is not None:
                    watchers.pop(task_id, None)
            raise


def watch_import_process(task_id, process, *, timeout_getter, mark_failed, processes, lock, logger, watchers=None):
    try:
        timeout = timeout_getter()
        process.join(timeout + 10)
        if process.is_alive():
            logger.error('文档导入任务超时：task_id=%s timeout=%ds', task_id, timeout)
            process.terminate()
            process.join(timeout=10)
            mark_failed(task_id, f'导入超时（超过 {timeout} 秒）')
        elif process.exitcode:
            mark_failed(task_id, f'导入进程异常退出（exitcode={process.exitcode}）')
    except Exception:
        logger.exception('文档导入进程监控失败：task_id=%s', task_id)
        if process.is_alive():
            process.terminate()
            process.join(timeout=10)
        try:
            mark_failed(task_id, '导入进程监控失败')
        except Exception:
            logger.exception('记录导入进程监控失败状态失败：task_id=%s', task_id)
    finally:
        try:
            if process.is_alive():
                process.terminate()
                process.join(timeout=10)
        finally:
            with lock:
                processes.pop(task_id, None)
                if watchers is not None:
                    watchers.pop(task_id, None)


def start_import_processes(accepting, lock):
    with lock:
        accepting['value'] = True


def stop_import_processes(processes, watchers, lock, *, mark_failed, logger, accepting=None):
    with lock:
        if accepting is not None:
            accepting['value'] = False
        active_watchers = list(watchers.values())

    for watcher in active_watchers:
        if watcher is not threading.current_thread():
            watcher.join()

    with lock:
        remaining = list(processes.items())

    for task_id, process in remaining:
        try:
            if process.is_alive():
                logger.error('应用关闭时导入监控线程已退出，终止残留进程：task_id=%s', task_id)
                process.terminate()
                process.join(timeout=10)
                mark_failed(task_id, '应用关闭时导入监控线程已退出')
        except Exception:
            logger.exception('应用关闭时清理导入子进程失败：task_id=%s', task_id)
            try:
                mark_failed(task_id, '应用关闭时清理导入子进程失败')
            except Exception:
                logger.exception('应用关闭时记录导入失败状态失败：task_id=%s', task_id)
        finally:
            with lock:
                processes.pop(task_id, None)
                watchers.pop(task_id, None)
