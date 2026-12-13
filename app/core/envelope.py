"""统一响应信封与业务错误。

成功 -> {"success": true, "data": ..., "error": null}
失败 -> {"success": false, "data": null, "error": {"code": ..., "message": ..., ...}}
"""
from __future__ import annotations

from typing import Any


def ok(data: Any = None, **meta: Any) -> dict[str, Any]:
    body: dict[str, Any] = {"success": True, "data": data, "error": None}
    if meta:
        body["meta"] = meta
    return body


class AppError(Exception):
    """业务错误：带 HTTP 状态码与稳定 code，调用方只认 code。"""

    def __init__(self, code: str, message: str, status_code: int = 400, **extra: Any) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.extra = extra

    def to_body(self) -> dict[str, Any]:
        error: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.extra:
            error.update(self.extra)
        return {"success": False, "data": None, "error": error}
