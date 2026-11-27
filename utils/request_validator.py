from models.exceptions import InvalidRequestException


class RequestValidator:

    @classmethod
    async def json_body(cls, req, allow_empty=False):
        try:
            data = await req.json()
        except Exception:
            data = {}
        if data is None:
            data = {}
        if not allow_empty and not data:
            raise InvalidRequestException("请求体不能为空")
        return data

    @classmethod
    def optional_kwargs(cls, data, *keys):
        return {k: data[k] for k in keys if k in data}

    @classmethod
    def required_field(cls, data, key, message=None):
        if key not in data:
            raise InvalidRequestException(message or f"缺少必需字段: {key}")
        return data[key]

    @classmethod
    def required_str(cls, data, key, message=None):
        value = str(data.get(key, '')).strip()
        if not value:
            raise InvalidRequestException(message or f"{key} 参数不能为空")
        return value

    @classmethod
    def required_list(cls, data, key, message=None):
        value = data.get(key)
        if not isinstance(value, list) or not value:
            raise InvalidRequestException(message or f"{key} 参数必须是非空列表")
        return value

    @classmethod
    def required_messages(cls, data, key='messages'):
        messages = cls.required_list(data, key, f"{key} 参数必须是有效的消息列表")
        for msg in messages:
            if not isinstance(msg, dict) or 'role' not in msg or 'content' not in msg:
                raise InvalidRequestException("每条消息必须包含 role 和 content 字段")
        return messages

    @classmethod
    def positive_int(cls, data, key, default=None):
        value = data.get(key, default)
        if not isinstance(value, int) or value < 1:
            raise InvalidRequestException(f"{key} 必须是大于 0 的整数")
        return value

    @classmethod
    def bounded_int(cls, data, key, default, min_value=None, max_value=None):
        value = data.get(key, default)
        if not isinstance(value, int):
            raise InvalidRequestException(f"{key} 必须是整数")
        if min_value is not None and value < min_value:
            value = min_value
        if max_value is not None and value > max_value:
            value = max_value
        return value

    @classmethod
    def same_length(cls, left, right, left_name, right_name):
        if len(left) != len(right):
            raise InvalidRequestException(f"{left_name} 和 {right_name} 的长度必须一致")
