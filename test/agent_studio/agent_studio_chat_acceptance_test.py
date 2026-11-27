import json
from unittest.mock import patch

from agent.agent_studio.work_runtime import WorkAgentRuntimeError, run_work_agent


class ScriptedClient:
    def __init__(self, responses):
        self.responses = iter(responses)
        self.calls = []

    def chat(self, messages, **kwargs):
        self.calls.append(messages)
        value = next(self.responses)
        return {'success': True, 'data': {'choices': [{'message': {'content': json.dumps(value)}}],
                'usage': {'prompt_tokens': 10, 'completion_tokens': 5, 'total_tokens': 15}}}


def run(client, question):
    files = {}
    with patch('agent.agent_studio.work_runtime.get_llm_client', return_value=client), patch(
        'models.manager.config.get_app_config', return_value={}
    ):
        result = run_work_agent({'runtime_engine': 'chat'}, [{'role': 'user', 'content': question}], files)
    return result, files


def test_semantic_acceptance_retries_unfinished_tasks_without_keyword_matching():
    client = ScriptedClient([
        {'answer': '马上安排。', 'changes': []},
        {'verdict': 'incomplete'},
        {'answer': '已保存', 'changes': [{'path': 'index.html', 'content': '<canvas></canvas>'}]},
    ])
    result, files = run(client, '整一个能在浏览器里玩的贪吃蛇')
    assert files['index.html']['content'] == b'<canvas></canvas>'
    assert result['metrics']['review_count'] == 1
    assert result['metrics']['token_usage']['total_tokens'] == 45
    assert len(client.calls) == 3


def test_semantic_acceptance_allows_explanations_even_with_editing_keywords():
    client = ScriptedClient([
        {'answer': '可以用 Canvas 实现。', 'changes': []},
        {'verdict': 'answer_complete'},
    ])
    result, files = run(client, '只解释如何创建和修改网页游戏，不要改动文件')
    assert not files and result['metrics']['retry_count'] == 0
    assert len(client.calls) == 2


def test_semantic_acceptance_allows_real_clarification_and_rejects_broken_reviews():
    client = ScriptedClient([
        {'answer': '你要调整哪一处？', 'changes': []}, {'verdict': 'needs_input'},
    ])
    result, files = run(client, '帮我调一下')
    assert result['answer'] == '你要调整哪一处？' and not files
    client = ScriptedClient([
        {'answer': '将创建', 'changes': []}, {'verdict': 'unknown'},
    ])
    try:
        run(client, '弄个能玩的东西')
    except WorkAgentRuntimeError:
        pass
    else:
        raise AssertionError('验收结果无效时不能默认成功')


def test_semantic_acceptance_fails_closed_on_ambiguous_or_blocked_verdicts():
    for verdict in [{'verdict': 'blocked'}, {'verdict': True}, {'verdict': 'answer_complete', 'changes': []}]:
        client = ScriptedClient([{'answer': '将处理', 'changes': []}, verdict])
        try:
            run(client, '把这个落地')
        except WorkAgentRuntimeError:
            pass
        else:
            raise AssertionError('阻塞和无效验收不得保存为任务成功')


def test_work_with_real_changes_does_not_add_a_review_request():
    client = ScriptedClient([{'answer': '已保存', 'changes': [{'path': 'a.md', 'content': '内容'}]}])
    result, files = run(client, '把内容放进项目')
    assert len(client.calls) == 1
    assert result['metrics']['review_count'] == 0
    assert result['steps'] == 1 and files['a.md']['content'] == '内容'.encode()


def test_review_only_requests_file_bodies_when_evidence_is_needed_and_counts_both_calls():
    client = ScriptedClient([
        {'answer': '目标已满足，无需修改', 'changes': []},
        {'verdict': 'needs_evidence'},
        {'verdict': 'answer_complete'},
    ])
    files = {'note.md': {'content': b'BODY_EVIDENCE'}}
    with patch('agent.agent_studio.work_runtime.get_llm_client', return_value=client), patch(
        'models.manager.config.get_app_config', return_value={}
    ):
        result = run_work_agent({'runtime_engine': 'chat'}, [{'role': 'user', 'content': '检查 note.md 是否满足要求'}], files)
    assert 'BODY_EVIDENCE' not in str(client.calls[1])
    assert 'BODY_EVIDENCE' in str(client.calls[2])
    assert result['metrics']['review_count'] == 2
    assert result['metrics']['token_usage']['total_tokens'] == 45
