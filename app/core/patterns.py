"""可复用的小工具：游标分页、隐私掩码。"""
from __future__ import annotations

import base64
import json
from datetime import datetime
from typing import Any

from .envelope import AppError


# ── 游标分页 ───────────────────────────────────────────────────────────────
def encode_cursor(*parts: Any) -> str:
    raw = json.dumps(list(parts), separators=(",", ":")).encode()
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def decode_cursor(cursor: str | None, *, expected_parts: int = 2) -> list[Any]:
    if not cursor:
        return []
    pad = "=" * (-len(cursor) % 4)
    try:
        parts = json.loads(base64.urlsafe_b64decode(cursor + pad))
    except Exception:
        raise AppError("CURSOR_INVALID", "分页游标无效", 422)
    if not isinstance(parts, list) or len(parts) != expected_parts:
        raise AppError("CURSOR_INVALID", "分页游标无效", 422)
    return parts


# ── 隐私掩码 ───────────────────────────────────────────────────────────────
def mask_phone(raw: Any, keep_head: int = 3, keep_tail: int = 4) -> str | None:
    if raw is None:
        return None
    digits = "".join(ch for ch in str(raw) if ch.isdigit())
    if len(digits) <= keep_head + keep_tail:
        return "*" * max(3, len(digits))
    return f"{digits[:keep_head]}{'*' * (len(digits) - keep_head - keep_tail)}{digits[-keep_tail:]}"


def mask_email(raw: Any) -> str | None:
    if raw is None:
        return None
    text = str(raw)
    if "@" not in text:
        return "***"
    local, _, domain = text.partition("@")
    head = local[:1] if local else ""
    return f"{head}***@{domain}"


def mask_name(raw: Any) -> str | None:
    if raw is None:
        return None
    text = str(raw).strip()
    if not text:
        return "*"
    if len(text) == 1:
        return text
    return text[0] + "*" * (len(text) - 1)


def iso_utc(value: datetime) -> str:
    return value.astimezone().isoformat()
