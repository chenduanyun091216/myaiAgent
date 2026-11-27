"""Proxy clients must be released on cancellation and upstream close failures."""

import asyncio
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

from starlette.requests import Request

from utils import app_config_proxy


class ProxyCleanupTest(unittest.IsolatedAsyncioTestCase):
    async def test_invalid_upstream_headers_release_response_before_stream_starts(self):
        upstream = SimpleNamespace(headers=app_config_proxy.httpx.Headers([(b'connection', b'\xff')]), status_code=200,
                                   aiter_raw=Mock(), aclose=AsyncMock())
        client = SimpleNamespace(build_request=Mock(), send=AsyncMock(return_value=upstream), aclose=AsyncMock())
        with self.assertRaises(UnicodeEncodeError):
            await self._proxy(client)
        upstream.aclose.assert_awaited_once()
        client.aclose.assert_awaited_once()

    async def test_shared_client_survives_response_completion(self):
        from client.async_resources import async_resource_scope

        async def chunks():
            yield b'payload'

        upstream = SimpleNamespace(headers=app_config_proxy.httpx.Headers(), status_code=200,
                                   aiter_raw=chunks, aclose=AsyncMock())
        client = SimpleNamespace(build_request=Mock(), send=AsyncMock(return_value=upstream), aclose=AsyncMock())
        async with async_resource_scope():
            response = await self._proxy(client)
            self.assertEqual([chunk async for chunk in response.body_iterator], [b'payload'])
            upstream.aclose.assert_awaited_once()
            client.aclose.assert_not_awaited()
        client.aclose.assert_awaited_once()

    async def test_stream_not_started_still_releases_upstream_on_send_failure(self):
        upstream = SimpleNamespace(headers=app_config_proxy.httpx.Headers(), status_code=200,
                                   aiter_raw=Mock(), aclose=AsyncMock())
        client = SimpleNamespace(build_request=Mock(), send=AsyncMock(return_value=upstream), aclose=AsyncMock())
        response = await self._proxy(client)
        with self.assertRaisesRegex(ValueError, 'downstream disconnected'):
            await response({'type': 'http', 'asgi': {'spec_version': '2.4'}}, AsyncMock(),
                           AsyncMock(side_effect=ValueError('downstream disconnected')))
        upstream.aiter_raw.assert_not_called()
        upstream.aclose.assert_awaited_once()
        client.aclose.assert_awaited_once()

    async def _proxy(self, client):
        request = Request({'type': 'http', 'method': 'GET', 'path': '/proxy',
                           'query_string': b'', 'headers': [], 'scheme': 'http',
                           'server': ('client.example', 80)})
        routes = {'proxy_routes': [{'request_route': 'client.example:80/proxy',
                                   'upstream_route': 'upstream.example:80/api'}]}
        with patch.object(app_config_proxy, 'get_app_config', return_value=routes), \
                patch.object(app_config_proxy.httpx, 'AsyncClient', return_value=client):
            return await app_config_proxy.proxy_configured_request(request, '/proxy')

    async def test_cancelled_send_closes_client_and_preserves_cancellation(self):
        client = SimpleNamespace(build_request=Mock(),
                                 send=AsyncMock(side_effect=asyncio.CancelledError),
                                 aclose=AsyncMock())
        with self.assertRaises(asyncio.CancelledError):
            await self._proxy(client)
        client.aclose.assert_awaited_once()

    async def test_invalid_request_build_closes_client(self):
        client = SimpleNamespace(build_request=Mock(side_effect=ValueError('invalid header')),
                                 send=AsyncMock(), aclose=AsyncMock())
        with self.assertRaisesRegex(ValueError, 'invalid header'):
            await self._proxy(client)
        client.aclose.assert_awaited_once()

    async def test_upstream_close_failure_still_closes_client(self):
        async def chunks():
            yield b'payload'

        upstream = SimpleNamespace(headers=app_config_proxy.httpx.Headers(), status_code=200,
                                   aiter_raw=chunks, aclose=AsyncMock(side_effect=RuntimeError('close failed')))
        client = SimpleNamespace(build_request=Mock(), send=AsyncMock(return_value=upstream),
                                 aclose=AsyncMock())
        response = await self._proxy(client)
        with self.assertRaisesRegex(RuntimeError, 'close failed'):
            async for _chunk in response.body_iterator:
                pass
        client.aclose.assert_awaited_once()


if __name__ == '__main__':
    unittest.main()
