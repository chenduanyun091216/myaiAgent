"""Regression coverage for the workflow input/output and debugging contract."""
import asyncio
import copy
import json
import tempfile
import unittest
from unittest.mock import patch

from models.workflow.service import WorkflowService, WorkflowValidationError, WorkflowExecutionError, render_value, validate_definition
from models.workflow.execution import WorkflowCancelledError


def definition():
    return {
        'version': 2,
        'nodes': [
            {'id': 'start', 'type': 'start', 'config': {'input_params': [{'name': 'question', 'type': 'text', 'required': True}]}},
            {'id': 'code', 'type': 'python', 'config': {
                'inputs': [{'name': 'message', 'type': 'String', 'mode': 'reference', 'source': '{{ nodes.start.question }}'}],
                'code': 'output = {"answer": inputs["message"].upper()}',
                'output_params': [{'name': 'answer', 'type': 'String', 'source': '{{ result.value.answer }}'}],
            }},
            {'id': 'end', 'type': 'end', 'config': {'output_params': [{'name': 'answer', 'type': 'String', 'source': '{{ nodes.code.answer }}'}]}},
        ],
        'edges': [{'source': 'start', 'target': 'code'}, {'source': 'code', 'target': 'end'}],
    }


def parallel_definition():
    return {
        'version': 2,
        'nodes': [
            {'id': 'start', 'type': 'start', 'config': {'input_params': [{'name': 'question', 'type': 'text', 'required': True}]}},
            {'id': 'left', 'type': 'python', 'config': {'output_params': [{'name': 'answer', 'type': 'String', 'source': '{{ result.answer }}'}]}},
            {'id': 'right', 'type': 'python', 'config': {'output_params': [{'name': 'answer', 'type': 'String', 'source': '{{ result.answer }}'}]}},
            {'id': 'end', 'type': 'end', 'config': {'response_mode': 'object', 'output_params': [
                {'name': 'left', 'type': 'String', 'source': '{{ nodes.left.answer }}'},
                {'name': 'right', 'type': 'String', 'source': '{{ nodes.right.answer }}'},
            ]}},
        ],
        'edges': [
            {'source': 'start', 'target': 'left'}, {'source': 'start', 'target': 'right'},
            {'source': 'left', 'target': 'end'}, {'source': 'right', 'target': 'end'},
        ],
    }


class WorkflowContractTest(unittest.TestCase):
    def service(self):
        service = WorkflowService.__new__(WorkflowService)
        service._update_run = lambda *_args, **_kwargs: None
        service.get_run_status = lambda _run_id: None
        service.record_cancellation_progress = lambda *_args, **_kwargs: None
        return service

    def test_missing_reference_is_not_silently_empty(self):
        with self.assertRaisesRegex(WorkflowExecutionError, 'missing'):
            render_value('{{ nodes.missing.value }}', {'nodes': {}})
        self.assertEqual(render_value('{{ input.flag }}', {'input': {'flag': False}}), False)
        self.assertEqual(render_value('{{ input.count }}', {'input': {'count': 0}}), 0)

    def test_named_inputs_outputs_and_trace(self):
        service = self.service()
        with patch('common_tools.service.CommonToolsService') as sandbox_cls:
            sandbox_cls.return_value.run_python.return_value = {'output': {'answer': 'HELLO'}, 'stdout': ''}
            with tempfile.TemporaryDirectory() as directory, patch('models.workflow.service.config.WORKFLOW_RUN_DIR', directory):
                result = asyncio.run(service._execute({'id': 1, 'definition': definition()}, 'test', {'question': 'hello'}))
        self.assertEqual(result['value'], 'HELLO')
        self.assertEqual(result['nodes']['code']['answer'], 'HELLO')
        self.assertEqual(result['trace'][1]['inputs'], {'message': 'hello'})
        self.assertEqual(result['trace'][1]['status'], 'succeeded')
        self.assertGreaterEqual(result['trace'][1]['duration_ms'], 0)
        self.assertEqual(sandbox_cls.return_value.run_python.call_args.kwargs['input_data']['params'], {'message': 'hello'})

    def test_each_node_output_is_serialized_once_for_trace_and_snapshot(self):
        service = self.service()
        original = service._serialize_node_outputs
        serialized = []

        def serialize(node, result):
            serialized.append(node['id'])
            return original(node, result)

        async def execute_node(node, _context):
            if node['type'] == 'start':
                return {'question': 'hello'}
            if node['type'] == 'python':
                return {'answer': 'HELLO'}
            return {'value': 'HELLO'}

        service._serialize_node_outputs = serialize
        service._execute_node = execute_node
        result = asyncio.run(service._execute({'id': 1, 'definition': definition()}, 'test', {'question': 'hello'}))
        self.assertEqual(serialized, ['start', 'code', 'end'])
        for entry in result['trace']:
            self.assertEqual(entry['outputs'], result['nodes'][entry['node_id']])

    def test_lost_run_lease_prevents_the_next_node_from_starting(self):
        service = self.service()
        writes = 0
        started_nodes = []

        def update_run(*_args, **_kwargs):
            nonlocal writes
            writes += 1
            return 1 if writes == 1 else 0

        async def execute_node(node, _context):
            started_nodes.append(node['id'])
            return {'question': 'hello'}

        service._update_run = update_run
        service._execute_node = execute_node
        with self.assertRaisesRegex(WorkflowExecutionError, '租约已失效'):
            asyncio.run(service._execute(
                {'id': 1, 'definition': definition()}, 'test', {'question': 'hello'},
            ))
        self.assertEqual(started_nodes, ['start'])

    def test_stop_request_prevents_the_next_node_from_starting(self):
        service = self.service()
        service._update_run = lambda *_args, **_kwargs: 1
        statuses = iter(["running", "cancelling"])
        started_nodes = []
        saved_progress = []
        service.get_run_status = lambda _run_id: next(statuses)
        service.record_cancellation_progress = lambda _run_id, output: saved_progress.append(output)

        async def execute_node(node, _context):
            started_nodes.append(node['id'])
            return {'question': 'hello'}

        service._execute_node = execute_node
        with self.assertRaises(WorkflowCancelledError):
            asyncio.run(service._execute(
                {'id': 1, 'definition': definition()}, 'test', {'question': 'hello'},
            ))
        self.assertEqual(started_nodes, ['start'])
        self.assertEqual(saved_progress[-1]['trace'][0]['status'], 'succeeded')

    def test_llm_node_timeout_allows_client_timeout_to_be_reported(self):
        service = self.service()
        llm_definition = {
            'version': 2,
            'nodes': [
                {'id': 'start', 'type': 'start', 'config': {'input_params': []}},
                {'id': 'llm', 'type': 'llm', 'config': {'prompt': 'hello'}},
                {'id': 'end', 'type': 'end', 'config': {}},
            ],
            'edges': [{'source': 'start', 'target': 'llm'}, {'source': 'llm', 'target': 'end'}],
        }
        observed_timeouts = []

        async def execute_node(node, _context):
            return {'value': 'ok'}

        async def record_wait_for(awaitable, timeout):
            observed_timeouts.append(timeout)
            return await awaitable

        service._execute_node = execute_node
        with patch('models.workflow.execution.config.WORKFLOW_NODE_TIMEOUT', 1), \
                patch('models.workflow.execution.config.LLM_TIMEOUT', 60), \
                patch('models.workflow.execution.asyncio.wait_for', side_effect=record_wait_for):
            asyncio.run(service._execute({'id': 1, 'definition': llm_definition}, 'test', {}))

        self.assertEqual(observed_timeouts, [1, 65, 1])

    def test_ocr_node_reads_image_reference_and_exposes_recognized_text(self):
        service = self.service()
        definition_data = {
            'version': 2,
            'nodes': [
                {'id': 'start', 'type': 'start', 'config': {'input_params': [
                    {'name': 'image', 'type': 'file', 'required': True},
                ]}},
                {'id': 'ocr', 'type': 'ocr', 'config': {
                    'inputs': [{'name': 'image', 'type': 'File', 'source': '{{ nodes.start.image }}'}],
                    'file': '{{ params.image }}',
                    'mode': 'text', 'merge_pages': True,
                }},
                {'id': 'end', 'type': 'end', 'config': {'output_params': [
                    {'name': 'text', 'type': 'String', 'source': '{{ nodes.ocr.text }}'},
                ]}},
            ],
            'edges': [{'source': 'start', 'target': 'ocr'}, {'source': 'ocr', 'target': 'end'}],
        }

        with tempfile.TemporaryDirectory() as directory, patch('models.workflow.service.config.WORKFLOW_RUN_DIR', directory):
            image_path = f'{directory}/contract.png'
            with open(image_path, 'wb') as image_file:
                image_file.write(b'image-bytes')
            service.file_storage = None
            with patch(
                'models.workflow.nodes.recognize_file', return_value={
                'text': '识别出的图片文字', 'lines': [{'text': '识别出的图片文字', 'score': 0.99}], 'count': 1,
                },
            ) as recognize_file:
                result = asyncio.run(service._execute(
                    {'id': 1, 'definition': definition_data}, 'test', {'image': {'path': image_path}},
                ))

        self.assertEqual(result['value'], '识别出的图片文字')
        self.assertEqual(result['nodes']['ocr']['count'], 1)
        self.assertEqual(result['nodes']['ocr']['value'], '识别出的图片文字')
        self.assertNotIn('text', result['nodes']['ocr'])
        self.assertNotIn('structured', result['nodes']['ocr'])
        self.assertNotIn('output', result['nodes']['ocr'])
        self.assertNotIn('text', result['trace'][1]['outputs'])
        self.assertEqual(recognize_file.call_args.args, ('contract.png', b'image-bytes'))
        self.assertIn('stats', recognize_file.call_args.kwargs)

    def test_legacy_table_ocr_workflow_keeps_draft_and_blocks_run(self):
        from models.workflow.definition import retired_ocr_issues, validate_definition
        from models.workflow.contracts import WorkflowValidationError

        for mode in ('auto', 'structured'):
            with self.subTest(mode=mode):
                definition = {
                    'nodes': [
                        {'id': 'start', 'type': 'start'},
                        {'id': 'ocr', 'name': '读表格', 'type': 'ocr', 'config': {'mode': mode}},
                        {'id': 'end', 'type': 'end', 'config': {'output': '{{ nodes.ocr.value.tables }}'}},
                    ],
                    'edges': [{'source': 'start', 'target': 'ocr'}, {'source': 'ocr', 'target': 'end'}],
                }
                draft = validate_definition(definition, runnable=False)
                self.assertEqual(draft['nodes'][1]['config']['mode'], mode)
                self.assertTrue(any('nodes.ocr.value.tables' in item for item in retired_ocr_issues(draft)))
                with self.assertRaisesRegex(WorkflowValidationError, '读表格.*ocr.*已退役'):
                    validate_definition(draft)

    def test_ocr_rejects_unknown_recognition_mode(self):
        service = self.service()
        with self.assertRaisesRegex(WorkflowExecutionError, 'OCR 识别模式'):
            asyncio.run(service._ocr({'file': {'file_id': 'unused'}, 'mode': 'table'}, {}))

    def test_ocr_node_accepts_multiple_images_and_mixed_documents_in_input_order(self):
        service = self.service()
        with tempfile.TemporaryDirectory() as directory, patch(
            'models.workflow.nodes.config.WORKFLOW_RUN_DIR', directory,
        ):
            files = []
            for name in ('first.png', 'scan.pdf', 'mixed.docx', 'last.jpg'):
                path = f'{directory}/{name}'
                with open(path, 'wb') as output:
                    output.write(name.encode())
                files.append({'path': path})
            service.file_storage = None

            def recognize(filename, _data, stats=None):
                stats['total_ms'] = 1.0
                return {
                    'text': filename,
                    'lines': [{'text': filename, 'score': 0.9}],
                    'count': 1,
                }

            with patch('models.workflow.nodes.recognize_file', side_effect=recognize) as recognize_file:
                result = asyncio.run(service._ocr({'file': '{{ input.files }}'}, {'input': {'files': files}}))

        self.assertEqual(result['text'], 'first.png\n\nscan.pdf\n\nmixed.docx\n\nlast.jpg')
        self.assertEqual(result['count'], 4)
        self.assertEqual(
            [row[0][0] for row in recognize_file.call_args_list],
            ['first.png', 'scan.pdf', 'mixed.docx', 'last.jpg'],
        )

    def test_workflow_parse_file_enables_scanned_pdf_ocr(self):
        service = self.service()
        with tempfile.TemporaryDirectory() as directory, patch(
            'models.workflow.nodes.config.WORKFLOW_RUN_DIR', directory,
        ):
            path = f'{directory}/scan.pdf'
            with open(path, 'wb') as output:
                output.write(b'pdf')
            service.file_storage = None
            with patch('models.workflow.nodes.parse_document', return_value=([{'document': '扫描页文字'}], 'pdf')) as parse:
                result = asyncio.run(service._parse_file({'file': {'path': path}}, {}))

        self.assertEqual(result['text'], '扫描页文字')
        self.assertTrue(parse.call_args.kwargs['ocr_scanned_pdf'])

    def test_required_and_input_types(self):
        service = self.service()
        node = definition()['nodes'][0]
        for bad in ({}, {'question': 7}):
            with self.subTest(bad=bad), self.assertRaises((WorkflowValidationError, WorkflowExecutionError)):
                asyncio.run(service._execute_node(node, {'input': bad, 'nodes': {}}))

    def test_duplicate_and_unavailable_reference_validation(self):
        duplicate = definition()
        duplicate['nodes'][1]['config']['inputs'] *= 2
        with self.assertRaisesRegex(WorkflowValidationError, '重复'):
            validate_definition(duplicate)
        invalid = definition()
        invalid['nodes'][1]['config']['inputs'][0]['source'] = '{{ nodes.end.answer }}'
        with self.assertRaisesRegex(WorkflowValidationError, '上游'):
            validate_definition(invalid)

    def test_fanout_and_partial_branch_are_allowed(self):
        fanout = definition()
        fanout['edges'].append({'source': 'start', 'target': 'end'})
        self.assertEqual(len(validate_definition(fanout)['edges']), 3)
        partial = definition()
        partial['nodes'][1] = {'id': 'code', 'type': 'condition', 'config': {
            'left': True,
            'output_params': [{'name': 'answer', 'type': 'String', 'source': '{{ result.value }}'}],
        }}
        partial['edges'][1]['when'] = 'true'
        self.assertEqual(len(validate_definition(partial)['edges']), 2)

    def test_parallel_fanout_overlaps_and_join_waits_for_both_nodes(self):
        service = self.service()
        original_execute_node = service._execute_node
        both_started = asyncio.Event()
        started, finished, join_snapshot = set(), set(), []

        async def execute_node(node, context):
            if node['id'] in {'left', 'right'}:
                started.add(node['id'])
                if len(started) == 2:
                    both_started.set()
                await asyncio.wait_for(both_started.wait(), timeout=0.5)
                await asyncio.sleep(0.01 if node['id'] == 'left' else 0.04)
                finished.add(node['id'])
                return {'answer': node['id']}
            if node['id'] == 'end':
                join_snapshot.extend(finished)
            return await original_execute_node(node, context)

        service._execute_node = execute_node
        result = asyncio.run(service._execute({'id': 1, 'definition': parallel_definition()}, 'test', {'question': 'hi'}))
        self.assertEqual(started, {'left', 'right'})
        self.assertEqual(finished, {'left', 'right'})
        self.assertEqual(set(join_snapshot), {'left', 'right'})
        self.assertEqual(result['value'], {'left': 'left', 'right': 'right'})

    def test_parallel_failure_waits_for_sibling_and_preserves_both_traces(self):
        service = self.service()
        updates = []
        service._update_run = lambda *args, **kwargs: updates.append(copy.deepcopy(kwargs))
        original_execute_node = service._execute_node
        sibling_finished = []

        async def execute_node(node, context):
            if node['id'] == 'left':
                await asyncio.sleep(0.01)
                raise WorkflowExecutionError('left failed')
            if node['id'] == 'right':
                await asyncio.sleep(0.04)
                sibling_finished.append(True)
                return {'answer': 'right'}
            return await original_execute_node(node, context)

        service._execute_node = execute_node
        with self.assertRaisesRegex(WorkflowExecutionError, 'left failed'):
            asyncio.run(service._execute({'id': 1, 'definition': parallel_definition()}, 'test', {'question': 'hi'}))
        self.assertEqual(sibling_finished, [True])
        trace = updates[-1]['output_json']['trace']
        self.assertEqual({item['node_id']: item['status'] for item in trace}, {'start': 'succeeded', 'left': 'failed', 'right': 'succeeded'})

    def test_fanout_runs_every_downstream_node_and_joins_once(self):
        service = self.service()
        fanout = {
            'version': 2,
            'nodes': [
                {'id': 'start', 'type': 'start', 'config': {'input_params': [{'name': 'question', 'type': 'text', 'required': True}]}},
                {'id': 'upper', 'type': 'python', 'config': {
                    'inputs': [{'name': 'message', 'type': 'String', 'mode': 'reference', 'source': '{{ nodes.start.question }}'}],
                    'code': 'output = {"answer": inputs["message"].upper()}',
                    'output_params': [{'name': 'answer', 'type': 'String', 'source': '{{ result.value.answer }}'}],
                }},
                {'id': 'lower', 'type': 'python', 'config': {
                    'inputs': [{'name': 'message', 'type': 'String', 'mode': 'reference', 'source': '{{ nodes.start.question }}'}],
                    'code': 'output = {"answer": inputs["message"].lower()}',
                    'output_params': [{'name': 'answer', 'type': 'String', 'source': '{{ result.value.answer }}'}],
                }},
                {'id': 'end', 'type': 'end', 'config': {
                    'response_mode': 'template',
                    'template': '{{ outputs.up }}|{{ outputs.low }}',
                    'output_params': [
                        {'name': 'up', 'type': 'String', 'source': '{{ nodes.upper.answer }}'},
                        {'name': 'low', 'type': 'String', 'source': '{{ nodes.lower.answer }}'},
                    ],
                }},
            ],
            'edges': [
                {'source': 'start', 'target': 'upper'},
                {'source': 'start', 'target': 'lower'},
                {'source': 'upper', 'target': 'end'},
                {'source': 'lower', 'target': 'end'},
            ],
        }
        def run_python(_code, input_data=None, **_kwargs):
            message = input_data['params']['message']
            answer = message.upper() if '.upper()' in _code else message.lower()
            return {'output': {'answer': answer}, 'stdout': ''}

        with patch('common_tools.service.CommonToolsService') as sandbox_cls:
            sandbox_cls.return_value.run_python.side_effect = run_python
            with tempfile.TemporaryDirectory() as directory, patch('models.workflow.service.config.WORKFLOW_RUN_DIR', directory):
                result = asyncio.run(service._execute({'id': 1, 'definition': fanout}, 'test', {'question': 'Hi'}))
        # 两条下游都会执行，汇合到结束节点的连线只跑一次，且两个分支的输出都已就绪。
        self.assertEqual([item['node_id'] for item in result['trace']], ['start', 'upper', 'lower', 'end'])
        self.assertEqual(result['value'], 'HI|hi')

    def test_condition_route_skips_the_other_branch(self):
        service = self.service()
        branch = {
            'version': 2,
            'nodes': [
                {'id': 'start', 'type': 'start', 'config': {'input_params': [{'name': 'question', 'type': 'text', 'required': True}]}},
                {'id': 'code', 'type': 'condition', 'config': {'left': '{{ params.question }}', 'operator': 'equals', 'right': 'no'}},
                {'id': 'other', 'type': 'python', 'config': {'code': "output = 'unused'"}},
                {'id': 'end', 'type': 'end', 'config': {'output_params': [{'name': 'question', 'type': 'String', 'source': '{{ nodes.start.question }}'}]}},
            ],
            'edges': [
                {'source': 'start', 'target': 'code'},
                {'source': 'code', 'target': 'end', 'when': 'false'},
                {'source': 'code', 'target': 'other', 'when': 'true'},
                {'source': 'other', 'target': 'end'},
            ],
        }
        # 条件节点既没有声明本节点参数，也没有单独的入参绑定，这里直接用开始节点的输出。
        branch['nodes'][1]['config']['inputs'] = [{'name': 'question', 'type': 'String', 'mode': 'reference', 'source': '{{ nodes.start.question }}'}]
        with tempfile.TemporaryDirectory() as directory, patch('models.workflow.service.config.WORKFLOW_RUN_DIR', directory):
            result = asyncio.run(service._execute({'id': 1, 'definition': branch}, 'test', {'question': 'hi'}))
        # 条件不成立只走 false 分支：true 分支的 other 节点不执行，结束节点只跑一次。
        self.assertEqual([item['node_id'] for item in result['trace']], ['start', 'code', 'end'])
        self.assertEqual(result['value'], 'hi')

    def test_failure_retains_prior_trace_and_failing_node(self):
        service = self.service()
        updates = []
        service._update_run = lambda *args, **kwargs: updates.append(copy.deepcopy(kwargs))
        bad = definition()
        bad['nodes'][1]['config']['code'] = 'raise ValueError("deliberate failure")'
        with patch('common_tools.service.CommonToolsService') as sandbox_cls:
            sandbox_cls.return_value.run_python.side_effect = RuntimeError('deliberate failure')
            with tempfile.TemporaryDirectory() as directory, patch('models.workflow.service.config.WORKFLOW_RUN_DIR', directory):
                with self.assertRaises(WorkflowExecutionError):
                    asyncio.run(service._execute({'id': 1, 'definition': bad}, 'test', {'question': 'hello'}))
        trace = updates[-1]['output_json']['trace']
        self.assertEqual([item['status'] for item in trace], ['succeeded', 'failed'])
        self.assertIn('deliberate failure', trace[-1]['error'])

    def test_typed_bindings_preserve_literals(self):
        service = self.service()
        node = {'id': 'code', 'type': 'python', 'config': {'inputs': [
            {'name': 'flag', 'type': 'Boolean', 'mode': 'constant', 'value': False},
            {'name': 'count', 'type': 'Integer', 'mode': 'constant', 'value': 0},
            {'name': 'literal', 'type': 'String', 'mode': 'constant', 'value': '{{ nodes.secret.value }}'},
        ], 'code': 'output = inputs'}}
        with patch('common_tools.service.CommonToolsService') as sandbox_cls:
            sandbox_cls.return_value.run_python.side_effect = lambda _code, input_data=None, **_kwargs: {
                'output': input_data['params'], 'stdout': '',
            }
            with tempfile.TemporaryDirectory() as directory, patch('models.workflow.service.config.WORKFLOW_RUN_DIR', directory):
                result = asyncio.run(service._execute_node(node, {'input': {}, 'nodes': {}}))
        self.assertEqual(result['output'], {'flag': False, 'count': 0, 'literal': '{{ nodes.secret.value }}'})

    def test_llm_named_prompt_and_structured_output(self):
        from unittest.mock import AsyncMock
        llm = AsyncMock()
        llm.achat.return_value = {'success': True, 'data': {'choices': [{'message': {'content': '结果如下：```json\n{"answer": "hello",}\n```'}}]}}
        node = {'id': 'llm', 'type': 'llm', 'config': {
            'inputs': [{'name': 'query', 'type': 'String', 'mode': 'reference', 'source': '{{ nodes.start.question }}'}],
            'prompt': 'Answer: {{ params.query }}', 'system_prompt': 'Be brief', 'output_format': 'json',
            'output_params': [{'name': 'answer', 'type': 'String', 'source': '{{ result.value.answer }}'}],
        }}
        with patch('models.workflow.service.get_llm_client', return_value=llm):
            result = asyncio.run(self.service()._execute_node(node, {'input': {}, 'nodes': {'start': {'question': 'test'}}}))
        self.assertEqual(result['answer'], 'hello')
        self.assertEqual(json.loads(result['content']), {'answer': 'hello'})
        self.assertEqual(llm.achat.call_args.kwargs['messages'][-1]['content'], 'Answer: test')
        self.assertIn('只输出一个合法的 JSON 值', llm.achat.call_args.kwargs['messages'][0]['content'])
        llm.achat.assert_awaited_once()

    def test_llm_json_output_retries_once_when_model_returns_plain_text(self):
        from unittest.mock import AsyncMock
        llm = AsyncMock()
        llm.achat.side_effect = [
            {'success': True, 'data': {'choices': [{'message': {'content': 'Here is the answer: hello'}}]}},
            {'success': True, 'data': {'choices': [{'message': {'content': '{"answer":"hello"}'}}]}},
        ]
        node = {'id': 'llm', 'type': 'llm', 'config': {
            'inputs': [{'name': 'query', 'type': 'String', 'mode': 'reference', 'source': '{{ nodes.start.question }}'}],
            'prompt': 'Answer: {{ params.query }}', 'output_format': 'json',
            'output_params': [{'name': 'answer', 'type': 'String', 'source': '{{ result.value.answer }}'}],
        }}

        context = {'input': {}, 'nodes': {'start': {'question': 'test'}}}
        with patch('models.workflow.service.get_llm_client', return_value=llm):
            result = asyncio.run(self.service()._execute_node(node, context))

        self.assertEqual(result['answer'], 'hello')
        self.assertEqual(json.loads(result['content']), {'answer': 'hello'})
        self.assertEqual(llm.achat.await_count, 2)
        self.assertEqual(context['metrics']['retry_count'], 1)
        self.assertEqual(len(context['metrics']['attempts']), 2)
        self.assertEqual(result['content'], '{"answer":"hello"}')
        self.assertIn('合法 JSON', llm.achat.await_args.kwargs['messages'][-1]['content'])

    def test_llm_json_output_fails_after_invalid_retry(self):
        from unittest.mock import AsyncMock
        llm = AsyncMock()
        llm.achat.return_value = {'success': True, 'data': {'choices': [{'message': {'content': 'plain text'}}]}}
        node = {'id': 'llm', 'type': 'llm', 'config': {'prompt': 'Answer', 'output_format': 'json'}}

        with patch('models.workflow.service.get_llm_client', return_value=llm):
            with self.assertRaisesRegex(WorkflowExecutionError, '不是合法 JSON'):
                asyncio.run(self.service()._execute_node(node, {'input': {}, 'nodes': {}}))

        self.assertEqual(llm.achat.await_count, 2)

    def test_http_editor_query_and_body_reach_client(self):
        from unittest.mock import AsyncMock, Mock
        response = Mock(status_code=200, headers={})
        response.json.return_value = {'ok': True}
        client = AsyncMock()
        client.request.return_value = response
        client.__aenter__.return_value = client
        with patch('models.workflow.service.httpx.AsyncClient', return_value=client):
            result = asyncio.run(self.service()._run_http({'url': 'https://example.com', 'method': 'POST', 'query_params': {'q': '{{ params.q }}'}, 'body': {'count': '{{ params.n }}'}}, {'params': {'q': 'hi', 'n': 0}}))
        self.assertEqual(client.request.call_args.kwargs['params'], {'q': 'hi'})
        self.assertEqual(client.request.call_args.kwargs['json'], {'count': 0})
        self.assertEqual(result['body'], {'ok': True})

    def test_http_node_sends_multipart_fields_and_runtime_files(self):
        import httpx
        file_ref = {'file_id': 'uploaded-id', 'filename': 'evaluation.pdf', 'media_type': 'application/pdf'}
        config = {
            'url': 'http://127.0.0.1:28081/jxai/apijson/scene/ocr_evaluation/parse',
            'method': 'POST',
            'body_type': 'multipart',
            'headers': {
                'Content-Type': 'application/json', 'X-Request-Encrypted': 'AES',
                'Cookie': 'manual=value', 'Authorization': 'Bearer manual-token',
            },
            'body': {
                'fields': {'columns': ['title', 'actual_score']},
                'files': {'file': '{{ input.files }}'},
            },
        }
        context = {
            'input': {'files': [file_ref]},
            'runtime_files': {'uploaded-id': b'%PDF-1.7'},
        }
        requests = []

        async def receive_request(request):
            requests.append(request)
            return httpx.Response(200, json={'success': True, 'data': {'result': 'parsed'}})

        client = httpx.AsyncClient(transport=httpx.MockTransport(receive_request))
        request_auth = {'origin': 'http://127.0.0.1:28081'}
        with patch('models.workflow.nodes.httpx.AsyncClient', return_value=client):
            result = asyncio.run(self.service()._run_http(config, context, request_auth))

        request = requests[0]
        self.assertTrue(request.headers['content-type'].startswith('multipart/form-data; boundary='))
        self.assertIn('x-jxai-workflow-internal', request.headers)
        self.assertNotIn('x-request-encrypted', request.headers)
        self.assertNotIn('cookie', request.headers)
        self.assertNotIn('authorization', request.headers)
        request_body = request.content.decode('latin-1')
        self.assertIn('name="columns"\r\n\r\n["title", "actual_score"]', request_body)
        self.assertIn('name="file"; filename="evaluation.pdf"', request_body)
        self.assertIn('Content-Type: application/pdf\r\n\r\n%PDF-1.7', request_body)
        self.assertEqual(result['body']['data'], {'result': 'parsed'})

    def test_http_node_sends_multipart_content_type_without_file_parts(self):
        import httpx
        requests = []

        async def receive_request(request):
            requests.append(request)
            return httpx.Response(200, json={'ok': True})

        client = httpx.AsyncClient(transport=httpx.MockTransport(receive_request))
        with patch('models.workflow.nodes.httpx.AsyncClient', return_value=client):
            asyncio.run(self.service()._run_http({
                'url': 'https://example.com/upload', 'method': 'POST', 'body_type': 'multipart',
                'body': {'fields': {'columns': ['title', 'actual_score']}, 'files': {}},
            }, {'input': {}, 'nodes': {}}))

        request = requests[0]
        self.assertTrue(request.headers['content-type'].startswith('multipart/form-data; boundary='))
        self.assertIn('name="columns"\r\n\r\n["title", "actual_score"]', request.content.decode())

    def test_http_node_rejects_multipart_file_field_at_top_level(self):
        with self.assertRaisesRegex(WorkflowExecutionError, '顶层仅支持 fields 和 files'):
            asyncio.run(self.service()._run_http({
                'url': 'https://example.com/upload', 'method': 'POST', 'body_type': 'multipart',
                'body': {'fields': {'columns': ['title', 'of_id']}, 'file': '{{ params.http_input }}'},
            }, {'params': {'http_input': {'file_id': 'uploaded-id'}}, 'input': {}, 'nodes': {}}))

    def test_http_node_sends_same_system_json_requests_as_plain_internal_calls(self):
        import httpx
        requests = []

        async def receive_request(request):
            requests.append(request)
            return httpx.Response(200, json={'success': True, 'data': {'ok': True}})

        client = httpx.AsyncClient(transport=httpx.MockTransport(receive_request))
        payload = {'question': '中文', 'score': 0}
        with patch('models.workflow.nodes.httpx.AsyncClient', return_value=client):
            result = asyncio.run(self.service()._run_http({
                'url': 'http://127.0.0.1:28081/jxai/apijson/manager/dashboard/query',
                'method': 'POST', 'body': payload,
            }, {}))

        request = requests[0]
        self.assertEqual(request.headers['content-type'], 'application/json')
        self.assertIn('x-jxai-workflow-internal', request.headers)
        self.assertNotIn('x-request-encrypted', request.headers)
        self.assertNotIn('x-manager-crypto', request.headers)
        self.assertNotIn('cookie', request.headers)
        self.assertEqual(json.loads(request.content), payload)
        self.assertEqual(result['body'], {'success': True, 'data': {'ok': True}})

    def test_http_node_marks_only_same_system_api_calls_as_internal(self):
        from unittest.mock import AsyncMock, Mock
        response = Mock(status_code=200, headers={})
        response.json.return_value = {'ok': True}
        client = AsyncMock()
        client.request.return_value = response
        client.__aenter__.return_value = client
        request_auth = {'origin': 'https://app.example.com'}
        with patch('models.workflow.service.httpx.AsyncClient', return_value=client):
            asyncio.run(self.service()._run_http(
                {'url': 'https://app.example.com/jxai/apijson/manager/dashboard'},
                {}, request_auth,
            ))
            same_origin_headers = client.request.call_args.kwargs['headers']
            asyncio.run(self.service()._run_http(
                {'url': 'https://external.example/api'},
                {}, request_auth,
            ))
            external_headers = client.request.call_args.kwargs['headers']
            asyncio.run(self.service()._run_http(
                {'url': 'https://app.example.com/jxai/manager'},
                {}, request_auth,
            ))
            non_api_headers = client.request.call_args.kwargs['headers']
            asyncio.run(self.service()._run_http(
                {'url': 'https://app.example.com/jxai/apijson/manager/dashboard', 'headers': {'cookie': 'manual=value'}},
                {}, request_auth,
            ))
            explicit_cookie_headers = client.request.call_args.kwargs['headers']
            with patch('models.workflow.nodes.config.APP_HOST', '0.0.0.0'), patch('models.workflow.nodes.config.APP_PORT', 28081):
                asyncio.run(self.service()._run_http(
                    {'url': 'http://127.0.0.1:28081/jxai/apijson/manager/dashboard'},
                    {},
                ))
                local_alias_headers = client.request.call_args.kwargs['headers']
                asyncio.run(self.service()._run_http(
                    {'url': 'http://127.0.0.1:28082/jxai/apijson/manager/dashboard'},
                    {},
                ))
                wrong_port_headers = client.request.call_args.kwargs['headers']

        self.assertIn('X-JXAI-Workflow-Internal', same_origin_headers)
        self.assertNotIn('Cookie', same_origin_headers)
        self.assertNotIn('X-Manager-Crypto', same_origin_headers)
        self.assertNotIn('X-JXAI-Workflow-Internal', external_headers)
        self.assertNotIn('X-JXAI-Workflow-Internal', non_api_headers)
        self.assertNotIn('cookie', explicit_cookie_headers)
        self.assertIn('X-JXAI-Workflow-Internal', local_alias_headers)
        self.assertNotIn('X-JXAI-Workflow-Internal', wrong_port_headers)

    def test_execution_passes_request_auth_only_to_http_node(self):
        from unittest.mock import AsyncMock
        workflow = {'id': 7, 'definition': {
            'version': 2,
            'nodes': [
                {'id': 'start', 'type': 'start', 'config': {'input_params': []}},
                {'id': 'request', 'type': 'http', 'config': {'url': 'https://app.example.com/jxai/apijson/manager/dashboard'}},
                {'id': 'end', 'type': 'end'},
            ],
            'edges': [{'source': 'start', 'target': 'request'}, {'source': 'request', 'target': 'end'}],
        }}
        request_auth = {'origin': 'https://app.example.com'}
        service = self.service()
        service._update_run = lambda *_args, **_kwargs: 1
        service._run_http = AsyncMock(return_value={
            'status_code': 200, 'headers': {}, 'body': {'ok': True}, 'value': {'ok': True},
        })

        asyncio.run(service._execute(workflow, 'a' * 32, {}, request_auth=request_auth))

        http_context = service._run_http.call_args.args[1]
        self.assertEqual(service._run_http.call_args.args[2], request_auth)
        self.assertNotIn('request_auth', http_context)

    def test_end_template_can_use_multiple_named_outputs(self):
        node = {'id': 'end', 'type': 'end', 'config': {'response_mode': 'template', 'template': '{{ outputs.title }}: {{ outputs.count }}', 'output_params': [
            {'name': 'title', 'type': 'String', 'source': '{{ nodes.code.title }}'},
            {'name': 'count', 'type': 'Integer', 'source': '{{ nodes.code.count }}'},
        ]}}
        result = asyncio.run(self.service()._execute_node(node, {'input': {}, 'nodes': {'code': {'title': '总数', 'count': 0}}}))
        self.assertEqual(result['value'], '总数: 0')

    def test_drafts_can_save_incomplete_graph_but_cannot_run(self):
        draft = definition()
        draft['edges'] = []
        self.assertEqual(validate_definition(draft, runnable=False)['edges'], [])
        with self.assertRaises(WorkflowValidationError):
            validate_definition(draft)

    def test_node_timeout_is_recorded(self):
        from unittest.mock import AsyncMock
        service = self.service()
        updates = []
        service._update_run = lambda *args, **kwargs: updates.append(copy.deepcopy(kwargs))
        service._execute_node = AsyncMock(side_effect=asyncio.TimeoutError)
        with self.assertRaisesRegex(WorkflowExecutionError, '超过'):
            asyncio.run(service._execute({'id': 1, 'definition': definition()}, 'test', {'question': 'hi'}))
        self.assertEqual(updates[-1]['output_json']['trace'][0]['status'], 'failed')


if __name__ == '__main__':
    unittest.main()
