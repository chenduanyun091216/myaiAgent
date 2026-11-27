from datetime import date, timedelta

from models.llm.usage import LLMUsageService
from models.llm.usage_repository import UsageDaily
from test.storage.support import isolated_storage


def test_dashboard_uses_all_daily_rows_for_totals_and_recent_rows_for_chart():
    today = date.today()
    old_day, recent_day = today - timedelta(days=30), today - timedelta(days=1)
    with isolated_storage() as (database, _redis):
        with database.transaction() as session:
            session.add(UsageDaily(request_date=old_day, calls=3, input_tokens=10, output_tokens=5, total_tokens=15))
            session.add(UsageDaily(request_date=recent_day, calls=2, input_tokens=20, output_tokens=8, total_tokens=28))
        result = LLMUsageService().dashboard()
        assert result['summary'] == {'calls': 5, 'input_tokens': 30, 'output_tokens': 13, 'total_tokens': 43}
        assert result['daily'] == [{'date': recent_day.isoformat(), 'calls': 2, 'total_tokens': 28}]
