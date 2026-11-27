import os
import sys
import types
from unittest.mock import patch

sys.path.insert(0, os.path.dirname(os.path.dirname(__file__)))

import models.document_import.service as document_import_service
from models.document_import.service import fit_prepared_records_to_token_limit, parse_document, prepare_records, split_records, split_text


def test_markdown_heading_is_a_semantic_document_before_length_fallback():
    chunks = split_text(
        "# 第一章\n\n第一章正文。\n\n# 第二章\n\n第二章正文。",
        size=100,
        overlap=10,
        filename="说明.md",
    )

    assert chunks == ["# 第一章\n第一章正文。", "# 第二章\n第二章正文。"]


def test_chat_image_attachment_uses_ocr_text():
    original = getattr(document_import_service, "recognize_image", None)
    document_import_service.recognize_image = lambda filename, data: {"text": "识别出的图片文字"}
    try:
        assert document_import_service.extract_chat_text("合同页.jpg", b"image") == "识别出的图片文字"
    finally:
        if original is None:
            del document_import_service.recognize_image
        else:
            document_import_service.recognize_image = original


def test_scanned_pdf_pages_are_ocrd_and_merged_in_page_order():
    from models.document_import.formats import _parse_pdf

    class Page:
        def __init__(self, text):
            self.text = text

        def extract_text(self, **_kwargs):
            return self.text

    class Pdf:
        pages = [Page("第一页文字"), Page("  "), Page("第三页文字")]

    with patch("pypdf.PdfReader", return_value=Pdf()), patch(
        "models.ocr.recognize_pdf_pages",
        return_value=[{"page": 2, "text": "第二页扫描文字"}],
    ) as recognize:
        records = _parse_pdf(b"pdf", size=1000, overlap=0, filename="扫描件.pdf", ocr_scanned_pages=True)

    text = "\n".join(record["document"] for record in records)
    assert text.index("第一页文字") < text.index("第二页扫描文字") < text.index("第三页文字")
    recognize.assert_called_once_with(b"pdf", [1])


def test_size_only_splits_an_overlong_semantic_document():
    chunks = split_text("第一句。第二句。第三句。", size=6, overlap=1, filename="说明.txt")

    assert len(chunks) > 1
    assert all(len(chunk) <= 6 for chunk in chunks)


def test_txt_preserves_adjacent_short_paragraphs_as_document_boundaries():
    chunks = split_text("第一段。\n\n第二段。\n\n第三段。", size=100, overlap=10, filename="说明.txt")

    assert chunks == ["第一段。", "第二段。", "第三段。"]


def test_markdown_without_headings_uses_paragraph_boundaries():
    chunks = split_text("第一段。\n\n第二段。", size=100, overlap=10, filename="说明.md")

    assert chunks == ["第一段。", "第二段。"]


def test_heading_after_long_preface_is_still_detected():
    records = split_records(
        ("前" * 20050) + "\n\n# 第一章\n\n正文。",
        size=600,
        overlap=30,
        filename="说明.md",
    )

    chapter = next(record for record in records if "正文" in record["document"])
    assert chapter["metadata"]["hierarchy_path"] == "第一章"


def test_json_array_keeps_each_record_together():
    chunks = split_text('[{"name": "甲"}, {"name": "乙"}]', size=100, overlap=10, filename="数据.json")

    assert len(chunks) == 2
    assert '"甲"' in chunks[0]
    assert '"乙"' in chunks[1]


def test_numbered_heading_keeps_all_following_paragraphs_in_one_document():
    chunks = split_text(
        "6.综合练习项目\n\n第一段正文。\n\n第二段正文。",
        size=100,
        overlap=10,
        filename="课件.pdf",
    )

    assert chunks == ["6.综合练习项目\n\n第一段正文。\n\n第二段正文。"]


def test_pdf_heading_only_page_is_attached_to_the_next_page():
    class FakePage:
        def __init__(self, text):
            self.text = text

        def extract_text(self):
            return self.text

    class FakeReader:
        def __init__(self, _):
            self.pages = [FakePage("6.综合练习项目\n39"), FakePage("第一段正文。\n\n第二段正文。")]

    original = sys.modules.get("pypdf")
    sys.modules["pypdf"] = types.SimpleNamespace(PdfReader=FakeReader)
    try:
        records = document_import_service._parse_pdf(b"pdf", size=100, overlap=10, filename="课件.pdf")
    finally:
        if original is None:
            del sys.modules["pypdf"]
        else:
            sys.modules["pypdf"] = original

    assert [record["document"] for record in records] == ["6.综合练习项目\n\n第一段正文。\n\n第二段正文。"]
    assert records[0]["metadata"] == {
        "chunk_strategy": "pdf_paragraph",
        "hierarchy_path": "6.综合练习项目",
        "page": 2,
        "page_start": 1,
        "page_end": 2,
    }


def test_pdf_page_break_inside_paragraph_does_not_create_document_boundary():
    class FakePage:
        def __init__(self, text):
            self.text = text

        def extract_text(self):
            return self.text

    class FakeReader:
        def __init__(self, _):
            self.pages = [FakePage("这是跨页段落的前半部分"), FakePage("这是同一段落的后半部分。")]

    original = sys.modules.get("pypdf")
    sys.modules["pypdf"] = types.SimpleNamespace(PdfReader=FakeReader)
    try:
        records = document_import_service._parse_pdf(b"pdf", size=100, overlap=10, filename="说明.pdf")
    finally:
        if original is None:
            del sys.modules["pypdf"]
        else:
            sys.modules["pypdf"] = original

    assert len(records) == 1
    assert "前半部分\n这是同一段落" in records[0]["document"]
    assert records[0]["metadata"]["page_start"] == 1
    assert records[0]["metadata"]["page_end"] == 2


def test_pdf_blank_line_preserves_paragraph_boundaries():
    class FakePage:
        extract_options = None

        def extract_text(self, *args, **kwargs):
            FakePage.extract_options = kwargs
            return "第一段。\n\n第二段。"

    class FakeReader:
        def __init__(self, _):
            self.pages = [FakePage()]

    original = sys.modules.get("pypdf")
    sys.modules["pypdf"] = types.SimpleNamespace(PdfReader=FakeReader)
    try:
        records = document_import_service._parse_pdf(b"pdf", size=100, overlap=10, filename="说明.pdf")
    finally:
        if original is None:
            del sys.modules["pypdf"]
        else:
            sys.modules["pypdf"] = original

    assert [record["document"] for record in records] == ["第一段。", "第二段。"]
    assert FakePage.extract_options["layout_mode_space_vertically"] is True


def test_pdf_records_keep_their_actual_page_ranges():
    class FakePage:
        def __init__(self, text):
            self.text = text

        def extract_text(self):
            return self.text

    class FakeReader:
        def __init__(self, _):
            self.pages = [
                FakePage("第一章 总则\n\n第一页正文。"),
                FakePage("第二章 附则\n\n第二页正文。"),
                FakePage("第三章 其他\n\n第三页正文。"),
            ]

    original = sys.modules.get("pypdf")
    sys.modules["pypdf"] = types.SimpleNamespace(PdfReader=FakeReader)
    try:
        records = document_import_service._parse_pdf(b"pdf", size=100, overlap=10, filename="说明.pdf")
    finally:
        if original is None:
            del sys.modules["pypdf"]
        else:
            sys.modules["pypdf"] = original

    assert [record["metadata"]["page"] for record in records] == [1, 2, 3]
    assert all("page_start" not in record["metadata"] for record in records)


def test_hierarchical_chunks_keep_parent_path_and_context_prefix():
    records = split_records("# 第一章\n正文\n\n## 第二节\n细节", size=100, overlap=10, filename="说明.md")
    prepared = prepare_records(records, "说明.md", "text", "knowledge_base")

    assert len(records) == 1
    assert records[0]["metadata"] == {
        "chunk_strategy": "hierarchical",
        "hierarchy_path": "第一章",
    }
    assert prepared[0]["document"].startswith("文档：说明.md\n章节：第一章\n\n")


def test_short_nested_sections_are_aggregated_at_top_level_section():
    records = split_records(
        "4.3 办公环境规范\n\n"
        "4.3.1 办公室整洁\n\n"
        "4.3.1.1 员工须保持整洁。\n\n"
        "4.3.1.2 物品须摆放整齐。\n\n"
        "4.3.2 节约能源\n\n"
        "4.3.2.1 下班后关闭电源。",
        size=500,
        overlap=10,
        filename="员工手册.pdf",
    )

    assert len(records) == 1
    assert records[0]["metadata"]["hierarchy_path"] == "4.3 办公环境规范"
    assert "4.3.1.1" in records[0]["document"]
    assert "4.3.2.1" in records[0]["document"]


def test_hierarchy_descends_only_when_current_level_exceeds_limit():
    records = split_records(
        "# 一级目录\n\n一级说明。\n\n"
        "## 二级甲\n\n甲" + ("甲" * 15) + "\n\n"
        "## 二级乙\n\n乙级说明。\n\n"
        "### 三级甲\n\n丙" + ("丙" * 20) + "\n\n"
        "### 三级乙\n\n丁" + ("丁" * 20),
        size=50,
        overlap=5,
        filename="说明.md",
    )

    paths = [record["metadata"].get("hierarchy_path") for record in records]
    assert "一级目录 > 二级甲" in paths
    assert "一级目录 > 二级乙 > 三级甲" in paths
    assert "一级目录 > 二级乙 > 三级乙" in paths
    assert all(len(record["document"]) <= 50 for record in records)


def test_overlong_leaf_does_not_create_heading_only_documents():
    records = split_records(
        "# 一级目录\n\n## 二级目录\n\n" + ("正文" * 80),
        size=40,
        overlap=5,
        filename="说明.md",
    )

    assert records
    assert all("正文" in record["document"] for record in records)
    assert all(record["metadata"].get("hierarchy_path") == "一级目录 > 二级目录" for record in records)


def test_chinese_chapter_and_section_form_parent_child_hierarchy():
    records = split_records(
        "第一章 总则\n\n第一节 范围\n\n范围正文。\n\n第二节 原则\n\n原则正文。",
        size=30,
        overlap=5,
        filename="制度.pdf",
    )

    paths = [record["metadata"].get("hierarchy_path") for record in records]
    assert "第一章 总则 > 第一节 范围" in paths
    assert "第一章 总则 > 第二节 原则" in paths


def test_txt_numbered_chapters_use_hierarchical_chunking():
    records = split_records(
        "1 总则\n\n1.1 范围\n\n范围正文。\n\n1.2 原则\n\n原则正文。",
        size=24,
        overlap=4,
        filename="制度.txt",
    )

    paths = [record["metadata"].get("hierarchy_path") for record in records]
    assert "1 总则 > 1.1 范围" in paths
    assert "1 总则 > 1.2 原则" in paths


def test_content_before_first_chapter_uses_length_and_overlap_chunking():
    preface = "甲" * 65
    records = split_records(
        preface + "\n\n# 第一章\n\n正文。",
        size=30,
        overlap=5,
        filename="说明.md",
    )

    preface_records = [record for record in records if not record["metadata"].get("hierarchy_path")]
    assert [len(record["document"]) for record in preface_records] == [30, 30, 15]
    assert preface_records[0]["document"][-5:] == preface_records[1]["document"][:5]
    assert preface_records[1]["document"][-5:] == preface_records[2]["document"][:5]


def test_table_of_contents_entries_are_not_treated_as_real_chapters():
    records = split_records(
        "目录\n第一章 总则 .... 1\n第二章 附则 .... 2\n\n第一章 总则\n\n正文。",
        size=40,
        overlap=5,
        filename="制度.pdf",
    )

    toc_records = [record for record in records if "...." in record["document"]]
    assert toc_records
    assert all("hierarchy_path" not in record["metadata"] for record in toc_records)


def test_deep_short_numbered_label_remains_a_heading():
    records = split_records(
        "1.2.3.4 附录\n\n正文内容",
        size=500,
        overlap=10,
        filename="说明.pdf",
    )

    assert records[0]["metadata"]["hierarchy_path"] == "1.2.3.4 附录"


def test_deep_numbered_sentence_stays_under_parent_heading():
    records = split_records(
        "1.2.3 规则\n\n"
        "1.2.3.4 员工应遵守相关规定并完成必要的审批流程；",
        size=500,
        overlap=10,
        filename="说明.pdf",
    )

    assert records[0]["metadata"]["hierarchy_path"] == "1.2.3 规则"
    assert "1.2.3.4 员工应遵守" in records[0]["document"]


def test_large_parent_content_does_not_reduce_child_chunk_size_below_zero():
    records = split_records(
        "# 根标题\n\n" + ("父级正文。" * 30) + "\n\n## 子标题\n\n子级正文。",
        size=100,
        overlap=10,
        filename="通用.md",
    )

    assert records
    assert all(len(record["document"]) <= 100 for record in records)
    child = next(record for record in records if "子级正文" in record["document"])
    assert child["metadata"]["hierarchy_path"] == "根标题 > 子标题"
    assert "父级正文" not in child["document"]


def test_root_headings_are_siblings_for_non_numeric_heading_styles():
    records = split_records(
        "第一章 总则\n\n正文一。\n\n第二章 附则\n\n正文二。",
        size=100,
        overlap=10,
        filename="通用.pdf",
    )

    assert [record["metadata"]["hierarchy_path"] for record in records] == ["第一章 总则", "第二章 附则"]


def test_markdown_heading_inside_fenced_code_is_not_a_section():
    records = split_records(
        "# API\n\n```md\n# 不是标题\n```\n\n正文",
        size=100,
        overlap=10,
        filename="说明.md",
    )

    assert len(records) == 1
    assert records[0]["metadata"]["hierarchy_path"] == "API"
    assert "# 不是标题" in records[0]["document"]


def test_csv_rows_keep_headers_and_use_table_strategy():
    records, file_type = parse_document("数据.csv", "姓名,金额\n张三,500\n".encode(), 100, 10)

    assert file_type == "csv"
    assert records == [{
        "document": "姓名: 张三 | 金额: 500",
        "metadata": {"chunk_strategy": "table_group", "table_number": 1, "row_start": 2, "row_end": 2},
    }]


def test_excel_row_adds_non_document_columns_as_context():
    import io
    from openpyxl import Workbook

    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["document", "分类"])
    sheet.append(["安装 vLLM", "部署"])
    data = io.BytesIO()
    workbook.save(data)

    records, file_type = parse_document("知识.xlsx", data.getvalue(), 100, 10)

    assert file_type == "excel"
    assert records[0]["document"] == "分类: 部署\n安装 vLLM"
    assert records[0]["metadata"]["chunk_strategy"] == "table_row"


def test_docx_embedded_image_ocr_stays_between_neighboring_text():
    import io
    from docx import Document
    from PIL import Image
    from unittest.mock import patch

    image = io.BytesIO()
    Image.new("RGB", (20, 20), "white").save(image, format="PNG")
    document = Document()
    paragraph = document.add_paragraph()
    paragraph.add_run("图片前")
    paragraph.add_run().add_picture(io.BytesIO(image.getvalue()))
    paragraph.add_run("图片后")
    payload = io.BytesIO()
    document.save(payload)

    with patch("models.document_import.formats._ocr_image", return_value="嵌图识别文字"):
        records, _ = parse_document("混排.docx", payload.getvalue(), 1000, 0)

    content = "\n".join(record["document"] for record in records)
    assert content.index("图片前") < content.index("嵌图识别文字") < content.index("图片后")


def test_pptx_embedded_image_ocr_follows_shape_order_and_chat_extracts_it():
    import io
    from pptx import Presentation
    from pptx.util import Inches
    from PIL import Image
    from unittest.mock import patch

    image = io.BytesIO()
    Image.new("RGB", (20, 20), "white").save(image, format="PNG")
    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[6])
    for top, text in ((0, "幻灯片前"), (2, "幻灯片后")):
        shape = slide.shapes.add_textbox(Inches(0), Inches(top), Inches(3), Inches(1))
        shape.text = text
    slide.shapes.add_picture(io.BytesIO(image.getvalue()), Inches(0), Inches(1))
    payload = io.BytesIO()
    presentation.save(payload)

    with patch("models.document_import.formats._ocr_image", return_value="幻灯片图片文字"):
        text = document_import_service.extract_chat_text("混排.pptx", payload.getvalue())

    assert text.index("幻灯片前") < text.index("幻灯片图片文字") < text.index("幻灯片后")


def test_excel_embedded_image_ocr_is_included_in_row_for_import_and_chat():
    import io
    from openpyxl import Workbook
    from openpyxl.drawing.image import Image as ExcelImage
    from PIL import Image
    from unittest.mock import patch

    image = io.BytesIO()
    Image.new("RGB", (20, 20), "white").save(image, format="PNG")
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["document"])
    sheet.append(["单元格原文"])
    sheet.add_image(ExcelImage(io.BytesIO(image.getvalue())), "A2")
    payload = io.BytesIO()
    workbook.save(payload)

    with patch("models.document_import.formats._ocr_image", return_value="单元格图片文字"):
        records, _ = parse_document("混排.xlsx", payload.getvalue(), 1000, 0)
        chat_text = document_import_service.extract_chat_text("混排.xlsx", payload.getvalue())

    assert records[0]["document"].index("单元格原文") < records[0]["document"].index("单元格图片文字")
    assert chat_text.index("单元格原文") < chat_text.index("单元格图片文字")


def test_pdf_page_image_ocr_is_appended_after_native_page_text():
    from types import SimpleNamespace
    from unittest.mock import patch
    from models.document_import.formats import _parse_pdf

    class Page:
        images = [SimpleNamespace(data=b"embedded", name="image.png")]

        def extract_text(self, **_kwargs):
            return "页面原生文字"

    class Pdf:
        pages = [Page()]

    with patch("pypdf.PdfReader", return_value=Pdf()), patch(
        "models.document_import.formats._ocr_image", return_value="页面图片文字",
    ):
        records = _parse_pdf(b"pdf", size=1000, overlap=0, filename="混排.pdf")

    content = "\n".join(record["document"] for record in records)
    assert content.index("页面原生文字") < content.index("页面图片文字")


def test_text_with_inline_base64_image_ocr_preserves_surrounding_text():
    import base64
    import io
    from PIL import Image
    from unittest.mock import patch

    image = io.BytesIO()
    Image.new("RGB", (20, 20), "white").save(image, format="PNG")
    inline = base64.b64encode(image.getvalue()).decode("ascii")
    payload = f"前文<img src=\"data:image/png;base64,{inline}\">后文".encode()

    with patch("models.document_import.formats._ocr_image", return_value="内嵌图片文字"):
        text = document_import_service.extract_chat_text("混排.html", payload)

    assert text.index("前文") < text.index("内嵌图片文字") < text.index("后文")


def test_word_keeps_paragraph_and_table_in_document_order():
    import io
    from docx import Document

    document = Document()
    document.add_paragraph("表格之前")
    table = document.add_table(rows=2, cols=2)
    table.rows[0].cells[0].text = "名称"
    table.rows[0].cells[1].text = "值"
    table.rows[1].cells[0].text = "甲"
    table.rows[1].cells[1].text = "100"
    document.add_paragraph("表格之后")
    data = io.BytesIO()
    document.save(data)

    records, file_type = parse_document("说明.docx", data.getvalue(), 1000, 100)
    content = "\n".join(record["document"] for record in records)

    assert file_type == "word"
    assert content.index("表格之前") < content.index("名称: 甲") < content.index("表格之后")


def test_word_table_with_omitted_header_and_leading_cells():
    import io
    from docx import Document
    from docx.oxml import OxmlElement
    from docx.oxml.ns import qn

    document = Document()
    table = document.add_table(rows=3, cols=3)
    for cell, value in zip(table.rows[0].cells, ("名称", "类型", "备注")):
        cell.text = value
    header = table.rows[0]._tr
    header.remove(header.tc_lst[-1])
    after = OxmlElement("w:gridAfter")
    after.set(qn("w:val"), "1")
    header.get_or_add_trPr().append(after)
    for cell, value in zip(table.rows[1].cells, ("用户表", "字符", "字段说明")):
        cell.text = value
    row = table.rows[2]._tr
    row.remove(row.tc_lst[0])
    before = OxmlElement("w:gridBefore")
    before.set(qn("w:val"), "1")
    row.get_or_add_trPr().append(before)
    table.rows[2].cells[0].text = "数值"
    table.rows[2].cells[1].text = "精度说明"
    data = io.BytesIO()
    document.save(data)

    records, file_type = parse_document("数据库字典.docx", data.getvalue(), 1000, 0)
    content = "\n".join(record["document"] for record in records)
    assert file_type == "word"
    assert "名称: 用户表 | 类型: 字符 | 列3: 字段说明" in content
    assert "类型: 数值 | 列3: 精度说明" in content
    assert records[0]["metadata"]["row_start"] == 2
    assert records[0]["metadata"]["row_end"] == 3


def test_word_tables_keep_distinct_row_locations():
    import io
    from docx import Document

    document = Document()
    document.add_heading("设备故障", 1)
    for prefix in ("A", "B"):
        table = document.add_table(rows=5, cols=2)
        for index, cells in enumerate(row.cells for row in table.rows):
            cells[0].text = "设备" if index == 0 else f"{prefix}{index}"
            cells[1].text = "故障码" if index == 0 else "E042"
    data = io.BytesIO()
    document.save(data)

    records, _ = parse_document("故障.docx", data.getvalue(), 48, 0)
    tables = [record for record in records if record["metadata"].get("table_number")]
    assert [(row["metadata"]["table_number"], row["metadata"]["row_start"], row["metadata"]["row_end"])
            for row in tables] == [(1, 2, 3), (1, 4, 5), (2, 2, 3), (2, 4, 5)]
    assert all(row["metadata"]["hierarchy_path"] == "设备故障" for row in tables)
    assert all(row["document"].count("故障码: E042") == 2 for row in tables)


def test_word_without_headings_preserves_paragraph_boundaries():
    import io
    from docx import Document

    document = Document()
    document.add_paragraph("第一段。")
    document.add_paragraph("第二段。")
    data = io.BytesIO()
    document.save(data)

    records, _ = parse_document("说明.docx", data.getvalue(), 100, 10)

    assert [record["document"] for record in records] == ["第一段。", "第二段。"]


def test_word_heading_styles_use_recursive_hierarchy():
    import io
    from docx import Document

    document = Document()
    document.add_heading("一级目录", level=1)
    document.add_paragraph("一级说明。")
    document.add_heading("二级目录", level=2)
    document.add_paragraph("二级正文。")
    data = io.BytesIO()
    document.save(data)

    records, _ = parse_document("说明.docx", data.getvalue(), 20, 3)

    assert any(
        record["metadata"].get("hierarchy_path") == "一级目录 > 二级目录"
        for record in records
    )


def test_prepared_records_are_split_to_embedding_token_budget_with_context_repeated():
    records = [{
        "document": "甲" * 30,
        "metadata": {"hierarchy_path": "第一章 > 第一节"},
    }]
    prepared = prepare_records(records, "说明.md", "text", "knowledge")

    bounded = fit_prepared_records_to_token_limit(prepared, len, max_tokens=28, overlap=3)

    assert len(bounded) > 1
    assert all(len(record["document"]) <= 28 for record in bounded)
    assert all(record["document"].startswith("文档：说明.md\n章节：第一章 > 第一节\n\n") for record in bounded)
    bodies = [record["document"].split("\n\n", 1)[1] for record in bounded]
    assert bodies[0][-3:] == bodies[1][:3]


def test_ppt_includes_table_cells_with_slide_metadata():
    import io
    from pptx import Presentation
    from pptx.util import Inches

    presentation = Presentation()
    slide = presentation.slides.add_slide(presentation.slide_layouts[5])
    slide.shapes.title.text = "指标说明"
    table = slide.shapes.add_table(2, 2, Inches(1), Inches(2), Inches(6), Inches(1)).table
    table.cell(0, 0).text = "指标"
    table.cell(0, 1).text = "数值"
    table.cell(1, 0).text = "供电量"
    table.cell(1, 1).text = "100"
    data = io.BytesIO()
    presentation.save(data)

    records, file_type = parse_document("说明.pptx", data.getvalue(), 1000, 100)

    assert file_type == "pptx"
    table_record = next(record for record in records if record["metadata"].get("table_number"))
    assert "指标: 供电量" in table_record["document"]
    assert table_record["metadata"]["slide_number"] == 1
    assert table_record["metadata"]["row_start"] == 2


def test_python_uses_ast_function_and_class_boundaries():
    records = split_records(
        "import os\n\ndef run(value):\n    return value\n\nclass Service:\n    def start(self):\n        return True\n",
        size=100,
        overlap=10,
        filename="service.py",
    )

    assert "def run(value):" in records[0]["document"]
    assert "class Service:" in records[1]["document"]
    assert all(record["document"].startswith("import os") for record in records)
    assert all(record["metadata"]["chunk_strategy"] == "python_ast" for record in records)


def test_text_only_extraction_skips_images_in_all_document_formats():
    import io
    from docx import Document
    from pptx import Presentation
    from pptx.util import Inches
    from openpyxl import Workbook
    from openpyxl.drawing.image import Image
    from PIL import Image as PILImage

    image = io.BytesIO()
    PILImage.new('RGB', (8, 8), 'white').save(image, format='PNG')
    image_data = image.getvalue()
    word = Document()
    word.add_paragraph('native text')
    word.add_picture(io.BytesIO(image_data))
    slides = Presentation()
    slide = slides.slides.add_slide(slides.slide_layouts[6])
    slide.shapes.add_textbox(0, 0, Inches(2), Inches(1)).text = 'native text'
    slide.shapes.add_picture(io.BytesIO(image_data), 0, Inches(2))
    excel = Workbook()
    excel.active.append(['native text'])
    excel.active.add_image(Image(io.BytesIO(image_data)), 'B2')
    payloads = []
    for suffix, document in [('docx', word), ('pptx', slides), ('xlsx', excel)]:
        data = io.BytesIO()
        document.save(data)
        payloads.append((suffix, data.getvalue()))
    payloads.extend([
        ('html', b'native text <img src="data:image/png;base64,aGVsbG8=">'),
        ('csv', b'native text,data:image/png;base64,aGVsbG8='),
    ])
    class Page:
        def extract_text(self, **kwargs):
            return 'native text'

        @property
        def images(self):
            raise AssertionError('PDF images must not be accessed')

    with patch('models.document_import.formats._ocr_image', side_effect=AssertionError('OCR called')), \
         patch('models.document_import.service.recognize_image', side_effect=AssertionError('OCR called')), \
         patch('pypdf.PdfReader', return_value=types.SimpleNamespace(pages=[Page()])):
        payloads.append(('pdf', b'pdf'))
        for suffix, data in payloads:
            text = document_import_service.extract_chat_text('file.' + suffix, data, ocr_images=False)
            assert 'native text' in text
            assert 'data:image' not in text
        assert document_import_service.extract_chat_text('file.png', image_data, ocr_images=False) == ''


def test_text_only_scanned_pdf_does_not_render_or_ocr():
    from models.exceptions import InvalidRequestException

    page = types.SimpleNamespace(extract_text=lambda **kwargs: '')
    with patch('pypdf.PdfReader', return_value=types.SimpleNamespace(pages=[page])), \
         patch('models.ocr.recognize_pdf_pages', side_effect=AssertionError('scanned OCR called')):
        try:
            document_import_service.extract_chat_text('scan.pdf', b'pdf', ocr_images=False)
        except InvalidRequestException as exc:
            assert '没有可读取的文字' in str(exc)
        else:
            raise AssertionError('scan must not produce text')


def test_pdf_repeated_table_header_preserves_cross_page_row_range():
    from types import SimpleNamespace
    from unittest.mock import patch

    from models.document_import.formats import _parse_pdf

    pages = [SimpleNamespace(extract_text=lambda **_: "设备    操作\nE042    关闭电源"),
             SimpleNamespace(extract_text=lambda **_: "设备    操作\nE043    检查接地")]
    with patch("pypdf.PdfReader", return_value=SimpleNamespace(pages=pages)):
        records = _parse_pdf(b"fixture", size=400, ocr_images=False)
    assert len(records) == 1
    assert "设备: E042 | 操作: 关闭电源" in records[0]["document"]
    assert "设备: E043 | 操作: 检查接地" in records[0]["document"]
    assert records[0]["metadata"] == {
        "chunk_strategy": "table_group", "table_number": 1,
        "row_start": 2, "row_end": 3, "page_start": 1, "page_end": 2, "page": 2,
    }


def test_ordinary_excel_attachment_retains_sheet_and_original_row_ranges():
    import io
    from openpyxl import Workbook

    from models.document_import.service import extract_chat_text

    workbook = Workbook()
    workbook.active.title = "设备台账"
    workbook.active.append(["设备", "操作"])
    workbook.active.append(["E042", "关闭电源"])
    workbook.active.append([])
    workbook.active.append(["E043", "检查接地"])
    payload = io.BytesIO()
    workbook.save(payload)
    records = []
    assert "关闭电源" in extract_chat_text("普通表格.xlsx", payload.getvalue(), ocr_images=False, records_out=records)
    assert records[0]["metadata"]["sheet_name"] == "设备台账"
    assert records[0]["metadata"]["row_start"] == 2
    assert records[0]["metadata"]["row_end"] == 4


def test_chunk_diagnostics_count_known_strategies_without_exposing_metadata():
    from models.document_import.diagnostics import chunk_diagnostics

    records = [
        {"document": "private text", "metadata": {"chunk_strategy": "table_group", "token_part": 1}},
        {"metadata": {"chunk_strategy": "private custom value", "chunk_warning": "private detail"}},
        {"metadata": {"chunk_strategy": "table_group"}},
    ]
    assert chunk_diagnostics(records) == ({"table_group": 2, "unspecified": 1}, 1, 1)
