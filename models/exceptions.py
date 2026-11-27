from typing import Any, Dict


class BaseLLMException(Exception):
    def __init__(self, message: str, status_code: int = 500, error_code: str = "INTERNAL_ERROR"):
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.error_code = error_code


class InvalidRequestException(BaseLLMException):
    def __init__(self, message: str):
        super().__init__(message, status_code=400, error_code="INVALID_REQUEST")


class TemplateNotFoundException(BaseLLMException):
    def __init__(self, template_id: str):
        super().__init__(
            message=f"模板 '{template_id}' 不存在",
            status_code=404,
            error_code="TEMPLATE_NOT_FOUND",
        )


class ServiceUnavailableException(BaseLLMException):
    """上游服务（如 LLM 网关）暂不可用：瞬时故障，客户端可稍后重试。"""

    def __init__(self, message: str):
        super().__init__(message, status_code=502, error_code="SERVICE_UNAVAILABLE")


def format_error_response(exception: BaseLLMException) -> Dict[str, Any]:
    return {
        "success": False,
        "error": exception.message,
        "error_code": exception.error_code,
        "status_code": exception.status_code,
    }
