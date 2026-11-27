"""Opt-in real Redis test; never uses the configured application Redis."""
import asyncio
import json
import os
import subprocess
import sys
import unittest
from unittest.mock import patch
from models.wichat import realtime
from config import config


@unittest.skipUnless(os.environ.get('WICHAT_TEST_REDIS_PORT'), 'requires dedicated isolated Redis port')
class WiChatRealtimeTest(unittest.IsolatedAsyncioTestCase):
    async def test_cross_process_routing_and_disconnect_cleanup(self):
        port=int(os.environ['WICHAT_TEST_REDIS_PORT'])
        with patch.object(config,'REDIS_HOST','127.0.0.1'),patch.object(config,'REDIS_PORT',port),patch.object(config,'REDIS_PASSWORD',''),patch.object(config,'REDIS_DB',0):
            alice=realtime.subscribe('qa_alice');other=realtime.subscribe('qa_other')
            try:
                self.assertTrue(await realtime.wait_until_ready(timeout=2), 'SSE readiness follows the Redis subscribe acknowledgement')
                # PUBLISH's subscriber count is an observable readiness condition.
                script="import redis;print(redis.Redis(host='127.0.0.1',port=%d).publish('jxai:wichat:changes','[\\\"qa_alice\\\"]'))" % port
                for _ in range(50):
                    result=await asyncio.to_thread(subprocess.check_output,[sys.executable,'-c',script],text=True)
                    if int(result.strip()):break
                    await asyncio.sleep(.02)
                self.assertTrue(await asyncio.wait_for(alice.get(),2))
                self.assertTrue(other.empty(), 'another user does not receive the notification')
                # Exercise the actual bounded background publisher as well.
                import redis
                from models.wichat.sync import notify, _notifications
                client=redis.Redis(host='127.0.0.1',port=port)
                with patch('client.redis_client.get_redis',return_value=client):
                    notify({'qa_alice'})
                    await asyncio.to_thread(_notifications.join)
                    self.assertTrue(await asyncio.wait_for(alice.get(),2))
                    self.assertTrue(other.empty())
                await asyncio.to_thread(lambda: [client.publish('jxai:wichat:changes', '["qa_alice"]') for _ in range(100)])
                await asyncio.sleep(.1)
                self.assertEqual(alice.maxsize, 1)
                self.assertEqual(alice.qsize(), 1, 'a slow client keeps only one coalesced wake-up')
                self.assertTrue(other.empty())
                alice.get_nowait()
                client.close()
            finally:
                realtime.unsubscribe('qa_alice',alice);realtime.unsubscribe('qa_other',other)
                if realtime._task:
                    try:await realtime._task
                    except asyncio.CancelledError:pass
            self.assertEqual(realtime._listeners,{})

if __name__=='__main__':unittest.main()
