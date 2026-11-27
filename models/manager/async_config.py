"""Loop-owned application configuration backed by native MySQL and Redis."""
import time

from client.async_resources import current_resources
from models.manager import config
from models.manager.async_settings import load_setting, save_setting
from utils.async_boundary import run_sync_complete


def _validated(value):
    value = dict(value)
    return config._with_valid_cookie_aes_key(value)


async def get_app_config(force_refresh=False):
    resources = current_resources()
    if resources is None:
        raise RuntimeError('Async application configuration requires a resource scope')
    resources.check_owner()
    async with resources.app_config_lock:
        now = time.time()
        cache = resources.app_config_cache
        generation = config._cache_generation
        valid = cache['generation'] == generation
        if not force_refresh and valid and cache['value'] is not None and now - cache['ts'] < config._TTL:
            return _validated(cache['value'])
        value = dict(config._FIELDS)
        try:
            stored = await load_setting(config._KEY)
        except Exception as exc:
            config.logger.warning('读取运行配置失败，使用最近成功配置: %s', type(exc).__name__)
            if valid and cache['value'] is not None and now - cache['loaded_at'] <= config._STALE_TTL:
                value = _validated(cache['value'])
            else:
                value = _validated(value)
            cache.update(ts=now, value=value, generation=generation)
            return dict(value)
        if isinstance(stored, dict):
            value.update({key: stored[key] for key in config._FIELDS if key in stored})
        value = _validated(value)
        value['import_task_timeout'] = max(60, min(600, int(value['import_task_timeout'])))
        # An update may commit while the read awaits IO. Keep the captured
        # generation so the next reader refreshes instead of accepting stale data.
        cache.update(ts=now, loaded_at=now, value=value, generation=generation)
        return dict(value)


async def update_app_config(patch):
    if not isinstance(patch, dict):
        raise ValueError('配置必须是 JSON 对象')
    value = await save_setting(config._KEY, patch, defaults=config._FIELDS, normalize=config._normalize_app_config)
    await run_sync_complete(config._invalidate_app_config_cache)
    return value
