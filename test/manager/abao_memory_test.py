import unittest
import json
import asyncio
from unittest.mock import patch
from datetime import datetime, timedelta

from sqlalchemy import func, select

from models.wichat.entities import AbaoMemory, AbaoCandidate, AbaoFollowUp, AbaoOutbox, ChatConversation, ChatMessage
from models.chat.repository import ChatMessage as SessionMessage, UserSession
from models.wichat.memory import AbaoMemoryConflictError, AbaoMemoryService
from models.wichat.memory_judge import parse_memory_judgment
from models.wichat.memory_judge import capture_judged_memory
from test.storage.orm_support import MemoryDatabase


class AbaoMemoryServiceTest(unittest.TestCase):
    def setUp(self):
        self.client = MemoryDatabase()
        self.database = self.client.storage
        self.service = AbaoMemoryService(self.database)

    def test_memory_is_owner_scoped_and_only_active_rows_are_recalled(self):
        candidate = self.service.add_candidate('alice', '每周五整理项目周报', 'preference')
        memory = self.service.accept_candidate('alice', candidate['id'])
        with self.database.transaction() as session:
            accepted_source = session.get(AbaoCandidate, candidate['id'])
            self.assertEqual('', accepted_source.content)
        self.assertEqual([memory['id']], [row['id'] for row in self.service.recall('alice', '项目周报')])
        self.assertEqual([memory['id']], [row['id'] for row in self.service.recall('alice', '根据我这周的工作写周报')])
        self.assertEqual([], self.service.recall('bob', '项目周报'))
        self.service.set_memory_status('alice', memory['id'], 'inactive')
        self.assertEqual([], self.service.recall('alice', '项目周报'))
        self.assertEqual(1, len(self.service.list_memories('alice', include_inactive=True)))

    def test_manual_memory_is_saved_directly_and_auto_capture_is_active(self):
        manual = self.service.save_memory('alice', '每周五整理项目周报', 'preference', 'manual')
        automatic = self.service.capture_if_enabled('alice', 'chat', 'turn-1', '智能对话问题：项目周报如何整理')
        repeated = self.service.capture_if_enabled('alice', 'chat', 'turn-1', '智能对话问题：项目周报如何整理')
        self.assertEqual('active', manual['status'])
        self.assertEqual('active', automatic['status'])
        self.assertEqual(automatic['id'], repeated['id'])
        self.assertEqual([], self.service.candidates('alice'))
        self.assertEqual(2, len(self.service.list_memories('alice', include_inactive=True)))

    def test_memory_judgment_parser_accepts_only_valid_structured_memories(self):
        self.assertEqual({'content': '我负责数据平台项目', 'category': 'profile'}, parse_memory_judgment(
            '```json\n{"remember":true,"content":"我负责数据平台项目","category":"profile"}\n```'))
        self.assertIsNone(parse_memory_judgment('{"remember":false,"content":""}'))
        self.assertIsNone(parse_memory_judgment('{"remember":true,"content":"","category":"profile"}'))
        self.assertIsNone(parse_memory_judgment('{"remember":true,"content":"我的 token=abc","category":"profile"}'))

    def test_auto_capture_never_sends_declined_or_sensitive_input_to_model(self):
        with patch('models.wichat.memory_judge.get_llm_client') as client:
            for source in ('abao', 'chat', 'knowledge'):
                for content in ('不要记住我的项目', 'password=synthetic_value'):
                    self.assertIsNone(asyncio.run(capture_judged_memory(
                        self.service, 'alice', source, 'source-1', content)))
            client.assert_not_called()

    def test_edit_uses_version_and_deleted_content_is_not_exported_or_recalled(self):
        candidate = self.service.add_candidate('alice', '项目周报每周五整理', 'work')
        memory = self.service.accept_candidate('alice', candidate['id'])
        edited = self.service.update_memory('alice', memory['id'], '项目周报每周四整理', expected_version=1)
        self.assertEqual(2, edited['version'])
        with self.assertRaises(AbaoMemoryConflictError):
            self.service.update_memory('alice', memory['id'], '旧内容', expected_version=1)
        self.assertTrue(self.service.delete_memory('alice', memory['id']))
        self.assertEqual([], self.service.export_memories('alice'))
        self.assertEqual([], self.service.recall('alice', '项目周报'))
        with self.database.transaction() as session:
            row = session.get(AbaoMemory, memory['id'])
            self.assertEqual('', row.content)

    def test_manual_memory_accepts_credential_text(self):
        memory = self.service.save_memory('alice', 'password=synthetic_value')
        edited = self.service.update_memory('alice', memory['id'], 'API_KEY: synthetic_value', expected_version=1)
        self.assertEqual('API_KEY: synthetic_value', edited['content'])
        self.assertEqual([edited['content']], [item['content'] for item in self.service.recall('alice', 'API_KEY')])
        self.assertEqual([], self.service.recall('bob', 'API_KEY'))
        candidate = self.service.add_candidate('alice', 'token=synthetic_value')
        self.assertEqual(candidate['content'], self.service.accept_candidate('alice', candidate['id'])['content'])
        selected = self.service.capture_if_enabled('alice', 'wichat', 'conversation:1', 'secret=synthetic_value')
        self.assertEqual('secret=synthetic_value', selected['content'])

    def test_source_consent_dedup_and_rejection_suppression(self):
        defaults = self.service.preferences('alice')['sources']
        self.assertTrue(all(defaults.values()))
        self.service.update_preferences('alice', {'sources': {'chat': False}})
        self.assertIsNone(self.service.capture_if_enabled('alice', 'chat', 'turn-1', '问题：项目周报'))
        prefs = self.service.update_preferences('alice', {'sources': {'chat': True}})
        self.assertTrue(prefs['sources']['chat'])
        memory = self.service.capture_if_enabled('alice', 'chat', 'turn-1', '问题：项目周报', source_excerpt='password=abc123')
        repeated = self.service.capture_if_enabled('alice', 'chat', 'turn-1', '问题：项目周报')
        self.assertEqual(memory['id'], repeated['id'])
        self.assertEqual('', memory['source_excerpt'])
        self.assertEqual([], self.service.candidates('alice'))
        accepted = self.service.capture_if_enabled('alice', 'chat', 'turn-2', '问题：数据库查询')
        self.assertTrue(self.service.recall('alice', '数据库查询'))
        self.service.update_preferences('alice', {'sources': {'chat': False}})
        self.assertEqual([], self.service.recall('alice', '数据库查询'))
        self.service.update_preferences('alice', {'sources': {'chat': True}})
        self.assertTrue(self.service.set_memory_status('alice', accepted['id'], 'inactive'))
        self.assertTrue(self.service.delete_memory('alice', memory['id']))
        self.assertIsNone(self.service.capture_if_enabled('alice', 'chat', 'turn-1', '问题：项目周报'))

    def test_activity_summary_becomes_one_memory_per_month(self):
        self.service.update_preferences('alice', {'quiet_start': '00:00', 'quiet_end': '00:00'})
        modules = [{'module': 'knowledge-base', 'name': '知识库', 'visits': 7}]
        self.service.capture_activity_summary('alice', modules, '2026-11')
        self.service.capture_activity_summary('alice', modules, '2026-11')
        memories = self.service.list_memories('alice', include_inactive=True)
        self.assertEqual(1, len(memories))
        self.assertEqual('activity', memories[0]['source_type'])
        self.assertIn('7 次', memories[0]['content'])
        self.assertEqual([], self.service.candidates('alice'))
        follow_ups = self.service.list_follow_ups('alice')
        self.assertEqual(1, len(follow_ups))
        self.assertEqual('help_offer', follow_ups[0]['kind'])
        with self.database.transaction() as session:
            row = session.get(AbaoFollowUp, follow_ups[0]['id'])
            row.next_at = datetime.now() - timedelta(minutes=1)
        claimed = self.service.claim_due_follow_up()
        self.assertEqual('help_offer', claimed['kind'])
        self.service.finish_follow_up(claimed['id'], claimed['follow_count'], True, claimed['claimed_until'])
        self.assertIsNone(self.service.claim_due_follow_up())
        self.service.update_preferences('alice', {'sources': {'activity': False}})
        self.service.capture_activity_summary('alice', [{'module': 'workflow', 'name': '工作流', 'visits': 8}], '2026-12')
        self.assertEqual(1, len(self.service.list_follow_ups('alice')))

    def test_explicit_follow_up_works_when_automatic_abao_capture_is_disabled(self):
        self.service.update_preferences('alice', {'sources': {'abao': False},
            'quiet_start': '00:00', 'quiet_end': '00:00'})
        self.assertIsNone(self.service.create_follow_up('alice', '自动捕获的问题', 'abao', 'auto-1'))
        follow = self.service.create_follow_up('alice', '用户明确安排的提醒', 'manual', 'manual-1')
        self.assertIsNotNone(follow)
        with self.database.transaction() as session:
            row = session.get(AbaoFollowUp, follow['id'])
            row.next_at = datetime.now() - timedelta(minutes=1)
        self.assertEqual(follow['id'], self.service.claim_due_follow_up()['id'])

    def test_follow_up_draft_requires_confirmation_and_uses_selected_time(self):
        from models.wichat.follow_up_time import beijing_time, suggested_time

        now = datetime(2026, 11, 18, 9, tzinfo=beijing_time)
        tomorrow = (now + timedelta(days=1)).date()
        self.assertEqual(suggested_time('明天下午三点十五分提醒我', now=now), f'{tomorrow}T15:15')
        self.assertEqual(suggested_time('今天晚上十二点提醒我', now=now), f'{tomorrow}T00:00')
        suggested = suggested_time('今天下午三点提醒我核对交接表', now=now)
        self.assertEqual('2026-11-18T15:00', suggested)
        draft = self.service.create_follow_up('alice', '核对交接表', 'manual', 'message-1', draft=True)
        self.assertEqual('draft', draft['status'])
        self.assertIsNone(self.service.claim_due_follow_up())
        future = (datetime.now(beijing_time) + timedelta(days=2)).strftime('%Y-%m-%dT%H:%M')
        self.assertFalse(self.service.update_follow_up('bob', draft['id'], 'scheduled', remind_at=future))
        self.assertTrue(self.service.update_follow_up('alice', draft['id'], 'scheduled', remind_at=future))
        self.assertEqual(future, self.service.list_follow_ups('alice')[0]['remind_at'])

    def test_chat_follow_up_update_only_changes_the_referenced_item(self):
        first = self.service.create_follow_up('alice', '核对交接表', 'manual', 'one')
        second = self.service.create_follow_up('alice', '核对报表', 'manual', 'two')
        self.assertFalse(self.service.resolve_latest_follow_up('alice', '已解决'))
        self.assertFalse(self.service.resolve_latest_follow_up('bob', '已解决', follow_id=first['id']))
        self.assertTrue(self.service.resolve_latest_follow_up('alice', '已解决', follow_id=first['id']))
        states = {item['id']: item['status'] for item in self.service.list_follow_ups('alice')}
        self.assertEqual({first['id']: 'resolved', second['id']: 'scheduled'}, states)

    def test_claimed_follow_up_is_sent_and_advanced_in_same_transaction(self):
        from models.manager.entities import User
        from models.wichat.service import WiChatService

        self.service.update_preferences('alice', {'quiet_start': '00:00', 'quiet_end': '00:00'})
        follow = self.service.create_follow_up('alice', '核对交接表', 'manual', 'one')
        with self.service.database.transaction() as session:
            session.add(User(username='alice', password_hash='fixture', status='approved'))
            session.get(AbaoFollowUp, follow['id']).next_at = datetime.now() - timedelta(minutes=1)
        job = self.service.claim_due_follow_up()
        client_id = f"abao-followup-{follow['id']}-1"
        chat = WiChatService(self.client)
        with patch('models.wichat.sync.enabled', return_value=False):
            self.assertTrue(self.service._deliver_claimed(chat, AbaoFollowUp, job, '请核对交接表', client_id))
            self.assertFalse(self.service._deliver_claimed(chat, AbaoFollowUp, job, '请核对交接表', client_id))
        conversation_id = chat.ensure_abao_conversation('alice')
        self.assertIsNotNone(chat.find_message_by_client_id(conversation_id, 'abao', client_id))
        self.assertEqual('waiting', self.service.list_follow_ups('alice')[0]['status'])

    def test_follow_up_respects_consent_and_user_can_stop_it(self):
        self.service.update_preferences('alice', {'reminders_enabled': False})
        self.assertIsNone(self.service.create_follow_up('alice', '报表导入失败'))
        self.service.update_preferences('alice', {'reminders_enabled': True})
        follow = self.service.create_follow_up('alice', '报表导入失败', 'abao', 'message-1')
        repeated = self.service.create_follow_up('alice', '新的表述', 'abao', 'message-1')
        self.assertEqual(follow['id'], repeated['id'])
        self.assertTrue(self.service.update_follow_up('alice', follow['id'], 'dismissed'))
        self.assertEqual('dismissed', self.service.list_follow_ups('alice')[0]['status'])
        self.assertTrue(self.service.create_follow_up('alice', '新的问题', 'abao', 'message-2'))

    def test_ordinary_questions_do_not_modify_or_create_follow_ups(self):
        self.service.create_follow_up('alice', '排查导入', 'manual', 'one')
        self.assertFalse(self.service.resolve_latest_follow_up('alice', '不要标记为已解决，我还在排查'))
        self.assertIsNone(self.service.capture_follow_up_if_needed('alice', 'chat', 'two', '如何避免导入失败？'))
        self.assertEqual(['scheduled'], [x['status'] for x in self.service.list_follow_ups('alice')])

    def test_follow_up_daily_cap_and_frequency_are_configurable(self):
        self.service.update_preferences('alice', {'proactive_daily_limit': 1, 'topic_gap_days': 5, 'max_follow_ups': 1,
            'quiet_start': '00:00', 'quiet_end': '00:00', 'sources': {'chat': True}})
        first = self.service.create_follow_up('alice', '周报问题 A', 'abao', 'message-A')
        self.assertEqual(first['id'], self.service.create_follow_up('alice', '周报问题 A', 'chat', 'other-A')['id'])
        second = self.service.create_follow_up('alice', '导入问题 B', 'abao', 'message-B')
        with self.database.transaction() as session:
            for follow_id in (first['id'], second['id']):
                row = session.get(AbaoFollowUp, follow_id)
                row.next_at = datetime.now() - timedelta(minutes=1)
        claimed = self.service.claim_due_follow_up()
        self.assertIsNotNone(claimed)
        self.assertIsNone(self.service.claim_due_follow_up())
        self.service.finish_follow_up(claimed['id'], claimed['follow_count'], True, claimed['claimed_until'])
        self.assertEqual('sent', next(row for row in self.service.list_follow_ups('alice')
            if row['id'] == claimed['id'])['status'])
        with self.assertRaises(ValueError):
            self.service.update_preferences('alice', {'proactive_daily_limit': 11})

    def test_outbox_event_key_is_idempotent(self):
        for _ in range(2):
            self.service.enqueue('workflow:run-1:alice', 'alice', 'workflow_failed', {'title': '流程失败'})
        with self.database.transaction() as session:
            count = session.scalar(select(func.count()).select_from(AbaoOutbox))
        self.assertEqual(1, count)

    def test_outbox_stores_complete_json_and_rejects_oversized_payload(self):
        import json

        payload = {'reason': '中文😀"\\', 'extra': ''}
        payload['extra'] = 'x' * (8000 - len(json.dumps(payload, ensure_ascii=False)))
        self.service.enqueue('boundary', 'alice', 'workflow_failed', payload)
        job = self.service.claim_notification()
        self.assertEqual(len(job['payload_json']), 8000)
        self.assertEqual(json.loads(job['payload_json']), payload)
        payload['extra'] += 'x'
        with self.assertRaisesRegex(ValueError, '8000'):
            self.service.enqueue('overflow', 'alice', 'workflow_failed', payload)
        with self.database.transaction() as session:
            with self.assertRaisesRegex(ValueError, '8000'):
                self.service.enqueue_in_session(session, 'overflow-in-session', 'alice', 'workflow_failed', payload)
            self.assertEqual(session.scalar(select(func.count()).select_from(AbaoOutbox)), 1)

    def test_invalid_historical_outbox_payload_fails_without_retry(self):
        self.service.enqueue('legacy', 'alice', 'workflow_failed', {})
        with self.database.transaction() as session:
            session.scalar(select(AbaoOutbox)).payload_json = '{"reason":'
        self.assertIsNone(self.service.claim_notification())
        row, = self.service.list_notifications('alice')
        self.assertIn('损坏', row['reason'])
        self.assertFalse(self.service.retry_notification('alice', row['id']))
        self.assertIsNone(self.service.claim_notification())

    def test_expired_notification_claim_cannot_complete_new_claim(self):
        self.service.enqueue('stale-claim', 'alice', 'workflow_failed', {})
        first = self.service.claim_notification()
        with self.database.transaction() as session:
            session.get(AbaoOutbox, first['id']).claimed_until = datetime.now() - timedelta(seconds=5)
        second = self.service.claim_notification()
        self.assertFalse(self.service.finish_notification(first['id'], first['attempts'], False))
        self.assertTrue(self.service.finish_notification(second['id'], second['attempts'], True))

    def test_expired_follow_up_claim_cannot_complete_new_claim(self):
        self.service.update_preferences('alice', {'quiet_start': '00:00', 'quiet_end': '00:00'})
        follow = self.service.create_follow_up('alice', '检查导入', 'manual')
        with self.database.transaction() as session:
            session.get(AbaoFollowUp, follow['id']).next_at = datetime.now() - timedelta(days=1)
        first = self.service.claim_due_follow_up()
        first['claimed_until'] = datetime.now().replace(microsecond=0) - timedelta(seconds=5)
        with self.database.transaction() as session:
            session.get(AbaoFollowUp, follow['id']).claimed_until = first['claimed_until']
        second = self.service.claim_due_follow_up()
        self.assertFalse(self.service.finish_follow_up(first['id'], first['follow_count'], False, first['claimed_until']))
        self.assertTrue(self.service.finish_follow_up(second['id'], second['follow_count'], True, second['claimed_until']))

    def test_notification_claim_queries_support_mysql_57(self):
        from contextlib import contextmanager
        from sqlalchemy.dialects import mysql

        statements = []

        class Session:
            def scalar(self, statement):
                statements.append(str(statement.compile(dialect=mysql.dialect())))
                return None

        class Database:
            @contextmanager
            def transaction(self):
                yield Session()

        service = AbaoMemoryService(Database())
        self.assertIsNone(service.claim_notification())
        self.assertIsNone(service.claim_due_follow_up())
        self.assertEqual(2, len(statements))
        for statement in statements:
            self.assertIn('FOR UPDATE', statement)
            self.assertNotIn('SKIP LOCKED', statement.upper())

    def test_failed_notification_is_visible_and_owner_can_retry(self):
        self.service.enqueue('workflow:run-failed:alice', 'alice', 'workflow_failed',
            {'title': '工作流失败', 'reason': '请打开经纬工作流查看运行详情。'})
        claimed = self.service.claim_notification()
        with self.database.transaction() as session:
            session.get(AbaoOutbox, claimed['id']).attempts = 8
        self.assertTrue(self.service.finish_notification(claimed['id'], 8, False))
        self.assertEqual(1, len(self.service.list_notifications('alice')))
        self.assertEqual([], self.service.list_notifications('bob'))
        self.assertTrue(self.service.retry_notification('alice', claimed['id']))
        self.assertFalse(self.service.retry_notification('bob', claimed['id']))
        self.assertEqual(claimed['id'], self.service.claim_notification()['id'])

    def test_task_alert_setting_is_independent_from_proactive_follow_ups(self):
        defaults = self.service.preferences('alice')
        self.assertTrue(defaults['task_alerts_enabled'])
        self.service.update_preferences('alice', {'reminders_enabled': False})
        preferences = self.service.preferences('alice')
        self.assertFalse(preferences['reminders_enabled'])
        self.assertTrue(preferences['task_alerts_enabled'])
        self.service.update_preferences('alice', {'task_alerts_enabled': False})
        self.assertFalse(self.service.preferences('alice')['task_alerts_enabled'])

    def test_export_pages_all_personal_memories(self):
        for index in range(101):
            candidate = self.service.add_candidate('alice', f'工作记录项目第{index}项')
            self.service.accept_candidate('alice', candidate['id'])
        self.assertEqual(101, len(self.service.export_memories('alice')))

    def test_backfill_preview_and_import_recheck_owner_and_source_consent(self):
        self.service.update_preferences('alice', {'sources': {'chat': True}})
        with self.database.transaction() as session:
            session.add(UserSession(username='alice', session_id='alice-chat', session_name='项目周报'))
            session.add(SessionMessage(session_id='alice-chat', payload_json=json.dumps(
                {'role': 'user', 'content': '请总结项目周报'})))
            session.add(UserSession(username='bob', session_id='bob-chat', session_name='私有对话'))
            session.add(SessionMessage(session_id='bob-chat', payload_json=json.dumps(
                {'role': 'user', 'content': 'alice 的私有项目'})))
        preview = self.service.preview_backfill('alice', 'chat')
        self.assertEqual(1, len(preview))
        result = self.service.import_backfill('alice', 'chat', [preview[0]['source_id']])
        self.assertEqual({'created_count': 1, 'suppressed_count': 0}, result)
        self.assertEqual(1, len(self.service.list_memories('alice', include_inactive=True)))
        self.service.update_preferences('alice', {'sources': {'chat': False}})
        with self.assertRaises(ValueError):
            self.service.import_backfill('alice', 'chat', [preview[0]['source_id']])

    def test_abao_history_backfill_reads_only_current_users_messages(self):
        with self.database.transaction() as session:
            session.add(ChatConversation(id='abao-alice', kind='direct', direct_key='abao|alice', created_by='alice'))
            session.add(ChatMessage(conversation_id='abao-alice', sender='alice', client_id='alice-1', body='请记住 token=synthetic_value'))
            session.add(ChatMessage(conversation_id='abao-alice', sender='abao', client_id='abao-1', body='我会帮你记住'))
        preview = self.service.preview_backfill('alice', 'abao')
        self.assertEqual(1, len(preview))
        self.assertIn('token=synthetic_value', preview[0]['content'])
        result = self.service.import_backfill('alice', 'abao', [preview[0]['source_id']])
        self.assertEqual(1, result['created_count'])
        self.assertIn('token=synthetic_value', self.service.list_memories('alice')[0]['content'])


if __name__ == '__main__':
    unittest.main()
