"""Synthetic regression benchmark, not a production or mixed-load acceptance run.

The baseline executes the HEAD version of the affected method with owned slow
file substitutes. No application MySQL, Redis, model or file store is accessed.
"""
import argparse
import ast
import asyncio
import json
from pathlib import Path
import resource
import subprocess
import sys
import time
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))


def percentile(values, fraction):
    values = sorted(values)
    return values[min(len(values) - 1, round((len(values) - 1) * fraction))]


async def measure(mode, samples, concurrency):
    from config import config
    from models.files.storage import FileStorageError
    from models.workflow.contracts import WorkflowExecutionError
    from models.workflow.service import WorkflowService
    from models.workflow.values import render_value

    def parse_document(*_args, **_kwargs):
        return [{'document': 'synthetic'}], 'text'

    class SlowStorage:
        def get_file(self, _file_id):
            time.sleep(0.02)
            return {'original_name': 'synthetic.txt'}

        def read_bytes(self, _file_id):
            time.sleep(0.02)
            return b'synthetic'

        def file_ref(self, file_id):
            return {'file_id': file_id}

    service = WorkflowService.__new__(WorkflowService)
    service.file_storage = SlowStorage()
    if mode == 'baseline':
        source = subprocess.check_output(['git', 'show', 'HEAD:models/workflow/nodes.py'], cwd=ROOT, text=True)
        tree = ast.parse(source)
        cls = next(node for node in tree.body if isinstance(node, ast.ClassDef) and node.name == 'WorkflowNodeMixin')
        method = next(node for node in cls.body if isinstance(node, ast.AsyncFunctionDef) and node.name == '_parse_file')
        namespace = dict(asyncio=asyncio, Path=Path, config=config, render_value=render_value,
                         FileStorageError=FileStorageError, WorkflowExecutionError=WorkflowExecutionError,
                         OCR_IMAGE_EXTENSIONS=set(), parse_document=parse_document)
        exec(compile(ast.Module(body=[method], type_ignores=[]), 'HEAD:workflow_parse_file', 'exec'), namespace)
        operation = namespace['_parse_file'].__get__(service)
    else:
        operation = service._parse_file
    latencies, delays = [], []
    finished = asyncio.Event()
    slots = asyncio.Semaphore(concurrency)

    async def probe():
        while not finished.is_set():
            started = time.perf_counter()
            await asyncio.sleep(0.001)
            delays.append(max(0, time.perf_counter() - started - 0.001) * 1000)

    async def request():
        async with slots:
            started = time.perf_counter()
            result = await operation({'file': {'file_id': 'synthetic'}}, {})
            assert result['text'] == 'synthetic'
            latencies.append((time.perf_counter() - started) * 1000)

    with patch('models.workflow.nodes.parse_document', side_effect=parse_document):
        ticker = asyncio.create_task(probe())
        cpu_started, started = time.process_time(), time.perf_counter()
        await asyncio.gather(*[request() for _ in range(samples)])
        elapsed, cpu = time.perf_counter() - started, time.process_time() - cpu_started
        finished.set()
        await ticker
    return {'mode': mode, 'samples': samples, 'concurrency': concurrency,
            'throughput_per_second': round(samples / elapsed, 2),
            'request_ms': {label: round(percentile(latencies, fraction), 2) for label, fraction in [('p50', .50), ('p95', .95), ('p99', .99)]},
            'loop_delay_ms': {'p99': round(percentile(delays, .99), 2), 'max': round(max(delays), 2)},
            'cpu_seconds': round(cpu, 3), 'rss_high_water': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--mode', choices=['baseline', 'current'])
    parser.add_argument('--samples', type=int, default=32)
    parser.add_argument('--concurrency', type=int, default=8)
    args = parser.parse_args()
    if args.samples < 1 or not 1 <= args.concurrency <= 8:
        parser.error('samples must be positive; concurrency must preserve the 8-node limit')
    if args.mode:
        print(json.dumps(asyncio.run(measure(args.mode, args.samples, args.concurrency))))
    else:
        for mode in ('baseline', 'current'):
            output = subprocess.check_output([sys.executable, __file__, '--mode', mode,
                                              '--samples', str(args.samples), '--concurrency', str(args.concurrency)], text=True)
            print(output.strip())


if __name__ == '__main__':
    main()
