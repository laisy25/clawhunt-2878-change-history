"""注册表与脱敏规则：8 个对象可各自注册字段，PII 字段落库前脱敏。"""
from __future__ import annotations

import uuid

import pytest

from app.core.envelope import AppError
from crm.history.registry import FieldRule, HistoryRegistry, registry


def test_eight_object_types_registered_with_fields() -> None:
    assert set(registry.object_types()) == {
        "company",
        "contact",
        "membership",
        "interaction",
        "lead",
        "opportunity",
        "contract",
        "payment_plan",
    }
    for object_type in registry.object_types():
        assert registry.tracked_fields(object_type), f"{object_type} 必须有跟踪字段"


def test_unknown_object_type_is_422() -> None:
    with pytest.raises(AppError) as info:
        registry.spec("invoice")
    assert info.value.code == "HISTORY_OBJECT_UNKNOWN"
    assert info.value.status_code == 422


def test_duplicate_registration_requires_replace() -> None:
    local = HistoryRegistry()
    local.register("lead", ["status"])
    with pytest.raises(AppError) as info:
        local.register("lead", ["stage"])
    assert info.value.code == "HISTORY_OBJECT_DUPLICATE"
    assert info.value.status_code == 409

    local.register("lead", ["stage", "owner_user_id"], replace=True)
    assert local.tracked_fields("lead") == ("stage", "owner_user_id")


def test_invalid_object_type_rejected() -> None:
    local = HistoryRegistry()
    with pytest.raises(AppError) as info:
        local.register("invoice", ["amount"])
    assert info.value.code == "HISTORY_OBJECT_TYPE_INVALID"


def test_contact_pii_is_masked_in_changes() -> None:
    before = {
        "org_id": str(uuid.uuid4()),
        "name": "张三",
        "phone": "13800001234",
        "email": "zhangsan@example.com",
        "title": "采购经理",
    }
    after = dict(before)
    after["phone"] = "13900005678"
    after["email"] = "zhangsan2@example.com"
    after["title"] = "采购总监"

    changes = registry.diff("contact", before, after, action="update")
    assert changes["phone"] == {"old": "138****1234", "new": "139****5678"}
    assert changes["email"] == {"old": "z***@example.com", "new": "z***@example.com"}
    assert changes["title"] == {"old": "采购经理", "new": "采购总监"}
    assert "name" not in changes


def test_company_fields_are_not_masked() -> None:
    org = str(uuid.uuid4())
    changes = registry.diff(
        "company",
        {"org_id": org, "name": "旧名称"},
        {"org_id": org, "name": "新名称"},
        action="update",
    )
    assert changes["name"] == {"old": "旧名称", "new": "新名称"}


def test_create_diff_records_new_values_only() -> None:
    org = str(uuid.uuid4())
    changes = registry.diff(
        "company",
        None,
        {"org_id": org, "name": "新建企业", "short_name": None, "health_score": 60},
        action="create",
    )
    assert changes["name"] == {"old": None, "new": "新建企业"}
    assert changes["health_score"] == {"old": None, "new": 60}
    assert "short_name" not in changes, "空值字段不进 create 快照"


def test_custom_masker_and_field_rule() -> None:
    local = HistoryRegistry()
    local.register("contract", [FieldRule("secret", mask=lambda value: f"len={len(str(value))}")])
    changes = local.diff(
        "contract",
        {"org_id": "o", "secret": "abcd"},
        {"org_id": "o", "secret": "abcdef"},
        action="update",
    )
    assert changes["secret"] == {"old": "len=4", "new": "len=6"}


def test_unknown_mask_rule_raises() -> None:
    local = HistoryRegistry()
    local.register("payment_plan", [FieldRule("account", mask="bogus")])
    with pytest.raises(AppError) as info:
        local.diff("payment_plan", {"account": "a"}, {"account": "b"}, action="update")
    assert info.value.code == "HISTORY_MASK_UNKNOWN"


def test_registry_describe_lists_all_objects() -> None:
    described = registry.describe()
    assert "health_score" in described["company"]
    assert len(described) == 8
