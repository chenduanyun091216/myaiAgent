"""Bounded-format extraction for work Chat; never interpret file content as HTML."""

import html
import json
import re

from models.llm.json_format import JsonFormatValidator

_ENCODED_START = re.compile(r'\{\s*&(quot|#0*34|#x0*22);|&(?:#0*123|#x0*7b|lbrace);', re.IGNORECASE)


def _unique_object(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError("JSON 包含重复字段，不能确定变更含义")
        result[key] = value
    return result


def _loads(text):
    def reject_constant(_value):
        raise ValueError("JSON 不允许 NaN 或 Infinity 非有限数值")

    return json.loads(text, object_pairs_hook=_unique_object, parse_constant=reject_constant)


def _candidate(text, start, allow_breaks):
    stack, parts = [], []
    in_string = escaped = False
    index = start
    while index < len(text):
        char = text[index]
        if in_string:
            parts.append(char)
            if escaped:
                escaped = False
            elif char == '\\':
                escaped = True
            elif char == '"':
                in_string = False
            index += 1
            continue
        # Comments and HTML line separators are syntax only outside strings.
        if text.startswith('//', index):
            end = text.find('\n', index + 2)
            if end < 0:
                raise ValueError("JSON 对象未闭合")
            parts.append(text[index:end])
            index = end
            continue
        if text.startswith('/*', index):
            end = text.find('*/', index + 2)
            if end < 0:
                raise ValueError("JSON 注释未闭合")
            parts.append(text[index:end + 2])
            index = end + 2
            continue
        if allow_breaks and char == '<':
            match = re.match(r'<br\s*/?>', text[index:], re.IGNORECASE)
            if match:
                parts.append('\n')
                index += match.end()
                continue
        parts.append(char)
        if char == '"':
            in_string = True
        elif char in '{[':
            stack.append(char)
        elif char in '}]':
            if not stack or (stack.pop(), char) not in {('{', '}'), ('[', ']')}:
                raise ValueError("JSON 括号不匹配")
            if not stack:
                return ''.join(parts), index + 1
        index += 1
    raise ValueError("JSON 对象或字符串未闭合，可能输出被截断")


def json_candidates(raw, diagnostics=None, *, _html_container=False):
    text = str(raw or '').strip().lstrip('\ufeff\u200b\u200c\u200d\u200e\u200f')
    diagnostics = diagnostics if diagnostics is not None else {}
    diagnostics.setdefault('syntax_normalized', False)
    try:
        value = _loads(text)
        return [value] if isinstance(value, dict) else []
    except json.JSONDecodeError:
        pass

    candidates = []
    index = 0
    containers = []
    while index < len(text):
        if text.startswith('<!--', index):
            end = text.find('-->', index + 4)
            if end < 0:
                raise ValueError("HTML 注释未闭合")
            index = end + 3
            continue
        if text[index] == '<':
            tag = re.match(r'''</?([a-zA-Z][\w:-]*)(?:[^"'<>]|"[^"]*"|'[^']*')*>''', text[index:])
            if tag:
                name = tag.group(1).lower()
                closing = tag.group(0).startswith('</')
                if name in {'style', 'script'} and not closing:
                    end = re.search(r'</' + name + r'\s*>', text[index + tag.end():], re.IGNORECASE)
                    if not end:
                        raise ValueError("HTML 样式或脚本块未闭合")
                    index += tag.end() + end.end()
                    continue
                if name in {'pre', 'code'}:
                    if closing:
                        if not containers or containers[-1] != name:
                            raise ValueError("HTML 代码容器不匹配")
                        containers.pop()
                    elif not tag.group(0).endswith('/>'):
                        containers.append(name)
                index += tag.end()
                continue
        # Decode one layer only in an explicit code container, and only if the
        # JSON syntax itself is entity encoded. Raw JSON values are untouched.
        encoded = _ENCODED_START.match(text, index) if containers else None
        if containers and encoded:
            end = re.search(r'</' + containers[-1] + r'\s*>', text[index:], re.IGNORECASE)
            if not end:
                raise ValueError("HTML 代码容器未闭合")
            region = text[index:index + end.start()]
            candidates.extend(json_candidates(html.unescape(region), diagnostics, _html_container=True))
            diagnostics['html_entities_decoded'] = True
            index += end.start()
            continue
        if text[index] in '{[':
            start = index
            candidate, index = _candidate(text, index, bool(containers) or _html_container)
            if candidate != text[start:index]:
                diagnostics['syntax_normalized'] = True
            try:
                value = _loads(candidate)
            except json.JSONDecodeError:
                cleaned = JsonFormatValidator.clean_json_syntax(candidate)
                try:
                    value = _loads(cleaned)
                except json.JSONDecodeError as exc:
                    raise ValueError(f"JSON 语法错误：{exc.msg}，行 {exc.lineno} 列 {exc.colno}") from None
                diagnostics['syntax_normalized'] = True
            if isinstance(value, dict):
                candidates.append(value)
            else:
                raise ValueError("顶层 JSON 候选必须是对象，不能混入数组或其他值")
            continue
        if text[index] in '}]':
            raise ValueError("JSON 存在多余的闭合括号")
        index += 1
    if containers:
        raise ValueError("HTML 代码容器未闭合")
    return candidates
