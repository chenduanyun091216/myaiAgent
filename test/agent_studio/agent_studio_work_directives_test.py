from unittest.mock import patch

from agent.agent_studio.work_directives import work_directives
from agent.agent_studio.work_runtime import _chat_workspace_context, run_work_agent, WorkAgentRuntimeError
from agent.agent_studio.workspace import WorkspaceFiles


def test_references_are_exact_safe_paths_and_directory_expansion_has_boundaries():
    files = WorkspaceFiles({'src/a b.md': {'content': b'a'}, 'src2/other.md': {'content': b'b'}}, ['empty'])
    result = work_directives('@"src/" @"empty/" /read_file', files)
    assert result['paths'] == ['src/a b.md']
    assert result['commands'] == ['read_file']
    assert work_directives('email@example.com /jxai/api', files)['references'] == []
    for value in ['@"../outside"', '@"missing.md"', '@"src2/../src/"']:
        try:
            work_directives(value, files)
        except ValueError:
            pass
        else:
            raise AssertionError('invalid reference accepted')


def test_explicit_references_override_context_ranking_but_obey_limits():
    files = WorkspaceFiles({f'dir/{i}.md': {'content': str(i).encode()} for i in range(15)})
    context = _chat_workspace_context(files, '@"dir/" /read_file')
    assert len(context['provided_files']) == 12
    assert len(context['omitted_reference_files']) == 3
    context = _chat_workspace_context(files, '移动 @"dir/14.md"')
    assert context['provided_files'][0]['path'] == 'dir/14.md'


def test_invalid_reference_fails_before_any_model_request():
    with patch('agent.agent_studio.work_runtime.get_llm_client') as client:
        try:
            run_work_agent({'runtime_engine': 'chat'}, [{'role': 'user', 'content': '@"missing"'}], {})
        except WorkAgentRuntimeError:
            pass
        else:
            raise AssertionError('missing reference accepted')
        client.assert_not_called()


def test_selected_commands_are_passed_as_context_in_pure_chat():
    class Client:
        def chat(self, messages, **kwargs):
            assert 'tools' not in kwargs
            assert "tool_calls" not in messages[0]["content"]
            assert "纯 Chat 不调用函数或工具" in messages[0]["content"]
            assert '"requested_commands":["write_file"]' in messages[1]['content']
            return {'success': True, 'data': {'choices': [{'message': {'content': '{"answer":"done","changes":[{"path":"new.md","content":"ok"}]}'}}]}}
    with patch('agent.agent_studio.work_runtime.get_llm_client', return_value=Client()), patch('models.manager.config.get_app_config', return_value={}):
        files = {}
        run_work_agent({'runtime_engine': 'chat'}, [{'role': 'user', 'content': '/write_file 新建笔记'}], files)
        assert files['new.md']['content'] == b'ok'
