"""Prompt context assembly and answer classification for chat retrieval."""

import re

from config import config
from models.rag.evidence import evidence_window

RAG_NO_ANSWER_TOKEN = "__RAG_NO_ANSWER__"

def _answer_question_context(question, standalone_query=None):
    current = str(question or "").strip()
    standalone = str(standalone_query or "").strip()
    if standalone and standalone != current:
        return f"【当前问题】\n{current}\n\n【指代补全后的独立问题】\n{standalone}"
    return f"【当前问题】\n{current}"


def build_sql_question(question, standalone_query=None, intent=None):
    """构造 SQL 输入；只带当前问题和受控改写，不带原始会话历史。"""
    context = _answer_question_context(question, standalone_query)
    sql_scope = ""
    if intent == "hybrid":
        sql_scope = (
            "\n\n【SQL职责】这是复合问题；只回答其中可由数据库验证的数量、名单、状态、时间或明细，"
            "忽略制度、流程、定义和解释类部分，不要为了回答知识问题扩大查询范围。"
        )
    if "【指代补全后的独立问题】" not in context:
        return str(question or "").strip() + sql_scope
    return (
        context
        + "\n\n【约束】当前问题中明确出现的实体、时间、数字、指标和过滤条件优先；"
        "独立问题只能补充当前问题省略的信息，不得覆盖当前问题。"
        + sql_scope
    )


def _build_rag_lines(hits):
    remaining = max(1, int(config.RAG_LLM_MAX_CHARS))
    lines = []
    candidates = [hit for hit in hits or [] if str(hit.get("document") or "").strip()]
    for i, hit in enumerate(candidates, 1):
        if remaining <= 0:
            break
        candidates_left = len(candidates) - i + 1
        excerpt, _, _ = evidence_window(hit, max(1, remaining // candidates_left))
        excerpt = excerpt.strip()
        lines.append(f"{i}. {excerpt}")
        remaining -= len(excerpt)
    return lines


def build_rag_references(hits):
    """构造有界展示引用；保留来源定位信息，不持久化完整长文档。"""
    max_chars = max(1, int(config.RAG_REFERENCE_MAX_CHARS))
    references = []
    for hit in hits or []:
        document, _, _ = evidence_window(hit, max_chars)
        document = document.strip()
        if not document:
            continue
        metadata = hit.get("metadata") if isinstance(hit.get("metadata"), dict) else {}
        reference = {
            "id": str(hit.get("id") or ""),
            "document": document,
        }
        if hit.get("collection"):
            reference["collection"] = str(hit["collection"])
        source = metadata.get("source_file") or metadata.get("source")
        if source:
            reference["source"] = str(source)
        file_id = metadata.get('file_id')
        item_id = metadata.get('item_id')
        source_file_id = metadata.get('source_file_id')
        valid_id = lambda value: isinstance(value, str) and re.fullmatch(r'[0-9a-f]{32}', value) is not None
        if valid_id(item_id) and valid_id(file_id):
            reference['preview_url'] = f'/myai/apijson/manager/knowledge/{item_id}/file?file_id={file_id}&inline=true'
        elif metadata.get('source_managed') and valid_id(source_file_id):
            reference['preview_url'] = f'/myai/manager/files/{source_file_id}/preview'
        if metadata.get("page") is not None:
            reference["page"] = metadata["page"]
        if metadata.get("hierarchy_path"):
            reference["hierarchy_path"] = str(metadata["hierarchy_path"])
        for field in ("revision", "page_start", "page_end", "slide_number", "table_number", "sheet_name", "row_start", "row_end"):
            if metadata.get(field) is not None:
                reference[field] = metadata[field]
        if hit.get("rerank_score") is not None:
            reference["rerank_score"] = float(hit["rerank_score"])
        if hit.get("score") is not None:
            reference["score"] = float(hit["score"])
        references.append(reference)
    return references


def build_combined_content(question, sql_answer=None, hits=None, standalone_query=None):
    """把数据库查询结果与向量检索命中合并为发给 LLM 的 user content（不落记忆）。

    哪一方无结果就不放入；两边都无时返回 None（调用方应走普通对话）。
    向量命中已由 retrieve_documents 按 rag_llm_top_n 做最终预算控制。
    """
    parts = []
    if sql_answer:
        parts.append("【数据库查询结果】\n" + str(sql_answer).strip())
    if hits:
        rag_lines = _build_rag_lines(hits)
        parts.append("【向量知识检索】\n" + "\n".join(rag_lines))
    if not parts:
        return None
    return (
        "\n\n".join(parts)
        + "\n\n" + _answer_question_context(question, standalone_query)
        + "\n\n【要求】请仅根据上述参考信息回答用户问题，把查到的内容直接总结呈现，"
        + "不要提及【数据库查询结果】/【向量知识检索】这些来源标签，也不要复述检索过程；"
        + "回答中不得出现任何数据库表名、字段名、SQL 语句等数据库相关信息，只围绕数据值本身组织语言；"
        + "若参考信息已是结构化 Markdown（如 | 项目 | 值 | 表格、分节标题、项目符号列表），"
        + "请在回答中原样保留其结构化呈现（表格、小标题、列表），不要改写成无结构的纯文本段落；"
        + "即使某部分参考信息不完整或与问题无关，也不要说明「数据库未查到、向量库未命中、未找到相关记录」之类的话，"
        + "只围绕可用的参考信息组织回答；若确实没有任何可用信息，只输出 "
        + RAG_NO_ANSWER_TOKEN + "，不要附加说明。"
    )


def build_rag_content(question, hits, standalone_query=None):
    """构建仅供 LLM 解释向量知识的上下文，SQL 事实由服务端保留。"""
    rag_lines = _build_rag_lines(hits)
    if not rag_lines:
        return None
    return (
        "【向量知识检索】\n" + "\n".join(rag_lines)
        + "\n\n" + _answer_question_context(question, standalone_query)
        + "\n\n【呈现】不要提及检索过程、数据库、SQL、表名或字段名。"
        + "直接写出资料支持的事实及适用范围。资料无法支持任何实质答案时，只输出 "
        + RAG_NO_ANSWER_TOKEN + "，不要输出道歉、无法回答或未命中说明。"
    )


def combine_sql_and_rag_answer(sql_answer, rag_answer):
    """服务端保留 SQL 事实，仅追加 LLM 基于 RAG 的知识说明。"""
    sql_answer = str(sql_answer or "").strip()
    rag_answer = str(rag_answer or "").strip()
    # SQL 已经提供事实时，RAG 的“未找到/未查到”只是该分支的空结果，
    # 不能作为独立的知识说明展示，更不能覆盖或稀释 SQL 事实。
    if not rag_answer or (sql_answer and is_rag_no_answer(rag_answer)):
        return sql_answer
    return f"{sql_answer}\n\n### 知识说明\n{rag_answer}"


# ─────────────── SQL 查询分支 ───────────────

# SQL agent 返回"未找到/无记录"类结果时视为无数据（交给向量检索兜底）
# 鲁棒性设计：不依赖单一固定文案——模型遵循 SYSTEM_PROMPT 时输出规范句式
# 「未查询到任何数据」；其余情况用「通用空结果判断（空表格/无有效内容）+
# 否定词启发式」兜底，避免换模型/换问法后判断失效。
_NO_RESULT_RE = re.compile(
    r"未查询到任何数据|未查询到|未找到|没有找到|没有查到|查不到|找不到|无相关|"
    r"没有任何记录|无任何记录|暂无|无结果|结果为空|查无|没有数据|不存在|"
    r"无法提供关于|无法查询|未涉及.*相关内容",
    re.IGNORECASE,
)
_HAS_RESULT_RE = re.compile(
    r"(?:共\s*(?:查到|查询到)?|查到|查询到|命中)\s*\*{0,2}\d+|"
    r"\d+\s*(?:人|条|个|行|户|次|项|名|万元|元|%|％)",
    re.IGNORECASE,
)
# 只匹配整句拒答，保留可信答案及其业务口径说明。
_RAG_MATERIAL = r"(?:提供|所给|现有|已有|当前|上述)的?(?:知识库|知识|资料|文档|数据|信息|证据)"
_RAG_CANNOT_ANSWER = r"(?:无法|不能|没法)回答[^，,]*"
_RAG_LEGACY_REFUSAL_RE = re.compile(
    r"(?:证据|信息)不足(?:以回答[^，,]*)?|"
    rf"(?:(?:根据|基于){_RAG_MATERIAL}[，,]\s*)?(?:我(?:们)?)?(?:暂时|目前)?{_RAG_CANNOT_ANSWER}|"
    rf"根据{_RAG_MATERIAL}[，,]\s*无法(?:查询[^，,]+|确认[^，,]+(?:[，,]\s*也未提供[^，,]+)?)|"
    rf"{_RAG_MATERIAL}(?:均为|仅包含|只包含)[^，,]+[，,]\s*(?:没有|缺少|不含)[^，,]+[，,]\s*{_RAG_CANNOT_ANSWER}|"
    rf"(?:(?:根据|基于){_RAG_MATERIAL}[，,]\s*|(?:目前)?{_RAG_MATERIAL}(?:中|里)?)(?:不足以回答[^，,]*|"
    rf"(?:并?未|没有|缺少|缺乏)(?:[^，,]+[，,]\s*(?:(?:因此|所以)[，,]?\s*)?{_RAG_CANNOT_ANSWER}|"
    rf"(?:相关|可用|足够的)(?:资料|数据|信息|证据)))|"
    rf"(?:根据{_RAG_MATERIAL}[，,]\s*)?(?:目前|暂时)?(?:尚未|未(?:能)?|没有|没)(?:查询|检索|查|找)到"
    rf"(?:[^，,]*(?:相关|可用|匹配的)(?:资料|文档|信息|证据|内容|记录)[^，,]*|[^，,]+[，,]\s*{_RAG_CANNOT_ANSWER})|"
    r"(?:暂无|无|没有)(?:相关|可用)(?:资料|数据|信息|证据|内容)"
)


def _markdown_table_data_rows(text):
    """统计 markdown 表格中的真实数据行数（排除表头行与 |---| 分隔行）。"""
    lines = [line.strip() for line in str(text or "").splitlines()]
    rows = 0
    for i, line in enumerate(lines):
        if not line.startswith("|"):
            continue
        # 分隔行（| :--- | --- | 等）与表头行（其后紧跟分隔行）都不算数据行
        if re.fullmatch(r"\|[\s:\-|]+\|", line):
            continue
        next_line = lines[i + 1] if i + 1 < len(lines) else ""
        if re.fullmatch(r"\|[\s:\-|]+\|", next_line):
            continue
        if any(cell.strip() for cell in line.strip("|").split("|")):
            rows += 1
    return rows


def _is_no_result_answer(answer):
    """判断 SQL agent 回答是否实际"无数据"（多信号，不依赖单一固定文案）：

    1) 空回答或无任何有效内容（去 markdown 后无中文/数字/字母）；
    2) markdown 表格只有表头/分隔行、无数据行（空表格）；
    3) 规范句式或否定词启发式（短文本 + 否定词，兜底）。

    局限：纯文本否定句（如"未找到 A，但 B 存在"）仍可能误判，主要靠
    SYSTEM_PROMPT 的规范句式收敛减少此类情况。
    """
    text = str(answer or "").strip()
    if not text:
        return True
    stripped = re.sub(r"[#*`|>\[\]()\-]", "", text).strip()
    if not re.search(r"[\u4e00-\u9fffA-Za-z0-9]", stripped or ""):
        return True  # 无任何有效内容（空/纯标点/纯表格符）
    table_rows = _markdown_table_data_rows(text) if "|" in text else 0
    if table_rows > 0:
        return False  # 已有有效 SQL 表格，不能因局部否定句触发 RAG fallback
    if "|" in text and table_rows == 0:
        return True  # 有表格但无数据行
    if _HAS_RESULT_RE.search(stripped):
        return False  # 已有明确命中数量/业务数字，不能把局部未查到当整体无结果
    return 0 < len(stripped) <= 300 and bool(_NO_RESULT_RE.search(stripped))


def is_rag_no_answer(answer):
    """识别 RAG 成稿的内部拒答；该结果只用于合并层，不直接展示给用户。"""
    text = re.sub(r"(?m)^#{1,6}[ \t]*(?:知识说明|相关说明|检索结果|说明|回答|结论)[ \t]*$", "", str(answer or ""))
    text = text.strip().strip("`*").lstrip()
    text = re.sub(r"^(?:很?抱歉|很?遗憾|对不起)[*`，,。！!：:\s]*", "", text)
    if text.startswith(RAG_NO_ANSWER_TOKEN):
        return True
    sentences = (part.strip(" \t`*>-？?.") for part in re.split(r"[。！!；;\n]+", text))
    return all(_RAG_LEGACY_REFUSAL_RE.fullmatch(part) for part in sentences if re.search(r"\w", part))




