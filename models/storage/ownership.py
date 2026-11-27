"""Validate the selected schema before making any MyAIAgent structure changes."""

from sqlalchemy import inspect, text

MARKER = 'myai_installation'
OWNER = 'MyAIAgent'
SCHEMA_VERSION = 3


def validate_schema(engine, connection, *, allow_initialize=False):
    database = connection.scalar(text('SELECT DATABASE()'))
    if not database or database != engine.url.database:
        raise RuntimeError('连接未选择显式配置的 MyAIAgent 系统库')
    inspector = inspect(connection)
    tables = set(inspector.get_table_names()) | set(inspector.get_view_names())
    if any(name.lower().startswith('jxai_') for name in tables):
        raise RuntimeError(f'系统库 {database!r} 存在原项目表，已拒绝结构写入')
    if MARKER not in tables:
        if tables or not allow_initialize:
            raise RuntimeError(f'系统库 {database!r} 归属未确认。请为 MyAIAgent 提供独立空库')
        connection.exec_driver_sql(
            'CREATE TABLE myai_installation (id INT PRIMARY KEY, '
            'owner VARCHAR(32) NOT NULL, schema_version INT NOT NULL) ENGINE=InnoDB'
        )
    elif {column['name'] for column in inspector.get_columns(MARKER)} != {'id', 'owner', 'schema_version'}:
        raise RuntimeError(f'系统库 {database!r} 的安装标记结构异常')

    rows = connection.execute(text('SELECT id, owner, schema_version FROM myai_installation')).all()
    if not rows and allow_initialize and tables <= {MARKER}:
        connection.execute(
            text('INSERT INTO myai_installation (id, owner, schema_version) VALUES (1, :owner, 0)'),
            {'owner': OWNER},
        )
        connection.commit()
        return 0

    if len(rows) != 1 or rows[0][0] != 1 or rows[0][1] != OWNER:
        raise RuntimeError(f'系统库 {database!r} 的 MyAIAgent 安装标记无效')
    version = rows[0][2]
    if version not in (0, 1, 2, SCHEMA_VERSION):
        raise RuntimeError(f'系统库 {database!r} 的结构版本 {version} 不受支持')
    if not allow_initialize and version != SCHEMA_VERSION:
        raise RuntimeError(f'系统库 {database!r} 尚未完成初始化')
    return version
