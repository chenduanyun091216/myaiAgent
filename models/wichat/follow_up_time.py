"""Beijing-time input for A宝 follow-ups stored in server local time."""

import re
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo


beijing_time = ZoneInfo('Asia/Shanghai')
_DATE = r'(今天|明天|后天|\d{4}-\d{2}-\d{2})'
_CLOCK = re.compile(r'^' + _DATE + r'[ T]*(\d{1,2})[:：](\d{2})(?!\d)')
_CHINESE_CLOCK = re.compile(r'^' + _DATE + r'\s*(上午|中午|下午|晚上|凌晨)\s*(\d{1,2}|[一二两三四五六七八九十]{1,2})[点时](半|[零〇一二两三四五六七八九十\d]+分)?(?![零〇一二两三四五六七八九十\d刻])')


def _number(text):
    if text.isdecimal():
        return int(text)
    digits = dict(zip('零一二三四五六七八九', range(10)), 两=2, 〇=0)
    if '十' in text:
        tens, ones = text.split('十')
        return 10 * (digits[tens] if tens else 1) + (digits[ones] if ones else 0)
    return int(''.join(str(digits[c]) for c in text))


def suggested_time(topic, *, now=None):
    now = now or datetime.now(beijing_time)
    midnight = False
    try:
        if match := _CLOCK.match(topic):
            day, hour, minute = match.groups()
            hour, minute = int(hour), int(minute)
        elif match := _CHINESE_CLOCK.match(topic):
            day, period, hour_text, minute_text = match.groups()
            hour = _number(hour_text)
            if not 1 <= hour <= 12:
                return None
            if period in ('下午', '晚上') and hour < 12 or period == '中午' and hour == 1:
                hour += 12
            midnight = period == '晚上' and hour == 12
            if midnight:
                hour = 0
            if period in ('凌晨', '上午') and hour == 12:
                hour = 0
            minute = 30 if minute_text == '半' else _number(minute_text[:-1]) if minute_text else 0
        else:
            return None
        offset = {'今天': 0, '明天': 1, '后天': 2}.get(day)
        date = (now + timedelta(days=offset)).date() if offset is not None else datetime.fromisoformat(day).date()
        if midnight:
            date += timedelta(days=1)
        value = datetime(date.year, date.month, date.day, hour, minute, tzinfo=beijing_time)
        return value.strftime('%Y-%m-%dT%H:%M') if value > now else None
    except (KeyError, ValueError, OverflowError):
        return None


def parse_remind_at(value):
    if not isinstance(value, str) or not re.fullmatch(r'\d{4}-\d{2}-\d{2}T\d{2}:\d{2}', value):
        raise ValueError('请选择提醒日期和时间（北京时间）')
    try:
        when = datetime.fromisoformat(value).replace(tzinfo=beijing_time)
    except ValueError:
        raise ValueError('提醒日期或时间无效') from None
    if when <= datetime.now(beijing_time):
        raise ValueError('提醒时间必须晚于现在')
    return when.astimezone().replace(tzinfo=None)
