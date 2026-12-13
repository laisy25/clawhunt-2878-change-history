"""历史查询：游标分页 + 合并血缘聚合。"""
from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.core.envelope import AppError
from app.core.patterns import decode_cursor, encode_cursor
from app.core.settings import DEFAULT_HISTORY_LIMIT, MAX_HISTORY_LIMIT
from crm.models.change_log import ChangeLog
from crm.models.company import Company


@dataclass(frozen=True)
class HistoryPage:
    items: list[ChangeLog]
    next_cursor: str | None

    @property
    def has_more(self) -> bool:
        return self.next_cursor is not None


def normalize_limit(limit: int | None) -> int:
    if limit is None:
        return DEFAULT_HISTORY_LIMIT
    if isinstance(limit, bool) or not isinstance(limit, int):
        raise AppError("VALIDATION_ERROR", "limit 必须是整数", 422)
    if limit < 1 or limit > MAX_HISTORY_LIMIT:
        raise AppError("VALIDATION_ERROR", f"limit 必须在 1 到 {MAX_HISTORY_LIMIT} 之间", 422)
    return limit


def history_object_ids(
    session: Session,
    *,
    company: Company,
    include_merged: bool,
) -> list[uuid.UUID]:
    """include_merged=True 时，把「已并入本企业」的企业（含多级）一起纳入。"""
    if not include_merged:
        return [company.id]

    base = (
        select(Company.id)
        .where(Company.id == company.id, Company.org_id == company.org_id)
        .cte("crm_company_lineage", recursive=True)
    )
    # UNION（去重）而非 UNION ALL：血缘即使被写成环也能终止。
    recursive = select(Company.id).join(base, Company.merged_into_id == base.c.id).where(
        Company.org_id == company.org_id
    )
    lineage = base.union(recursive)
    return list(session.execute(select(lineage.c.id)).scalars().all())


def _decode_cursor(cursor: str) -> tuple[datetime, uuid.UUID]:
    parts = decode_cursor(cursor)
    try:
        created_at = datetime.fromisoformat(str(parts[0]))
        object_id = uuid.UUID(str(parts[1]))
    except (ValueError, TypeError):
        raise AppError("CURSOR_INVALID", "分页游标无效", 422)
    return created_at, object_id


def fetch_history(
    session: Session,
    *,
    org_id: uuid.UUID,
    object_type: str,
    object_ids: list[uuid.UUID],
    limit: int,
    cursor: str | None = None,
) -> HistoryPage:
    """按 (created_at, id) 倒序翻页；游标编码上一页最后一行的二元组。"""
    if not object_ids:
        return HistoryPage(items=[], next_cursor=None)

    stmt = select(ChangeLog).where(
        ChangeLog.org_id == org_id,
        ChangeLog.object_type == object_type,
        ChangeLog.object_id.in_(object_ids),
    )
    if cursor:
        created_at, row_id = _decode_cursor(cursor)
        stmt = stmt.where(
            or_(
                ChangeLog.created_at < created_at,
                and_(ChangeLog.created_at == created_at, ChangeLog.id < row_id),
            )
        )

    stmt = stmt.order_by(ChangeLog.created_at.desc(), ChangeLog.id.desc()).limit(limit + 1)
    rows = list(session.execute(stmt).scalars().all())
    has_more = len(rows) > limit
    rows = rows[:limit]
    next_cursor = (
        encode_cursor(rows[-1].created_at.isoformat(), str(rows[-1].id)) if has_more and rows else None
    )
    return HistoryPage(items=rows, next_cursor=next_cursor)


def serialize_change(row: ChangeLog) -> dict:
    return {
        "id": str(row.id),
        "org_id": str(row.org_id),
        "site_id": str(row.site_id) if row.site_id else None,
        "object_type": row.object_type,
        "object_id": str(row.object_id),
        "action": row.action,
        "changes": row.changes,
        "actor_id": str(row.actor_id) if row.actor_id else None,
        "actor_type": row.actor_type,
        "request_id": row.request_id,
        "operation_id": str(row.operation_id) if row.operation_id else None,
        "reason": row.reason,
        "created_at": row.created_at.isoformat(),
    }
