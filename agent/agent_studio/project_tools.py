"""Read-only tools that expose owner-scoped Manager resources to Agent Studio."""

import json

from langchain_core.tools import tool


_MAX_OUTPUT_CHARS = 8000
_MAX_FILE_BYTES = 10 * 1024 * 1024


def _bounded_json(value):
    result = json.dumps(value, ensure_ascii=False, default=str)
    if len(result) > _MAX_OUTPUT_CHARS:
        raise ValueError("工具结果超过 8000 字符，请缩小查询范围")
    return result


def build_project_tools(profile):
    if profile.get("allow_project_tools") is False:
        return []
    owner = str(profile.get("created_by") or "").strip()
    tools = []
    selected = set(profile.get("tools") or [])
    if not owner:
        return tools

    if "search_my_files" in selected:
        @tool("search_my_files")
        def search_my_files(query: str = "") -> str:
            """Search files visible in the current user's File Manager. Returns at most 20 metadata records."""
            from models.files.storage import FileStorageService

            result = FileStorageService().list_files(
                username=owner, is_admin=False, query=str(query or "")[:200], limit=20,
            )
            records = [
                {
                    "file_id": item.get("file_id"),
                    "filename": item.get("filename") or item.get("original_name"),
                    "file_type": item.get("file_type"),
                    "size_bytes": item.get("size_bytes"),
                    "source": item.get("source"),
                    "created_by": item.get("created_by"),
                }
                for item in result.get("files", [])
            ]
            return _bounded_json({"total": result.get("total", len(records)), "files": records})

        tools.append(search_my_files)

    if "read_my_file" in selected:
        @tool("read_my_file")
        def read_my_file(file_id: str) -> str:
            """Read text from a file owned by the current user or marked as a common download; supports Manager document formats."""
            from models.document_import.service import extract_chat_text
            from models.files.storage import FileStorageService

            storage = FileStorageService()
            visible = storage.list_files(
                username=owner, is_admin=False, query=str(file_id or "")[:64], limit=1,
            ).get("files", [])
            item = next((row for row in visible if row.get("file_id") == file_id), None)
            if not item or item.get("source") == "microchat":
                raise ValueError("文件不存在或智能体无权读取")
            if int(item.get("size_bytes") or 0) > _MAX_FILE_BYTES:
                raise ValueError("文件超过智能体读取上限（10 MB）")
            payload = storage.read_bytes(file_id)
            if payload is None:
                raise ValueError("文件不存在")
            text = extract_chat_text(item.get("filename") or item.get("original_name"), payload)
            return text[:_MAX_OUTPUT_CHARS]

        tools.append(read_my_file)

    if "ocr_my_files" in selected:
        @tool("ocr_my_files")
        def ocr_my_files(file_ids: list[str]) -> str:
            """Extract text and OCR images in 1 to 5 visible image or mixed-content document files."""
            from pathlib import PurePath

            from models.document_import.service import extract_chat_text
            from models.files.storage import FileStorageService
            from models.ocr import OCR_DOCUMENT_EXTENSIONS

            ids = list(dict.fromkeys(str(item).strip() for item in file_ids if str(item).strip()))
            if not ids or len(ids) > 5:
                raise ValueError("请提供 1 至 5 个文件 ID")
            storage = FileStorageService()
            sections = []
            for file_id in ids:
                visible = storage.list_files(
                    username=owner, is_admin=False, query=file_id[:64], limit=1,
                ).get("files", [])
                item = next((row for row in visible if row.get("file_id") == file_id), None)
                if not item or item.get("source") == "microchat":
                    raise ValueError("文件不存在或智能体无权读取")
                if int(item.get("size_bytes") or 0) > _MAX_FILE_BYTES:
                    raise ValueError("文件超过智能体读取上限（10 MB）")
                filename = item.get("filename") or item.get("original_name") or "附件"
                if PurePath(filename).suffix.lower() not in OCR_DOCUMENT_EXTENSIONS:
                    raise ValueError("OCR 工具不支持此文件格式")
                payload = storage.read_bytes(file_id)
                if payload is None:
                    raise ValueError("文件不存在")
                text = extract_chat_text(filename, payload)
                sections.append(f"附件 {filename}：\n{text}")
            result = "\n\n".join(sections)
            if len(result) > _MAX_OUTPUT_CHARS:
                raise ValueError("OCR 结果超过 8000 字符，请减少文件数量或缩小文件内容")
            return result

        tools.append(ocr_my_files)

    if "list_my_workflows" in selected:
        @tool("list_my_workflows")
        def list_my_workflows() -> str:
            """List workflows created by the current user. Does not run or modify workflows."""
            from models.workflow.service import WorkflowService

            rows = WorkflowService().list_workflows(username=owner, is_admin=False)
            return _bounded_json([
                {key: row.get(key) for key in ("id", "name", "description", "created_by", "updated_at")}
                for row in rows[:100]
            ])

        tools.append(list_my_workflows)

    if "inspect_my_workflow" in selected:
        @tool("inspect_my_workflow")
        def inspect_my_workflow(workflow_id: int) -> str:
            """Inspect the structure of a workflow created by the current user; omits node configuration and never runs it."""
            from models.workflow.service import WorkflowService

            service = WorkflowService()
            workflow = service.get_workflow(workflow_id)
            if not workflow or workflow.get("created_by") != owner:
                raise ValueError("工作流不存在或智能体无权查看")
            definition = workflow.get("definition") or {}
            nodes = []
            for node in definition.get("nodes", [])[:100]:
                item = {key: node.get(key) for key in ("id", "type", "title") if key in node}
                if node.get("type") == "start":
                    params = node.get("config", {}).get("input_params", [])
                    item["input_params"] = [
                        {key: param.get(key) for key in ("name", "type", "required", "description") if key in param}
                        for param in params[:50] if isinstance(param, dict)
                    ]
                nodes.append(item)
            edges = [
                {key: edge.get(key) for key in ("source", "target", "sourceHandle", "targetHandle") if key in edge}
                for edge in definition.get("edges", [])[:200]
            ]
            return _bounded_json({"id": workflow.get("id"), "name": workflow.get("name"), "nodes": nodes, "edges": edges})

        tools.append(inspect_my_workflow)

    if "list_my_scheduled_tasks" in selected:
        @tool("list_my_scheduled_tasks")
        def list_my_scheduled_tasks() -> str:
            """List schedule and recent status for tasks created by the current user. Omits task configuration and does not trigger execution."""
            from models.scheduler.service import SchedulerService

            rows = SchedulerService().list_tasks(owner_username=owner)
            fields = (
                "id", "task_name", "task_type", "schedule_type", "schedule_text", "enabled",
                "last_run_at", "next_run_at", "last_run_status", "last_run_duration_ms",
                "run_count", "fail_count",
            )
            return _bounded_json([{key: row.get(key) for key in fields} for row in rows[:100]])

        tools.append(list_my_scheduled_tasks)

    if "list_my_data_strategies" in selected:
        @tool("list_my_data_strategies")
        def list_my_data_strategies() -> str:
            """List status for the current user's data integration strategies without exposing SQL or connection settings."""
            from models.data_integration.service import DataIntegrationService

            fields = ("id", "strategy_name", "enabled", "schedule_type", "next_run_at", "last_run_at", "last_run_status")
            result = {}
            for kind, service in (
                ("integration", DataIntegrationService()),
            ):
                rows = service.list_strategies(owner_username=owner)
                result[kind] = [{key: row.get(key) for key in fields} for row in rows[:50]]
            return _bounded_json(result)

        tools.append(list_my_data_strategies)

    if "search_my_templates" in selected:
        @tool("search_my_templates")
        def search_my_templates(query: str = "") -> str:
            """Search prompt templates created by the current user; other users' prompts are excluded."""
            from models.llm.templates import PromptTemplateService

            query_text = str(query or "").strip().lower()[:200]
            rows = PromptTemplateService().list_templates()
            matches = [
                {"identifier": row.get("identifier"), "prompt": str(row.get("prompt") or "")[:2000]}
                for row in rows
                if row.get("created_by") == owner
                and (not query_text or query_text in str(row.get("identifier") or "").lower()
                     or query_text in str(row.get("prompt") or "").lower())
            ][:20]
            return _bounded_json(matches)

        tools.append(search_my_templates)

    return tools
