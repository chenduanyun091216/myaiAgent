from agent.agent_studio.work_runtime import _apply_chat_changes, _parse_chat_file_result


def test_chat_cannot_edit_unread_files_directly_or_after_move():
    batches = [
        [{'action': 'replace_text', 'path': 'a.md', 'old_text': 'secret', 'new_text': 'changed'}],
        [{'action': 'move_file', 'path': 'a.md', 'destination': 'b.md'},
         {'action': 'write_file', 'path': 'b.md', 'content': 'changed'}],
    ]
    for changes in batches:
        files = {'a.md': {'content': b'secret'}}
        try:
            _apply_chat_changes(changes, files, set())
        except ValueError:
            pass
        else:
            raise AssertionError('unread content must not be edited')
        assert files == {'a.md': {'content': b'secret'}}


def test_chat_preserves_read_permission_after_move_and_commits_no_private_metadata():
    files = {'a.md': {'content': b'original'}}
    _apply_chat_changes([
        {'action': 'move_file', 'path': 'a.md', 'destination': 'b.md'},
        {'action': 'write_file', 'path': 'b.md', 'content': 'updated'},
    ], files, {'a.md'})
    assert files['b.md']['content'] == b'updated'
    assert not any(key.startswith('_chat_') for state in files.values() for key in state)


def test_chat_rejects_extra_structural_output_instead_of_executing_first_object():
    for raw in ['{"answer":"done","changes":[]}}',
                '{"answer":"done","changes":[]} [{"action":"delete_file","path":"a.md"}]']:
        try:
            _parse_chat_file_result(raw)
        except ValueError:
            pass
        else:
            raise AssertionError('ambiguous trailing structures must be rejected')
