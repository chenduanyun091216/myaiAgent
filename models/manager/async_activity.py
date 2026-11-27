"""Activity writes and queries keep their original row-lock semantics."""
from sqlalchemy.util.concurrency import await_only

from client.orm_client import ORMClient
from models.manager.activity import ManagerActivityService, activity_now
from models.storage.async_operation import run_orm_operation
from models.storage.database import get_async_database
from utils.async_boundary import call_service


async def run_activity_operation(operation):
    return await run_orm_operation(get_async_database(), lambda storage:
        operation(ManagerActivityService(ORMClient(storage), clock=lambda: await_only(call_service(activity_now)))))
