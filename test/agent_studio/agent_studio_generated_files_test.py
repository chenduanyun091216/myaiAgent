"""Validate real generated document bytes rather than filename extensions."""

import csv
import io
import json

from docx import Document
from openpyxl import load_workbook
from pypdf import PdfReader

from agent.agent_studio.generated_files import render_document, render_spreadsheet


def test_document_formats_preserve_chinese_and_escape_pdf_markup():
    content = '# 中国经济报告\n消费与投资 <img src="https://invalid.example/x">\n- 制造业\n'
    word = Document(io.BytesIO(render_document(content, 'docx')))
    assert word.paragraphs[0].text == '中国经济报告'
    assert word.paragraphs[0].style.name == 'Heading 1'
    assert word.paragraphs[2].text == '制造业'
    assert render_document(content, 'md').decode('utf-8') == content
    pdf = render_document(content, 'pdf')
    assert pdf.startswith(b'%PDF-')
    reader = PdfReader(io.BytesIO(pdf))
    text = '\n'.join(page.extract_text() for page in reader.pages)
    assert '中国经济报告' in text
    assert '制造业' in text
    assert '<img src=' in text
    fonts = reader.pages[0]['/Resources']['/Font'].values()
    descriptors = [font.get_object().get('/FontDescriptor') for font in fonts]
    assert any(descriptor and '/FontFile2' in descriptor.get_object() for descriptor in descriptors), 'Chinese glyphs must be embedded for viewers without CJK fonts'


def test_spreadsheet_formats_preserve_data_and_block_formulas():
    rows = json.dumps([{'名称': '=1+1', '金额': 12.5}, {'名称': '中文', '金额': 20}], ensure_ascii=False)
    workbook = load_workbook(io.BytesIO(render_spreadsheet(rows, 'xlsx')))
    assert workbook.active['A2'].value == '=1+1'
    assert workbook.active['A2'].data_type == 's'
    assert workbook.active['B2'].value == 12.5
    workbook.close()
    table = list(csv.reader(io.StringIO(render_spreadsheet(rows, 'csv').decode('utf-8-sig'))))
    assert table == [['名称', '金额'], ["'=1+1", '12.5'], ['中文', '20']]


def test_generators_reject_invalid_formats_empty_documents_and_large_tables():
    for generate in (
        lambda: render_document('', 'pdf'),
        lambda: render_document('hello', 'exe'),
        lambda: render_spreadsheet('{}', 'xlsx'),
        lambda: render_spreadsheet(json.dumps([list(range(101))]), 'csv'),
    ):
        try:
            generate()
        except ValueError:
            pass
        else:
            raise AssertionError('invalid generation request accepted')


def test_pdf_paginates_long_chinese_reports():
    content = '# 长篇报告\n' + '\n'.join(f'第{i}段：消费、投资与产业结构分析。' for i in range(200))
    reader = PdfReader(io.BytesIO(render_document(content, 'pdf')))
    assert len(reader.pages) > 1
    assert '第199段' in reader.pages[-1].extract_text()
