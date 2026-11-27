"""WiChat attachment limits and database-clock retention rules."""
from sqlalchemy import func

from models.storage.expressions import date_offset

SHORT_RETENTION_MIN_BYTES = 128 * 1024 * 1024
MAX_FILE_BYTES = 256 * 1024 * 1024
OVERSIZE_MESSAGE = "文件不能超过 256M"


def wichat_expiry(table):
    return func.coalesce(table.c.expires_at, date_offset(table.c.created_at, 90))
