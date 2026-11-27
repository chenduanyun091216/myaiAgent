"""Private employee details, separate from public account data."""
from datetime import date

from sqlalchemy import select

from models.manager.entities import User, UserExtend
from models.wichat.abao import is_abao_username


TEXT_FIELDS = {
    'company': 255, 'department': 255, 'team': 255, 'position': 255,
    'job_title': 255, 'work_location': 255, 'gender': 20, 'phone': 64,
    'home_address': 500, 'emergency_contact': 100, 'emergency_phone': 64,
}
DATE_FIELDS = ('birth_date', 'hire_date')
FIELDS = (*TEXT_FIELDS, *DATE_FIELDS, 'supervisor_id', 'birthday_enabled')


def validate_details(data):
    if not isinstance(data, dict) or not data or data.keys() - set(FIELDS):
        raise ValueError('扩展资料格式无效')
    result = {}
    for key, value in data.items():
        if key in TEXT_FIELDS:
            if value is not None and (not isinstance(value, str) or len(value.strip()) > TEXT_FIELDS[key]):
                raise ValueError(f'{key} 字段长度或格式无效')
            value = (value or '').strip() or None
        elif key in DATE_FIELDS:
            if value not in (None, ''):
                try:
                    parsed = date.fromisoformat(value)
                    if parsed.isoformat() != value or parsed.year < 1000:
                        raise ValueError()
                    value = parsed
                except (ValueError, TypeError):
                    raise ValueError(f'{key} 必须是有效的年月日') from None
            else:
                value = None
        elif key == 'supervisor_id':
            if value is not None and (type(value) is not int or not 0 < value < 2**63):
                raise ValueError('请选择有效的直属领导')
        elif type(value) is not bool:
            raise ValueError('生日祝福开关必须为布尔值')
        result[key] = value
    return result


def validate_supervisor(session, user_id, supervisor):
    if supervisor is not None:
        supervisor_name = session.scalar(select(User.username).where(User.id == supervisor))
        if not supervisor_name or supervisor == user_id or is_abao_username(supervisor_name):
            raise ValueError('请选择有效的直属领导')


def employee_details(session, username, values=None, actor='', *, expected_user_id=None):
    if is_abao_username(username):
        return None
    statement = select(User.id).where(User.username == username)
    user_id = session.scalar(statement.with_for_update() if values is not None else statement)
    if user_id is None or (expected_user_id is not None and user_id != expected_user_id):
        return None
    row = session.get(UserExtend, user_id)
    if values is not None:
        validate_supervisor(session, user_id, values.get('supervisor_id'))
        if row is None:
            row = UserExtend(user_id=user_id)
            session.add(row)
        for key, value in values.items():
            setattr(row, key, value)
        row.updated_by = actor
    result = {key: getattr(row, key, None) for key in FIELDS}
    result['birthday_enabled'] = bool(result['birthday_enabled'])
    return result
