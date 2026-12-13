"""变更历史的枚举值：DB 侧用 CHECK 约束兜住，Python 侧用 StrEnum 兜住。"""
from __future__ import annotations

from enum import StrEnum


class ObjectType(StrEnum):
    COMPANY = "company"
    CONTACT = "contact"
    MEMBERSHIP = "membership"
    INTERACTION = "interaction"
    LEAD = "lead"
    OPPORTUNITY = "opportunity"
    CONTRACT = "contract"
    PAYMENT_PLAN = "payment_plan"


class Action(StrEnum):
    CREATE = "create"
    UPDATE = "update"
    DELETE = "delete"
    RESTORE = "restore"
    MERGE = "merge"
    SPLIT = "split"
    STATUS_CHANGE = "status_change"
    EVENT = "event"


class ActorType(StrEnum):
    USER = "user"
    SERVICE = "service"
    SYSTEM = "system"
