"""SQL preparation for workflow database nodes; values remain bound parameters."""
import re

from models.workflow.contracts import WorkflowExecutionError

# Keep semicolons inside strings/identifiers and comments out of statement boundaries.
_TOKEN = re.compile(r"'(?:''|\\.|[^'])*'|\"(?:\"\"|\\.|[^\"])*\"|`(?:``|[^`])*`|--[^\n]*(?:\n|$)|\#[^\n]*(?:\n|$)|/\*[\s\S]*?\*/|;", re.IGNORECASE)
OPERATIONS = {"query", "insert", "update", "delete"}
_MYSQL57_UNSUPPORTED_READ = re.compile(
    r"\bWITH\b|\bOVER\s*\(|\bJSON_TABLE\s*\(|\bLATERAL\s*\(|"
    r"\b(?:INTERSECT|EXCEPT)\s+(?:ALL\s+)?SELECT\b",
    re.IGNORECASE,
)


def split_sql(text):
    text = str(text or "").strip()
    parts, start = [], 0
    for match in _TOKEN.finditer(text):
        token = match.group()
        if token.startswith(('/*!', '/*+')):
            raise WorkflowExecutionError('数据库操作不支持可执行注释或 SQL 提示注释')
        if token == ';':
            parts.append(text[start:match.start()])
            start = match.end()
    parts.append(text[start:])
    return [part.strip() for part in parts if _sql_code(part).strip()]


def _sql_code(text):
    return _TOKEN.sub(lambda match: ';' if match.group() == ';' else ' ', text)


def prepare_database(cfg, params, max_rows):
    database = str(cfg.get('database', 'mysql')).lower()
    operation = str(cfg.get('operation', 'query'))
    if database not in {'mysql'} or operation not in OPERATIONS:
        raise WorkflowExecutionError('数据库或操作类型不支持')
    statements = split_sql(cfg.get('sql', ''))
    if not statements:
        raise WorkflowExecutionError('SQL 不能为空')
    if len(statements) > 100:
        raise WorkflowExecutionError('单个节点最多执行 100 条 SQL')
    expected = list
    if len(statements) == 1:
        parameters = [expected() if params is None or params == [] else params]
    elif params in (None, [], {}):
        parameters = [expected() for _ in statements]
    elif isinstance(params, list) and len(params) == len(statements):
        parameters = params
    else:
        raise WorkflowExecutionError('多条 SQL 的参数必须是与语句顺序对应的参数数组')
    prepared = []
    for sql, values in zip(statements, parameters):
        if not isinstance(values, expected):
            raise WorkflowExecutionError('每条 SQL 参数必须是数组')
        sql = _TOKEN.sub(lambda m: ' ' if m.group().startswith(('--', '#', '/*')) else m.group(), sql).strip()
        code = _sql_code(sql).strip()
        verb = re.match(r'[A-Za-z]+', code)
        verb = verb.group().upper() if verb else ''
        if verb not in ({'SELECT'} if operation == 'query' else {'SELECT', 'INSERT', 'UPDATE', 'DELETE'}):
            raise WorkflowExecutionError('查询模式只允许 SELECT；写入模式只允许 SELECT / INSERT / UPDATE / DELETE')
        if verb == 'SELECT':
            if re.search(r'\b(?:INSERT|UPDATE|DELETE|DROP|ALTER|TRUNCATE|REPLACE|CREATE|GRANT|REVOKE|CALL|LOAD)\b|\bINTO\s+(?:OUTFILE|DUMPFILE)\b|\bFOR\s+UPDATE\b', code, re.I):
                raise WorkflowExecutionError('查询 SQL 必须是只读 SELECT')
            if database == 'mysql' and _MYSQL57_UNSUPPORTED_READ.search(code):
                raise WorkflowExecutionError('MySQL 5.7 查询不支持 CTE、窗口函数、JSON_TABLE、LATERAL、INTERSECT 或 EXCEPT')
            if database == 'mysql' and not re.search(r'\bLIMIT\b', code, re.I):
                sql += f' LIMIT {max_rows}'
        if '{{' in code or '}}' in code:
            raise WorkflowExecutionError('SQL 不支持直接插入模板变量，请通过参数绑定传值')
        prepared.append((sql, tuple(values)))
    return database, operation, prepared
