"""Bounded, deterministic query planning for explicit comparisons."""

import re
from datetime import date

_COMPARISON = re.compile(r"^(?:请)?(?:比较|对比)\s*(.{1,80}?)\s*(?:与|和|、|\s+vs\.?\s+)\s*(.{1,80}?)\s*[？?]?$", re.I)

_IMPLICIT_COMPARISON = re.compile(
    r"^(.{1,80}?)\s*(?:与|和|\s+vs\.?\s+)\s*(.{1,80}?)"
    r"(?:有什么区别|有何区别|的区别|的差异|有哪些不同)[？?]?$", re.I,
)


def comparison_targets(question):
    text = str(question or "").strip()
    comparison = _COMPARISON.fullmatch(text) or _IMPLICIT_COMPARISON.fullmatch(text)
    if comparison is None:
        return ()
    left, right = (target.strip() for target in comparison.groups())
    right = re.sub(r"(?:有什么区别|有何区别|的区别|的差异|有哪些不同)$", "", right).strip()
    return (left, right) if left and right and left != right else ()


def plan_comparison_queries(question, rewritten_variants):
    """Keep the original query and add two targets for simple comparisons."""
    variants = list(rewritten_variants or ())[:4]
    targets = comparison_targets(question)
    if not targets:
        return variants, "rewrite" if variants else "hybrid"
    return list(dict.fromkeys([*targets, *variants]))[:4], "comparison"


def comparison_evidence(targets, hits):
    """Identify target anchors in selected evidence, without treating vector rank as proof."""
    coverage = []
    for target in targets:
        codes = re.findall(r"[A-Za-z]+[-_]?[0-9]+[A-Za-z0-9_-]*", target)
        anchor = target.casefold().strip()
        numbers = []
        for number, hit in enumerate(hits, 1):
            metadata = hit.get("metadata") or {}
            text = " ".join(str(value or "") for value in (
                hit.get("document"), metadata.get("title"), metadata.get("source_file"),
                metadata.get("equipment_model"),
            )).casefold()
            if codes:
                found = all(re.search(r"(?<![a-z0-9])" + re.escape(code.casefold()) + r"(?![a-z0-9])", text)
                            for code in codes)
            else:
                found = anchor in text
            if found:
                numbers.append(number)
        coverage.append(numbers)
    return coverage


_FILTER = re.compile(r"\[(部门|设备型号|型号|文档类型|生效年份|生效日期)=([^\[\]]{1,80})\]")
_FILTER_FIELDS = {"部门": "department", "设备型号": "equipment_model", "型号": "equipment_model",
                  "文档类型": "doc_type", "生效年份": "effective_year", "生效日期": "effective_date"}
_LABELED_FILTER = re.compile(
    r"(部门|设备型号|型号|文档类型|生效年份|生效日期)\s*(?:为|是|：|:)\s*([\w-]{1,32}?)(?=[，。；、,;？?\s]|$)"
)
_EFFECTIVE_YEAR = re.compile(r"(?<![0-9])([0-9]{4})\s*年(?:起)?生效")
_EFFECTIVE_DATE = re.compile(r"(?<![0-9])([0-9]{4})年([0-9]{1,2})月([0-9]{1,2})日(?:起)?生效")


def _date_value(value):
    parts = re.fullmatch(r"([0-9]{4})[-年]([0-9]{1,2})[-月]([0-9]{1,2})日?", str(value or ""))
    if not parts:
        raise ValueError("无效生效日期")
    return date(*(int(part) for part in parts.groups())).isoformat()


def explicit_filters(question):
    filters = {}
    text = str(question or "")
    conditions = _FILTER.findall(text)
    prose = _FILTER.sub("", text)
    conditions.extend(_LABELED_FILTER.findall(prose))
    conditions.extend(("生效年份", year) for year in _EFFECTIVE_YEAR.findall(prose))
    conditions.extend(("生效日期", "-".join(parts)) for parts in _EFFECTIVE_DATE.findall(prose))
    for label, value in conditions:
        field, value = _FILTER_FIELDS[label], value.strip()
        if not value or (field == "effective_year" and not re.fullmatch(r"[0-9]{4}", value)):
            raise ValueError("无效知识筛选条件")
        if field == "effective_date":
            value = _date_value(value)
        if field in filters and filters[field] != value:
            raise ValueError("知识筛选条件冲突")
        filters[field] = value
    if "effective_date" in filters and "effective_year" in filters:
        if filters["effective_date"][:4] != filters["effective_year"]:
            raise ValueError("知识筛选条件冲突")
    return filters


def matches_filters(metadata, filters):
    metadata = metadata if isinstance(metadata, dict) else {}
    for field, expected in filters.items():
        actual = metadata.get(field)
        if actual is None:
            actual = next((metadata[label] for label, key in _FILTER_FIELDS.items()
                           if key == field and label in metadata), None)
        if field == "effective_date":
            try:
                actual = _date_value(actual)
            except ValueError:
                return False
        if field == "effective_year" and actual is None:
            match = re.fullmatch(r"([0-9]{4})-[0-9]{2}-[0-9]{2}", str(metadata.get("effective_date") or metadata.get("生效日期") or ""))
            actual = match.group(1) if match else None
        if str(actual) != expected:
            return False
    return True


def chroma_business_filter(filters):
    """Push down predicates whose string and legacy alias semantics are preserved."""
    clauses = []
    for field, value in filters.items():
        if field in {"effective_year", "effective_date"} or value in {"True", "False"}:
            continue
        try:
            float(value)
        except ValueError:
            fields = [field, *(label for label, key in _FILTER_FIELDS.items() if key == field)]
            alternatives = [{key: value} for key in fields]
            clauses.append({"$or": alternatives})
    if len(clauses) > 1:
        return {"$and": clauses}
    return clauses[0] if clauses else None


_EXACT_IDENTIFIER = re.compile(r"(?<![A-Za-z0-9_-])[A-Za-z]+[-_]?[0-9]+[A-Za-z0-9_-]*(?![A-Za-z0-9_-])")


def exact_query_anchors(question):
    return list(dict.fromkeys(match.group().casefold() for match in _EXACT_IDENTIFIER.finditer(question)))


def strip_explicit_filters(question):
    text = _FILTER.sub("", str(question or ""))
    text = _LABELED_FILTER.sub("", text)
    return _EFFECTIVE_YEAR.sub("", _EFFECTIVE_DATE.sub("", text)).strip(" ，。；、,;")

def matches_query_anchor(text, anchor):
    if anchor.isascii():
        return bool(re.search(r"(?<![A-Za-z0-9_-])" + re.escape(anchor) + r"(?![A-Za-z0-9_-])", text, re.I))
    return anchor in text


def concise_followup(question, used_queries):
    query = strip_explicit_filters(question)
    query = re.sub(r"^(?:麻烦|能否|请问|请帮我|帮我|请)\s*", "", query)
    query = re.sub(r"(?:是什么|怎么处理|怎么办|可以吗)[？?。]?$", "", query).strip(" ？?。")
    return query if len(query) >= 2 and query not in used_queries else None
