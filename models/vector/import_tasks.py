"""Redis-backed task state and process-wide slot coordination for vector imports."""
import json

RELEASE_SLOT_LUA = "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) end return 0"


def task_key(task_id, prefix):
    return f'{prefix}{task_id}'


def get_task(task_id, *, redis_getter, key, logger):
    raw = redis_getter(required=True).get(key(task_id))
    if not raw:
        return None
    try:
        task = json.loads(raw)
    except (TypeError, ValueError):
        logger.warning('文档导入任务状态无效：task_id=%s', task_id)
        return None
    return task if isinstance(task, dict) else None


def create_task(task_id, task, *, redis_getter, key, ttl):
    redis_getter(required=True).set(key(task_id), json.dumps(task, ensure_ascii=False), ex=ttl)


def acquire_slot(task_id, *, redis_getter, slot_key, timeout):
    return bool(redis_getter(required=True).set(slot_key, task_id, nx=True, ex=timeout()))


def release_slot(task_id, *, redis_getter, slot_key):
    redis_client = redis_getter(required=True)
    try:
        redis_client.eval(
            RELEASE_SLOT_LUA,
            1, slot_key, task_id,
        )
    except AttributeError:
        if redis_client.get(slot_key) == task_id:
            redis_client.delete(slot_key)


def update_task(task_id, updates, *, get_current, redis_getter, key, ttl, logger):
    task = get_current(task_id)
    if task is None:
        logger.warning('文档导入任务状态不存在：task_id=%s', task_id)
        return
    task.update(updates)
    redis_getter(required=True).set(key(task_id), json.dumps(task, ensure_ascii=False), ex=ttl)


def mark_task_failed(task_id, error, *, get_current, update, release):
    task = get_current(task_id)
    if task and task.get('status') in {'queued', 'processing'}:
        update(task_id, status='failed', error=error)
    release(task_id)
