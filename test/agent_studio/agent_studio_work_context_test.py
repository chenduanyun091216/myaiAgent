from unittest.mock import patch

from agent.agent_studio.work_context import fit_context, estimate_messages, review_context, budget_settings


def test_budget_keeps_current_request_and_user_constraints_without_mutating_workspace():
    history = [{'role': 'user', 'content': '禁止删除原有文件'}]
    history += [{'role': 'assistant', 'content': 'old code\n' + 'x' * 4000}] * 5
    history += [{'role': 'user', 'content': '请继续，只修改标题'}]
    context = {'provided_files': [{'path': 'a.md', 'content': 'a' * 2000}], 'omitted_file_count': 0}
    messages, fitted, stats = fit_context('system', context, history, limit=1800)
    assert estimate_messages(messages) <= 1800
    assert messages[-1]['content'] == history[-1]['content']
    assert '禁止删除原有文件' in str(messages)
    assert stats['history_compacted']
    assert not fitted['provided_files']
    assert context['provided_files'][0]['content'] == 'a' * 2000


def test_file_bodies_are_never_partially_sent_and_permissions_match_the_prompt():
    context = {'provided_files': [{'path': 'a.md', 'content': '正文' * 400}],
               'requested_references': [{'path': 'a.md', 'kind': 'file'}]}
    messages, fitted, _ = fit_context('system', context, [{'role': 'user', 'content': '修改标题'}], limit=1200)
    assert fitted['provided_files'] == []
    assert fitted['omitted_reference_count'] == 1
    assert '正文' * 20 not in str(messages)


def test_budget_fails_instead_of_truncating_user_requirements_or_system_rules():
    try:
        fit_context('rule' * 400, {}, [{'role': 'user', 'content': 'must keep'}], limit=1000)
    except ValueError as exc:
        assert '预算' in str(exc)
    else:
        raise AssertionError('must not truncate mandatory input')


def test_review_does_not_resend_file_bodies_and_reserves_output():
    context = {'provided_files': [{'path': 'a.md', 'content': 'PRIVATE_BODY'}], 'available_paths': ['a.md']}
    assert 'PRIVATE_BODY' not in str(review_context(context))
    assert context['provided_files']
    with patch.dict('os.environ', {'AGENT_STUDIO_CHAT_CONTEXT_WINDOW': '8192', 'AGENT_STUDIO_CHAT_INPUT_BUDGET': '20000', 'AGENT_STUDIO_CHAT_OUTPUT_TOKENS': '2048'}):
        assert budget_settings() == (5120, 2048)


def test_raised_default_input_budget_respects_context_window_reservations():
    with patch.dict('os.environ', {
        'AGENT_STUDIO_CHAT_CONTEXT_WINDOW': '32768',
    }, clear=True):
        assert budget_settings() == (23552, 8192)

    with patch.dict('os.environ', {
        'AGENT_STUDIO_CHAT_CONTEXT_WINDOW': '40960',
    }, clear=True):
        assert budget_settings() == (30000, 8192)


def test_retry_is_rebudgeted_without_resending_large_invalid_output():
    import json
    from agent.agent_studio.work_runtime import run_work_agent
    calls = []

    class Client:
        def chat(self, messages, **kwargs):
            calls.append(messages)
            assert estimate_messages(messages) <= 8000
            assert kwargs['max_tokens'] == 2048
            value = {'answer': 'done', 'changes': 'BIG_INVALID_' * 2000} if len(calls) == 1 else {
                'answer': 'done', 'changes': [{'path': 'new.md', 'content': 'ok'}]}
            return {'success': True, 'data': {'choices': [{'message': {'content': json.dumps(value)}}]}}

    with patch.dict('os.environ', {'AGENT_STUDIO_CHAT_CONTEXT_WINDOW': '16384', 'AGENT_STUDIO_CHAT_INPUT_BUDGET': '8000', 'AGENT_STUDIO_CHAT_OUTPUT_TOKENS': '2048'}), patch(
        'agent.agent_studio.work_runtime.get_llm_client', return_value=Client()
    ), patch('models.manager.config.get_app_config', return_value={}):
        files = {}
        run_work_agent({'runtime_engine': 'chat'}, [{'role': 'user', 'content': '创建一份笔记'}], files)
    assert len(calls) == 2
    assert 'BIG_INVALID_' not in str(calls[1])
    assert files['new.md']['content'] == b'ok'
