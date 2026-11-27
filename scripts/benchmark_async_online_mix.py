"""Controlled component mix; creates socket-only QA MySQL and disposable Redis.

Baseline models legacy boundaries (sync driver in a worker, sync vector IO on
the loop, one async HTTP client per stream); it is not a full HEAD application run.
"""
import argparse
import asyncio
from collections import defaultdict
from contextlib import asynccontextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import resource
import socket as socket_module
import sys
import tempfile
import threading
import time

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import httpx
import pymysql
import redis
from sqlalchemy import create_engine, text
from sqlalchemy.engine import URL
from sqlalchemy.ext.asyncio import create_async_engine
from sqlalchemy.pool import QueuePool

from client.async_mysql_client import AsyncMySQLClient
from client.async_resources import async_resource_scope
from scripts.benchmark_workflow_async_boundary import percentile
from test.manager.async_cache_redis_test import AsyncCacheRedisTest
from test.storage.async_mysql_test import AsyncMySQLTest
from test.storage.network_guard import allow_loopback_port
from utils.async_boundary import call_service


class Model(BaseHTTPRequestHandler):
    protocol_version = 'HTTP/1.1'

    def log_message(self, *_args):
        pass

    def handle(self):
        try:
            super().handle()
        except ConnectionResetError:
            pass  # expected when the stream is cancelled between frames

    def setup(self):
        super().setup()
        self.connection.setsockopt(socket_module.IPPROTO_TCP, socket_module.TCP_NODELAY, 1)
        with self.server.counter_lock:
            self.server.accepted += 1

    def do_GET(self):
        events = [b'data: one\n\n', b'data: two\n\n', b'data: three\n\n']
        self.send_response(200)
        self.send_header('Content-Type', 'text/event-stream')
        self.send_header('Content-Length', str(sum(map(len, events))))
        self.end_headers()
        try:
            for event in events:
                time.sleep(.015 if self.path == '/slow' else .004)
                self.wfile.write(event)
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            pass


def timing(values):
    return {name: round(percentile(values, p), 3) if values else None
            for name, p in [('p50', .50), ('p95', .95), ('p99', .99)]}


async def measure(mode, case, count, concurrency, socket, redis_socket, path, url, server, resources):
    native = mode == 'native'
    sync_redis = redis.Redis(unix_socket_path=redis_socket, decode_responses=True, max_connections=4)
    probe_redis = redis.Redis(unix_socket_path=redis_socket, decode_responses=True, max_connections=1)
    await resources.redis.set('bench:dashboard', 'ready')
    sync_engine = create_engine(URL.create('mysql+pymysql', username='root', database='async_qa',
                                           query={'unix_socket': socket}), pool_size=2, max_overflow=0)
    async_engine = create_async_engine(URL.create('mysql+aiomysql', username='root', database='async_qa',
                                                  query={'unix_socket': socket}), pool_size=2, max_overflow=0)
    sync_raw_pool = QueuePool(lambda: pymysql.connect(unix_socket=socket, user='root', database='async_qa'),
                              pool_size=1, max_overflow=0)
    raw = await AsyncMySQLClient.create(unix_socket=socket, user='root', db='async_qa')
    native_http = await resources.http_client('benchmark', transport=httpx.AsyncHTTPTransport(
        trust_env=False, limits=httpx.Limits(max_connections=20, max_keepalive_connections=10)))
    gates = {key: asyncio.Semaphore(limit) for key, limit in [('orm', 2), ('raw', 1), ('redis', 4), ('thread', 8)]}
    waits, latencies = defaultdict(list), defaultdict(list)
    lag, first, gaps = [], [], []
    counts = defaultdict(int)
    done = asyncio.Event()
    accepted = server.accepted

    @asynccontextmanager
    async def slot(key):
        started = time.perf_counter()
        async with gates[key]:
            waits[key].append((time.perf_counter() - started) * 1000)
            yield

    async def worker(fn, *args):
        async with slot('thread'):
            return await call_service(fn, *args)

    def sync_orm():
        with sync_engine.connect() as connection:
            return connection.execute(text('SELECT 1')).scalar()

    async def metadata():
        async with slot('orm'):
            if native:
                async with async_engine.connect() as connection:
                    value = await connection.scalar(text('SELECT 1'))
            else:
                value = await worker(sync_orm)
        assert value == 1
        async with slot('redis'):
            if native:
                value = await resources.redis.get('bench:dashboard')
            else:
                value = await worker(sync_redis.get, 'bench:dashboard')
        assert value == 'ready'

    def sync_raw(seconds):
        connection = sync_raw_pool.connect()
        try:
            with connection.cursor() as cursor:
                cursor.execute('SELECT SLEEP(%s)', (seconds,))
                cursor.fetchone()
        finally:
            connection.close()

    async def stream(client, endpoint):
        async with client.stream('GET', url + endpoint) as response:
            response.raise_for_status()
            return [time.perf_counter() async for line in response.aiter_lines() if line.startswith('data:')]

    async def chat(endpoint, started):
        if native:
            frames = await stream(native_http, endpoint)
        else:
            async with httpx.AsyncClient(trust_env=False) as client:
                frames = await stream(client, endpoint)
        assert len(frames) == 3
        first.append((frames[0] - started) * 1000)
        gaps.extend((right - left) * 1000 for left, right in zip(frames, frames[1:]))

    def vector():
        assert path.read_bytes() == b'qa-vector-source'
        # Controlled synchronous vector/parser latency, same in both runs.
        time.sleep(.012)

    async def sql(seconds):
        async with slot('raw'):
            if native:
                await raw.execute_query('SELECT SLEEP(%s)', (seconds,))
            else:
                await worker(sync_raw, seconds)

    mixes = {
        'dashboard_chat': ('dashboard', 'chat', 'dashboard', 'chat'),
        'slow_sql_short': ('sql', 'dashboard', 'dashboard', 'dashboard'),
        'file_vector_chat': ('vector', 'file', 'chat', 'dashboard'),
        'cancel_slow': ('cancel_sql', 'slow_chat', 'cancel_chat', 'dashboard'),
    }
    admission = asyncio.Semaphore(concurrency)

    async def request(index):
        kind = mixes[case][index % 4]
        async with admission:
            started = time.perf_counter()
            try:
                if kind == 'dashboard':
                    await metadata()
                elif kind == 'file':
                    await metadata()
                    assert await worker(path.read_bytes) == b'qa-vector-source'
                elif kind == 'vector':
                    if native:
                        await worker(vector)
                    else:
                        vector()
                elif kind in ('chat', 'slow_chat'):
                    await chat('/slow' if kind == 'slow_chat' else '/chat', started)
                elif kind == 'sql':
                    await sql(.035)
                else:
                    try:
                        async with asyncio.timeout(.025):
                            if kind == 'cancel_sql':
                                await sql(.08)
                            else:
                                await chat('/slow', started)
                    except TimeoutError:
                        counts['expected_cancellations'] += 1
                    else:
                        counts['missed_cancellations'] += 1
                counts['completed'] += 1
            except TimeoutError:
                counts['unexpected_timeouts'] += 1
            except Exception:
                counts['errors'] += 1
                raise
            finally:
                latencies[kind].append((time.perf_counter() - started) * 1000)

    peaks = {'mysql': 0, 'redis': 0}

    def sample_connections():
        with pymysql.connect(unix_socket=socket, user='root') as connection:
            with connection.cursor() as cursor:
                cursor.execute("SHOW STATUS LIKE 'Threads_connected'")
                mysql_count = int(cursor.fetchone()[1]) - 1
        return mysql_count, probe_redis.info('clients')['connected_clients'] - 1

    async def connection_probe():
        while not done.is_set():
            mysql_count, redis_count = await asyncio.to_thread(sample_connections)
            peaks['mysql'] = max(peaks['mysql'], mysql_count)
            peaks['redis'] = max(peaks['redis'], redis_count)
            await asyncio.sleep(.01)

    async def loop_probe():
        while not done.is_set():
            started = time.perf_counter()
            await asyncio.sleep(.002)
            lag.append(max(0, time.perf_counter() - started - .002) * 1000)

    try:
        await metadata()
        cpu, started = time.process_time(), time.perf_counter()
        probes = [asyncio.create_task(fn()) for fn in (loop_probe, connection_probe)]
        try:
            await asyncio.gather(*(request(index) for index in range(count)), return_exceptions=True)
        finally:
            done.set()
            await asyncio.gather(*probes)
        if counts['errors'] or counts['unexpected_timeouts'] or counts['missed_cancellations']:
            raise RuntimeError(f"Unexpected benchmark outcomes: {dict(counts)}")
        return {
            'mode': mode, 'mix': case, 'samples': count, 'concurrency': concurrency,
            'throughput_s': round(count / (time.perf_counter() - started), 2),
            'latency_ms': timing([v for values in latencies.values() for v in values]),
            'by_kind_ms': {key: timing(values) for key, values in latencies.items()},
            'loop_lag_ms': timing(lag), 'admission_wait_ms': {key: timing(values) for key, values in waits.items()},
            'sse_first_ms': timing(first), 'sse_gap_ms': timing(gaps), 'connections_sampled_peak': peaks,
            'http_connections_opened': server.accepted - accepted,
            'cpu_seconds': round(time.process_time() - cpu, 4),
            'rss_process_high_water': resource.getrusage(resource.RUSAGE_SELF).ru_maxrss,
            'counts': dict(counts),
        }
    finally:
        await raw.aclose()
        await async_engine.dispose()
        await asyncio.to_thread(sync_engine.dispose)
        await asyncio.to_thread(sync_raw_pool.dispose)
        await asyncio.to_thread(sync_redis.close)
        await asyncio.to_thread(probe_redis.close)


async def main(args, server):
    fixture = AsyncCacheRedisTest()
    started = False
    try:
        await fixture.asyncSetUp()
        started = True
        await fixture.client.aclose()  # exclude the fixture startup connection from sampling
        with tempfile.TemporaryDirectory(prefix='jxai-async-mix.') as directory:
            path = Path(directory) / 'source.txt'
            path.write_bytes(b'qa-vector-source')
            port = server.server_address[1]
            with allow_loopback_port(port):
                for case in ('dashboard_chat', 'slow_sql_short', 'file_vector_chat', 'cancel_slow'):
                    for mode in args.order.split(','):
                        async with async_resource_scope() as resources:
                            resources.redis = redis.asyncio.Redis(unix_socket_path=fixture.socket, decode_responses=True)
                            result = await measure(mode, case, args.samples, args.concurrency,
                                                   AsyncMySQLTest.socket, fixture.socket, path,
                                                   f'http://127.0.0.1:{port}', server, resources)
                        print(json.dumps(result), flush=True)
    finally:
        if started:
            await fixture.asyncTearDown()
        fixture.doCleanups()


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--samples', type=int, default=80)
    parser.add_argument('--concurrency', type=int, default=12)
    parser.add_argument('--order', choices=('baseline,native', 'native,baseline'), default='baseline,native')
    args = parser.parse_args()
    if args.samples < 4 or args.concurrency < 1:
        parser.error('requires at least 4 samples and positive concurrency')
    server = ThreadingHTTPServer(('127.0.0.1', 0), Model)
    server.accepted, server.counter_lock = 0, threading.Lock()
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        AsyncMySQLTest.setUpClass()
        try:
            asyncio.run(main(args, server))
        finally:
            AsyncMySQLTest.tearDownClass()
    finally:
        server.shutdown()
        server.server_close()
        thread.join()
