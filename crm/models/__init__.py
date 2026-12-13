"""CRM 领域模型包。导入本包即注册全部 ORM 模型（Alembic / 测试都靠它拿 metadata）。"""
from __future__ import annotations

from app.core.db import Base

from .change_log import ChangeLog
from .company import Company
from .enums import Action, ActorType, ObjectType

__all__ = ["Action", "ActorType", "Base", "ChangeLog", "Company", "ObjectType"]
