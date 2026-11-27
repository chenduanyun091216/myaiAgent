"""Documentation-only schema helpers for legacy Request-based routes."""


def field(kind, description, example=None, **options):
    return {"type": kind, "description": description, "example": example, **options}


def obj(properties, description="", required=(), example=None):
    schema = {"type": "object", "properties": properties, "description": description}
    if required:
        schema["required"] = list(required)
    schema["example"] = example if example is not None else {
        key: value["example"] for key, value in properties.items() if "example" in value
    }
    return schema


def array(items, description, example=None):
    return field("array", description, [items.get("example")] if example is None else example, items=items)


def strings(description, example):
    return array(field("string", "数组元素", example[0] if example else ""), description, example)


def reply(properties=None):
    return obj({"success": field("boolean", "操作是否成功", True), **(properties or {})})


def response(schema, description="请求成功", media_type="application/json"):
    media = {"schema": schema}
    if "example" in schema:
        media["example"] = schema["example"]
    return {"description": description, "content": {media_type: media}}


def body(schema, media_type="application/json", required=None):
    return {"required": bool(schema.get("required")) if required is None else required,
            "content": {media_type: {"schema": schema, "example": schema.get("example", {})}}}


def parameter(name, schema, location="query", required=False):
    return {"name": name, "in": location, "required": required,
            "description": schema.get("description", ""), "schema": schema,
            "example": schema.get("example")}


ERROR = obj({
    "success": field("boolean", "业务失败响应可能包含此字段", False),
    "error": field("string", "错误原因", "请求参数无效"),
    "error_code": field("string", "部分错误附带的机器可读错误码", "INVALID_REQUEST"),
    "status_code": field("integer", "部分错误附带的 HTTP 状态码", 400),
}, "错误字段随错误来源而变化；以各状态码示例为准。", example={"success": False, "error": "请求参数无效"})
ERROR_DESCRIPTIONS = {400: "参数、JSON 或业务校验失败", 401: "未登录或 API 凭证无效", 403: "权限不足或资源未发布",
                      404: "资源不存在", 405: "请求方法与发布配置不一致", 409: "资源冲突或需要二次确认",
                      410: "附件已过期", 413: "上传文件超过大小限制", 415: "不支持的 Content-Type", 429: "请求过于频繁",
                      500: "服务执行失败", 503: "依赖服务不可用"}


def operation(tag, summary, description, output=None, request=None, status=200, parameters=(), errors=(400, 403, 500)):
    responses = {str(status): response(output or reply())}
    responses.update({str(code): response({**ERROR, "example": {"success": False, "error": ERROR_DESCRIPTIONS[code]}}, ERROR_DESCRIPTIONS[code]) for code in errors})
    value = {"tags": [tag], "summary": summary, "description": description, "responses": responses}
    if request is not None:
        value["requestBody"] = request
    if parameters:
        value["parameters"] = list(parameters)
    return value


FILE = obj({
    "file_id": field("string", "文件唯一标识", "0123456789abcdef0123456789abcdef"),
    "filename": field("string", "显示文件名", "example.pdf"),
    "original_name": field("string", "原始文件名", "example.pdf"),
    "media_type": field("string", "MIME 类型", "application/pdf"),
    "size_bytes": field("integer", "文件大小，字节", 1024),
    "sha256": field("string", "内容 SHA-256 摘要", "0" * 64),
    "download_url": field("string", "同源下载地址", "/myai/apijson/files/0123456789abcdef0123456789abcdef/download"),
    "file_type": field("string", "文件类型分类", "pdf"),
    "file_type_label": field("string", "文件类型中文名称", "PDF"),
    "created_by": field("string", "创建者", "demo"),
    "source": field("string", "来源分类，例如 upload/chat_upload/vector_import/microchat", "upload"),
    "collection_name": field(["string", "null"], "关联的向量集合；普通上传可为空", None),
    "remark": field("string", "文件备注", "示例文档"),
    "common_download": field("boolean", "是否标记为常用下载", False),
    "created_at": field("string", "创建时间", "2026-10-01 10:00:00"),
}, "文件元数据；上传与列表会返回不同的附加元数据。")
SUCCESS_MESSAGE = reply({"message": field("string", "操作结果说明", "操作成功")})
BINARY = {"type": "string", "format": "binary", "description": "原始文件字节；文件名由 Content-Disposition 指定。"}
UPLOAD = {"type": "string", "format": "binary", "description": "选择要上传的文件"}
