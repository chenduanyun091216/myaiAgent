"""Manager login and module-entry history; no business payloads are stored."""
import logging
from datetime import date, datetime, time, timedelta
from zoneinfo import ZoneInfo
from sqlalchemy import insert, select, update, func, true
from client.orm_client import ORMClient
from models.manager.entities import User, UserActivity

logger = logging.getLogger(__name__)
MODULES = {
    'wichat': 'WiChat',
    'data:scheduler': '数据管理 · 定时调度',
    'data:query': '数据管理 · 数据查询',
    'data:integration': '数据管理 · 数据集成',
    'data:import': '数据管理 · 数据导入',
    'data:sql2api': '数据管理 · SQL2API',
    'common-tools:aes': '常用工具 · AES', 'common-tools:json': '常用工具 · JSON',
    'common-tools:compare': '常用工具 · 文本比对', 'common-tools:python': '常用工具 · Python',
    'dashboard': '工作台', 'chat': '智能对话', 'knowledge-base': '知识库', 'agent-studio': '智能体工坊',
    'workflow': '工作流', 'template': '模板管理', 'vector': '向量数据库',
    'files': '文件管理', 'data-distribution': '数据管理', 'common-tools': '常用工具',
    'database-workbench': '数据工坊', 'tools': '文档手册', 'help': '帮助手册',
    'app-config': '应用配置', 'runtime-logs': '运行日志', 'users': '用户管理',
}


def activity_now():
    return datetime.now(ZoneInfo('Asia/Shanghai')).replace(tzinfo=None, microsecond=0)


class ManagerActivityService:
    def __init__(self, database=None, clock=None):
        self.database = database or ORMClient()
        self._clock = clock

    def _now(self):
        return (self._clock or activity_now)()

    def record(self, user, event_type, module='', client_ip=None):
        if event_type not in {'login', 'module'} or (event_type == 'module' and module not in MODULES):
            raise ValueError('使用记录类型无效')
        if client_ip is not None and (not isinstance(client_ip, str) or len(client_ip) > 64):
            raise ValueError('访问 IP 无效')
        try:
            with self.database.transaction():
                now = self._now()
                values = dict(user_id=user['id'], username=user['username'], event_type=event_type,
                              client_ip=client_ip if event_type == 'login' else None,
                              module=module, created_at=now, last_visited_at=now)
                if event_type == 'module':
                    # Serialize read/insert across workers and tabs, including the first visit.
                    if not self.database.execute_query(select(User.id).where(User.id == user['id']).with_for_update()):
                        return False
                    condition = (UserActivity.user_id == user['id']) & (UserActivity.module == module) & (UserActivity.activity_date == now.date())
                    latest = self.database.execute_query(select(UserActivity.id).where(condition).with_for_update())
                    if latest:
                        return bool(self.database.execute_update(update(UserActivity).where(condition).values(
                            visit_count=UserActivity.visit_count + 1, last_visited_at=now)))
                    values['activity_date'] = now.date()
                saved = self.database.execute_update(insert(UserActivity).values(**values))
                if not saved:
                    logger.warning('Manager activity write failed')
                return bool(saved)
        except Exception:
            logger.warning('Manager activity write failed')
            return False

    def record_login_and_check_daily(self, user, client_ip=None):
        if client_ip is not None and (not isinstance(client_ip, str) or len(client_ip) > 64):
            raise ValueError('访问 IP 无效')
        try:
            with self.database.transaction():
                now = self._now()
                today_start = datetime.combine(now.date(), time.min)
                tomorrow_start = today_start + timedelta(days=1)
                if not self.database.execute_query(select(User.id).where(User.id == user['id']).with_for_update()):
                    return False
                condition = (UserActivity.user_id == user['id']) & (UserActivity.event_type == 'login') & (UserActivity.created_at >= today_start) & (UserActivity.created_at < tomorrow_start)
                already_logged_in = bool(self.database.execute_query(select(UserActivity.id).where(condition).limit(1)))
                saved = self.database.execute_update(insert(UserActivity).values(
                    user_id=user['id'], username=user['username'], event_type='login', client_ip=client_ip,
                    module='', created_at=now, last_visited_at=now,
                ))
                if not saved:
                    logger.warning('Manager login activity write failed')
                    return False
                return not already_logged_in
        except Exception:
            logger.warning('Manager login activity write failed')
            return False

    def has_prior_login(self, user_id):
        """Whether the user logged in before today; unknown is treated as yes to avoid a wrong welcome."""
        try:
            now = self._now()
            today_start = datetime.combine(now.date(), time.min)
            rows = self.database.execute_query(select(UserActivity.id).where(
                (UserActivity.user_id == user_id) & (UserActivity.event_type == 'login') & (UserActivity.created_at < today_start)
            ).limit(1))
            return bool(rows)
        except Exception:
            logger.warning('Manager prior login lookup failed')
            return True

    def used_modules(self, user_id):
        rows = self.database.execute_query(
            select(UserActivity.module).where(
                (UserActivity.user_id == user_id) & (UserActivity.event_type == 'module') & (UserActivity.module != '')
            ).distinct()
        ) or []
        return {row['module'] for row in rows if row.get('module')}

    def usage_counts(self, user_id):
        """Module visit totals, aggregated to top-level modules; read failures return an empty map."""
        table = UserActivity.__table__
        try:
            rows = self.database.execute_query(
                select(table.c.module, func.sum(table.c.visit_count).label('visits')).where(
                    (table.c.user_id == user_id) & (table.c.event_type == 'module') & (table.c.module != '')
                ).group_by(table.c.module)
            ) or []
        except Exception:
            logger.warning('Manager module usage lookup failed')
            return {}
        counts = {}
        for row in rows:
            module = str(row.get('module') or '').split(':', 1)[0]
            if module:
                counts[module] = counts.get(module, 0) + int(row.get('visits') or 0)
        return counts

    def frequent_modules(self, user_id, limit=5, days=30):
        table = UserActivity.__table__
        rows = self.database.execute_query(select(table.c.module, func.sum(table.c.visit_count).label('visits'))
            .where(table.c.user_id == user_id, table.c.event_type == 'module', table.c.module != '',
                   table.c.created_at >= self._now() - timedelta(days=max(1, min(int(days), 365))))
            .group_by(table.c.module).order_by(func.sum(table.c.visit_count).desc(), table.c.module.asc())
            .limit(max(1, min(int(limit), 10)))) or []
        return [{'module': row['module'], 'name': MODULES.get(row['module'], row['module']),
                 'visits': int(row['visits'] or 0)} for row in rows]

    def query(self, user_id, page=1, module="", start_date="", end_date=""):
        table = UserActivity.__table__
        condition = true() if user_id is None else table.c.user_id == user_id
        if module == 'login':
            condition &= table.c.event_type == 'login'
        elif module:
            condition &= table.c.module == module
        if start_date:
            condition &= table.c.created_at >= datetime.combine(date.fromisoformat(start_date), time.min)
        if end_date:
            condition &= table.c.created_at < datetime.combine(date.fromisoformat(end_date) + timedelta(days=1), time.min)
        total = self.database.execute_query(select(func.count().label('total')).select_from(table).where(condition))[0]['total']
        page = min(page, max(1, (total + 19) // 20))
        rows = self.database.execute_query(select(table, User.full_name).select_from(table.outerjoin(User, table.c.user_id == User.id)).where(condition).order_by(
            table.c.created_at.desc(), table.c.id.desc()).limit(20).offset((page - 1) * 20))
        for row in rows:
            row['last_visited_at'] = (row['last_visited_at'] or row['created_at']).isoformat(sep=' ')
            row['activity_date'] = row['activity_date'].isoformat() if row['activity_date'] else None
            row['created_at'] = row['created_at'].isoformat(sep=' ')
            row['module_name'] = MODULES.get(row['module'], '')
        return {'success': True, 'records': rows, 'total': total, 'page': page, 'page_size': 20}
