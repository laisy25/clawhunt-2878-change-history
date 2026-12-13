"""crm_change_log：CRM 全对象共用的只追加变更历史表。

设计要点（与迁移里的触发器/授权一起看）：
- 只追加：DB 层触发器拒绝 UPDATE / DELETE / TRUNCATE，应用层不提供任何改历史的入口；
- 谁改的：actor_id + actor_type + request_id；同一次合并/拆分用 operation_id 串联多行；
- 改前改后：changes 为 jsonb，形如 {"字段": {"old": ..., "new": ...}}，只放真正变化的字段；
- 多租户：org_id 必填，site_id 可空；索引按 (org_id, object_type, object_id, created_at DESC)。
"""
from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import CheckConstraint, DateTime, Index, String, Text, Uuid, desc, text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, utcnow

from .enums import Action, ActorType, ObjectType


def _in_clause(values: tuple[str, ...]) -> str:
    return ", ".join(f"'{value}'" for value in values)


class ChangeLog(Base):
    __tablename__ = "crm_change_log"

    id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), primary_key=True, default=uuid.uuid4)
    org_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    site_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    object_type: Mapped[str] = mapped_column(String(32), nullable=False)
    object_id: Mapped[uuid.UUID] = mapped_column(Uuid(as_uuid=True), nullable=False)
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    changes: Mapped[dict[str, Any]] = mapped_column(
        JSONB, nullable=False, default=dict, server_default=text("'{}'::jsonb")
    )
    actor_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    actor_type: Mapped[str] = mapped_column(String(16), nullable=False)
    request_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    operation_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True)
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=utcnow, nullable=False, server_default=text("now()")
    )

    __table_args__ = (
        CheckConstraint(f"object_type IN ({_in_clause(tuple(ObjectType))})", name="ck_crm_change_log_object_type"),
        CheckConstraint(f"action IN ({_in_clause(tuple(Action))})", name="ck_crm_change_log_action"),
        CheckConstraint(f"actor_type IN ({_in_clause(tuple(ActorType))})", name="ck_crm_change_log_actor_type"),
        CheckConstraint("jsonb_typeof(changes) = 'object'", name="ck_crm_change_log_changes_is_object"),
        Index("ix_crm_change_log_object_time", "org_id", "object_type", "object_id", desc("created_at")),
        Index("ix_crm_change_log_operation_id", "operation_id"),
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<ChangeLog {self.action} {self.object_type}:{self.object_id}>"
