import os
from pathlib import Path

from models.knowledge_base.categories import CATEGORIES


# 管理台展示的版本号与发布日期
VERSION = "3.4.0 @ 2026.11.26"

# 项目根目录
BASE_DIR = os.path.dirname(os.path.abspath(__file__))

# 运行环境，testing 使用独立的本地测试配置
ENV = os.getenv('MYAI_APP_ENV', 'production')

# 本地测试状态目录
TEST_STATE_DIR = Path(BASE_DIR) / '.myai-state' / 'local-test' / 'app'

# 当前环境的运行状态根目录
STATE_DIR = str(TEST_STATE_DIR) if ENV == 'testing' else os.path.abspath(
    os.getenv('MYAI_STATE_DIR', os.path.join(BASE_DIR, '.myai-state'))
)


class AppConfig:
    """应用启动、功能开关与管理台默认参数。"""

    # 本地 uvicorn/gunicorn 绑定地址
    APP_HOST = os.getenv('MYAI_APP_HOST', '127.0.0.1')

    # 本地 uvicorn/gunicorn 监听端口
    APP_PORT = int(os.getenv('MYAI_APP_PORT', '28091'))

    # FastAPI 默认线程池令牌数
    APP_THREADPOOL_THREADS = int(os.getenv('MYAI_APP_THREADPOOL_THREADS', '8'))

    # Gunicorn worker 进程数
    GUNICORN_WORKERS = int(os.getenv('MYAI_GUNICORN_WORKERS', '1'))

    # 每个 Gunicorn worker 的线程数
    GUNICORN_THREADS = int(os.getenv('MYAI_GUNICORN_THREADS', '8'))

    # Gunicorn worker 超时（秒）
    GUNICORN_TIMEOUT = int(os.getenv('MYAI_GUNICORN_TIMEOUT', '240'))

    # create_app 会初始化外部客户端，默认由 worker 独立加载
    GUNICORN_PRELOAD_APP = os.getenv('MYAI_GUNICORN_PRELOAD_APP', 'false').strip().lower() in {'1', 'true', 'yes', 'on'}

    # 是否启用 WiChat
    ENABLE_WICHAT = os.getenv('MYAI_ENABLE_WICHAT', '0') == '1'

    # 是否启用 A宝，启用时需要同时启用 WiChat
    ENABLE_ABAO = os.getenv('MYAI_ENABLE_ABAO', '0') == '1'

    # 是否开放管理台公开注册
    ENABLE_REGISTRATION = os.getenv('MYAI_ENABLE_REGISTRATION', '0') == '1'

    # 管理台模型与数据源凭据的加密主密钥
    CONFIG_MASTER_KEY = os.getenv('MYAI_CONFIG_MASTER_KEY', '')

    # 管理台非流式回答的模拟输出速度（每秒字符/近似 token 数）
    MANAGER_CHAT_TOKENS_PER_SECOND = int(os.getenv('MYAI_MANAGER_CHAT_TOKENS_PER_SECOND', '100'))

    # 管理台查询改写开关的启动默认值，可由管理台运行配置覆盖
    MANAGER_CHAT_REWRITE_ENABLED = os.getenv('MYAI_MANAGER_CHAT_REWRITE_ENABLED', 'true').strip().lower() in {'1', 'true', 'yes', 'on'}

    # Agent Studio 默认引擎：agent 或 chat，可由管理台运行配置覆盖
    AGENT_STUDIO_DEFAULT_ENGINE = os.getenv('MYAI_AGENT_STUDIO_DEFAULT_ENGINE', 'agent').strip().lower()


class DataTaskConfig:
    """数据集成、数据导入与定时任务。"""

    # 数据集成调度轮询间隔（秒）
    DATA_INTEGRATION_SCHEDULER_POLL_SECONDS = int(os.getenv('MYAI_DATA_INTEGRATION_SCHEDULER_POLL_SECONDS', '15'))

    # 数据集成每批处理的记录数
    DATA_INTEGRATION_BATCH_SIZE = int(os.getenv('MYAI_DATA_INTEGRATION_BATCH_SIZE', '500'))

    # 数据导入每批写入的记录数
    DATA_IMPORT_BATCH_SIZE = int(os.getenv('MYAI_DATA_IMPORT_BATCH_SIZE', '500'))

    # 数据导入单个上传文件大小上限（字节）
    DATA_IMPORT_MAX_FILE_BYTES = int(os.getenv('MYAI_DATA_IMPORT_MAX_FILE_BYTES', str(50 * 1024 * 1024)))

    # 定时调度后台轮询间隔秒数
    SCHEDULER_POLL_SECONDS = int(os.getenv('MYAI_SCHEDULER_POLL_SECONDS', '10'))

    # 定时调度同时执行的任务数
    SCHEDULER_MAX_WORKERS = int(os.getenv('MYAI_SCHEDULER_MAX_WORKERS', '2'))

    # 多 worker 后台任务认领租约（秒），最小为 30 秒
    MULTIWORKER_JOB_LEASE_SECONDS = max(30, int(os.getenv('MYAI_MULTIWORKER_JOB_LEASE_SECONDS', '90')))

    # 调度运行记录保留天数
    SCHEDULER_RUN_RETENTION_DAYS = int(os.getenv('MYAI_SCHEDULER_RUN_RETENTION_DAYS', '30'))

    # 单次调度运行详情最大字符数
    SCHEDULER_MAX_DETAIL_CHARS = int(os.getenv('MYAI_SCHEDULER_MAX_DETAIL_CHARS', '20000'))


class FileStorageConfig:
    """文件存储目录与文件大小限制。"""

    # 文件存储根目录，生产环境应挂载持久化卷
    FILE_STORAGE_DIR = os.getenv('MYAI_FILE_STORAGE_DIR', os.path.join(STATE_DIR, "files"))

    # 文件存储中单个文件的大小上限（字节）
    FILE_STORAGE_MAX_BYTES = int(os.getenv('MYAI_FILE_STORAGE_MAX_BYTES', str(256 * 1024 * 1024)))


class WorkflowConfig:
    """工作流文件、执行限制与 worker 租约。"""

    # 工作流运行临时文件根目录，包含输入暂存及旧版运行文件
    WORKFLOW_RUN_DIR = os.getenv('MYAI_WORKFLOW_RUN_DIR', os.path.join(STATE_DIR, 'workflow-runs'))

    # 工作流文件读取、生成等操作的大小上限（字节）
    WORKFLOW_MAX_FILE_BYTES = int(os.getenv('MYAI_WORKFLOW_MAX_FILE_BYTES', str(20 * 1024 * 1024)))

    # 工作流输出文本字符数上限
    WORKFLOW_MAX_OUTPUT_CHARS = int(os.getenv('MYAI_WORKFLOW_MAX_OUTPUT_CHARS', '50000'))

    # 工作流节点默认执行超时（秒）
    WORKFLOW_NODE_TIMEOUT = int(os.getenv('MYAI_WORKFLOW_NODE_TIMEOUT', '60'))

    # 工作流 Python 脚本执行超时（秒）
    WORKFLOW_PYTHON_TIMEOUT = int(os.getenv('MYAI_WORKFLOW_PYTHON_TIMEOUT', '30'))

    # 工作流数据库查询结果最大行数
    WORKFLOW_MAX_DB_ROWS = int(os.getenv('MYAI_WORKFLOW_MAX_DB_ROWS', '1000'))

    # 工作流运行并发上限
    WORKFLOW_MAX_CONCURRENCY = int(os.getenv('MYAI_WORKFLOW_MAX_CONCURRENCY', '2'))

    # 工作流待处理运行数上限，0 表示不启用此限制
    WORKFLOW_MAX_PENDING_RUNS = max(0, int(os.getenv('MYAI_WORKFLOW_MAX_PENDING_RUNS', '0')))

    # 工作流待处理输入文件累计大小上限（字节），0 表示不启用此限制
    WORKFLOW_MAX_QUEUED_FILE_BYTES = max(0, int(os.getenv('MYAI_WORKFLOW_MAX_QUEUED_FILE_BYTES', '0')))

    # 工作流 worker 心跳间隔（秒）
    WORKFLOW_RUN_HEARTBEAT_INTERVAL = int(os.getenv('MYAI_WORKFLOW_RUN_HEARTBEAT_INTERVAL', '20'))

    # 运行租约；实际值至少为心跳间隔的 3 倍
    WORKFLOW_RUN_LEASE_SECONDS = int(os.getenv('MYAI_WORKFLOW_RUN_LEASE_SECONDS', '120'))


class OCRConfig:
    """文字识别并发、运行线程和结果缓存。"""

    # 每进程允许同时执行的 基础文字识别任务数，最小为 1
    OCR_MAX_CONCURRENCY = max(1, int(os.getenv('MYAI_OCR_MAX_CONCURRENCY', '2')))

    # RapidOCR 每批处理的文本行数
    OCR_REC_BATCH_NUM = int(os.getenv('MYAI_OCR_REC_BATCH_NUM', '12'))

    # ONNX Runtime 算子内线程数；-1 时 RapidOCR 使用运行库默认策略
    OCR_INTRA_OP_NUM_THREADS = int(os.getenv('MYAI_OCR_INTRA_OP_NUM_THREADS', '-1'))

    # 通用 OCR 结果缓存的每进程最大条目数，0 禁用
    OCR_CACHE_MAX_ENTRIES = int(os.getenv('MYAI_OCR_CACHE_MAX_ENTRIES', '64'))

    # 通用 OCR 结果缓存有效期（秒），0 禁用
    OCR_CACHE_TTL_SECONDS = int(os.getenv('MYAI_OCR_CACHE_TTL_SECONDS', '300'))


class CommonToolsConfig:
    """常用工具的 Python 执行环境。"""

    # 常用工具 Python 脚本执行超时（秒）
    COMMON_TOOLS_PYTHON_TIMEOUT = int(os.getenv('MYAI_COMMON_TOOLS_PYTHON_TIMEOUT', '30'))


class CookieAuthConfig:
    """管理台登录参数加密与 Cookie 配置。"""

    # 管理台登录参数及适用 JSON API 数据的 AES 密钥
    COOKIE_AES_KEY = os.getenv('MYAI_COOKIE_AES_KEY', '')

    # 管理台登录会话 Cookie 名称。
    MANAGER_COOKIE_NAME = os.getenv('MYAI_MANAGER_COOKIE_NAME', 'myai_manager_session')

    # 管理台会话 Cookie 的签名密钥
    MANAGER_SESSION_SECRET = os.getenv('MYAI_MANAGER_SESSION_SECRET', '')

    # 管理台登录会话有效时长，单位为秒。
    MANAGER_SESSION_MAX_AGE_SECONDS = int(os.getenv('MYAI_MANAGER_SESSION_MAX_AGE_SECONDS', '3600'))

    # 管理台登录凭据加密使用的 RSA 私钥
    MANAGER_LOGIN_PRIVATE_KEY = os.getenv('MYAI_MANAGER_LOGIN_PRIVATE_KEY', '')


class ChromaConfig:
    """ChromaDB、向量模型与知识库导入。"""

    # 默认 ChromaDB collection 名称
    CHROMA_COLLECTION_NAME = 'default'

    # ChromaDB 本地持久化目录
    CHROMA_PERSIST_DIR = os.getenv('MYAI_CHROMA_PERSIST_DIR', os.path.join(STATE_DIR, 'chroma'))

    # 远程 ChromaDB 主机；留空使用本地持久化模式
    CHROMA_SERVER_HOST = os.getenv('MYAI_CHROMA_SERVER_HOST', '').strip()

    # 远程 ChromaDB 服务端口
    CHROMA_SERVER_PORT = int(os.getenv('MYAI_CHROMA_SERVER_PORT', '8000'))

    # 默认向量模型名称
    EMBEDDING_MODEL = os.getenv('MYAI_EMBEDDING_MODEL', 'BAAI/bge-small-zh-v1.5')

    # 知识库导入单个文件大小上限（字节），可由管理台运行配置覆盖
    IMPORT_MAX_FILE_BYTES = int(os.getenv('MYAI_IMPORT_MAX_FILE_BYTES', str(50 * 1024 * 1024)))

    # 知识库导入任务超时默认值（秒），可由管理台运行配置覆盖
    IMPORT_TASK_TIMEOUT = int(os.getenv('MYAI_IMPORT_TASK_TIMEOUT', '300'))


class SessionConfig:
    """会话记忆 / Session Chat"""

    # 未传 name_code 时使用的默认用户编码
    DEFAULT_NAME_CODE = os.getenv('MYAI_DEFAULT_NAME_CODE', 'default')


class RedisConfig:
    """Redis 连接、缓存分页与键前后缀。"""

    # Redis 主机
    REDIS_HOST = os.getenv('MYAI_REDIS_HOST', '')

    # Redis 端口
    REDIS_PORT = int(os.getenv('MYAI_REDIS_PORT', 6379))

    # Redis 密码
    REDIS_PASSWORD = os.getenv('MYAI_REDIS_PASSWORD', '')

    # Redis DB 编号
    REDIS_DB = int(os.getenv('MYAI_REDIS_DB', 0))

    # Redis 建连超时秒数
    REDIS_CONNECT_TIMEOUT = int(os.getenv('MYAI_REDIS_CONNECT_TIMEOUT', '3'))

    # Redis 读写超时秒数
    REDIS_SOCKET_TIMEOUT = int(os.getenv('MYAI_REDIS_SOCKET_TIMEOUT', '3'))

    # 连接失败后的快速失败窗口
    REDIS_FAILURE_COOLDOWN = float(os.getenv('MYAI_REDIS_FAILURE_COOLDOWN', '1'))

    # Redis 连接健康检查间隔秒数（长连接空闲超过该秒数时先 PING 再执行，防半开连接）
    REDIS_HEALTH_CHECK_INTERVAL = int(os.getenv('MYAI_REDIS_HEALTH_CHECK_INTERVAL', '30'))

    # 通用 LLM 请求缓存 Redis key 前缀
    CACHE_PREFIX = os.getenv('MYAI_CACHE_PREFIX', 'llm_cache:')

    # Redis SCAN 每批读取数量
    CACHE_SCAN_COUNT = int(os.getenv('MYAI_CACHE_SCAN_COUNT', '100'))

    # 缓存列表默认分页大小
    CACHE_LIST_DEFAULT_PAGE_SIZE = int(os.getenv('MYAI_CACHE_LIST_DEFAULT_PAGE_SIZE', '20'))

    # 缓存列表最大分页大小
    CACHE_LIST_MAX_PAGE_SIZE = int(os.getenv('MYAI_CACHE_LIST_MAX_PAGE_SIZE', '100'))

    # 提示词模板 Redis key 前缀
    TEMPLATE_CACHE_PREFIX = os.getenv('MYAI_TEMPLATE_CACHE_PREFIX', 'template:')


class DatabaseConfig:
    """系统 MySQL 连接与数据库工作台配置。"""

    # MySQL 主机
    MYSQL_HOST = os.getenv('MYAI_MYSQL_HOST', '')

    # MySQL 端口
    MYSQL_PORT = int(os.getenv('MYAI_MYSQL_PORT', 3306))

    # MySQL 用户
    MYSQL_USER = os.getenv('MYAI_MYSQL_USER', '')

    # MySQL 密码
    MYSQL_PASSWORD = os.getenv('MYAI_MYSQL_PASSWORD', '')

    # MySQL 数据库
    MYSQL_DATABASE = os.getenv('MYAI_MYSQL_DATABASE', '')

    # 数据库工作台 AI SQL 示例文件路径；留空不指定外部示例文件
    DATABASE_WORKBENCH_AI_SQL_EXAMPLES_FILE = os.getenv('MYAI_DATABASE_WORKBENCH_AI_SQL_EXAMPLES_FILE', '').strip()


class LLMGatewayConfig:
    """通用 LLM 网关及请求默认参数。"""

    # 数据库工作台 SQL 草稿缓存键使用的网关地址字段
    LLM_BASE_URL = os.getenv('MYAI_LLM_BASE_URL', '')

    # 数据库工作台 SQL 草稿缓存键使用的模型名称字段
    LLM_MODEL = os.getenv('MYAI_LLM_MODEL', '')

    # 普通对话温度
    LLM_TEMPERATURE = float(os.getenv('MYAI_LLM_TEMPERATURE', '0.7'))

    # 普通对话 top_p
    LLM_TOP_P = float(os.getenv('MYAI_LLM_TOP_P', '1.0'))

    # LLM 请求总超时秒数
    LLM_TIMEOUT = int(os.getenv('MYAI_LLM_TIMEOUT', '300'))

    # 是否按累计文本解析上游 LLM 流式响应
    LLM_STREAM_CUMULATIVE = os.getenv('MYAI_LLM_STREAM_CUMULATIVE', '0') == '1'


class LLMGovernConfig:
    """通用 LLM 请求限流、重试与连接超时。"""

    # 通用 LLM default 通道两次请求的最小间隔（秒），0 表示关闭
    LLM_REQUEST_MIN_INTERVAL = float(os.getenv('MYAI_LLM_REQUEST_MIN_INTERVAL', '0'))

    # 通用重试次数；SQL Agent 未单独配置时沿用同名环境变量
    LLM_REQUEST_MAX_RETRIES = int(os.getenv('MYAI_LLM_REQUEST_MAX_RETRIES', '3'))

    # LLM 请求重试退避基数（秒）
    LLM_REQUEST_BACKOFF_BASE = float(os.getenv('MYAI_LLM_REQUEST_BACKOFF_BASE', '1.0'))

    # LLM 请求重试退避上限（秒）
    LLM_REQUEST_BACKOFF_MAX = float(os.getenv('MYAI_LLM_REQUEST_BACKOFF_MAX', '3.0'))

    # LLM HTTP 建连超时秒数
    LLM_CONNECT_TIMEOUT = int(os.getenv('MYAI_LLM_CONNECT_TIMEOUT', '10'))


class ChatRouterConfig:
    """聊天路由的运行配置默认值与缓存时长。"""

    # 从 MySQL 读取的聊天路由配置在进程内的缓存时长（秒）
    CHAT_ROUTER_CONFIG_TTL = float(os.getenv('MYAI_CHAT_ROUTER_CONFIG_TTL', '5.0'))

    # 管理台聊天路由尚未保存配置时使用的默认值
    CHAT_ROUTER_DEFAULT_CONFIG = {
        # 未配置业务表白名单时不默认查询任何数据库表
        "sql_enabled": False,

        # 查数时限制的数据库表；启用 SQL 前必须显式配置
        "sql_table_scope": [],

        # 旧配置兼容；缺少 query_rewrite_history_rounds 时作为回退
        "sql_history_rounds": 2,

        # 查询改写使用的最近对话轮数（SQL/RAG 共用）
        "query_rewrite_history_rounds": 3,

        # 知识分支开关
        "rag_enabled": True,

        # 默认纳入通用与各内置知识分类的 collection
        "rag_collection": ["default", *(item['collection_name'] for item in CATEGORIES)],

        # RRF 合并后交给 reranker 的候选数
        "rag_top_k": 20,

        # ONNX INT8 重排序开关
        "rerank_enabled": True,

        # 最终送入 LLM 并返回为知识引用的文档数
        "rag_llm_top_n": 8,

        # 隐私保护开关：True 时对查询结果中的电话/地址/身份证等敏感信息打码
        "privacy_enabled": True,
    }


class RAGConfig:
    """知识检索与重排序。"""

    # BM25 词频饱和参数 k1（越大词频影响越弱，常用 1.2~2.0）
    RAG_BM25_K1 = float(os.getenv('MYAI_RAG_BM25_K1', '1.5'))

    # BM25 文档长度归一化 b（0~1，越大对长文档惩罚越强）
    RAG_BM25_B = float(os.getenv('MYAI_RAG_BM25_B', '0.75'))

    # 关键词路倒排索引缓存秒数（写库同步后最迟 TTL 后生效）
    RAG_INDEX_TTL = int(os.getenv('MYAI_RAG_INDEX_TTL', '300'))

    # 关键词检索索引的最大缓存条数，0 表示不限制条数
    RAG_INDEX_CACHE_MAX_ENTRIES = max(0, int(os.getenv('MYAI_RAG_INDEX_CACHE_MAX_ENTRIES', '0')))

    # 向量多路查询额外关键词数（整句 + 前 N 个关键词）
    RAG_VECTOR_KEYWORDS = int(os.getenv('MYAI_RAG_VECTOR_KEYWORDS', '3'))

    # RRF 语义通道权重
    RAG_VECTOR_WEIGHT = float(os.getenv('MYAI_RAG_VECTOR_WEIGHT', '0.7'))

    # RRF 关键词通道权重
    RAG_KEYWORD_WEIGHT = float(os.getenv('MYAI_RAG_KEYWORD_WEIGHT', '0.3'))

    # 一次 RAG 检索的总时间预算（秒）
    RAG_TIMEOUT_SECONDS = float(os.getenv("MYAI_RAG_TIMEOUT_SECONDS", "15"))

    # 是否对比较类问题按多个对象规划检索
    RAG_COMPARE_QUERY_ENABLED = os.getenv("MYAI_RAG_COMPARE_QUERY_ENABLED", "true").lower() in {"1", "true"}

    # 最终注入 LLM 的知识正文字符预算
    RAG_LLM_MAX_CHARS = int(os.getenv('MYAI_RAG_LLM_MAX_CHARS', '12000'))

    # 单个层级命中最多补全的子块数
    RAG_HIERARCHY_MAX_CHUNKS = int(os.getenv('MYAI_RAG_HIERARCHY_MAX_CHUNKS', '6'))

    # 单个层级命中的正文上限
    RAG_HIERARCHY_MAX_CHARS = int(os.getenv('MYAI_RAG_HIERARCHY_MAX_CHARS', '4000'))

    # 单条前端/会话引用正文上限
    RAG_REFERENCE_MAX_CHARS = int(os.getenv('MYAI_RAG_REFERENCE_MAX_CHARS', '1000'))

    # ONNX INT8 模型与 tokenizer 目录
    RERANK_MODEL_DIR = os.getenv('MYAI_RERANK_MODEL_DIR', os.path.join(BASE_DIR, 'reranker_models', 'bge-reranker-base'))

    # 模型目录内的动态 INT8 ONNX 文件名
    RERANK_MODEL_FILE = os.getenv('MYAI_RERANK_MODEL_FILE', 'model_int8.onnx')

    # 部署域标定后的显式阈值；留空时不按分数拒答
    RERANK_MIN_SCORE = os.getenv('MYAI_RERANK_MIN_SCORE', '').strip()

    # 可选的模型 hash 绑定标定文件
    RERANK_CALIBRATION_FILE = os.getenv('MYAI_RERANK_CALIBRATION_FILE', '').strip()

    # query + passage 最大 token 数，超长时截断 passage
    RERANK_MAX_LENGTH = int(os.getenv('MYAI_RERANK_MAX_LENGTH', '512'))

    # 长文档进入 Rerank 时的字符窗口大小
    RERANK_WINDOW_CHARS = int(os.getenv('MYAI_RERANK_WINDOW_CHARS', '380'))

    # 长文档 Rerank 窗口重叠字符数
    RERANK_WINDOW_OVERLAP = int(os.getenv('MYAI_RERANK_WINDOW_OVERLAP', '60'))

    # 4C CPU 单次推理批量，避免大 batch 拉高内存与尾延迟
    RERANK_BATCH_SIZE = int(os.getenv('MYAI_RERANK_BATCH_SIZE', '4'))

    # ONNX 单请求算子线程数
    RERANK_INTRA_OP_THREADS = int(os.getenv('MYAI_RERANK_INTRA_OP_THREADS', '4'))

    # 单 worker 同时执行 rerank 的请求数；默认与 4 线程 ONNX 推理匹配 8 核主机
    RERANK_MAX_CONCURRENCY = int(os.getenv('MYAI_RERANK_MAX_CONCURRENCY', '2'))


class VectorConfig:
    """向量文档同步。"""

    # ChromaDB/Redis 同步时每批处理的文档数
    VECTOR_SYNC_BATCH_SIZE = int(os.getenv('MYAI_VECTOR_SYNC_BATCH_SIZE', '200'))


class Config(
    AppConfig, DataTaskConfig, FileStorageConfig, WorkflowConfig, OCRConfig, CommonToolsConfig,
    CookieAuthConfig, ChromaConfig, SessionConfig, RedisConfig, DatabaseConfig,
    LLMGatewayConfig, LLMGovernConfig, ChatRouterConfig, RAGConfig, VectorConfig,
):
    """汇总各功能配置，业务代码通过 config.X 访问。"""

    # 项目根目录
    BASE_DIR = BASE_DIR


class TestConfig(Config):
    """本机 MyAIAgent 测试环境配置。"""

    # 本地测试管理台监听端口
    APP_PORT = int(os.getenv('MYAI_APP_PORT', '52375'))

    # 本地测试 MySQL 主机
    MYSQL_HOST = os.getenv('MYAI_TEST_MYSQL_HOST', '127.0.0.1')

    # 本地测试 MySQL 端口
    MYSQL_PORT = int(os.getenv('MYAI_TEST_MYSQL_PORT', '58983'))

    # 本地测试 MySQL 用户
    MYSQL_USER = os.getenv('MYAI_TEST_MYSQL_USER', 'myai_trial')

    # 本地测试 MySQL 密码，可由测试环境变量覆盖
    MYSQL_PASSWORD = os.getenv('MYAI_TEST_MYSQL_PASSWORD', '')

    # 本地测试 MySQL 数据库
    MYSQL_DATABASE = os.getenv('MYAI_TEST_MYSQL_DATABASE', 'myai_trial_system')

    # 本地测试 Redis 主机
    REDIS_HOST = os.getenv('MYAI_TEST_REDIS_HOST', '127.0.0.1')

    # 本地测试 Redis 端口
    REDIS_PORT = int(os.getenv('MYAI_TEST_REDIS_PORT', '58984'))

    # 本地测试 Redis DB 编号
    REDIS_DB = int(os.getenv('MYAI_TEST_REDIS_DB', '0'))

    # 本地测试 Redis 密码，可由测试环境变量覆盖
    REDIS_PASSWORD = os.getenv('MYAI_TEST_REDIS_PASSWORD', '')

    # 本地测试环境的 AES 密钥，可由测试环境变量覆盖
    COOKIE_AES_KEY = os.getenv('MYAI_TEST_COOKIE_AES_KEY', '')

    # 本地测试管理台会话的签名密钥，可由测试环境变量覆盖
    MANAGER_SESSION_SECRET = os.getenv('MYAI_TEST_MANAGER_SESSION_SECRET', '')

    # 本地测试管理台凭据的加密主密钥，可由测试环境变量覆盖
    CONFIG_MASTER_KEY = os.getenv('MYAI_TEST_CONFIG_MASTER_KEY', '')

    # 本地测试管理台的可选登录 RSA 私钥，由当前进程环境提供
    MANAGER_LOGIN_PRIVATE_KEY = os.getenv('MYAI_TEST_MANAGER_LOGIN_PRIVATE_KEY', '')

    # 本地测试文件存储根目录
    FILE_STORAGE_DIR = os.getenv('MYAI_TEST_FILE_STORAGE_DIR', os.path.join(STATE_DIR, 'files'))


# 当前运行环境使用的配置实例
config = TestConfig() if ENV == 'testing' else Config()
