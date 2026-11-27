"""Render bounded model-provided content into documents, without executing markup."""

import csv
import io
import json
import re
from html import escape
from functools import lru_cache
from pathlib import Path


@lru_cache(maxsize=1)
def _pdf_font_name():
    from reportlab.pdfbase import pdfmetrics
    from reportlab.pdfbase.ttfonts import TTFont

    path = Path(__file__).resolve().parents[2] / 'static/manager/shared/fonts/NotoSansSC-Regular.ttf'
    if not path.is_file():
        raise ValueError('PDF 中文字体缺失，请部署 NotoSansSC-Regular.ttf 字体资源')
    name = 'AgentStudioCJK'
    pdfmetrics.registerFont(TTFont(name, str(path)))
    return name


def bounded_text(value):
    if not isinstance(value, str) or len(value) > 100000:
        raise ValueError("输入必须为不超过 100000 个字符的文本")
    return value


def table_rows(payload):
    rows = json.loads(bounded_text(payload))
    if not isinstance(rows, list) or not rows or len(rows) > 5000:
        raise ValueError("表格必须为 1 到 5000 行的 JSON 数组")
    if all(isinstance(row, dict) for row in rows):
        headers = list(dict.fromkeys(key for row in rows for key in row))
        if len(headers) > 100:
            raise ValueError("表格最多 100 列")
        rows = [headers] + [[row.get(key, "") for key in headers] for row in rows]
    if not all(isinstance(row, list) and len(row) <= 100 for row in rows):
        raise ValueError("表格每行必须为数组，且最多 100 列")
    return [[json.dumps(cell, ensure_ascii=False) if isinstance(cell, (dict, list))
             else "" if cell is None else cell for cell in row] for row in rows]


def render_document(content, format):
    bounded_text(content)
    if not content.strip():
        raise ValueError("文档内容不能为空")
    lines = content.splitlines()
    if len(lines) > 5000:
        raise ValueError("文档最多 5000 行")
    fmt = str(format).lower()
    if fmt in {"md", "markdown"}:
        return content.encode("utf-8")
    stream = io.BytesIO()
    if fmt in {"docx", "word"}:
        from docx import Document
        from docx.oxml.ns import qn
        from docx.shared import Pt

        document = Document()
        normal = document.styles["Normal"]
        normal.font.size = Pt(11)
        normal.font.name = "Calibri"
        normal.element.get_or_add_rPr().rFonts.set(qn('w:eastAsia'), '宋体')
        normal.paragraph_format.space_after = Pt(4)
        for line in lines:
            heading = re.match(r"^(#{1,6})\s+(.+)$", line)
            if heading:
                document.add_heading(heading[2], level=len(heading[1]))
            elif line.startswith(("- ", "* ")):
                document.add_paragraph(line[2:], style="List Bullet")
            else:
                document.add_paragraph(line)
        document.save(stream)
    elif fmt == "pdf":
        from reportlab.lib.pagesizes import A4
        from reportlab.lib.styles import ParagraphStyle
        from reportlab.lib.units import mm
        from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

        body = ParagraphStyle("Body", fontName=_pdf_font_name(), fontSize=11, leading=18,
                              wordWrap="CJK", spaceAfter=6)
        story = []
        for line in lines:
            if not line.strip():
                story.append(Spacer(1, 6))
                continue
            heading = re.match(r"^(#{1,6})\s+(.+)$", line)
            style = body
            if heading:
                size = (20, 16, 14, 12, 11, 11)[len(heading[1]) - 1]
                style = ParagraphStyle("Heading", parent=body, fontSize=size, leading=size + 8,
                                       spaceBefore=10, keepWithNext=True)
                line = heading[2]
            elif line.startswith(("- ", "* ")):
                line = "· " + line[2:]
            # Treat all model content as text: no images, links, or external resources.
            story.append(Paragraph(escape(line, quote=False), style))
        document = SimpleDocTemplate(stream, pagesize=A4, leftMargin=18 * mm,
                                     rightMargin=18 * mm, topMargin=18 * mm, bottomMargin=18 * mm)
        document.build(story)
    else:
        raise ValueError("文档格式仅支持 docx、md 或 pdf")
    return stream.getvalue()


def render_spreadsheet(rows_json, format):
    rows = table_rows(rows_json)
    fmt = str(format).lower()
    if fmt == "csv":
        stream = io.StringIO(newline="")
        csv.writer(stream).writerows([
            ["'" + cell if isinstance(cell, str) and cell.lstrip().startswith(("=", "+", "-", "@"))
             else cell for cell in row] for row in rows
        ])
        return stream.getvalue().encode("utf-8-sig")
    if fmt != "xlsx":
        raise ValueError("表格格式仅支持 xlsx 或 csv")
    from openpyxl import Workbook

    workbook = Workbook()
    try:
        sheet = workbook.active
        sheet.title = "数据"
        for row in rows:
            sheet.append(row)
        for row in sheet:
            for cell in row:
                if cell.data_type == "f":
                    cell.data_type = "s"
        sheet.freeze_panes = "A2"
        stream = io.BytesIO()
        workbook.save(stream)
        return stream.getvalue()
    finally:
        workbook.close()
