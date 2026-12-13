"""变更历史注册表：按对象类型配置「跟踪字段 + 脱敏规则 + 抖动阈值」。

新增对象只需在定义处 register 一次，写入函数 record_change 不用改；
8 个 CRM 对象（company/contact/membership/interaction/lead/opportunity/contract/payment_plan）
各自注册自己的字段清单（见 definitions.py）。
"""
from __future__ import annotations

import uuid
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from typing import Any

from app.core.envelope import AppError
from app.core.patterns import mask_email, mask_name, mask_phone
from app.core.settings import env_decimal
from crm.models.enums import ObjectType

Masker = Callable[[Any], Any]

MASKERS: dict[str, Masker] = {
    "phone": mask_phone,
    "email": mask_email,
    "name": mask_name,
}


@dataclass(frozen=True)
class FieldRule:
    """一个被跟踪字段的规则。

    - mask: 落库前脱敏（"phone"/"email"/"name" 或自定义函数），比较差异时仍用原值；
    - min_delta_env + default_min_delta: 数值型字段的抖动阈值，差值绝对值小于阈值时不记；
    """

    name: str
    mask: str | Masker | None = None
    min_delta_env: str | None = None
    default_min_delta: Decimal | None = None

    def resolved_masker(self) -> Masker | None:
        if self.mask is None:
            return None
        if callable(self.mask):
            return self.mask
        try:
            return MASKERS[self.mask]
        except KeyError:
            raise AppError("HISTORY_MASK_UNKNOWN", f"未知脱敏规则 {self.mask!r}", 500)


@dataclass(frozen=True)
class ObjectSpec:
    object_type: str
    fields: tuple[FieldRule, ...] = field(default_factory=tuple)
    note: str | None = None

    @property
    def field_names(self) -> tuple[str, ...]:
        return tuple(rule.name for rule in self.fields)

    def rule(self, name: str) -> FieldRule:
        for rule in self.fields:
            if rule.name == name:
                return rule
        raise KeyError(name)


def _jsonable(value: Any) -> Any:
    """jsonb 只能装 JSON 原生类型：UUID/日期/Decimal 统一转字符串。"""
    if value is None or isinstance(value, (str, bool, int, float)):
        return value
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, Decimal):
        return str(value)
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, (list, tuple)):
        return [_jsonable(item) for item in value]
    if isinstance(value, Mapping):
        return {str(key): _jsonable(item) for key, item in value.items()}
    return str(value)


def _same(old: Any, new: Any) -> bool:
    if old is None and new is None:
        return True
    if isinstance(old, bool) or isinstance(new, bool):
        return old is new
    try:
        return Decimal(str(old)) == Decimal(str(new))
    except (InvalidOperation, ValueError):
        return str(old) == str(new)


def _below_threshold(rule: FieldRule, old: Any, new: Any) -> bool:
    """仅当两端都是数值时才做抖动判断；old 为空（首次赋值）一律记录。"""
    if rule.min_delta_env is None:
        return False
    if old is None or new is None:
        return False
    try:
        old_value = Decimal(str(old))
        new_value = Decimal(str(new))
    except (InvalidOperation, ValueError):
        return False
    threshold = env_decimal(rule.min_delta_env, rule.default_min_delta)
    if threshold is None:
        return False
    return abs(new_value - old_value) < threshold


class HistoryRegistry:
    """对象类型 -> 跟踪字段清单。进程内单例，导入 crm.history 时完成内置注册。"""

    def __init__(self) -> None:
        self._specs: dict[str, ObjectSpec] = {}

    def register(
        self,
        object_type: str,
        fields: Iterable[str | FieldRule],
        *,
        note: str | None = None,
        replace: bool = False,
    ) -> ObjectSpec:
        if object_type not in {item.value for item in ObjectType}:
            raise AppError(
                "HISTORY_OBJECT_TYPE_INVALID",
                f"object_type 必须是 {sorted(item.value for item in ObjectType)} 之一",
                422,
            )
        if object_type in self._specs and not replace:
            raise AppError("HISTORY_OBJECT_DUPLICATE", f"{object_type} 已注册，如需覆盖请显式 replace=True", 409)
        rules: list[FieldRule] = []
        seen: set[str] = set()
        for item in fields:
            rule = FieldRule(item) if isinstance(item, str) else item
            if not rule.name or rule.name in seen:
                raise AppError("HISTORY_FIELD_INVALID", f"跟踪字段名非法或重复：{rule.name!r}", 500)
            seen.add(rule.name)
            rules.append(rule)
        spec = ObjectSpec(object_type=object_type, fields=tuple(rules), note=note)
        self._specs[object_type] = spec
        return spec

    def has(self, object_type: str) -> bool:
        return object_type in self._specs

    def spec(self, object_type: str) -> ObjectSpec:
        try:
            return self._specs[object_type]
        except KeyError:
            raise AppError(
                "HISTORY_OBJECT_UNKNOWN",
                f"object_type={object_type!r} 尚未注册跟踪字段",
                422,
            )

    def tracked_fields(self, object_type: str) -> tuple[str, ...]:
        return self.spec(object_type).field_names

    def object_types(self) -> tuple[str, ...]:
        return tuple(sorted(self._specs))

    def describe(self) -> dict[str, list[str]]:
        return {key: list(self._specs[key].field_names) for key in self.object_types()}

    # ── 差异计算 ───────────────────────────────────────────────────────────
    def diff(
        self,
        object_type: str,
        before: Mapping[str, Any] | None,
        after: Mapping[str, Any] | None,
        *,
        action: str,
    ) -> dict[str, dict[str, Any]]:
        spec = self.spec(object_type)
        before = before or {}
        after = after or {}

        if action == "create":
            changes: dict[str, dict[str, Any]] = {}
            for rule in spec.fields:
                value = after.get(rule.name)
                if value is None:
                    continue
                changes[rule.name] = {"old": None, "new": _jsonable(self._mask(rule, value))}
            return changes

        if action == "delete":
            # 软删除只改 deleted_at；字段差异为空，事件本身即事实。
            return {}

        changes = {}
        for rule in spec.fields:
            old = before.get(rule.name)
            new = after.get(rule.name)
            if _same(old, new):
                continue
            if _below_threshold(rule, old, new):
                continue
            changes[rule.name] = {
                "old": _jsonable(self._mask(rule, old)),
                "new": _jsonable(self._mask(rule, new)),
            }
        return changes

    @staticmethod
    def _mask(rule: FieldRule, value: Any) -> Any:
        masker = rule.resolved_masker()
        if masker is None or value is None:
            return value
        return masker(value)


def snapshot(object_type: str, obj: Any) -> dict[str, Any]:
    """把 ORM 对象拍平成 diff 需要的字典（含 org_id/site_id，供写入函数定位租户）。"""
    spec = registry.spec(object_type)
    data: dict[str, Any] = {
        "org_id": getattr(obj, "org_id", None),
        "site_id": getattr(obj, "site_id", None),
    }
    for rule in spec.fields:
        data[rule.name] = getattr(obj, rule.name, None)
    return data


registry = HistoryRegistry()
