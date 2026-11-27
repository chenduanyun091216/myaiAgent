import re


class JsonFormatValidator:

    @staticmethod
    def clean_json_syntax(text: str) -> str:
        """Clean comments/commas and escape literal controls without changing values.

        Unlike heuristic quote repair, this is suitable for file-operation payloads.
        Missing quotes/brackets and invalid escapes remain errors.
        """
        result = []
        in_string = False
        escaped = False
        i = 0
        while i < len(text):
            ch = text[i]
            if in_string:
                if not escaped and ord(ch) < 32:
                    result.append(f'\\u{ord(ch):04x}')
                    i += 1
                    continue
                result.append(ch)
                if escaped:
                    escaped = False
                elif ch == '\\':
                    escaped = True
                elif ch == '"':
                    in_string = False
                i += 1
                continue
            if ch == '"':
                in_string = True
            elif text.startswith('//', i):
                end = text.find('\n', i + 2)
                i = len(text) if end < 0 else end
                result.append(' ')
                continue
            elif text.startswith('/*', i):
                end = text.find('*/', i + 2)
                if end < 0:
                    raise ValueError("JSON 注释未闭合")
                result.extend('\n' if char == '\n' else ' ' for char in text[i:end + 2])
                i = end + 2
                continue
            result.append(ch)
            i += 1
        # Match strings first so commas inside file content remain untouched.
        cleaned = ''.join(result).lstrip('\ufeff\u200b\u200c\u200d\u200e\u200f')
        return re.sub(r'"(?:\\.|[^"\\])*"|,(\s*[}\]])',
                      lambda match: match.group(1) if match.group(1) is not None else match.group(0), cleaned)

    # ---------- 内部工具 ----------
    @staticmethod
    def _clean_markdown(text: str) -> str:
        """移除 LLM 常见的 markdown 代码块包裹"""
        text = re.sub(r'```json\s*|```\s*', '', text)
        return text.strip()

    @staticmethod
    def _remove_bom(text: str) -> str:
        """移除 UTF-8 BOM 和其他零宽字符"""
        return text.lstrip('\ufeff\u200b\u200c\u200d\u200e\u200f')

    @staticmethod
    def _remove_trailing_commas(json_str: str) -> str:
        """移除对象/数组末尾多余的逗号，例如 {"a": 1,} → {"a": 1}"""
        return re.sub(r',(\s*[}\]])', r'\1', json_str)

    @staticmethod
    def _remove_json_comments(json_str: str) -> str:
        """移除 JSON 中的单行 // 和多行 /* */ 注释"""
        result = re.sub(r'/\*.*?\*/', '', json_str, flags=re.DOTALL)
        result = re.sub(r'//[^\n]*', '', result)
        return result

    @staticmethod
    def _escape_quotes_in_strings(text: str) -> str:
        """
        修复 JSON 字符串值中未转义的双引号。
        例如 LLM 可能在 content 中输出：对共建"一带一路"国家
        这会导致 JSON 解析失败，需要将其转义为：对共建\"一带一路\"国家

        判断逻辑：
        - 在字符串内遇到 " → 看下一个有效字符
        - 如果是 : , ] } → 字符串正常结束
        - 否则 → 这是字面双引号，加反斜杠转义
        """
        result = []
        in_string = False
        escape = False
        i = 0
        while i < len(text):
            ch = text[i]

            if escape:
                result.append(ch)
                escape = False
                i += 1
                continue

            if ch == '\\' and in_string:
                result.append(ch)
                escape = True
                i += 1
                continue

            if ch == '"':
                if in_string:
                    # 在字符串内部遇到 "，判断是否是结束引号
                    # 看下一个非空白字符，如果是 : , ] } 则作为结束引号
                    j = i + 1
                    while j < len(text) and text[j] in ' \t\n\r':
                        j += 1
                    if j < len(text) and text[j] in ':,.}]':
                        in_string = False
                        result.append(ch)
                    else:
                        # 字面引号，需要转义
                        result.append('\\')
                        result.append(ch)
                else:
                    in_string = True
                    result.append(ch)
                i += 1
                continue

            result.append(ch)
            i += 1

        return ''.join(result)

    # ---------- 核心提取 ----------
    @staticmethod
    def extract_first_json(text: str) -> str | None:
        """
        从 LLM 返回的任意文本中提取第一个完整 JSON（支持对象和数组）。
        核心改进：字符串感知的括号栈，能正确处理字符串内包含的 {}[]。
        """
        text = JsonFormatValidator._remove_bom(text)
        text = JsonFormatValidator._clean_markdown(text)

        brace_pos = text.find('{')
        bracket_pos = text.find('[')

        if brace_pos == -1 and bracket_pos == -1:
            return None

        if brace_pos >= 0 and (bracket_pos < 0 or brace_pos < bracket_pos):
            start = brace_pos
            open_char, close_char = '{', '}'
        else:
            start = bracket_pos
            open_char, close_char = '[', ']'

        stack = []
        in_string = False
        escape = False

        for i in range(start, len(text)):
            ch = text[i]

            if in_string:
                if escape:
                    escape = False
                elif ch == '\\':
                    escape = True
                elif ch == '"':
                    in_string = False
                continue

            if ch == '"':
                in_string = True
            elif ch == '{' or ch == '[':
                stack.append(ch)
            elif ch == '}' or ch == ']':
                if not stack:
                    return None
                last_open = stack.pop()
                if (last_open == '{' and ch != '}') or (last_open == '[' and ch != ']'):
                    return None
                if not stack:
                    return text[start:i + 1]

        return None

    # ---------- JSON 自动修复 ----------
    @staticmethod
    def _try_fix_json(json_str: str) -> str:
        """尝试修复 LLM 常见的 JSON 格式问题"""
        # 1. 去除尾部多余逗号
        fixed = JsonFormatValidator._remove_trailing_commas(json_str)
        # 2. 去除注释
        fixed = JsonFormatValidator._remove_json_comments(fixed)
        # 3. 修复字符串值中未转义的双引号
        fixed = JsonFormatValidator._escape_quotes_in_strings(fixed)
        # 4. 尝试将中文引号替换为英文引号（某些 LLM 会混用）
        fixed = fixed.replace('\u201c', '"').replace('\u201d', '"')
        fixed = fixed.replace('\u2018', "'").replace('\u2019', "'")
        return fixed

    # ---------- 公共方法 ----------
    @staticmethod
    def sanitize_json_string(s: str) -> str:
        """
        从文本中提取 JSON 并进行基础修复。
        返回清洗后的 JSON 字符串，如果无法提取则返回原始字符串让后续流程报错。
        """
        extracted = JsonFormatValidator.extract_first_json(s)
        if extracted is None:
            return s
        fixed = JsonFormatValidator._try_fix_json(extracted)
        return fixed
