"""配置只从环境变量读取（不在代码或仓库里落任何密钥/连接串）。"""
from __future__ import annotations

import os
from decimal import Decimal, InvalidOperation

from .envelope import AppError

DEFAULT_HEALTH_LOG_MIN_DELTA = Decimal("10")
DEFAULT_HISTORY_LIMIT = 20
MAX_HISTORY_LIMIT = 100

HEALTH_DELTA_ENV = "CRM_HEALTH_LOG_MIN_DELTA"


def app_env() -> str:
    return (os.getenv("APP_ENV") or "dev").strip() or "dev"


def database_url() -> str:
    url = (os.getenv("DATABASE_URL") or "").strip()
    if not url:
        raise AppError("CONFIG_MISSING", "DATABASE_URL 未配置", 500)
    return url


def env_decimal(name: str, default: Decimal | None) -> Decimal | None:
    """读取一个非负小数型环境变量；空值回落到 default，非法值直接报配置错误。"""
    raw = os.getenv(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = Decimal(raw.strip())
    except (InvalidOperation, ValueError):
        raise AppError("CONFIG_INVALID", f"{name} 必须是数字，收到 {raw!r}", 500)
    if value < 0:
        raise AppError("CONFIG_INVALID", f"{name} 不能为负数，收到 {raw!r}", 500)
    return value


def health_log_min_delta() -> Decimal:
    value = env_decimal(HEALTH_DELTA_ENV, DEFAULT_HEALTH_LOG_MIN_DELTA)
    assert value is not None  # default 恒非 None
    return value


def fault_injection_enabled() -> bool:
    """故障注入开关：仅用于验证「历史与业务同事务」，默认关闭。"""
    return (os.getenv("CRM_FAIL_AFTER_HISTORY") or "").strip() == "1"
