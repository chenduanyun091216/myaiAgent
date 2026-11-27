import ast
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import time
import unittest
from types import SimpleNamespace
from unittest.mock import patch
from urllib.request import urlopen

import uvicorn
from test.storage.network_guard import allow_loopback_port


ROOT = Path(__file__).resolve().parents[2]


def startup_options(env):
    tree = ast.parse((ROOT / 'run.py').read_text())
    main = tree.body[-1]
    namespace = {'__name__': '__main__', 'ENV': env,
                 'config': SimpleNamespace(APP_HOST='127.0.0.1', APP_PORT=28081)}
    with patch.object(uvicorn, 'run') as start, \
            patch.object(subprocess, 'run', return_value=SimpleNamespace(stdout='')), \
            patch.object(os, 'kill', side_effect=AssertionError('startup test must not signal existing processes')):
        exec(compile(ast.Module(body=[main], type_ignores=[]), 'run.py', 'exec'), namespace)
    return start.call_args.kwargs


class DevReloadTest(unittest.TestCase):
    def test_development_shutdown_is_bounded_and_production_is_unchanged(self):
        development = startup_options('development')
        self.assertTrue(development['reload'])
        self.assertEqual(development.get('timeout_graceful_shutdown'), 3)
        production = startup_options('production')
        self.assertFalse(production['reload'])
        self.assertIsNone(production.get('timeout_graceful_shutdown'))
        self.assertEqual(production['http'], 'auto')

    def test_file_change_restarts_with_open_sse_connection(self):
        options = startup_options('development')
        with socket.socket() as listener:
            listener.bind(('127.0.0.1', 0))
            port = listener.getsockname()[1]
        self.enterContext(allow_loopback_port(port))
        with tempfile.TemporaryDirectory(prefix='jxai-reload-') as directory:
            app = Path(directory) / 'reload_app.py'
            app.write_text('''import asyncio
import os
from fastapi import FastAPI
from starlette.requests import Request
from starlette.responses import StreamingResponse
app = FastAPI()
@app.middleware('http')
async def auth(request, call_next):
    return await call_next(request)
def create_app():
    return app
@app.get('/pid')
async def pid():
    return str(os.getpid())
@app.get('/jxai/apijson/manager/wichat/events')
async def events(request: Request):
    async def stream():
        yield 'data: ready\\n\\n'
        try:
            while not await request.is_disconnected():
                await asyncio.sleep(15)
                yield ': heartbeat\\n\\n'
        finally:
            print('WiChat stream cleaned up', flush=True)
    return StreamingResponse(stream(), media_type='text/event-stream')
''')
            options.update(port=port, reload_dirs=[directory], lifespan='off')
            protocol = options.pop('http', 'auto')
            if isinstance(protocol, str):
                command = 'import uvicorn; uvicorn.run("reload_app:create_app", http=%r, **%r)' % (protocol, options)
            else:
                command = (
                    f'from {protocol.__module__} import {protocol.__name__}; import uvicorn; '
                    f'uvicorn.run("reload_app:create_app", http={protocol.__name__}, **{options!r})'
                )
            with (Path(directory) / 'server.log').open('w+') as log:
                process = subprocess.Popen([sys.executable, '-c', command], cwd=directory,
                                           stdout=log, stderr=log, start_new_session=True,
                                           env={**os.environ, 'PYTHONPATH': str(ROOT)})
                stream = None
                try:
                    def wait_for_pid(previous=None):
                        deadline = time.monotonic() + 15
                        while time.monotonic() < deadline:
                            try:
                                with urlopen(f'http://127.0.0.1:{port}/pid', timeout=0.5) as response:
                                    current = response.read()
                                if current != previous:
                                    return current
                            except OSError:
                                pass
                            time.sleep(0.1)
                        log.seek(0)
                        self.fail('Server did not start/reload:\n' + log.read())

                    original = wait_for_pid()
                    stream = urlopen(f'http://127.0.0.1:{port}/jxai/apijson/manager/wichat/events', timeout=2)
                    self.assertEqual(stream.readline(), b'data: ready\n')
                    time.sleep(1.2)  # Let StatReload record the initial modification time.
                    app.write_text(app.read_text() + '\n# Trigger reload with SSE still open.\n')
                    self.assertNotEqual(wait_for_pid(original), original)
                    log.flush()
                    log.seek(0)
                    output = log.read()
                    self.assertIn('WiChat stream cleaned up', output)
                    self.assertNotIn('timeout graceful shutdown exceeded', output)
                    self.assertNotIn('Exception in ASGI application', output)
                finally:
                    if stream is not None:
                        stream.close()
                    os.killpg(process.pid, signal.SIGTERM)
                    try:
                        process.wait(timeout=5)
                    except subprocess.TimeoutExpired:
                        os.killpg(process.pid, signal.SIGKILL)
                        process.wait(timeout=5)


if __name__ == '__main__':
    unittest.main()
