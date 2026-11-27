"""Native SQLAlchemy bridge for audited ORM-only compatibility operations.

Each invocation receives its own Session explicitly. No filesystem, synchronous
Redis/HTTP or arbitrary callback may run in the greenlet. Legacy transaction
boundaries commit here, rather than being silently combined into one write.
"""
from contextlib import contextmanager


class _OperationDatabase:
    def __init__(self, session):
        self.session = session
        self.engine = session.get_bind()

    @contextmanager
    def transaction(self):
        try:
            yield self.session
            self.session.commit()
        except BaseException:
            self.session.rollback()
            raise


async def run_orm_operation(database, operation):
    async with database.transaction() as session:
        return await session.run_sync(lambda sync: operation(_OperationDatabase(sync)))
