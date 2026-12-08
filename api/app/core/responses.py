from typing import Any


def success_response(data: Any, *, request_id: str) -> dict[str, Any]:
    return {
        "code": 0,
        "message": "ok",
        "data": data,
        "request_id": request_id,
    }


def error_response(
    code: int,
    message: str,
    *,
    request_id: str,
    data: Any = None,
) -> dict[str, Any]:
    return {
        "code": code,
        "message": message,
        "data": data,
        "request_id": request_id,
    }


class APIError(Exception):
    def __init__(
        self,
        status_code: int,
        code: int,
        message: str,
        *,
        data: Any = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.code = code
        self.message = message
        self.data = data
