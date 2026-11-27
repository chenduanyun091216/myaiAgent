import json
import unittest
from unittest.mock import patch

from fastapi import FastAPI
from fastapi.testclient import TestClient
from sqlalchemy import func, insert, select, update

from models.files.entities import StoredFile
from models.files.storage import FileStorageService
from models.manager.users import ManagerUserService
from models.storage.expressions import date_offset
from models.wichat.entities import ChatMessage, ChatMessageRecall
from models.wichat.service import WiChatService
from models.wichat.sync import changes, current_cursor
from test.storage.support import isolated_storage
from views import wichat_view
from views.file_view import _can_access_wichat_file


class WiChatRecallTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(isolated_storage())
        self.enterContext(patch('models.wichat.sync.notify'))
        for username in ('alice', 'bob', 'outside'):
            ManagerUserService().create_user(username, 'test-only-password')
        self.chat = WiChatService()

    def test_new_group_includes_abao_once(self):
        for selected in (['bob'], ['bob', 'ABAO']):
            with self.subTest(selected=selected):
                cid = self.chat.create_group('alice', '测试群', selected)
                members = self.chat.group_details(cid, 'alice')['members']
                self.assertCountEqual([member['username'] for member in members], ['alice', 'bob', 'abao'])

    def test_group_cannot_remove_abao(self):
        cid = self.chat.create_group('alice', '测试群', ['bob'])
        for name in ('abao', 'ABAO'):
            with self.assertRaisesRegex(PermissionError, 'A宝'):
                self.chat.remove_group_member(cid, name)
        self.assertTrue(self.chat.is_member(cid, 'abao'))
        self.chat.remove_group_member(cid, 'bob')
        self.assertFalse(self.chat.is_member(cid, 'bob'))

    def test_group_and_direct_recall(self):
        for cid in (self.chat.create_group('alice', '测试群', ['bob']), self.chat.direct('alice', 'bob')):
            with self.subTest(cid=cid):
                mid = self.chat.send(cid, 'alice', 'secret phrase', 'source')
                reply = self.chat.send(cid, 'bob', 'reply', 'reply', reply_meta={'message_id': mid, 'body': 'secret phrase'})
                self.chat.add_favorites('bob', [mid])
                cursor = current_cursor(self.chat.db)
                for username in ('bob', 'outside'):
                    with self.assertRaises(PermissionError):
                        self.chat.recall_message(cid, username, mid)
                result = self.chat.recall_message(cid, 'alice', mid)
                self.assertEqual(self.chat.recall_message(cid, 'alice', mid)['recalled_at'], result['recalled_at'])
                rows = {row['id']: row for row in self.chat.messages(cid, 'bob')}
                self.assertEqual(rows[mid]['body'], '消息已撤回')
                self.assertIsNotNone(rows[mid]['recalled_at'])
                self.assertNotIn('secret phrase', rows[reply]['reply_meta'])
                self.assertFalse(self.chat.favorites('bob'))
                self.assertFalse(self.chat.search('bob', 'secret phrase')['messages'])
                self.assertEqual(next(row for row in self.chat.conversations('bob') if row['id'] == cid)['unread'], 0)
                events = changes(self.chat.db, 'bob', cursor)['events']
                self.assertEqual([(event['kind'], event['message_ids']) for event in events], [('recall', [mid])])

    def test_time_boundary_and_active_generation(self):
        cid = self.chat.direct('alice', 'bob')
        mid = self.chat.send(cid, 'alice', 'question', 'question')
        cursor = current_cursor(self.chat.db)
        token = self.chat.begin_message_generation(cid, 'alice', mid)
        with self.assertRaises(ValueError):
            self.chat.recall_message(cid, 'alice', mid)
        self.assertIsNone(self.chat.begin_message_generation(cid, 'alice', mid))
        self.chat.end_message_generation(cid, 'alice', mid, 'other-worker')
        with self.assertRaises(ValueError):
            self.chat.recall_message(cid, 'alice', mid)
        self.chat.end_message_generation(cid, 'alice', mid, token)
        self.assertTrue(self.chat.recall_message(cid, 'alice', mid)['changed'])
        self.assertIsNone(self.chat.begin_message_generation(cid, 'alice', mid))
        self.assertEqual(
            [event['kind'] for event in changes(self.chat.db, 'bob', cursor)['events']],
            ['generation_start', 'generation_end', 'recall'],
        )
        mid = self.chat.send(cid, 'alice', 'expired', 'expired')
        for seconds in (300, 301):
            self.chat.db.execute_update(update(ChatMessage).where(ChatMessage.id == mid).values(
                created_at=date_offset(func.current_timestamp(), -seconds, 'SECOND'),
            ))
            with self.assertRaisesRegex(ValueError, '5 分钟'):
                self.chat.recall_message(cid, 'alice', mid)

    def test_recall_updates_only_exact_valid_replies_in_same_conversation(self):
        cid = self.chat.direct('alice', 'bob')
        outside = self.chat.direct('alice', 'outside')
        mid = self.chat.send(cid, 'alice', 'secret', 'source')
        matching = json.dumps({'message_id': mid, 'body': 'secret'})
        untouched = (
            (cid, 'bob', '{'),
            (cid, 'bob', '[]'),
            (cid, 'bob', json.dumps({'message_id': mid * 10})),
            (outside, 'outside', matching),
        )
        expected = {}
        for index, (target, sender, payload) in enumerate(untouched):
            reply = self.chat.send(target, sender, 'other', f'other-{index}')
            self.chat.db.execute_update(update(ChatMessage).where(ChatMessage.id == reply).values(reply_meta=payload))
            expected[reply] = payload
        reply = self.chat.send(cid, 'bob', 'reply', 'reply', reply_meta=json.loads(matching))
        expected[reply] = json.dumps({'message_id': mid, 'body': '消息已撤回'}, ensure_ascii=False)
        self.assertTrue(self.chat.recall_message(cid, 'alice', mid)['changed'])
        rows = self.chat.db.execute_query(select(ChatMessage.id, ChatMessage.reply_meta).where(ChatMessage.id.in_(expected)))
        self.assertEqual({row['id']: row['reply_meta'] for row in rows}, expected)

    def test_reference_cleanup_failure_rolls_back_recall_and_event(self):
        cid = self.chat.direct('alice', 'bob')
        mid = self.chat.send(cid, 'alice', 'secret', 'source')
        self.chat.send(cid, 'bob', 'reply', 'reply', reply_meta={'message_id': mid, 'body': 'secret'})
        self.chat.add_favorites('bob', [mid])
        cursor = current_cursor(self.chat.db)
        execute = self.chat.db.execute_update

        def fail_on_reference_write(statement, *args, **kwargs):
            if statement.is_update and 'reply_meta' in statement.compile().params and 'recalled_at' not in statement.compile().params:
                raise RuntimeError('injected reference write failure')
            return execute(statement, *args, **kwargs)

        with patch.object(self.chat.db, 'execute_update', side_effect=fail_on_reference_write):
            with self.assertRaisesRegex(RuntimeError, 'injected reference'):
                self.chat.recall_message(cid, 'alice', mid)
        self.assertEqual(self.chat.quoted_message(cid, 'bob', mid)['body'], 'secret')
        self.assertTrue(self.chat.favorites('bob'))
        self.assertFalse(self.chat.db.execute_query(select(ChatMessageRecall.__table__)))
        self.assertEqual(changes(self.chat.db, 'bob', cursor)['events'], [])

    def test_recall_revokes_only_the_source_attachment_grant(self):
        cid = self.chat.direct('alice', 'bob')
        metadata = {'source': 'microchat', 'created_by': 'alice'}
        self.chat.db.execute_update(insert(StoredFile).values(
            file_id='file', storage_key='key', original_name='source.txt', media_type='text/plain',
            size_bytes=10, sha256='digest', **metadata,
        ))
        original = self.chat.send(cid, 'alice', 'secret', 'original', attachment_id='file')
        copied = self.chat.forward_messages('alice', [cid], [original])
        self.assertEqual(copied, 1)
        copy = next(row for row in self.chat.messages(cid, 'bob') if row['id'] != original)
        visible = lambda: _can_access_wichat_file(None, 'file', metadata, self.chat.db, user={'username': 'bob'})
        self.assertTrue(visible())
        self.chat.recall_message(cid, 'alice', original)
        self.assertTrue(visible())
        self.assertEqual(self.chat.quoted_message(cid, 'bob', copy['id'])['body'], 'secret')
        self.assertIsNone(self.chat.quoted_message(cid, 'bob', original))
        with self.assertRaises(PermissionError):
            self.chat.forward_messages('bob', [cid], [original])
        self.chat.recall_message(cid, 'alice', copy['id'])
        self.assertFalse(visible())
        self.assertFalse(self.chat.db.execute_query(select(StoredFile.file_id).where(
            StoredFile.file_id == 'file', FileStorageService._visibility_clause('bob', False),
        )))
        audit = self.chat.db.execute_query(select(ChatMessageRecall.__table__).order_by(ChatMessageRecall.message_id))
        self.assertEqual([row['message_id'] for row in audit], [original, copy['id']])
        self.assertEqual(set(audit[0]), {'message_id', 'conversation_id', 'sender', 'actor', 'recalled_at'})

    def test_recall_route_status_and_recalled_message_query(self):
        cid = self.chat.direct('alice', 'bob')
        mid = self.chat.send(cid, 'alice', 'route secret', 'route')
        app = FastAPI()
        app.include_router(wichat_view.router)
        base = f'/jxai/apijson/manager/wichat/{cid}'
        path = f'{base}/messages/{mid}/recall'
        with TestClient(app) as client, patch.object(wichat_view, '_svc', return_value=self.chat), patch.object(
            wichat_view, '_actor_async', return_value=None,
        ) as actor:
            self.assertEqual(client.post(path, json={}).status_code, 401)
            actor.return_value = {'username': 'bob'}
            self.assertEqual(client.post(path, json={}).status_code, 403)
            actor.return_value = {'username': 'alice'}
            token = self.chat.begin_message_generation(cid, 'alice', mid)
            self.assertEqual(client.post(path, json={}).status_code, 409)
            self.chat.end_message_generation(cid, 'alice', mid, token)
            response = client.post(path, json={})
            self.assertEqual(response.status_code, 200)
            self.assertEqual(response.json(), client.post(path, json={}).json())
            actor.return_value = {'username': 'bob'}
            query = client.post(f'{base}/messages/query', json={'mark_read': False})
            row = query.json()['messages'][0]
            self.assertEqual(row['body'], '消息已撤回')
            self.assertEqual(row['recalled_at'], response.json()['recalled_at'])
            self.assertEqual(client.post(f'{base}/read', json={'message_id': mid}).status_code, 200)
