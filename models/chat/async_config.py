"""Native settings access for online chat configuration."""
import time

from config import config
from client.async_resources import current_resources
from models.chat import intent
from models.exceptions import InvalidRequestException
from models.manager.async_settings import load_setting, save_setting
from utils.async_boundary import run_sync_complete


async def get_chat_config():
    resources = current_resources()
    if resources is None:
        raise RuntimeError('Async chat configuration requires a resource scope')
    resources.check_owner()
    async with resources.chat_config_lock:
        cache = resources.chat_config_cache
        generation = intent._config_generation
        now = time.time()
        if cache['generation'] == generation and cache['cfg'] is not None and now - cache['ts'] < intent._CONFIG_TTL:
            return dict(cache['cfg'])
        stored = await load_setting(config.CHAT_ROUTER_CONFIG_KEY)
        cfg = intent._merge_chat_config(stored)
        cache.update(ts=now, cfg=cfg, generation=generation)
        return dict(cfg)


async def update_chat_config(patch):
    if not isinstance(patch, dict):
        raise InvalidRequestException('配置必须是 JSON 对象')
    current = await get_chat_config()
    merged = await save_setting(config.CHAT_ROUTER_CONFIG_KEY, patch,
                                defaults=current, normalize=intent._normalize_chat_config)
    intent._invalidate_chat_config_cache()
    return merged
