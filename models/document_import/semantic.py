"""Semantic sectioning strategies for imported documents."""

import ast
import html
import json
import re
from pathlib import PurePath

from langchain_text_splitters import MarkdownHeaderTextSplitter, RecursiveCharacterTextSplitter

from models.exceptions import InvalidRequestException

TEXT_EXTENSIONS = {".md", ".markdown", ".txt", ".csv", ".json", ".log", ".xml", ".html", ".css", ".js", ".py", ".java", ".go", ".rs"}
CHUNK_SIZE = 512
CHUNK_OVERLAP = 25


def _text(value):
    return "" if value is None else str(value).strip()


def _recursive_chunks(text, size=CHUNK_SIZE, overlap=CHUNK_OVERLAP):
    text = str(text or "").strip()
    if not text:
        return []
    splitter = RecursiveCharacterTextSplitter(
        chunk_size=size,
        chunk_overlap=overlap,
        length_function=len,
        keep_separator="end",
        separators=["\n\n", "\n", "。", "．", ".", "！", "!", "？", "?", "；", ";", "，", "、", ",", " ", ""],
    )
    return splitter.split_text(text)


def _markdown_sections(text):
    parts = re.split(r"(?m)(?=^#{1,6}\s+)", text)
    return [part.strip() for part in parts if part.strip()]


def _markdown_sections_with_paths(text):
    """按 Markdown/Word 标题层级切分，并为每段保留完整标题路径。"""
    header_keys = [f"header_{level}" for level in range(1, 7)]
    splitter = MarkdownHeaderTextSplitter(
        [("#" * level, header_keys[level - 1]) for level in range(1, 7)],
        strip_headers=False,
    )
    return [
        (
            document.page_content.replace("  \n", "\n").strip(),
            " > ".join(document.metadata[key] for key in header_keys if document.metadata.get(key)),
        )
        for document in splitter.split_text(text)
        if document.page_content.strip()
    ]


def _plain_sections_with_paths(text):
    """按纯文本中的中文/数字标题分段，并保留章节路径。"""
    sections = []
    stack = []
    current = []

    def flush():
        content = "\n".join(current).strip()
        if not content:
            return
        sections.append((content, " > ".join(title for _, title in stack)))

    for raw_line in str(text or "").splitlines():
        line = raw_line.strip()
        if not line:
            if current and current[-1] != "":
                current.append("")
            continue
        if _is_heading(line):
            if current:
                flush()
            current = [line]
            level = _heading_level(line)
            title = line
            stack[:] = [(item_level, item_title) for item_level, item_title in stack if item_level < level]
            stack.append((level, title))
        else:
            current.append(line)
    flush()
    return sections


def _adaptive_merge_sections(sections, size=CHUNK_SIZE, overlap=CHUNK_OVERLAP):
    """Merge a hierarchy while it fits; otherwise split at the next child level."""
    if not sections:
        return []

    def parts(path):
        return tuple(path.split(" > ")) if path else ()

    def render(items):
        return "\n\n".join(item[0] for item in items if item[0].strip())

    def path_text(prefix):
        return " > ".join(prefix)

    def walk(items, prefix):
        own = [item for item in items if parts(item[1]) == prefix]
        children = []
        seen = set()
        for item in items:
            item_parts = parts(item[1])
            if len(item_parts) <= len(prefix) or item_parts[:len(prefix)] != prefix:
                continue
            child = item_parts[:len(prefix) + 1]
            if child not in seen:
                seen.add(child)
                children.append(child)
        combined_text = render(items)
        if len(combined_text) <= size:
            return [(combined_text, path_text(prefix))]
        results = []
        if own:
            for chunk in _recursive_chunks(render(own), size, overlap):
                results.append((chunk, path_text(prefix)))
        if not children:
            return results
        for child in children:
            child_items = [item for item in items if parts(item[1])[:len(child)] == child]
            results.extend(walk(child_items, child))
        return results

    result = []
    index = 0
    while index < len(sections):
        path = parts(sections[index][1])
        root = path[:1]
        group = []
        while index < len(sections) and parts(sections[index][1])[:1] == root:
            group.append(sections[index])
            index += 1
        result.extend(walk(group, root))
    return result


def _code_sections(text):
    pattern = r"(?m)(?=^(?:async\s+def|def|class|func|type|interface|struct|fn|public\s+(?:class|interface|static)|private\s+)\b)"
    parts = re.split(pattern, text)
    return [part.strip() for part in parts if part.strip()]


def _python_ast_sections(text):
    """Python 以 class/function 的 AST 节点为边界，语法不完整时安全回退。"""
    try:
        tree = ast.parse(text)
    except SyntaxError:
        return _code_sections(text)
    lines = text.splitlines()
    definition_nodes = [node for node in tree.body if isinstance(node, (ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef))]
    first_definition = min((node.lineno for node in definition_nodes), default=1)
    preamble = "\n".join(lines[:first_definition - 1]).strip()
    sections = []
    for node in definition_nodes:
        if getattr(node, "end_lineno", None):
            definition = "\n".join(lines[node.lineno - 1:node.end_lineno]).strip()
            sections.append(f"{preamble}\n\n{definition}".strip())
    return sections or _code_sections(text)


def _markup_sections(text):
    text = re.sub(r"(?is)<(script|style)\b[^>]*>.*?</\1>", "", text)
    text = re.sub(
        r"(?is)<h[1-6]\b[^>]*>(.*?)</h[1-6]>",
        lambda match: "\n\n# " + re.sub(r"(?s)<[^>]+>", "", match.group(1)).strip() + "\n\n",
        text,
    )
    text = re.sub(r"(?i)</?(?:h[1-6]|p|div|section|article|li|tr|br)\b[^>]*>", "\n\n", text)
    text = re.sub(r"(?s)<[^>]+>", "", text)
    return [html.unescape(part).strip() for part in re.split(r"\n\s*\n", text) if part.strip()]


def _json_sections(text):
    try:
        value = json.loads(text)
    except json.JSONDecodeError:
        return []
    if isinstance(value, list):
        return [json.dumps(item, ensure_ascii=False, indent=2) for item in value]
    return [json.dumps(value, ensure_ascii=False, indent=2)]


def _detect_strategy(filename, text):
    suffix = PurePath(filename or "").suffix.lower()
    sample = str(text or "")
    if _has_markdown_heading(sample):
        return "hierarchical"
    if suffix == ".py":
        return "python_ast"
    if suffix in {".js", ".java", ".go", ".rs", ".css"} or re.search(r"(?m)^(?:async\s+def|def|class|func|fn)\s+", sample):
        return "code_declaration"
    if suffix == ".json":
        return "json_object"
    if suffix in {".html", ".xml"}:
        return "markup_structure"
    if suffix == ".pdf":
        return "pdf_paragraph"
    if suffix in {".md", ".markdown", ".docx", ".txt"} and any(
        _is_heading(line) for line in sample.splitlines()
    ):
        return "plain_hierarchical"
    return "paragraph"


_HEADING_RE = re.compile(
    r"^(?:#{1,6}\s+.+|第[\d一二三四五六七八九十百千]+[编篇部分章节条款项].*|"
    r"[一二三四五六七八九十百千]+[、.．]\s*\S.*|（[一二三四五六七八九十百千]+）\s*\S.*|"
    r"\d+(?:[.．、]\d+)*[.．、]?\s*\S.*|[（(]\d+[）)]\s*\S.*)$"
)


def _has_markdown_heading(text):
    fenced = False
    fence = ""
    for line in str(text or "").splitlines():
        marker = re.match(r"^\s*(```|~~~)", line)
        if marker:
            if not fenced:
                fenced = True
                fence = marker.group(1)
            elif marker.group(1) == fence:
                fenced = False
            continue
        if not fenced and re.match(r"^#{1,6}\s+", line):
            return True
    return False


def _heading_level(heading):
    value = heading.strip()
    numeric = re.match(r"^(\d+(?:[.．、]\d+)*)[.．、]?\s*", value)
    if numeric:
        return len(re.findall(r"\d+", numeric.group(1)))
    chinese = re.match(r"^第[\d一二三四五六七八九十百千]+([编篇部分章节条款项])", value)
    if chinese:
        return {"编": 1, "篇": 1, "部": 1, "分": 1, "章": 1,
                "节": 2, "条": 3, "款": 4, "项": 5}[chinese.group(1)]
    if re.match(r"^（[一二三四五六七八九十百千]+）", value):
        return 2
    if re.match(r"^[（(]\d+[）)]", value):
        return 3
    return 1


def _is_heading(section):
    """识别独立标题；正文中的编号句子不能被误当成标题。"""
    value = section.strip()
    if ("\n" in section or len(section) > 80 or not _HEADING_RE.fullmatch(value)
            or re.search(r"(?:\.{2,}|…{2,}|·{2,})\s*\d*\s*$", value)):
        return False
    return not re.search(r"[。！？；;：:]\s*$", value)


def _paragraph_sections(text):
    return [part.strip() for part in re.split(r"\n\s*\n", text) if part.strip()]


def _contains_only_headings(text):
    lines = [line.strip() for line in str(text or "").splitlines() if line.strip()]
    return bool(lines) and all(_is_heading(line) for line in lines)


def _attach_heading_content(sections):
    """标题与其后的全部正文作为一个语义单元，绝不单独入库。"""
    result = []
    heading_lines = []
    current = []
    for section in sections:
        if _is_heading(section):
            if current:
                result.append("\n\n".join(current))
                current = []
            heading_lines.append(section)
            continue
        if heading_lines:
            current = [*heading_lines, section]
            heading_lines = []
        elif current:
            current.append(section)
        else:
            result.append(section)
    if current:
        result.append("\n\n".join(current))
    return result


def _semantic_sections(text, filename=""):
    """按文件结构先分段；长度限制仅用于拆开过长的语义段。"""
    text = str(text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    if not text:
        return []
    strategy = _detect_strategy(filename, text)
    if strategy == "hierarchical":
        sections = _markdown_sections(text)
    elif strategy == "python_ast":
        sections = _python_ast_sections(text)
    elif strategy == "code_declaration":
        sections = _code_sections(text)
    elif strategy == "json_object":
        sections = _json_sections(text)
    elif strategy == "markup_structure":
        sections = _markup_sections(text)
    else:
        sections = _paragraph_sections(text)
    return _attach_heading_content(sections) or ([] if any(_is_heading(section) for section in sections) else [text])


def split_records(text, size=CHUNK_SIZE, overlap=CHUNK_OVERLAP, filename=""):
    """策略路由后的分块结果，附带可追溯的策略与层级元数据。"""
    normalized = str(text or "").replace("\r\n", "\n").replace("\r", "\n").strip()
    strategy = _detect_strategy(filename, normalized)
    if strategy == "hierarchical":
        sections = _markdown_sections_with_paths(normalized)
    elif strategy == "pdf_paragraph":
        hierarchical_sections = _plain_sections_with_paths(normalized)
        sections = hierarchical_sections if any(path for _, path in hierarchical_sections) else [
            (section, "") for section in _paragraph_sections(normalized)
        ]
    elif strategy == "plain_hierarchical":
        sections = _plain_sections_with_paths(normalized)
    elif strategy == "paragraph":
        sections = [(section, "") for section in _paragraph_sections(normalized)]
    else:
        sections = [(section, "") for section in _semantic_sections(normalized, filename)]
    if strategy in {"hierarchical", "plain_hierarchical"} or (
        strategy == "pdf_paragraph" and any(path for _, path in sections)
    ):
        sections = _adaptive_merge_sections(sections, size, overlap)
    chunks = []
    for section, hierarchy_path in sections:
        for chunk in ([section] if len(section) <= size else _recursive_chunks(section, size, overlap)):
            if _contains_only_headings(chunk):
                continue
            metadata = {"chunk_strategy": strategy}
            if hierarchy_path:
                metadata["hierarchy_path"] = hierarchy_path
            chunks.append({"document": chunk, "metadata": metadata})
    return chunks

