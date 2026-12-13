"""企业接入：创建 / 更新 / 删除 / 恢复 / 生命周期流转 / 合并都要写历史。"""
from __future__ import annotations

from crm.companies.service import (
    change_lifecycle_status,
    create_company,
    delete_company,
    merge_company,
    restore_company,
    update_company,
)
from crm.models.enums import Action
from tests.support import history_rows, principal


def _create(session, org_id, user_id, name="生命周期测试企业", **extra):
    actor = principal(org_id, user_id)
    company = create_company(
        session,
        principal=actor,
        payload={"name": name, "health_score": 60, "short_name": "简称", **extra},
    )
    session.commit()
    return company, actor


def test_create_records_snapshot(session, org_id, user_id) -> None:
    company, _ = _create(session, org_id, user_id)

    rows = history_rows(session, action="create")
    assert len(rows) == 1
    row = rows[0]
    assert row.object_type == "company"
    assert row.object_id == company.id
    assert row.actor_id == user_id
    assert row.actor_type == "user"
    assert set(row.changes) == {"name", "short_name", "health_score", "lifecycle_status"}
    assert row.changes["name"] == {"old": None, "new": "生命周期测试企业"}
    assert row.changes["health_score"] == {"old": None, "new": 60}


def test_update_records_before_and_after(session, org_id, user_id) -> None:
    company, actor = _create(session, org_id, user_id)

    update_company(session, company=company, payload={"staff_size": 80}, principal=actor, reason="补充人数")
    session.commit()

    row = history_rows(session, action="update")[0]
    assert row.changes == {"staff_size": {"old": None, "new": 80}}
    assert row.reason == "补充人数"


def test_delete_and_restore_are_recorded(session, org_id, user_id) -> None:
    company, actor = _create(session, org_id, user_id)

    delete_company(session, company=company, principal=actor, reason="客户注销")
    session.commit()
    delete_row = history_rows(session, action="delete")[0]
    assert delete_row.changes == {}
    assert delete_row.reason == "客户注销"
    assert company.deleted_at is not None

    restore_company(session, company=company, principal=actor, reason="误删恢复")
    session.commit()
    restore_row = history_rows(session, action="restore")[0]
    assert restore_row.changes == {}
    assert company.deleted_at is None


def test_status_change_records_only_status_field(session, org_id, user_id) -> None:
    company, actor = _create(session, org_id, user_id)

    change_lifecycle_status(
        session, company=company, lifecycle_status="active", principal=actor, reason="签约入驻"
    )
    session.commit()

    row = history_rows(session, action="status_change")[0]
    assert row.changes == {"lifecycle_status": {"old": "prospect", "new": "active"}}


def test_merge_records_two_rows_sharing_operation_id(session, org_id, user_id) -> None:
    source, actor = _create(session, org_id, user_id, name="被并企业")
    target, _ = _create(session, org_id, user_id, name="存续企业")

    merged_source, merged_target, operation_id = merge_company(
        session, source=source, target=target, principal=actor, reason="同业整合"
    )
    session.commit()

    rows = history_rows(session, action="merge")
    assert len(rows) == 2
    assert {row.object_id for row in rows} == {source.id, target.id}
    assert {row.operation_id for row in rows} == {operation_id}
    assert merged_source.merged_into_id == target.id
    assert merged_source.deleted_at is not None
    assert merged_target.deleted_at is None
    assert all(row.reason == "同业整合" for row in rows)


def test_merge_rejects_self_and_double_merge(session, org_id, user_id) -> None:
    from app.core.envelope import AppError

    source, actor = _create(session, org_id, user_id, name="待并企业")
    target, _ = _create(session, org_id, user_id, name="目标企业")

    try:
        merge_company(session, source=source, target=source, principal=actor)
    except AppError as exc:
        assert exc.code == "COMPANY_MERGE_SELF" and exc.status_code == 409
    else:  # pragma: no cover
        raise AssertionError("自并必须 409")

    merge_company(session, source=source, target=target, principal=actor)
    session.commit()
    try:
        merge_company(session, source=source, target=target, principal=actor)
    except AppError as exc:
        assert exc.code == "COMPANY_ALREADY_MERGED"
    else:  # pragma: no cover
        raise AssertionError("重复并必须 409")


def test_request_id_is_stored_for_traceability(session, org_id, user_id) -> None:
    actor = principal(org_id, user_id, request_id="req-trace-42")
    company = create_company(session, principal=actor, payload={"name": "链路追踪企业"})
    session.commit()

    assert history_rows(session, action=Action.CREATE.value)[0].request_id == "req-trace-42"


def test_restore_rejects_merged_source(session, org_id, user_id) -> None:
    """merge 用 deleted_at 表达删除；恢复会把 merged_into_id 留在主档上，必须 409。"""
    from app.core.envelope import AppError

    source, actor = _create(session, org_id, user_id, name="被并后不可恢复")
    target, _ = _create(session, org_id, user_id, name="存续目标")
    merge_company(session, source=source, target=target, principal=actor)
    session.commit()

    try:
        restore_company(session, company=source, principal=actor)
    except AppError as exc:
        assert exc.code == "INVALID_STATE" and exc.status_code == 409
    else:  # pragma: no cover
        raise AssertionError("已并入的企业不能恢复")

    assert source.merged_into_id == target.id
    assert source.deleted_at is not None


def test_merge_rejects_deleted_source(session, org_id, user_id) -> None:
    from app.core.envelope import AppError

    source, actor = _create(session, org_id, user_id, name="已删除源企业")
    target, _ = _create(session, org_id, user_id, name="合并目标企业")
    delete_company(session, company=source, principal=actor, reason="先删除")
    session.commit()

    try:
        merge_company(session, source=source, target=target, principal=actor)
    except AppError as exc:
        assert exc.code == "INVALID_STATE" and exc.status_code == 409
    else:  # pragma: no cover
        raise AssertionError("已删除企业不能作为合并源")

    assert source.merged_into_id is None


def test_long_request_id_is_capped_at_column_width(session, org_id, user_id) -> None:
    """直调写入函数时也不能把超长 request_id 写进 varchar(64)。"""
    actor = principal(org_id, user_id, request_id="x" * 120)
    company = create_company(session, principal=actor, payload={"name": "长链路直调企业"})
    session.commit()

    row = history_rows(session, action="create")[0]
    assert row.request_id == "x" * 64
    assert row.object_id == company.id


def test_all_eight_object_types_are_registered() -> None:
    from crm.history.registry import registry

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
