import unittest

from models.wichat.memory_retrieval import MemoryContext, parse_topics


class AbaoMemoryRetrievalTest(unittest.TestCase):
    def test_context_limits_entries_and_total_budget(self):
        context = MemoryContext()
        context.add('周报' * 2000)
        context.add('应当超出预算')
        self.assertLessEqual(len(context.text.encode('utf-8')), 1200)
        self.assertNotIn('应当超出预算', context.text)
        context = MemoryContext()
        for number in range(10):
            context.add(str(number))
        self.assertEqual('0\n1\n2\n3', context.text)

    def test_topics_require_real_unique_source_ids(self):
        raw = '[{"text":"周报先写结论","sources":["a"]},{"text":"其他账号","sources":["b"]}]'
        self.assertEqual([{'text': '周报先写结论', 'sources': ['a']}], parse_topics(raw, {'a'}))

    def test_daily_summary_logs_only_safe_response_metadata(self):
        from unittest.mock import patch

        from models.wichat.memory_digest import _generate

        items = {'one': {'id': 'one', 'content': 'private-input-marker'}}
        cases = [
            ('```json\n[{"text":"private-output-marker","sources":["1"]}]',
             'stop', 'markdown_fence', 'stop'),
            ('[{"text":"private-output-marker"', 'length', 'invalid_json', 'length'),
            ('[{"text":"private-output-marker","sources":[1]}]',
             'private-finish-marker', 'no_valid_topics', 'unknown'),
            ('[]', 'stop', 'empty_array', 'stop'),
            ('', 'stop', 'empty_content', 'stop'),
        ]
        for raw, finish_reason, reason, safe_finish in cases:
            with self.subTest(reason=reason), patch('client.llm_client.get_llm_client') as client:
                client.return_value.chat.return_value = {'success': True, 'data': {'choices': [{
                    'message': {'content': raw}, 'finish_reason': finish_reason,
                }]}}
                with self.assertLogs('models.wichat.memory_digest', level='WARNING') as captured:
                    with self.assertRaises(ValueError):
                        _generate(items, [])
                diagnostic = '\n'.join(captured.output)
                for field in ('stage=model_response', f'reason={reason}',
                              f'finish_reason={safe_finish}', f'content_chars={len(raw)}',
                              'input_count=1', 'valid_topics=0'):
                    self.assertIn(field, diagnostic)
                self.assertNotIn('private-', diagnostic)

    def test_daily_summary_saves_fenced_json_with_validated_sources(self):
        from unittest.mock import patch

        from models.wichat.memory import AbaoMemoryService
        from models.wichat.memory_digest import summarize_category
        from test.storage.orm_support import MemoryDatabase

        service = AbaoMemoryService(MemoryDatabase().storage)
        memory = service.save_memory('alice', '周报先写结论', source_type='abao')
        raw = ('```json\n[{"text":"保留内容里的 ```","sources":["1"]},'
               '{"text":"未知来源","sources":["99"]},'
               '{"text":"重复来源","sources":["1"]}]\n```')
        with patch('client.llm_client.get_llm_client') as client, patch(
            'models.wichat.memory_digest.index_saved_memory',
        ) as index:
            client.return_value.chat.return_value = {'success': True, 'data': {'choices': [{
                'message': {'content': raw}, 'finish_reason': 'stop',
            }]}}
            self.assertTrue(summarize_category(service, 'alice', 'work', '2026-11-22'))
            self.assertFalse(summarize_category(service, 'alice', 'work', '2026-11-22'))

        client.return_value.chat.assert_called_once()
        index.assert_called_once()
        summaries, _ = service.answer_memory_snapshot('alice')
        self.assertEqual([('保留内容里的 ```', [memory['id']])],
                         [(item['content'], item['source_ids']) for item in summaries])

    def test_daily_summary_reuses_unchanged_topics_and_invalidates_edited_sources(self):
        import asyncio
        from unittest.mock import patch

        from models.wichat.memory import AbaoMemoryService
        from models.wichat.memory_digest import summarize_category
        from models.wichat.memory_retrieval import _vector_id, recall_for_answer
        from test.storage.orm_support import MemoryDatabase

        service = AbaoMemoryService(MemoryDatabase().storage)
        first = service.save_memory('alice', '周报先写结论', source_type='abao')
        calls = []

        async def operation(method, *args):
            return getattr(service, 'recall' if method == 'recall_keywords' else method)(*args)

        def recall(username, query):
            return asyncio.run(recall_for_answer(operation, username, query))


        def generate(items, previous):
            calls.append(previous)
            return [{'text': '周报要求', 'sources': {key: _vector_id(item) for key, item in items.items()}}]

        with patch('models.wichat.memory_digest.index_saved_memory'), patch(
            'models.wichat.memory_retrieval.semantic_recall', side_effect=lambda _u, _q, items: items,
        ):
            self.assertTrue(summarize_category(service, 'alice', 'work', '2026-11-14', generate))
            self.assertFalse(summarize_category(service, 'alice', 'work', '2026-11-14', generate))
            self.assertFalse(summarize_category(service, 'alice', 'work', '2026-11-15', generate))
            service.save_memory('alice', '周报列出负责人', source_type='chat')
            service.save_memory('alice', '群消息', source_type='wichat')
            self.assertTrue(summarize_category(service, 'alice', 'work', '2026-11-16', generate))
            self.assertEqual(1, len(calls[1]))
            recalled = recall('alice', '周报')
            self.assertEqual(['digest', 'wichat'], [item['source_type'] for item in recalled])
            self.assertEqual(2, len(recalled[0]['source_ids']))
            self.assertEqual([], recall('bob', '周报'))
            service.update_memory('alice', first['id'], '周报结论已更新')
            self.assertNotIn('digest', [item['source_type'] for item in recall('alice', '周报')])

    def test_daily_activity_uses_enabled_sources_without_waiting_for_abao_chat(self):
        from threading import Event
        from unittest.mock import patch

        from models.manager.entities import User, UserActivity
        from models.wichat.memory import AbaoMemoryService
        from models.wichat.memory_digest import capture_daily_activity
        from test.storage.orm_support import MemoryDatabase

        storage = MemoryDatabase().storage
        service = AbaoMemoryService(storage)
        with storage.transaction() as session:
            session.add(User(id=1, username='alice', password_hash='test'))
            session.add(UserActivity(user_id=1, username='alice', event_type='module', module='workflow'))
        modules = [{'module': 'workflow', 'name': '工作流', 'visits': 5}]
        from datetime import date
        day = date.today().isoformat()
        with patch('models.manager.activity.ManagerActivityService.frequent_modules', return_value=modules):
            service.update_preferences('alice', {'sources': {'activity': False}})
            capture_daily_activity(service, day, Event())
            self.assertEqual([], service.list_memories('alice'))
            service.update_preferences('alice', {'sources': {'activity': True}})
            capture_daily_activity(service, day, Event())
            self.assertEqual('activity', service.list_memories('alice')[0]['source_type'])
