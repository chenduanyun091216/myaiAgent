"""OpenAPI contracts for knowledge, quick access and A宝 inbox."""

from utils.openapi_schema import array, body, field, obj, operation, parameter, reply, response, strings, UPLOAD, BINARY

CONTRACTS = {}


def post(path, tag, title, description, inputs=None, outputs=None, *, required=(), errors=(400, 401, 403, 500), status=200, request=None, parameters=()):
    CONTRACTS["post", "/myai/apijson/manager/" + path] = operation(
        tag, title, description, reply(outputs), request or body(obj(inputs or {}, required=required)),
        status=status, errors=errors, parameters=parameters,
    )


KNOWLEDGE = "知识库"
ENTRY = obj({
    "id": field("string", "知识条目 ID", "knowledge-example"),
    "title": field("string", "条目标题", "用电申请指南"),
    "preview": field("string", "条目内容摘要", "提交身份证明"),
    "status": field("string", "索引处理状态", "queued"),
    "category": field("string", "知识分类标识", "other"),
})
ITEM = {"item": ENTRY}
ITEMS = {"items": array(ENTRY, "知识条目列表")}
TOTAL = field("integer", "匹配条数", 1)
MORE = field("boolean", "是否还有下一页", False)
OFFSET = field("integer", "分页偏移量", 0, minimum=0)
CATEGORY = ENTRY["properties"]["category"]
DOCUMENT = {"title": ENTRY["properties"]["title"],
            "content": field("string", "条目正文", "提交身份证明"), "category": CATEGORY}
DUPLICATES = field("boolean", "确认忽略内容或附件重复提示", False)
ENTRY_ID = "knowledge/{item_id}"
ENTRY_ERRORS = (400, 403, 500)
post("knowledge/home", KNOWLEDGE, "读取知识库首页", "返回知识分类、统计、热门条目、贡献排行和当前用户的搜索历史。", outputs={
    "categories": array(obj({"key": CATEGORY, "label": field("string", "分类名称", "其他"),
                             "collection_name": field("string", "检索集合名", "jxai_kb_other")}), "分类列表"),
    "statistics": field("object", "知识库统计", {}),
    "hot": ITEMS["items"], "leaders": array(field("object", "贡献者", {}), "贡献排行"),
    "questions": strings("热门问题", ["如何申请用电？"]),
    "history": strings("当前用户的搜索历史", ["用电申请"]),
})
post("knowledge/list", KNOWLEDGE, "列出知识条目", "按范围列出知识条目；contributor 使用 author 指定贡献者。", {
    "scope": field("string", "条目范围，缺省为 mine", "mine"),
    "author": field("string", "贡献者用户名", "demo"), "offset": OFFSET,
    "limit": field("integer", "单页条数，缺省为 30", 30),
}, {**ITEMS, "total": TOTAL})
post("knowledge/search", KNOWLEDGE, "搜索知识库", "按关键词和分类检索。提供 offset 时返回 has_more；继续翻页不会重复记录搜索。", {
    "q": field("string", "搜索关键词", "用电申请"),
    "category": field("string", "知识分类，all 表示全部", "all"), "offset": OFFSET,
}, {**ITEMS, "has_more": MORE})
post("knowledge/history/clear", KNOWLEDGE, "清除知识搜索历史", "清除当前登录用户的知识搜索历史。")
post("knowledge/text", KNOWLEDGE, "发布文本知识", "发布文本条目；检测到重复内容时返回 duplicate_warning，确认后可重试。",
     {**DOCUMENT, "allow_duplicates": DUPLICATES}, ITEM, required=("title", "content"), status=201, errors=(400, 403, 500))
post("knowledge/file", KNOWLEDGE, "发布含附件的知识", "最多 10 个附件，总大小 100 MiB；可启用图片文字识别。检测到重复内容或附件时返回 duplicate_warning。",
     outputs=ITEM, status=201, errors=(400, 403, 500), request=body(obj({
         **DOCUMENT, "files": array(UPLOAD, "上传的附件", []),
         "ocr_images": field("boolean", "是否识别图片文字", False), "allow_duplicates": DUPLICATES,
     }, required=("title",)), "multipart/form-data"))
DUPLICATE_RESPONSE = obj({"success": field("boolean", "重复提示未发布条目", False),
                          "duplicate_warning": field("boolean", "是否检测到重复", True),
                          "duplicates": field("object", "重复内容或附件的详情", {"content": [], "files": []})})
for path in ("text", "file"):
    CONTRACTS["post", "/myai/apijson/manager/knowledge/" + path]["responses"]["200"] = response(
        DUPLICATE_RESPONSE, "检测到重复，需二次确认")
post("knowledge/wichat", KNOWLEDGE, "将微聊消息发布到知识库", "发布当前用户可访问的微聊消息；检测到重复时返回 duplicate_warning。仅发布一条时同时返回 item。", {
    "conversation_id": field("string", "来源会话 ID", "conversation-example"),
    "message_ids": array(field("integer", "消息 ID", 123), "要发布的消息；至少提供 message_ids 或 message_id"),
    "message_id": field("integer", "兼容的单条消息 ID", 123),
    "allow_duplicates": DUPLICATES,
}, {**ITEMS, "item": {**ENTRY, "type": ["object", "null"]}}, required=("conversation_id",), errors=(400, 403, 500))
wichat_result = CONTRACTS["post", "/myai/apijson/manager/knowledge/wichat"]["responses"]["200"]["content"]["application/json"]
wichat_result["schema"] = {"oneOf": [wichat_result["schema"], DUPLICATE_RESPONSE], "example": wichat_result["example"]}
post(ENTRY_ID + "/detail", KNOWLEDGE, "读取知识详情", "返回条目详情和当前用户的互动状态。", outputs={"item": obj({**ENTRY["properties"], "content": DOCUMENT["content"]})}, errors=ENTRY_ERRORS)
post(ENTRY_ID + "/like", KNOWLEDGE, "切换知识点赞", "切换当前用户对指定条目的点赞状态。", outputs={"liked": field("boolean", "操作后是否点赞", True)}, errors=ENTRY_ERRORS)
post(ENTRY_ID + "/edit", KNOWLEDGE, "修改知识条目", "仅条目作者可修改标题、正文与分类。", DOCUMENT, ITEM, errors=ENTRY_ERRORS)
post(ENTRY_ID + "/delete", KNOWLEDGE, "删除知识条目", "仅条目作者可移除条目。", errors=ENTRY_ERRORS)
knowledge_file = operation(KNOWLEDGE, "下载或预览知识附件", "需登录。缺省下载原始文件；inline=true 时返回适合浏览器的预览。", parameters=[
    parameter("file_id", field("string", "要读取的附件 ID；省略则读取默认附件", "file-example")),
    parameter("inline", field("boolean", "是否在浏览器预览", False)),
], errors=ENTRY_ERRORS)
knowledge_file["responses"]["200"] = response(BINARY, "原始文件或预览内容", "application/octet-stream")
CONTRACTS["get", "/myai/apijson/manager/" + ENTRY_ID + "/file"] = knowledge_file

QUICK = obj({"view": field("string", "目标页面标识", "chat"),
             "tab": field(["string", "null"], "可选子页标识", None)}, required=("view",))
QUICK_OUT = {"items": array(obj({
    **QUICK["properties"], "id": field("string", "收藏标识", "chat:"), "title": field("string", "页面名称", "chat"),
}), "已保存的有序快捷收藏")}
post("quick-access/query", "管理台", "读取快捷收藏", "读取当前登录账号的快捷收藏。", outputs=QUICK_OUT, errors=(401, 500))
post("quick-access", "管理台", "保存快捷收藏", "按传入顺序保存当前账号的收藏，最多六项，不得重复。页面及子页须在快捷收藏白名单内；部分页面仅管理员可收藏。",
     {"items": array(QUICK, "要保存的收藏项")}, QUICK_OUT, required=("items",), errors=(401, 500))
CONTRACTS["post", "/myai/apijson/manager/quick-access"]["responses"]["422"] = response(
    obj({"success": field("boolean", "保存失败", False), "error": field("string", "验证失败原因", "快捷收藏不能重复")}), "收藏校验失败")

INBOX = "A宝收件箱"
EXPECTED = {"expected_user": field("string", "可选；须与当前会话用户名一致", "demo")}
NEXT = field(["integer", "null"], "下一页偏移量，没有下一页时为 null", None)
ANNOUNCEMENT = {"id": field("string", "公告 ID", "announcement-example"),
                "title": field("string", "公告标题", "系统维护")}
READ_BOUNDARY = {"conversation_id": field("string", "会话 ID", "conversation-example"),
                 "through_message_id": field("integer", "已读边界消息 ID", 123, minimum=1),
                 "category": field("string", "消息类别，可省略", "chat", enum=["chat", "alert"])}
INBOX_OUT = {
    "announcements": array(obj(ANNOUNCEMENT), "公告列表"), "messages": array(obj(READ_BOUNDARY), "有未读聊天的会话"),
    "scheduler_alerts": array(obj(READ_BOUNDARY), "有未读提醒的会话"),
    "announcement_unread": field("integer", "未读公告总数", 1),
    "message_unread": field("integer", "未读消息总数", 1), "next_offset": NEXT,
}
post("abao-inbox/query", INBOX, "查询收件箱", "返回当前用户的未读公告、聊天和调度提醒。", {
    **EXPECTED, "offset": OFFSET, "limit": field("integer", "单页数量，范围 1 至 50", 20, minimum=1, maximum=50),
}, INBOX_OUT)
post("abao-inbox/read", INBOX, "标记收件箱项目已读", "可批量确认最多 50 条公告及 50 个会话边界；返回逐项结果和新的未读统计。", {
    **EXPECTED, "announcement_ids": array(field("string", "公告 ID", "announcement-example"), "要标记的公告"),
    "conversations": array(obj(READ_BOUNDARY, required=("conversation_id", "through_message_id")), "会话已读边界"),
}, {**INBOX_OUT, "announcement_results": array(reply({"id": field("string", "公告 ID", "announcement-example")}), "公告确认结果"),
    "message_results": array(reply(READ_BOUNDARY), "会话确认结果")})
post("abao-inbox/announcements/history", INBOX, "读取人工公告历史", "需公告管理权限，返回人工公告及可选角色，每页 20 条。",
     {**EXPECTED, "offset": OFFSET}, {"announcements": array(obj({**ANNOUNCEMENT,
         "can_resume": field("boolean", "公告已停止且尚未到期时为 true", True)}), "公告列表"), "roles": array(obj({
         "id": field("integer", "角色 ID", 3), "name": field("string", "角色名称", "普通用户")}), "可选角色"), "next_offset": NEXT})
post("abao-inbox/announcements/publish", INBOX, "发布人工公告", "需公告管理权限。按角色发布公告，缺省展示 30 天。", {
    **EXPECTED, "title": field("string", "公告标题", "系统维护"),
    "rich_body": field("string", "富文本公告正文", "<p>周末维护</p>"),
    "role_ids": array(field("integer", "角色 ID", 3), "公告接收角色"),
    "duration_days": field("integer", "展示天数", 30),
}, {"id": field("string", "新公告 ID", "announcement-example")}, required=("title", "rich_body", "role_ids"))
post("abao-inbox/announcements/{announcement_id}/{action}", INBOX, "停止展示、开启展示或删除公告",
     "需公告管理权限，仅可操作人工公告。开启展示保留原失效时间、接收角色及已读记录，已过展示期时返回 400。",
     EXPECTED, errors=(400, 401, 403, 404, 500),
     parameters=[parameter("action", field("string", "操作", "stop", enum=["stop", "resume", "delete"]), "path", True)])
