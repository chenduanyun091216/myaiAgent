"""Shared table scope pattern parsing and matching."""


def parse_scope_pattern(pattern):
    """解析表范围表达式 → ('exact'|'prefix'|'suffix'|'contains', 值)。

    支持写法：``orders*`` 前缀 / ``*orders`` 后缀 / ``*orders*`` 包含 /
    ``orders`` 精确；显式拒绝 ``*`` 全表通配。
    """
    p = (pattern or "").strip()
    if not p:
        return None
    if p == "*":
        raise ValueError("不支持 * 通配全部表，请使用带前缀/后缀的写法，如 orders* / *view")
    if p.startswith("*") and p.endswith("*") and len(p) > 2:
        return ("contains", p[1:-1])
    if p.endswith("*") and len(p) > 1:
        return ("prefix", p[:-1])
    if p.startswith("*") and len(p) > 1:
        return ("suffix", p[1:])
    if "*" in p or "%" in p:
        return ("contains", p.replace("*", "").replace("%", ""))
    return ("exact", p)


def table_matches(table, spec):
    kind, value = spec
    if kind == "exact":
        return table == value
    if kind == "prefix":
        return table.startswith(value)
    if kind == "suffix":
        return table.endswith(value)
    return bool(value) and value in table
