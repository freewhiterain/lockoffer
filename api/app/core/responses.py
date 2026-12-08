from typing import Any


def success_response(data: Any, *, request_id: str) -> dict[str, Any]:
    return {
        "code": 0,
        "message": "ok",
        "data": data,
        "request_id": request_id,
    }
