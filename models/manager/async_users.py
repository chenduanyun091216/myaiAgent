"""Native ORM execution of audited user, role and ownership rules."""
from sqlalchemy.util.concurrency import await_only

from client.orm_client import ORMClient
from models.manager.users import ManagerUserService
from models.storage.async_operation import run_orm_operation
from models.storage.database import get_async_database
from utils.async_boundary import call_service


class _NativeManagerUserService(ManagerUserService):
    def _hash_password(self, password):
        return await_only(call_service(super()._hash_password, password))

    def _matches_password(self, password, password_hash):
        return await_only(call_service(super()._matches_password, password, password_hash))


async def run_user_operation(operation):
    return await run_orm_operation(get_async_database(), lambda storage:
        operation(_NativeManagerUserService(mysql_client=ORMClient(storage))))
