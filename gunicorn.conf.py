import logging
import os
import uuid

from utils.runtime_logs import configure_application_logging, FORMAT

logging.basicConfig(level=getattr(logging, os.getenv("MYAI_LOG_LEVEL", "INFO").upper(), logging.INFO), format=FORMAT)
configure_application_logging()

from config import config as app_config

bind = f"{app_config.APP_HOST}:{app_config.APP_PORT}"
worker_class = "uvicorn.workers.UvicornWorker"
workers = app_config.GUNICORN_WORKERS
if workers > 1 and not app_config.CHROMA_SERVER_HOST:
    raise RuntimeError("多 Worker 必须配置 CHROMA_SERVER_HOST，连接独立 Chroma 服务")
threads = app_config.GUNICORN_THREADS
raw_env = [f"APP_THREADPOOL_THREADS={threads}"]
timeout = app_config.GUNICORN_TIMEOUT
preload_app = app_config.GUNICORN_PRELOAD_APP
if preload_app:
    raise RuntimeError("当前应用会初始化进程内原生资源，禁止 GUNICORN_PRELOAD_APP=true；请关闭预加载，让 worker 独立初始化")


def on_starting(server):
    os.environ["MYAI_AGENT_STUDIO_STARTUP_ID"] = uuid.uuid4().hex
    configure_application_logging()


def post_worker_init(worker):
    import client.redis_client as redis_mod
    import client.mysql_client as mysql_mod

    redis_mod._redis_instance = None
    mysql_mod.MySQLClient._instance = None
