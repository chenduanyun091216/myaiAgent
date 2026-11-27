from datetime import datetime, timedelta, timezone
import unittest
from unittest.mock import patch

from sqlalchemy import insert, select, update

from models.manager.users import ManagerUserService
from models.wichat.entities import AbaoAnnouncement
from models.wichat.inbox import query_inbox, read_inbox
from models.wichat.service import WiChatService
from models.wichat.sync import changes, current_cursor
from test.storage.support import isolated_storage


class AbaoInboxTest(unittest.TestCase):
    def setUp(self):
        self.enterContext(isolated_storage())
        self.enterContext(patch('models.wichat.sync.notify'))
        self.enterContext(patch('models.manager.users.notify'))
        self.chat = WiChatService()
        for name in ('alice', 'bob', 'outside'):
            ManagerUserService().create_user(name, 'test-only-password')
        self.cid = self.chat.create_group('alice', '测试群', ['bob'])

    def announce(self, key, audience='all', days=0):
        self.chat.db.execute_update(insert(AbaoAnnouncement).values(
            id=key, version=key, title='测试公告', summary='公告内容', audience=audience,
            published_at=datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(days=days, seconds=1),
        ))

    def test_new_messages_survive_snapshot_read(self):
        first = self.chat.send(self.cid, 'bob', 'first', 'first')
        snapshot = query_inbox(self.chat, 'alice', 0, 20)
        row = snapshot['messages'][0]
        self.assertEqual((row['unread'], row['through_message_id']), (1, first))
        self.assertEqual(self.chat.conversations('alice')[0]['through_message_id'], first)
        second = self.chat.send(self.cid, 'bob', 'second', 'second')
        for _ in range(2):
            result = read_inbox(self.chat, 'alice', [], [{'conversation_id': self.cid, 'through_message_id': first}])
            self.assertTrue(result['message_results'][0]['success'])
            self.assertEqual(result['message_unread'], 1)
            self.assertEqual(result['messages'][0]['through_message_id'], second)
        denied = read_inbox(self.chat, 'outside', [], [{'conversation_id': self.cid, 'through_message_id': second}])
        self.assertFalse(denied['message_results'][0]['success'])

    def test_new_direct_message_restores_hidden_recipient(self):
        cid = self.chat.direct('alice', 'bob')
        first = self.chat.send(cid, 'alice', 'first', 'first')
        self.chat.hide_conversation(cid, 'bob')
        self.assertEqual(self.chat.send(cid, 'alice', 'first', 'first'), first)
        self.assertNotIn(cid, [row['id'] for row in self.chat.conversations('bob')])
        self.assertEqual(query_inbox(self.chat, 'bob', 0, 20)['message_unread'], 0)

        cursor = current_cursor(self.chat.db)
        second = self.chat.send(cid, 'alice', 'second', 'second')
        self.assertEqual(changes(self.chat.db, 'bob', cursor)['events'][0]['message_ids'], [second])
        conversation = next(row for row in self.chat.conversations('bob') if row['id'] == cid)
        reminder = query_inbox(self.chat, 'bob', 0, 20)['messages'][0]
        for row in (conversation, reminder):
            self.assertEqual((row['unread'], row['through_message_id']), (2, second))
        self.assertEqual([row['id'] for row in self.chat.messages(cid, 'bob')], [second, first])

    def test_unread_snapshot_only_excludes_messages_hidden_by_recipient(self):
        hidden_by_sender = self.chat.send(self.cid, 'bob', 'first', 'first')
        hidden_by_recipient = self.chat.send(self.cid, 'bob', 'second', 'second')
        self.chat.hide_messages('bob', [hidden_by_sender])
        self.chat.hide_messages('alice', [hidden_by_recipient])
        conversation = self.chat.conversations('alice')[0]
        reminder = query_inbox(self.chat, 'alice', 0, 20)['messages'][0]
        for row in (conversation, reminder):
            self.assertEqual((row['unread'], row['through_message_id']), (1, hidden_by_sender))

    def test_new_group_message_restores_hidden_member_without_replaying_old_send(self):
        first = self.chat.send(self.cid, 'alice', 'first', 'first')
        self.chat.hide_conversation(self.cid, 'bob')
        self.assertEqual(self.chat.send(self.cid, 'alice', 'first', 'first'), first)
        self.assertEqual(query_inbox(self.chat, 'bob', 0, 20)['message_unread'], 0)
        cursor = current_cursor(self.chat.db)
        second = self.chat.send(self.cid, 'alice', 'second', 'second')
        self.assertEqual(changes(self.chat.db, 'bob', cursor)['events'][0]['message_ids'], [second])
        reminder = query_inbox(self.chat, 'bob', 0, 20)['messages'][0]
        self.assertEqual((reminder['unread'], reminder['through_message_id']), (2, second))

    def test_forward_batch_is_atomic_and_replay_does_not_duplicate(self):
        mid = self.chat.send(self.cid, 'bob', 'to forward', 'source')
        target = self.chat.direct('alice', 'outside')
        dissolved = self.chat.create_group('alice', 'dissolved', ['outside'])
        self.chat.disband_group(dissolved, 'alice')
        cursor = current_cursor(self.chat.db)
        with self.assertRaises(PermissionError):
            self.chat.forward_messages('alice', [target, dissolved], [mid])
        self.assertEqual(self.chat.messages(target, 'outside'), [])
        self.assertEqual(changes(self.chat.db, 'outside', cursor)['events'], [])
        with self.assertRaises(PermissionError):
            self.chat.forward_messages('alice', [target], [mid + 100])
        for _ in range(2):
            self.assertEqual(self.chat.forward_messages('alice', [target], [mid], batch_id='retry'), 1)
        self.assertEqual(len(self.chat.messages(target, 'outside')), 1)

    def test_deleted_wichat_identity_is_detached_before_username_reuse(self):
        from tempfile import TemporaryDirectory
        from models.chat.repository import ChatSession, UserSession
        from models.files.storage import FileStorageService
        from models.manager.entities import User
        from models.rag.scope import personal_collection_name, resolve_owner_scope
        from models.wichat.entities import AbaoOutbox, AbaoPreference
        from models.wichat.memory import AbaoMemoryService
        from views.file_view import _can_access_wichat_file

        users = ManagerUserService()
        cid = self.chat.direct('alice', 'bob')
        directory = self.enterContext(TemporaryDirectory())
        files = FileStorageService(root_dir=directory)
        file_id = files.save_bytes(b'old attachment', 'old.txt', created_by='bob', source='microchat')['file_id']
        mid = self.chat.send(cid, 'bob', 'old message', 'old', file_id)
        session_id = f'wichat-bob-{cid}'
        self.chat.db.execute_update(insert(ChatSession).values(session_id=session_id))
        self.chat.db.execute_update(insert(UserSession).values(username='bob', session_id=session_id))
        abao = self.chat.ensure_abao_conversation('bob')
        self.chat.send(abao, 'bob', 'private assistant message', 'private')
        self.chat.db.execute_update(insert(AbaoPreference).values(username='bob'))
        users.ensure_collection_owner('abao_bob', 'bob')
        self.assertEqual(personal_collection_name('bob'), 'abao_bob')
        memory = AbaoMemoryService(self.chat.db.storage)
        memory.enqueue('old-notice', 'bob', 'scheduler_failed', {'title': 'old private notice'})
        claimed = memory.claim_notification()
        self.assertTrue(users.delete_user('bob'))
        self.assertIsNone(users.authenticate('bob', 'test-only-password'))
        self.assertFalse(users.set_status('bob', 'approved'))
        self.assertIsNone(users.get_user('bob'))
        self.assertEqual(self.chat.messages(cid, 'alice')[0]['full_name'], 'bob（已注销）')
        self.assertEqual(self.chat.quoted_message(cid, 'alice', mid)['sender_name'], 'bob（已注销）')
        self.assertEqual(self.chat.search('alice', 'old message')['messages'][0]['id'], mid)
        self.assertTrue(users.register('bob', 'new-password')[0])
        self.assertTrue(users.set_status('bob', 'approved'))
        self.assertFalse(self.chat.is_member(cid, 'bob'))
        self.assertFalse(self.chat.is_member(self.cid, 'bob'))
        self.assertIsNone(self.chat.conversation(abao))
        self.assertEqual(self.chat.db.execute_query(select(UserSession).where(UserSession.session_id == session_id)), [])
        attachment = files.get_file(file_id)
        self.assertTrue(_can_access_wichat_file(None, file_id, attachment, self.chat.db, user={'username': 'alice'}))
        self.assertFalse(_can_access_wichat_file(None, file_id, attachment, self.chat.db, user={'username': 'bob'}))
        self.assertEqual(self.chat.db.execute_query(select(AbaoPreference).where(AbaoPreference.username == 'bob')), [])
        self.assertFalse(memory._deliver_claimed(self.chat, AbaoOutbox, claimed, 'old private notice', 'old-job'))
        self.assertEqual(self.chat.conversations('bob'), [])
        new_collection = personal_collection_name('bob')
        self.assertNotEqual(new_collection, 'abao_bob')
        self.assertNotEqual(users.get_collection_owner('abao_bob'), 'bob')
        users.ensure_collection_owner(new_collection, 'bob')
        self.assertEqual(resolve_owner_scope('bob', ['abao_bob', new_collection]).collections, (new_collection,))
        self.assertNotEqual(self.chat.direct('alice', 'bob'), cid)
        with self.assertRaises(PermissionError):
            self.chat.send(cid, 'alice', 'unavailable peer', 'new')

        # Legacy hard-deleted users are detached before their usernames are reused.
        legacy = self.chat.direct('alice', 'outside')
        legacy_mid = self.chat.send(legacy, 'outside', 'legacy message', 'legacy')
        self.chat.db.execute_update(User.__table__.delete().where(User.username == 'outside'))
        self.assertEqual(self.chat.messages(legacy, 'alice')[0]['id'], legacy_mid)
        self.assertTrue(users.create_user('outside', 'new-password')[0])
        self.assertFalse(self.chat.is_member(legacy, 'outside'))
        self.assertEqual(self.chat.messages(legacy, 'alice')[0]['full_name'], 'outside（已注销）')

    def test_announcement_acl_and_withdrawal(self):
        self.announce('public')
        self.announce('private', 'user:alice')
        self.announce('old', days=31)
        self.assertEqual(query_inbox(self.chat, 'alice', 0, 1)['next_offset'], 1)
        self.assertEqual([item['id'] for item in query_inbox(self.chat, 'bob', 0, 20)['announcements']], ['public'])
        self.chat.db.execute_update(update(AbaoAnnouncement).where(AbaoAnnouncement.id == 'public').values(
            withdrawn_at=datetime.now(timezone.utc).replace(tzinfo=None),
        ))
        denied = read_inbox(self.chat, 'bob', ['public', 'private'], [])
        self.assertEqual([row['success'] for row in denied['announcement_results']], [False, False])
        for _ in range(2):
            result = read_inbox(self.chat, 'alice', ['private'], [])
            self.assertTrue(result['announcement_results'][0]['success'])
            self.assertEqual(result['announcement_unread'], 0)


    def test_role_targeting_history_and_safe_formatting(self):
        from models.manager.entities import ManagerRole, User
        from models.wichat.announcements import announcement_history, publish_announcement

        role = self.chat.db.execute_insert(insert(ManagerRole).values(name='受众角色'))
        self.chat.db.execute_update(update(User).where(User.username == 'alice').values(role_id=role, status='approved'))
        result = publish_announcement(self.chat, 'publisher', ' 发布标题 ',
                                      '<p onclick="alert(1)"><b>正文</b><img src=x><script>bad()</script></p>', [role])
        row = query_inbox(self.chat, 'alice', 0, 20)['announcements'][0]
        self.assertEqual(row['id'], result['id'])
        self.assertIn('<b>正文</b>', row['rich_body'])
        for unsafe in ('onclick', '<img', '<script'):
            self.assertNotIn(unsafe, row['rich_body'])
        self.assertEqual(query_inbox(self.chat, 'bob', 0, 20)['announcements'], [])
        with self.assertRaises(ValueError):
            publish_announcement(self.chat, 'publisher', '标题', '<b>正文</b>', [role + 100])
        self.announce('legacy')
        history = announcement_history(self.chat, 0, 20)
        self.assertEqual([item['id'] for item in history['announcements']], [result['id']])
        self.assertEqual(history['announcements'][0]['role_names'], ['受众角色'])
        self.assertEqual(history['announcements'][0]['rich_body'], row['rich_body'])
        self.chat.db.execute_update(update(User).where(User.username == 'alice').values(role_id=None))
        self.assertFalse(read_inbox(self.chat, 'alice', [result['id']], [])['announcement_results'][0]['success'])

    def test_legacy_admin_without_role_receives_system_role_announcements(self):
        from models.manager.entities import ManagerRole, User
        from models.wichat.announcements import publish_announcement

        system_role = self.chat.db.execute_insert(insert(ManagerRole).values(name='验收系统管理员', kind='system'))
        other_role = self.chat.db.execute_insert(insert(ManagerRole).values(name='验收其他角色', kind='regular'))
        self.chat.db.execute_update(update(User).where(User.username == 'alice').values(
            status='approved', is_admin=1, role_id=None,
        ))
        self.chat.db.execute_update(update(User).where(User.username == 'bob').values(
            status='approved', is_admin=0, role_id=None,
        ))
        system_id = publish_announcement(self.chat, 'publisher', '系统角色公告', '<p>正文</p>', [system_role])['id']
        publish_announcement(self.chat, 'publisher', '其他角色公告', '<p>正文</p>', [other_role])
        self.assertEqual([row['id'] for row in query_inbox(self.chat, 'alice', 0, 20)['announcements']], [system_id])
        self.assertEqual(query_inbox(self.chat, 'bob', 0, 20)['announcements'], [])
        self.assertTrue(read_inbox(self.chat, 'alice', [system_id], [])['announcement_results'][0]['success'])

    def test_announcement_duration_controls_visibility_and_history(self):
        from models.manager.entities import ManagerRole, User
        from models.wichat.announcements import announcement_history, publish_announcement

        role = self.chat.db.execute_insert(insert(ManagerRole).values(name='有效期测试'))
        self.chat.db.execute_update(update(User).where(User.username == 'alice').values(role_id=role, status='approved'))
        args = (self.chat, 'publisher', '有效期测试', '<p>公告正文</p>', [role])
        for invalid in (0, 366, True, 1.5):
            with self.assertRaises(ValueError):
                publish_announcement(*args, duration_days=invalid)
        announcement_id = publish_announcement(*args, duration_days=7)['id']
        row = announcement_history(self.chat, 0, 20)['announcements'][0]
        self.assertEqual(datetime.fromisoformat(row['expires_at']) - datetime.fromisoformat(row['published_at']),
                         timedelta(days=7))
        self.assertEqual(query_inbox(self.chat, 'alice', 0, 20)['announcements'][0]['id'], announcement_id)
        self.chat.db.execute_update(update(AbaoAnnouncement).where(AbaoAnnouncement.id == announcement_id).values(
            expires_at=datetime.now(timezone.utc).replace(tzinfo=None) - timedelta(seconds=1),
        ))
        self.assertEqual(query_inbox(self.chat, 'alice', 0, 20)['announcements'], [])
        self.assertFalse(read_inbox(self.chat, 'alice', [announcement_id], [])['announcement_results'][0]['success'])
        self.assertEqual(announcement_history(self.chat, 0, 20)['announcements'][0]['status'], '已过展示期')

    def test_stop_and_delete_manual_announcement(self):
        from sqlalchemy import select
        from models.manager.entities import ManagerRole, User
        from models.wichat.announcements import announcement_history, manage_announcement, publish_announcement
        from models.wichat.entities import AbaoAnnouncementAudience, AbaoAnnouncementRead

        role = self.chat.db.execute_insert(insert(ManagerRole).values(name='管理验收角色'))
        self.chat.db.execute_update(update(User).where(User.username.in_(['alice', 'bob'])).values(
            role_id=role, status='approved',
        ))
        key = publish_announcement(self.chat, 'publisher', '验收公告', '<p>正文</p>', [role])['id']
        self.assertTrue(read_inbox(self.chat, 'alice', [key], [])['announcement_results'][0]['success'])
        self.assertEqual(query_inbox(self.chat, 'bob', 0, 20)['announcement_unread'], 1)
        self.assertTrue(manage_announcement(self.chat, key, 'stop'))
        self.assertTrue(manage_announcement(self.chat, key, 'stop'))
        self.assertEqual(query_inbox(self.chat, 'bob', 0, 20)['announcement_unread'], 0)
        stopped = announcement_history(self.chat, 0, 20)['announcements'][0]
        self.assertEqual(stopped['status'], '已停止展示')
        self.assertTrue(stopped['can_resume'])
        for _ in range(2):
            self.assertTrue(manage_announcement(self.chat, key, 'resume'))
        resumed = announcement_history(self.chat, 0, 20)['announcements'][0]
        self.assertEqual(resumed['status'], '展示中')
        self.assertFalse(resumed['can_resume'])
        self.assertEqual(resumed['expires_at'], stopped['expires_at'])
        self.assertEqual(resumed['published_at'], stopped['published_at'])
        self.assertEqual(query_inbox(self.chat, 'alice', 0, 20)['announcement_unread'], 0)
        self.assertEqual(query_inbox(self.chat, 'bob', 0, 20)['announcement_unread'], 1)
        self.assertEqual(query_inbox(self.chat, 'outside', 0, 20)['announcement_unread'], 0)
        self.assertTrue(manage_announcement(self.chat, key, 'stop'))
        self.chat.db.execute_update(update(AbaoAnnouncement).where(AbaoAnnouncement.id == key).values(
            expires_at=datetime(2000, 1, 1),
        ))
        self.assertFalse(announcement_history(self.chat, 0, 20)['announcements'][0]['can_resume'])
        with self.assertRaisesRegex(ValueError, '公告已过展示期'):
            manage_announcement(self.chat, key, 'resume')
        self.assertEqual(query_inbox(self.chat, 'bob', 0, 20)['announcement_unread'], 0)
        self.assertTrue(manage_announcement(self.chat, key, 'delete'))
        self.assertEqual(announcement_history(self.chat, 0, 20)['announcements'], [])
        for model in (AbaoAnnouncementAudience, AbaoAnnouncementRead):
            self.assertEqual(self.chat.db.execute_query(select(model.announcement_id).where(model.announcement_id == key)), [])
        self.announce('legacy')
        self.assertFalse(manage_announcement(self.chat, 'legacy', 'resume'))
        self.assertFalse(manage_announcement(self.chat, 'legacy', 'delete'))
        self.assertFalse(manage_announcement(self.chat, key, 'delete'))

    def test_announcement_formatting_allows_only_safe_css(self):
        from models.wichat.announcements import _AnnouncementHTML

        parser = _AnnouncementHTML()
        parser.feed('<h2 class="ql-align-center injected"><span class="ql-size-large" '
                    'style="color: rgb(0, 102, 204); position:fixed; background-image:url(https://example.test); '
                    'background-color:#ffeeaa" onclick="alert(1)"><s>正文</s></span></h2>')
        self.assertEqual(''.join(parser.parts),
                         '<h2 class="ql-align-center"><span class="ql-size-large" '
                         'style="color:rgb(0, 102, 204);background-color:#ffeeaa"><s>正文</s></span></h2>')

    def test_scheduler_alert_is_classified_once_without_parsing_text(self):
        from models.wichat.entities import AbaoOutbox

        cid = self.chat.ensure_abao_conversation('alice')
        normal = self.chat.send(cid, 'abao', '调度失败提醒', 'ordinary')
        self.chat.db.execute_update(insert(AbaoOutbox).values(
            id='event1', event_key='test-alert', username='alice', event_type='scheduler_failed',
            payload_json='{}', status='delivered',
        ))
        alert = self.chat.send(cid, 'abao', '结构化来源', 'abao-event-event1')
        data = query_inbox(self.chat, 'alice', 0, 20)
        self.assertEqual(data['message_unread'], 2)
        self.assertEqual([(row['through_message_id'], row['unread']) for row in data['messages']], [(normal, 1)])
        self.assertEqual([(row['through_message_id'], row['unread']) for row in data['scheduler_alerts']], [(alert, 1)])
        latest_chat = self.chat.send(cid, 'abao', '普通回复', 'later-chat')
        item = {'conversation_id': cid, 'through_message_id': latest_chat, 'category': 'chat'}
        result = read_inbox(self.chat, 'alice', [], [item])
        self.assertEqual(result['message_unread'], 1)
        self.assertEqual(result['messages'], [])
        self.assertEqual(result['scheduler_alerts'][0]['through_message_id'], alert)
        self.assertEqual(self.chat.conversations('alice')[0]['unread'], 1)
        invalid = read_inbox(self.chat, 'alice', [], [{**item, 'through_message_id': alert}])
        self.assertFalse(invalid['message_results'][0]['success'])
        self.assertEqual(invalid['message_unread'], 1)

class AbaoInboxRoutesTest(unittest.IsolatedAsyncioTestCase):
    async def test_session_required_for_queries_and_mutations(self):
        from unittest.mock import AsyncMock
        from views import abao_inbox_view

        with patch.object(abao_inbox_view, 'aapproved_manager_user', AsyncMock(return_value=None)), \
                patch.object(abao_inbox_view, '_run', AsyncMock()) as run:
            self.assertEqual((await abao_inbox_view.query(None, {})).status_code, 401)
            self.assertEqual((await abao_inbox_view.read(None, {})).status_code, 401)
            run.assert_not_awaited()

    async def test_rejects_malformed_boundary_without_calling_storage(self):
        from unittest.mock import AsyncMock
        from views import abao_inbox_view

        with patch.object(abao_inbox_view, 'aapproved_manager_user', AsyncMock(return_value={'username': 'alice'})), \
                patch.object(abao_inbox_view, '_run', AsyncMock()) as run:
            response = await abao_inbox_view.read(None, {
                'conversations': [{'conversation_id': 'test', 'through_message_id': True}],
            })
            self.assertEqual(response.status_code, 400)
            run.assert_not_awaited()

    async def test_account_switch_cannot_apply_a_previous_tabs_read(self):
        from unittest.mock import AsyncMock
        from views import abao_inbox_view

        with patch.object(abao_inbox_view, 'aapproved_manager_user', AsyncMock(return_value={'username': 'bob'})), \
                patch.object(abao_inbox_view, '_run', AsyncMock()) as run:
            payload = {'expected_user': 'alice'}
            self.assertEqual((await abao_inbox_view.query(None, payload)).status_code, 401)
            self.assertEqual((await abao_inbox_view.read(None, payload)).status_code, 401)
            run.assert_not_awaited()

    async def test_publication_requires_its_own_permission(self):
        from unittest.mock import AsyncMock
        from views import abao_inbox_view

        user = {'username': 'alice', 'status': 'approved', 'allowed_menus': ['system:app-config']}
        with patch.object(abao_inbox_view, 'aapproved_manager_user', AsyncMock(return_value=user)), \
                patch.object(abao_inbox_view, '_run', AsyncMock(return_value={})) as run:
            self.assertEqual((await abao_inbox_view.history(None, {})).status_code, 403)
            self.assertEqual((await abao_inbox_view.publish(None, {})).status_code, 403)
            self.assertEqual((await abao_inbox_view.manage(None, 'a', 'delete', {})).status_code, 403)
            self.assertEqual((await abao_inbox_view.manage(None, 'a', 'resume', {})).status_code, 403)
            run.assert_not_awaited()
            user['allowed_menus'] = ['system:announcements']
            self.assertTrue((await abao_inbox_view.history(None, {}))['success'])
            self.assertTrue((await abao_inbox_view.publish(None, {}))['success'])
            run.return_value = True
            self.assertTrue((await abao_inbox_view.manage(None, 'a', 'resume', {}))['success'])
            run.assert_awaited_with(abao_inbox_view.manage_announcement, 'a', 'resume')
            run.side_effect = ValueError('公告已过展示期，无法开启展示')
            self.assertEqual((await abao_inbox_view.manage(None, 'a', 'resume', {})).status_code, 400)
