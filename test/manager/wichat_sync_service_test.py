"""Old-data integrity, journal recovery and compatibility without external services."""
import asyncio
import os
import threading
import unittest
from unittest.mock import patch
from sqlalchemy import select, func
from models.wichat.entities import ChatMessage, ChatSyncEvent, ChatSyncClock
from models.wichat.service import WiChatService
from models.wichat.sync import changes, current_cursor
from models.manager.users import ManagerUserService
from test.storage.support import isolated_storage
from views import wichat_view


class WiChatSyncTest(unittest.TestCase):
    def setUp(self):
        self.storage = isolated_storage()
        self.storage.__enter__()
        self.notify = patch('models.wichat.sync.notify')
        self.notify.start()
        self.chat = WiChatService()
        users = ManagerUserService()
        for name in ('alice', 'bob', 'outsider'):
            users.create_user(name, 'test-only-password')
        # Seed the same tables/IDs with event sync disabled: genuinely pre-event data.
        with patch.dict(os.environ, {'WICHAT_EVENT_SYNC': '0'}):
            self.cid = self.chat.create_group('alice', 'old group', ['bob'])
            self.old = [self.chat.send(self.cid, 'alice', 'historical '+str(i), 'old-'+str(i)) for i in range(125)]
        self.before = self.chat.db.execute_query(select(ChatMessage.__table__))

    def tearDown(self):
        self.notify.stop()
        self.storage.__exit__(None, None, None)

    def test_old_history_paginated_without_rewriting(self):
        ids=[]; before=0
        while True:
            rows=self.chat.messages(self.cid,'alice',before,60)
            if not rows:break
            ids.extend(row['id'] for row in rows);before=rows[-1]['id']
        self.assertEqual(sorted(ids),self.old)
        self.assertEqual(self.chat.db.execute_query(select(ChatMessage.__table__)),self.before)
        self.assertEqual(current_cursor(self.chat.db),0)

    def test_incremental_recovery_and_personal_visibility(self):
        mid=self.chat.send(self.cid,'bob','new','new-1')
        rows=self.chat.messages(self.cid,'alice',after=self.old[-1])
        self.assertEqual([row['id'] for row in rows],[mid])
        self.assertEqual(len(changes(self.chat.db,'alice',0)['events']),1)
        self.assertEqual(changes(self.chat.db,'outsider',0)['events'],[])
        cursor=current_cursor(self.chat.db)
        self.chat.hide_messages('alice',[self.old[0]])
        self.assertEqual(changes(self.chat.db,'alice',cursor)['events'][0]['message_ids'],[self.old[0]])
        self.assertEqual(changes(self.chat.db,'bob',cursor)['events'],[])
        self.assertEqual(self.chat.db.execute_query(select(ChatMessage.__table__).where(ChatMessage.id.in_(self.old))),self.before)

    def test_atomic_rollback_and_notification_failure(self):
        self.notify.stop()
        self.notify=patch('models.wichat.sync.notify')
        self.notify.start()
        mid=self.chat.send(self.cid,'alice','durable','durable-1')
        self.assertEqual(changes(self.chat.db,'bob',0)['events'][0]['message_ids'],[mid])
        cursor=current_cursor(self.chat.db)
        with self.assertRaises(ValueError):self.chat.send(self.cid,'alice','different','durable-1')
        self.assertEqual(current_cursor(self.chat.db),cursor)
        self.assertEqual(len(self.chat.messages(self.cid,'alice',after=self.old[-1])),1)

    def test_paged_events_and_noop_read(self):
        mid=self.chat.send(self.cid,'alice','new','p1')
        self.chat.mark_read(self.cid,'alice',mid)
        cursor=current_cursor(self.chat.db)
        self.chat.mark_read(self.cid,'alice',mid)
        self.assertEqual(current_cursor(self.chat.db),cursor)
        page=changes(self.chat.db,'alice',0,limit=1)
        self.assertTrue(page['has_more'])
        self.assertEqual(len(changes(self.chat.db,'alice',int(page['cursor']))['events']),1)
        self.assertTrue(changes(self.chat.db,'alice',cursor+1)['reset'])

    def test_member_removal_notifies_previous_member_without_message_access(self):
        self.chat.remove_group_member(self.cid,'bob')
        self.assertEqual(len(changes(self.chat.db,'bob',0)['events']),1)
        self.assertFalse(self.chat.is_member(self.cid,'bob'))
        self.assertEqual(self.chat.messages(self.cid,'bob'),[])

    def test_retention_resets_cursor_without_deleting_messages(self):
        from datetime import datetime, timedelta
        from sqlalchemy import update
        from models.wichat.sync import cleanup_events
        self.chat.send(self.cid,'alice','new','retention')
        with self.chat.db.transaction():
            self.chat.db.execute_update(update(ChatSyncEvent).values(created_at=datetime.now()-timedelta(days=8)))
        self.assertGreater(cleanup_events(self.chat.db),0)
        self.assertTrue(changes(self.chat.db,'alice',0)['reset'])
        self.assertEqual(len(self.chat.db.execute_query(select(ChatMessage.__table__))),126)

    def test_late_commit_is_not_skipped_by_watermark(self):
        original=self.chat.db.execute_query
        inserted=False
        def interleaved(statement,params=None):
            nonlocal inserted
            rows=original(statement,params)
            if 'jxai_wichat_sync_clock' in str(statement) and not inserted:
                inserted=True
                self.chat.send(self.cid,'alice','late commit','late')
            return rows
        with patch.object(self.chat.db,'execute_query',side_effect=interleaved):
            first=changes(self.chat.db,'alice',0)
        self.assertEqual(first['events'],[])
        self.assertEqual(len(changes(self.chat.db,'alice',int(first['cursor']))['events']),1)

    def test_cleanup_between_reads_requires_reset(self):
        from datetime import datetime, timedelta
        from sqlalchemy import update
        from models.wichat.sync import cleanup_events
        self.chat.send(self.cid,'alice','new','cleanup-race')
        self.chat.db.execute_update(update(ChatSyncEvent).values(created_at=datetime.now()-timedelta(days=8)))
        original=self.chat.db.execute_query
        cleaned=False
        def interleaved(statement,params=None):
            nonlocal cleaned
            if 'jxai_wichat_sync_event' in str(statement) and not cleaned:
                cleaned=True
                cleanup_events(self.chat.db)
            return original(statement,params)
        with patch.object(self.chat.db,'execute_query',side_effect=interleaved):
            self.assertTrue(changes(self.chat.db,'alice',0)['reset'])

    def test_sse_revocation_and_cancellation_release_listener(self):
        from config import config
        async def disconnected():return False
        request=type('Request',(),{'cookies':{config.MANAGER_COOKIE_NAME:'isolated-token'},'is_disconnected':lambda _:disconnected()})()
        async def check():
            queue=asyncio.Queue(maxsize=1);queue.put_nowait(True)
            with patch.object(wichat_view,'_actor',return_value={'username':'alice'}),patch.object(wichat_view,'subscribe',return_value=queue),patch.object(wichat_view,'wait_until_ready',return_value=True),patch.object(wichat_view,'unsubscribe') as release,patch.object(wichat_view,'approved_manager_user_from_token',return_value=None):
                response=await wichat_view.realtime_events(request)
                events=[event async for event in response.body_iterator]
                self.assertIn('auth-expired',events[-1])
                release.assert_called_once_with('alice',queue)
            with patch.object(wichat_view,'_actor',return_value={'username':'alice'}),patch.object(wichat_view,'subscribe',return_value=queue),patch.object(wichat_view,'wait_until_ready',return_value=True),patch.object(wichat_view,'unsubscribe') as release:
                response=await wichat_view.realtime_events(request)
                await anext(response.body_iterator)
                await response.body_iterator.aclose()
                release.assert_called_once_with('alice',queue)
        asyncio.run(check())

    def test_sse_does_not_report_ready_before_redis_subscription(self):
        from config import config
        queue=asyncio.Queue(maxsize=1);queue.put_nowait(False)
        order=[]
        async def disconnected():return False
        async def not_ready():order.append('subscription-check');return False
        request=type('Request',(),{'cookies':{config.MANAGER_COOKIE_NAME:'isolated-token'},'is_disconnected':lambda _:disconnected()})()
        async def check():
            with patch.object(wichat_view,'_actor',return_value={'username':'alice'}),patch.object(wichat_view,'subscribe',return_value=queue),patch.object(wichat_view,'wait_until_ready',side_effect=not_ready),patch.object(wichat_view,'unsubscribe') as release,patch.object(wichat_view,'approved_manager_user_from_token',return_value=True):
                response=await wichat_view.realtime_events(request)
                events=[event async for event in response.body_iterator]
                self.assertEqual(events,['event: unavailable\ndata: {}\n\n'])
                self.assertEqual(order,['subscription-check'])
                release.assert_called_once_with('alice',queue)
        asyncio.run(check())

    def test_old_http_defaults_and_explicit_read_validation(self):
        with patch.object(wichat_view,'_actor',return_value={'username':'alice'}),patch.object(wichat_view,'_svc',return_value=self.chat):
            latest=asyncio.run(wichat_view.messages(None,self.cid,{'mark_read':False}))
            self.assertEqual([row['id'] for row in latest['messages']],self.old[-30:])
            self.assertTrue(latest['has_more'])
            older=asyncio.run(wichat_view.messages(None,self.cid,{'before':latest['messages'][0]['id'],'mark_read':False}))
            self.assertEqual([row['id'] for row in older['messages']],self.old[-60:-30])
            self.assertEqual(len(self.chat.messages(self.cid,'alice')),30)
            result=asyncio.run(wichat_view.messages(None,self.cid,{'before':0,'limit':60,'mark_read':False}))
            self.assertEqual(len(result['messages']),60)
            self.assertTrue(result['has_more'])
            request=type('Request',(),{'json':lambda _:asyncio.sleep(0,result={'message_id':self.old[-1]})})()
            self.assertTrue(asyncio.run(wichat_view.read_position(request,self.cid))['success'])

    def test_read_position_runs_auth_and_database_work_off_the_event_loop(self):
        event_loop_thread = threading.get_ident()
        worker_threads = []

        class Service:
            def quoted_message(self, conversation_id, username, message_id):
                worker_threads.append(threading.get_ident())
                assert (conversation_id, username, message_id) == ("chat-1", "alice", 17)
                return {"id": message_id}

            def mark_read(self, conversation_id, username, message_id):
                worker_threads.append(threading.get_ident())
                assert (conversation_id, username, message_id) == ("chat-1", "alice", 17)

        request = type("Request", (), {"json": lambda _: asyncio.sleep(0, result={"message_id": 17})})()

        def actor(_request):
            worker_threads.append(threading.get_ident())
            return {"username": "alice"}

        async def check():
            with patch.object(wichat_view, "_actor", side_effect=actor), patch.object(
                wichat_view, "_svc", return_value=Service()
            ):
                return await wichat_view.read_position(request, "chat-1")

        result = asyncio.run(check())
        self.assertTrue(result["success"])
        self.assertEqual(len(worker_threads), 3)
        self.assertTrue(all(thread_id != event_loop_thread for thread_id in worker_threads))

if __name__=='__main__':unittest.main()
