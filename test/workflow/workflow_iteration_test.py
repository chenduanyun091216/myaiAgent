"""Regression tests found during full workflow iteration."""
import asyncio
import io
import uuid
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock, patch
from models.workflow.service import WorkflowService, WorkflowExecutionError


class WorkflowIterationTest(unittest.TestCase):
    def test_service_instances_share_the_concurrency_limit(self):
        workflow = {'id': 1, 'definition': {'nodes': [{'id': 's', 'type': 'start'}, {'id': 'e', 'type': 'end'}], 'edges': [{'source': 's', 'target': 'e'}]}}
        database = Mock(last_error=None)
        database.execute_update.return_value = 1
        with tempfile.TemporaryDirectory() as directory, patch('models.workflow.service.config.WORKFLOW_RUN_DIR', directory), patch.object(WorkflowService, '_executor', None), patch('models.workflow.service.ThreadPoolExecutor') as pool:
            first, second = WorkflowService(database), WorkflowService(database)
            first.create_run(workflow, {}, 'tester')
            second.create_run(workflow, {}, 'tester')
            self.assertEqual(pool.call_count, 1)
            self.assertEqual(pool.return_value.submit.call_count, 2)

    def test_failed_input_does_not_leave_uploaded_files(self):
        workflow = {'id': 1, 'definition': {'nodes': [{'id': 's', 'type': 'start', 'config': {'input_params': [{'name': 'required', 'type': 'text', 'required': True}]}}, {'id': 'e', 'type': 'end'}], 'edges': [{'source': 's', 'target': 'e'}]}}
        class Storage:
            def __init__(self): self.data = {}
            def save_bytes(self, data, filename, media_type, **kwargs):
                file_id = uuid.uuid4().hex; self.data[file_id] = bytes(data)
                return {'file_id': file_id, 'filename': filename, 'media_type': media_type, 'download_url': f'/jxai/apijson/files/{file_id}/download'}
            def delete_file(self, file_id, **kwargs): self.data.pop(file_id, None); return True
        service = WorkflowService(Mock()); service.file_storage = Storage()
        with tempfile.TemporaryDirectory() as directory, patch('models.workflow.service.config.FILE_STORAGE_DIR', directory):
            with self.assertRaises(ValueError):
                service.create_run(workflow, {}, 'tester', [('test.txt', b'test', 'text/plain')])
            self.assertEqual(list(Path(directory).iterdir()), [])

    def test_parse_file_list_does_not_silently_drop_later_documents(self):
        with tempfile.TemporaryDirectory() as directory, patch('models.workflow.service.config.WORKFLOW_RUN_DIR', directory):
            files = []
            for name, content in [('a.txt', 'first document'), ('b.txt', 'second document')]:
                path = Path(directory) / name; path.write_text(content)
                files.append({'path': str(path), 'filename': name})
            result = asyncio.run(WorkflowService.__new__(WorkflowService)._parse_file({'file': files}, {'input': {}}))
            self.assertIn('first document', result['text'])
            self.assertIn('second document', result['text'])
            self.assertEqual(len(result['files']), 2)

    def test_image_placeholder_does_not_report_successful_parsing(self):
        with tempfile.TemporaryDirectory() as directory, patch('models.workflow.service.config.WORKFLOW_RUN_DIR', directory):
            path = Path(directory) / 'image.png'; path.write_bytes(b'not-an-image')
            with self.assertRaisesRegex(WorkflowExecutionError, '图片识别'):
                asyncio.run(WorkflowService.__new__(WorkflowService)._parse_file({'file': {'path': str(path)}}, {'input': {}}))

    def test_document_nodes_keep_distinct_content_without_writing_artifacts(self):
        service = WorkflowService.__new__(WorkflowService); service.file_storage = Mock()
        with tempfile.TemporaryDirectory() as directory, patch('models.workflow.nodes.config.WORKFLOW_RUN_DIR', directory):
            run_id = uuid.uuid4().hex
            context = {'input': {}, 'run': {'id': run_id, 'workflow_id': 1}}
            first = service._generate_document({'content': 'first'}, context)
            second = service._generate_document({'content': 'second'}, context)
            self.assertNotEqual(first['artifact_id'], second['artifact_id'])
            self.assertNotIn('file_id', first['value'])
            self.assertEqual(first['content'], 'first')
            self.assertEqual(second['content'], 'second')
            self.assertEqual(list(Path(directory).iterdir()), [])
            service.file_storage.save_bytes.assert_not_called()

    def test_excel_preserves_nested_data_and_literal_formula_text(self):
        from openpyxl import load_workbook
        service = WorkflowService.__new__(WorkflowService); service.file_storage = Mock()
        with tempfile.TemporaryDirectory() as directory, patch('models.workflow.nodes.config.WORKFLOW_RUN_DIR', directory):
            run_id = uuid.uuid4().hex
            result = service._generate_document({'format': 'excel', 'content': [{'nested': {'a': 0}, 'text': '=1+1', 'flag': False}]}, {'input': {}, 'run': {'id': run_id, 'workflow_id': 1}})
            self.assertEqual(list(Path(directory).iterdir()), [])
            workbook = load_workbook(io.BytesIO(service.render_document_artifact(result)))
            try:
                self.assertEqual(workbook.active['A2'].value, '{"a": 0}')
                self.assertEqual(workbook.active['B2'].value, '=1+1')
                self.assertEqual(workbook.active['B2'].data_type, 's')
                self.assertIs(workbook.active['C2'].value, False)
            finally:
                workbook.close()
            service.file_storage.save_bytes.assert_not_called()


if __name__ == '__main__':
    unittest.main()
