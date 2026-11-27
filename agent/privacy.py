"""隐私保护脱敏（privacy_enabled=True 时生效）。

规则统一：保留头尾、中间用 * 打码（身份证/手机/座机保持原有精确格式不变）。
覆盖类型：手机号、座机、身份证、地址门牌号、邮箱、银行卡号、车牌号、护照号。

匹配顺序从"特征明确"到"特征宽泛"：先处理身份证/手机/座机等强特征类型，
后处理银行卡/QQ 等纯数字串类型，避免先被宽泛规则吞掉已打码内容。

⚠️ 误伤风险提示：
- 银行卡规则匹配"独立的 16~19 位数字串"，理论上可能误伤长数字时间戳。
"""

import re

logger = None  # 占位：本模块不直接打日志，异常由调用方处理


def _mask_middle(s, head, tail):
    """保留前 head 个与后 tail 个字符，中间用 * 打码；过短时至少保留 head 个。"""
    s = str(s)
    if len(s) <= head + tail:
        return s[:head] + "*" * max(len(s) - head, 0)
    return s[:head] + "*" * (len(s) - head - tail) + s[-tail:]


def _mask_email(m):
    """邮箱 local 部分保留首尾字符，@ 域名原样保留 → z*****n@example.com"""
    local, domain = m.group(1), m.group(2)
    masked = _mask_middle(local, 1, 1) if len(local) >= 3 else local[0] + "*"
    return masked + "@" + domain


def _mask_plate(m):
    """车牌保留省份简称+首字母（前 2）与末位，中间打码 → 赣A****5"""
    return _mask_middle(m.group(1), 2, 1)


# (pattern, repl)：repl 为字符串模板或 callable；按顺序应用
_PRIVACY_PATTERNS = (
    # 手机号：11 位（1[3-9] 开头），保留前 3 后 4 → 138****5678
    (re.compile(r"(?<!\d)(1[3-9]\d)\d{4}(\d{4})(?!\d)"), r"\1****\2"),
    # 座机：区号(0xx/0xxx) 保留，号码后四位打码 → 010-8765****
    (re.compile(r"(?<!\d)(0\d{2,3}-?\d{3,4})\d{4}(?!\d)"), r"\1****"),
    # 身份证：18 位，保留前 6 后 4 → 110101********1234
    (re.compile(r"(?<!\d)(\d{6})\d{8}(\d{3}[\dXx])(?!\d)"), r"\1********\2"),
    # 地址门牌号：中文量词（号/栋/室/幢/单元/弄/楼/层/座）前的 2+ 位数字打码 → 锦绣路****号
    (re.compile(r"(?<=[\u4e00-\u9fff])\d{2,}(?=[\u4e00-\u9fff]*(?:号|栋|室|幢|单元|弄|楼|层|座))"), "****"),
    # 邮箱：local 保留首尾，域名保留 → z*****n@example.com
    # 注意：local 必须用 ASCII 字符集——Python re 默认 Unicode 模式，\w 会匹配中文，
    # 用 [\w.+-] 会把"邮箱"这类汉字前缀也卷进 local 被打码
    (re.compile(r"(?<![A-Za-z0-9._%+-])([A-Za-z0-9._%+-]{2,})@([A-Za-z0-9.-]+\.[A-Za-z]{2,})(?![A-Za-z0-9._-])"), _mask_email),
    # 银行卡：16~19 位数字，保留前 4 后 4 → 6222********0202
    (re.compile(r"(?<!\d)(\d{4})\d{8,11}(\d{4})(?!\d)"), r"\1********\2"),
    # 车牌：省份简称+首字母+数字/字母，保留前 2 后 1 → 赣A****5
    (re.compile(r"(?<![A-Za-z0-9])([京津沪渝冀豫云辽黑湘皖鲁新苏浙赣鄂桂甘晋蒙陕吉闽贵粤青藏川宁琼使领][A-HJ-NP-Z][A-HJ-NP-Z0-9]{4,6})(?![A-Za-z0-9])"), _mask_plate),
    # 护照：1~2 字母 + 6~9 数字，保留前 2 后 2 → E1*****78
    (re.compile(r"(?<![A-Za-z0-9])([A-Z]{1,2}\d{6,9})(?![A-Za-z0-9])"), lambda m: _mask_middle(m.group(1), 2, 2)),
)


def mask_sensitive(text):
    """对文本中的敏感信息打码；空输入原样返回。"""
    if not text:
        return text
    for pattern, repl in _PRIVACY_PATTERNS:
        text = pattern.sub(repl, text)
    return text


def resolve_privacy_enabled(data):
    """解析隐私开关：请求参数 privacy_enabled 优先，否则读全局 chat 配置；异常回退 False。"""
    if data.get("privacy_enabled") is not None:
        return bool(data.get("privacy_enabled"))
    try:
        from models.chat.router import get_chat_config
        return bool(get_chat_config().get("privacy_enabled", False))
    except Exception:
        return False
