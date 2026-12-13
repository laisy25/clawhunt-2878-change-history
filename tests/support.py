"""测试公共小工具（构造主体、快照、直读历史行）。"""
from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.iam.stub import PERMISSION_COMPANY_READ, PERMISSION_COMPANY_WRITE, Principal
from crm.history.registry import snapshot
from crm.models.change_log import ChangeLog
from crm.models.company import Company


def principal(
    org_id: uuid.UUID,
    user_id: uuid.UUID | None = None,
    *,
    site_id: uuid.UUID | None = None,
    permissions: set[str] | None = None,
    actor_type: str = "user",
    request_id: str | None = None,
) -> Principal:
    return Principal(
        user_id=user_id or uuid.uuid4(),
        org_id=org_id,
        site_id=site_id,
        permissions=frozenset(permissions or {PERMISSION_COMPANY_READ, PERMISSION_COMPANY_WRITE}),
        actor_type=actor_type,
        request_id=request_id,
    )


def snapshot_of(company: Company) -> dict[str, Any]:
    return snapshot("company", company)


def history_rows(session: Session, *, action: str | None = None, object_id: uuid.UUID | None = None) -> list[ChangeLog]:
    stmt = select(ChangeLog).order_by(ChangeLog.created_at.asc(), ChangeLog.id.asc())
    if action is not None:
        stmt = stmt.where(ChangeLog.action == action)
    if object_id is not None:
        stmt = stmt.where(ChangeLog.object_id == object_id)
    return list(session.execute(stmt).scalars().all())


def create_row_count(session: Session) -> int:
    return len(history_rows(session, action="create"))
