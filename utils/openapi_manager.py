"""OpenAPI descriptions for Manager configuration and data operations."""

from copy import deepcopy

from utils.openapi_public import CHAT_CONFIG, TEMPLATE, CONTRACTS as PUBLIC_CONTRACTS
from utils.openapi_schema import array, body, field, obj, operation, parameter, reply, response, strings, FILE, UPLOAD, SUCCESS_MESSAGE

CONTRACTS = {}


def add(path, details, methods=("get",)):
    for method in methods:
        CONTRACTS[(method, "/myai/apijson/manager/" + path)] = details


EMPTY_QUERY = body(obj({}))


USER = obj({"username": field("string", "登录用户名", "demo"), "full_name": field("string", "姓名", "示例用户"),
            "organization": field("string", "所属组织", "示例部门"), "application_reason": field("string", "申请原因", "接口联调"),
            "status": field("string", "审批状态", "approved", enum=["pending", "approved", "rejected", "disabled"]), "is_admin": field("boolean", "是否管理员", False),
            "role_id": field("integer", "角色编号", 3, nullable=True), "role_name": field("string", "角色名称", "普通用户"),
            "allowed_menus": strings("可访问菜单；is_admin=true 时不受此列表限制", ["dashboard", "chat", "wichat", "users"])}, "公开用户资料，不包含密码。")
ADMIN_USER = obj({**USER["properties"],
    "abao_profile": field("string", "管理员配置的 A宝个性化画像；仅管理员用户列表返回", "负责财务数据核对"),
    "abao_style": field("string", "管理员配置的 A宝表达偏好；仅管理员用户列表返回", "先给结论，再列步骤"),
}, "管理员用户列表资料，不包含密码。")
CREDENTIALS = obj({
    "version": field("integer", "凭据加密协议版本", 2),
    "key": field("string", "RSA-OAEP 包装的随机密钥材料，Base64", "<wrapped-key>"),
    "iv": field("string", "AES-CBC 初始化向量，Base64", "<iv>"),
    "data": field("string", "AES-CBC 凭据密文，Base64", "<ciphertext>"),
    "mac": field("string", "HMAC-SHA256 完整性校验值，Base64", "<mac>"),
}, "使用管理台 RSA 公钥加密的凭据对象；禁止传明文 username/password。通过管理台登录界面生成。",
    required=("version", "key", "iv", "data", "mac"))
USER_INPUT = obj({"credentials": CREDENTIALS, **{k: USER["properties"][k] for k in ["full_name", "organization", "application_reason"]}}, required=("credentials",))
ADMIN_USER_INPUT = obj({"credentials": CREDENTIALS, **{k: USER["properties"][k] for k in ["full_name", "organization", "application_reason"]}, "role_id": field("integer", "新用户角色编号；不传时使用默认普通用户", 3, nullable=True)}, required=("credentials",))
add("data-query/verify-password", operation("认证与用户", "验证数据查询入口密码", "当前会话须具有数据查询菜单权限。凭据由管理台加密并绑定当前账号，错误尝试计入现有密码验证限制。成功后在当前登录会话内免复验 15 分钟。提交空对象可读取 verified 状态。", reply(), body(obj({"credentials": CREDENTIALS})), errors=(400, 401, 403, 429, 500)), ("post",))
add("login", operation("认证与用户", "管理台登录", "验证管理台生成的 credentials 密文。成功设置 HttpOnly 会话 Cookie；同一账号新登录使旧会话失效。Swagger 推荐复用管理台现有登录态。", reply({"user": USER}), body(obj({"credentials": CREDENTIALS}, required=("credentials",))), errors=(400, 401, 403, 500)), ("post",))
add("register", operation("认证与用户", "申请管理台账号", "密文凭据中的用户名仅允许英文和数字，密码至少 6 位；保留用户名 abao 和显示姓名 A宝不可使用；成功后等待管理员审批。", reply({"message": field("string", "结果说明", "注册成功，请等待管理员审批"), "user": obj(USER["properties"], example={**USER["example"], "status": "pending"})}), body(USER_INPUT), status=201, errors=(400, 409, 500)), ("post",))
add("me", operation("认证与用户", "当前登录用户", "返回会话对应用户的公开资料。", reply({"user": USER}), EMPTY_QUERY, errors=(500,)), ("post",))
add("logout", operation("认证与用户", "退出管理台", "撤销匹配的活动会话并清除浏览器会话 Cookie。", errors=(500,)), ("post",))
DISPLAY_USER = obj({"username": field("string", "登录用户名", "demo"), "full_name": field("string", "姓名", "示例用户")})
add("user-display-names", operation("认证与用户", "用户显示名称列表", "返回管理台用户的用户名和显示姓名，供管理界面选择用户。", reply({"users": array(DISPLAY_USER, "用户名和姓名列表")} ), EMPTY_QUERY, errors=(500,)), ("post",))
add("session-status", operation("认证与用户", "当前会话状态", "校验当前管理台会话；有效时返回 authenticated=true，无效或过期时返回 401。", reply({"authenticated": field("boolean", "会话有效标记", True)}), EMPTY_QUERY, errors=(500,)), ("post",))
add("users/query", operation("认证与用户", "用户列表", "管理员可搜索和筛选用户，返回 A宝画像及表达偏好配置；普通用户只获得自己的资料。", reply({"users": array(ADMIN_USER, "用户列表")}), body(obj({
    "search": field("string", "用户搜索关键词", "demo", default=""),
    "status": field("string", "审批状态筛选，空值不过滤", "", enum=["", "approved", "disabled"], default=""),
}))), ("post",))
add("users", operation("认证与用户", "管理员创建用户", "仅管理员可调用。credentials 由管理台加密流程生成；保留用户名 abao 和显示姓名 A宝不可使用；可指定可分配角色，不传时使用默认普通用户；创建后用户可直接登录。", reply({"message": field("string", "操作说明", "用户创建成功，可立即登录"), "user": USER}), body(ADMIN_USER_INPUT), status=201, errors=(400, 403, 409, 500)), ("post",))
ROLE = obj({"id": field("integer", "角色编号", 3), "name": field("string", "角色名称", "普通用户"),
            "kind": field("string", "角色类型", "regular", enum=["system", "admin", "regular"]),
            "menus": strings("普通角色的可见菜单", ["dashboard", "chat", "wichat", "users"])})
add("roles/query", operation("认证与用户", "角色列表", "仅管理员可查看默认角色及自定义普通角色。", reply({"roles": array(ROLE, "角色列表")}), EMPTY_QUERY), ("post",))
add("roles", operation("认证与用户", "创建或修改普通角色", "仅管理员可配置。id 省略或为 null 时新建；系统管理员和管理员角色不可修改，默认普通用户不可改名。重复名称或无效菜单返回 400。",
    request=body(obj({"id": field("integer", "要编辑的角色编号；新建可省略", None, nullable=True),
                      "name": field("string", "角色名称，最多 64 字", "报表查看"),
                      "menus": strings("左侧菜单标识，不授予管理员接口权限", ["dashboard", "users"])}, required=("name", "menus")))), ("post",))
add("roles/{role_id}", operation("认证与用户", "删除普通角色", "仅管理员可删除未分配给用户的自定义普通角色；默认或已分配角色返回 409。", errors=(403, 409, 500)), ("delete",))
add("users/{username}/role", operation("认证与用户", "分配用户角色", "仅管理员可为非系统管理员账号分配管理员或普通角色；分配管理员角色同步启用管理员权限。系统管理员角色不可分配。",
    request=body(obj({"role_id": field("integer", "可分配的管理员或普通角色编号", 3)}, required=("role_id",)))), ("put",))
ACTIVITY = obj({
    "full_name": field("string", "用户当前姓名，已删除用户为空", "张三"),
    "visit_count": field("integer", "访问次数，历史记录为1", 100),
    "activity_date": field("string", "北京时间统计日期，历史和登录记录为空", "2026-10-19"),
    "last_visited_at": field("string", "最后访问时间（北京时间）", "2026-10-19 17:30:00"),
    "id": field("integer", "记录编号", 1), "user_id": field("integer", "用户编号", 1),
    "username": field("string", "用户名", "demo"),
    "event_type": field("string", "记录类型", "module", enum=["login", "module"]),
    "module": field("string", "模块标识", "workflow"), "module_name": field("string", "模块名称", "工作流"),
    "created_at": field("string", "记录时间（数据库时间）", "2026-10-19 10:00:00"),
})
add("user-activity/record", operation("认证与用户", "记录进入模块", "仅记录当前登录用户，模块须在服务端白名单中；按北京时间，同一用户同一模块每天一条，每次上报累计次数。登录成功记录由服务端生成，不节流。", request=body(obj({"module": field("string", "模块标识", "workflow")}, required=("module",))), errors=(400, 401, 403, 503)), ("post",))
add("user-activity/query", operation("认证与用户", "用户使用记录", "管理员可用空 username 查询全部用户，普通用户仅查自己；日期含开始和结束当天，时间/ID 倒序，每页 20 条。", reply({"records": array(ACTIVITY, "使用明细"), "total": field("integer", "总条数", 1), "page": field("integer", "实际页码（超出末页时回到末页）", 1), "page_size": field("integer", "每页条数", 20), "users": array(DISPLAY_USER, "可选用户，普通用户仅自己"), "modules": array(obj({"value": field("string", "模块筛选值", "workflow"), "label": field("string", "模块名称", "工作流")}), "可选模块")}), body(obj({"username": field("string", "省略为自己；管理员传空字符串查询全部用户", "demo"), "page": field("integer", "页码", 1, default=1), "module": field("string", "空字符串为全部模块，login 为登录系统，其余为模块标识", "", default=""), "start_date": field("string", "开始日期 YYYY-MM-DD，空为不限制", "", default=""), "end_date": field("string", "结束日期 YYYY-MM-DD，包含当天，空为不限制", "", default="")})), errors=(400, 401, 403, 404, 500)), ("post",))
add("users/{username}/{action}", operation("认证与用户", "审批或停用用户", "仅管理员可调用；approve 批准、reject 拒绝、disable 停用、restore 恢复。", parameters=[parameter("action", field("string", "审批动作", "approve", enum=["approve", "reject", "disable", "restore"]), "path", True)], errors=(400, 403, 404, 500)), ("post",))
add("users/{username}", operation("认证与用户", "删除用户", "仅管理员可删除普通账号；管理员账号不可在此删除。", errors=(403, 404, 500)), ("delete",))
add("users/{username}", operation("认证与用户", "更新用户资料", "普通用户仅可修改自己。改密使用 credentials 密文并包含 password_confirm；普通用户改密还需 current_credentials 原密码密文。可选 role_id 仅管理员可用，用于为非系统管理员账号同时保存资料及管理员或普通角色，并同步管理员权限标记。abao_profile 与 abao_style 仅管理员可设置，各最多 1000 字，用于 A宝回答个性化。",
    request=body(obj({**{k: USER["properties"][k] for k in ["full_name", "organization", "application_reason"]},
        "role_id": field("integer", "可选，管理员为非系统管理员账号配置的管理员或普通角色编号", 3),
        "abao_profile": field("string", "可选，A宝个性化用户画像，最多 1000 字", "负责财务数据核对", maxLength=1000),
        "abao_style": field("string", "可选，A宝表达偏好，最多 1000 字", "先给结论，再列步骤", maxLength=1000),
        "credentials": CREDENTIALS, "current_credentials": field("string", "普通用户改密时的原密码密文", "<原密码密文>")},
        example={"full_name": "示例用户", "organization": "示例部门", "abao_profile": "负责财务数据核对", "abao_style": "先给结论，再列步骤"})), errors=(400, 403, 404, 500)), ("put",))
add("dashboard", operation("管理台", "工作台任务统计", "返回当天数据任务的总数和失败数。", reply({"data_tasks": obj({"total": field("integer", "总任务数", 10), "failed": field("integer", "失败数", 1)})}), EMPTY_QUERY, errors=(500, 503)), ("post",))
add("runtime-logs", operation("管理台", "读取运行日志", "仅已审批管理员可读取应用启动、请求和异常日志；返回最近最多 1000 行 / 256 KiB，响应禁止缓存。", reply({"text": field("string", "日志文本", "应用启动完成"), "truncated": field("boolean", "是否截取了最近部分", False)}), EMPTY_QUERY, errors=(401, 403, 503)), ("post",))
add("readme/documents", operation("管理台", "项目文档目录", "需要帮助手册权限。列出 docs 目录下的 Markdown 文档，按编号和名称排序。", reply({"documents": strings("文档文件名", ["01-系统简介.md"]), "default": field("string", "默认文档", "01-系统简介.md")}), EMPTY_QUERY, errors=(403, 500)), ("post",))
readme = operation("管理台", "读取项目 Markdown 文档", "需要帮助手册权限。仅允许 docs 目录中的 Markdown 文件名，不接受路径；响应为原始 Markdown 文本。", parameters=[parameter("name", field("string", "Markdown 文件名", "01-系统简介.md", default="01-系统简介.md"))], errors=(400, 403, 404, 500))
readme["responses"]["200"] = response(field("string", "Markdown 源文本", "# 项目说明\n\n文档内容。"), media_type="text/markdown")
add("readme", readme)
add("vector-collections", operation("管理台", "中间表集合列表", "返回 MySQL myai_vector_documents 中的集合名称。", reply({"collections": strings("集合名称列表", ["default"])}), EMPTY_QUERY, errors=(500,)), ("post",))
USAGE_TOTALS = obj({k: field("integer", d, v) for k, d, v in [("calls", "模型调用次数", 2), ("input_tokens", "输入 token 数", 100), ("output_tokens", "输出 token 数", 50), ("total_tokens", "总 token 数", 150)]})
add("llm-usage", operation("管理台", "模型用量统计", "返回累计调用/token 汇总与最近 14 天日统计。", reply({"summary": USAGE_TOTALS, "days": field("integer", "日统计窗口天数", 14),
    "daily": array(obj({"date": field("string", "统计日期", "2026-10-01"), "calls": field("integer", "当日调用数", 2), "total_tokens": field("integer", "当日 token 数", 150)}), "按日期升序的日用量")}), EMPTY_QUERY, errors=(500,)), ("post",))
PROXY = obj({"request_route": field("string", "请求路由，包含主机与路径", "http://example.com/example-api"), "upstream_route": field("string", "映射目标路由", "http://example.internal:8080/api")}, "路径按最长匹配规则转发。")
_APP_CONFIG_FIELDS = {**CHAT_CONFIG["properties"],
    "manager_chat_tokens_per_second": field("integer", "聊天展示速率", 30), "manager_chat_rewrite_enabled": field("boolean", "启用查询改写", True),
    "manager_chat_sql_mode": field("string", "管理台默认 SQL 模式", "agent_nl2sql", enum=["agent_nl2sql"]),
    "query_retrieval_prompts": field("object", "按节点覆盖查询检索提示词", {}),
    "cors_allowed_origins": strings("允许跨域的完整 Origin，包含协议与端口", ["https://example.com"]), "proxy_routes": array(PROXY, "反向代理规则", []),
    "system_prompt": field("string", "默认模型系统提示词", "请准确回答用户问题"),
    "import_batch_size": field("integer", "文档导入批次大小", 4), "import_max_file_bytes": field("integer", "文档导入文件字节上限", 52428800),
    "import_task_timeout": field("integer", "文档导入超时秒数", 300, minimum=60, maximum=600),
    "llm_temperature": field("number", "默认采样温度", 0.7), "llm_top_p": field("number", "默认 top_p", 1),
}
APP_CONFIG = obj({**_APP_CONFIG_FIELDS,
    "cookie_aes_key_configured": field("boolean", "Cookie/API AES 密钥是否已配置", True),
}, "管理员可读写的运行配置视图；只返回密钥配置状态，不返回密钥值。")
APP_CONFIG_UPDATE = obj({**_APP_CONFIG_FIELDS,
    "cookie_aes_key": field("string", "要设置的新 Cookie/API AES 密钥；留空保持当前值", ""),
    "cookie_aes_key_reset": field("boolean", "恢复环境配置的 Cookie/API AES 密钥", False),
}, "更新配置时提交新密钥；留空表示保持当前值。")
add("app-config", operation("应用配置", "读取运行配置", "仅管理员可调用；返回应用配置和聊天配置的合并视图，不返回全局 AES 密钥值。", reply({"config": APP_CONFIG}), EMPTY_QUERY, errors=(403, 500)), ("post",))
add("app-config", operation("应用配置", "更新运行配置", "仅管理员可调用。按配置白名单合并更新并持久化 MySQL；部分字段经消费者热加载生效。业务表授权在业务数据源中维护。",
    reply({"config": APP_CONFIG}), body(APP_CONFIG_UPDATE), errors=(400, 403, 500)), ("put",))
add("templates/query", operation("模板管理", "管理台模板列表", "列出管理台可见模板及创建者。", reply({"templates": array(TEMPLATE, "模板列表")} ), EMPTY_QUERY, errors=(500,)), ("post",))
TEMPLATE_INPUT = obj({k: v for k, v in TEMPLATE["properties"].items() if k != "created_by"}, required=("identifier", "prompt"))
for method, suffix, summary, desc in [("post", "", "新建提示词模板", "模板标识和提示词必填，重复标识返回 409。"),
                                    ("put", "/{identifier}", "更新提示词模板", "仅管理员或创建者可编辑；请求 identifier 可重命名模板。")]:
    add("templates" + suffix, operation("模板管理", summary, desc, request=body(TEMPLATE_INPUT), errors=(400, 403, 404, 409, 500)), (method,))
add("templates/{identifier}", operation("模板管理", "删除提示词模板", "仅管理员或模板创建者可删除。", errors=(403, 404, 500)), ("delete",))

DATABASE = field("string", "数据库类型", "mysql", enum=["mysql"])
SCHEDULE = {"schedule_type": field("string", "计划类型", "polling", enum=["polling", "daily", "monthly"], default="polling"),
    "poll_interval_minutes": field("integer", "轮询间隔分钟数", 60, default=60), "daily_time": field(["string", "null"], "daily/monthly 执行时刻 HH:MM", "09:00"),
    "month_day": field(["integer", "null"], "月日 1–31；该月不存在时跳过", 1), "enabled": field("boolean", "是否启用计划", True, default=True)}
DATA_OPTIONS = {"target_data_source_id": field("string", "目标数据源 ID", "target-id"), "target_table": field("string", "目标表名称", "example_target"), "target_db": DATABASE,
    "source_where": field("string", "来源筛选 SQL 条件，受服务校验", "enabled = 1"), "delete_before_write": field("boolean", "写入前是否删除目标记录", False, default=False), "delete_where": field("string", "删除目标的 SQL 条件；空值可能清空目标", "")}
TRANSFER = reply({"selected_rows": field("integer", "读取的来源行数", 1), "written_rows": field("integer", "写入行数", 1), "deleted_rows": field("integer", "写入前删除数", 0),
    "failed_rows": field("integer", "失败行数", 0), "message": field("string", "执行结果说明", "读取 1 条，写入 1 条，删除 0 条")})
module, tag = "data-integration", "数据集成"
source_fields = {"source_data_source_id": field("string", "来源数据源 ID", "source-id"), "source_table": field("string", "来源表名", "example_source")}
required = ("source_data_source_id", "source_table", "target_data_source_id", "target_table")
transfer = reply({**TRANSFER["properties"], "target_db": DATABASE, "source_db": DATABASE})
fields = {**source_fields, **DATA_OPTIONS}
request = obj(fields, required=required, example={k: fields[k]["example"] for k in required})
strategy_input = obj({"strategy_name": field("string", "策略名称", "示例策略"), **fields, **SCHEDULE}, required=("strategy_name", *required),
    example={"strategy_name": "示例策略", **request["example"], "schedule_type": "polling", "poll_interval_minutes": 60, "enabled": True})
strategy = obj({"id": field("integer", "策略 ID", 1), **strategy_input["properties"], "created_by": field("string", "创建者", "demo"),
    "last_run_status": field(["string", "null"], "最近运行状态", "success"), "last_run_message": field(["string", "null"], "最近执行说明", "执行成功"), "next_run_at": field(["string", "null"], "下次执行时间", "2026-10-01 11:00:00")})
add(module + "/run", operation(tag, "立即执行" + tag, "按请求执行数据传输。MySQL 同名字段匹配，目标有主键时更新或插入；删除和写入可能部分成功，应检查失败数量。", transfer, body(request), errors=(400, 500, 503)), ("post",))
add(module + "/strategies/query", operation(tag, tag + "策略列表", "列出所有已保存策略及最近运行信息。", reply({"strategies": array(strategy, "策略列表")} ), EMPTY_QUERY, errors=(500,)), ("post",))
for method, suffix, summary in [("post", "", "创建策略"), ("put", "/{strategy_id}", "更新策略")]:
    add(module + "/strategies" + suffix, operation(tag, summary, "保存策略及运行计划；更新时需要管理员或策略创建者。计划字段按所选 schedule_type 生效。", reply({"strategy": strategy}), body(strategy_input), errors=(400, 403, 404, 500, 503)), (method,))
add(module + "/strategies/{strategy_id}", operation(tag, "删除策略", "仅管理员或创建者可操作；不存在时返回 404。", errors=(403, 404, 500)), ("delete",))
add(module + "/strategies/{strategy_id}/run", operation(tag, "执行已保存策略", "仅管理员或创建者可操作；策略正在运行时返回 409；执行失败返回 500 并附带运行结果。", reply({**transfer["properties"], "status": field("string", "运行状态", "success")}), errors=(403, 404, 409, 500)), ("post",))
add("data-integration/tables", operation("数据集成", "数据库表列表", "读取指定数据库可见业务表。", reply({"database": DATABASE, "tables": strings("表名称", ["example_source"])}), body(obj({"data_source_id": field("string", "业务数据源 ID", "source-id")})), errors=(400, 500, 503)), ("post",))
add("data-integration/connection", operation("数据集成", "数据库连接检查", "测试 MySQL 连接；返回 connected 状态。", reply({"database": DATABASE, "connected": field("boolean", "是否连通", True)}), body(obj({"data_source_id": field("string", "业务数据源 ID", "source-id")})), errors=(400, 500, 503)), ("post",))
IMPORT_FIELDS = {"target_data_source_id": field("string", "目标数据源 ID", "target-id"), "target_data_source_version": field("integer", "配置版本", 1), "file": {**UPLOAD, "description": "xls/xlsx/csv 表格文件，首行为表头"}, "target_db": {**DATABASE, "default": "mysql"}, "target_table": field("string", "目标表名", "example_target")}
add("data-import/preview", operation("数据导入", "预览表格导入", "读取首行表头和前 10 条预览，推断类型并匹配目标字段。此接口不执行数据写入。", reply({
    "filename": field("string", "文件名", "example.csv"), "file_type": field("string", "文件扩展名", "csv"), "target_db": DATABASE, "target_table": IMPORT_FIELDS["target_table"],
    "target_exists": field("boolean", "目标是否存在", True), "target_columns": strings("目标列名", ["id", "name"]), "target_keys": strings("目标主键列", ["id"]),
    "columns": array(field("object", "源列名称、推断类型与 mysql_type", {"name": "id", "kind": "integer", "mysql_type": "BIGINT"}), "源表头"),
    "preview": array(field("object", "源预览行", {"id": 1, "name": "示例"}), "前 10 条记录"), "total_rows": field("integer", "源记录数量", 1),
    "mappings": array(field("object", "源字段到目标字段映射", {"source": "id", "target": "id"}), "映射列表"), "unmapped_columns": strings("未映射列", []), "missing_primary_keys": strings("缺失主键列", [])}),
    body(obj(IMPORT_FIELDS, required=("file",)), "multipart/form-data"), errors=(400, 500, 503)), ("post",))
import_run = operation("数据导入", "执行表格导入", "上传表格并分批写入目标表，返回 SSE 的 progress/complete/error 事件（JSON type 字段）。complete 的 success=false 表示部分失败；已成功批次不会自动全局回滚。", request=body(obj({**IMPORT_FIELDS,
    "delete_before_write": field("boolean", "导入前删除目标记录", False, default=False), "delete_where": DATA_OPTIONS["delete_where"], "create_table": field("boolean", "目标不存在时按推断表头创建", False, default=False)}, required=("file", "target_table")), "multipart/form-data"), errors=(400, 500))
import_run["responses"]["200"] = response(field("string", "SSE data 帧中的 JSON 包含 type/stage/processed/total/success_count/failed_count/message", 'data: {"type":"progress","stage":"writing","processed":0,"total":1}\n\ndata: {"type":"complete","success":true,"total":1,"processed":1,"success_count":1,"failed_count":0,"deleted_rows":0,"message":"导入完成"}\n\n'), "导入进度与完成事件", "text/event-stream")
add("data-import/run", import_run, ("post",))

add("common-tools/crypto/aes", operation("常用工具", "AES 加密与解密", "使用请求中的密钥执行 AES；支持 CBC/ECB/GCM，输入与输出编码遵守工具协议。解密错误返回 400。示例密钥为公开示例，不能用于业务。", reply({
    "mode": field("string", "AES 模式", "gcm"), "operation": field("string", "操作类型", "encrypt"), "output": field("string", "encrypt 返回 Base64；decrypt 返回 UTF-8 明文", "<加密后的 Base64>" )}),
    body(obj({"operation": field("string", "加密或解密", "encrypt", enum=["encrypt", "decrypt"]), "mode": field("string", "AES 模式", "gcm", enum=["cbc", "ecb", "gcm"], default="gcm"),
              "key": field("string", "16/24/32 字节密钥，示例仅供演示", "0123456789abcdef"), "key_encoding": field("string", "密钥编码", "utf8", enum=["utf8", "hex", "base64"], default="utf8"),
              "iv": field("string", "CBC 加密可选 Base64 IV（16 字节）；省略自动生成，GCM nonce 自动生成", ""), "data": field("string", "加密时明文，解密时 Base64", "example")}, required=("operation", "mode", "key", "data"))), errors=(400, 500)), ("post",))
SQL_FIELDS = {"database": DATABASE, "sql": field("string", "单条 SQL，不允许多语句", "SELECT 1 AS value")}
add("common-tools/database/format", operation("常用工具", "格式化 SQL", "仅格式化，不执行 SQL；支持 MySQL 方言。", reply(SQL_FIELDS), body(obj(SQL_FIELDS, required=("database", "sql"))), errors=(400, 500)), ("post",))
execute = operation("常用工具", "执行 SQL", "普通用户仅可执行只读语句。SELECT 和只读 WITH 默认每页 50 行，可设置 page_size 和 page_count。管理员写操作首次返回 409 requires_confirmation=true，再传 confirm_write=true 执行。所有操作写审计。", reply({"database": DATABASE,
    "statement_type": field("string", "SQL 类型", "SELECT"), "rows": array(field("object", "结果行", {"value": 1}), "查询结果"), "columns": strings("结果列", ["value"]),
    "total_rows": field("integer", "本次返回的行数", 1), "has_more": field("boolean", "是否还有后续记录", True),
    "total_count": field("integer", "请求 include_total 时返回的查询总行数，保留 SQL 本身的限制", 125),
    "page_size": field("integer", "使用非默认页大小时返回的每页行数", 20),
    "affected_rows": field("integer", "读取或修改行数", 1), "duration_ms": field("number", "执行耗时毫秒", 1.5)}),
    body(obj({**SQL_FIELDS, "confirm_write": field("boolean", "明确确认管理员写操作", False, default=False),
              "page": field("integer", "只读查询起始页码，按 page_size 定位", 1, default=1, minimum=1, maximum=100000),
              "page_size": field("integer", "每页行数，数据工坊查询使用 20", 20, default=50, minimum=1, maximum=50),
              "page_count": field("integer", "SELECT 或只读 WITH 读取的连续页数，乘以 page_size 后不得超过 2,000", 1, default=1, minimum=1, maximum=2000),
              "include_total": field("boolean", "是否返回查询的精确总行数", False, default=False)}, required=("database", "sql"))), errors=(400, 403, 409, 500))
execute["responses"]["409"] = response(obj({"success": field("boolean", "操作未执行", False), "error": field("string", "提示", "写操作需要二次确认"), "requires_confirmation": field("boolean", "需要确认", True),
    "statement_type": field("string", "SQL 类型", "UPDATE"), "sql": field("string", "待确认语句", "UPDATE example_table SET enabled=1 WHERE id=1")}), "管理员写操作需要确认")
add("common-tools/r/01", execute, ("post",))
DATABASE_OBJECT = obj({
    "name": field("string", "数据库对象名称", "example_table"),
    "type": field("string", "对象类型", "BASE TABLE"),
})
add("r/01", operation("数据工坊", "读取数据库对象", "使用当前配置的 MySQL 连接读取可见表、视图、存储过程和函数名称；只读元数据，不执行 SQL。", reply({
    "database": DATABASE,
    "tables": array(DATABASE_OBJECT, "表名称与类型", [{"name": "example_table", "type": "BASE TABLE"}]),
    "views": array(DATABASE_OBJECT, "视图名称与类型", []),
    "routines": array(DATABASE_OBJECT, "存储过程或函数名称与类型", []),
}), body(obj({"database": DATABASE}, required=("database",))), errors=(400, 401, 500)), ("post",))
DATABASE_OBJECT_TYPE = field("string", "对象类型", "BASE TABLE", enum=["BASE TABLE", "TABLE", "VIEW", "PROCEDURE", "FUNCTION", "PACKAGE", "PACKAGE BODY"])
DATABASE_COLUMN = obj({
    "name": field("string", "字段名称", "staff_id"),
    "type": field("string", "数据库字段类型", "BIGINT"),
    "nullable": field("boolean", "是否允许 NULL", False),
    "default": field(["string", "number", "boolean", "null"], "字段默认值", None),
    "comment": field("string", "字段描述", ""),
    "auto_increment": field("boolean", "是否为自增或 identity 字段", True),
    "generated": field("boolean", "是否为生成字段", False),
})
DATABASE_UNIQUE_KEY = obj({
    "name": field("string", "主键或唯一索引名称", "PRIMARY"),
    "primary": field("boolean", "是否为主键", True),
    "columns": strings("组成该约束的字段，按索引顺序排列", ["staff_id"]),
})
DATABASE_PROPOSED_COLUMN = obj({
    "original_name": field(["string", "null"], "现有字段名称；新增字段传 null", "staff_id"),
    "name": field("string", "修改后的字段名称", "staff_id"),
    "type": field("string", "受支持的数据库字段类型", "BIGINT"),
    "nullable": field("boolean", "是否允许 NULL", False),
    "default": field(["string", "number", "boolean", "null"], "字段默认值；空文本表示无默认值", ""),
    "comment": field("string", "字段描述", "员工编号"),
    "auto_increment": field("boolean", "是否自增", False),
    "generated": field("boolean", "是否为生成字段", False),
    "deleted": field("boolean", "是否删除现有字段；主键及唯一键字段不能删除", False),
})
DATABASE_PROPOSED = obj({
    "name": field("string", "表名", "staff"),
    "comment": field("string", "表描述", "员工信息"),
    "columns": array(DATABASE_PROPOSED_COLUMN, "当前全部字段及变更；需保留所有未删除字段", [{
        "original_name": "staff_id", "name": "staff_id", "type": "BIGINT", "nullable": False,
        "default": "", "comment": "员工编号", "auto_increment": True, "generated": False,
    }]),
})
DATABASE_DETAIL = reply({
    "database": DATABASE,
    "name": field("string", "对象名称", "staff"),
    "object_type": field("string", "对象类型；TABLE 类型附带字段和键元数据", "TABLE"),
    "comment": field("string", "表描述；非表对象省略", "员工信息"),
    "engine": field("string", "MySQL 存储引擎；其他情况省略或为空", "InnoDB"),
    "auto_increment": field(["integer", "string", "null"], "MySQL 自增计数；其他情况为空", 17),
    "charset": field("string", "MySQL 字符集；其他情况省略或为空", "utf8mb4"),
    "collation": field("string", "MySQL 排序规则；其他情况省略或为空", "utf8mb4_general_ci"),
    "columns": array(DATABASE_COLUMN, "普通表字段元数据；非表对象省略", [{
        "name": "staff_id", "type": "BIGINT", "nullable": False, "default": None,
        "comment": "员工编号", "auto_increment": True, "generated": False,
    }]),
    "unique_keys": array(DATABASE_UNIQUE_KEY, "表主键和唯一键；非表对象省略", [{"name": "PRIMARY", "primary": True, "columns": ["staff_id"]}]),
    "ddl": field("string", "数据库返回的创建脚本", "CREATE TABLE `staff` (...)")
})
add("r/02", operation(
    "数据工坊", "读取数据库对象详情", "只读取当前连接中已列出的表、视图或过程/函数的属性和创建脚本，不会执行对象脚本。",
    DATABASE_DETAIL,
    body(obj({"database": DATABASE, "name": field("string", "对象名称", "staff"), "object_type": DATABASE_OBJECT_TYPE,
              "data_source_id": field("string", "业务数据源 ID", "source-id")}, required=("database", "name", "object_type"))),
    errors=(400, 401, 500)), ("post",))
add("r/13", operation(
    "数据工坊", "按需读取表创建脚本", "只读取当前连接下普通表的创建脚本。",
    reply({
        "database": DATABASE,
        "name": field("string", "当前表名", "STAFF"),
        "object_type": field("string", "对象类型", "TABLE"),
        "ddl": field("string", "创建脚本；读取失败时为空", "CREATE TABLE staff (id BIGINT)"),
        "ddl_error": field("string", "创建脚本读取失败原因；读取成功时省略", "读取表定义失败"),
    }),
    body(obj({"database": DATABASE, "name": field("string", "普通表名称", "STAFF"), "object_type": field("string", "对象类型", "TABLE", enum=["TABLE", "BASE TABLE"])}, required=("database", "name", "object_type"))),
    errors=(400, 401, 500)), ("post",))
AI_SQL_STATUS = reply({
    "status": field("string", "索引状态", "ready", enum=["missing", "queued", "building", "ready", "stale", "failed"]),
    "database": DATABASE,
    "updated_at": field(["string", "null"], "索引更新时间", "2026-10-24T03:00:00Z", nullable=True),
    "object_count": field("integer", "索引表和视图数", 120),
    "column_count": field("integer", "索引字段数", 2400),
    "document_count": field("integer", "有效文档数，每张表或视图一条", 120),
    "index_version": field(["string", "null"], "schema 指纹版本", "<sha256>", nullable=True),
    "error": field(["string", "null"], "失败或失效原因", None, nullable=True),
    "can_generate": field("boolean", "索引就绪且可生成 SQL", True),
})
add("r/15", operation(
    "数据工坊 AI SQL", "生成只读 SQL 草稿", "基于当前连接结构、M-Schema 与 Vanna 旧版提示流程生成只读草稿。不确定的枚举、字段或关联口径写入 SQL 顶部注释和 warnings，不中断插入；模型仅返回澄清时最多补试一次。危险 SQL、无法解析或无可用结构仍拦截。无警告草稿可进入五分钟有界缓存，此接口不执行 SQL，不使用 Agent 或 tools。",
    reply({
        "database": DATABASE,
        "sql": field("string", "带用户问题注释、已格式化且通过检查的 SQL 脚本；需澄清时为空", "-- 查询订单金额\nSELECT\n  `amount`\nFROM `orders`\nLIMIT 100;"),
        "generation_path": field("string", "生成路径：nql_adapted_rules、vanna_mschema 或 validated_draft_cache", "vanna_mschema"),
        "clarification": field(["string", "null"], "兼容字段；草稿优先模式成功生成时为 null，不确定项转为 warnings 和 SQL 注释", None, nullable=True),
        "warnings": strings("不确定项与采用的假设，同时以 -- 注意：注释写在 SQL 上方；不阻止草稿插入", ["枚举条件所属表无法唯一确认，请补充字段所属表"]),
        "tables": strings("通过元数据复核的表和视图", ["orders"]),
        "columns": strings("SQL 引用的字段", ["amount"]),
        "index_version": field("string", "使用的 schema 指纹", "<sha256>"),
        "metadata_updated_at": field(["string", "null"], "索引更新时间", "2026-10-24T03:00:00Z", nullable=True),
        "validation": obj({"valid": field("boolean", "完整检查无不确定项时为 true；存在警告时为 false，但 can_insert 仍可为 true", True), "read_only": field("boolean", "通过单条只读 SQL 安全检查", True), "message": field("string", "静态检查提示", "只读结构检查通过；业务口径仍需人工确认")}),
        "can_insert": field("boolean", "是否允许填入 SQL 编辑器", True),
    }),
    body(obj({
        "database": DATABASE,
        "question": field("string", "自然语言 SQL 需求，最多 2000 字", "查询订单金额大于 100 的记录"),
        "context_table": field(["string", "null"], "左侧当前选中的表/视图；显式表名优先，服务端校验当前连接索引", "orders", nullable=True),
        "query_id": field(["integer", "string", "null"], "当前编辑器页签标识，仅用于关联界面", 1, nullable=True),
    }, required=("database", "question"))),
    errors=(400, 401, 500, 503)), ("post",))
add("r/16/status", operation(
    "数据工坊 AI SQL", "读取 schema 索引状态", "读取当前连接的 schema 索引。首次使用或索引失效时由后台异步构建；请求距上次检查达到五分钟时批量比较目录指纹，仅更新变化的表文档。",
    AI_SQL_STATUS,
    body(obj({"database": DATABASE}, required=("database",))),
    errors=(400, 401, 503)), ("post",))
add("r/16/refresh", operation(
    "数据工坊 AI SQL", "刷新 schema 索引", "使现有索引失效并按当前连接可见的系统目录异步增量同步；每个连接 30 秒内只接受一次手动刷新，不读取业务行。",
    AI_SQL_STATUS,
    body(obj({"database": DATABASE}, required=("database",))),
    errors=(400, 401, 429, 503)), ("post",))
add("r/03", operation(
    "数据工坊", "判断查询结果是否可编辑", "只读分析 SELECT 语句与目标表的主键/唯一键；仅管理员的单表、非聚合查询在结果包含唯一行键时允许暂存单元格修改。",
    reply({
        "editable": field("boolean", "结果是否支持管理员编辑", True),
        "reason": field("string", "不可编辑原因；可编辑时省略", "查询结果必须包含表的主键或唯一键字段"),
        "table": field("string", "可编辑结果对应的表名", "staff"),
        "key_columns": strings("用于唯一定位数据行的源表主键或唯一键字段", ["staff_id"]),
        "key_result_columns": strings("结果集中对应的行定位列", ["staff_id"]),
        "columns": array(obj({
            "result_name": field("string", "查询结果列名", "staff_id"),
            "source_name": field("string", "源表字段名", "staff_id"),
            "editable": field("boolean", "是否允许编辑该字段", True),
        }), "结果列到源字段的映射", [{"result_name": "staff_id", "source_name": "staff_id", "editable": True}]),
    }),
    body(obj({"database": DATABASE, "sql": field("string", "用于执行并生成当前结果的单表 SELECT", "SELECT staff_id, name FROM staff"),
              "columns": strings("查询结果列名", ["staff_id", "name"])}, required=("database", "sql", "columns"))),
    errors=(400, 401, 500)), ("post",))
add("r/04", operation(
    "数据工坊", "预览表结构变更", "根据当前表结构和完整 proposed 字段清单生成 DDL 预览；不会执行 DDL 或写入数据库。",
    reply({"database": DATABASE, "statements": strings("按执行顺序生成的 DDL；无变化时为空数组", ["ALTER TABLE `staff` ADD COLUMN `name` VARCHAR(255)"])}),
    body(obj({"database": DATABASE, "table": field("string", "现有表名", "staff"), "proposed": DATABASE_PROPOSED}, required=("database", "table", "proposed"))),
    errors=(400, 401, 500)), ("post",))
schema_apply = operation(
    "数据工坊", "应用表结构变更", "仅管理员可执行。先返回 409 和完整 DDL 供二次确认；逐条执行后的部分失败会返回已完成语句数，数据库 DDL 不支持统一回滚。",
    reply({"affected_statements": field("integer", "已应用的 DDL 条数", 1), "message": field("string", "执行结果", "已应用 1 条结构修改")}),
    body(obj({"database": DATABASE, "table": field("string", "现有表名", "staff"), "proposed": DATABASE_PROPOSED,
              "confirm_write": field("boolean", "仅在用户确认 409 预览后设置为 true", False, default=False)}, required=("database", "table", "proposed"))),
    errors=(400, 401, 403, 409, 500))
schema_apply["responses"]["409"] = response(obj({
    "success": field("boolean", "操作尚未执行", False), "error": field("string", "提示", "表结构变更需要二次确认"),
    "requires_confirmation": field("boolean", "需要明确确认", True), "statement_type": field("string", "变更类型", "ALTER"),
    "sql": field("string", "待确认的完整 DDL 预览", "ALTER TABLE `staff` ADD COLUMN `name` VARCHAR(255)"),
}), "管理员确认前不执行 DDL")
schema_apply["responses"]["500"] = response(obj({
    "success": field("boolean", "操作失败", False),
    "error": field("string", "错误原因", "DDL 部分执行失败"),
    "partial": field("boolean", "是否已部分应用 DDL", True),
    "affected_statements": field("integer", "已应用的 DDL 条数", 1),
}, example={"success": False, "error": "DDL 部分执行失败", "partial": True, "affected_statements": 1}), "DDL 部分执行失败")
add("r/05", schema_apply, ("post",))
row_change = obj({
    "column": field("string", "待修改的源表字段", "name"),
    "original": field(["string", "number", "boolean", "null"], "页面读取到的原值，用于并发冲突检测", "旧姓名"),
    "value": field(["string", "number", "boolean", "null"], "确认写入的新值；null 表示数据库 NULL", "新姓名"),
})
row_edit = obj({
    "key_values": obj({"staff_id": field(["string", "number", "boolean"], "主键或唯一键值", 17)}),
    "changes": array(row_change, "该行待修改的字段", [{"column": "name", "original": "旧姓名", "value": "新姓名"}]),
})
data_update = operation(
    "数据工坊", "保存查询结果修改", "仅管理员可调用。行必须由完整主键或唯一键定位，服务端重新校验字段并以原值做并发冲突检测；先返回 409 预览，确认后才更新。",
    reply({"affected_rows": field("integer", "已更新的数据行数", 1), "message": field("string", "执行结果", "已保存 1 行")}),
    body(obj({"database": DATABASE, "table": field("string", "可编辑结果对应的表名", "staff"),
              "key_columns": strings("完整主键或唯一键字段", ["staff_id"]),
              "edits": array(row_edit, "待保存的行和字段修改", [{"key_values": {"staff_id": 17}, "changes": [{"column": "name", "original": "旧姓名", "value": "新姓名"}]}]),
              "confirm_write": field("boolean", "仅在用户确认 409 预览后设置为 true", False, default=False)}, required=("database", "table", "key_columns", "edits"))),
    errors=(400, 401, 403, 409, 500))
data_update["responses"]["409"] = response(obj({
    "success": field("boolean", "操作尚未执行", False), "error": field("string", "提示", "数据修改需要二次确认"),
    "requires_confirmation": field("boolean", "需要明确确认", True), "statement_type": field("string", "修改类型", "UPDATE"),
    "sql": field("string", "待确认的更新语句", "UPDATE `staff` SET `name` = '新姓名' WHERE `staff_id` = 17"),
}), "管理员确认前不更新数据")
add("r/06", data_update, ("post",))
table_action = operation(
    "数据工坊", "表菜单操作", "支持删除或重命名表；复用 SQL 校验、审计和二次确认。",
    reply({"statement_type": field("string", "SQL 类型", "drop"), "affected_rows": field("integer", "影响行数", 0)}),
    body(obj({"database": DATABASE, "table": field("string", "现有表名", "staff"),
              "action": field("string", "表菜单操作类型", "rename", enum=["drop", "rename"]),
              "new_name": field("string", "重命名后的表名；删除时省略", "staff_archive"),
              "confirm_write": field("boolean", "仅在确认 409 中的 SQL 后设置为 true", False, default=False)},
             required=("database", "table", "action"))),
    errors=(400, 401, 403, 409, 500))
table_action["responses"]["409"] = response(obj({
    "success": field("boolean", "操作尚未执行", False), "error": field("string", "提示", "表操作需要二次确认"),
    "requires_confirmation": field("boolean", "需要明确确认", True),
    "statement_type": field("string", "SQL 类型", "drop"), "sql": field("string", "待确认语句", "DROP TABLE `staff`"),
}), "确认前不执行表操作")
add("r/07", table_action, ("post",))
csv_export = operation(
    "数据工坊", "导出查询结果", "导出整表或只读 SELECT/WITH 的完整结果为 CSV，不受界面分页影响。",
    request=body(obj({"database": DATABASE, "table": field("string", "整表导出时填写", "staff"),
                      "sql": field("string", "查询结果导出时填写，只允许只读 SELECT/WITH", "SELECT staff_id, name FROM staff")},
                     required=("database",), example={"database": "mysql", "table": "staff"})),
    errors=(400, 401, 500))
csv_export["responses"]["200"] = response(
    field("string", "UTF-8 CSV 文件字节", "<CSV binary>", format="binary"), "CSV 文件（UTF-8 BOM）", "text/csv")
csv_export["responses"]["200"]["headers"] = {
    "Content-Disposition": {"schema": {"type": "string"}, "description": "下载文件名"},
    "X-Export-Rows": {"schema": {"type": "integer"}, "description": "导出的数据行数"},
}
add("r/08", csv_export, ("post",))
COMPLETION_ITEM = obj({
    "name": field("string", "表名或字段名", "staff_name"),
    "type": field("string", "候选类型", "字段"),
})
add("r/09", operation(
    "数据工坊", "读取 SQL 补全候选", "按输入前缀读取有限数量的表名和字段名；提供 table 时只读取该表的字段，不扫描全库字段目录。",
    reply({
        "database": DATABASE,
        "tables": array(COMPLETION_ITEM, "最多 12 个匹配表名", []),
        "columns": array(COMPLETION_ITEM, "最多 12 个匹配字段名", []),
    }),
    body(obj({
        "database": DATABASE,
        "prefix": field("string", "当前输入前缀", "sta", default=""),
        "table": field("string", "仅查询该表字段时指定的表名", "staff", default=""),
        "tables_only": field("boolean", "仅返回表候选", False, default=False),
    }, required=("database",))), errors=(400, 401, 500)), ("post",))
procedure_replace = operation(
    "数据工坊", "替换 MySQL 存储过程", "只接受当前对象名称对应的单条 CREATE PROCEDURE。先读取旧定义并要求确认；服务端执行 DROP 和 CREATE，新脚本失败时尝试重建旧定义。两条 DDL 不能组成原子事务。",
    reply({
        "statement_type": field("string", "执行的 SQL 类型", "create procedure"),
        "duration_ms": field("number", "执行耗时毫秒", 2.5),
    }),
    body(obj({
        "database": field("string", "仅支持 mysql", "mysql", enum=["mysql"]),
        "name": field("string", "现有存储过程名称", "refresh_staff"),
        "sql": field("string", "新 CREATE PROCEDURE 脚本", "CREATE PROCEDURE refresh_staff() SELECT 1"),
        "confirm_write": field("boolean", "仅在确认 409 提示后设置为 true", False, default=False),
    }, required=("database", "name", "sql"))), errors=(400, 401, 403, 409, 500))
procedure_replace["responses"]["400"] = response(obj({
    "success": field("boolean", "操作未成功", False),
    "error": field("string", "输入错误或新脚本创建失败；创建失败时会说明旧定义是否已恢复", "新过程创建失败；旧过程已自动恢复"),
    "restored": field("boolean", "旧过程是否已恢复", True),
    "partial": field("boolean", "是否需要人工检查", False),
    "recovery_ddl": field("string", "用于核对或手动恢复的旧过程脚本", "CREATE PROCEDURE refresh_staff() SELECT 1"),
}), "替换失败；新脚本创建失败时服务端已尝试恢复原定义")
procedure_replace["responses"]["409"] = response(obj({
    "success": field("boolean", "操作尚未执行", False),
    "error": field("string", "提示", "MySQL 存储过程替换需要二次确认"),
    "requires_confirmation": field("boolean", "需要明确确认", True),
    "statement_type": field("string", "待执行的 SQL 类型", "drop procedure"),
    "sql": field("string", "确认后服务端执行的删除语句", "DROP PROCEDURE `refresh_staff`"),
}), "确认前不执行过程替换")
procedure_replace["responses"]["500"] = response(obj({
    "success": field("boolean", "操作失败", False),
    "error": field("string", "新脚本和自动恢复均失败时的说明", "自动恢复旧过程失败"),
    "restored": field("boolean", "旧过程是否已恢复", False),
    "partial": field("boolean", "需要人工检查", True),
    "recovery_ddl": field("string", "用于手动恢复的旧过程脚本", "CREATE PROCEDURE refresh_staff() SELECT 1"),
}), "自动恢复失败；响应中附带旧过程脚本")
add("r/10", procedure_replace, ("post",))
python_fields = {"code": field("string", "Docker 沙箱 Python 代码，结果通过 output 返回", "output = {'value': input_data.get('value', 0) + 1}"),
                 "input": field(["object", "array", "string"], "JSON 对象/数组或其 JSON 字符串；脚本通过 input_data 读取", {"value": 1})}
python_run = operation("常用工具", "执行 Python 沙箱", "在隔离 Docker 沙箱执行代码。JSON 模式提交 code/input；multipart 模式额外上传文件。输出、文件大小和执行时长受沙箱限制。", reply({"output": field(["object", "array", "string", "number", "boolean", "null"], "脚本 output 的 JSON 序列化结果", {"value": 2}),
    "stdout": field("string", "标准输出", ""), "stderr": field("string", "标准错误", ""), "files": array(FILE, "生成并保存的文件", []), "duration_ms": field("number", "耗时毫秒", 50)}), body(obj(python_fields, required=("code",))), errors=(400, 500))
python_run["requestBody"]["content"].update(body(obj({"code": python_fields["code"], "input": field("string", "JSON 编码的脚本输入", '{"value":1}'), "file": UPLOAD}, required=("code",)), "multipart/form-data")["content"])
add("common-tools/python/run", python_run, ("post",))

OCR_ROW = obj({
    "pf_id": field("integer", "明细在返回 data 列表中的序号，从 1 开始", 1),
    "pf_l1": field("string", "评价内容一级分类", "一、人员配备及资质(15分)"),
    "pf_l2": field("string", "评价内容二级项目", "1. 管理人员配置"),
    "points": field(["number", "null"], "项目分值；无单独分值时为空", 5),
    "khbz": field("string", "考核标准", "每少1人扣1分"),
    "pf": field(["number", "null"], "实际评分；未单独评分时为空", 4),
    "pf_marker": field("string", "评分人", "示例评分人"),
    "pf_bz": field("string", "备注", ""),
}, "按表格行输出；跨页的评价项会合并。")
OCR_SUMMARY = obj({
    "city": field("string", "地市", "示例市"),
    "county": field("string", "县区", "示例县"),
    "title": field("string", "汇总表中的单位名称", "示例劳务公司有限公司"),
    "total_score": field(["number", "null"], "汇总表得分", 78),
    "rating": field("string", "评价等级", "良好"),
})
OCR_RESULT = obj({
    "title": field("string", "施工劳务分包商名称", "示例劳务公司有限公司"),
    "data": array(OCR_ROW, "评价明细"),
    "add_score": strings("加分规则条目", ["发现设备质量隐患，经核定每起可加1分"]),
    "total_score": field(["number", "null"], "评价总得分；未填写或未确认时为 null，不用印刷满分或明细合计替代", 78),
    "others": obj({
        "rating_rule": field("string", "评价等级规则原文", "评分≥85分为优秀，85分>评分≥70分为良好"),
        "rating": field("string", "评价等级", "良好"),
        "date": field("string", "评价日期", "2026年9月18日"),
        "signature": field("string", "OCR 识别的签名文本", "示例签名"),
        "summary": OCR_SUMMARY,
        "warnings": strings("降级解析或字段留空的原因；无问题时省略", ["第 1 项评分框跨越单元格边界，评分已留空"]),
    }),
})
OCR_RESPONSE = obj(OCR_RESULT["properties"])
OCR_REQUEST = body(obj({
    "file": array({**UPLOAD, "description": "一个 PDF/DOCX/XLSX/XLSM 文件，或重复上传多个图片文件；不因页数/图片数超过两项而拒绝，只解析前两页/前两张图片；大小上限遵循 WORKFLOW_MAX_FILE_BYTES"}, "上传多个图片时共用 file 字段"),
    "columns": field("string", '可选 JSON 字段数组；不传或传 null 表示识别全部字段。支持 title、pf_id、pf_l1、pf_l2、points、khbz、pf、pf_marker、pf_bz、add_score、total_score、others；选择汇总字段时补识别汇总区域，无法确认时回退完整 OCR', '["title","pf","pf_marker","pf_bz","total_score"]'),
}, required=("file",)), "multipart/form-data")
add("scene/ocr_evaluation/parse", operation(
    "场景接口", "劳务驻点队伍评价ocr识别",
    "持有管理台会话后上传固定版式评价表 PDF、DOCX、XLSX/XLSM，或多个图片文件；不因页数/图片数超过两项而拒绝，仅解析前两页/前两张图片。图片按识别到的评价表表头自动调整页序；只有一页/一张时尽量解析并返回缺页 warning。可用 columns JSON 数组限制识别字段；不传或传 null 时识别全部字段。按所选明细列采用局部 OCR；选择 add_score、total_score 或 others 时补识别标签定位的底部及下方汇总区域，无法确认时回退完整 OCR，保留总分交叉校验。Excel 单元格表格直接解析，不调用大模型、不创建持久文件。",
    OCR_RESPONSE, OCR_REQUEST, errors=(400, 401, 413, 415, 500, 503)), ("post",))
_ocr_evaluation_contract = CONTRACTS.pop(("post", "/myai/apijson/manager/scene/ocr_evaluation/parse"))
_ocr_evaluation_contract["security"] = [{"ManagerSession": []}]
_ocr_evaluation_path = "/myai/apijson/scene/ocr_evaluation/parse"
PUBLIC_CONTRACTS[("post", _ocr_evaluation_path)] = _ocr_evaluation_contract
_ocr_evaluation_plus_contract = deepcopy(_ocr_evaluation_contract)
_ocr_evaluation_plus_contract["summary"] = "劳务驻点队伍评价 OCR 优化接口"
_ocr_evaluation_plus_contract["description"] = (
    "独立优化入口；扫描 PDF/图片使用有线单元格检测、合并关系恢复及评分/评分人/备注格内识别，原 parse 行为不变。"
)
PUBLIC_CONTRACTS[("post", _ocr_evaluation_path + "_plus")] = _ocr_evaluation_plus_contract

QUERY_DRAFT = obj({"id": field("string", "查询标签 ID", "query-1"), "name": field("string", "标签标题", "查询 1"),
                   "sql": field("string", "未执行的 SQL 草稿", "SELECT 1")})
QUERY_WORKSPACE = obj({"queries": array(QUERY_DRAFT, "查询标签"), "activeId": field("string", "活动标签 ID", "query-1")})
add("r/11", operation("数据库工作台", "读取查询草稿", "读取当前账号在指定数据库保存的草稿；未指定时使用上次选择的数据库。",
    obj({"database": DATABASE, "workspace": QUERY_WORKSPACE}), body(obj({"database": DATABASE})), errors=(400, 401, 403, 500)), ("post",))
add("r/12", operation("数据库工作台", "保存查询草稿", "按当前账号及数据库保存标签和 SQL 草稿，不执行 SQL。",
    request=body(obj({"database": DATABASE, **QUERY_WORKSPACE["properties"]}, required=("database", "queries"))), errors=(400, 401, 403, 500)), ("post",))

EMPLOYEE_DETAILS = obj({
    "birth_date": field(["string", "null"], "出生日期 YYYY-MM-DD", "1990-05-01"),
    "hire_date": field(["string", "null"], "入职日期 YYYY-MM-DD", "2023-05-01"),
    "supervisor_id": field(["integer", "null"], "直属领导用户 ID", None),
    "birthday_enabled": field("boolean", "是否启用生日祝福", False),
}, "人员扩展资料，只允许管理员读取或修改。")
add("employee-profiles/query", operation("认证与用户", "读取人员扩展资料", "管理员按用户名读取人员扩展资料。",
    reply({"details": EMPLOYEE_DETAILS}), body(obj({"username": USER["properties"]["username"]}, required=("username",))),
    errors=(400, 403, 404, 500)), ("post",))
add("employee-profiles/{username}/upsert", operation("认证与用户", "更新人员扩展资料", "管理员更新指定人员的扩展资料；employee_user_id 必须与当前账号 ID 一致。",
    request=body(obj({"employee_user_id": field("integer", "当前账号的用户 ID", 42), "employee_details": EMPLOYEE_DETAILS,
                     **{key: USER["properties"][key] for key in ("full_name", "organization", "application_reason")}},
                     required=("employee_user_id", "employee_details"))), errors=(400, 401, 403, 404, 500)), ("post",))
add("employee-profiles/birthdays/{operation}", operation("认证与用户", "管理生日私聊任务", "管理员查看生日私聊任务状态，或申请重试可重试的发送。",
    field("object", "生日任务状态和统计", {}), parameters=[parameter("operation", field("string", "操作", "status", enum=["status", "retry"]), "path", True)],
    errors=(400, 403, 404, 500)), ("post",))

SQL_CATALOG = obj({"folders": array(field("object", "可见的 SQL 接口目录", {"name": "报表", "prefix": "reports"}), "目录列表"),
                   "revision": field("integer", "目录当前版本", 1)})
SQL_DEFINITION = obj({"name": field("string", "接口名称", "示例报表"),
    "method": field("string", "发布接口方法", "POST"), "path": field("string", "目录内相对路由", "example"),
    "db": DATABASE, "sql": field("string", "待验证或执行的查询 SQL", "SELECT 1"),
    "params": field("object", "参数配置，按名称定义", {}), "outputs": array(field("object", "结果列说明", {"name": "id", "description": "编号"}), "列说明", []),
}, required=("name", "method", "path", "db", "sql"))
SQL_ROUTE_IDS = {"folder_id": field("string", "目录 ID", "folder-example"), "api_id": field("string", "接口 ID", "api-example")}
add("sql2api/catalog", operation("SQL 转接口", "读取 SQL 接口目录", "读取当前登录用户可见的目录及版本。",
    SQL_CATALOG, EMPTY_QUERY, errors=(401, 500)), ("post",))
add("sql2api/change", operation("SQL 转接口", "修改 SQL 接口目录", "按当前目录版本执行变更；目录、接口及定义字段根据 action 提供。已有发布记录的接口须先下线再删除。",
    SQL_CATALOG, body(obj({**SQL_ROUTE_IDS, "revision": SQL_CATALOG["properties"]["revision"], "definition": SQL_DEFINITION,
       "action": field("string", "目录变更动作", "create-folder", enum=["create-folder", "delete-folder", "create-api", "delete-api", "save", "publish", "unpublish"]),
       "name": field("string", "新目录名称", "报表"), "prefix": field("string", "新目录路由前缀", "reports")},
       required=("action", "revision"))), errors=(400, 401, 403, 409, 500)), ("post",))
add("sql2api/trial", operation("SQL 转接口", "试运行 SQL 接口", "校验并执行传入的查询定义，返回试运行结果，不发布接口。",
    field("object", "查询列和数据行", {"columns": [{"name": "id"}], "rows": [{"id": 1}]}),
    body(obj({**SQL_ROUTE_IDS, "definition": SQL_DEFINITION, "values": field("object", "本次绑定的参数值", {})},
             required=("folder_id", "api_id", "definition"))), errors=(400, 401, 403, 500)), ("post",))
