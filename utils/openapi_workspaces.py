"""OpenAPI contracts for workflows, agents, scheduling, files and WiChat."""

from agent.agent_studio.custom_python import MAX_PYTHON_CODE_CHARS
from utils.openapi_manager import DATABASE, USER
from utils.openapi_schema import array, body, field, obj, operation, parameter, reply, response, strings, BINARY, FILE, UPLOAD, SUCCESS_MESSAGE

CONTRACTS = {}


def add(prefix, path, details, methods=("get",)):
    for method in methods:
        CONTRACTS[(method, prefix + path)] = details


EMPTY_QUERY = body(obj({}))


WORKFLOW_PREFIX = "/myai/apijson/manager/workflows"
WORKFLOW_DEFINITION = obj({
    "nodes": array(obj({"id": field("string", "节点唯一 ID", "start"), "type": field("string", "注册的节点类型", "start"),
        "config": field("object", "节点配置；start.input_params 与 end.output_params 声明输入/输出", {"input_params": [{"name": "question", "type": "String", "required": True}]}),
        "position": field("object", "画布位置", {"x": 0, "y": 0})}), "节点列表", [
            {"id": "start", "type": "start", "config": {"input_params": [{"name": "question", "type": "String", "required": True}]}, "position": {"x": 0, "y": 0}},
            {"id": "end", "type": "end", "config": {"output_params": [{"name": "answer", "type": "String", "source": "{{ nodes.start.question }}"}]}, "position": {"x": 300, "y": 0}}]),
    "edges": array(obj({"source": field("string", "来源节点 ID", "start"), "target": field("string", "目标节点 ID", "end")}), "节点连线"),
}, "完整的声明式节点/连线定义；服务端校验节点、端口与输入/输出引用。")
WORKFLOW_INPUT = obj({"name": field("string", "工作流名称", "示例工作流"), "description": field("string", "用途说明", "回显用户问题"), "definition": WORKFLOW_DEFINITION}, required=("name", "definition"))
WORKFLOW = obj({"id": field("integer", "工作流 ID", 1), **WORKFLOW_INPUT["properties"], "created_by": field("string", "创建者", "demo"),
    "api_enabled": field("boolean", "是否发布为 API", False), "api_name": field(["string", "null"], "发布接口名称", "示例接口"), "api_method": field("string", "发布方法", "POST"),
    "api_description": field(["string", "null"], "发布接口说明", "示例接口说明")})
RUN = obj({"run_id": field("string", "运行 ID", "run-example"), "workflow_id": field("integer", "工作流 ID", 1),
    "status": field("string", "运行阶段", "succeeded", enum=["queued", "running", "succeeded", "failed"]), "input": field("object", "运行入参", {"question": "你好"}),
    "output": field(["object", "null"], "value 最终输出、nodes 节点输出、trace 执行轨迹及文件元数据", {"value": "你好", "nodes": {}, "trace": []}), "error": field(["string", "null"], "运行失败原因", None),
    "current_node": field("string", "当前运行节点；完成后为空", "")})
QUEUED = reply({"run_id": field("string", "运行 ID", "run-example"), "status": field("string", "已入队", "queued"), "status_url": field("string", "状态轮询地址", "/myai/apijson/workflows/1/runs/run-example")})
WORKFLOW_RUN_INPUT = obj({"input": field("object", "符合开始节点声明的工作流输入变量", {"question": "你好"})}, example={"input": {"question": "你好"}})
WORKFLOW_RUN_BODY = body(WORKFLOW_RUN_INPUT, required=True)
WORKFLOW_RUN_BODY["content"].update(body(obj({"input": field("string", "JSON 编码的工作流输入", '{"question":"解析附件"}'), "file": UPLOAD}, required=("input",)), "multipart/form-data")["content"])
add(WORKFLOW_PREFIX, "/query", operation("工作流管理", "工作流列表", "列出登录用户可见的工作流，编辑/运行权限另按所有权校验。", reply({"workflows": array(WORKFLOW, "工作流列表")}), EMPTY_QUERY), ("post",))
add(WORKFLOW_PREFIX, "/published", operation("工作流管理", "已发布 API 列表", "返回已发布工作流的调用路径、方法和开始节点输入声明。", reply({"apis": array(obj({"id": field("integer", "工作流 ID", 1),
    "name": field("string", "发布名称", "示例接口"), "description": field("string", "发布说明", "回显输入"), "url": field("string", "调用路径", "/myai/apijson/workflows/1/run"),
    "method": field("string", "调用方法", "POST"), "input_params": array(field("object", "输入字段的 name/type/required 声明", {"name": "question", "type": "String", "required": True}), "工作流输入字段")}), "发布接口列表")}), EMPTY_QUERY), ("post",))
add(WORKFLOW_PREFIX, "/node-types", operation("工作流管理", "节点输出契约", "返回注册节点的可用输出字段及类型。", reply({"outputs": field("object", "节点类型到输出字段声明列表的映射", {"start": [{"name": "question", "type": "String"}]})}), EMPTY_QUERY), ("post",))
add(WORKFLOW_PREFIX, "", operation("工作流管理", "创建工作流", "校验完整定义并保存，创建者取当前登录用户。", reply({"workflow": WORKFLOW}), body(WORKFLOW_INPUT)), ("post",))
add(WORKFLOW_PREFIX, "/{workflow_id}", operation("工作流管理", "工作流详情", "查看需要登录；修改需要管理员或工作流创建者，且通过定义校验。", reply({"workflow": WORKFLOW}), EMPTY_QUERY, errors=(400, 403, 404, 500)), ("post",))
add(WORKFLOW_PREFIX, "/{workflow_id}", operation("工作流管理", "更新工作流", "查看需要登录；修改需要管理员或工作流创建者，且通过定义校验。", reply({"workflow": WORKFLOW}), body(WORKFLOW_INPUT), errors=(400, 403, 404, 500)), ("put",))
add(WORKFLOW_PREFIX, "/{workflow_id}", operation("工作流管理", "删除工作流", "仅管理员或创建者可删除。", errors=(403, 404, 500)), ("delete",))
add(WORKFLOW_PREFIX, "/{workflow_id}/runs", operation("工作流管理", "工作流运行历史", "读取工作流运行记录；需要工作流访问权限。", reply({"runs": array(obj({k: v for k, v in RUN["properties"].items() if k not in {"input", "output", "error"}}), "运行记录")}), EMPTY_QUERY, errors=(403, 404, 500)), ("post",))
add(WORKFLOW_PREFIX, "/{workflow_id}/run", operation("工作流管理", "试运行工作流", "仅管理员或创建者可试运行；返回 202 后轮询状态。支持 JSON 输入和 multipart 文件。", obj(QUEUED["properties"], example={**QUEUED["example"], "status_url": "/myai/apijson/manager/workflows/1/runs/run-example"}), WORKFLOW_RUN_BODY, status=202, errors=(400, 403, 404, 500)), ("post",))
add(WORKFLOW_PREFIX, "/{workflow_id}/runs/{run_id}", operation("工作流管理", "试运行状态", "读取此工作流指定运行的状态、输出和节点轨迹。", reply({"run": RUN}), EMPTY_QUERY, errors=(403, 404, 500)), ("post",))
add(WORKFLOW_PREFIX, "/{workflow_id}/publish", operation("工作流管理", "发布工作流 API", "仅管理员或创建者可发布。执行发布入口仍校验管理台会话及访问权限。", SUCCESS_MESSAGE,
    body(obj({"api_name": field("string", "发布名称", "示例接口"), "api_method": field("string", "调用方法", "POST", enum=["GET", "POST"]), "api_description": field("string", "接口说明", "回显用户问题")}))), ("post",))
add(WORKFLOW_PREFIX, "/{workflow_id}/publish", operation("工作流管理", "撤销 API 发布", "仅管理员或创建者可撤销；第三方将无法执行未发布的工作流。", errors=(403, 404, 500)), ("delete",))
for method in ["get", "post"]:
    run = operation("工作流", "执行工作流", "请求方法必须与发布配置一致。普通节点工作流返回 202 并异步执行；包含文档生成节点时同步返回 200 文件附件，或无附件时返回 output。GET 输入以开始节点字段名作为查询参数，非字符串值使用 JSON 编码。POST 推荐 {input:{...}}，也兼容直接输入对象。", QUEUED,
        WORKFLOW_RUN_BODY if method == "post" else None, status=202, errors=(400, 403, 404, 405, 500))
    run["responses"]["200"] = response(reply({"run_id": field("string", "运行 ID", "run-example"), "status": field("string", "完成状态", "succeeded"), "output": field(["object", "array", "string", "number", "boolean", "null"], "结束节点输出值", "你好")}), "同步运行结果或文件附件")
    run["responses"]["200"]["content"]["application/octet-stream"] = {"schema": BINARY}
    run["responses"]["200"]["headers"] = {"Content-Disposition": {"description": "文件响应的附件文件名", "schema": {"type": "string"}, "example": "attachment; filename*=UTF-8''example.pdf"}}
    if method == "get":
        run["parameters"] = [{**parameter("input", field("object", "将此对象按键展开为工作流查询变量；字段名由开始节点声明决定", {"question": "你好"})), "style": "form", "explode": True}]
    add("/myai/apijson/workflows", "/{workflow_id}/run", run, (method,))
add("/myai/apijson/workflows", "/{workflow_id}/runs/{run_id}", operation("工作流", "工作流运行状态", "读取异步工作流的状态和结果；须满足工作流发布/访问权限。", reply({"run": RUN}), EMPTY_QUERY, errors=(403, 404, 500)), ("post",))
download = operation("工作流", "下载运行生成文件", "以运行 ID 和文件名下载生成附件；禁止路径穿越。文件不存在或已清理时返回 404。", errors=(400, 403, 404, 500))
download["responses"]["200"] = response(BINARY, "文件附件", "application/octet-stream")
add("/myai/apijson/workflows", "/{workflow_id}/runs/{run_id}/files/{filename}", download)

AGENT_PREFIX = "/myai/apijson/manager/agent-studio"
AGENT_INPUT = obj({"name": field("string", "智能体名称", "示例智能体", maxLength=120), "agent_type": field("string", "智能体类型", "dialogue", enum=["dialogue", "work", "scenario"], default="dialogue"), "project_name": field("string", "创建工作型智能体时绑定的本地项目目录名；创建后不可更改", "my-project", maxLength=255), "description": field("string", "用途简介", "执行简单计算", maxLength=500),
    "instructions": field("string", "系统指令", "准确回答问题，必要时使用计算工具", maxLength=16000), "model": field("string", "模型名称；空值使用默认", ""),
    "tools": strings("内置工具或创建者本人的自定义工具 ID，从工具目录读取", ["calculate"]), "collections": strings("knowledge_search 必须至少绑定一个可用集合", [])}, required=("name",))
AGENT_INPUT["allOf"] = [{
    "if": {"properties": {"agent_type": {"const": "scenario"}}, "required": ["agent_type"]},
    "then": {},
    "else": {"required": ["instructions"]},
}]
AGENT = obj({"id": field("integer", "智能体 ID", 1), **AGENT_INPUT["properties"], "scenario_active_model_id": field(["string", "null"], "已启用的场景模型 ID"), "created_by": field("string", "创建者", "demo"), "api_enabled": field("boolean", "API 是否发布", False)})
AGENT_RUN = reply({"run_id": field("string", "运行 ID", "run-example"), "answer": field("string", "模型回答", "结果是 2。"), "duration_ms": field("integer", "执行耗时毫秒", 100)})
AGENT_QUESTION = obj({"question": field("string", "用户问题", "1+1 等于多少", maxLength=4000)}, required=("question",))
add(AGENT_PREFIX, "/tools", operation("智能体工坊", "智能体可用工具", "列出内置工具和当前用户的自定义工具摘要。", reply({"tools": array(obj({"id": field("string", "工具 ID", "calculate"), "name": field("string", "工具名称", "安全计算"), "description": field("string", "工具能力说明", "执行基础算术表达式"), "kind": field("string", "自定义工具的执行方式，内置工具省略", "python", enum=["python", "http"])}), "工具清单")}), EMPTY_QUERY), ("post",))
CUSTOM_TOOL_ID = field("string", "自定义工具 ID", "custom_0123456789abcdef0123456789abcdef")
CUSTOM_TOOL_FIELDS = {
    "name": field("string", "工具名称", "计算订单金额", maxLength=120),
    "description": field("string", "用途与调用条件", "用户提供数量时计算订单金额", maxLength=1200),
    "parameters": field("object", "对象类型 JSON Schema，参数需含 type 和 description", {
        "type": "object", "properties": {"quantity": {"type": "integer", "description": "订单数量"}},
        "required": ["quantity"],
    }),
    "returns": field("string", "返回字段、含义与单位", "amount 表示金额，单位为元", maxLength=1000),
    "kind": field("string", "执行方式", "python", enum=["python", "http"]),
    "code": field("string", "Python 函数，入口为 def run(input_data)，用 return 返回 JSON 结果",
                  'def run(input_data):\n    return {"amount": input_data["quantity"] * 7}', maxLength=MAX_PYTHON_CODE_CHARS),
    "method": field("string", "HTTP 工具请求方法", "POST", enum=["GET", "POST"]),
    "url": field("string", "服务端登记的 HTTP(S) 地址", "https://api.example.com/orders/query", maxLength=1500),
}
CUSTOM_TOOL = obj({"id": CUSTOM_TOOL_ID, **CUSTOM_TOOL_FIELDS})
CUSTOM_TOOL_BODY = body(obj(
    CUSTOM_TOOL_FIELDS, required=("name", "description", "parameters", "returns", "kind"),
    example={key: value["example"] for key, value in CUSTOM_TOOL_FIELDS.items() if key not in {"method", "url"}},
))
CUSTOM_TOOL_PATH = (parameter("tool_id", CUSTOM_TOOL_ID, location="path", required=True),)
add(AGENT_PREFIX, "/custom-tools/query", operation("智能体工坊", "查询个人自定义工具",
    "返回当前账号保存的完整工具文档与执行配置。",
    reply({"tools": array(CUSTOM_TOOL, "个人自定义工具")}), EMPTY_QUERY, errors=(401, 503)), ("post",))
add(AGENT_PREFIX, "/custom-tools", operation("智能体工坊", "新建自定义工具",
    "将工具保存到当前账号。Python 工具须填写 code，HTTP 工具须填写 method 和已登记的 url。",
    reply({"tool": CUSTOM_TOOL}), CUSTOM_TOOL_BODY, errors=(400, 401, 503)), ("post",))
add(AGENT_PREFIX, "/custom-tools/{tool_id}", operation("智能体工坊", "更新自定义工具",
    "完整替换本人工具的文档和实现，已绑定的智能体下一次运行使用新定义。",
    reply({"tool": CUSTOM_TOOL}), CUSTOM_TOOL_BODY, parameters=CUSTOM_TOOL_PATH,
    errors=(400, 401, 404, 503)), ("put",))
add(AGENT_PREFIX, "/custom-tools/{tool_id}", operation("智能体工坊", "删除自定义工具",
    "删除本人工具。已绑定的智能体需移除此工具后才能继续运行。",
    parameters=CUSTOM_TOOL_PATH, errors=(401, 404, 503)), ("delete",))
add(AGENT_PREFIX, "/collections", operation("智能体工坊", "智能体可用知识库", "读取可绑定知识库的集合列表；ChromaDB 不可达时返回 503。", reply({"collections": strings("集合名称", ["default"])}), EMPTY_QUERY, errors=(500, 503)), ("post",))
add(AGENT_PREFIX, "/agents/query", operation("智能体工坊", "智能体列表", "列出当前登录用户可见的智能体。", reply({"agents": array(AGENT, "智能体列表")}), EMPTY_QUERY), ("post",))
for method, path, summary in [("post", "/agents", "创建智能体"), ("put", "/agents/{agent_id}", "更新智能体")]:
    add(AGENT_PREFIX, path, operation("智能体工坊", summary, "校验系统指令和工具授权；启用知识检索时必须绑定可用知识库。修改需要管理员或创建者。", reply({"agent": AGENT}), body(AGENT_INPUT), errors=(400, 403, 404, 500)), (method,))
add(AGENT_PREFIX, "/agents/{agent_id}", operation("智能体工坊", "删除智能体", "仅管理员或创建者可删除。", errors=(403, 404, 500)), ("delete",))
for method, summary in [("post", "发布智能体 API"), ("delete", "撤销智能体 API")]:
    add(AGENT_PREFIX, "/agents/{agent_id}/publish", operation("智能体工坊", summary, "仅管理员或创建者可操作。场景型发布前需启用模型。第三方调用仍需有效的 API 凭证及方法/路径白名单。", reply({"agent": AGENT}), errors=(400, 403, 404, 500)), (method,))
add(AGENT_PREFIX, "/agents/{agent_id}/runs", operation("智能体工坊", "智能体运行历史", "读取可访问智能体的历史运行摘要。", reply({"runs": array(obj({"run_id": field("string", "运行 ID", "run-example"), "status": field("string", "运行状态", "completed"),
    "duration_ms": field("integer", "耗时毫秒", 100), "tool_count": field("integer", "工具调用次数", 1), "error_type": field("string", "失败类型；成功为空", "")}), "运行摘要")}), EMPTY_QUERY, errors=(403, 404, 500)), ("post",))
add(AGENT_PREFIX, "/agents/{agent_id}/run", operation("智能体工坊", "试运行智能体", "已登录用户可试运行。history 可选提供最近的 user/assistant 对话上下文，不保存对话正文。stream=true 时返回逐事件加密的 SSE：delta 追加 content，replace 替换正文，trace 携带工具执行状态快照，complete 携带最终 answer/trace/files/run_id/duration_ms，error 携带 message。缺省保持 JSON 响应。断连不撤销已开始的工具操作，不自动重试。", reply({**AGENT_RUN["properties"], "trace": array(field("object", "工具执行轨迹", {}), "执行轨迹", [])}), body(obj({"question": field("string", "测试问题", "你好", maxLength=4000), "history": array(obj({"role": field("string", "仅接受 user 或 assistant", "user"), "content": field("string", "历史消息文本", "之前的问题")}), "可选对话历史，最多使用最近 20 条"), "stream": field("boolean", "流式返回回答", False)}, required=("question",))), errors=(400, 403, 404, 500)), ("post",))
CONTRACTS[("post", AGENT_PREFIX + "/agents/{agent_id}/run")]["responses"]["200"]["content"]["text/event-stream"] = {
    "schema": field("string", "逐事件加密的 SSE data，包含 delta、replace、trace、complete 或 error", 'data: {"type":"delta","content":"你好"}\n\ndata: {"type":"complete","success":true,"answer":"你好","trace":[]}\n\n'),
}
WORKSPACE_UPLOAD_BODY = body(obj({"paths": array(field("string", "项目内相对路径", "src/app.py"), "相对路径列表"), "files": array(UPLOAD, "UTF-8 文本文件列表")}, required=("paths", "files")), "multipart/form-data")
WORKSPACE_UPLOAD_BODY["content"]["multipart/form-data"]["schema"]["properties"]["directories"] = field("string", "可选文件夹清单的 JSON 数组，含空目录，最多 1000 项", '["src","empty"]')
add(AGENT_PREFIX, "/agents/{agent_id}/workspace/upload", operation("智能体工坊", "上传工作区项目", "初始化临时项目目录，支持 UTF-8 文本和 Word、Excel、PDF；最多 1000 个文件，单文件 64 MiB、总计 256 MiB；已有副本须使用增量同步，不覆盖。", reply({"file_count": field("integer", "文件数", 20), "total_bytes": field("integer", "总字节数", 1200)}), WORKSPACE_UPLOAD_BODY, errors=(400, 403, 404, 413, 503)), ("post",))
add(AGENT_PREFIX, "/agents/{agent_id}/workspace/files/query", operation("智能体工坊", "读取项目文件列表", "返回工作区文件状态、revision 和 closed 标记；系统 WorkAgent（agent_id=0）仅访问当前登录账号的工作区；可传 revision，无变化时返回 unchanged 且省略文件清单。local_project_bound=true 用于登记本地目录绑定；服务启动时清理已登记的个人 Agent 工作区文件，系统示例与服务器独有工作区保留。仅创建者或管理员可访问。", reply({"closed": field("boolean", "工作区已关闭，服务器文件仍保留；后续同步可继续使用", False), "unchanged": field("boolean", "版本无变化；为 true 时省略 files", False), "revision": field("string", "工作区版本，关闭时原样回传", ""), "files": array(obj({"path": field("string", "项目内路径", "src/app.py"), "status": field("string", "new/modified/kept", "modified"), "is_binary": field("boolean", "是否为生成的二进制文档", False), "media_type": field("string", "文件 MIME 类型", "text/plain"), "size_bytes": field("integer", "文件字节数", 1200), "content_sha256": field("string", "当前版本哈希", ""), "base_sha256": field("string", "本地基准版本哈希", "")}), "项目文件")}), body(obj({"revision": field("string", "可选的已知工作区版本", ""), "local_project_bound": field("boolean", "客户端确认当前 Agent 已绑定本地项目目录", False)})), errors=(400, 403, 404, 503)), ("post",))
add(AGENT_PREFIX, "/agents/{agent_id}/workspace/wait-idle", operation("智能体工坊", "等待工作区任务结束", "停止工作任务后等待共享工作区锁释放，以确认任务已退出；最多等待 5 秒，超时返回 idle=false，不修改文件。", reply({"idle": field("boolean", "工作区是否空闲", True), "revision": field("string", "空闲时的工作区版本，可用于判断本轮是否已保存", "")}), body(obj({"timeout": field("integer", "单次最长等待秒数，服务端限制为 5 秒", 5)})), errors=(400, 403, 404, 503)), ("post",))
WORKSPACE_FILE_BODY = body(obj({"path": field("string", "项目内相对路径", "src/app.py"), "preview": field("boolean", "按文件类型返回有大小上限的预览", False)}, required=("path",)))
CONTRACTS[("post", AGENT_PREFIX + "/agents/{agent_id}/workspace/files/query")]["responses"]["200"]["content"]["application/json"]["schema"]["properties"].update({
    "directories": array(obj({"path": field("string", "文件夹相对路径", "empty"), "base_exists": field("boolean", "本地已确认存在", True)}), "包括空目录的文件夹清单"),
    "deleted_files": array(obj({"path": field("string", "已删除文件路径", "old.txt"), "base_sha256": field("string", "本地删除前必须匹配的哈希", "")}), "尚待本地确认的删除记录"),
    "deleted_directories": strings("尚待本地确认删除的文件夹路径", ["old"]),
})
add(AGENT_PREFIX, "/agents/{agent_id}/workspace/files/read", operation("智能体工坊", "预览项目文件", "文本文件返回内容；PDF 返回 Base64 字节；preview=true 时提取 Word 和 Excel 的只读文字预览且不返回其 Base64 字节；8 MiB 以内的 HTML 返回完整内容用于隔离预览，较大 HTML 返回截取的文本。接口不修改项目文件。", reply({"file": obj({"path": field("string", "项目内路径", "src/app.py"), "status": field("string", "文件状态", "modified"), "content": field("string", "文本文件内容；二进制文档为空", ""), "preview_text": field("string", "Office 文档请求预览时返回的提取文本", ""), "is_binary": field("boolean", "是否为二进制文档", False), "media_type": field("string", "文件 MIME 类型", "application/pdf"), "size_bytes": field("integer", "文件字节数", 1200), "content_base64": field("string", "PDF 或非预览请求返回的 Base64 文件字节", ""), "content_sha256": field("string", "当前版本哈希", ""), "base_sha256": field("string", "本地基准版本哈希", ""), "diff": field("string", "统一差异文本；二进制文档为说明", "")})}), WORKSPACE_FILE_BODY, errors=(400, 403, 404, 503)), ("post",))
add(AGENT_PREFIX, "/agents/{agent_id}/workspace/files/keep", operation("智能体工坊", "确认文件写回", "浏览器完成本地文件写入后，以内容哈希确认服务端基准版本。", reply({"path": field("string", "项目内路径", "src/app.py"), "status": field("string", "文件状态", "kept")}), body(obj({"path": field("string", "项目内相对路径", "src/app.py"), "content_sha256": field("string", "服务端当前内容哈希", "")}, required=("path", "content_sha256"))), errors=(400, 403, 404, 503)), ("post",))
add(AGENT_PREFIX, "/agents/{agent_id}/workspace/sync", operation("智能体工坊", "增量同步临时项目文件", "按 expected 内容哈希校验版本；deleted 删除，ack 确认本地写回，否则以 content_base64 更新正文。单文件最多 64 MiB，项目总计最多 256 MiB。冲突时整批拒绝；任务运行期间拒绝同步。", reply({"revision": field("string", "工作区版本", ""), "files": array(field("object", "文件状态", {}), "文件列表")}), body(obj({"changes": array(obj({"path": field("string", "相对路径", "src/app.py"), "expected": field("string", "预期服务端哈希；新增为空", ""), "deleted": field("boolean", "删除该文件", False), "ack": field("boolean", "确认本地已写回当前版本", False), "content_base64": field("string", "文件原始字节 Base64", "")}, required=("path", "expected")), "增量变更，最多 1000 项")}, required=("changes",))), errors=(400, 403, 404, 503)), ("post",))
workspace_sync = CONTRACTS[("post", AGENT_PREFIX + "/agents/{agent_id}/workspace/sync")]
workspace_sync["description"] += " ack_deleted 确认本地已删除且匹配删除记录的 expected 哈希，与 ack/deleted 互斥。directories 同步空文件夹和目录变化，以 expected 校验目录是否存在、exists 表示同步后的存在状态；删除目录必须已经为空。响应也返回目录和待确认删除清单。"
workspace_sync["requestBody"]["content"]["application/json"]["schema"]["properties"]["changes"]["items"]["properties"]["ack_deleted"] = field("boolean", "确认本地已完成对应删除操作", False)
workspace_sync["requestBody"]["content"]["application/json"]["schema"]["properties"]["changes"]["items"]["properties"]["restore_deleted"] = field("boolean", "仅用于用户明确选择恢复已删除文件的本地版本；expected 必须匹配删除记录哈希，且携带 content_base64", False)
workspace_sync["requestBody"]["content"]["application/json"]["schema"]["properties"]["directories"] = array(obj({"path": field("string", "目录路径", "empty"), "expected": field("boolean", "预期服务端目录存在状态", False), "exists": field("boolean", "同步后的存在状态", True)}, required=("path", "expected", "exists")), "可选目录同步清单，最多 1000 项")
sync_schema = workspace_sync["requestBody"]["content"]["application/json"]["schema"]
sync_schema.pop("required", None)
sync_schema["oneOf"] = [{"required": ["changes"], "not": {"required": ["edit"]}}, {"required": ["edit"], "maxProperties": 1}]
sync_schema["properties"]["upload_directory"] = field("string", "仅新增文件时可指定现有目标目录，目录消失则拒绝整批上传", "docs")
sync_schema["properties"]["edit"] = obj({
    "action": {"type": "string", "enum": ["move_file", "delete_file", "delete_directory", "create_file", "create_directory"]},
    "path": field("string", "源文件或目录路径", "docs/note.txt"),
    "directory": field("string", "移动目标目录，空字符串表示根目录", ""),
    "revision": field("string", "当前工作区版本", ""),
}, required=("action", "path", "revision"))
workspace_sync["description"] += " edit 独立提交，按工作区版本原子新建空文件或目录、移动文件或删除文件和目录树；同名目标拒绝覆盖。"
workspace_sync["responses"]["200"]["content"]["application/json"]["schema"]["properties"].update({key: value for key, value in CONTRACTS[("post", AGENT_PREFIX + "/agents/{agent_id}/workspace/files/query")]["responses"]["200"]["content"]["application/json"]["schema"]["properties"].items() if key in {"directories", "deleted_files", "deleted_directories"}})
add(AGENT_PREFIX, "/agents/{agent_id}/workspace/close", operation("智能体工坊", "关闭工作区", "核对 revision 且所有文件已确认写回后标记工作区关闭；服务器文件保留。版本变化或有未同步文件时拒绝关闭。", reply({"closed": field("boolean", "已关闭", True)}), body(obj({"revision": field("string", "最后一次同步版本", "")}, required=("revision",))), errors=(400, 403, 404, 503)), ("post",))
add(AGENT_PREFIX, "/agents/{agent_id}/workspace/reset", operation("智能体工坊", "清理工作区文件", "核对 revision 且所有文件已确认写回后，删除服务器工作区快照和正文；不会修改创建时绑定的本地项目目录。系统 WorkAgent 工作区不能清理。", reply({"closed": field("boolean", "已清理", True)}), body(obj({"revision": field("string", "最后一次同步版本", "")}, required=("revision",))), errors=(400, 403, 404, 503)), ("post",))
workspace_download = operation("智能体工坊", "下载全部项目文件", "将当前有权访问的工作区文件和空文件夹打包为 ZIP，并保留项目内相对路径。", errors=(403, 404, 503))
workspace_download["responses"]["200"] = response(BINARY, "ZIP 文件附件", "application/zip")
workspace_download["responses"]["200"]["headers"] = {"Content-Disposition": {"description": "ZIP 附件文件名", "schema": {"type": "string"}}}
add(AGENT_PREFIX, "/agents/{agent_id}/workspace/download", workspace_download)
add(AGENT_PREFIX, "/agents/{agent_id}/conversations/query", operation("智能体工坊", "工作对话列表", "列出当前用户在该工作型智能体中的对话，置顶项优先。", reply({"conversations": array(obj({"id": field("string", "对话 ID", ""), "title": field("string", "对话标题", "新对话"), "is_pinned": field("boolean", "是否置顶", False), "updated_at": field("string", "更新时间", "")}), "工作对话")}), EMPTY_QUERY, errors=(400, 403, 404, 503)), ("post",))
add(AGENT_PREFIX, "/agents/{agent_id}/conversations", operation("智能体工坊", "新建工作对话", "为当前用户创建工作型智能体对话。", reply({"conversation": obj({"id": field("string", "对话 ID", ""), "agent_id": field("integer", "智能体 ID", 1), "title": field("string", "对话标题", "新对话")})}), EMPTY_QUERY, errors=(400, 403, 404, 503)), ("post",))
add(AGENT_PREFIX, "/agents/{agent_id}/conversations/{conversation_id}", operation("智能体工坊", "读取工作对话", "读取当前用户有权访问的对话消息；助手回复附带耗时、token 数及可用时的生成速度。", reply({"conversation_id": field("string", "对话 ID", ""), "messages": array(obj({"role": field("string", "消息角色", "assistant"), "content": field("string", "消息内容", ""), "trace": array(field("object", "文件操作摘要", {}), "操作轨迹"), "metrics": obj({"elapsed_seconds": field("number", "执行总耗时", 1.23), "generation_seconds": field("number", "模型调用累计耗时", 1.1), "token_usage": obj({"input_tokens": field("integer", "输入 token 数", 100), "output_tokens": field("integer", "输出 token 数", 40), "total_tokens": field("integer", "总 token 数", 140)})})}), "对话消息")}), EMPTY_QUERY, errors=(403, 404, 503)), ("post",))
add(AGENT_PREFIX, "/agents/{agent_id}/conversations/{conversation_id}/rename", operation("智能体工坊", "重命名工作对话", "仅允许对话本人操作；管理员不能修改他人对话。名称去除两端空白后为 1–160 个字符。", reply({"conversation": field("object", "重命名后的对话", {})}), body(obj({"title": field("string", "新名称", "项目方案", minLength=1, maxLength=160)}, required=("title",))), errors=(400, 403, 404, 503)), ("post",))
add(AGENT_PREFIX, "/agents/{agent_id}/conversations/{conversation_id}/pin", operation("智能体工坊", "置顶工作对话", "仅允许对话本人操作；置顶状态保存在服务端并参与对话列表排序。", reply({"conversation_id": field("string", "对话 ID", ""), "is_pinned": field("boolean", "是否置顶", True)}), body(obj({"is_pinned": field("boolean", "是否置顶", True)}, required=("is_pinned",))), errors=(400, 403, 404, 503)), ("post",))
add(AGENT_PREFIX, "/agents/{agent_id}/conversations/{conversation_id}/delete", operation("智能体工坊", "删除工作对话", "仅允许对话本人操作。在事务中删除该对话及消息，保留所属工作区的项目文件；不存在或非本人对话返回 404。", reply({"conversation_id": field("string", "已删除的对话 ID", "")}), EMPTY_QUERY, errors=(403, 404, 503)), ("post",))
add(
    AGENT_PREFIX,
    "/agents/{agent_id}/conversations/{conversation_id}/messages",
    operation(
        "智能体工坊", "发送工作消息",
        "根据智能体配置使用 Agent 工具调用或纯 Chat JSON 协议，在服务器项目副本中读写文本及生成文档；不执行 Shell。stream=true 时返回 SSE，type=progress 的 stage 包括 preparing/context/model/plan/validating/retry/tool/saving，携带对应 status、模型/上下文数量、call/input_chars/response_chars/elapsed_ms、上游已提供的 Token、path/destination、操作规模和重试 reason。provisional=true 表示仅准备了临时变更，尚未完成保存；保存完成后另发 saving completed。本地 sync 阶段由前端补充。complete 携带最终 message/files，error 携带 message。SSE data 按现有协议逐事件加密。断开连接不会撤销已经开始的任务，不应自动重试。",
        reply({
            "message": obj({
                "role": field("string", "消息角色", "assistant"),
                "content": field("string", "回答", ""),
                "trace": array(field("object", "文件操作摘要", {}), "操作轨迹"),
                "metrics": obj({"elapsed_seconds": field("number", "执行总耗时", 1.23), "generation_seconds": field("number", "模型调用累计耗时", 1.1), "token_usage": obj({"input_tokens": field("integer", "输入 token 数", 100), "output_tokens": field("integer", "输出 token 数", 40), "total_tokens": field("integer", "总 token 数", 140)})}),
            }),
            "files": array(field("object", "项目文件状态", {}), "项目文件"),
        }),
        body(obj({"content": field("string", "用户任务", "修复解析错误", maxLength=8000), "stream": field("boolean", "实时返回临时执行进度；缺省保持 JSON 响应", False)}, required=("content",))),
        errors=(400, 403, 404, 503),
    ),
    ("post",),
)
CONTRACTS[("post", AGENT_PREFIX + "/agents/{agent_id}/conversations/{conversation_id}/messages")]["responses"]["200"]["content"]["text/event-stream"] = {
    "schema": field("string", "逐事件加密的 SSE data，包含 progress、complete 或 error 类型", 'data: {"type":"progress","stage":"model","call":1}\n\ndata: {"type":"complete","success":true,"message":{"content":"完成"},"files":[]}\n\n'),
}

SCHEDULER_PREFIX = "/myai/apijson/manager/scheduler"
SCHEDULE_TYPE = field("string", "执行时间计划类型", "interval", enum=["interval", "daily", "weekly", "monthly", "cron"])
SCHEDULE = obj({"interval_value": field("integer", "固定间隔数值；总间隔 10 秒至 30 天", 10), "interval_unit": field("string", "固定间隔单位", "minute", enum=["second", "minute", "hour", "day"]),
    "time": field("string", "daily/weekly/monthly 时间 HH:MM", "09:00"), "weekday": field("integer", "weekly 星期，1–7", 1), "month_day": field("integer", "monthly 月日，1–31", 1),
    "cron": field("string", "cron 的五字段表达式", "0 9 * * *")}, "仅所选 schedule_type 的对应字段生效。", example={"interval_value": 10, "interval_unit": "minute"})
TASK_CONFIG = obj({"target_db": DATABASE, "sql_text": field("string", "sql 任务 SQL", "SELECT 1"), "mode": field("string", "sql 执行方式", "auto", enum=["auto", "query", "update"], default="auto"), "workflow_id": field("integer", "workflow 任务 ID", 1), "input": field("object", "workflow/Python 输入", {}),
    "url": field("string", "http 任务完整 URL", "https://example.com/api"), "method": field("string", "http 请求方法", "GET"), "headers": field("object", "http 请求头，勿将真实凭据写入文档", {}),
    "body": field(["string", "object"], "http 请求体", ""), "python_code": field("string", "Python 沙箱代码", "output = 1")}, "字段按 task_type 生效。", example={"target_db": "mysql", "sql_text": "SELECT 1"})
TASK_INPUT = obj({"task_name": field("string", "任务名称", "示例任务"), "task_type": field("string", "任务类型", "sql", enum=["sql", "workflow", "http", "python"]),
    "config": TASK_CONFIG, "schedule_type": SCHEDULE_TYPE, "schedule": SCHEDULE, "timeout_seconds": field("integer", "执行超时秒数", 300, default=300),
    "retry_times": field("integer", "失败重试次数", 0, default=0), "retry_interval_seconds": field("integer", "重试间隔秒数", 10, default=10), "enabled": field("boolean", "启用任务", True, default=True)}, required=("task_name", "task_type", "config", "schedule_type", "schedule"))
TASK = obj({"id": field("integer", "任务 ID", 1), **TASK_INPUT["properties"], "next_run_at": field(["string", "null"], "下次执行时间", "2026-10-01 11:00:00"), "last_run_status": field(["string", "null"], "最近运行状态", "success")})
TASK_RUN = obj({"id": field("integer", "运行记录 ID", 1), "task_id": field("integer", "任务 ID", 1), "status": field("string", "运行状态", "success", enum=["running", "success", "failed"]),
    "trigger_type": field("string", "触发来源", "manual"), "message": field("string", "运行结果说明", "执行成功"), "detail": field("string", "详情接口才返回的运行日志与结果文本", "执行成功"), "duration_ms": field(["integer", "null"], "执行耗时毫秒", 100)})
add(SCHEDULER_PREFIX, "/tasks/query", operation("定时调度", "调度任务列表", "返回可见任务与运行概览。", reply({"tasks": array(TASK, "任务列表"), "summary": obj({"today_total": field("integer", "今日执行次数", 1), "today_failed": field("integer", "今日失败次数", 0), "today_running": field("integer", "当前运行数", 0)})}), EMPTY_QUERY, errors=(500, 503)), ("post",))
add(SCHEDULER_PREFIX, "/options", operation("定时调度", "调度工作流选项", "返回可选工作流的 ID、名称和说明。", reply({"workflows": array(obj({k: WORKFLOW["properties"][k] for k in ["id", "name", "description"]}), "可选工作流")}), EMPTY_QUERY), ("post",))
add(SCHEDULER_PREFIX, "/preview", operation("定时调度", "预览执行计划", "校验计划，返回未来 3 次执行时间；不创建任务。", reply({"next_run_times": strings("下一批执行时间", ["2026-10-01 11:00:00"])}), body(obj({"schedule_type": SCHEDULE_TYPE, "schedule": SCHEDULE}, required=("schedule_type", "schedule"))), errors=(400, 500, 503)), ("post",))
for method, path, summary in [("post", "/tasks", "创建调度任务"), ("put", "/tasks/{task_id}", "更新调度任务")]:
    add(SCHEDULER_PREFIX, path, operation("定时调度", summary, "校验任务配置与时间计划。修改仅限管理员或创建者；执行时按后台调度锁和重试配置处理。", reply({"task": TASK}), body(TASK_INPUT), errors=(400, 403, 404, 500, 503)), (method,))
add(SCHEDULER_PREFIX, "/tasks/{task_id}", operation("定时调度", "调度任务详情", "读取可见任务详情。", reply({"task": TASK}), EMPTY_QUERY, errors=(403, 404, 500)), ("post",))
add(SCHEDULER_PREFIX, "/tasks/{task_id}", operation("定时调度", "删除调度任务", "仅管理员或创建者可删除。", errors=(403, 404, 500)), ("delete",))
add(SCHEDULER_PREFIX, "/tasks/{task_id}/enabled", operation("定时调度", "启用或停用调度任务", "按 enabled 更新任务状态；仅管理员或创建者可操作。", reply({"task": TASK}), body(obj({"enabled": field("boolean", "是否启用，省略默认 true", True, default=True)})), errors=(400, 403, 404, 500, 503)), ("post",))
add(SCHEDULER_PREFIX, "/tasks/{task_id}/run", operation("定时调度", "立即执行调度任务", "提交后台运行，返回 202 与运行记录 ID；冲突时返回 409。", reply({"run_id": field("integer", "运行记录 ID", 1)}), status=202, errors=(403, 404, 409, 500, 503)), ("post",))
add(SCHEDULER_PREFIX, "/tasks/{task_id}/runs", operation("定时调度", "调度运行历史", "需要管理员或创建者权限；limit 按 1–100 截断，has_more 表示还有下一页。", reply({"runs": array(obj({k: v for k, v in TASK_RUN["properties"].items() if k != "detail"}), "运行记录"), "has_more": field("boolean", "是否还有下一页", False),
    "pageSize": field("integer", "实际每页条数", 20), "pageNum": field("integer", "从 1 开始的页码", 1), "total": field("integer", "当前任务的运行记录总数", 1)}), body(obj({
    "limit": field("integer", "本页容量，服务端限制为 1–100", 20, default=20),
    "offset": field("integer", "起始偏移量", 0, default=0),
})), errors=(403, 404, 500, 503)), ("post",))
add(SCHEDULER_PREFIX, "/runs/{run_id}", operation("定时调度", "调度运行详情", "读取任务输出和状态，需要相应任务的访问权限。", reply({"run": TASK_RUN}), EMPTY_QUERY, errors=(403, 404, 500)), ("post",))

FILES_PREFIX = "/myai/apijson/manager/files"
CATALOG_FILE = obj({**FILE['properties'],
    "preview_url": field("string", "收藏附件的同源预览地址，普通文件省略", ""),
    "sha256": field(["string", "null"], "内容 SHA-256 摘要，收藏附件为空", None),
})
FILE_LIST = reply({"files": array(CATALOG_FILE, "当前页的文件元数据"), "total": field("integer", "匹配文件数", 1), "total_bytes": field("integer", "匹配逻辑文件字节总数", 1024),
    "physical_files": field("integer", "去重后物理文件数", 1), "physical_bytes": field("integer", "去重后物理存储字节数", 1024), "group_count": field("integer", "分组数量", 1)})
FILE_FILTERS = {
    "q": field("string", "文件名或备注搜索", "", default=""),
    "source": field("string", "来源筛选", "", default=""),
    "group_id": field("string", "分组筛选", "", default=""),
    "collection_name": field("string", "向量集合筛选", "", default=""),
    "file_type": field("string", "文件类型筛选", "", default=""),
    "common_download": field("boolean", "仅常用下载", False, default=False),
    "created_by": field("string", "创建者筛选", "", default=""),
    "limit": field("integer", "本页容量", 50, default=50),
    "offset": field("integer", "起始偏移量", 0, default=0),
}
add(FILES_PREFIX, "/query", operation("文件管理", "文件列表与存储统计", "按文件名/备注/来源/集合/类型/分组过滤并分页。普通用户可查看本人文件、WiChat 成员相关文件和常用下载。个人收藏附件仅对本人和管理员可见，统计使用相同范围。", reply({**FILE_LIST['properties'],
    "pageSize": field("integer", "实际每页条数", 50), "pageNum": field("integer", "从 1 开始的页码", 1)}), body(obj(FILE_FILTERS)), errors=(400, 500)), ("post",))
add(FILES_PREFIX, "/stats", operation("文件管理", "文件存储统计", "返回筛选条件下的文件和逻辑/物理存储统计。个人收藏附件按可见范围计入，独立存放的附件分别计量。", FILE_LIST, body(obj({key: FILE_FILTERS[key] for key in ("source", "group_id", "file_type")})), errors=(400, 500)), ("post",))
add(FILES_PREFIX, "", operation("文件管理", "上传文件", "使用 multipart/form-data 上传，返回 201 和文件元数据。上传上限取存储配置与 256 MiB 中较小者。source 为 upload 或 chat_upload，其他值回退 upload。", reply({"file": FILE}),
    body(obj({"file": UPLOAD, "source": field("string", "上传场景", "upload", enum=["upload", "chat_upload"], default="upload"), "group_id": field("string", "可选分组 ID", ""), "remark": field("string", "备注", "示例文档")}, required=("file",)), "multipart/form-data"), status=201, errors=(400, 415, 500)), ("post",))
add(FILES_PREFIX, "/{file_id}/text", operation("文件管理", "读取对话附件文字", "只解析 chat_upload 附件；普通用户仅可读取自己上传的文件。过期附件返回 410。", reply({"text": field("string", "提取正文", "示例附件内容")}), EMPTY_QUERY, errors=(400, 403, 404, 410, 500)), ("post",))
file_preview = operation("文件管理", "文件内容预览", "按文件类型返回结构化文本、内联 HTML 或原始媒体；普通用户仍受文件所有权和 WiChat 成员权限约束。JSON 预览使用加密响应信封。", errors=(400, 403, 404, 410, 500))
file_preview["responses"]["200"] = {
    "description": "文本和 Office 预览返回 JSON；PDF 和浏览器可显示的媒体返回原始内容。",
    "content": {
        "application/json": {
            "schema": obj({"kind": field("string", "预览类型", "text", enum=["text", "unsupported"]),
                           "text": field("string", "文本内容或不支持说明", "文件内容"),
                           "language": field("string", "语法高亮语言", "plaintext")}),
            "example": {"kind": "text", "text": "文件内容", "language": "plaintext"},
        },
        "text/html": {"schema": {"type": "string", "description": "安全的 Office 文件预览 HTML"},
                      "example": "<!doctype html><html lang=\"zh-CN\"><body>文档预览</body></html>"},
        "application/pdf": {"schema": {"type": "string", "format": "binary"}},
    },
}
CONTRACTS[("get", FILES_PREFIX + "/{file_id}/preview")] = file_preview
add(FILES_PREFIX, "/{file_id}", operation("文件管理", "删除文件", "常规用户仅可删除自己上传的文件；非上传来源通常只限管理员。向量导入文件应通过向量来源删除接口处理。", errors=(400, 403, 404, 500)), ("delete",))
GROUP = obj({"group_id": field("string", "文件分组 ID", "group-example"), "name": field("string", "分组名称", "示例分组"), "created_by": field("string", "创建者", "demo"), "file_count": field("integer", "分组文件数", 0)})
add(FILES_PREFIX, "/groups/query", operation("文件管理", "文件分组列表", "列出可见分组及文件数。", reply({"groups": array(GROUP, "分组列表")}), EMPTY_QUERY, errors=(500,)), ("post",))
add(FILES_PREFIX, "/groups", operation("文件管理", "创建文件分组", "保存分组名称并记录创建者。", reply({"group": GROUP}), body(obj({"name": GROUP["properties"]["name"]}, required=("name",))), status=201), ("post",))
add(FILES_PREFIX, "/groups/{group_id}", operation("文件管理", "删除文件分组", "仅管理员或创建者可删除分组；不存在返回 404。", errors=(400, 403, 404, 500)), ("delete",))
add(FILES_PREFIX, "/{file_id}/group", operation("文件管理", "修改文件分组", "group_id 为空时移出分组；需要文件写权限。", request=body(obj({"group_id": field(["string", "null"], "目标分组 ID，空值取消分组", "group-example")}))), ("put",))
add(FILES_PREFIX, "/{file_id}/remark", operation("文件管理", "修改文件备注", "需要文件写权限；空备注表示清除。", reply({"remark": FILE["properties"]["remark"]}), body(obj({"remark": FILE["properties"]["remark"]}))), ("put",))
add(FILES_PREFIX, "/{file_id}/common-download", operation("文件管理", "设置常用下载", "仅管理员可设置；设为常用下载后普通用户可以查看和下载，但不能删除。", reply({"common_download": field("boolean", "已保存状态", True)}), body(obj({"enabled": field("boolean", "是否常用下载", True)}))), ("put",))
file_download = operation("文件", "下载或预览原文件", "返回文件内容。inline=true 时以 inline 显示，图片可用 variant=thumb/full；微聊附件需成员或管理员权限，过期返回 410。", errors=(400, 403, 404, 410, 500))
file_download["responses"]["200"] = response(BINARY, "文件字节；Content-Type 由文件 MIME 决定", "application/octet-stream")
file_download["responses"]["200"]["headers"] = {"Content-Disposition": {"description": "inline/attachment 与原文件名", "schema": {"type": "string"}, "example": "attachment; filename*=UTF-8''example.pdf"}}
add("/myai/apijson/files", "/{file_id}/download", file_download)

WICHAT_PREFIX = "/myai/apijson/manager/wichat"
CONTACT = obj({**{k: USER["properties"][k] for k in ("username", "full_name", "organization")}, "avatar_mode": field("string", "头像模式", "default"), "avatar_preset": field("string", "预设头像 ID", ""), "avatar_file_id": field(["string", "null"], "头像文件 ID", None)})
CID = field("string", "会话唯一 ID", "conversation-example")
WICHAT_MESSAGE = obj({"id": field("integer", "消息 ID", 1), "sender": field("string", "发送者用户名", "demo"), "body": field("string", "消息正文", "示例消息"),
    "attachment_id": field(["string", "null"], "附件文件 ID", None), "attachment_name": field(["string", "null"], "附件名", None), "attachment_type": field(["string", "null"], "附件 MIME", None),
    "attachment_size": field(["integer", "null"], "附件字节数", None), "attachment_expired": field("integer", "附件过期标记，0/1", 0),
    "forward_meta": field(["object", "string", "null"], "转发原消息信息", None), "reply_meta": field(["object", "string", "null"], "引用消息快照", None),
    "recalled_at": field(["string", "null"], "撤回时间", None), "recallable": field("boolean", "消息状态和时限允许撤回，仍须是本人发送", False),
    "kind": field("string", "消息类型", "normal"), "llm_answer": field(["string", "null"], "保存的模型回答", None), "mine": field("integer", "是否本人发送，0/1", 1), "created_at": field("string", "发送时间", "2026-10-01 10:00:00")})
WICHAT_EVENT = obj({"revision": field("string", "提交顺序游标", "12"), "kind": field("string", "变化类型", "send"),
    "conversation_id": CID, "message_ids": array(field("integer", "受影响消息 ID", 123), "受影响消息", [123])})
add(WICHAT_PREFIX, "/sync", operation("WiChat", "增量同步事件", "只返回当前用户的持久化变化。cursor=-1 获取快照前水位；过期或无效游标返回 reset=true。分页全部应用成功后推进游标，事件不替代历史消息表。",
    reply({"events": array(WICHAT_EVENT, "变化事件", []), "cursor": field("string", "下一次确认游标", "12"), "has_more": field("boolean", "还有下一页事件", False), "reset": field("boolean", "需重新核对快照", False)}),
    body(obj({"cursor": field("integer", "上次确认游标；-1 获取初始水位", -1, default=0)})), errors=(401, 503, 500)), ("post",))
add(WICHAT_PREFIX, "/forward-targets", operation("WiChat", "转发目标列表", "返回当前用户可见的联系人和未解散讨论组。", reply({
    "contacts": array(CONTACT, "可转发给的联系人"),
    "groups": array(obj({"id": CID, "title": field("string", "讨论组名称", "示例讨论组")}), "当前用户所属的未解散讨论组"),
}), EMPTY_QUERY), ("post",))
wichat_events = operation("WiChat", "实时变化通知", "使用同源管理台 Cookie 建立 SSE。事件 ready/changed 唤醒增量同步；unavailable 降级；auth-expired 重新校验当前登录。心跳不续期登录，也不查询聊天消息。", errors=(401, 503, 500))
wichat_events["responses"]["200"] = response(field("string", "SSE 变化信号，不携带聊天内容", 'event: ready\ndata: {}\n\nevent: changed\ndata: {}\n\n'), "实时变化事件流", "text/event-stream")
add(WICHAT_PREFIX, "/events", wichat_events)
DIRECT_TRANSFER_ITEM = obj({
    "id": field("string", "32 位十六进制邀请标识", "a" * 32),
    "name": field("string", "文件名", "example.bin"),
    "size": field("integer", "文件字节数", 1024 ** 3, minimum=0, maximum=8 * 1024 ** 3),
    "sender": field("string", "发送者账号", "demo"),
    "busy": field("boolean", "已有成员正在领取", False),
    "automatic": field("boolean", "私聊在线自动接收", True),
})
add(WICHAT_PREFIX, "/transfer/inbox", operation(
    "WiChat", "直传在线状态与私聊邀请",
    "为已登录用户刷新短期可接收状态并返回该用户的私聊直传邀请。此接口只返回临时元数据。",
    reply({"items": array(obj({**DIRECT_TRANSFER_ITEM["properties"], "conversation": CID}), "私聊直传邀请", [])}),
    body(obj({"available": field("boolean", "当前页面可自动接收", True)})), errors=(401, 503)), ("post",))
add(WICHAT_PREFIX, "/{conversation_id}/transfer", operation(
    "WiChat", "在线直传邀请与信令",
    "仅允许当前两人私聊的成员操作。邀请与信令保存在短期 Redis 状态中。"
    "接口不传文件内容。发送方收到接收回执后用 complete 为会话保存一条文件名和大小记录。",
    reply({"items": array(DIRECT_TRANSFER_ITEM, "list 返回的活动邀请"),
           "item": DIRECT_TRANSFER_ITEM, "message_id": field("integer", "complete 生成的聊天记录 ID", 123),
           "cancelled": field("boolean", "直传已被参与者主动取消", True),
           "peer": field(["string", "null"], "当前接收端的窗口标识"),
           "participant": field("string", "参与者账号"),
           "sdp": field(["string", "null"], "当前窗口可读取的对端 SDP")}),
    body(obj({"action": field("string", "直传操作", "list", enum=["list", "create", "claim", "poll", "offer", "answer", "complete", "reset", "cancel", "release"]),
              "id": field("string", "邀请标识，list 以外的操作必填"),
              "tab": field("string", "本次直传窗口标识，list 以外的操作必填"),
              "name": field("string", "create 使用的文件名"),
              "size": field("integer", "create 使用的文件字节数"),
              "peer": field("string", "offer、answer 或 reset 对应的接收端窗口标识"),
              "sdp": field("string", "offer 或 answer 使用的 SDP", maxLength=12000)},
             required=("action",), example={"action": "list"})), errors=(400, 401, 403, 409, 410, 503)), ("post",))
add(WICHAT_PREFIX, "/{conversation_id}/messages/{message_id}/recall", operation(
    "WiChat", "撤回消息", "私聊和讨论组通用。仅当前成员可撤回本人发送后不足 5 分钟且已完成生成的消息。重复请求返回原撤回时间。",
    reply({"message_id": field("integer", "撤回消息 ID", 123), "recalled_at": field("string", "撤回时间", "2026-11-09T10:00:00")}),
    EMPTY_QUERY, errors=(400, 401, 403, 409, 500)), ("post",))
add(WICHAT_PREFIX, "/{conversation_id}/read", operation("WiChat", "推进已读位置", "消息必须属于该会话且当前用户可见。已读位置只前进；位置不变时不产生新同步事件。", request=body(obj({"message_id": field("integer", "已读到的可见消息 ID", 123, minimum=1)}, required=("message_id",))), errors=(400, 401, 403, 500)), ("post",))
add(WICHAT_PREFIX, "/contacts", operation("WiChat", "微聊联系人", "返回其他已审批用户的联系人和头像资料。", reply({"contacts": array(CONTACT, "联系人列表")}), EMPTY_QUERY), ("post",))
add(WICHAT_PREFIX, "/users/{username}/profile", operation("WiChat", "会话成员用户资料", "当前用户与目标用户须属于指定 conversation_id，才可读取资料。", reply({"user": CONTACT}), body(obj({"conversation_id": CID}, required=("conversation_id",))), errors=(403, 404, 500)), ("post",))
add(WICHAT_PREFIX, "/search", operation("WiChat", "搜索用户与消息", "q 最长取前 100 字；返回可见用户/消息/附件匹配，消息最多 30 条。指定 conversation_id 时限制该会话。", reply({"users": array(CONTACT, "匹配用户", []), "messages": array(WICHAT_MESSAGE, "可见匹配消息", [])}), body(obj({
    "q": field("string", "用户或消息搜索词", "", default=""),
    "conversation_id": field("string", "可选的会话范围", "", default=""),
}))), ("post",))
add(WICHAT_PREFIX, "/conversations", operation("WiChat", "微聊会话列表", "返回当前用户的会话、未读计数和最近消息信息。", reply({"conversations": array(obj({"id": CID, "kind": field("string", "单聊或讨论组", "direct"), "title": field("string", "显示名称", "示例用户"),
    "unread": field("integer", "未读消息数", 0), "is_pinned": field("integer", "是否置顶，0/1", 0), "is_abao": field("boolean", "是否为 A宝私人助手会话", False), "last_message_at": field(["string", "null"], "最近消息时间", None)}), "会话列表"), "unread": field("integer", "总未读数", 0), "sync_cursor": field(["string", "null"], "快照前同步水位；禁用事件时为 null", "12")}), EMPTY_QUERY), ("post",))
add(WICHAT_PREFIX, "/{conversation_id}/pin", operation("WiChat", "会话置顶设置", "设置当前用户自己的置顶状态。", reply({"pinned": field("boolean", "已保存置顶状态", True)}), body(obj({"pinned": field("boolean", "是否置顶", True)}))), ("post",))
add(WICHAT_PREFIX, "/order", operation("WiChat", "保存会话排序", "按 ids 保存当前用户会话排序；unpin_id 可同时取消指定会话置顶。", request=body(obj({"ids": strings("排序后的会话 ID", ["conversation-example"]), "unpin_id": field("string", "可选取消置顶 ID", "") }))), ("post",))
add(WICHAT_PREFIX, "/{conversation_id}/hide", operation("WiChat", "隐藏会话", "仅隐藏当前用户的会话列表项，不删除其他成员的消息。"), ("post",))
add(WICHAT_PREFIX, "/direct", operation("WiChat", "打开单聊", "取得或新建当前用户与目标用户的单聊，返回 conversation_id。", reply({"conversation_id": CID}), body(obj({"username": field("string", "目标用户名", "other_demo")}, required=("username",)))), ("post",))
add(WICHAT_PREFIX, "/groups", operation("WiChat", "创建讨论组", "以当前用户为创建者，邀请 members 中的用户。title 省略为讨论组，最多 120 字。", reply({"conversation_id": CID}), body(obj({"title": field("string", "讨论组名称", "示例讨论组", maxLength=120), "members": strings("邀请成员用户名", ["other_demo"])}))), ("post",))
add(WICHAT_PREFIX, "/{conversation_id}/members", operation("WiChat", "添加讨论组成员", "须属于讨论组；用户名列表最多 100 项，兼容单个 username 字段。", request=body(obj({"usernames": strings("加入的用户名列表", ["other_demo"]), "username": field("string", "单用户名兼容写法", "other_demo")}, example={"usernames": ["other_demo"]})), errors=(400, 403, 404, 500)), ("post",))
add(WICHAT_PREFIX, "/{conversation_id}/members/{username}", operation("WiChat", "移除成员、退出或解散讨论组", "创建者可移除成员；普通成员只能退出本人；创建者移除本人时解散讨论组并返回 disbanded。", reply({"disbanded": field("boolean", "仅解散路径返回", True)}), errors=(403, 404, 500)), ("delete",))
add(WICHAT_PREFIX, "/{conversation_id}", operation("WiChat", "修改讨论组名称", "仅创建者可修改未解散讨论组；名称非空且最多 120 字。", request=body(obj({"title": field("string", "新名称", "示例讨论组", maxLength=120)}, required=("title",))), errors=(400, 403, 404, 500)), ("put",))
add(WICHAT_PREFIX, "/{conversation_id}/remark", operation("WiChat", "修改个人讨论组备注", "修改当前成员自己的备注，不改变群名；备注最多 120 字，允许为空。", reply({"remark": field("string", "个人备注", "示例备注")}), body(obj({"remark": field("string", "个人备注", "示例备注", maxLength=120)})), errors=(400, 403, 404, 500)), ("put",))
add(WICHAT_PREFIX, "/{conversation_id}/members/query", operation("WiChat", "讨论组成员与详情", "成员按创建者优先返回；只有当前成员可读取。", reply({"members": array(CONTACT, "讨论组成员"), "title": field("string", "群名", "示例讨论组"), "remark": field("string", "当前用户备注", ""),
    "created_by": field("string", "创建者", "demo"), "is_dissolved": field("boolean", "是否已解散", False)}), EMPTY_QUERY, errors=(403, 404, 500)), ("post",))
add(WICHAT_PREFIX, "/{conversation_id}/messages/query", operation("WiChat", "读取微聊消息", "按 before 向前分页，after 按 ID 升序补消息，ids 核对最多 100 条指定消息；limit 默认 30，截断为 1–100。默认推进已读，mark_read=false 时只读取。", reply({"messages": array(WICHAT_MESSAGE, "消息列表"), "has_more": field("boolean", "可能还有下一页消息", False)}), body(obj({
    "before": field("integer", "从此 ID 之前向前分页", 0, default=0),
    "limit": field("integer", "本页容量，服务端截断为 1–100", 30, default=30),
    "after": field("integer", "读取此 ID 之后的可见消息，0 不启用", 0, default=0),
    "ids": field(["string", "array"], "逗号分隔消息 ID 或 ID 列表，最多 100 项", "123,124", default=""),
    "mark_read": field("boolean", "读取后是否推进已读位置", True, default=True),
}))), ("post",))
add(WICHAT_PREFIX, "/{conversation_id}/messages", operation("WiChat", "发送微聊消息", "body 与 attachment_id 至少提供一个。client_id 用于幂等，重复提交按会话/发送者/客户端 ID 约束。reply_to_id 必须为当前用户可见消息。", reply({"message_id": field("integer", "已保存消息 ID", 1)}),
    body(obj({"body": field("string", "消息正文，最多 10000 字", "示例消息", maxLength=10000), "attachment_id": field("string", "已上传且有权限的附件 ID", ""), "client_id": field("string", "幂等客户端消息 ID；省略时服务端生成", "client-message-example"),
              "reply_to_id": field("integer", "被引用消息 ID", 1), "kind": field("string", "消息类型", "normal", enum=["normal", "llm"]), "llm_answer": field("string", "要保存的模型回答", "")}, example={"body": "示例消息", "client_id": "client-message-example", "kind": "normal"})), errors=(400, 403, 404, 409, 500)), ("post",))
wichat_llm = operation("WiChat", "微聊模型助手", "对当前会话请求模型回答，返回 SSE 的 delta/usage/error/done；此接口生成回答，不直接发送微聊消息。", request=body(obj({"prompt": field("string", "向模型提问", "请概括参考内容"), "context": field("string", "可选参考内容", "示例内容")}, required=("prompt",))))
wichat_llm["responses"]["200"] = response(field("string", "SSE data 是 JSON", 'event: delta\ndata: {"content":"示例回答"}\n\nevent: done\ndata: {}\n\n'), "模型回答事件流", "text/event-stream")
add(WICHAT_PREFIX, "/{conversation_id}/llm", wichat_llm, ("post",))
wichat_abao = operation("WiChat", "A宝私人助手问答", "仅用于当前用户与 A宝的单聊。message_id 必须是当前用户已发送且可见的消息；支持从本条消息附件提取文字并作为本轮资料。服务端按智能对话当前 RAG 配置检索已启用知识库集合，结合管理员画像、用户确认记忆及最近聊天记录生成回答；检索资料只作事实参考。返回 SSE 的 delta/usage/error/done。", request=body(obj({"message_id": field("integer", "当前用户已保存的问题消息 ID", 123, minimum=1), "context_start_message_id": field("integer", "可选，本轮上下文包含的最早消息 ID，不能晚于问题消息 ID", 120, minimum=1)}, required=("message_id",))), errors=(400, 401, 403, 404, 409, 500))
wichat_abao["responses"]["200"] = response(field("string", "SSE data 是 JSON。done 中的 knowledge_lookup_failed 表示本轮知识检索失败，follow_up 表示跟进指令回复。", 'event: delta\ndata: {"content":"可以先核对数据范围。"}\n\nevent: done\ndata: {"answer_message_id":456,"token_usage":null,"knowledge_lookup_failed":false}\n\n'), "A宝回答事件流", "text/event-stream")
add(WICHAT_PREFIX, "/{conversation_id}/abao", wichat_abao, ("post",))
ABAO_KNOWLEDGE_TASK = field("string", "导入任务 ID", "task-example")
ABAO_KNOWLEDGE_STATUS = field("string", "queued / processing / completed / failed", "queued")
add(WICHAT_PREFIX, "/abao/knowledge/upload", operation(
    "WiChat", "投喂 A宝知识", "服务端根据登录名选择私有集合，后台解析并写入向量库。",
    reply({"task_id": ABAO_KNOWLEDGE_TASK, "status": ABAO_KNOWLEDGE_STATUS, "file": FILE}),
    body(obj({"file": UPLOAD}, required=("file",)), "multipart/form-data"),
    status=202, errors=(400, 401, 409, 500)), ("post",))
add(WICHAT_PREFIX, "/abao/knowledge/status", operation(
    "WiChat", "查询 A宝知识消化进度", "仅可查询当前登录用户的任务，状态以 status 为准。",
    reply({"status": ABAO_KNOWLEDGE_STATUS, "error": field(["string", "null"], "任务失败提示", None)}),
    body(obj({"task_id": ABAO_KNOWLEDGE_TASK}, required=("task_id",))), errors=(404, 500)), ("post",))
ABAO_KNOWLEDGE_FILE = field("string", "本人投喂文件的 ID", "0123456789abcdef0123456789abcdef")
add(WICHAT_PREFIX, "/abao/knowledge/list", operation(
    "WiChat", "列出A宝个人投喂资料", "仅列当前账号的投喂文件及导入状态，每页20条。", reply({
        "files": array(obj({"file_id": ABAO_KNOWLEDGE_FILE, "original_name": field("string", "文件名", "说明.txt"),
                             "status": field("string", "queued / processing / completed / failed / unknown", "completed")}), "个人投喂资料"),
        "total": field("integer", "文件总数", 1),
    }), body(obj({"offset": field("integer", "分页起点", 0, minimum=0)})), errors=(400, 401, 500)), ("post",))
add(WICHAT_PREFIX, "/abao/knowledge/update", operation(
    "WiChat", "重试或撤回A宝个人投喂资料", "仅可操作本人资料。重试复用源文件并新建任务；撤回删除文件及索引。导入中的资料暂不可操作。",
    reply(), body(obj({"file_id": ABAO_KNOWLEDGE_FILE, "action": field("string", "操作类型", "withdraw", enum=["retry", "withdraw"])},
                      required=("file_id", "action"))), errors=(400, 401, 404, 409, 500)), ("post",))
CONTRACTS[("post", WICHAT_PREFIX + "/abao/knowledge/update")]["responses"]["202"] = response(
    reply({"task_id": ABAO_KNOWLEDGE_TASK, "status": ABAO_KNOWLEDGE_STATUS, "file": FILE}), "重试任务已入队")
ABAO_MEMORY_PREFIX = WICHAT_PREFIX + "/abao/memory"
ABAO_MEMORY = obj({"id": field("string", "记忆 ID", "memory-example"), "category": field("string", "记忆类别", "work"),
    "content": field("string", "用户确认的记忆内容", "用户每周五整理项目周报"), "source_type": field("string", "来源类型", "manual"),
    "source_id": field("string", "来源对象 ID", ""), "status": field("string", "状态", "active"),
    "version": field("integer", "并发更新版本", 1), "file_id": field(["string", "null"], "引用的个人 WiChat 文件 ID", None),
    "file_name": field("string", "资料名称", "")})
add(ABAO_MEMORY_PREFIX, "/list", operation("A宝记忆", "读取个人记忆和候选", "只读取当前登录用户本人数据；包含待确认候选、跟进及来源设置。", reply({
    "items": array(ABAO_MEMORY, "记忆列表"), "candidates": array(ABAO_MEMORY, "待确认记忆候选"),
    "follow_ups": array(obj({"id": field("string", "跟进 ID", "follow-up-example"), "topic": field("string", "跟进事项", "核对报表导入问题"), "kind": field("string", "resolution/help_offer", "resolution"), "status": field("string", "draft 表示待确认时间", "scheduled"), "remind_at": field(["string", "null"], "北京时间，草稿返回建议时间", None)}), "跟进事项"),
    "notifications": array(obj({"id": field("string", "投递失败通知编号", "event-example"), "event_type": field("string", "失败类型", "workflow_failed"), "attempts": field("integer", "已重试次数", 8), "title": field("string", "通知标题", "工作流失败"), "reason": field("string", "脱敏的处理说明", "请打开工作流查看运行详情。")}), "投递失败的 A宝通知"),
    "preferences": obj({"sources": field("object", "各来源授权开关", {}), "reminders_enabled": field("boolean", "普通主动跟进和帮助邀约总开关", True), "task_alerts_enabled": field("boolean", "工作流与调度失败通知开关", True),
        "quiet_start": field("string", "静默开始时间", "22:00"), "quiet_end": field("string", "静默结束时间", "08:00"),
        "proactive_daily_limit": field("integer", "每天主动跟进条数上限", 2), "topic_gap_days": field("integer", "同主题最小间隔天数", 3),
        "max_follow_ups": field("integer", "无回应最多跟进次数", 2)})}), body(obj({"query": field("string", "可选的记忆搜索词", "周报"), "category": field("string", "可选类别筛选", "work")}))), ("post",))
add(ABAO_MEMORY_PREFIX, "/candidate", operation("A宝记忆", "创建待确认记忆", "创建者由当前登录会话确定。拒绝后保留最小来源抑制标记，正文清除。", reply({"candidate": ABAO_MEMORY}), body(obj({"content": field("string", "候选记忆", "每周五整理项目周报"), "category": field("string", "类别", "work")})), status=201), ("post",))
for path, summary, request_body in (
    ("/candidate/accept", "确认记忆候选", {"id": field("string", "候选 ID", "candidate-example"), "content": field("string", "可选的修改后内容", "")}),
    ("/candidate/reject", "拒绝记忆候选", {"id": field("string", "候选 ID", "candidate-example")}),
    ("/update", "更新记忆", {"id": field("string", "记忆 ID", "memory-example"), "version": field("integer", "当前版本，防止覆盖并发更新", 1), "content": field("string", "新记忆内容", "周五整理项目周报")}),
    ("/delete", "删除个人记忆", {"id": field("string", "记忆 ID", "memory-example")}),
    ("/status", "暂停或恢复记忆", {"id": field("string", "记忆 ID", "memory-example"), "status": field("string", "active/inactive", "inactive")}),
    ("/bulk-delete", "批量清理记忆", {"category": field("string", "可选类别；为空清理全部", "work")}),
    ("/preferences", "更新来源和提醒设置", {"sources": field("object", "按来源控制采集", {}), "reminders_enabled": field("boolean", "是否允许普通主动跟进和帮助邀约", True), "task_alerts_enabled": field("boolean", "是否接收工作流与调度失败通知", True), "quiet_start": field("string", "静默开始时间", "22:00"), "quiet_end": field("string", "静默结束时间", "08:00"), "proactive_daily_limit": field("integer", "每天主动跟进条数，1–10", 2), "topic_gap_days": field("integer", "同主题最小间隔天数，1–30", 3), "max_follow_ups": field("integer", "无回应最多跟进次数，1–5", 2)}),
    ("/export", "导出个人记忆", {}),
):
    add(ABAO_MEMORY_PREFIX, path, operation("A宝记忆", summary, "仅可操作当前登录用户自己的记忆；删除内容后不再参与召回。", reply({"success": field("boolean", "操作结果", True)}), body(obj(request_body))), ("post",))
add(ABAO_MEMORY_PREFIX, "/backfill/preview", operation("A宝记忆", "预览历史记忆候选", "读取当前用户有权访问的 A宝、智能对话或知识库历史；最多预览 100 条，仅展示候选，不写入记忆。WiChat 讨论需在可见的一对一会话逐条选择。", reply({"source_type": field("string", "历史来源", "chat"), "items": array(obj({"source_id": field("string", "历史来源记录 ID", "1"), "content": field("string", "待确认候选正文", "智能对话历史问题：如何整理周报"), "source_excerpt": field("string", "来源说明", "会话：周报"), "created_at": field(["string", "null"], "记录时间", None)}), "历史候选预览")}), body(obj({"source_type": field("string", "abao/chat/knowledge", "chat"), "limit": field("integer", "预览条数，最多 100", 100)})), errors=(400, 401, 500)), ("post",))
add(ABAO_MEMORY_PREFIX, "/backfill/import", operation("A宝记忆", "导入勾选的历史候选", "仅从服务端重新读取已预览的当前用户历史记录；导入后仍需用户逐条确认。一次最多 100 条，来源授权会在导入时重新检查。", reply({"created_count": field("integer", "新增待确认候选数", 1), "suppressed_count": field("integer", "已存在、已拒绝或不可重复导入的记录数", 0)}), body(obj({"source_type": field("string", "历史来源", "chat"), "source_ids": array(field("string", "已勾选的历史记录 ID", "1"), "勾选的历史来源 ID", ["1"])})), errors=(400, 401, 500)), ("post",))
add(ABAO_MEMORY_PREFIX, "/notifications/retry", operation("A宝记忆", "重新投递失败的 A宝通知", "仅可重新排队当前用户自己的死信通知；消费者仍使用稳定客户端 ID 去重。", reply({"success": field("boolean", "是否重新排队", True)}), body(obj({"id": field("string", "投递失败通知 ID", "event-example")})), errors=(401, 404, 500)), ("post",))
add(ABAO_MEMORY_PREFIX, "/from-wichat", operation("A宝记忆", "从 WiChat 保存讨论或资料候选", "只允许当前用户有权访问的一对一私聊；附件须是当前可见消息中的文件，最多 20 MiB。所有内容先进入待确认候选，第三方发言明确标注为讨论背景。", reply({"candidate": ABAO_MEMORY}), body(obj({"conversation_id": CID, "message_id": field("integer", "可见消息 ID", 1)})), errors=(400, 401, 403, 404, 409, 500)), ("post",))
add(WICHAT_PREFIX, "/abao/follow-up/update", operation("A宝记忆", "更新主动跟进状态", "只能更新当前登录用户自己的事项。待确认的事项须带北京时间后才会安排提醒。", reply(), body(obj({"id": field("string", "跟进 ID", "follow-up-example"), "status": field("string", "resolved/paused/dismissed/scheduled", "resolved"), "remind_at": field("string", "北京时间 YYYY-MM-DDTHH:MM", "2026-11-18T15:00")})), errors=(400, 401, 404)), ("post",))
add(WICHAT_PREFIX, "/upload", operation("WiChat", "上传微聊附件", "须为可发送消息的会话成员。单文件最多 50 MiB；返回文件元数据，再使用 file_id 发送附件消息。", reply({"file": FILE}), body(obj({"file": UPLOAD, "conversation_id": CID}, required=("file", "conversation_id")), "multipart/form-data")), ("post",))
for path, summary in [("/favorites", "收藏消息"), ("/hide", "隐藏本人消息视图")]:
    add(WICHAT_PREFIX, path, operation("WiChat", summary, "仅操作当前用户可见的消息；隐藏不会删除其他成员的消息。", request=body(obj({"message_ids": array(field("integer", "消息 ID", 1), "消息 ID 列表")}))), ("post",))
add(WICHAT_PREFIX, "/favorites/query", operation("WiChat", "收藏消息列表", "返回当前用户收藏且仍可见的消息。", reply({"messages": array(WICHAT_MESSAGE, "收藏消息")}), EMPTY_QUERY), ("post",))
add(WICHAT_PREFIX, "/favorites", operation("WiChat", "取消收藏消息", "从当前用户的收藏列表中移除指定消息；不删除原消息。", reply(),
    body(obj({"message_ids": array(field("integer", "消息 ID", 1), "消息 ID 列表", [123])})), errors=(400, 500)), ("delete",))
add(WICHAT_PREFIX, "/forward", operation("WiChat", "转发微聊消息", "最多 30 个目标会话和 100 条消息；必须拥有源消息访问权与目标会话发送权。", reply({"forwarded": field("integer", "转发消息数", 1)}),
    body(obj({"conversation_ids": strings("目标会话 ID", ["conversation-example"]), "message_ids": array(field("integer", "消息 ID", 1), "源消息 ID 列表")}, required=("conversation_ids", "message_ids")))), ("post",))
for path, summary, desc in [("/avatar", "设置本人头像", "更改当前登录用户头像。"), ("/users/{username}/avatar", "管理员设置用户头像", "仅管理员可更改指定用户头像。")]:
    add(WICHAT_PREFIX, path, operation("WiChat", summary, desc + "custom 上传有效 PNG/JPEG/WebP，最多 2 MiB，边长不超过 4096；preset 使用注册的预设 ID；default 恢复默认。", reply({"avatar_mode": field("string", "已保存模式", "default"), "avatar_preset": field("string", "预设 ID", ""), "avatar_file_id": field(["string", "null"], "上传头像 ID", None)}),
        body(obj({"mode": field("string", "头像模式", "default", enum=["default", "preset", "custom"], default="default"), "preset": field("string", "预设 ID；省略时随机", ""), "file": UPLOAD}), "multipart/form-data"), errors=(400, 403, 404, 500)), ("post",))

add(WORKFLOW_PREFIX, "/{workflow_id}/runs/{run_id}/cancel", operation("工作流", "请求停止调试运行",
    "工作流有编辑权的用户或本次运行发起人可请求取消；返回当前运行状态，执行中任务在安全边界停止。",
    reply({"run": RUN}), EMPTY_QUERY, errors=(400, 401, 403, 404, 500)), ("post",))
add(AGENT_PREFIX, "/agents/{agent_id}/pin", operation("智能体工坊", "设置智能体置顶",
    "设置当前用户对可访问智能体的置顶状态。",
    reply({"agent": AGENT}), body(obj({"is_pinned": field("boolean", "是否置顶", True)}, required=("is_pinned",))),
    errors=(400, 401, 403, 404, 500)), ("post",))
chat_agent = operation("智能体工坊", "运行聊天智能体", "登录后按当前账号权限运行聊天智能体。可传上下文及附件；stream=true 返回 SSE，缺省返回 JSON。",
    reply({**AGENT_RUN["properties"], "runtime_engine": field("string", "实际运行引擎", "chat", enum=["agent", "chat"]),
           "trace": array(field("object", "工具调用轨迹", {}), "工具轨迹", [])}),
    body(obj({"question": field("string", "本轮问题", "如何办理用电申请", maxLength=4000),
              "runtime_engine": field("string", "可选运行引擎，缺省为纯 Chat", "chat", enum=["agent", "chat"]),
              "history": array(obj({"role": field("string", "历史消息角色", "user"), "content": field("string", "历史内容", "之前的问题")}), "历史消息", []),
              "attachments": array(field("object", "当前用户可读的附件引用", {"file_id": "file-example"}), "附件引用", []),
              "tools": strings("本轮可用工具标识", ["knowledge_search"]), "collections": strings("账号可访问的检索集合", ["handbook"]),
              "stream": field("boolean", "是否流式输出", False)}, required=("question",))), errors=(400, 401, 403, 500))
chat_agent["responses"]["200"]["content"].update(response(field("string", "SSE 事件流",
    'data: {"type":"complete","success":true,"answer":"办理说明"}\n\n'), media_type="text/event-stream")["content"])
add(AGENT_PREFIX, "/chat-agent/run", chat_agent, ("post",))

GROUP_ABAO = obj({"enabled": field("boolean", "是否启用讨论组自动 A宝", True)}, required=("enabled",))
add(WICHAT_PREFIX, "/{conversation_id}/abao-settings", operation("WiChat", "查询或更新讨论组 A宝设置",
    "会话成员可以读取；群主或管理员可以修改尚未解散的群。省略 settings 时只读。",
    obj({"settings": GROUP_ABAO, "can_manage": field("boolean", "当前用户能否修改", True)}),
    body(obj({"settings": GROUP_ABAO})), errors=(400, 401, 403, 500)), ("post",))
add(ABAO_MEMORY_PREFIX, "/add", operation("A宝记忆", "手动添加个人记忆", "以当前登录用户身份手动保存记忆。",
    reply({"item": ABAO_MEMORY}), body(obj({"content": field("string", "记忆正文", "周报在周五完成"),
    "category": field("string", "记忆分类，缺省为 work", "work")}, required=("content",))), status=201,
    errors=(400, 401, 500)), ("post",))

SCENARIO_PREFIX = AGENT_PREFIX + "/agents/{agent_id}/scenario"
SCENARIO_ID = field("string", "32 位十六进制标识", "1" * 32, pattern="^[0-9a-f]{32}$")
SCENARIO_PAGE = field("integer", "从 1 开始的页码", 1, minimum=1)
SCENARIO_SIZE = field("integer", "每页条数", 20, minimum=1, maximum=100)
SCENARIO_FEATURE = obj({
    "name": field("string", "历史表列名", "最高温"),
    "unit": field("string", "指标单位", "℃"),
    "type": field("string", "数值或 0/1", "number", enum=["number", "binary"]),
}, required=("name",))
SCENARIO_SCHEMA = obj({
    "scope": field("string", "业务口径", "园区次日电量"),
    "target_column": field("string", "实际值列", "实际电量"),
    "target_unit": field("string", "目标单位", "kWh"),
    "order_mode": field("string", "时间顺序", "target_time", enum=["target_time", "file_order"]),
    "time_column": field("string", "目标时间列", "用电日期"),
    "timezone": field("string", "业务时区", "Asia/Shanghai"),
    "frequency": field("string", "样本时间粒度", "day", enum=["15min", "hour", "day", "month"]),
    "lead_steps": field("integer", "提前期数", 1, minimum=1),
    "label_delay_steps": field("integer", "实绩额外延迟期数", 0, minimum=0),
    "features": array(SCENARIO_FEATURE, "有序输入指标"),
}, required=("target_column", "target_unit", "order_mode", "timezone", "frequency", "lead_steps", "features"))
SCENARIO_DATASET = {
    "dataset_id": SCENARIO_ID, "filename": field("string", "原文件名", "历史电量.csv"),
    "sheet_name": field("string", "首个工作表名", ""),
    "row_count": field("integer", "数据行数", 1826),
    "sha256": field("string", "文件内容摘要", "0" * 64),
}
SCENARIO_DATASET_DETAIL = {
    **SCENARIO_DATASET, "headers": strings("列名", ["最高温", "实际电量"]),
    "columns": array(obj({"name": field("string", "列名", "最高温"),
                          "numeric": field("boolean", "是否为数值列", True)}), "列概况"),
    "preview": array(array(field(["string", "null"], "示例单元格", "30"), "一行预览"), "最多五行"),
}
SCENARIO_VERSION = {
    "model_id": SCENARIO_ID, "dataset_id": {**SCENARIO_ID, "type": ["string", "null"], "description": "内网训练的数据集 ID，外网导入时为 null"},
    "source": field("string", "内网训练或外网导入", "local", enum=["local", "external"]),
    "version_no": field("integer", "场景内版本号", 1),
    "status": field("string", "任务状态", "succeeded", enum=["queued", "running", "succeeded", "failed"]),
    "active": field("boolean", "是否生效", True),
    "error": field(["string", "null"], "训练失败原因"),
}
SCENARIO_VERSION_DETAIL = {**SCENARIO_VERSION, "schema": SCENARIO_SCHEMA,
                           "report": field(["object", "null"], "内网回测报告，或外网文件名、算法及外网提供的回测指标")}
SCENARIO_PREDICTION = {
    "prediction_id": SCENARIO_ID, "model_id": SCENARIO_ID,
    "version_no": field("integer", "实际使用的模型版本", 1),
    "target": field("string", "目标名称", "实际电量"), "unit": field("string", "目标单位", "kWh"),
    "value": field("number", "预测值", 51800),
    "actual": field(["number", "null"], "实测值"),
    "actual_revision": field("integer", "实测修订号", 0),
    "error": field(["number", "null"], "预测值减实测值"),
    "absolute_error": field(["number", "null"], "绝对误差"),
    "target_time": field(["string", "null"], "目标时段"),
    "warnings": strings("指标范围提示", []),
}
SCENARIO_PREDICT_INPUT = {
    "request_id": SCENARIO_ID,
    "expected_model_id": SCENARIO_ID,
    "target_time": field("string", "可选目标时段", "2026-11-23"),
    "features": field("object", "以指标名称为键的完整数值对象", {"最高温": 30}, additionalProperties={"type": "number"}),
}
PUBLISHED_SCENARIO_INPUT = obj(SCENARIO_PREDICT_INPUT, required=("features",), example={"features": {"最高温": 30}})
PUBLISHED_AGENT_BODY = body({"anyOf": [AGENT_QUESTION, PUBLISHED_SCENARIO_INPUT]}, required=True)
PUBLISHED_AGENT_MEDIA = PUBLISHED_AGENT_BODY["content"]["application/json"]
PUBLISHED_AGENT_MEDIA.pop("example")
PUBLISHED_AGENT_MEDIA["examples"] = {
    "dialogue": {"summary": "对话型", "value": AGENT_QUESTION["example"]},
    "scenario": {"summary": "场景型", "value": PUBLISHED_SCENARIO_INPUT["example"]},
}
add("/myai/apijson/agents", "/{agent_id}/run", operation(
    "智能体", "执行已发布智能体",
    "对话型提交 question，同步返回回答、运行 ID 和耗时。场景型提交 features，按生效版本预测并保存记录。"
    "场景型要求已发布。可选 request_id 用于请求去重，expected_model_id 用于防止切版后按旧字段预测。",
    {"oneOf": [
        {**AGENT_RUN, "required": ["run_id", "answer", "duration_ms"]},
        {**reply({key: SCENARIO_PREDICTION[key] for key in (
            "prediction_id", "model_id", "version_no", "target", "unit", "value", "target_time", "warnings",
        )}), "required": ["prediction_id", "model_id", "version_no", "target", "unit", "value"]},
    ], "example": AGENT_RUN["example"]}, PUBLISHED_AGENT_BODY, errors=(400, 401, 403, 404, 409, 500, 503)), ("post",))

for path, summary, request, output, status in (
    ("/state/query", "读取场景状态", body(obj({"dataset_page": SCENARIO_PAGE, "version_page": SCENARIO_PAGE, "page_size": SCENARIO_SIZE})),
     reply({"active_model": {**obj(SCENARIO_VERSION_DETAIL), "type": ["object", "null"]},
            "latest_model": {**obj(SCENARIO_VERSION_DETAIL), "type": ["object", "null"]},
            "training_status": field(["string", "null"], "当前内网训练状态", "queued", enum=["queued", "running", None]),
            "datasets": array(obj(SCENARIO_DATASET), "数据集分页"), "dataset_total": field("integer", "数据集总数", 1),
            "versions": array(obj(SCENARIO_VERSION), "模型分页"), "version_total": field("integer", "模型总数", 1)}), 200),
    ("/datasets", "上传历史训练表", body(obj({"file": UPLOAD}, required=("file",)), "multipart/form-data"),
     reply(SCENARIO_DATASET_DETAIL), 201),
    ("/datasets/{dataset_id}/query", "读取历史训练表预览", EMPTY_QUERY, reply(SCENARIO_DATASET_DETAIL), 200),
    ("/models/train", "请求后台训练", body(obj({"request_id": SCENARIO_ID, "dataset_id": SCENARIO_ID,
        "schema": SCENARIO_SCHEMA, "include_feedback": field("boolean", "纳入同契约的实测样本", False)},
        required=("request_id", "dataset_id", "schema"))), reply(SCENARIO_VERSION), 202),
    ("/models/import", "导入外网训练结果", body(obj({
        "file": {**UPLOAD, "description": "最多 1 MiB 的 UTF-8 JSON，包含 schema、artifact 和可选 backtest，格式见场景模式的训练提示词。"},
    }, required=("file",)), "multipart/form-data"), reply(SCENARIO_VERSION_DETAIL), 201),
    ("/models/{model_id}/query", "读取训练状态及回测", EMPTY_QUERY, reply(SCENARIO_VERSION_DETAIL), 200),
    ("/models/{model_id}/activate", "启用模型版本", body(obj({"expected_active_model_id": {
        **SCENARIO_ID, "type": ["string", "null"], "example": None}}, required=("expected_active_model_id",))), reply(SCENARIO_VERSION_DETAIL), 200),
    ("/predict", "按生效模型预测", body(obj(SCENARIO_PREDICT_INPUT, required=("request_id", "features"))),
     reply(SCENARIO_PREDICTION), 200),
    ("/predictions/query", "读取场景预测历史", body(obj({"page": SCENARIO_PAGE, "page_size": SCENARIO_SIZE, "model_id": SCENARIO_ID})),
     reply({"predictions": array(obj(SCENARIO_PREDICTION), "预测记录"), "total": field("integer", "记录总数", 1),
            "page": SCENARIO_PAGE, "page_size": SCENARIO_SIZE}), 200),
    ("/predictions/{prediction_id}/actual", "回填或更正实测", body(obj({
        "actual": field("number", "实测值", 52000), "expected_revision": field("integer", "当前实测修订号", 0)},
        required=("actual", "expected_revision"))), reply(SCENARIO_PREDICTION), 200),
):
    add(SCENARIO_PREFIX, path, operation("智能体工坊", summary,
        "仅场景创建者或管理员可以操作。预测记录始终绑定实际使用的模型版本。",
        output, request, status=status, errors=(400, 401, 403, 404, 409, 413, 415, 503)), ("post",))
