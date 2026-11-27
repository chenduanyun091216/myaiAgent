
import os
import logging
from pathlib import Path
from models.knowledge_base.categories import CATEGORIES

#######################################################################
## x.x.x：大版本.生产版本.开发版本 @ 版本年月日
VERSION = "3.4.0 @ 2026.11.26"

TEST_MODEL = ""
#######################################################################

logger = logging.getLogger(__name__)

BASE_DIR = os.path.dirname(os.path.abspath(__file__))  # 项目根目录（模块级常量：类体内拼接路径用，类作用域不继承父类）

STATE_DIR = os.path.abspath(os.getenv('MYAI_STATE_DIR', os.path.join(BASE_DIR, '.myai-state')))


class AppConfig:
    """应用启动 / Worker（Gunicorn / uvicorn）"""
    MANAGER_CHAT_TOKENS_PER_SECOND = int(os.getenv('MYAI_MANAGER_CHAT_TOKENS_PER_SECOND', '100'))  # 管理台非流式回答的模拟输出速度（每秒字符/近似 token 数）
    MANAGER_CHAT_REWRITE_ENABLED = os.getenv('MYAI_MANAGER_CHAT_REWRITE_ENABLED', 'true').strip().lower() in {'1', 'true', 'yes', 'on'}  # 管理台查询改写开关的启动默认值，可由管理台运行配置覆盖
    CONFIG_MASTER_KEY = os.getenv('MYAI_CONFIG_MASTER_KEY', '')
    ENABLE_WICHAT = os.getenv('MYAI_ENABLE_WICHAT', '0') == '1'
    ENABLE_ABAO = os.getenv('MYAI_ENABLE_ABAO', '0') == '1'
    ENABLE_REGISTRATION = os.getenv('MYAI_ENABLE_REGISTRATION', '0') == '1'
    APP_HOST = os.getenv('MYAI_APP_HOST', '127.0.0.1')  # 本地 uvicorn/gunicorn 绑定地址
    APP_PORT = int(os.getenv('MYAI_APP_PORT', '28091'))  # 本地 uvicorn/gunicorn 监听端口
    APP_THREADPOOL_THREADS = int(os.getenv('MYAI_APP_THREADPOOL_THREADS', '8'))  # FastAPI 默认线程池令牌数
    LLM_STREAM_CUMULATIVE = os.getenv('MYAI_LLM_STREAM_CUMULATIVE', '0') == '1'
    GUNICORN_WORKERS = int(os.getenv('MYAI_GUNICORN_WORKERS', '1'))  # Gunicorn worker 进程数
    GUNICORN_THREADS = int(os.getenv('MYAI_GUNICORN_THREADS', '8'))  # 每个 Gunicorn worker 的线程数
    GUNICORN_TIMEOUT = int(os.getenv('MYAI_GUNICORN_TIMEOUT', '240'))  # 单请求超时秒数，覆盖 180 秒 LLM 请求截止时间
    GUNICORN_PRELOAD_APP = os.getenv('MYAI_GUNICORN_PRELOAD_APP', 'false').strip().lower() in {'1', 'true', 'yes', 'on'}  # create_app 会初始化外部客户端，默认由 worker 独立加载
    AGENT_STUDIO_DEFAULT_ENGINE = os.getenv('MYAI_AGENT_STUDIO_DEFAULT_ENGINE', 'agent').strip().lower()  # Agent Studio 默认引擎：agent 或 chat，可由管理台运行配置覆盖
    DATA_INTEGRATION_SCHEDULER_POLL_SECONDS = int(os.getenv('MYAI_DATA_INTEGRATION_SCHEDULER_POLL_SECONDS', '15'))
    DATA_INTEGRATION_BATCH_SIZE = int(os.getenv('MYAI_DATA_INTEGRATION_BATCH_SIZE', '500'))  # 数据集成每批处理的记录数
    DATA_IMPORT_BATCH_SIZE = int(os.getenv('MYAI_DATA_IMPORT_BATCH_SIZE', '500'))  # 数据导入每批写入的记录数
    DATA_IMPORT_MAX_FILE_BYTES = int(os.getenv('MYAI_DATA_IMPORT_MAX_FILE_BYTES', str(50 * 1024 * 1024)))  # 数据导入单个上传文件大小上限（字节）
    SCHEDULER_POLL_SECONDS = int(os.getenv('MYAI_SCHEDULER_POLL_SECONDS', '10'))  # 定时调度后台轮询间隔秒数
    SCHEDULER_MAX_WORKERS = int(os.getenv('MYAI_SCHEDULER_MAX_WORKERS', '2'))  # 定时调度同时执行的任务数
    MULTIWORKER_JOB_LEASE_SECONDS = max(30, int(os.getenv('MYAI_MULTIWORKER_JOB_LEASE_SECONDS', '90')))  # 多 worker 后台任务认领租约（秒），最小为 30 秒
    SCHEDULER_RUN_RETENTION_DAYS = int(os.getenv('MYAI_SCHEDULER_RUN_RETENTION_DAYS', '30'))  # 调度运行记录保留天数
    SCHEDULER_MAX_DETAIL_CHARS = int(os.getenv('MYAI_SCHEDULER_MAX_DETAIL_CHARS', '20000'))  # 单次调度运行详情最大字符数

    # 文件和工作流临时数据均放在项目目录之外；生产环境应将文件目录挂载为持久化卷。
    FILE_STORAGE_DIR = os.getenv('MYAI_FILE_STORAGE_DIR', os.path.join(STATE_DIR, "files"))  # 文件存储根目录，通过 MYAI_FILE_STORAGE_DIR 覆盖；生产环境应持久化挂载

    FILE_STORAGE_MAX_BYTES = int(os.getenv('MYAI_FILE_STORAGE_MAX_BYTES', str(256 * 1024 * 1024)))  # 文件存储单个文件大小上限（字节），不是目录总容量
    WORKFLOW_RUN_DIR = os.getenv('MYAI_WORKFLOW_RUN_DIR', os.path.join(STATE_DIR, 'workflow-runs'))  # 工作流运行临时文件根目录，包含输入暂存及旧版运行文件
    WORKFLOW_MAX_FILE_BYTES = int(os.getenv('MYAI_WORKFLOW_MAX_FILE_BYTES', str(20 * 1024 * 1024)))  # 工作流文件读取、生成等操作的大小上限（字节）
    WORKFLOW_MAX_OUTPUT_CHARS = int(os.getenv('MYAI_WORKFLOW_MAX_OUTPUT_CHARS', '50000'))  # 工作流输出文本字符数上限
    WORKFLOW_NODE_TIMEOUT = int(os.getenv('MYAI_WORKFLOW_NODE_TIMEOUT', '60'))  # 工作流节点默认执行超时（秒）
    WORKFLOW_PYTHON_TIMEOUT = int(os.getenv('MYAI_WORKFLOW_PYTHON_TIMEOUT', '30'))  # 工作流 Python 脚本执行超时（秒）
    WORKFLOW_MAX_DB_ROWS = int(os.getenv('MYAI_WORKFLOW_MAX_DB_ROWS', '1000'))  # 工作流数据库查询结果最大行数
    WORKFLOW_MAX_CONCURRENCY = int(os.getenv('MYAI_WORKFLOW_MAX_CONCURRENCY', '2'))  # 工作流运行并发上限
    WORKFLOW_MAX_PENDING_RUNS = max(0, int(os.getenv('MYAI_WORKFLOW_MAX_PENDING_RUNS', '0')))  # 工作流待处理运行数上限，0 表示不启用此限制
    WORKFLOW_MAX_QUEUED_FILE_BYTES = max(0, int(os.getenv('MYAI_WORKFLOW_MAX_QUEUED_FILE_BYTES', '0')))  # 工作流待处理输入文件累计大小上限（字节），0 表示不启用此限制
    WORKFLOW_RUN_HEARTBEAT_INTERVAL = int(os.getenv('MYAI_WORKFLOW_RUN_HEARTBEAT_INTERVAL', '20'))  # 工作流 worker 心跳间隔（秒）
    WORKFLOW_RUN_LEASE_SECONDS = int(os.getenv('MYAI_WORKFLOW_RUN_LEASE_SECONDS', '120'))  # 运行租约；实际值至少为心跳间隔的 3 倍

    OCR_MAX_CONCURRENCY = max(1, int(os.getenv('MYAI_OCR_MAX_CONCURRENCY', '2')))  # 每进程允许同时执行的 基础文字识别任务数，最小为 1
    OCR_REC_BATCH_NUM = int(os.getenv('MYAI_OCR_REC_BATCH_NUM', '12'))  # RapidOCR 每批处理的文本行数
    OCR_INTRA_OP_NUM_THREADS = int(os.getenv('MYAI_OCR_INTRA_OP_NUM_THREADS', '-1'))  # ONNX Runtime 算子内线程数；-1 时 RapidOCR 使用运行库默认策略
    OCR_CACHE_MAX_ENTRIES = int(os.getenv('MYAI_OCR_CACHE_MAX_ENTRIES', '64'))  # 通用 OCR 结果缓存的每进程最大条目数，0 禁用
    OCR_CACHE_TTL_SECONDS = int(os.getenv('MYAI_OCR_CACHE_TTL_SECONDS', '300'))  # 通用 OCR 结果缓存有效期（秒），0 禁用
    COMMON_TOOLS_PYTHON_IMAGE = os.getenv('MYAI_COMMON_TOOLS_PYTHON_IMAGE', 'python:3.12-slim')  # 常用工具 Python 执行沙箱使用的 Docker 镜像
    COMMON_TOOLS_PYTHON_TIMEOUT = int(os.getenv('MYAI_COMMON_TOOLS_PYTHON_TIMEOUT', '30'))  # 常用工具 Python 脚本执行超时（秒）


class CookieAuthConfig:
    """管理台登录参数加密与 Cookie 配置。"""
    # 该密钥仅用于管理台登录参数的前端加密/服务端解密，不再作为普通 API 鉴权凭据。
    COOKIE_AES_KEY = os.getenv('MYAI_COOKIE_AES_KEY', '')
    COOKIE_MAX_AGE_SECONDS = int(os.getenv('MYAI_COOKIE_MAX_AGE_SECONDS', '3600'))
    MANAGER_COOKIE_NAME = os.getenv('MYAI_MANAGER_COOKIE_NAME', 'myai_manager_session')  # 管理台登录会话 Cookie 名称。
    MANAGER_SESSION_SECRET = os.getenv('MYAI_MANAGER_SESSION_SECRET', '')
    MANAGER_SESSION_MAX_AGE_SECONDS = int(os.getenv('MYAI_MANAGER_SESSION_MAX_AGE_SECONDS', '3600'))  # 管理台登录会话有效时长，单位为秒。
    MANAGER_LOGIN_PRIVATE_KEY = os.getenv('MYAI_MANAGER_LOGIN_PRIVATE_KEY', '')


class ChromaConfig:
    """ChromaDB / Embedding"""
    CHROMA_COLLECTION_NAME = 'default'  # 默认 ChromaDB collection 名称
    CHROMA_PERSIST_DIR = os.getenv('MYAI_CHROMA_PERSIST_DIR', os.path.join(STATE_DIR, 'chroma'))  # ChromaDB 本地持久化目录
    CHROMA_SERVER_HOST = os.getenv('MYAI_CHROMA_SERVER_HOST', '').strip()  # 远程 ChromaDB 主机；留空使用本地持久化模式
    CHROMA_SERVER_PORT = int(os.getenv('MYAI_CHROMA_SERVER_PORT', '8000'))  # 远程 ChromaDB 服务端口
    EMBEDDING_MODEL = os.getenv('MYAI_EMBEDDING_MODEL', 'BAAI/bge-small-zh-v1.5')  # 默认向量模型名称
    # EMBEDDING_MODEL = os.getenv('MYAI_EMBEDDING_MODEL', 'jinaai/jina-embeddings-v2-base-zh')   # 该模型相对更吃资源，如果服务器配置低就不建议使用了
    EMBEDDING_CACHE_DIR = os.path.join(BASE_DIR, 'embedding_models')  # sentence-transformers 模型缓存目录
    IMPORT_MAX_FILE_BYTES = int(os.getenv('MYAI_IMPORT_MAX_FILE_BYTES', str(50 * 1024 * 1024)))  # 知识库导入单个文件大小上限（字节），可由管理台运行配置覆盖
    IMPORT_TASK_TIMEOUT = int(os.getenv('MYAI_IMPORT_TASK_TIMEOUT', '300'))  # 知识库导入任务超时默认值（秒），可由管理台运行配置覆盖


class SessionConfig:
    """会话记忆 / Session Chat"""
    DEFAULT_NAME_CODE = os.getenv('MYAI_DEFAULT_NAME_CODE', 'default')  # 未传 name_code 时使用的默认用户编码
    MAX_SESSION_MESSAGES = 30  # 超过此条数自动压缩历史（代码级常量，无环境变量）
    SESSION_SUMMARIZE_ROUNDS = 10  # 超过此轮数自动摘要压缩（③动态引用：session_view.py 用 getattr 读取）


class RedisConfig:
    """Redis 连接 / 通用 Cache / 各 key 前缀"""
    # 连接参数为环境级（基类中性默认，Test/Production 覆盖；②仅环境变量）
    REDIS_HOST = os.getenv('MYAI_REDIS_HOST', '')  # Redis 主机
    REDIS_PORT = int(os.getenv('MYAI_REDIS_PORT', 6379))  # Redis 端口
    REDIS_PASSWORD = os.getenv('MYAI_REDIS_PASSWORD', '')  # Redis 密码
    REDIS_DB = int(os.getenv('MYAI_REDIS_DB', 0))  # Redis DB 编号
    REDIS_CONNECT_TIMEOUT = int(os.getenv('MYAI_REDIS_CONNECT_TIMEOUT', '3'))  # Redis 建连超时秒数
    REDIS_SOCKET_TIMEOUT = int(os.getenv('MYAI_REDIS_SOCKET_TIMEOUT', '3'))  # Redis 读写超时秒数
    REDIS_FAILURE_COOLDOWN = float(os.getenv('MYAI_REDIS_FAILURE_COOLDOWN', '1'))  # 连接失败后的快速失败窗口
    REDIS_HEALTH_CHECK_INTERVAL = int(os.getenv('MYAI_REDIS_HEALTH_CHECK_INTERVAL', '30'))  # Redis 连接健康检查间隔秒数（长连接空闲超过该秒数时先 PING 再执行，防半开连接）
    # 通用 LLM 请求缓存（7 天过期）
    CACHE_TTL = 3600 * 24 * 7  # LLM 缓存保留时间（7 天，代码级常量）
    CACHE_PREFIX = os.getenv('MYAI_CACHE_PREFIX', 'llm_cache:')  # 通用 LLM 请求缓存 Redis key 前缀
    CACHE_SCAN_COUNT = int(os.getenv('MYAI_CACHE_SCAN_COUNT', '100'))  # Redis SCAN 每批读取数量
    CACHE_LIST_DEFAULT_PAGE_SIZE = int(os.getenv('MYAI_CACHE_LIST_DEFAULT_PAGE_SIZE', '20'))  # 缓存列表默认分页大小
    CACHE_LIST_MAX_PAGE_SIZE = int(os.getenv('MYAI_CACHE_LIST_MAX_PAGE_SIZE', '100'))  # 缓存列表最大分页大小
    # Redis key 前缀（会话消息 / 用户映射 / 提示词模板）
    SESSION_KEY_PREFIX = os.getenv('MYAI_SESSION_KEY_PREFIX', 'session:')  # 会话消息 Redis key 前缀
    USER_SESSIONS_KEY_PREFIX = os.getenv('MYAI_USER_SESSIONS_KEY_PREFIX', 'user:')  # 用户-会话映射 Redis key 前缀
    USER_SESSIONS_KEY_SUFFIX = os.getenv('MYAI_USER_SESSIONS_KEY_SUFFIX', ':sessions')  # 用户-会话映射 Redis key 后缀
    TEMPLATE_CACHE_PREFIX = os.getenv('MYAI_TEMPLATE_CACHE_PREFIX', 'template:')  # 提示词模板 Redis key 前缀


class DatabaseConfig:
    """MySQL 连接（环境级：基类中性默认，Test/Production 覆盖）"""
    MYSQL_HOST = os.getenv('MYAI_MYSQL_HOST', '')  # MySQL 主机
    MYSQL_PORT = int(os.getenv('MYAI_MYSQL_PORT', 3306))  # MySQL 端口
    MYSQL_USER = os.getenv('MYAI_MYSQL_USER', '')  # MySQL 用户
    MYSQL_PASSWORD = os.getenv('MYAI_MYSQL_PASSWORD', '')  # MySQL 密码
    MYSQL_DATABASE = os.getenv('MYAI_MYSQL_DATABASE', '')  # MySQL 数据库
    MYSQL_CHARSET = 'utf8mb4'  # MySQL 字符集
    DATABASE_WORKBENCH_AI_SQL_EXAMPLES_FILE = os.getenv('MYAI_DATABASE_WORKBENCH_AI_SQL_EXAMPLES_FILE', '').strip()  # 数据库工作台 AI SQL 示例文件路径；留空不指定外部示例文件


class LLMGatewayConfig:
    """LLM 网关参数（环境级：基类中性默认，Test/Production 覆盖；②仅环境变量）"""
    LLM_BASE_URL = os.getenv('MYAI_LLM_BASE_URL', '')  # 通用 LLM base_url
    LLM_API_KEY = os.getenv('MYAI_LLM_API_KEY', '')  # 通用 LLM API Key
    LLM_MODEL = os.getenv('MYAI_LLM_MODEL', '')  # 通用 LLM 模型名
    LLM_TEMPERATURE = float(os.getenv('MYAI_LLM_TEMPERATURE', '0.7'))  # 普通对话温度
    LLM_TOP_P = float(os.getenv('MYAI_LLM_TOP_P', '1.0'))  # 普通对话 top_p
    LLM_TIMEOUT = int(os.getenv('MYAI_LLM_TIMEOUT', '300'))  # LLM 请求总超时秒数


class LLMGovernConfig:
    """通用 LLM 请求治理（所有模块共享的兜底参数）"""
    # 各 SQL 引擎在自己的 llm.py 中叠加专用限流/并发参数。
    # 注意：LLM_REQUEST_MIN_INTERVAL 实际只作用于 llm_gate 的 default 通道
    # （通用对话 client/llm_client.py），sqlsearch 各走独立命名通道，不继承此值。
    LLM_REQUEST_MIN_INTERVAL = float(os.getenv('MYAI_LLM_REQUEST_MIN_INTERVAL', '0'))         # 两次 LLM 请求最小间隔（秒）；0=关闭
    LLM_REQUEST_MAX_RETRIES = int(os.getenv('MYAI_LLM_REQUEST_MAX_RETRIES', '3'))             # 通用重试次数；SQL Agent 未单独配置时沿用同名环境变量
    LLM_REQUEST_BACKOFF_BASE = float(os.getenv('MYAI_LLM_REQUEST_BACKOFF_BASE', '1.0'))       # 重试退避基数（秒）（③动态引用：agent_nl2sql/llm.py 用 getattr 读取）
    LLM_REQUEST_BACKOFF_MAX = float(os.getenv('MYAI_LLM_REQUEST_BACKOFF_MAX', '3.0'))         # 重试退避上限（秒）（③动态引用：agent_nl2sql/llm.py 用 getattr 读取）
    LLM_CONNECT_TIMEOUT = int(os.getenv('MYAI_LLM_CONNECT_TIMEOUT', '10'))                    # LLM HTTP 建连超时秒数


class ChatRouterConfig:
    """Chat 路由动态配置（/myai/chat 模式路由，①Redis 热更新默认值）"""
    # llm = 直接对话（无注入）；search = 数据查询/知识检索（先 SQL Agent 查数，未命中再向量检索）
    # 实际生效配置可动态写入 Redis key `myai:chat:router:config`，此处仅为默认值兜底
    CHAT_ROUTER_CONFIG_KEY = 'myai:chat:router:config'  # Redis 中保存 /myai/chat 路由动态配置的 key
    CHAT_ROUTER_CONFIG_TTL = float(os.getenv('MYAI_CHAT_ROUTER_CONFIG_TTL', '5.0'))  # 读取 Redis 动态配置的本机内存缓存秒数
    CHAT_ROUTER_DEFAULT_MODE = 'llm'                 # 前端未传 mode 时的默认模式（search=数据查询/知识检索）
    CHAT_ROUTER_DEFAULT_CONFIG = {                   # /myai/chat 路由动态配置缺失时使用的默认配置
        "sql_enabled": False,                        # 未配置业务表白名单时不默认查询任何数据库表
        "sql_table_scope": [],                       # 查数时限制的数据库表；启用 SQL 前必须显式配置
        "sql_history_rounds": 2,          # 旧配置兼容；缺少 query_rewrite_history_rounds 时作为回退
        "query_rewrite_history_rounds": 3, # 查询改写使用的最近对话轮数（SQL/RAG 共用）
        "rag_enabled": True,              # 知识分支开关
        "rag_collection": ["default", *(item['collection_name'] for item in CATEGORIES)],
        "rag_top_k": 20,                  # RRF 合并后交给 reranker 的候选数
        "rerank_enabled": True,           # ONNX INT8 重排序开关
        "rag_llm_top_n": 8,                # 最终送入 LLM 并返回为知识引用的文档数
        "privacy_enabled": True,          # 隐私保护开关：True 时对查询结果中的电话/地址/身份证等敏感信息打码
    }

class RAGConfig:
    """RAG 检索（models/chat_router.py retrieve_documents；②仅环境变量）"""
    # 关键词路为 BM25 + 倒排索引缓存（TTL 内不重复全量扫描），向量路始终实时查询
    RAG_BM25_K1 = float(os.getenv('MYAI_RAG_BM25_K1', '1.5'))              # BM25 词频饱和参数 k1（越大词频影响越弱，常用 1.2~2.0）
    RAG_BM25_B = float(os.getenv('MYAI_RAG_BM25_B', '0.75'))                # BM25 文档长度归一化 b（0~1，越大对长文档惩罚越强）
    RAG_INDEX_TTL = int(os.getenv('MYAI_RAG_INDEX_TTL', '300'))             # 关键词路倒排索引缓存秒数（写库同步后最迟 TTL 后生效）
    RAG_INDEX_CACHE_MAX_ENTRIES = max(0, int(os.getenv('MYAI_RAG_INDEX_CACHE_MAX_ENTRIES', '0')))  # 0 保留原有缓存数量行为
    RAG_VECTOR_KEYWORDS = int(os.getenv('MYAI_RAG_VECTOR_KEYWORDS', '3'))   # 向量多路查询额外关键词数（整句 + 前 N 个关键词）
    RAG_VECTOR_WEIGHT = float(os.getenv('MYAI_RAG_VECTOR_WEIGHT', '0.7'))   # RRF 语义通道权重
    RAG_KEYWORD_WEIGHT = float(os.getenv('MYAI_RAG_KEYWORD_WEIGHT', '0.3')) # RRF 关键词通道权重
    RAG_TIMEOUT_SECONDS = float(os.getenv("MYAI_RAG_TIMEOUT_SECONDS", "15"))
    RAG_COMPARE_QUERY_ENABLED = os.getenv("MYAI_RAG_COMPARE_QUERY_ENABLED", "true").lower() in {"1", "true"}
    RAG_LLM_MAX_CHARS = int(os.getenv('MYAI_RAG_LLM_MAX_CHARS', '12000'))   # 最终注入 LLM 的知识正文字符预算
    RAG_HIERARCHY_MAX_CHUNKS = int(os.getenv('MYAI_RAG_HIERARCHY_MAX_CHUNKS', '6'))  # 单个层级命中最多补全的子块数
    RAG_HIERARCHY_MAX_CHARS = int(os.getenv('MYAI_RAG_HIERARCHY_MAX_CHARS', '4000'))  # 单个层级命中的正文上限
    RAG_REFERENCE_MAX_CHARS = int(os.getenv('MYAI_RAG_REFERENCE_MAX_CHARS', '1000'))  # 单条前端/会话引用正文上限
    RERANK_MODEL_DIR = os.getenv('MYAI_RERANK_MODEL_DIR', os.path.join(BASE_DIR, 'reranker_models', 'bge-reranker-base'))  # ONNX INT8 模型与 tokenizer 目录
    RERANK_MODEL_FILE = os.getenv('MYAI_RERANK_MODEL_FILE', 'model_int8.onnx')  # 模型目录内的动态 INT8 ONNX 文件名
    RERANK_MIN_SCORE = os.getenv('MYAI_RERANK_MIN_SCORE', '').strip()           # 部署域标定后的显式阈值；留空时不按分数拒答
    RERANK_CALIBRATION_FILE = os.getenv('MYAI_RERANK_CALIBRATION_FILE', '').strip()  # 可选的模型 hash 绑定标定文件
    RERANK_MAX_LENGTH = int(os.getenv('MYAI_RERANK_MAX_LENGTH', '512'))      # query + passage 最大 token 数，超长时截断 passage
    RERANK_WINDOW_CHARS = int(os.getenv('MYAI_RERANK_WINDOW_CHARS', '380'))  # 长文档进入 Rerank 时的字符窗口大小
    RERANK_WINDOW_OVERLAP = int(os.getenv('MYAI_RERANK_WINDOW_OVERLAP', '60'))  # 长文档 Rerank 窗口重叠字符数
    RERANK_BATCH_SIZE = int(os.getenv('MYAI_RERANK_BATCH_SIZE', '4'))        # 4C CPU 单次推理批量，避免大 batch 拉高内存与尾延迟
    RERANK_INTRA_OP_THREADS = int(os.getenv('MYAI_RERANK_INTRA_OP_THREADS', '4'))  # ONNX 单请求算子线程数
    RERANK_MAX_CONCURRENCY = int(os.getenv('MYAI_RERANK_MAX_CONCURRENCY', '2'))  # 单 worker 同时执行 rerank 的请求数；默认与 4 线程 ONNX 推理匹配 8 核主机


class VectorConfig:
    """Vector documents / Redis sync"""
    VECTOR_SYNC_BATCH_SIZE = int(os.getenv('MYAI_VECTOR_SYNC_BATCH_SIZE', '200'))  # ChromaDB/Redis 同步时每批处理的文档数


class Config(AppConfig, CookieAuthConfig, ChromaConfig, SessionConfig, RedisConfig, DatabaseConfig,
             LLMGatewayConfig, LLMGovernConfig, ChatRouterConfig,
             RAGConfig, VectorConfig):
    """汇总配置类：多重继承合并所有功能分区。

    业务代码统一通过 `config.X` 平铺访问（config 为 Test/Production 实例），
    本类仅提供 BASE_DIR 兼容（模块级 BASE_DIR 的同名镜像，供 Config.BASE_DIR 类级访问）。
    """
    BASE_DIR = BASE_DIR  # 兼容 Config.BASE_DIR 及 config.BASE_DIR 的项目根目录访问



def chat_model_options(_env):
    from models.manager.connections import list_connections

    return {item["id"]: item["name"] for item in list_connections("model")["items"] if item["enabled"]}


ENV = os.getenv('MYAI_APP_ENV', 'production')
config = Config()


def validate_install_configuration():
    required = {
        'MYAI_MYSQL_HOST': config.MYSQL_HOST,
        'MYAI_MYSQL_USER': config.MYSQL_USER,
        'MYAI_MYSQL_DATABASE': config.MYSQL_DATABASE,
        'MYAI_REDIS_HOST': config.REDIS_HOST,
    }
    missing = [name for name, value in required.items() if not str(value).strip()]
    if missing:
        raise RuntimeError('缺少 MyAIAgent 安装参数：' + '、'.join(missing))
    if len(config.COOKIE_AES_KEY.encode('utf-8')) not in (16, 24, 32):
        raise RuntimeError('MYAI_COOKIE_AES_KEY 必须是 16、24 或 32 字节')
    if len(config.MANAGER_SESSION_SECRET.encode('utf-8')) < 32:
        raise RuntimeError('MYAI_MANAGER_SESSION_SECRET 至少需要 32 字节')
    if config.ENABLE_ABAO and not config.ENABLE_WICHAT:
        raise RuntimeError('启用 A宝前须启用 WiChat')
    project = Path(BASE_DIR)
    inherited = tuple(path.resolve() for path in (
        project / 'chroma_db', project / 'logs', project.parent / 'jxaiAgent',
        project.parent / 'jxai-files', Path.home() / 'jxai-state',
    ))
    directories = {
        'MYAI_STATE_DIR': STATE_DIR,
        'MYAI_FILE_STORAGE_DIR': config.FILE_STORAGE_DIR,
        'MYAI_CHROMA_PERSIST_DIR': config.CHROMA_PERSIST_DIR,
        'MYAI_WORKFLOW_RUN_DIR': config.WORKFLOW_RUN_DIR,
        'MYAI_LOG_DIR': os.getenv('MYAI_LOG_DIR') or Path(STATE_DIR) / 'logs',
    }
    for name, path in directories.items():
        if any(Path(path).resolve().is_relative_to(directory) for directory in inherited):
            raise RuntimeError(f'{name} 指向原项目或继承运行目录，请指定 MyAIAgent 独立目录')
