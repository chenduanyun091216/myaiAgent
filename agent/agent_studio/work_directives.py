"""Explicit workspace references and per-turn operation preferences."""
import json
import re

from agent.agent_studio.workspace import validate_project_path

WORK_COMMANDS = {
    'list_files': '列出项目文件', 'list_directory': '查看文件夹',
    'search_files': '搜索项目文件', 'read_file': '读取项目文件',
    'write_file': '写入项目文件', 'replace_text': '精确修改文本',
    'generate_document': '生成文档', 'generate_spreadsheet': '生成表格',
    'create_directory': '创建文件夹', 'delete_directory': '删除文件夹',
    'move_directory': '移动文件夹', 'rename_directory': '重命名文件夹',
    'delete_file': '删除文件', 'move_file': '移动文件', 'rename_file': '重命名文件',
    'copy_file': '复制文件', 'move_files': '批量移动文件',
}
_REFERENCE = re.compile(r'(?<![A-Za-z0-9_@"/])@("(?:\\.|[^"\\])*"|[^\s]+)')
_COMMAND = re.compile(r'(?<!\S)/([a-z_]+)(?=\s|$)')


def work_directives(message, files):
    references = []
    directories = set(getattr(files, 'directories', ()))
    for path in files:
        parts = path.split('/')
        directories.update('/'.join(parts[:i]) for i in range(1, len(parts)))
    for match in _REFERENCE.finditer(str(message or '')):
        token = match.group(1)
        path = json.loads(token) if token.startswith('"') else token
        directory = path.endswith('/')
        path = validate_project_path(path[:-1] if directory else path)
        if directory and path not in directories or not directory and path not in files:
            raise ValueError('引用的文件或目录不存在，请重新选择 @ 引用')
        reference = {'path': path, 'kind': 'directory' if directory else 'file'}
        if reference not in references:
            references.append(reference)
    if len(references) > 20:
        raise ValueError('每轮最多引用 20 个文件或目录')
    # Quoted paths are data: a slash inside a path must not become a command.
    remainder = _REFERENCE.sub('', str(message or ''))
    commands = list(dict.fromkeys(match.group(1) for match in _COMMAND.finditer(remainder)
                                  if match.group(1) in WORK_COMMANDS))
    paths = [path for path in sorted(files) if any(
        path == item['path'] if item['kind'] == 'file' else path.startswith(item['path'] + '/')
        for item in references)]
    return {'references': references, 'commands': commands, 'paths': paths}
