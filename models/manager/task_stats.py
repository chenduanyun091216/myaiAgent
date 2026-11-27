from client.orm_client import ORMClient
from sqlalchemy import select, func, case
from models.scheduler.entities import SchedulerTask
from models.data_integration.entities import IntegrationStrategy


class DataTaskService:
    """统计已启用的数据集成与定时调度任务。"""

    _STRATEGY_TABLES = (
        ("integration", IntegrationStrategy),
        ("scheduler", SchedulerTask),
    )

    def __init__(self, mysql_client=None):
        self.mysql_client = mysql_client or ORMClient()

    @staticmethod
    def _summary_statement(model):
        return select(
            func.count().label('total_count'),
            func.coalesce(func.sum(case((model.last_run_status == 'failed', 1), else_=0)), 0).label(
                'failed_count',
            ),
        ).where(model.enabled == 1)

    def daily_summary(self):
        total = 0
        failed = 0
        by_type = {}
        for task_type, table in self._STRATEGY_TABLES:
            rows = self.mysql_client.execute_query(self._summary_statement(table))
            if rows is None:
                error = getattr(self.mysql_client, "last_error", None)
                raise RuntimeError(f"读取数据任务统计失败: {error}" if error else "读取数据任务统计失败")
            row = rows[0] if rows else {}
            item_total = max(0, int(row.get("total_count") or 0))
            item_failed = max(0, int(row.get("failed_count") or 0))
            total += item_total
            failed += item_failed
            by_type[task_type] = {"failed": item_failed, "total": item_total}
        return {"failed": failed, "total": total, "by_type": by_type}


async def daily_summary_async():
    from models.storage.database import get_async_database
    from models.storage.async_operation import run_orm_operation
    return await run_orm_operation(get_async_database(), lambda storage:
        DataTaskService(ORMClient(storage)).daily_summary())
