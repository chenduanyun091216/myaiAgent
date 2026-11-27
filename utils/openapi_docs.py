"""Install Swagger contracts without changing legacy API parsing or responses.

Typed FastAPI routes are documented natively. Only existing Request-based
handlers use the supplemental contracts below; no frontend interface list exists.
"""

from copy import deepcopy
import re

from utils.openapi_public import CONTRACTS as PUBLIC_CONTRACTS
from utils.openapi_manager import CONTRACTS as MANAGER_CONTRACTS
from utils.openapi_workspaces import CONTRACTS as WORKSPACE_CONTRACTS
from utils.openapi_collaboration import CONTRACTS as COLLABORATION_CONTRACTS
from utils.openapi_personal_favorites import CONTRACTS as PERSONAL_FAVORITES_CONTRACTS
from utils.openapi_schema import ERROR, response
from utils.response_encryption import json_envelope, should_encrypt_path
from utils.request_decryption import should_decrypt_request


CONTRACTS = {**PUBLIC_CONTRACTS, **MANAGER_CONTRACTS, **WORKSPACE_CONTRACTS, **PERSONAL_FAVORITES_CONTRACTS, **COLLABORATION_CONTRACTS}
PAGE_PATHS = {
    "/myai/manager", "/myai/chat", "/myai/chat/{name_code}",
    "/myai/manager/files/{file_id}/preview",
}
PUBLIC_OPERATIONS = {("get", "/myai/apijson/check"), ("post", "/myai/apijson/manager/login"),
                     ("post", "/myai/apijson/manager/register")}
HTTP_METHODS = {"get", "post", "put", "patch", "delete", "head", "options", "trace"}
PARAMETER_DETAILS = {
    "role_id": ("要操作的角色 ID", 3),
    "item_id": ("知识条目 ID", "knowledge-example"),
    "announcement_id": ("公告 ID", "announcement-example"),
    "message_id": ("微聊消息 ID", 123),
    "confirm_common_download": ("明确确认删除常用下载文件", False),
    "strategy_id": ("数据策略 ID", 1), "workflow_id": ("工作流 ID", 1), "agent_id": ("智能体 ID", 1), "task_id": ("调度任务 ID", 1),
    "run_id": ("运行记录 ID，由执行接口返回", "run-example"), "file_id": ("文件唯一 ID", "0123456789abcdef0123456789abcdef"),
    "filename": ("生成文件名称，禁止包含路径", "example.pdf"), "username": ("目标用户的登录名", "demo"),
    "identifier": ("提示词模板标识", "example-template"), "group_id": ("文件分组 ID；空值表示未分组", "group-example"),
    "conversation_id": ("微聊会话 ID", "conversation-example"), "limit": ("每页条数；实际上下限见接口说明", 20),
    "offset": ("分页起始偏移量", 0), "q": ("搜索关键词；空值不过滤", "示例"), "source": ("文件来源，例如 upload/chat_upload/vector_import/microchat", ""),
    "collection_name": ("向量集合名称；空值不过滤", ""), "file_type": ("文件类型分类；空值不过滤", ""),
    "created_by": ("按上传者用户名筛选；结果仍受当前用户可见范围限制", ""),
    "inline": ("以 inline 方式在浏览器中打开附件", False), "common_download": ("只显示常用下载文件", False), "preview": ("以 inline 方式预览文件", False),
    "variant": ("图片预览尺寸 full/thumb", "full"), "before": ("读取比此消息 ID 更早的消息；0 表示最新一页", 0),
}


def _document_encrypted_responses(operation, method):
    for status, result in operation.get("responses", {}).items():
        content = result.get("content", {})
        if "text/event-stream" in content:
            media = content["text/event-stream"]
            example = media.get("example", media.get("schema", {}).get("example"))
            if isinstance(example, str):
                media["x-business-response-example"] = example
                blocks = re.split(r"\r?\n\r?\n", example)
                encrypted_blocks = []
                for block in blocks:
                    lines = block.splitlines()
                    output = []
                    data_added = False
                    for line in lines:
                        if line.partition(":")[0] == "data":
                            if not data_added:
                                output.append("data: <AES-ECB/PKCS7 Base64>")
                                data_added = True
                        else:
                            output.append(line)
                    encrypted_blocks.append("\n".join(output))
                media["example"] = "\n\n".join(encrypted_blocks)
            result.setdefault("headers", {})["X-Data-Encrypted"] = {
                "schema": {"type": "string", "enum": ["AES"]},
                "description": "逐事件加密 data，保留 SSE 分帧。",
            }
        for media_type, media in content.items():
            if media_type != "application/json" and not media_type.endswith("+json"):
                continue
            original = deepcopy(media.get("schema", {}))
            example = deepcopy(media.get("example", original.get("example", {})))
            envelope = json_envelope(example, int(status) if status.isdigit() else 400, method.upper())
            envelope["data"] = "<AES-ECB/PKCS7 Base64>"
            media["schema"] = {
                "type": "object",
                "required": ["success", "code", "message", "data"],
                "properties": {
                    "success": {"type": "boolean", "description": "业务是否成功"},
                    "code": {"type": "integer", "description": "成功为 0，失败为 -1"},
                    "message": {"type": "string", "description": "成功时为成功，失败时为原因"},
                    "data": {"type": "string", "description": "业务数据 JSON 使用当前调用方对应 AES 密钥加密后的 Base64 字符串"},
                    "pageSize": {"type": "integer", "description": "仅分页列表返回"},
                    "pageNum": {"type": "integer", "description": "仅分页列表返回，从 1 开始"},
                    "total": {"type": "integer", "description": "仅分页列表返回，总条数"},
                },
            }
            media["example"] = envelope
            media["x-business-response-schema"] = original
            media["x-business-response-example"] = example
            result.setdefault("headers", {})["X-Data-Encrypted"] = {
                "schema": {"type": "string", "enum": ["AES"]},
                "description": "仅 data 加密；状态和分页字段为明文。",
            }


def install_openapi_details(app):
    """Use one OpenAPI source for standalone /docs and the Manager menu."""
    original_openapi = app.openapi

    def custom_openapi():
        if app.openapi_schema:
            return app.openapi_schema
        schema = original_openapi()
        schema["info"]["description"] = (
            "项目业务与管理 API。展开接口查看说明、参数、请求/响应模型和示例，使用 Try it out 试调。\n\n"
            "**鉴权**：登录管理台后，同源请求自动携带 HttpOnly 会话 Cookie，接口继续校验角色和资源权限。SQL2API 发布接口使用单独签发的应用 Bearer 凭据，嵌入应用使用限时票据。\n\n"
            "**请求**：`/myai/apijson` 下适用的 JSON 请求体按 AES-ECB/PKCS7 加密，线上 body 是原始 JSON 序列化文本的 Base64 密文本身，并携带 `X-Request-Encrypted: AES`。Manager 页面使用当前登录会话派生的密钥并设置 `X-Manager-Crypto: session-v1`；SQL2API 与嵌入应用按各自协议派生密钥。登录和注册使用 RSA 公钥加密的凭据对象。未加密、缺少标记或密文无效时在进入业务路由前拒绝。GET 数据读取已改为 POST；原查询参数迁入 JSON 请求体，路径冲突时使用 `/query`。Swagger Try it out 以明文编辑和展示，实际请求自动加密，响应解密后显示。保留健康检查、静态资源、页面、Swagger、SSE、Markdown、文件预览/下载和工作流执行接口的既有 GET 语义；保留 GET 的查询参数、路径、Cookie 和其他请求头不加密。\n\n"
            "**响应**：HTTP 状态与业务状态需同时检查；`/myai/apijson` 下 JSON 响应采用 success/code/message/data，code 成功为 0、失败为 -1；仅 data 加密为 Base64，Manager 页面使用当前会话派生密钥，外部应用使用对应协议派生密钥，并携带 X-Data-Encrypted: AES。分页列表另有 pageSize/pageNum/total。SSE 保留分帧并逐事件加密 data；文件和页面保持各自 Content-Type。"
        )
        from config import config
        schemes = schema.setdefault("components", {}).setdefault("securitySchemes", {})
        schemes.setdefault("ManagerSession", {"type": "apiKey", "in": "cookie", "name": config.MANAGER_COOKIE_NAME,
            "description": "通过管理台登录取得 HttpOnly Cookie；浏览器会自动发送，Swagger Authorize 不能手动设置 Cookie。"})
        for path in PAGE_PATHS:
            schema.get("paths", {}).pop(path, None)
        for path, path_item in schema.get("paths", {}).items():
            for method, operation in path_item.items():
                if method not in HTTP_METHODS:
                    continue
                detail = CONTRACTS.get((method, path))
                if detail:
                    detail = deepcopy(detail)
                    # Remove FastAPI's implicit empty 200 response when the handler
                    # actually returns 201/202, SSE or a file.
                    operation["responses"] = {key: value for key, value in operation.get("responses", {}).items()
                                              if not key.startswith("2")}
                    operation["responses"].update(detail.pop("responses"))
                    declared_parameters = detail.pop("parameters", [])
                    parameters = operation.setdefault("parameters", [])
                    for declared in declared_parameters:
                        previous = next((item for item in parameters if (item["name"], item["in"]) == (declared["name"], declared["in"])), None)
                        if previous is not None:
                            previous.update(declared)
                        else:
                            parameters.append(declared)
                    operation.update(detail)
                for item in operation.get("parameters", []):
                    description, example = PARAMETER_DETAILS.get(item["name"], ("", None))
                    if not item.get("description") and description:
                        item["description"] = description
                    if "example" not in item and example is not None:
                        item["example"] = 1 if item.get("schema", {}).get("type") == "integer" and isinstance(example, str) else example
                if (method, path) in PUBLIC_OPERATIONS:
                    operation.setdefault("security", [])
                else:
                    security = [{"ManagerSession": []}]
                    operation.setdefault("security", security)
                    unauthorized = deepcopy(ERROR)
                    unauthorized["example"] = {"error": "无效或缺失的鉴权 cookie", "error_code": "COOKIE_AUTH_REQUIRED", "status_code": 401}
                    operation.setdefault("responses", {}).setdefault("401", response(unauthorized, "未登录或 API 凭证无效"))
                request_body = operation.get("requestBody", {})
                json_content = [media for media_type, media in request_body.get("content", {}).items()
                                if media_type == "application/json" or media_type.endswith("+json")]
                if json_content and should_decrypt_request(path, method):
                    for status, message in (("400", "JSON 请求体未加密、缺少加密标记或密文无效"), ("415", "加密请求必须使用 JSON Content-Type")):
                        error = deepcopy(ERROR)
                        error["example"] = {"success": False, "error": message}
                        operation["responses"].setdefault(status, response(error, message))
                    wire_format = {
                        "type": "string",
                        "description": "原始 JSON 按 AES-ECB/PKCS7 加密后的 Base64 密文本身；Manager 页面使用会话派生密钥并附加 X-Manager-Crypto: session-v1，外部应用使用对应协议派生密钥。请求头设置 X-Request-Encrypted: AES",
                    }
                    request_body["x-encrypted-wire-format"] = wire_format
                    request_body["x-request-encryption-required"] = True
                    request_body["description"] = (request_body.get("description", "").rstrip()
                                                    + ' Swagger Try it out 编辑明文业务 JSON，实际请求自动加密。所有调用方必须将原始 JSON 序列化后按 AES-ECB/PKCS7 加密，直接把 Base64 密文作为请求体发送，并设置 X-Request-Encrypted: AES；未加密请求会被拒绝。')
                    for media in json_content:
                        media["x-encrypted-wire-format"] = deepcopy(wire_format)
                if should_encrypt_path(path):
                    _document_encrypted_responses(operation, method)
                # New typed routes keep their native descriptions, examples,
                # request/response models, media types and security declarations.
        app.openapi_schema = schema
        return schema

    app.openapi = custom_openapi
