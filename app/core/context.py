"""请求上下文：把 request_id 贯穿同一次 HTTP 请求内的所有变更历史行。"""
from __future__ import annotations

from contextvars import ContextVar

request_id_ctx: ContextVar[str | None] = ContextVar("request_id", default=None)

# crm_change_log.request_id 是 varchar(64)；外部传入的关联 id 可能更长，
# 统一在入口截断，避免写历史时触发 22001 变成 500。
REQUEST_ID_MAX_LENGTH = 64


def normalize_request_id(value: str | None) -> str | None:
    if value is None:
        return None
    text = str(value).strip()
    return text[:REQUEST_ID_MAX_LENGTH] or None


def current_request_id() -> str | None:
    return request_id_ctx.get()
