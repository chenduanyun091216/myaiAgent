"""Summarize parser decisions without logging documents or upload metadata."""

from collections import Counter


_STRATEGY_LABELS = {
    "hierarchical": "按 Markdown 标题层级切片",
    "plain_hierarchical": "按文本标题层级切片",
    "python_ast": "按 Python 语法结构切片",
    "code_declaration": "按代码声明切片",
    "json_object": "按 JSON 对象切片",
    "markup_structure": "按标记结构切片",
    "pdf_paragraph": "按 PDF 段落切片",
    "paragraph": "按正文段落切片",
    "table_group": "按表格行组切片",
    "table_row": "按表格行切片",
    "slide": "按幻灯片切片",
    "unspecified": "切片方式未标注",
}


def describe_chunking(strategies, warnings, token_parts, parent_count):
    methods = "、".join(
        f"{_STRATEGY_LABELS.get(strategy, _STRATEGY_LABELS['unspecified'])} {count} 片"
        for strategy, count in strategies.items()
    ) or "无片段"
    return (f"切片方式：{methods}，降级标记 {warnings} 片，"
            f"Token 超限二次拆分 {token_parts} 片，父块 {parent_count} 个")


def chunk_diagnostics(records):
    strategies = Counter()
    warnings = token_parts = 0
    for record in records:
        metadata = record.get("metadata") or {}
        strategy = metadata.get("chunk_strategy")
        strategies[strategy if isinstance(strategy, str) and strategy in _STRATEGY_LABELS else "unspecified"] += 1
        warnings += bool(metadata.get("chunk_warning"))
        token_parts += bool(metadata.get("token_part"))
    return dict(sorted(strategies.items())), warnings, token_parts
