"""Execute typed passthroughs without databases, models or persistent workflow writes."""
import asyncio
import tempfile
import unittest
from unittest.mock import patch

from models.workflow.service import WorkflowService


class WorkflowTypeFlowTest(unittest.TestCase):
    def test_values_keep_their_type_through_start_input_binding_and_end_output(self):
        cases = [
            ("object", "Object", {"enabled": False, "count": 0}),
            ("Integer", "Integer", 0),
            ("boolean", "Boolean", False),
            ("Array<String>", "Array<String>", ["a", "b"]),
            ("file", "File", [{"file_id": "synthetic-file", "filename": "test.txt"}]),
        ]
        service = WorkflowService.__new__(WorkflowService)
        service._update_run = lambda *_args, **_kwargs: None
        service.get_run_status = lambda _run_id: None
        service.record_cancellation_progress = lambda *_args, **_kwargs: None
        for input_type, bound_type, value in cases:
            with self.subTest(input_type=input_type):
                graph = {"version": 2, "nodes": [
                    {"id": "start", "type": "start", "config": {"input_params": [
                        {"name": "data", "type": input_type, "required": True},
                    ]}},
                    {"id": "end", "type": "end", "config": {
                        "inputs": [{"name": "data", "type": bound_type, "source": "{{ nodes.start.data }}"}],
                        "output_params": [{"name": "answer", "type": bound_type, "source": "{{ params.data }}"}],
                    }},
                ], "edges": [{"source": "start", "target": "end"}]}
                with tempfile.TemporaryDirectory() as directory, patch("models.workflow.service.config.WORKFLOW_RUN_DIR", directory):
                    result = asyncio.run(service._execute({"id": 1, "definition": graph}, "typed-flow", {"data": value}))
                self.assertEqual(result["value"], value)
                self.assertIs(type(result["value"]), type(value))
                self.assertEqual(result["trace"][-1]["inputs"]["data"], value)
                self.assertEqual(result["trace"][-1]["status"], "succeeded")
