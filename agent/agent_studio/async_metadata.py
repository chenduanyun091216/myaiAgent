"""Use native MySQL for Studio metadata; keep the existing schema lock in a worker."""
from sqlalchemy.util.concurrency import await_only

from agent.agent_studio.service import AgentStudioPermissionError, AgentStudioService
from client.orm_client import ORMClient
from config import config
from models.manager.async_config import get_app_config
from models.storage.async_operation import run_orm_operation
from models.storage.database import get_async_database
from utils.async_boundary import call_service


class _NativeStudioMetadata(AgentStudioService):
    def __init__(self, storage, default_engine):
        super().__init__(mysql_client=ORMClient(storage))
        self._schema_checked = False
        self._default_engine = default_engine

    def init_tables(self):
        if not self._schema_checked:
            await_only(call_service(lambda: AgentStudioService().init_tables()))
            self._schema_checked = True


    def _decode(self, row):
        if row and not row.get("runtime_engine"):
            row = {**row, "runtime_engine": self._default_engine}
        return super()._decode(row)

    def create_agent(self, data, user):
        if isinstance(data, dict) and data.get("agent_type") != "scenario" and not data.get("runtime_engine"):
            data = {**data, "runtime_engine": self._default_engine}
        return super().create_agent(data, user)

    def update_agent(self, agent_id, data, user):
        if isinstance(data, dict) and "runtime_engine" in data and not data["runtime_engine"] and data.get("agent_type") != "scenario":
            data = {**data, "runtime_engine": self._default_engine}
        return super().update_agent(agent_id, data, user)

    def _work_agent(self, agent_id, user):
        if str(agent_id) != "0":
            return super()._work_agent(agent_id, user)
        if not user or not user.get("username"):
            raise AgentStudioPermissionError("请先登录")
        self.init_tables()
        # This adapter only handles the conversation's database metadata.
        return {"id": 0, "runtime_engine": self._default_engine}


async def run_metadata_operation(method, *args, **kwargs):
    engine = str((await get_app_config()).get("agent_studio_default_engine") or "").strip().lower()
    if engine not in {"agent", "chat"}:
        engine = str(config.AGENT_STUDIO_DEFAULT_ENGINE or "agent").strip().lower()
    return await run_orm_operation(get_async_database(), lambda storage:
        getattr(_NativeStudioMetadata(storage, engine if engine in {"agent", "chat"} else "agent"), method)(*args, **kwargs))
