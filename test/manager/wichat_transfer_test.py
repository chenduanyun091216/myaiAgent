"""Use an isolated Redis Unix socket to exercise competing claims and expiration."""
import asyncio
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from fastapi import FastAPI
from fastapi.testclient import TestClient

from redis.asyncio import Redis
from redis.exceptions import ConnectionError

from models.wichat.transfers import LEASE_SECONDS, TransferError, _apply, exchange, inbox


class WiChatDirectTransferCancellationTest(unittest.TestCase):
    def test_both_roles_can_cancel_without_losing_peer_notice(self):
        for actor, other in (("a", "b"), ("b", "a")):
            with self.subTest(actor=actor):
                items = []

                def action(user, operation, **fields):
                    return _apply(items, user, user, operation, {"id": "c" * 32, "tab": user * 32, **fields}, 100)

                action("a", "create", name="sample.bin", size=1)
                action("b", "claim")
                action("a", "offer", peer="b" * 32, sdp="v=0\r\n")
                action(actor, "cancel")
                action(actor, "release")
                self.assertEqual(action(other, "poll"), {"cancelled": True})
                self.assertEqual(action(other, "list"), {"items": []})
from test.auth.request_encryption_test import KEY, decrypt_response, encrypt_json
from utils.request_decryption import RequestDecryptionMiddleware
from utils.response_encryption import ResponseEncryptionMiddleware


class WiChatDirectTransferAPITest(unittest.TestCase):
    def test_encrypted_route_checks_session_and_membership_before_redis(self):
        from views import wichat_view as view

        app = FastAPI()
        app.include_router(view.router)
        app.add_middleware(RequestDecryptionMiddleware, application=app)
        app.add_middleware(ResponseEncryptionMiddleware)
        path = "/jxai/apijson/manager/wichat/" + "a" * 32 + "/transfer"
        service = AsyncMock()
        direct = {"id": "a" * 32, "kind": "direct"}
        service.ensure_sendable.return_value = direct
        service.is_abao_conversation.return_value = False
        config = {"cookie_aes_key": KEY}
        with (
            patch("utils.request_decryption.get_app_config", return_value=config),
            patch("utils.response_encryption.get_app_config", return_value=config),
            patch.object(view, "_actor_async", new_callable=AsyncMock) as actor,
            patch.object(view, "_svc", return_value=service),
            patch.object(view, "get_async_redis", new_callable=AsyncMock) as redis,
            patch.object(view, "exchange", new_callable=AsyncMock) as transfer,
            TestClient(app) as client,
        ):
            def request(action="list"):
                return client.post(path, content=encrypt_json({"action": action}), headers={
                    "Content-Type": "application/json", "X-Request-Encrypted": "AES",
                })

            actor.return_value = None
            self.assertEqual(request().status_code, 401)
            actor.return_value = {"username": "alice", "active_session_id": "session"}
            service.ensure_sendable.side_effect = PermissionError("无权访问该会话")
            self.assertEqual(request().status_code, 403)
            service.ensure_sendable.side_effect = None
            service.is_abao_conversation.return_value = True
            self.assertEqual(request().status_code, 403)
            service.is_abao_conversation.return_value = False
            service.ensure_sendable.return_value = {**direct, "kind": "group"}
            group_response = request("create")
            self.assertEqual(group_response.status_code, 403)
            self.assertIn("私聊", group_response.json()["message"])
            redis.assert_not_awaited()
            service.ensure_sendable.return_value = direct
            self.assertEqual(client.post(path, json={"action": "list"}).status_code, 400)
            transfer.return_value = {"items": []}
            response = request()
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.headers["X-Data-Encrypted"], "AES")
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            self.assertEqual(decrypt_response(response.json()), {"items": []})
            self.assertEqual(transfer.await_args.args[2], "alice")
            self.assertEqual(transfer.await_args.args[-1], {"action": "list"})
            service.send.return_value = 123
            transfer.return_value = {"item": {"id": "b" * 32, "name": "sample.bin", "size": 512 * 1024 ** 2}}
            response = request("complete")
            self.assertEqual(decrypt_response(response.json()), {"message_id": 123})
            service.send.assert_awaited_once_with(
                "a" * 32, "alice", "文件直传完成\nsample.bin · 512.00 MiB", "transfer:" + "b" * 32,
            )


@unittest.skipUnless(os.getenv("WICHAT_RUN_TRANSFER_REDIS_TEST") == "1", "requires isolated Redis subprocess")
class WiChatDirectTransferTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        server = shutil.which("redis-server")
        if not server:
            self.skipTest("redis-server is not installed")
        folder = tempfile.TemporaryDirectory(prefix="wichat-rtc-", dir="/tmp")
        self.addCleanup(folder.cleanup)
        socket = str(Path(folder.name, "r.sock"))
        process = subprocess.Popen(
            [server, "--port", "0", "--unixsocket", socket, "--dir", folder.name,
             "--save", "", "--appendonly", "no"],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
        )

        def close():
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=5)

        self.addCleanup(close)
        self.redis = Redis(unix_socket_path=socket, decode_responses=True)
        self.addAsyncCleanup(self.redis.aclose)
        for _ in range(50):
            try:
                await self.redis.ping()
                break
            except ConnectionError:
                if process.poll() is not None:
                    self.fail("isolated Redis exited before accepting connections")
                await asyncio.sleep(.02)
        else:
            self.fail("isolated Redis did not start")

    async def call(self, user, action, *, tab=None, login=None, recipient=None, **fields):
        return await exchange(self.redis, "room", user, login or user,
                              dict(action=action, id="a" * 32, tab=(tab or user) * 32, **fields),
                              recipient=recipient)

    async def test_private_invite_requires_presence_and_reaches_only_recipient(self):
        with self.assertRaisesRegex(TransferError, "接收人不在线"):
            await self.call("b", "create", recipient="c", name="synthetic.bin", size=1024 ** 3)
        self.assertEqual(await inbox(self.redis, "c", True), [])
        created = await self.call("b", "create", recipient="c", name="synthetic.bin", size=1024 ** 3)
        self.assertTrue(created["item"]["automatic"])
        invitations = await inbox(self.redis, "c", True)
        self.assertEqual(invitations, [created["item"] | {"conversation": "room"}])
        self.assertEqual(await inbox(self.redis, "d", True), [])
        with self.assertRaisesRegex(TransferError, "无权领取"):
            await self.call("d", "claim")
        await self.call("c", "claim")
        self.assertTrue((await inbox(self.redis, "c", False))[0]["busy"])
        await self.call("b", "release")
        self.assertEqual(await inbox(self.redis, "c", True), [])

    async def test_claim_is_atomic_and_cancel_allows_next_group_member(self):
        created = await self.call("b", "create", name="synthetic.bin", size=1024 ** 3)
        self.assertFalse(created["item"]["busy"])
        results = await asyncio.gather(
            self.call("c", "claim"), self.call("d", "claim"), return_exceptions=True,
        )
        winner, loser = ("c", "d") if isinstance(results[1], TransferError) else ("d", "c")
        self.assertEqual(sum(isinstance(result, TransferError) for result in results), 1)
        with self.assertRaisesRegex(TransferError, "当前窗口"):
            await self.call(winner, "poll", login="replaced")
        with self.assertRaisesRegex(TransferError, "当前窗口"):
            await self.call(loser, "poll")
        offer = "v=0\r\ns=offer\r\n"
        await self.call("b", "offer", peer=winner * 32, sdp=offer)
        self.assertEqual((await self.call(winner, "poll"))["sdp"], offer)
        with self.assertRaisesRegex(TransferError, "尚未完成协商"):
            await self.call("b", "complete")
        await self.call(winner, "answer", peer=winner * 32, sdp="v=0\r\ns=answer\r\n")
        with self.assertRaisesRegex(TransferError, "只有发送方"):
            await self.call(winner, "complete")
        self.assertNotIn("sdp", (await self.call(loser, "list"))["items"][0])
        await self.call(winner, "release")
        self.assertEqual((await self.call("b", "complete"))["item"]["name"], "synthetic.bin")
        self.assertIsNone((await self.call(loser, "claim"))["sdp"])
        # A delayed reset from the previous connection cannot cancel the new claimant.
        self.assertEqual((await self.call("b", "reset", peer=winner * 32))["peer"], loser * 32)
        await self.call("b", "release")
        self.assertEqual((await self.call(loser, "list"))["items"], [])

    async def test_signaling_bound_and_invitation_expires(self):
        with self.assertRaisesRegex(TransferError, "只接收邀请和协商信息"):
            await self.call("b", "create", name="empty.bin", size=0, file="ignored")
        await self.call("b", "create", name="empty.bin", size=0)
        await self.call("c", "claim")
        with self.assertRaisesRegex(TransferError, "协商数据无效"):
            await self.call("b", "offer", peer="c" * 32, sdp="v=0\r\n" + "x" * 12001)
        key = "wichat:direct-transfer:room"
        self.assertGreater(await self.redis.ttl(key), 0)
        self.assertLessEqual(await self.redis.ttl(key), LEASE_SECONDS)
        await self.redis.pexpire(key, 10)
        await asyncio.sleep(.05)
        self.assertEqual((await self.call("c", "list"))["items"], [])
