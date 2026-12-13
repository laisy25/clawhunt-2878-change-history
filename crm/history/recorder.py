"""历史写入函数 record_change：与业务写入同一事务，只追加。

约定：
- 不 commit、不 begin —— 由调用方的事务边界决定；业务回滚时历史行一并回滚；
- 只写「真正变化」的字段（由注册表计算），update 无变化时不产生记录；
- actor 决定「谁改的」，request_id 从请求上下文补，operation_id 串联同一次合并/拆分。
"""
from __future__ import annotations

import uuid
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any

from app.core.context import current_request_id, normalize_request_id
from app.core.envelope import AppError
from crm.models.change_log import ChangeLog
from crm.models.enums import Action, ActorType

from .registry import registry


@dataclass(frozen=True)
class Actor:
    id: uuid.UUID | None
    type: str = ActorType.USER.value
    request_id: str | None = None


def _coerce_actor(actor: Actor | Mapping[str, Any] | str | None) -> Actor:
    if actor is None:
        return Actor(id=None, type=ActorType.SYSTEM.value)
    if isinstance(actor, Actor):
        result = actor
    elif isinstance(actor, Mapping):
        result = Actor(
            id=actor.get("id"),
            type=str(actor.get("type") or ActorType.USER.value),
            request_id=actor.get("request_id"),
        )
    else:
        result = Actor(id=actor)

    if result.type not in {item.value for item in ActorType}:
        raise AppError("HISTORY_ACTOR_TYPE_INVALID", f"actor_type 非法：{result.type!r}", 422)
    if result.id is not None and not isinstance(result.id, uuid.UUID):
        try:
            result = Actor(id=uuid.UUID(str(result.id)), type=result.type, request_id=result.request_id)
        except (ValueError, AttributeError):
            raise AppError("HISTORY_ACTOR_INVALID", "actor.id 必须是 UUID", 422)
    return result


def _as_uuid(value: Any, field: str) -> uuid.UUID:
    if isinstance(value, uuid.UUID):
        return value
    try:
        return uuid.UUID(str(value))
    except (ValueError, AttributeError, TypeError):
        raise AppError("HISTORY_FIELD_INVALID", f"{field} 必须是 UUID，收到 {value!r}", 422)


def _org_and_site(before: Mapping[str, Any], after: Mapping[str, Any]) -> tuple[uuid.UUID, uuid.UUID | None]:
    org_id = before.get("org_id") or after.get("org_id")
    site_id = before.get("site_id") or after.get("site_id")
    if org_id is None:
        raise AppError("HISTORY_ORG_REQUIRED", "变更历史缺少 org_id，无法定位租户", 422)
    return _as_uuid(org_id, "org_id"), (_as_uuid(site_id, "site_id") if site_id is not None else None)


def record_change(
    session: Any,
    object_type: str,
    object_id: Any,
    action: str,
    before: Mapping[str, Any] | None,
    after: Mapping[str, Any] | None,
    actor: Actor | Mapping[str, Any] | str | None,
    reason: str | None = None,
    operation_id: uuid.UUID | str | None = None,
) -> ChangeLog | None:
    """写入一条变更历史；返回写入的行，update 无实质变化时返回 None。

    :param session: SQLAlchemy Session，必须已在调用方开启的事务中（本函数不 commit）
    :param object_type: 注册表中的对象类型（company / contact / ...）
    :param object_id: 业务对象主键（UUID 或字符串）
    :param action: create/update/delete/restore/merge/split/status_change/event
    :param before: 变更前快照（create 传 None）
    :param after: 变更后快照（delete 传 None）
    :param actor: Actor / dict / UUID 字符串；type 取 user/service/system
    :param reason: 可选原因，原样落库（去首尾空白）
    :param operation_id: 同一次合并/拆分涉及多条记录时共用
    """
    if not isinstance(action, str) or action not in {item.value for item in Action}:
        raise AppError(
            "HISTORY_ACTION_INVALID",
            f"action 必须是 {sorted(item.value for item in Action)} 之一",
            422,
        )

    spec = registry.spec(object_type)
    actor_obj = _coerce_actor(actor)

    before_map: Mapping[str, Any] = before or {}
    after_map: Mapping[str, Any] = after or {}
    if before_map.get("org_id") and after_map.get("org_id") and str(before_map["org_id"]) != str(after_map["org_id"]):
        raise AppError("HISTORY_ORG_MISMATCH", "before/after 的 org_id 不一致", 422)

    changes = registry.diff(object_type, before_map, after_map, action=action)
    if not changes and action == Action.UPDATE.value:
        # 没有实质变化就不写噪声行（例如 health_score 抖动被阈值过滤）。
        return None

    org_id, site_id = _org_and_site(before_map, after_map)
    request_id = normalize_request_id(actor_obj.request_id or current_request_id())
    reason_text = reason.strip() if isinstance(reason, str) and reason.strip() else None

    row = ChangeLog(
        id=uuid.uuid4(),
        org_id=org_id,
        site_id=site_id,
        object_type=spec.object_type,
        object_id=_as_uuid(object_id, "object_id"),
        action=action,
        changes=changes,
        actor_id=actor_obj.id,
        actor_type=actor_obj.type,
        request_id=request_id,
        operation_id=_as_uuid(operation_id, "operation_id") if operation_id else None,
        reason=reason_text,
    )
    session.add(row)
    session.flush()  # 立刻把 INSERT 发到同一事务；约束错误在调用点暴露
    return row
