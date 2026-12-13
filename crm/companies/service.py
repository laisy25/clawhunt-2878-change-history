"""企业服务：每个写操作都在同一事务里写 crm_change_log。"""
from __future__ import annotations

import uuid
from datetime import datetime, timezone
from typing import Any

from sqlalchemy.orm import Session

from app.core.envelope import AppError
from app.core.settings import fault_injection_enabled
from app.iam.stub import Principal
from crm.history.recorder import Actor, record_change
from crm.history.registry import registry, snapshot
from crm.models.company import Company
from crm.models.enums import Action

COMPANY_FIELDS = registry.tracked_fields("company")


def _actor(principal: Principal) -> Actor:
    return Actor(id=principal.user_id, type=principal.actor_type, request_id=principal.request_id)


def _snapshot(company: Company) -> dict[str, Any]:
    return snapshot("company", company)


def _maybe_fail() -> None:
    """故障注入：历史已写入、业务尚未提交时抛错，用来验证事务原子性。"""
    if fault_injection_enabled():
        raise AppError("SIMULATED_FAILURE", "注入的业务失败：历史与业务必须一起回滚", 500)


def _org_id(principal: Principal) -> uuid.UUID:
    if principal.org_id is None:
        raise AppError("IDENTITY_ORG_REQUIRED", "写操作必须携带 X-Org-Id", 422)
    return principal.org_id


def create_company(
    session: Session,
    *,
    principal: Principal,
    payload: dict[str, Any],
    reason: str | None = None,
) -> Company:
    name = (payload.get("name") or "").strip()
    if not name:
        raise AppError("VALIDATION_ERROR", "name 不能为空", 422)
    company = Company(
        id=uuid.uuid4(),
        org_id=_org_id(principal),
        site_id=principal.site_id,
        created_by=principal.user_id,
        name=name,
        short_name=payload.get("short_name"),
        uscc=payload.get("uscc"),
        industry_code=payload.get("industry_code"),
        lifecycle_status=payload.get("lifecycle_status") or "prospect",
        owner_user_id=payload.get("owner_user_id"),
        staff_size=payload.get("staff_size"),
        health_score=payload.get("health_score"),
    )
    session.add(company)
    session.flush()
    record_change(
        session,
        "company",
        company.id,
        Action.CREATE.value,
        None,
        _snapshot(company),
        _actor(principal),
        reason=reason,
    )
    _maybe_fail()
    return company


def update_company(
    session: Session,
    *,
    company: Company,
    payload: dict[str, Any],
    principal: Principal,
    reason: str | None = None,
) -> Company:
    before = _snapshot(company)
    for field, value in payload.items():
        if field not in COMPANY_FIELDS:
            continue
        if field == "name":
            # create 走的是 _strip；update 也必须拒绝全空白，否则会把 "   " 写进主档。
            value = str(value).strip() if value is not None else ""
            if not value:
                raise AppError("VALIDATION_ERROR", "name 不能为空", 422)
        setattr(company, field, value)
    company.updated_at = datetime.now(timezone.utc)
    session.flush()
    record_change(
        session,
        "company",
        company.id,
        Action.UPDATE.value,
        before,
        _snapshot(company),
        _actor(principal),
        reason=reason,
    )
    _maybe_fail()
    return company


def delete_company(
    session: Session,
    *,
    company: Company,
    principal: Principal,
    reason: str | None = None,
) -> Company:
    if company.deleted_at is not None:
        raise AppError("INVALID_STATE", "企业已删除", 409)
    before = _snapshot(company)
    company.deleted_at = datetime.now(timezone.utc)
    session.flush()
    record_change(
        session,
        "company",
        company.id,
        Action.DELETE.value,
        before,
        _snapshot(company),
        _actor(principal),
        reason=reason,
    )
    _maybe_fail()
    return company


def restore_company(
    session: Session,
    *,
    company: Company,
    principal: Principal,
    reason: str | None = None,
) -> Company:
    if company.merged_into_id is not None:
        # merge 用 deleted_at 表达「已并入」；恢复它会把 merged_into_id 留在主档上，状态自相矛盾。
        raise AppError("INVALID_STATE", "企业已并入其他企业，不能恢复", 409)
    if company.deleted_at is None:
        raise AppError("INVALID_STATE", "企业未删除，无需恢复", 409)
    before = _snapshot(company)
    company.deleted_at = None
    session.flush()
    record_change(
        session,
        "company",
        company.id,
        Action.RESTORE.value,
        before,
        _snapshot(company),
        _actor(principal),
        reason=reason,
    )
    _maybe_fail()
    return company


def change_lifecycle_status(
    session: Session,
    *,
    company: Company,
    lifecycle_status: str,
    principal: Principal,
    reason: str | None = None,
) -> Company:
    status = (lifecycle_status or "").strip()
    if not status:
        raise AppError("VALIDATION_ERROR", "lifecycle_status 不能为空", 422)
    before = _snapshot(company)
    company.lifecycle_status = status
    company.updated_at = datetime.now(timezone.utc)
    session.flush()
    record_change(
        session,
        "company",
        company.id,
        Action.STATUS_CHANGE.value,
        before,
        _snapshot(company),
        _actor(principal),
        reason=reason,
    )
    _maybe_fail()
    return company


def merge_company(
    session: Session,
    *,
    source: Company,
    target: Company,
    principal: Principal,
    reason: str | None = None,
) -> tuple[Company, Company, uuid.UUID]:
    """把 source 并入 target：两条历史共用同一个 operation_id。"""
    if source.id == target.id:
        raise AppError("COMPANY_MERGE_SELF", "不能把企业并入自身", 409)
    if source.merged_into_id is not None:
        raise AppError("COMPANY_ALREADY_MERGED", "源企业已并入其他企业", 409)
    if source.deleted_at is not None:
        # 先删除再合并会留下「已删除 + 有合并血缘」的混合态，且 restore 无法还原。
        raise AppError("INVALID_STATE", "源企业已删除，不能合并", 409)
    if target.merged_into_id is not None or target.deleted_at is not None:
        raise AppError("COMPANY_MERGE_TARGET_INVALID", "目标企业不可作为存续方", 409)

    operation_id = uuid.uuid4()
    before_source = _snapshot(source)
    before_target = _snapshot(target)
    now = datetime.now(timezone.utc)
    source.merged_into_id = target.id
    source.merged_at = now
    source.deleted_at = now
    target.updated_at = now
    session.flush()

    record_change(
        session,
        "company",
        source.id,
        Action.MERGE.value,
        before_source,
        _snapshot(source),
        _actor(principal),
        reason=reason,
        operation_id=operation_id,
    )
    record_change(
        session,
        "company",
        target.id,
        Action.MERGE.value,
        before_target,
        _snapshot(target),
        _actor(principal),
        reason=reason,
        operation_id=operation_id,
    )
    _maybe_fail()
    return source, target, operation_id
