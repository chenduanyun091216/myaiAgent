import io
import unittest
from unittest.mock import MagicMock, patch
from zipfile import ZipFile

from models.document_import import limits
from models.vector.import_execution import run_import_task_sync


def excel(rows, dimension='A1:A20001'):
    output = io.BytesIO()
    with ZipFile(output, 'w') as archive:
        archive.writestr('xl/worksheets/sheet1.xml',
            '<worksheet><dimension ref="' + dimension + '"/><sheetData>' +
            ''.join(f'<row r="{index}"><c r="A{index}"><v>{index}</v></c></row>'
                    for index in range(1, rows + 1)) + '</sheetData></worksheet>')
    return output.getvalue()


class DocumentIngestionLimitsTest(unittest.TestCase):
    def test_twenty_thousand_rows_are_rejected_before_excel_loader(self):
        with self.assertRaisesRegex(limits.IngestionLimitError, '2000'):
            limits.validate_upload('台账.xlsx', excel(20001))

    def test_exact_row_boundary_and_misleading_dimension(self):
        with patch.dict('os.environ', {'VECTOR_IMPORT_MAX_ROWS': '2'}):
            limits.validate_upload('a.xlsx', excel(3, 'A1:A3'))
            with self.assertRaisesRegex(limits.IngestionLimitError, '2'):
                limits.validate_upload('a.xlsx', excel(4, 'A1:A1'))

    def test_default_two_thousand_row_boundary_for_excel_and_csv(self):
        limits.validate_upload('a.xlsx', excel(2001, 'A1:A2001'))
        with self.assertRaisesRegex(limits.IngestionLimitError, '2000'):
            limits.validate_upload('a.xlsx', excel(2002, 'A1:A2002'))
        limits.validate_upload('a.csv', b'header\n' + b'row\n' * 2000)
        with self.assertRaisesRegex(limits.IngestionLimitError, '2000'):
            limits.validate_upload('a.csv', b'header\n' + b'row\n' * 2001)

    def test_default_fifty_mib_file_boundary(self):
        data = b'x' * (50 * 1024 * 1024)
        limits.validate_upload('a.bin', data)
        with self.assertRaisesRegex(limits.IngestionLimitError, '50 MiB'):
            limits.validate_upload('a.bin', data + b'x')

    def test_default_million_character_boundary(self):
        limits.check_text('文' * 1000000)
        with self.assertRaisesRegex(limits.IngestionLimitError, '1000000'):
            limits.check_text('文' * 1000001)

    def test_standalone_archives_are_not_opened_or_indexed(self):
        with patch.object(limits, 'ZipFile') as loader:
            for filename in ('a.zip', 'a.RAR', 'a.7z', 'a.tar', 'a.tar.gz', 'a.bz2', 'a.xz'):
                with self.subTest(filename=filename):
                    with self.assertRaisesRegex(limits.IngestionLimitError, '压缩包'):
                        limits.validate_upload(filename, b'archive')
            for content in (b'PK\x03\x04', b'Rar!\x1a\x07', b'7z\xbc\xaf\x27\x1c', b'\x1f\x8b'):
                with self.subTest(content=content):
                    with self.assertRaisesRegex(limits.IngestionLimitError, '压缩包'):
                        limits.validate_upload('disguised.txt', content)
        loader.assert_not_called()

    def test_archive_expansion_limit(self):
        with patch.dict('os.environ', {'VECTOR_IMPORT_MAX_UNCOMPRESSED_BYTES': '20'}):
            with self.assertRaisesRegex(limits.IngestionLimitError, '解压'):
                limits.validate_upload('a.docx', excel(1))

    def test_csv_rows_and_text_limit(self):
        with patch.dict('os.environ', {'VECTOR_IMPORT_MAX_ROWS': '2'}):
            limits.validate_upload('a.csv', b'header\na\nb\n')
            with self.assertRaisesRegex(limits.IngestionLimitError, '2'):
                limits.validate_upload('a.csv', b'header\na\nb\nc\n')
        with patch.dict('os.environ', {'VECTOR_IMPORT_MAX_TEXT_CHARS': '3'}):
            limits.check_text('abc')
            with self.assertRaises(limits.IngestionLimitError):
                limits.check_text('abcd')

    def test_chunks_boundary(self):
        with patch.dict('os.environ', {'VECTOR_IMPORT_MAX_CHUNKS': '2'}):
            limits.check_chunk_count(2)
            with self.assertRaisesRegex(limits.IngestionLimitError, '分块'):
                limits.check_chunk_count(3)

    def test_rows_are_counted_across_sheets(self):
        output = io.BytesIO()
        with ZipFile(io.BytesIO(excel(3, 'A1:A3'))) as source, ZipFile(output, 'w') as target:
            sheet = source.read('xl/worksheets/sheet1.xml')
            target.writestr('xl/worksheets/sheet1.xml', sheet)
            target.writestr('xl/worksheets/sheet2.xml', sheet)
        with patch.dict('os.environ', {'VECTOR_IMPORT_MAX_ROWS': '3'}):
            with self.assertRaises(limits.IngestionLimitError):
                limits.validate_upload('a.xlsx', output.getvalue())

    def test_sparse_cells_cannot_bypass_rectangle_limit(self):
        output = io.BytesIO()
        with ZipFile(output, 'w') as archive:
            archive.writestr('xl/worksheets/sheet1.xml',
                '<worksheet><sheetData><row><c r="Z1"><v>1</v></c></row>'
                '<row><c r="ZZ1001"><v>2</v></c></row></sheetData></worksheet>')
        with self.assertRaisesRegex(limits.IngestionLimitError, '单元格'):
            limits.validate_upload('sparse.xlsx', output.getvalue())

    def test_token_expansion_over_limit_writes_no_collection(self):
        db = MagicMock()
        records = [{'collection_name': name, 'document': name, 'metadata': {}}
                   for name in ('first', 'first')]
        with patch.dict('os.environ', {'VECTOR_IMPORT_MAX_CHUNKS': '3'}):
            with self.assertRaises(limits.IngestionLimitError):
                run_import_task_sync('task', 'a.txt', b'data', 'first', 500, 25,
                    update_task=MagicMock(), parse_document=lambda *args: (records, 'text'),
                    prepare_records=lambda *args: records, get_chroma_db=lambda name: db,
                    fit_prepared_records_to_token_limit=lambda items, *args: items * 2,
                    import_batch_size=lambda: 4, stable_document_id=MagicMock(),
                    make_source_import_key=MagicMock(), metadata_without_timestamp=MagicMock(),
                    invalid_request_exception=ValueError, task_logger=MagicMock())
        db.add_documents.assert_not_called()
        db.delete_documents_by_ids.assert_not_called()


if __name__ == '__main__':
    unittest.main()
