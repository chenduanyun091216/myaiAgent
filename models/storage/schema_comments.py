"""Chinese comments for application-owned MySQL tables and columns."""

import logging
import re

from sqlalchemy import String, inspect

logger = logging.getLogger(__name__)

_TABLE_COMMENTS = {
    "myai_model_connection": "模型连接配置及加密凭据",
    "myai_data_source": "业务数据源配置及加密凭据",
    "myai_abao_announcement": "A宝站内发布公告",
    "myai_abao_announcement_audience": "A宝公告接收角色",
    "myai_abao_announcement_read": "A宝站内公告已读回执",
    "myai_agent_studio_scenario_dataset": "场景型智能体训练数据集",
    "myai_agent_studio_scenario_model": "场景型智能体训练任务与模型版本",
    "myai_agent_studio_scenario_prediction": "场景型智能体预测与实绩",
    "myai_agent_studio_scenario_model_feedback": "场景型智能体训练实绩快照",
    "myai_agent_studio": "智能体工坊中的智能体配置",
    "myai_agent_studio_conversation": "智能体工坊会话",
    "myai_agent_studio_custom_tool": "智能体工坊个人自定义工具",
    "myai_agent_studio_message": "智能体工坊会话消息",
    "myai_agent_studio_run": "智能体工坊运行记录",
    "myai_agent_studio_workspace_file": "智能体项目工作区文件",
    "myai_ai_sql_build_task": "数据库工坊 AI SQL 索引构建任务",
    "myai_chat_message": "智能对话消息记录",
    "myai_chat_session": "智能对话会话及上下文",
    "myai_chat_user_session": "用户与智能对话会话关联",
    "myai_chat_embed_session": "嵌入式智能对话会话",
    "myai_chat_embed_message": "嵌入式智能对话消息",
    "myai_collection_owner": "向量知识集合所有权",
    "myai_common_sql_audit": "通用工具 SQL 执行审计记录",
    "myai_data_distribution_strategy": "数据分发策略及运行状态",
    "myai_data_integration_strategy": "数据集成策略及运行状态",
    "myai_file": "文件存储元数据",
    "myai_file_group": "文件分组",
    "myai_file_group_member": "文件与分组关联",
    "myai_knowledge_attachment": "知识条目附件关联",
    "myai_knowledge_item": "知识库条目",
    "myai_knowledge_like": "知识条目点赞记录",
    "myai_knowledge_payload": "知识库集合持久化载荷",
    "myai_knowledge_query": "知识库搜索词汇总统计",
    "myai_knowledge_search_daily": "知识库每日搜索统计",
    "myai_knowledge_search_history": "用户知识库搜索历史",
    "myai_llm_usage_daily": "大模型每日用量汇总",
    "myai_llm_usage_event": "大模型调用用量记录",
    "myai_manager_quick_access": "管理台用户快捷访问配置",
    "myai_manager_role": "管理台角色及菜单配置",
    "myai_personal_favorite": "用户个人收藏",
    "myai_prompt_templates": "大模型提示词模板",
    "myai_runtime_config": "应用运行配置",
    "myai_scheduler_run": "定时任务运行记录",
    "myai_scheduler_task": "定时任务配置及运行状态",
    "myai_strategy_run": "数据分发与数据集成策略运行记录",
    "myai_strategy_job": "策略任务执行租约",
    "myai_user": "管理台用户账户",
    "myai_abao_game_run": "A宝贪吃蛇对局与成绩",
    "myai_abao_group_settings": "A宝讨论组自动发言设置",
    "myai_abao_group_answer": "A宝讨论组自动补答记录",
    "myai_abao_group_daily": "A宝讨论组每日投递记录",
    "myai_user_extend": "管理员维护的员工扩展资料",
    "myai_user_abao_notification": "A 宝每日登录问候与功能推荐记录",
    "myai_user_abao_profile": "用户专属 A 宝画像与表达偏好",
    "myai_user_abao_memory_digest": "用户专属 A 宝每日主题摘要",
    "myai_user_abao_memory": "用户专属 A 宝长期记忆",
    "myai_user_abao_preference": "A 宝用户来源授权及提醒设置",
    "myai_user_abao_candidate": "等待用户确认的 A 宝记忆候选",
    "myai_user_abao_follow_up": "A 宝主动跟进事项",
    "myai_user_abao_outbox": "A 宝可靠通知发件箱",
    "myai_user_activity": "管理台用户活动统计",
    "myai_vector_collection_version": "向量知识集合版本",
    "myai_rag_knowledge_publication": "知识向量生效版本",
    "myai_rag_knowledge_cleanup": "知识向量清理队列",
    "myai_rag_knowledge_parent": "知识版本父块",
    "myai_rag_vector_source": "向量文件索引状态",
    "myai_vector_documents": "向量检索文档",
    "myai_vector_import_task": "向量文档导入任务",
    "myai_wichat_attachment": "内网聊天附件关联",
    "myai_wichat_conversation": "内网聊天会话",
    "myai_wichat_favorite": "内网聊天消息收藏",
    "myai_wichat_former_user": "内网聊天已注销账号的历史身份",
    "myai_wichat_hidden": "内网聊天消息隐藏记录",
    "myai_wichat_member": "内网聊天会话成员",
    "myai_wichat_message_recall": "内网聊天消息撤回审计",
    "myai_wichat_message": "内网聊天消息",
    "myai_wichat_sync_clock": "内网聊天同步版本时钟",
    "myai_wichat_sync_event": "内网聊天增量同步事件",
    "myai_workflow": "工作流定义",
    "myai_workflow_queue_gate": "工作流运行队列并发闸门",
    "myai_workflow_run": "工作流运行记录",
}

_COLUMN_WORDS = {
    "active": "当前有效", "activity": "活动", "admin": "管理员", "affected": "影响", "alerts": "提醒",
    "after": "之后", "agent": "智能体", "answer": "答案", "api": "API",
    "application": "申请", "approved": "审批通过", "at": "时间", "attachment": "附件",
    "attempts": "尝试次数", "auth": "认证", "avatar": "头像", "base": "基准",
    "before": "之前", "blocked": "锁定", "body": "正文", "by": "人员", "bytes": "字节数",
    "calls": "调用次数", "category": "类别", "changed": "修改", "chunk": "分块", "claim": "认领",
    "claimed": "认领", "client": "客户端", "collection": "集合", "collections": "集合列表",
    "common": "公共", "confidence": "可信度", "config": "配置", "content": "内容", "context": "上下文",
    "contributor": "贡献者", "conversation": "会话", "count": "数量", "created": "创建",
    "current": "当前", "daily": "每日", "database": "数据库", "date": "日期", "day": "日", "days": "天数",
    "db": "数据库", "definition": "定义", "delete": "删除", "deleted": "已删除",
    "delivered": "投递", "description": "说明", "detail": "详情", "direct": "单聊", "dissolved": "解散",
    "document": "文档", "download": "下载", "duration": "时长", "enabled": "启用", "expires": "过期",
    "end": "结束", "engine": "引擎", "epoch": "世代号", "error": "错误", "event": "事件",
    "expected": "期望", "expired": "过期", "excerpt": "来源片段", "fail": "失败", "failed": "失败",
    "file": "文件", "filename": "文件名", "finished": "完成", "floor": "下限", "follow": "跟进",
    "format": "格式", "forward": "转发", "full": "完整", "gap": "间隔", "group": "分组",
    "hash": "摘要", "heartbeat": "心跳", "heat": "热度", "hidden": "隐藏",
    "id": "编号", "identifier": "标识符", "ids": "编号列表", "input": "输入",
    "instructions": "指令", "interval": "间隔", "is": "是否", "item": "条目",
    "items": "条目列表", "job": "任务", "joined": "加入", "json": "JSON",
    "key": "键", "kind": "类型", "last": "最近", "lease": "租约", "like": "点赞",
    "llm": "大模型", "limit": "上限", "login": "登录", "media": "媒体", "memory": "记忆", "menus": "菜单",
    "max": "最大", "message": "消息", "meta": "元数据", "metadata": "元数据", "method": "方法",
    "minutes": "分钟", "mode": "模式", "model": "模型", "module": "模块",
    "month": "月", "ms": "毫秒", "name": "名称", "namecode": "用户业务编码",
    "next": "下次", "node": "节点", "order": "顺序", "organization": "组织",
    "original": "原始", "output": "输出", "overlap": "重叠", "owner": "所有者",
    "p": "p", "password": "密码", "path": "路径", "payload": "数据载荷",
    "pinned": "置顶", "poll": "轮询", "position": "位置", "preset": "预设",
    "project": "项目", "prompt": "提示词", "query": "查询", "queued": "排队",
    "read": "已读", "reason": "原因", "relative": "相对", "remark": "备注", "reminders": "提醒",
    "reply": "回复", "request": "请求", "response": "响应", "retry": "重试",
    "revision": "版本", "role": "角色", "rows": "行数", "run": "运行",
    "runtime": "运行时", "schedule": "调度", "scheduled": "计划", "search": "搜索",
    "searched": "搜索", "seconds": "秒", "selected": "选中", "sender": "发送者", "sent": "发送",
    "session": "会话", "sha256": "SHA-256", "size": "大小", "snapshot": "快照",
    "sort": "排序", "source": "来源", "sql": "SQL", "started": "开始",
    "start": "开始", "state": "状态", "statement": "语句", "status": "状态", "storage": "存储", "settings": "设置",
    "strategy": "策略", "success": "成功", "supersedes": "替代", "table": "表", "target": "目标",
    "task": "任务", "tb": "表", "temperature": "温度", "text": "文本",
    "time": "时间", "timeout": "超时", "times": "次数", "title": "标题",
    "token": "令牌", "tokens": "令牌数", "tool": "工具", "tools": "工具列表",
    "top": "Top", "topic": "主题", "total": "总", "trace": "跟踪", "trigger": "触发",
    "triggered": "触发", "type": "类型", "until": "截止", "updated": "更新",
    "url": "URL", "user": "用户", "username": "用户名", "value": "值", "version": "版本",
    "view": "查看", "visit": "访问", "visited": "访问", "where": "筛选条件",
    "ups": "次", "worker": "工作进程", "workflow": "工作流", "write": "写入", "written": "已写入", "quiet": "静默", "proactive": "主动",
}

_COLUMN_OVERRIDES = {
    "scenario_active_model_id": "场景当前生效模型标识",
    "actual": "实测值",
    "actual_at": "实测录入时间",
    "artifact": "模型参数存档",
    "dataset_id": "训练数据集标识",
    "details": "数据集预览与列概况",
    "features": "预测指标快照",
    "prediction_id": "预测记录标识",
    "report": "模型回测与规律报告",
    "result": "计算结果",
    "schema_hash": "字段契约摘要",
    "schema_json": "字段契约 JSON",
    "version_no": "模型版本号",
    "rich_body": "富文本正文",
    "published_by": "公告发布人",
    "announcement_id": "公告标识",
    "audience": "公告受众",
    "detail_path": "站内详情路径",
    "summary": "公告摘要",
    "published_at": "发布时间",
    "withdrawn_at": "撤销时间",
    "active_session_id": "当前活动会话编号",
    "activity_date": "活动日期",
    "api_enabled": "是否启用 API",
    "application_reason": "账户申请原因",
    "profile": "A宝用户画像",
    "style": "A宝表达偏好",
    "base_sha256": "基准内容 SHA-256 摘要",
    "chunk_overlap": "文本分块重叠长度",
    "common_download": "是否允许公共下载",
    "content_sha256": "当前内容 SHA-256 摘要",
    "conversation_remark": "成员私有会话备注",
    "client_ip": "用户登录 IP 地址",
    "created_by": "创建者",
    "daily_time": "每日执行时间",
    "delete_before_write": "写入前是否删除目标数据",
    "delete_where": "写入前删除条件",
    "direct_key": "单聊会话唯一键",
    "duration_ms": "时长（毫秒）",
    "enabled": "是否启用",
    "expected_response_format": "期望响应格式",
    "failed_password_attempts": "连续登录失败次数",
    "fail_count": "失败次数",
    "floor": "已清理的最早同步版本",
    "forward_meta": "转发消息元数据",
    "full_name": "用户姓名",
    "items_json": "快捷访问项目列表 JSON",
    "joined_after": "加入时最后一条消息编号",
    "key": "配置键",
    "last_run_duration_ms": "最近运行时长（毫秒）",
    "last_run_message": "最近运行说明",
    "last_read": "最后已读消息编号",
    "inbox_chat_read": "普通消息提醒已读位置",
    "inbox_alert_read": "调度失败提醒已读位置",
    "identity": "历史身份标识",
    "last_selected_rows": "最近选取记录数",
    "recalled_at": "消息撤回时间",
    "generation_token": "消息生成占用标识",
    "generation_until": "消息生成占用截止时间",
    "actor": "操作账号",
    "llm_answer": "大模型回答内容",
    "local_project_bound": "是否绑定本地项目目录",
    "login_blocked_until": "登录限制截止时间",
    "mode_json": "会话模式配置 JSON",
    "module": "模块标识",
    "month_day": "每月执行日期",
    "namecode": "用户业务编码",
    "notification_date": "A宝通知日期",
    "ocr_images": "是否识别附件图片文字",
    "poll_interval_minutes": "轮询间隔（分钟）",
    "payload_json": "消息内容载荷 JSON",
    "request_auth_json": "请求认证信息 JSON",
    "retry_interval_seconds": "重试间隔（秒）",
    "run_count": "运行次数",
    "session_name": "会话显示名称",
    "sha256": "文件 SHA-256 摘要",
    "search_count": "搜索次数",
    "size_bytes": "文件大小（字节）",
    "sql_text": "执行的 SQL 语句",
    "success": "是否成功",
    "top_p": "Top-p 采样参数",
    "token": "任务执行令牌",
    "timeout_seconds": "超时时间（秒）",
    "url": "资源链接地址",
    "value_json": "配置值 JSON",
    "view_count": "查看次数",
    "contributor_view_count": "贡献者查看次数",
    "like_count": "点赞次数",
    "visit_count": "访问次数",
    "updated_by": "更新者",
    "company": "所属公司",
    "department": "所属部门",
    "team": "所属团队",
    "position": "工作岗位",
    "job_title": "职称",
    "supervisor_id": "直属领导用户编号",
    "work_location": "工作地点",
    "hire_date": "入职日期",
    "gender": "性别",
    "birth_date": "出生日期",
    "phone": "联系电话",
    "home_address": "家庭住址",
    "emergency_contact": "紧急联系人姓名",
    "emergency_phone": "紧急联系人电话",
    "birthday_enabled": "是否启用生日祝福",
    "answer_enabled_at": "开启群聊自动补答的时间",
    "auto_answer": "是否开启群聊自动补答",
    "offwork_reminder": "是否开启打卡提醒",
    "offwork_game": "打卡提醒是否附带小游戏",
    "game_leaderboard": "是否开启讨论组游戏榜单",
    "quiet_start": "安静时段开始时间",
    "quiet_end": "安静时段结束时间",
    "work_break": "是否开启工作时段段子与小游戏",
    "game_key": "小游戏编号",
    "reminder_game": "打卡提醒附带的小游戏",
    "reminder_planned_at": "计划发送时间",
    "reminder_status": "提醒投递状态",
    "reminder_attempts": "提醒投递尝试次数",
    "reminder_claimed_until": "提醒认领有效截止时间",
    "reminder_claim_token": "提醒认领标识",
    "reminder_rules_version": "提醒选中的游戏规则版本",
    "reminder_sent": "是否已发送打卡提醒",
    "business_date": "业务日期",
    "seed": "游戏随机种子",
    "rules_version": "游戏规则版本",
    "completed_at": "完成时间",
    "score": "游戏成绩",
    "break_content": "已发送的段子或游戏编号",
    "workflow_snapshot_json": "工作流定义快照 JSON",
}


def _column_comment(name):
    if name in _COLUMN_OVERRIDES:
        return _COLUMN_OVERRIDES[name]
    words = str(name).split("_")
    unknown = [word for word in words if word not in _COLUMN_WORDS]
    if unknown:
        raise ValueError(f"缺少字段注释词条：{name} ({', '.join(unknown)})")
    return "".join(_COLUMN_WORDS[word] for word in words)


def apply_system_comments(metadata):
    """Attach checked Chinese comments to all registered application tables."""
    for table in metadata.tables.values():
        if not table.name.startswith("myai_"):
            continue
        table_comment = _TABLE_COMMENTS.get(table.name)
        if not table_comment:
            raise ValueError(f"缺少系统表中文注释：{table.name}")
        if not table.comment:
            table.comment = table_comment
        for column in table.columns:
            if not column.comment:
                comment = _column_comment(column.name)
                if not re.search(r"[\u3400-\u9fff]", comment):
                    raise ValueError(f"字段注释必须包含中文：{table.name}.{column.name}")
                column.comment = comment


def _skip_quoted(text, index, quote):
    index += 1
    while index < len(text):
        char = text[index]
        if char == "\\" and quote != "`":
            index += 2
            continue
        if char == quote:
            if index + 1 < len(text) and text[index + 1] == quote:
                index += 2
                continue
            return index + 1
        index += 1
    raise ValueError("SHOW CREATE TABLE 返回了未闭合的引号")


def _column_name(definition):
    text = definition.lstrip()
    if not text:
        return None
    if text.startswith("`"):
        chars = []
        index = 1
        while index < len(text):
            if text[index] == "`":
                if index + 1 < len(text) and text[index + 1] == "`":
                    chars.append("`")
                    index += 2
                    continue
                return "".join(chars)
            chars.append(text[index])
            index += 1
        raise ValueError("SHOW CREATE TABLE 返回了未闭合的字段标识符")
    match = re.match(r"([A-Za-z_$][\w$]*)", text)
    return match.group(1) if match else None


def _create_table_columns(create_sql):
    """Split SHOW CREATE TABLE definitions without splitting nested commas."""
    opening = None
    index = 0
    while index < len(create_sql):
        char = create_sql[index]
        if char in "`'\"":
            index = _skip_quoted(create_sql, index, char)
            continue
        elif char == "(":
            opening = index
            break
        index += 1
    if opening is None:
        raise ValueError("SHOW CREATE TABLE 缺少字段定义")

    definitions = []
    start = opening + 1
    depth = 0
    index = start
    while index < len(create_sql):
        char = create_sql[index]
        if char in "`'\"":
            index = _skip_quoted(create_sql, index, char)
            continue
        elif char == "(":
            depth += 1
        elif char == ")":
            if depth == 0:
                definitions.append(create_sql[start:index].strip())
                break
            depth -= 1
        elif char == "," and depth == 0:
            definitions.append(create_sql[start:index].strip())
            start = index + 1
        index += 1
    else:
        raise ValueError("SHOW CREATE TABLE 缺少字段定义结束符")

    table_constraints = {"PRIMARY", "KEY", "UNIQUE", "CONSTRAINT", "FOREIGN", "CHECK", "FULLTEXT", "SPATIAL"}
    return {
        name: definition
        for definition in definitions
        if (name := _column_name(definition))
        and (definition.lstrip().startswith("`") or name.upper() not in table_constraints)
    }


def _comment_clause_span(definition):
    name = _column_name(definition)
    if name is None:
        raise ValueError("无法识别字段定义")
    first = definition.lstrip()
    if first.startswith("`"):
        index = _skip_quoted(first, 0, "`")
    else:
        index = re.match(r"[A-Za-z_$][\w$]*", first).end()
    depth = 0
    while index < len(first):
        char = first[index]
        if char in "`'\"":
            index = _skip_quoted(first, index, char)
            continue
        if char == "(":
            depth += 1
        elif char == ")":
            depth -= 1
        elif depth == 0 and (char.isalpha() or char == "_"):
            start = index
            index += 1
            while index < len(first) and (first[index].isalnum() or first[index] == "_"):
                index += 1
            if first[start:index].upper() == "COMMENT":
                value_start = index
                while value_start < len(first) and first[value_start].isspace():
                    value_start += 1
                if value_start < len(first) and first[value_start] == "=":
                    value_start += 1
                    while value_start < len(first) and first[value_start].isspace():
                        value_start += 1
                if value_start >= len(first) or first[value_start] not in "'\"":
                    raise ValueError("无法解析现有字段注释")
                value_end = _skip_quoted(first, value_start, first[value_start])
                return start, value_end
            continue
        index += 1
    return None


def _with_column_comment(definition, comment, literal):
    span = _comment_clause_span(definition)
    clause = f"COMMENT {literal}"
    if span:
        start, end = span
        return definition[:start] + clause + definition[end:]
    return definition.rstrip() + " " + clause


def _alter_statement(table_name, table_comment, missing_columns, create_sql, dialect):
    if not table_comment and not missing_columns:
        return None
    definitions = _create_table_columns(create_sql) if missing_columns else {}
    quote = dialect.identifier_preparer.quote_identifier
    literal = String().literal_processor(dialect)
    if literal is None:
        raise ValueError("MySQL dialect 未提供字符串字面量处理器")
    clauses = []
    if table_comment:
        clauses.append(f"COMMENT = {literal(table_comment)}")
    for name, comment in missing_columns.items():
        definition = definitions.get(name)
        if definition is None:
            raise ValueError(f"SHOW CREATE TABLE 缺少字段定义：{table_name}.{name}")
        clauses.append(f"MODIFY COLUMN {_with_column_comment(definition, comment, literal(comment))}")
    return f"ALTER TABLE {quote(table_name)} " + ", ".join(clauses)


def _missing_comments(current_table_comment, current_columns, expected_table_comment, expected_columns):
    table_comment = expected_table_comment if not (current_table_comment or "").strip() else None
    missing_columns = {}
    for column in current_columns:
        name = column["name"]
        if (column.get("comment") or "").strip():
            continue
        comment = expected_columns.get(name)
        if comment is None:
            try:
                comment = _column_comment(name)
            except ValueError:
                logger.warning("未能推导历史系统字段的中文注释: %s", name)
                continue
        missing_columns[name] = comment
    return table_comment, missing_columns


def synchronize_system_comments(engine, metadata):
    """Fill only blank comments on registered myai_ tables in MySQL."""
    if engine.dialect.name != "mysql":
        return {"tables_updated": 0, "columns_updated": 0}

    apply_system_comments(metadata)
    inspector = inspect(engine)
    existing_tables = set(inspector.get_table_names())
    tables_updated = 0
    columns_updated = 0
    for table in metadata.tables.values():
        if not table.name.startswith("myai_") or table.name not in existing_tables:
            continue
        current_table_comment = inspector.get_table_comment(table.name).get("text") or ""
        expected_columns = {column.name: column.comment for column in table.columns}
        table_comment, missing_columns = _missing_comments(
            current_table_comment,
            inspector.get_columns(table.name),
            table.comment,
            expected_columns,
        )
        if not table_comment and not missing_columns:
            continue

        quoted_table = engine.dialect.identifier_preparer.quote(table.name)
        with engine.begin() as connection:
            row = connection.exec_driver_sql(f"SHOW CREATE TABLE {quoted_table}").first()
            create_sql = row[1] if row and len(row) > 1 else None
            if not create_sql:
                raise RuntimeError(f"无法读取系统表定义：{table.name}")
            statement = _alter_statement(
                table.name, table_comment, missing_columns, create_sql, connection.dialect,
            )
            if statement:
                connection.exec_driver_sql(statement)
        tables_updated += bool(table_comment or missing_columns)
        columns_updated += len(missing_columns)

    if tables_updated or columns_updated:
        logger.info(
            "已补齐系统表中文注释: tables=%d columns=%d",
            tables_updated, columns_updated,
        )
    return {"tables_updated": int(tables_updated), "columns_updated": columns_updated}
