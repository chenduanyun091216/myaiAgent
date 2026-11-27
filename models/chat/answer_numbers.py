"""Normalize numeric wording when checking source quotations."""

import re


def chinese_number(text):
    digits = dict(zip('零〇一二两三四五六七八九', (0, 0, 1, 2, 2, 3, 4, 5, 6, 7, 8, 9)))
    if '点' in text:
        integer, fraction = text.split('点', 1)
        scale = 1
        if fraction.endswith(('万', '亿')):
            scale = 10000 if fraction[-1] == '万' else 100000000
            fraction = fraction[:-1]
        return (chinese_number(integer) + float('0.' + ''.join(str(digits[c]) for c in fraction))) * scale
    if all(c in digits for c in text):
        return int(''.join(str(digits[c]) for c in text))
    total = section = number = 0
    for char in text:
        if char in digits:
            number = digits[char]
        elif char in '十百千':
            section += (number or 1) * {'十': 10, '百': 100, '千': 1000}[char]
            number = 0
        elif char in '万亿':
            section += number
            number = 0
            if char == '万':
                total += section * 10000
            else:
                total = (total + section) * 100000000
            section = 0
    return total + section + number


def normalize_answer_numbers(text):
    numerals = r'[零〇一二两三四五六七八九十百千万亿点]+'
    text = re.sub(r'百分之(' + numerals + ')', lambda m: f'{chinese_number(m[1]):g}%', text)
    # 只转换带数量单位的中文数字，避免改写姓名、类别和自然语言。
    return re.sub(r'(?<![\d.])((?![万亿点])' + numerals + r')(?=\s*(?:人|名|条|项|个|岁|元|次|件|户|天|年|月|日))',
                  lambda m: f'{chinese_number(m[1]):g}', text)
