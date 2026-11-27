"""Owner-scoped persistence for tool definitions."""

import json
import uuid

from sqlalchemy import delete, insert, select, update

from agent.agent_studio.custom_tools import CUSTOM_TOOL_PREFIX, normalize_custom_tool
from models.agent_studio.entities import StudioCustomTool


_TABLE = StudioCustomTool.__table__


class CustomToolStore:
    def __init__(self, client):
        self.client = client

    def list(self, username, ids=None):
        statement = select(_TABLE.c.id, _TABLE.c.definition_json).where(_TABLE.c.created_by == username)
        if ids is not None:
            statement = statement.where(_TABLE.c.id.in_(ids))
        rows = self.client.execute_query(statement.order_by(_TABLE.c.id), ())
        if rows is None:
            raise RuntimeError("读取自定义工具失败")
        return [{**json.loads(row["definition_json"]), "id": row["id"]} for row in rows]

    def save(self, username, data, tool_id=None):
        definition = normalize_custom_tool(data)
        encoded = json.dumps(definition, ensure_ascii=False)
        if tool_id is None:
            tool_id = CUSTOM_TOOL_PREFIX + uuid.uuid4().hex
            saved = self.client.execute_insert(
                insert(_TABLE).values(id=tool_id, created_by=username, definition_json=encoded), (),
            )
        else:
            saved = self.client.execute_update(
                update(_TABLE).where(_TABLE.c.id == tool_id, _TABLE.c.created_by == username)
                .values(definition_json=encoded), (),
            )
        if self.client.last_error:
            raise RuntimeError("保存自定义工具失败")
        return {**definition, "id": tool_id} if saved else None

    def delete(self, username, tool_id):
        removed = self.client.execute_update(
            delete(_TABLE).where(_TABLE.c.id == tool_id, _TABLE.c.created_by == username), (),
        )
        if self.client.last_error:
            raise RuntimeError("删除自定义工具失败")
        return bool(removed)
