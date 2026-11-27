"""Unified scheduler read model and execution history for data strategies."""

from sqlalchemy import case, delete, func, insert, literal, select, union_all

from models.data_integration.entities import IntegrationStrategy
from models.scheduler.entities import StrategyRun
from models.storage.expressions import date_offset


STRATEGY_SOURCES = {
    'data_integration': ('integration', IntegrationStrategy.__table__),
}
run_table = StrategyRun.__table__


def record_strategy_run(orm, task_type, strategy_id, trigger_type, status, started_at, message, *, duration_ms=None):
    orm.execute_update(insert(run_table).values(
        task_type=task_type, strategy_id=strategy_id, trigger_type=trigger_type,
        status=status, started_at=started_at, duration_ms=duration_ms, message=message,
    ))


def _strategy_task(row, task_type):
    schedule_type = row['schedule_type']
    if schedule_type == 'polling':
        schedule_text = f"每{row['poll_interval_minutes']}分钟"
    else:
        time = str(row['daily_time'] or '')[:5]
        schedule_text = f"每月{row['month_day']}日 {time}" if schedule_type == 'monthly' else f"每天 {time}"
    source = f"{row.get('source_db')}.{row.get('source_table')}"
    return {
        'id': row['id'],
        'task_type': task_type,
        'task_name': row['strategy_name'],
        'created_by': row['created_by'],
        'enabled': bool(row['enabled']),
        'schedule_type': schedule_type,
        'schedule_text': schedule_text,
        'config_text': f"{source} → {row['target_db']}.{row['target_table']}",
        'last_run_at': row['last_run_at'],
        'last_run_duration_ms': row['last_run_duration_ms'],
        'next_run_at': row['next_run_at'],
        'last_run_status': row['last_run_status'],
        'last_run_message': row['last_run_message'],
    }


def _strategy_runs(task_type, strategy_table, strategy_id=None, *, today=False):
    recorded = (run_table.c.task_type == task_type) & (run_table.c.strategy_id == strategy_table.c.id)
    history = select(
        run_table.c.id, run_table.c.trigger_type, run_table.c.status, run_table.c.started_at,
        run_table.c.finished_at, run_table.c.duration_ms, run_table.c.message, run_table.c.strategy_id,
    ).select_from(run_table.join(strategy_table, recorded))
    # Older strategies stored a single result on the strategy itself.
    legacy = select(
        literal(0).label('id'), literal('legacy').label('trigger_type'),
        strategy_table.c.last_run_status.label('status'), strategy_table.c.last_run_at.label('started_at'),
        literal(None).label('finished_at'), strategy_table.c.last_run_duration_ms.label('duration_ms'),
        strategy_table.c.last_run_message.label('message'),
        strategy_table.c.id.label('strategy_id'),
    ).where(
        strategy_table.c.last_run_status.in_(('success', 'failed', 'cancelled')),
        strategy_table.c.last_run_at.is_not(None),
        ~select(run_table.c.id).where(recorded).correlate(strategy_table).exists(),
    )
    if strategy_id is not None:
        history = history.where(run_table.c.strategy_id == strategy_id)
        legacy = legacy.where(strategy_table.c.id == strategy_id)
    if today:
        history = history.where(run_table.c.started_at >= func.current_date())
        legacy = legacy.where(strategy_table.c.last_run_at >= func.current_date())
    return union_all(history, legacy).subquery()


def strategy_overview(orm, task_types):
    tasks = []
    summary = {'today_total': 0, 'today_success': 0, 'today_failed': 0}
    with orm.transaction():
        for task_type in task_types:
            _, table = STRATEGY_SOURCES[task_type]
            columns = [table.c[name] for name in (
                'id', 'strategy_name', 'created_by', 'enabled', 'schedule_type', 'poll_interval_minutes',
                'daily_time', 'month_day', 'target_db', 'target_table', 'last_run_at', 'next_run_at',
                'last_run_status', 'last_run_message', 'last_run_duration_ms',
            )]
            columns.extend([table.c.source_db, table.c.source_table])
            runs = _strategy_runs(task_type, table, today=True)
            totals = orm.execute_query(select(
                runs.c.strategy_id,
                func.count().label('today_total'),
                func.sum(case((runs.c.status == 'success', 1), else_=0)).label('today_success'),
                func.sum(case((runs.c.status == 'failed', 1), else_=0)).label('today_failed'),
            ).group_by(runs.c.strategy_id))
            by_strategy = {
                row['strategy_id']: {key: int(row[key]) for key in summary} for row in totals
            }
            for row in orm.execute_query(select(*columns)):
                tasks.append({**_strategy_task(row, task_type), **by_strategy.get(row['id'], {})})
            for counts in by_strategy.values():
                for key, count in counts.items():
                    summary[key] += count
    return tasks, summary


def list_strategy_runs(orm, task_type, strategy_id, page_size, offset):
    _, table = STRATEGY_SOURCES[task_type]
    with orm.transaction():
        if not orm.execute_query(select(table.c.id).where(table.c.id == strategy_id)):
            return None
        runs = _strategy_runs(task_type, table, strategy_id)
        return orm.execute_query(
            select(runs).order_by(runs.c.started_at.desc(), runs.c.id.desc()).limit(page_size + 1).offset(offset)
        )


def prune_strategy_runs(orm, days):
    with orm.transaction():
        rows = orm.execute_query(select(run_table.c.id).where(
            run_table.c.started_at < date_offset(func.current_timestamp(), -days),
        ).order_by(run_table.c.id).limit(2000).with_for_update())
        if rows:
            orm.execute_update(delete(run_table).where(run_table.c.id.in_([row['id'] for row in rows])))
