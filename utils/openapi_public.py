"""Verified OpenAPI contracts for public business APIs.

New endpoints should declare their schemas on the FastAPI route itself.
This table only supplements existing handlers that parse Request manually.
"""


from utils.openapi_schema import array, body, field, obj, operation, parameter, reply, response, strings, FILE, SUCCESS_MESSAGE, UPLOAD

CONTRACTS = {}


def add(path, details, methods=("post",)):
    for method in methods:
        CONTRACTS[(method, "/myai/apijson/" + path)] = details


COLLECTION = field("string", "向量集合名称；省略时使用服务配置的默认集合", "default")
COLLECTION_INPUT = obj({"collection_name": COLLECTION})
DOCUMENTS = obj({
    "ids": strings("文档 ID；与 documents、metadatas 的位置对应", ["doc-1"]),
    "documents": strings("文档内容", ["系统支持知识库检索"]),
    "metadatas": array(field(["object", "null"], "文档元数据", {"source": "example"}), "元数据列表"),
}, "文档和元数据按数组位置一一对应。")
WRITES = obj({"collection_name": COLLECTION, **DOCUMENTS["properties"]}, required=("ids", "documents"))
add("chromadb/check", operation("ChromaDB", "ChromaDB 服务检查", "返回 ChromaDB API 的运行标识。", obj({
    "status": field("string", "服务状态", "healthy"), "message": field("string", "服务说明", "ChromaDB API is running")}), errors=(500,)))
add("chromadb/add", operation("ChromaDB", "批量新增文档", "向集合写入文档。ids 与 documents 必须非空且等长；可选 metadatas 应与文档对应。管理台用户的写操作受集合所有权限制。",
    reply({"message": field("string", "操作说明", "成功添加 1 个文档"), "count": field("integer", "写入文档数", 1), "collection_name": COLLECTION}), body(WRITES), status=201))
add("chromadb/update", operation("ChromaDB", "批量更新文档", "按 ID 更新文档内容和元数据。ids 与 documents 必须等长；省略 metadatas 时使用空对象列表。",
    reply({"message": field("string", "操作说明", "成功更新 1 个文档"), "collection_name": COLLECTION}), body(WRITES)))
add("chromadb/list", operation("ChromaDB", "文档列表与检索", "支持关键词或语义检索。指定 page 或 page_size 时分页；均省略时返回全部匹配记录。关键词结果按创建时间倒序；语义结果有服务端数量上限。",
    reply({"count": field("integer", "本页条数", 1), "total": field("integer", "匹配总数", 1), "page": field("integer", "当前页", 1),
           "page_size": field("integer", "本页容量", 20), "search_text": field("string", "检索词", "知识库"),
           "search_mode": field("string", "检索方式", "keyword"), "collection_name": COLLECTION, "data": DOCUMENTS}),
    body(obj({"collection_name": COLLECTION, "search_text": field("string", "空字符串表示不筛选", "知识库", default=""),
              "search_mode": field("string", "关键词或语义检索", "keyword", enum=["keyword", "semantic"], default="keyword"),
              "page": field("integer", "页码，从 1 开始", 1, minimum=1), "page_size": field("integer", "传分页参数时默认 20，最大 100", 20, minimum=1, maximum=100)}))))
DOC_ID = field("string", "文档唯一 ID", "doc-1")
add("chromadb/get", operation("ChromaDB", "读取单条文档", "按集合和文档 ID 查找；不存在时返回 404。",
    reply({"collection_name": COLLECTION, "reference_view": field("boolean", "引用预览已应用", True), "data": obj({"id": DOC_ID, "document": field(["string", "null"], "文档正文", "系统支持知识库检索"),
            "metadata": field(["object", "null"], "文档元数据，引用预览时返回空值", {"source": "example"})})}),
    body(obj({"collection_name": COLLECTION, "doc_id": DOC_ID,
              "reference_view": field("boolean", "智能对话引用预览，复核检索权限并应用对话脱敏配置", False),
              "reference_revision": field("string", "引用时的分块版本，变更时返回 409")}, required=("doc_id",))),
    errors=(400, 403, 404, 409, 500)))
add("chromadb/delete", operation("ChromaDB", "删除指定文档", "删除向量文档。sync_vector_document=true 时同时删除 MySQL 中间表对应记录；默认只删除向量记录。",
    reply({"message": field("string", "操作说明", "已删除文档 doc-1"), "collection_name": COLLECTION, "source_deleted": field("integer", "删除的中间表记录数", 0)}),
    body(obj({"collection_name": COLLECTION, "doc_id": DOC_ID, "sync_vector_document": field("boolean", "同时删除 MySQL 源记录", False, default=False)}, required=("doc_id",)))))
add("chromadb/clear", operation("ChromaDB", "清空集合文档", "清空集合中的全部向量文档；MySQL 中间表记录仍可用于重新同步。写权限受集合所有权限制。",
    reply({"message": field("string", "操作说明", "已删除所有文档"), "collection_name": COLLECTION}), body(COLLECTION_INPUT)))
HIT = obj({"rank": field("integer", "结果排名，从 1 开始", 1), "document": field("string", "匹配文档", "系统支持知识库检索"),
           "distance": field(["number", "null"], "向量距离，通常越小越相关", 0.12), "metadata": field(["object", "null"], "文档元数据", {"source": "example"}),
           "rerank_score": field("number", "仅启用重排时出现的相关性分数", 0.9)})
add("chromadb/query", operation("ChromaDB", "向量语义检索", "检索集合中的相关文档。use_reranker=true 时调用已配置的重排模型；空集合或无匹配时 results 为空列表。",
    reply({"query": field("string", "原查询文本", "如何检索知识库"), "collection_name": COLLECTION, "use_reranker": field("boolean", "是否使用重排", False),
           "total_results": field("integer", "返回条数", 1), "results": array(HIT, "检索结果", [{k: v for k, v in HIT["example"].items() if k != "rerank_score"}])}),
    body(obj({"collection_name": COLLECTION, "query_text": field("string", "待检索文本", "如何检索知识库"),
              "n_results": field("integer", "最大返回条数", 5, minimum=1, default=5), "use_reranker": field("boolean", "是否启用重排", False, default=False)}, required=("query_text",)))))
add("chromadb/count", operation("ChromaDB", "集合文档计数", "返回指定集合的文档总数。", reply({"count": field("integer", "文档总数", 10), "collection_name": COLLECTION}), body(COLLECTION_INPUT)))
COLLECTION_INVENTORY = body(obj({"include_all": field(
    "boolean", "管理员可请求全部集合的名称及计数", False,
)}))
COLLECTION_LIST_ITEM = obj({
    "name": COLLECTION,
    "document_count": field("integer", "文档数", 0),
    "owner_username": field("string", "可访问集合的所有者", "demo"),
    "internal": field("boolean", "系统内部集合", True),
})

add("chromadb/collections", operation("ChromaDB", "列出向量集合",
    "默认返回当前会话可访问的集合。管理员传 include_all=true 可查看全部集合的名称和计数。",
    reply({"count": field("integer", "集合数", 1),
           "collections": array(COLLECTION_LIST_ITEM, "集合列表")}), COLLECTION_INVENTORY))
add("chromadb/collections/personal", operation(
    "ChromaDB", "打开个人默认向量集合", "按当前登录名初始化 A宝个人集合。管理员可同时请求全部集合的名称和计数。",
    reply({"default_collection": COLLECTION, "count": field("integer", "可见集合数", 1),
           "collections": array(COLLECTION_LIST_ITEM, "可见集合列表")}),
    COLLECTION_INVENTORY, errors=(400, 403, 409, 503)))
for action, summary, desc in [("create", "创建向量集合", "创建空集合并记录管理台创建者。名称仅允许字母、数字、下划线，最长 90 字符。"),
                              ("delete", "删除向量集合", "删除集合和向量数据；保留 MySQL 中间表。仅管理员或集合所有者可操作。")]:
    add("chromadb/collections/" + action, operation("ChromaDB", summary, desc,
        reply({"message": field("string", "操作说明", "已操作 collection example"), "collection_name": field("string", "集合名称", "example")}),
        body(obj({"name": field("string", "集合名称", "example",
            pattern="^[A-Za-z0-9_]+$" if action == "create" else "^[A-Za-z0-9_.-]+$", maxLength=90)}, required=("name",)))))
add("chromadb/sync", operation("ChromaDB", "同步 MySQL 向量文档", "从 myai_vector_documents 同步到 ChromaDB。upsert 增量覆盖同 ID；overwrite 先清空集合。指定 id/ids 时只允许 upsert。普通管理台用户必须指定自己拥有的集合。",
    reply({"synced": field("integer", "同步数量", 1), "collections": strings("同步集合", ["default"]), "source_table": field("string", "来源表", "myai_vector_documents")}),
    body(obj({"collection_name": COLLECTION, "mode": field("string", "同步模式", "upsert", enum=["upsert", "overwrite"], default="upsert"),
              "id": strings("只同步这些 ID；省略时同步全部", ["doc-1"]), "ids": strings("id 的兼容写法；优先使用 id", ["doc-1"])}))))
MAPPING = field(["string", "array", "object"], "支持单字段、字段列表或源字段到显示标签的映射", {"title": "标题", "content": "正文"})
add("chromadb/prepare", operation("ChromaDB", "准备向量文档并同步", "从 source_table 或只读 query_sql 生成 MySQL 中间表数据，默认继续同步向量库。id 是跨 collection 全局唯一主键；来源表/SQL 二选一；collection_name/collection_field 二选一；document_field/document_fields 二选一。",
    reply({"imported": field("integer", "写入中间表条数", 1), "source_count": field("integer", "源记录条数", 1), "collections": strings("准备的集合", ["example"]),
           "synced": field("integer", "启用同步时返回的向量写入条数", 1), "synced_collections": strings("启用同步时返回的集合", ["example"])}),
    body(obj({"source_table": field("string", "业务来源表，限字母数字下划线", "example_documents"), "query_sql": field("string", "只允许不带分号的 SELECT；与 source_table 二选一", "SELECT id, title, content FROM example_documents"),
              "id_field": field("string", "跨 collection 全局唯一的源记录标识字段", "id"), "collection_name": field("string", "固定集合名称", "example"), "collection_field": field("string", "按源字段动态指定集合", "collection_name"),
              "document_field": field("string", "单一正文源字段", "content"), "document_fields": MAPPING,
              "metadata_fields": field(["array", "object"], "元数据字段列表或目标键到源字段的映射", ["title"]),
              "sync_after_prepare": field("boolean", "写入后是否同步向量库", True, default=True), "sync_mode": field("string", "同步方式", "upsert", enum=["upsert", "overwrite"], default="upsert")}, required=("id_field",),
        example={"source_table": "example_documents", "id_field": "id", "collection_name": "example", "document_fields": {"title": "标题", "content": "正文"}, "metadata_fields": ["title"], "sync_after_prepare": True}))))
TASK = reply({"task_id": field("string", "导入任务唯一 ID", "task-example"), "status": field("string", "任务阶段", "queued", enum=["queued", "processing", "completed", "failed"]),
              "filename": field("string", "上传文件名", "example.pdf"), "file_id": FILE["properties"]["file_id"], "file": FILE,
              "processed": field("integer", "已处理分块数", 0), "total": field("integer", "总分块数；解析前为 0", 0), "imported": field("integer", "新增分块数", 0),
              "skipped": field("integer", "跳过的未变化分块数", 0), "error": field(["string", "null"], "任务失败原因", None), "collection_name": COLLECTION,
              "created_at": field("number", "创建时间，Unix 秒", 1790816400), "started_at": field(["number", "null"], "开始时间，Unix 秒", None)})
add("chromadb/import", operation("ChromaDB", "上传文档并异步导入", "使用 multipart/form-data 上传文档。返回 202 后通过 import/status 轮询。后台执行解析、分块、去重和向量写入；文件大小、并发任务与超时受应用配置约束。",
    reply({k: TASK["properties"][k] for k in ("task_id", "status", "file")}), body(obj({"file": UPLOAD, "collection_name": COLLECTION, "chunk_size": field("integer", "分块大小；省略时使用服务默认值", 1000, minimum=1),
                   "chunk_overlap": field("integer", "重叠长度，必须小于 chunk_size", 50, minimum=0)}, required=("file",)), "multipart/form-data"), status=202, errors=(400, 403, 409, 500)))
add("chromadb/import/status", operation("ChromaDB", "查询导入进度", "读取导入任务的阶段、计数和错误；任务不存在或过期时返回 404。success 表示状态查询成功，导入结果应以 status 和 error 判断。", TASK,
    body(obj({"task_id": field("string", "导入接口返回的任务 ID", "task-example")}, required=("task_id",))), errors=(404, 500)))
add("chromadb/import/delete", operation("ChromaDB", "删除导入源文件", "仅接受当前集合的 vector_import 文件。sync_documents=true 时按来源元数据同时删除对应向量分块；需要管理台登录和文件/集合写权限。",
    reply({"file_deleted": field("boolean", "源文件已删除", True), "collection_name": COLLECTION, "documents_deleted": field("integer", "删除的向量分块数", 0)}),
    body(obj({"file_id": FILE["properties"]["file_id"], "collection_name": COLLECTION, "sync_documents": field("boolean", "同时删除向量分块", False, default=False)}, required=("file_id", "collection_name"))), errors=(400, 403, 404, 409, 500)))

LLM_OPTIONS = {"temperature": field("number", "采样温度；省略时使用模型配置", 0.7), "top_p": field("number", "核采样比例；省略时使用模型配置", 1),
               "presence_penalty": field("number", "存在惩罚", 1, default=1), "use_cache": field("boolean", "是否使用缓存", False, default=False),
               "namecode": field("string", "模型用量归属编码", "demo")}
CONTENT = field("string", "用户输入内容", "你好")
LLM_RAW = reply({"data": obj({"choices": array(obj({"index": field("integer", "候选编号", 0), "message": obj({"role": field("string", "消息角色", "assistant"), "content": field("string", "模型回答", "你好，有什么可以帮助你？")}),
    "finish_reason": field("string", "结束原因", "stop")}), "模型候选回答"), "usage": field("object", "底层模型返回的 token 用量", {"prompt_tokens": 10, "completion_tokens": 12, "total_tokens": 22})}, "底层模型原始结果，附加字段由模型协议决定。"),
    "error": field(["string", "null"], "模型错误", None), "from_cache": field("boolean", "是否命中缓存", False)})
add("llm/chat", operation("大模型", "多消息模型对话", "使用 role/content 消息数组调用模型，返回原始 completion 包装。stream 参数传给底层客户端，此 HTTP 接口始终返回 JSON；SSE 会话请使用 session/chat/stream。",
    LLM_RAW, body(obj({"messages": array(obj({"role": field("string", "消息角色", "user", enum=["system", "user", "assistant"]), "content": CONTENT}, required=("role", "content")), "对话消息"),
        **LLM_OPTIONS, "stream": field("boolean", "底层客户端流式选项；HTTP 响应仍为 JSON", False, default=False)}, required=("messages",))), errors=(400, 500)))
add("llm/simple_chat", operation("大模型", "纯文本模型对话", "以一段文本调用模型，返回提取后的 content 字段和缓存状态。",
    reply({"content": field("string", "模型回答", "你好，有什么可以帮助你？"), "error": field(["string", "null"], "错误原因", None), "from_cache": field("boolean", "缓存命中", False)}),
    body(obj({"content": CONTENT, **LLM_OPTIONS}, required=("content",))), errors=(400, 500)))
TEMPLATE = obj({"identifier": field("string", "模板标识", "example-template"), "prompt": field("string", "系统提示词", "请简洁回答用户问题"), "model": field("string", "模型名称；空值使用默认模型", ""),
                "expected_response_format": field("string", "预期回答格式", "text", enum=["text", "json"]), "temperature": field(["number", "null"], "模板温度", 0.7),
                "top_p": field(["number", "null"], "模板 top_p", 1), "created_by": field("string", "创建者", "demo")})
add("templates/chat", operation("模板", "使用提示词模板对话", "template_id 可选；指定时必须存在。模型参数可覆盖模板设置；未指定模板时调用普通聊天。",
    reply({"content": field("string", "模型回答", "你好"), "error": field(["string", "null"], "错误原因", None), "from_cache": field("boolean", "缓存命中", False),
           "template_used": field("boolean", "是否应用模板", True), "template_identifier": field("string", "应用模板时返回的标识", "example-template"), "expected_format": field("string", "模板预期格式", "text")}),
    body(obj({"content": CONTENT, "template_id": field("string", "模板 identifier", "example-template"), **LLM_OPTIONS}, required=("content",))), errors=(400, 404, 500)))
add("template/list", operation("模板", "列出提示词模板", "返回模板基础元数据。", reply({"data": array(TEMPLATE, "模板列表")}), errors=(500,)))
add("template/sync", operation("模板", "全量同步模板到 Redis", "需要已审批的管理员会话；从 MySQL 全量同步模板缓存。", SUCCESS_MESSAGE, errors=(403, 500)))
add("template/sync-one", operation("模板", "同步单个模板到 Redis", "需要已审批的管理台会话；按 identifier 更新指定模板缓存，不影响其他模板。",
    reply({"message": field("string", "同步结果", "已同步模板 example-template 到 Redis")}),
    body(obj({"identifier": field("string", "模板标识", "example-template")}, required=("identifier",))), errors=(401, 400, 404, 500)))

SESSION_ID = field("string", "调用方生成的会话 ID；聊天接口必须传入", "session-example")
NAME_CODE = field("string", "第三方调用的用户编码；管理台会话下由服务端确定用户名", "demo")
CHAT_REQUEST = obj({"session_id": SESSION_ID, "content": CONTENT, "name_code": NAME_CODE, "namecode": field("string", "name_code 的兼容写法", "demo"),
    "session_name": field("string", "显示会话名称", "示例会话"), "mode": field("string", "llm 普通对话或 search 智能查询", "llm", enum=["llm", "search", "agent"]),
    "model": field("string", "选择当前安装已配置的模型。省略时使用默认模型"),
    "sql_mode": field("string", "search 模式的 SQL 引擎", "agent_nl2sql", enum=["agent_nl2sql"]), "template_id": field("string", "可选提示词模板", "example-template"),
    "structured_results": field("boolean", "请求 NL2SQL 的结构化结果表格", False),
    "attachments": array(obj({"file_id": FILE["properties"]["file_id"]}), "最多 10 个已上传 chat_upload 附件；需要管理台会话", []), **LLM_OPTIONS}, required=("session_id", "content"),
    example={"session_id": "session-example", "content": "你好", "session_name": "示例会话", "mode": "llm"})
RESULT_PRESENTATION = {
    "result_tables": array(obj({
        "title": field("string", "表格标题", "项目明细"),
        "columns": strings("按展示顺序排列的列名", ["项目", "数量"]),
        "rows": array(array(field(["string", "number", "boolean", "null"], "展示值"), "一行的单元格"), "与列顺序对应的结果行"),
        "truncated": field("boolean", "结果已截断", False),
    }), "可选的 NL2SQL 展示表格"),
    "result_overview": field("string", "显示在结构化表格前的概述", "已找到符合条件的记录。"),
    "display_content": field("string", "与表格配套的流式文字内容", "已找到符合条件的记录。"),
}
CHAT_RESULT = reply({"session_id": SESSION_ID, "content": field("string", "完整 Markdown 回答正文", "你好"), "error": field(["string", "null"], "错误原因", None), "from_cache": field("boolean", "缓存命中", False),
    "message_count": field("integer", "历史消息数", 2), "route": field("string", "实际回答来源", "llm"), "attachments": array(FILE, "附件引用", []),
    "rag_references": array(field("object", "知识引用片段与来源元数据", {}), "知识库参考资料", []), "stats": field("object", "query_rewrite/sql/rag/generation 各阶段和 total_ms 耗时", {"total_ms": 100}), **RESULT_PRESENTATION})
add("sessions/chat", operation("会话", "带记忆的会话对话", "session_id 和 content 必填。保存历史并按 llm/search 路由到模型或 SQL/RAG；表范围和知识库由服务配置决定。管理台用户的历史与附件按登录用户名隔离。", CHAT_RESULT, body(CHAT_REQUEST), errors=(400, 403, 404, 500, 503)))
SSE = field("string", "SSE 文本帧，event 表示事件类型，data 是 JSON", 'event: delta\ndata: {"content":"你好"}\n\nevent: done\ndata: {"session_id":"session-example","message_count":2}\n\n')
stream = operation("会话", "SSE 会话对话", "返回 text/event-stream。事件含 delta（增量正文）、replace（替换正文/引用）、usage（token 用量）、done（会话/统计）和 error（message）。请求结构化结果并命中表格时，先发 result_tables（overview 概述和 tables 数组），delta 只含配套文字，done 附完整 Markdown content。search 模式可能先执行完整检索再推送回答。", request=body(CHAT_REQUEST), errors=(400, 403, 500, 503))
stream["responses"]["200"] = response(SSE, "SSE 事件流；流中失败由 error 事件说明", "text/event-stream")
add("sessions/chat/stream", stream)
CHAT_CONFIG = obj({
    "sql_enabled": field("boolean", "启用 SQL 查询", True), 
    "sql_history_rounds": field("integer", "SQL 上下文轮数", 3), "query_rewrite_history_rounds": field("integer", "问题改写上下文轮数", 3),
    "rag_enabled": field("boolean", "启用知识库检索", True), "rag_collection": strings("知识库集合", ["default"]), "rag_top_k": field("integer", "召回条数", 20),
    "rerank_enabled": field("boolean", "启用重排", True), "rag_llm_top_n": field("integer", "传给模型的知识片段数", 8), "privacy_enabled": field("boolean", "返回数据脱敏", True),
}, "管理员按字段白名单更新的聊天配置。")
add("sessions/chat/config", operation("会话", "读取或更新聊天配置", "仅管理员可调用。空 JSON 或空 body 读取；非空对象按字段白名单合并后持久化 MySQL。", reply({"config": CHAT_CONFIG}), body(CHAT_CONFIG), errors=(400, 403, 500)))
MESSAGE = obj({"role": field("string", "消息角色", "user"), "content": CONTENT, "attachments": array(FILE, "可选附件", []), **RESULT_PRESENTATION}, "历史消息还可能附带时间、统计和知识引用。")
SESSION = obj({"session_id": SESSION_ID, "session_name": field("string", "会话名称", "示例会话"), "is_pinned": field("boolean", "当前用户是否置顶", False), "message_count": field("integer", "消息数量", 2), "mode": field("string", "对话模式", "llm"), "sql_mode": field("string", "SQL 引擎", "toolkit")})
add("sessions/get", operation("会话", "读取会话历史", "管理台会话下只允许读取自己拥有的会话。", reply({"session_id": SESSION_ID, "messages": array(MESSAGE, "历史消息"), "message_count": field("integer", "消息数", 1)}), body(obj({"session_id": SESSION_ID}, required=("session_id",))), errors=(400, 403, 404, 500)))
add("sessions/list", operation("会话", "列出当前用户会话", "管理台用户只查看自己的会话，嵌入应用只查看当前票据的会话。允许空 JSON 对象，便于加密客户端提交 JSON 请求体。", reply({"total": field("integer", "会话总数", 1), "sessions": array(SESSION, "会话列表")}), body(obj({}), required=False)))
add("sessions/user/list", operation("会话", "按用户编码列出会话", "管理台调用时忽略传入的 name_code 并使用当前用户名；第三方省略时使用默认编码。", reply({"name_code": NAME_CODE, "total": field("integer", "会话数", 1), "sessions": array(SESSION, "会话列表")}), body(obj({"name_code": NAME_CODE}))))
for action, summary, props, required, output in [
    ("rename", "重命名会话", {"session_name": field("string", "新显示名称，可为空", "示例会话")}, ("session_id",), {"session_name": field("string", "新显示名称", "示例会话")}),
    ("mode", "保存会话模式", {"mode": field("string", "对话模式", "search", enum=["llm", "search", "agent"]), "sql_mode": field("string", "SQL 引擎，省略时按服务逻辑默认", "agent_nl2sql", enum=["agent_nl2sql"])}, ("session_id", "mode"), {"mode": field("string", "已保存模式", "search"), "sql_mode": field("string", "已保存 SQL 引擎", "toolkit")}),
    ("delete", "删除会话", {}, ("session_id",), {"message": field("string", "操作说明", "会话已删除")}),
]:
    add("sessions/user/" + action, operation("会话", summary, "管理台用户仅能操作自己的会话。第三方 API 调用按 name_code 解除/更新关联。", reply({"session_id": SESSION_ID, **output}), body(obj({"session_id": SESSION_ID, "name_code": NAME_CODE, **props}, required=required)), errors=(400, 403, 404, 500)))

add("sessions/user/pin", operation("会话", "置顶或取消置顶会话", "仅当前已登录管理台用户可修改自己的会话置顶状态；忽略外部 name_code。按账号持久化，列表优先返回置顶会话。", reply({"session_id": SESSION_ID, "is_pinned": field("boolean", "置顶状态", True)}), body(obj({"session_id": SESSION_ID, "is_pinned": field("boolean", "是否置顶", True)}, required=("session_id", "is_pinned"))), errors=(400, 401, 403, 500)))

HASH = field("string", "缓存请求的 MD5 request_hash", "0" * 32)
add("cache/get", operation("缓存", "读取缓存", "未命中时返回 success=true、exists=false，省略 data。", reply({"exists": field("boolean", "缓存是否存在", True), "data": field("object", "命中时的完整缓存结果", {"content": "示例回答"})}), body(obj({"request_hash": HASH}, required=("request_hash",))), errors=(400, 500)))
add("cache/delete", operation("缓存", "删除缓存", "删除单条缓存；不存在或删除失败返回 404。", SUCCESS_MESSAGE, body(obj({"request_hash": HASH}, required=("request_hash",))), errors=(400, 404, 500)))
add("cache/clear", operation("缓存", "清空模型缓存", "清理 Redis 的 LLM 缓存记录并返回清空数量的说明。", SUCCESS_MESSAGE, errors=(500,)))
add("cache/list", operation("缓存", "分页列出模型缓存", "按缓存时间倒序分页；page_size 默认及最大值由服务配置决定。", reply({"data": array(field("object", "缓存记录及请求/响应元数据", {"request_hash": "0" * 32}), "缓存列表"),
    "total": field("integer", "总数", 1), "page": field("integer", "当前页", 1), "page_size": field("integer", "页容量", 20)}),
    body(obj({"page": field("integer", "页码", 1, minimum=1, default=1), "page_size": field("integer", "页容量，受服务上限限制", 20, minimum=1)})), errors=(400, 500)))
KEY = field("string", "Redis key，仅允许字母数字下划线冒号点和中划线", "example:key", pattern="^[A-Za-z0-9_:\\-.]+$")
VALUE = field(["string", "array", "object", "number", "boolean", "null"], "Redis 值；非字符串在 string 模式下保存为 JSON 字符串", "example")
add("redis/key/get", operation("Redis", "读取 Redis Key", "支持 string/list/set/hash；不存在时 type=none、exists=false、value=null。", reply({"key": KEY, "type": field("string", "实际 Redis 类型", "string"), "exists": field("boolean", "Key 是否存在", True), "value": VALUE}), body(obj({"key": KEY}, required=("key",))), errors=(400, 500)))
add("redis/key/set", operation("Redis", "写入 Redis Key", "支持 string/list/set。overwrite 先删除原 Key；append 仅适用于 list/set。返回写入后的实际类型和值。", reply({"key": KEY, "type": field("string", "实际类型", "string"), "mode": field("string", "写入方式", "overwrite"), "value": VALUE}),
    body(obj({"key": KEY, "value": VALUE, "type": field("string", "目标 Redis 类型", "string", enum=["string", "list", "set"], default="string"), "mode": field("string", "写入方式", "overwrite", enum=["overwrite", "append"], default="overwrite")}, required=("key", "value"))), errors=(400, 500)))
add("redis/prepare_string", operation("Redis", "拼接文档并持久保存文本", "读取 source_table 中 collection_name 对应的文档，按 document_fields 拼接。document_format 写在文本头部；整体以 collection_name 为标识保存至 MySQL；Redis 仅保留短期缓存。",
    reply({"storage": field("string", "持久存储介质", "mysql"), "key": field("string", "知识标识", "example"), "rows": field("integer", "源记录数", 1), "bytes": field("integer", "UTF-8 字节数", 30), "text": field("string", "完整写入文本", "格式为`标题|正文`，值如下：\n示例|正文")}),
    body(obj({"source_table": field("string", "来源表名", "myai_vector_documents", default="myai_vector_documents"), "collection_name": field("string", "筛选集合与知识标识", "example"), "document_format": field("string", "文档格式说明", "标题|正文"), "document_fields": MAPPING}, required=("collection_name", "document_format", "document_fields"))), errors=(400, 500)))
add("check", operation("健康检查", "应用健康检查", "无需登录，确认应用已启动并可响应。此检查不代替真实业务依赖验收。", obj({"status": field("integer", "应用状态码", 200), "message": field("string", "服务说明", "应用服务运行正常")}), errors=()), ("get",))

add("components", operation("健康检查", "读取当前 worker 启动组件状态",
    "返回当前 worker 启动时的组件状态；有降级组件时 status 为 degraded。该结果不代表其他 worker 或持续实时探活。",
    obj({"status": field("string", "启动状态", "ready", enum=["ready", "degraded"]),
         "scope": field("string", "状态范围", "current_worker_startup"),
         "components": field("object", "按名称列出组件启动结果", {}, additionalProperties={"type": "string"})}), errors=()), ("get",))
