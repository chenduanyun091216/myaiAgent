import json
import unittest
from types import SimpleNamespace
from unittest.mock import AsyncMock, patch

import httpx
from fastapi import FastAPI

from models.chat import router
from models.chat.sessions import SessionService
from test.storage.support import isolated_storage
from views import session_view


class SearchAnswerTests(unittest.IsolatedAsyncioTestCase):
    SQL_MODES = ('agent_nl2sql', 'toolkit', 'agent')
    SQL_ANSWER = '全省在册的系统用户共 12 人。'
    RAG_ANSWER = '系统用户数量按已登记账号统计。'
    GENERAL_INTRO = '本次未能从数据库和知识库获取可用答案，以下是通用回答。'
    REFUSAL = '抱歉，现有资料中没有全省系统用户数量的数据，无法回答“全省多少人”这一统计问题。'
    REFERENCE = {'id': 'rule', 'collection': 'docs', 'document': '系统用户统计办法'}

    async def asyncSetUp(self):
        self.enterContext(isolated_storage())
        self.session = SessionService()
        self.enterContext(patch.object(session_view, '_session_service', return_value=self.session))
        self.enterContext(patch.object(session_view, 'get_llm_client', return_value=self))
        self.enterContext(patch.object(router, 'get_chat_config', return_value={
            'sql_enabled': True, 'rag_enabled': True, 'rag_collection': ['docs'],
        }))
        self.enterContext(patch.object(router, 'retrieve_authorized_documents', side_effect=self.retrieve))
        self.enterContext(patch('models.chat.search_stream._visible_reference_keys', return_value={('docs', 'rule')}))
        for engine in ('agent.agent_nl2sql.service.topic_search',
                       'agent.agent_toolkit.service.toolkit_chat_service',
                       'agent.agent_sqlsearch.service.sql_search_agent_service'):
            self.enterContext(patch(f'{engine}.search', side_effect=self.search_sql))
        self.compose = SimpleNamespace(complete=AsyncMock(return_value='{"knowledge":[]}'))
        self.enterContext(patch('agent.agent_toolkit.llm.create_llm', return_value=self.compose))
        app = FastAPI()
        app.include_router(session_view.session_router)
        self.api = await self.enterAsyncContext(httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), base_url='http://test',
        ))
        self.sql_result = {
            'has_data': True, 'markdown': self.SQL_ANSWER, 'answer_source': 'database_direct',
            'timing': {'events': [{'type': 'query'}]},
        }
        self.hits = [self.REFERENCE]
        self.rag_answer = self.RAG_ANSWER
        self.generation_error = False
        self.general_error = False
        self.general_answer = '按通常的地理分类，世界上最大的岛屿是格陵兰岛。'
        self.general_questions = []
        self.question = '统计全省系统用户数量并说明口径'

    def search_sql(self, _payload):
        if isinstance(self.sql_result, Exception):
            raise self.sql_result
        return self.sql_result

    def retrieve(self, _user, _question, _collections, _limit, stats, *_args, **_kwargs):
        stats.update(status='ok', hits=len(self.hits))
        return self.hits

    async def achat(self, **_kwargs):
        messages = _kwargs['messages']
        if '请用通用知识直接回答' in messages[0]['content']:
            self.assertEqual([message['role'] for message in messages], ['system', 'user'])
            self.assertEqual(messages[-1]['content'], self.question)
            self.general_questions.append(self.question)
            if self.general_error:
                return {'success': False, 'error': '模型超时'}
            return {'success': True, 'data': {'choices': [{'message': {'content': self.general_answer}}]}}
        if self.generation_error:
            return {'success': False, 'error': '模型超时'}
        return {'success': True, 'data': {'choices': [{'message': {'content': self.rag_answer}}]}}

    async def astream(self, *_args, **_kwargs):
        yield {'type': 'text', 'content': self.rag_answer[:3]}
        if self.generation_error:
            yield {'type': 'error', 'error': '模型超时'}
        else:
            yield {'type': 'text', 'content': self.rag_answer[3:]}

    async def assert_turn(self, sql_mode, expected, route, *, references=(), session_suffix='',
                          previous_question=None, tool_calls=None, error=None):
        if route == 'search-empty':
            expected = f'{self.GENERAL_INTRO}\n\n{expected}'
        for stream in (False, True):
            with self.subTest(sql_mode=sql_mode, stream=stream):
                session_id = f'{sql_mode}-{stream}{session_suffix}'
                if previous_question:
                    with patch.object(self, 'sql_result', {
                        'has_data': True, 'markdown': '供电服务管理中心 1 人。',
                        'answer_source': 'database_direct', 'timing': {'events': [{'type': 'query'}]},
                    }):
                        initial = await self.api.post('/jxai/apijson/session/chat', json={
                            'session_id': session_id, 'content': previous_question, 'mode': 'search', 'sql_mode': sql_mode,
                        })
                    self.assertEqual(initial.json()['content'], '供电服务管理中心 1 人。')
                response = await self.api.post(f'/jxai/apijson/session/chat{"/stream" if stream else ""}', json={
                    'session_id': session_id, 'content': self.question, 'mode': 'search', 'sql_mode': sql_mode,
                })
                self.assertEqual(response.status_code, 200)
                if stream:
                    events = [block.split('\ndata: ', 1) for block in response.text.strip().split('\n\n')]
                    visible = ''
                    for event, payload in events:
                        if event == 'event: delta':
                            visible += json.loads(payload)['content']
                        elif event == 'event: replace':
                            visible = json.loads(payload)['content']
                    self.assertEqual(visible, expected)
                    self.assertEqual(events[-1][0], 'event: done', response.text)
                    answer = json.loads(events[-1][1])
                else:
                    answer = response.json()
                    self.assertEqual(answer['content'], expected)
                    self.assertEqual(answer['route'], route)
                    self.assertEqual(answer['success'], route != 'search-error')
                    if route != 'search-error':
                        self.assertIsNone(answer['error'])
                    elif error is not None:
                        self.assertEqual(answer['error'], error)
                if tool_calls is not None:
                    stats = answer['sql_stats'] if stream else answer['stats']['sql']
                    self.assertEqual(stats['tool_calls'], tool_calls)
                self.assertEqual(answer['rag_references'], list(references))
                self.assertEqual(self.session.get_history(session_id)[-1]['content'], expected)

    async def test_sql_facts_hide_natural_language_rag_refusal(self):
        self.rag_answer = self.REFUSAL
        self.compose.complete.return_value = json.dumps({'knowledge': [{'source': 1, 'text': self.REFUSAL}]})
        for mode in self.SQL_MODES:
            await self.assert_turn(mode, self.SQL_ANSWER, 'sql')

    def grounded_document(self):
        self.hits = [{**self.REFERENCE, 'document': self.RAG_ANSWER}]
        self.compose.complete.return_value = json.dumps({'coverage': 'complete', 'knowledge': [
            {'source': 1, 'relevant': True, 'quote': self.RAG_ANSWER, 'text': self.RAG_ANSWER}]})
        return ('以下回答依据本轮检索到的相关资料。\n\n### 相关说明\n\n〔资料 1〕'
                + self.RAG_ANSWER + '\n\n**结论** ' + self.RAG_ANSWER)

    async def test_rag_facts_hide_empty_sql_answer(self):
        self.sql_result.update(has_data=False, markdown='未查询到符合条件的记录。')
        for mode in ('agent', 'toolkit'):
            await self.assert_turn(mode, self.RAG_ANSWER, 'rag', references=[self.REFERENCE])
        await self.assert_turn('agent_nl2sql', self.grounded_document(), 'rag', references=self.hits)

    async def test_equipment_followup_rechecks_previous_source_in_chat_and_stream(self):
        self.sql_result.update(has_data=False, markdown='未查询到符合条件的记录。')
        first = 'AX-42 停机了吗？'
        self.question = 'AX-42 停机的原因是什么？'
        status = 'AX-42 已触发联锁停机。'
        reason = 'AX-42 因冷却流量过低触发联锁。'
        document = status + reason

        def response_for(quote, source=1):
            return json.dumps({'coverage': 'complete', 'knowledge': [
                {'source': source, 'relevant': True, 'quote': quote, 'text': quote}]})

        for stream in (False, True):
            path = '/jxai/apijson/session/chat' + ('/stream' if stream else '')
            payload = {'session_id': f'reason-{stream}', 'mode': 'search', 'sql_mode': 'agent_nl2sql',
                       'database_search': False}
            self.hits = [{**self.REFERENCE, 'document': document}]
            self.compose.complete.return_value = response_for(status)
            self.compose.complete.side_effect = None
            response = await self.api.post(path, json={**payload, 'content': first})
            self.assertEqual(response.status_code, 200)
            self.hits = [{'id': 'other', 'collection': 'docs', 'document': '点检设备的通用流程。'},
                         {**self.REFERENCE, 'document': document, 'followup_candidate': True}]
            self.compose.complete.reset_mock()
            self.compose.complete.side_effect = ['{"coverage":"insufficient","knowledge":[]}',
                                                 response_for(reason, source=2)]
            with patch.object(router, 'retrieve_authorized_documents', side_effect=self.retrieve) as fetch:
                response = await self.api.post(path, json={**payload, 'content': self.question})
                self.assertEqual(response.status_code, 200)
                self.assertEqual(fetch.call_args.kwargs['prior_references'][0]['id'], self.REFERENCE['id'])
            self.assertEqual(self.compose.complete.await_count, 2)
            if stream:
                events = [block.split('\ndata: ', 1) for block in response.text.strip().split('\n\n')]
                self.assertEqual(events[-1][0], 'event: done', response.text)
                answer = json.loads(events[-1][1])
                visible = ''.join(json.loads(payload)['content'] for event, payload in events if event == 'event: delta')
            else:
                answer = response.json()
                visible = answer['content']
            self.assertIn(reason, visible)
            self.assertNotIn(self.general_answer, visible)
            self.assertEqual(answer['rag_references'], [{**self.REFERENCE, 'document': reason}])

    async def test_irrelevant_hits_append_a_general_answer(self):
        self.question = '世界上最大的岛屿是哪里？'
        self.sql_result.update(has_data=False, markdown='未查询到符合条件的记录。')
        self.rag_answer = ('现有数据均为知识库条目、聊天消息、搜索统计等内部业务数据，'
                           '没有地理或岛屿面积相关的数据来源，无法回答该问题。')
        for mode in self.SQL_MODES:
            await self.assert_turn(mode, self.general_answer, 'search-empty')
        self.assertEqual(self.general_questions, [self.question] * 6)

    async def test_empty_sql_and_vector_results_append_a_general_answer(self):
        self.question = '世界上最大的岛屿是哪里？'
        self.sql_result.update(has_data=False, markdown='未查询到符合条件的记录。')
        self.hits = []
        for mode in self.SQL_MODES:
            await self.assert_turn(mode, self.general_answer, 'search-empty')
        self.assertEqual(self.general_questions, [self.question] * 6)

    async def test_general_model_failure_returns_a_failure_notice(self):
        self.sql_result.update(has_data=False, markdown='未查询到符合条件的记录。')
        self.hits = []
        self.general_error = True
        notice = '暂时无法生成通用回答，请稍后再试。'
        await self.assert_turn('toolkit', notice, 'search-error', error=notice)

    async def test_nl2sql_verified_empty_answers_according_to_the_question(self):
        from agent.agent_nl2sql.service import SelectedTopicRunner, SingleTableDatabase

        self.hits = []
        reason = '当前数据源无法核实南昌员工的学历。'
        self.general_answer = '可根据员工名册的工作地点和学历字段核实是否有符合条件的员工。'
        cases = (
            ('南昌有学历为博士的员工吗？', 'existence', '按这些条件，没有查到符合的记录。', True),
            ('请列出南昌学历为博士的员工', 'other', '按这些条件，没有查到符合的记录。', True),
            ('是否有符合条件的南昌员工？', 'existence', self.general_answer, False),
        )
        for index, (question, intent, expected, verified) in enumerate(cases):
            with self.subTest(question=question):
                statement = "SELECT id FROM staff WHERE city = '南昌' AND education = '博士'"
                db = AsyncMock(metadata=None)
                db.query.return_value = '[]'
                runner = SelectedTopicRunner(SingleTableDatabase(db, 'staff', '员工名册', '员工名册完整结构'))
                model = AsyncMock()
                item = {'status': 'covered', 'evidence': [1]} if verified else {'status': 'unsupported', 'reason': reason}
                model.complete.side_effect = [json.dumps({'success': True, 'sql': statement}), json.dumps({
                    'items': [{'request': question, **item}],
                    'empty_result_intent': intent,
                })]
                runner._llm_factory = lambda _name: model
                runner._fetch_column_comments = AsyncMock(return_value={})
                with patch('models.manager.async_config.get_app_config', return_value={}), \
                     patch('models.manager.config.load_setting', return_value={}):
                    self.sql_result = await runner.asearch({'question': question, 'require_query': True})
                self.question = question
                self.assertEqual(bool(self.sql_result.get('verified_empty')), verified)
                await self.assert_turn('agent_nl2sql', expected, 'sql' if verified else 'search-empty',
                                       session_suffix=f'-empty-{index}', tool_calls=1)
                self.assertIn('empty_result_intent', model.complete.await_args.args[0][0]['content'])

    async def test_staff_followup_with_two_empty_verification_queries(self):
        from agent.agent_nl2sql.service import SelectedTopicRunner, SingleTableDatabase

        self.question = '供电服务管理中心的是谁？详细信息发一下'
        previous = '按地市统计男性且年龄大于60岁的员工人数。'
        self.general_answer = '目前无法确认这位员工的明细。'
        sql = (
            "SELECT DISTINCT org_name FROM staff WHERE org_name LIKE '%供电服务管理中心%'",
            "SELECT org_name, name FROM staff WHERE org_name LIKE '%供电服务管理中心%'",
        )
        db = AsyncMock(metadata=None)
        model = AsyncMock()
        with patch('models.manager.async_config.get_app_config', return_value={}), \
             patch('models.manager.config.load_setting', return_value={}):
            for suffix, database_result in (
                ('unverified', ''),
                ('failed', 'Error: database connection lost'),
            ):
                with self.subTest(result=suffix):
                    db.reset_mock()
                    db.query.return_value = database_result
                    model.complete.side_effect = [
                        *(json.dumps({'success': True, 'stage': 'verify', 'sql': statement}) for statement in sql),
                        '{"success":false,"reason":"明细还未核实"}',
                    ]
                    runner = SelectedTopicRunner(SingleTableDatabase(db, 'staff', '员工名册', '员工名册完整结构'))
                    runner._MAX_STEPS = 2
                    runner._llm_factory = lambda _name: model
                    runner._fetch_column_comments = AsyncMock(return_value={})
                    self.sql_result = await runner.asearch({'question': self.question, 'require_query': True})
                    self.assertEqual(db.query.await_count, 2)
                    self.assertFalse(self.sql_result.get('verified_empty'))
                    self.hits = []
                    await self.assert_turn('agent_nl2sql', self.general_answer, 'search-empty', tool_calls=2,
                                           session_suffix=f'-staff-{suffix}', previous_question=previous)

    async def test_empty_vector_snippets_keep_the_sql_answer(self):
        self.hits = [{**self.REFERENCE, 'document': ' '}]
        await self.assert_turn('toolkit', self.SQL_ANSWER, 'sql')

    async def test_both_sources_contribute_when_evidence_is_available(self):
        expected = f'{self.SQL_ANSWER}\n\n### 知识说明\n{self.RAG_ANSWER}'
        await self.assert_turn('agent', expected, 'sql+rag', references=[self.REFERENCE])

    async def test_projection_followup_keeps_the_parallel_retrieval_for_its_confirmed_subject(self):
        subject = '已验收的设备有多少'
        self.sql_result['query_scope'] = {'question': subject, 'source': 'fixture', 'filter': "状态='已验收'"}
        self.grounded_document()
        with patch.object(router, 'retrieve_authorized_documents', side_effect=self.retrieve) as fetch:
            for stream in (False, True):
                path = '/jxai/apijson/session/chat' + ('/stream' if stream else '')
                for question in (subject, '列一下给我'):
                    response = await self.api.post(path, json={
                        'session_id': str(stream), 'content': question, 'mode': 'search', 'sql_mode': 'agent_nl2sql'})
                    self.assertEqual(response.status_code, 200)
                self.assertEqual(fetch.call_count, 2)
                self.assertIn(subject, fetch.call_args.args[-1])
                self.assertEqual(self.session.get_history(str(stream))[-1]['rag_references'], self.hits)
                fetch.reset_mock()

    async def test_topic_clarification_is_preserved(self):
        question = '您想统计系统账号还是在岗员工？'
        self.sql_result.update(has_data=False, topic_status='clarify', markdown=question)
        for mode in self.SQL_MODES:
            await self.assert_turn(mode, question, 'sql')

    async def test_nl2sql_unavailable_scope_still_uses_rag(self):
        self.sql_result.update(has_data=False, topic_status='unavailable', markdown='当前主题无法回答这个问题。')
        await self.assert_turn('agent_nl2sql', self.grounded_document(), 'rag', references=self.hits)

    async def test_nl2sql_uses_general_qa_when_catalog_cannot_answer(self):
        self.question = '从通用角度介绍一下 Codex'
        reason = '当前数据源没有 Codex 的定义。'
        self.sql_result.update(has_data=False, topic_status='unavailable', markdown=reason,
                               timing={'events': [{'type': 'llm', 'stage': 'coverage'}]})
        self.rag_answer = router.RAG_NO_ANSWER_TOKEN
        self.general_answer = 'Codex 是面向软件开发的 AI 编程助手。'
        await self.assert_turn('agent_nl2sql', self.general_answer, 'search-empty', tool_calls=0)
        self.hits = []
        await self.assert_turn('agent_nl2sql', self.general_answer, 'search-empty', session_suffix='-no-hits')

    async def test_knowledge_wording_still_queries_sql_and_keeps_the_supporting_sentence(self):
        self.question = '订单的交付日期是什么？'
        fact = '该订单的交付日期为十月三日。'
        rule = '交付日期按签收日登记。'
        self.sql_result.update(markdown=fact, validation={'partial_answer': False})
        self.hits = [{'collection': 'docs', 'id': 'rule', 'document': rule + '无关附录。'}]
        self.compose.complete.return_value = json.dumps({'knowledge': [
            {'source': 1, 'relevant': True, 'quote': rule, 'text': rule}]})
        expected = fact + '\n\n### 相关说明\n\n〔资料 1〕' + rule + '\n\n**结论** ' + fact
        await self.assert_turn('agent_nl2sql', expected, 'sql+rag',
                               references=[{'collection':'docs','id':'rule','document':rule}])

    async def test_path_clarification_precedes_knowledge_when_a_metric_depends_on_the_choice(self):
        self.question = '登记口径是什么？'
        ask = '请确认使用哪条关联路径？'
        self.sql_result.update(has_data=False, topic_status='clarify', markdown=ask,
                               query_scope={'path_endpoints': ['a', 'b'], 'path_version': 'fixture'})
        self.grounded_document()
        await self.assert_turn('agent_nl2sql', ask, 'sql')

    async def test_document_definition_can_answer_despite_ambiguous_sql_source(self):
        self.question = '登记口径是什么？'
        self.sql_result.update(topic_status='clarify', has_data=False, markdown='您要查哪类对象？')
        await self.assert_turn('agent_nl2sql', self.grounded_document(), 'rag', references=self.hits)

    async def test_complete_nl2sql_count_checks_related_knowledge(self):
        self.question = '全省有多少系统用户？'
        self.sql_result['validation'] = {'partial_answer': False}
        await self.assert_turn('agent_nl2sql', self.SQL_ANSWER, 'sql')
        self.assertEqual(self.compose.complete.await_count, 2)

    async def test_complete_nl2sql_ranking_checks_related_knowledge(self):
        self.question = '哪个园区的设备数量最多？'
        answer = '南区设备最多，共 12 台。'
        self.sql_result.update(markdown=answer, validation={'partial_answer': False})
        await self.assert_turn('agent_nl2sql', answer, 'sql')
        self.assertEqual(self.compose.complete.await_count, 2)

    async def test_complete_nl2sql_query_keeps_requested_rule_explanation(self):
        self.question = '全省有多少系统用户？请说明统计口径依据。'
        self.sql_result['validation'] = {'partial_answer': False}
        await self.assert_turn('agent_nl2sql', self.SQL_ANSWER, 'sql')
        self.assertEqual(self.compose.complete.await_count, 2)

    async def test_nl2sql_query_failure_still_uses_rag(self):
        self.sql_result = RuntimeError('模拟查询失败')
        await self.assert_turn('agent_nl2sql', '数据库查询未完成，本轮仅取得资料依据。\n\n' + self.grounded_document(),
                               'rag', references=self.hits)

    async def test_rag_selection_keeps_verified_zero_as_a_fallback(self):
        self.question = '帮我看看'
        self.sql_result['markdown'] = '符合条件的系统用户为 0 人。'
        self.rag_answer = self.REFUSAL
        choose = self.enterContext(patch.object(session_view, '_choose_search_evidence', return_value='rag'))
        await self.assert_turn('toolkit', self.sql_result['markdown'], 'sql')
        self.assertEqual(choose.await_count, 2)

    async def test_sql_facts_survive_rag_generation_failure(self):
        self.generation_error = True
        await self.assert_turn('agent', self.SQL_ANSWER, 'sql')

    async def test_sql_failure_with_unanswerable_rag_uses_general_answer(self):
        self.sql_result = RuntimeError('模拟查询失败')
        self.rag_answer = router.RAG_NO_ANSWER_TOKEN
        for mode in self.SQL_MODES:
            await self.assert_turn(mode, self.general_answer, 'search-empty')

    async def test_both_retrieval_branches_fail_and_use_general_answer(self):
        self.sql_result = RuntimeError('模拟查询失败')
        with patch.object(router, 'retrieve_authorized_documents', side_effect=TimeoutError):
            await self.assert_turn('agent_nl2sql', self.general_answer, 'search-empty')

    async def test_rag_generation_failure_without_sql_uses_general_answer(self):
        self.sql_result.update(has_data=False)
        self.generation_error = True
        self.compose.complete.side_effect = TimeoutError
        for mode in self.SQL_MODES:
            await self.assert_turn(mode, self.general_answer, 'search-empty')

    async def test_nl2sql_withdrawn_knowledge_uses_general_answer(self):
        self.sql_result.update(has_data=False)
        self.grounded_document()
        with patch('models.chat.search_stream._visible_reference_keys', return_value=set()):
            await self.assert_turn('agent_nl2sql', self.general_answer, 'search-empty')
