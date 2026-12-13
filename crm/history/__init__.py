"""CRM 变更历史：注册表 + 写入函数 + 查询。"""
from __future__ import annotations

from .registry import FieldRule, HistoryRegistry, ObjectSpec, registry, snapshot
from .recorder import Actor, record_change

# 导入即注册 8 个内置对象（company 为完整接入，其余为各自工单的默认字段集）。
from . import definitions  # noqa: E402,F401
from .query import fetch_history, normalize_limit

__all__ = [
    "Actor",
    "FieldRule",
    "HistoryRegistry",
    "ObjectSpec",
    "fetch_history",
    "normalize_limit",
    "record_change",
    "registry",
    "snapshot",
]
