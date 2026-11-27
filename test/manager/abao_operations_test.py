from datetime import date, datetime, timedelta
from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import patch

from models.wichat.entities import AbaoOutbox
from models.wichat.service import WiChatService
from test.storage.support import isolated_storage


class AbaoOperationsTest(TestCase):
    def setUp(self):
        # Delivery is covered separately; this suite verifies the durable database changes.
        for publisher in ('sync', 'group_answer', 'group_automation'):
            self.enterContext(patch(f'models.wichat.{publisher}.notify'))

    def test_birthday_stats_and_retry_are_limited_to_today(self):
        from models.wichat.birthday import birthday_operations

        today = date(2026, 11, 10)
        with isolated_storage() as (database, _):
            with database.transaction() as session:
                for index, day in enumerate((today, today - timedelta(days=1))):
                    session.add(AbaoOutbox(id=str(index), username='fixture', event_type='birthday',
                                           event_key=f'birthday:1:{day}', payload_json='{}', status='failed', attempts=8))
            with patch('models.wichat.birthday.SHANGHAI'), \
                 patch('models.wichat.birthday.datetime') as clock, \
                 patch('models.wichat.birthday.birthday_window', return_value=None) as window:
                clock.now.return_value = datetime(2026, 11, 10, 8)
                self.assertEqual(birthday_operations(database)['failed'], 1)
                with self.assertRaises(ValueError):
                    birthday_operations(database, retry=True)
                window.return_value = today
                self.assertEqual(birthday_operations(database, retry=True)['retried'], 1)
                self.assertEqual(birthday_operations(database)['backlog'], 1)
            with database.transaction() as session:
                self.assertEqual(session.get(AbaoOutbox, '1').status, 'failed')

    def test_group_defaults_and_fixed_silent_hours(self):
        from models.manager.config import normalize_group_abao
        from models.wichat.birthday import SHANGHAI
        from models.wichat.group_answer import automatic_answer_allowed
        from models.wichat.group_automation import offwork_due

        self.assertEqual(normalize_group_abao({'offwork_reminder': False, 'game_leaderboard': False, 'offwork_game': True}), {
            'auto_answer': True, 'offwork_time': '',
        })
        self.assertEqual(normalize_group_abao({'offwork_reminder': True, 'quiet_start': '13:00'})['offwork_time'], '17:30')
        with self.assertRaises(ValueError):
            normalize_group_abao({'offwork_time': '13:00'})

        policy = normalize_group_abao({'offwork_time': '17:45'})
        weekday = datetime(2026, 11, 10, 17, 45, tzinfo=SHANGHAI)
        self.assertEqual(offwork_due(policy, weekday), weekday)
        self.assertIsNone(offwork_due(policy, weekday - timedelta(minutes=1)))
        self.assertIsNone(offwork_due(policy, weekday + timedelta(minutes=15)))
        self.assertIsNone(offwork_due(policy, weekday + timedelta(days=4)))
        self.assertIsNone(offwork_due({**policy, 'offwork_time': ''}, weekday))
        end = weekday.replace(hour=18, minute=0)
        end_policy = normalize_group_abao({'offwork_time': '18:00'})
        self.assertEqual(offwork_due(end_policy, end + timedelta(seconds=30)), end)
        self.assertIsNone(offwork_due(end_policy, end + timedelta(minutes=1)))


        with patch('models.wichat.group_answer.group_policy', return_value=policy), \
             patch('models.wichat.group_answer.datetime') as clock:
            for hour, minute, expected in ((8, 59, False), (9, 0, True), (11, 59, True), (12, 0, False),
                                           (13, 59, False), (14, 0, True), (17, 59, True), (18, 0, False)):
                clock.now.return_value = weekday.replace(hour=hour, minute=minute)
                self.assertEqual(automatic_answer_allowed(), expected, (hour, minute))

    def test_group_question_punctuation_and_wording(self):
        from models.wichat.group_answer import is_question

        message = SimpleNamespace(kind='normal', sender='alice', recalled_at=None,
                                  attachment_id=None, forward_meta=None, reply_meta=None)
        questions = (
            '长沙有哪些美食?', '长沙有哪些美食？', '长沙有哪些美食', '今天开会？',
            '搞定了??', '明天照常吗？！', '几点？我好提前准备。', 'Any updates?',
            '几点', '几号上线', '还要多久', '什么时候发版', '这玩意儿咋用',
            '请问一下，周五能发版么', '请帮忙解释这个字段', '有人知道入口在哪吗',
            '发我一份可以吗。', '可以查一下今天的记录吗🙏', '系统恢复了没',
            '今晚来不来', '这个能不能重试', '走线上还是线下', '那测试环境呢',
            '「快速打开」在哪儿', '「快速打开」能用？', '不确定报错的原因，怎么排查',
            '今天开不开会', '能帮我查一下记录', '求推荐长沙的小吃', '可以么',
        )
        other_messages = (
            '', '？？？', '?！🙂', '……', '收到！', '我在路上呢', '我知道怎么查',
            '我们已经知道什么时候上线', '无论去哪都行', '来不来都可以',
            '把「今天开会？」放在问卷里', '转发一下：“今天开会？”', '这条链接可用：https://example.com/a?b=1',
            'https://example.com/path?', '`SELECT ?` 是占位符', '全部资料已经发了。',
            '@小李 进度怎么样？', '＠小李 今天开会？', '要是下雨就改到明天',
            '哪怕下雨也照常开会', '我还是先下班', '已发出。？？',
            '谁都可以报名', '他什么都准备好了', '多少有点麻烦', '> 今天开会？\n已转发。',
        )
        for expected, examples in ((True, questions), (False, other_messages)):
            for body in examples:
                with self.subTest(body=body):
                    message.body = body
                    self.assertEqual(is_question(message), expected)

    def test_group_answer_recognizes_common_which_questions(self):
        from models.manager.entities import User
        from models.wichat.entities import AbaoGroupSettings, ChatMessage
        from models.wichat.group_answer import claim_group_question, finish_group_answer
        from models.wichat.group_automation import group_settings
        from sqlalchemy import func, select

        with isolated_storage() as (database, _), patch(
            'models.wichat.group_answer.automatic_answer_allowed', return_value=True,
        ):
            with database.transaction() as session:
                session.add_all(User(username=name, password_hash='fixture', status='approved')
                                for name in ('alice', 'bob'))
            chat = WiChatService()
            cid = chat.create_group('alice', '测试组', ['bob'])
            group_settings(chat, cid, {'username': 'alice'}, {'enabled': True})
            body = '长沙有哪些美食?'
            question = chat.send(cid, 'alice', body, 'which-question')
            self.assertIsNone(claim_group_question(chat))
            with database.transaction() as session:
                now = session.scalar(select(func.current_timestamp()))
                session.get(AbaoGroupSettings, cid).answer_enabled_at = now - timedelta(minutes=5)
                session.get(ChatMessage, question).created_at = now - timedelta(minutes=3)
            job = claim_group_question(chat)
            self.assertIsNotNone(job)
            self.assertEqual(job[:2], (question, body))
            finish_group_answer(chat, question, job[2], '测试答案', [])
            with database.transaction() as session:
                answer = session.scalar(select(ChatMessage).where(ChatMessage.kind == 'abao_answer'))
                self.assertEqual(answer.body, '我看没人回答这个问题，那么我来回复一下吧！\n\n测试答案')

    def test_manual_mention_survives_group_and_global_automation_shutdown(self):
        from models.manager.entities import User
        from models.wichat.entities import ChatMessage
        from models.wichat.group_answer import claim_group_question, finish_group_answer
        from models.wichat.group_automation import group_settings
        from sqlalchemy import select

        with isolated_storage() as (database, _):
            with database.transaction() as session:
                session.add_all(User(username=name, password_hash='fixture', status='approved')
                                for name in ('alice', 'bob'))
            chat = WiChatService()
            cid = chat.create_group('alice', '测试组', ['bob'])
            self.assertFalse(group_settings(chat, cid, {'username': 'alice'})['settings']['enabled'])
            question = chat.send(cid, 'alice', '@A宝 请解释二分查找', 'manual')
            with patch('models.wichat.group_answer.automatic_answer_allowed', return_value=False):
                job = claim_group_question(chat)
                self.assertEqual(job[:2], (question, '请解释二分查找'))
                finish_group_answer(chat, question, job[2], '测试答案', [])
            with database.transaction() as session:
                answer = session.scalar(select(ChatMessage).where(ChatMessage.kind == 'abao_answer'))
                self.assertEqual(answer.body, '测试答案')

    def test_reminder_retries_without_using_historical_game_selection(self):
        from models.manager.config import normalize_group_abao
        from models.manager.entities import User
        from models.wichat.birthday import SHANGHAI
        from models.wichat.entities import AbaoGroupDaily, ChatMessage
        from models.wichat.group_automation import group_settings, send_scheduled_group_post
        from sqlalchemy import select

        policy = normalize_group_abao({'offwork_time': '17:45'})
        with isolated_storage() as (database, _), patch(
            'models.wichat.group_automation.group_policy', return_value=policy,
        ):
            with database.transaction() as session:
                session.add_all(User(username=name, password_hash='fixture', status='approved')
                                for name in ('alice', 'bob'))
            chat = WiChatService()
            cid = chat.create_group('alice', '测试组', ['bob'])
            group_settings(chat, cid, {'username': 'alice'}, {'enabled': True})
            planned_at = datetime(2026, 11, 10, 17, 45, tzinfo=SHANGHAI)
            send_scheduled_group_post(chat, cid, planned_at - timedelta(minutes=1))
            with patch.object(chat, 'send', side_effect=RuntimeError('模拟发送失败')):
                with self.assertRaises(RuntimeError):
                    send_scheduled_group_post(chat, cid, planned_at)
            send_scheduled_group_post(chat, cid, planned_at)
            with database.transaction() as session:
                daily = session.get(AbaoGroupDaily, (cid, planned_at.date()))
                self.assertEqual((daily.reminder_status, daily.reminder_game, daily.reminder_attempts),
                                 ('sending', None, 1))
                self.assertEqual(daily.reminder_planned_at, planned_at.replace(tzinfo=None))
                self.assertIsNone(session.scalar(select(ChatMessage.id)))
                daily.reminder_claimed_until = datetime(2000, 1, 1)
                daily.reminder_game = 'snake'
                daily.reminder_rules_version = 1
            send_scheduled_group_post(chat, cid, planned_at)
            with database.transaction() as session:
                daily = session.get(AbaoGroupDaily, (cid, planned_at.date()))
                self.assertEqual((daily.reminder_status, daily.reminder_game, daily.reminder_attempts),
                                 ('delivered', 'snake', 2))
                self.assertEqual(session.scalar(select(ChatMessage.body)), '下班前记得打卡。')
