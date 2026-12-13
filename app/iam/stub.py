"""S2-IAM 接口桩：身份、权限码、数据范围（org/site）。

真实环境由 S2-IAM 下发身份与权限；本单先用请求头桩，后续替换 get_principal 的实现即可，
路由与权限码（crm.company.read / crm.company.write）不变。
约定请求头：
  X-User-Id       必填，UUID
  X-Org-Id        数据范围：组织
  X-Site-Id       数据范围：站点（可空）
  X-Actor-Type    user / service / system，默认 user
  X-Permissions   逗号分隔的权限码，支持 crm.* 与 *
  X-Request-Id    可选请求 id，用于串起同一请求的历史行
"""
from __future__ import annotations

import uuid
from collections.abc import Callable
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Header

from app.core.context import normalize_request_id
from app.core.envelope import AppError
from crm.models.enums import ActorType

PERMISSION_COMPANY_READ = "crm.company.read"
PERMISSION_COMPANY_WRITE = "crm.company.write"


@dataclass(frozen=True)
class Principal:
    user_id: uuid.UUID
    org_id: uuid.UUID | None
    site_id: uuid.UUID | None
    permissions: frozenset[str]
    actor_type: str
    request_id: str | None = None

    def allows(self, code: str) -> bool:
        if code in self.permissions or "*" in self.permissions:
            return True
        parts = code.split(".")
        for index in range(len(parts) - 1, 0, -1):
            if ".".join(parts[:index]) + ".*" in self.permissions:
                return True
        return False


def _parse_uuid(value: str | None, field: str) -> uuid.UUID | None:
    if value is None or not value.strip():
        return None
    try:
        return uuid.UUID(value.strip())
    except ValueError:
        raise AppError("IDENTITY_INVALID", f"{field} 必须是 UUID", 401)


def get_principal(
    x_user_id: Annotated[str | None, Header(alias="X-User-Id")] = None,
    x_org_id: Annotated[str | None, Header(alias="X-Org-Id")] = None,
    x_site_id: Annotated[str | None, Header(alias="X-Site-Id")] = None,
    x_actor_type: Annotated[str | None, Header(alias="X-Actor-Type")] = None,
    x_permissions: Annotated[str | None, Header(alias="X-Permissions")] = None,
    x_request_id: Annotated[str | None, Header(alias="X-Request-Id")] = None,
) -> Principal:
    user_id = _parse_uuid(x_user_id, "X-User-Id")
    if user_id is None:
        raise AppError("UNAUTHENTICATED", "缺少 X-User-Id", 401)
    actor_type = (x_actor_type or ActorType.USER.value).strip()
    if actor_type not in {item.value for item in ActorType}:
        raise AppError("IDENTITY_INVALID", f"X-Actor-Type 非法：{actor_type}", 422)
    raw_permissions = (x_permissions or "").replace(" ", ",")
    permissions = frozenset(item for item in raw_permissions.split(",") if item)
    return Principal(
        user_id=user_id,
        org_id=_parse_uuid(x_org_id, "X-Org-Id"),
        site_id=_parse_uuid(x_site_id, "X-Site-Id"),
        permissions=permissions,
        actor_type=actor_type,
        request_id=normalize_request_id(x_request_id),
    )


def require_permission(code: str) -> Callable[..., Principal]:
    def dependency(principal: Annotated[Principal, Depends(get_principal)]) -> Principal:
        if not principal.allows(code):
            raise AppError("FORBIDDEN", f"缺少权限 {code}", 403)
        return principal

    return dependency
