"""Public facade for the data integration domain.

Validation, transfer, strategy persistence and scheduling are intentionally
kept in separate mixins; this module remains the stable service import path.
"""

import threading

from client.mysql_client import MySQLClient
from client.orm_client import ORMClient
from config import config
from models.data_integration.strategy import IntegrationStrategyMixin, STRATEGY_TABLE, _PUBLIC_STRATEGY_FIELDS
from models.data_integration.transfer import IntegrationTransferMixin
from models.data_integration.validation import (
    DataIntegrationError,
    _normalize_daily_time,
    _normalize_database,
    _normalize_where,
    normalize_input,
    normalize_table,
)


class DataIntegrationService(IntegrationTransferMixin, IntegrationStrategyMixin):
    """在授权 MySQL 连接之间按同名列复制表数据。"""

    _scheduler_guard = threading.Lock()
    _scheduler_started = False
    _scheduler_stop_event = None
    _scheduler_thread = None

    def __init__(self, mysql_client=None, orm_client=None, *, target_mysql_client=None):
        self.mysql_client = mysql_client or MySQLClient()
        self.target_mysql_client = target_mysql_client
        self.orm = orm_client or ORMClient()

    _normalize_database = staticmethod(_normalize_database)
    normalize_table = staticmethod(normalize_table)
    _normalize_where = staticmethod(_normalize_where)
    _normalize_daily_time = staticmethod(_normalize_daily_time)
    normalize_input = staticmethod(normalize_input)


def start_data_integration_scheduler():
    DataIntegrationService.start_scheduler()
