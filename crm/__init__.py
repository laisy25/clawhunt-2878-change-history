"""CRM 领域包：模型、变更历史、企业服务与 HTTP 路由。"""
from __future__ import annotations

from . import models  # noqa: F401  —— 导入即注册 ORM 元数据

__all__ = ["models"]
