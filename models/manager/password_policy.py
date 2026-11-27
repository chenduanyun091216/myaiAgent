"""Password checks shared by registration, account creation, and changes."""

import re
import string


_COMMON = {
    'password', 'password1', 'password123', 'admin', 'admin123',
    'welcome', 'welcome1', 'qwerty', 'qwerty123', 'letmein',
    '123456', '12345678', '123456789', 'abc123', 'iloveyou',
    'changeme', 'test123', 'administrator',
}


def validate_password(password, username):
    if len(password) < 8:
        return '密码至少需要 8 个字符'
    if len(password) > 64:
        return '密码不能超过 64 个字符'
    if not re.fullmatch(r'[\x21-\x7e]+', password):
        return '密码只能使用英文、数字和 ASCII 符号'
    if not re.search(r'[A-Za-z]', password):
        return '密码必须包含英文'
    if not re.search(r'[0-9]', password):
        return '密码必须包含数字'
    if not any(character in string.punctuation for character in password):
        return '密码必须包含符号'
    folded = password.lower()
    compact = re.sub(r'[^a-z0-9]', '', folded)
    if compact in _COMMON or any(compact.startswith(word) and compact[len(word):].isdigit() for word in _COMMON):
        return '密码过于常见，请更换密码'
    if username and len(username) >= 3 and username.lower() in folded:
        return '密码不能包含用户名'
    if any(name in folded for name in ('myai',)):
        return '密码不能包含系统名称或系统管理员账号'
    if re.search(r'(.)\1{3,}', folded):
        return '密码不能包含连续重复字符'
    for index in range(len(compact) - 3):
        window = compact[index:index + 4]
        if window.isalpha() or window.isdigit():
            codes = [ord(character) for character in window]
            if all(codes[i + 1] - codes[i] == 1 for i in range(3)) or all(codes[i + 1] - codes[i] == -1 for i in range(3)):
                return '密码不能包含连续的字母或数字'
    return None
