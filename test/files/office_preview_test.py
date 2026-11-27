import unittest
from io import BytesIO
from unittest.mock import patch

from models.files.office_preview import office_preview


class OfficePreviewTest(unittest.TestCase):
    def test_excel_preserves_headers_empty_cells_and_sheet_names_as_text(self):
        from openpyxl import Workbook
        workbook = Workbook()
        workbook.active.append(['姓名', None, '金额'])
        workbook.active.append(['测试', None, 42])
        workbook.create_sheet('另一张表')
        data = BytesIO()
        workbook.save(data)
        payload = office_preview('book.xlsx', data.getvalue())
        self.assertEqual(payload['kind'], 'text')
        self.assertEqual(payload['language'], 'plaintext')
        self.assertIn('姓名 |  | 金额', payload['text'])
        self.assertIn('测试 |  | 42', payload['text'])
        self.assertIn('另一张表', payload['text'])
        self.assertIn('WPS', payload['notice'])
        self.assertNotIn('sections', payload)

    def test_excel_truncation_is_explicit(self):
        from openpyxl import Workbook
        workbook = Workbook()
        for index in range(502):
            workbook.active.append([index])
        data = BytesIO()
        workbook.save(data)
        payload = office_preview('book.xlsx', data.getvalue())
        self.assertTrue(payload['truncated'])
        self.assertIn('499', payload['text'].splitlines())
        self.assertNotIn('500', payload['text'].splitlines())

    def test_legacy_formats_do_not_launch_a_converter(self):
        with patch('subprocess.Popen') as launch:
            for suffix in ['.doc', '.ppt']:
                with self.assertRaisesRegex(Exception, '请下载后用 WPS 打开'):
                    office_preview('legacy' + suffix, b'invalid')
            launch.assert_not_called()

    def test_formula_is_not_evaluated(self):
        from openpyxl import Workbook
        workbook = Workbook()
        workbook.active.append(['=1+1', '文字'])
        data = BytesIO()
        workbook.save(data)
        self.assertIn(' | 文字', office_preview('book.xlsm', data.getvalue())['text'])

    def test_total_character_budget_across_sheets(self):
        from openpyxl import Workbook
        workbook = Workbook()
        for index in range(3):
            sheet = workbook.active if index == 0 else workbook.create_sheet()
            sheet.append(['x' * 4000] * 40)
        data = BytesIO()
        workbook.save(data)
        payload = office_preview('large.xlsx', data.getvalue())
        self.assertTrue(payload['truncated'])
        self.assertLessEqual(len(payload['text']), 200000)

    def test_total_cell_budget_across_sheets(self):
        from openpyxl import Workbook
        workbook = Workbook()
        for index in range(3):
            sheet = workbook.active if index == 0 else workbook.create_sheet()
            for _ in range(100):
                sheet.append(['x'] * 60)
        data = BytesIO()
        workbook.save(data)
        payload = office_preview('large.xlsx', data.getvalue())
        self.assertTrue(payload['truncated'])
        self.assertLessEqual(payload['text'].count('x'), 10000)

    def test_busy_preview_does_not_read_the_file_and_failure_releases_slot(self):
        from pathlib import Path
        from models.files.office_preview import _PREVIEW_SLOT
        _PREVIEW_SLOT.acquire()
        try:
            with patch.object(Path, 'open', side_effect=AssertionError('must not read while busy')):
                with self.assertRaisesRegex(Exception, '预览繁忙'):
                    office_preview('busy.xlsx', Path('not-read.xlsx'))
        finally:
            _PREVIEW_SLOT.release()
        for _ in range(2):
            with self.assertRaisesRegex(Exception, '旧版'):
                office_preview('old.doc', b'invalid')

    def test_path_entry_uses_bounded_read_and_closes_the_workbook(self):
        import tempfile
        from pathlib import Path
        from openpyxl import Workbook
        workbook = Workbook()
        workbook.active.append(['path preview'])
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / 'book.xlsx'
            workbook.save(path)
            with patch.object(Path, 'read_bytes', side_effect=AssertionError('unbounded Office read')):
                payload = office_preview(path.name, path)
            self.assertIn('path preview', payload['text'])
