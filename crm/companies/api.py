"""企业对象 HTTP 接口：CRUD + 生命周期流转 + 合并 + 变更历史查询。"""
from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query
from sqlalchemy.orm import Session

from app.core.db import get_session
from app.core.envelope import AppError, ok
from app.core.settings import DEFAULT_HISTORY_LIMIT, MAX_HISTORY_LIMIT
from app.iam.stub import (
    PERMISSION_COMPANY_READ,
    PERMISSION_COMPANY_WRITE,
    Principal,
    require_permission,
)
from crm.companies.schemas import CompanyCreate, CompanyMerge, CompanyStatusChange, CompanyUpdate
from crm.companies.service import (
    change_lifecycle_status,
    create_company,
    delete_company,
    merge_company,
    restore_company,
    update_company,
)
from crm.history.query import fetch_history, history_object_ids, normalize_limit, serialize_change
from crm.models.company import Company

router = APIRouter(prefix="/api/crm/companies", tags=["crm-companies"])

SessionDep = Annotated[Session, Depends(get_session)]
ReadPrincipal = Annotated[Principal, Depends(require_permission(PERMISSION_COMPANY_READ))]
WritePrincipal = Annotated[Principal, Depends(require_permission(PERMISSION_COMPANY_WRITE))]


def company_to_dict(company: Company) -> dict[str, Any]:
    return {
        "id": str(company.id),
        "org_id": str(company.org_id),
        "site_id": str(company.site_id) if company.site_id else None,
        "name": company.name,
        "short_name": company.short_name,
        "uscc": company.uscc,
        "industry_code": company.industry_code,
        "lifecycle_status": company.lifecycle_status,
        "owner_user_id": str(company.owner_user_id) if company.owner_user_id else None,
        "staff_size": company.staff_size,
        "health_score": company.health_score,
        "merged_into_id": str(company.merged_into_id) if company.merged_into_id else None,
        "merged_at": company.merged_at.isoformat() if company.merged_at else None,
        "created_at": company.created_at.isoformat(),
        "updated_at": company.updated_at.isoformat(),
        "deleted_at": company.deleted_at.isoformat() if company.deleted_at else None,
    }


def _load_company(session: Session, company_id: uuid.UUID, principal: Principal) -> Company:
    if principal.org_id is None:
        # 数据范围缺失时必须失败关闭：放行等于「全租户可读」。
        raise AppError("IDENTITY_ORG_REQUIRED", "企业接口必须携带 X-Org-Id 数据范围", 422)
    company = session.get(Company, company_id)
    if company is None:
        raise AppError("NOT_FOUND", "企业不存在", 404)
    if company.org_id != principal.org_id:
        # 跨租户一律按不存在处理，不泄露其他组织的数据是否存在。
        raise AppError("NOT_FOUND", "企业不存在", 404)
    return company


@router.get("/{company_id}")
def get_company(company_id: uuid.UUID, principal: ReadPrincipal, session: SessionDep) -> dict:
    company = _load_company(session, company_id, principal)
    return ok(company_to_dict(company))


@router.get("/{company_id}/history")
def get_company_history(
    company_id: uuid.UUID,
    principal: ReadPrincipal,
    session: SessionDep,
    limit: Annotated[int, Query(ge=0, le=1_000, description="每页条数，默认 20，最大 100")] = DEFAULT_HISTORY_LIMIT,
    cursor: Annotated[str | None, Query(description="上一页返回的 next_cursor")] = None,
    include_merged: Annotated[bool, Query(description="是否包含已并入本企业的历史")] = False,
) -> dict:
    company = _load_company(session, company_id, principal)
    page_size = normalize_limit(limit)
    object_ids = history_object_ids(session, company=company, include_merged=include_merged)
    page = fetch_history(
        session,
        org_id=company.org_id,
        object_type="company",
        object_ids=object_ids,
        limit=page_size,
        cursor=cursor,
    )
    return ok(
        {
            "company_id": str(company.id),
            "include_merged": include_merged,
            "object_ids": [str(item) for item in object_ids],
            "limit": page_size,
            "items": [serialize_change(row) for row in page.items],
            "next_cursor": page.next_cursor,
            "has_more": page.has_more,
        }
    )


@router.post("", status_code=201)
def post_company(payload: CompanyCreate, principal: WritePrincipal, session: SessionDep) -> dict:
    data = payload.model_dump(exclude={"reason"})
    company = create_company(session, principal=principal, payload=data, reason=payload.reason)
    session.commit()  # 在响应发出前提交：避免「响应已返回、事务尚未提交」的读写竞态
    return ok(company_to_dict(company))


@router.patch("/{company_id}")
def patch_company(
    company_id: uuid.UUID,
    payload: CompanyUpdate,
    principal: WritePrincipal,
    session: SessionDep,
) -> dict:
    company = _load_company(session, company_id, principal)
    data = payload.model_dump(exclude_unset=True, exclude={"reason"})
    if not data and payload.reason is None:
        raise AppError("VALIDATION_ERROR", "没有需要更新的字段", 422)
    result = update_company(session, company=company, payload=data, principal=principal, reason=payload.reason)
    session.commit()
    return ok(company_to_dict(result))


@router.delete("/{company_id}")
def remove_company(
    company_id: uuid.UUID,
    principal: WritePrincipal,
    session: SessionDep,
    reason: Annotated[str | None, Query(max_length=500)] = None,
) -> dict:
    company = _load_company(session, company_id, principal)
    result = delete_company(session, company=company, principal=principal, reason=reason)
    session.commit()
    return ok(company_to_dict(result))


@router.post("/{company_id}/restore")
def restore_company_endpoint(company_id: uuid.UUID, principal: WritePrincipal, session: SessionDep) -> dict:
    company = _load_company(session, company_id, principal)
    result = restore_company(session, company=company, principal=principal)
    session.commit()
    return ok(company_to_dict(result))


@router.post("/{company_id}/status")
def change_status(
    company_id: uuid.UUID,
    payload: CompanyStatusChange,
    principal: WritePrincipal,
    session: SessionDep,
) -> dict:
    company = _load_company(session, company_id, principal)
    result = change_lifecycle_status(
        session,
        company=company,
        lifecycle_status=payload.lifecycle_status,
        principal=principal,
        reason=payload.reason,
    )
    session.commit()
    return ok(company_to_dict(result))


@router.post("/{company_id}/merge")
def merge_into(
    company_id: uuid.UUID,
    payload: CompanyMerge,
    principal: WritePrincipal,
    session: SessionDep,
) -> dict:
    source = _load_company(session, company_id, principal)
    target = _load_company(session, payload.target_company_id, principal)
    source, target, operation_id = merge_company(
        session, source=source, target=target, principal=principal, reason=payload.reason
    )
    session.commit()
    return ok(
        {
            "operation_id": str(operation_id),
            "source": company_to_dict(source),
            "target": company_to_dict(target),
        }
    )


__all__ = ["router", "company_to_dict", "DEFAULT_HISTORY_LIMIT", "MAX_HISTORY_LIMIT"]
