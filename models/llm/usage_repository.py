"""Usage events and daily counters commit in the same MySQL transaction."""

from datetime import date, timedelta

from sqlalchemy import BigInteger, Date, Float, Integer, String, func, select
from sqlalchemy.orm import Mapped, mapped_column

from models.storage.database import Base, get_database, get_async_database, insert_missing


class UsageEvent(Base):
    __tablename__ = 'myai_llm_usage_event'
    event_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    request_date: Mapped[date] = mapped_column(Date, index=True)
    namecode: Mapped[str | None] = mapped_column(String(64), nullable=True, index=True)
    model: Mapped[str] = mapped_column(String(128))
    input_tokens: Mapped[int] = mapped_column(BigInteger)
    output_tokens: Mapped[int] = mapped_column(BigInteger)
    total_tokens: Mapped[int] = mapped_column(BigInteger)
    success: Mapped[int] = mapped_column(Integer)
    created_at: Mapped[float] = mapped_column(Float(53))


class UsageDaily(Base):
    __tablename__ = 'myai_llm_usage_daily'
    request_date: Mapped[date] = mapped_column(Date, primary_key=True)
    calls: Mapped[int] = mapped_column(BigInteger, default=0)
    input_tokens: Mapped[int] = mapped_column(BigInteger, default=0)
    output_tokens: Mapped[int] = mapped_column(BigInteger, default=0)
    total_tokens: Mapped[int] = mapped_column(BigInteger, default=0)


class UsageRepository:
    def __init__(self, database=None):
        self.database = database or get_database()

    def record(self, event):
        values = dict(event)
        values['request_date'] = date.fromisoformat(values['request_date'])
        with self.database.transaction() as session:
            insert_missing(session, UsageDaily, {'request_date': values['request_date'], 'calls': 0,
                                                'input_tokens': 0, 'output_tokens': 0, 'total_tokens': 0})
            daily = session.scalar(select(UsageDaily).where(UsageDaily.request_date == values['request_date']).with_for_update())
            if session.get(UsageEvent, values['event_id']) is not None:
                return False
            session.add(UsageEvent(**values))
            daily.calls += 1
            for key in ('input_tokens', 'output_tokens', 'total_tokens'):
                setattr(daily, key, getattr(daily, key) + values[key])
        return True

    def dashboard(self, days):
        keys = ('calls', 'input_tokens', 'output_tokens', 'total_tokens')
        with self.database.transaction() as session:
            totals = session.execute(select(*(func.coalesce(func.sum(getattr(UsageDaily, key)), 0) for key in keys))).one()
            rows = session.scalars(select(UsageDaily).where(
                UsageDaily.request_date >= date.today() - timedelta(days=days - 1),
            ).order_by(UsageDaily.request_date))
            daily = [{'date': row.request_date.isoformat(), 'calls': row.calls, 'total_tokens': row.total_tokens} for row in rows]
            return {'summary': dict(zip(keys, totals)), 'daily': daily, 'days': days}


class AsyncUsageRepository:
    def __init__(self, database=None):
        self.database = database or get_async_database()

    async def record(self, event):
        values = dict(event)
        values['request_date'] = date.fromisoformat(values['request_date'])
        async with self.database.transaction() as session:
            await session.run_sync(insert_missing, UsageDaily, {
                'request_date': values['request_date'], 'calls': 0,
                'input_tokens': 0, 'output_tokens': 0, 'total_tokens': 0,
            })
            daily = await session.scalar(select(UsageDaily).where(UsageDaily.request_date == values['request_date']).with_for_update())
            if await session.get(UsageEvent, values['event_id']) is not None:
                return False
            session.add(UsageEvent(**values))
            daily.calls += 1
            for key in ('input_tokens', 'output_tokens', 'total_tokens'):
                setattr(daily, key, getattr(daily, key) + values[key])
        return True

    async def dashboard(self, days):
        keys = ('calls', 'input_tokens', 'output_tokens', 'total_tokens')
        async with self.database.transaction() as session:
            totals = (await session.execute(select(*(func.coalesce(func.sum(getattr(UsageDaily, key)), 0) for key in keys)))).one()
            rows = await session.scalars(select(UsageDaily).where(
                UsageDaily.request_date >= date.today() - timedelta(days=days - 1),
            ).order_by(UsageDaily.request_date))
            daily = [{'date': row.request_date.isoformat(), 'calls': row.calls, 'total_tokens': row.total_tokens} for row in rows]
            return {'summary': dict(zip(keys, totals)), 'daily': daily, 'days': days}
