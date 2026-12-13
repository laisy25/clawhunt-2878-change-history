"""验收 3：只改 name 时，历史记录的 changes 只含 name 一个键。

对应验收标准 3。所有更新都走 crm.companies.service.update_company（与线上同一路径），
跟踪字段清单来自 crm/history/definitions.py 的注册表。
"""
from __future__ import annotations

from crm.companies.service import create_company, update_company
from crm.history.registry import registry
from tests.support import history_rows, principal, snapshot_of


def _seed_company(session, org_id, user_id):
    actor = principal(org_id, user_id)
    company = create_company(
        session,
        principal=actor,
        payload={
            "name": "原名企业",
            "short_name": "原简称",
            "uscc": "91110000MA00000001",
            "industry_code": "C39",
            "health_score": 60,
            "staff_size": 120,
        },
    )
    session.commit()
    return company, actor


def test_ac3_only_name_changed_records_single_key(session, org_id, user_id) -> None:
    company, actor = _seed_company(session, org_id, user_id)

    update_company(
        session,
        company=company,
        payload={"name": "改名后的企业"},
        principal=actor,
        reason="工商更名",
    )
    session.commit()

    updates = history_rows(session, action="update")
    assert len(updates) == 1
    changes = updates[0].changes
    assert set(changes.keys()) == {"name"}
    assert changes == {"name": {"old": "原名企业", "new": "改名后的企业"}}
    assert updates[0].reason == "工商更名"


def test_ac3_unchanged_fields_are_not_in_changes(session, org_id, user_id) -> None:
    """同时提交 name + 未变的 short_name，changes 里仍只有 name。"""
    company, actor = _seed_company(session, org_id, user_id)
    update_company(
        session,
        company=company,
        payload={"name": "二次更名", "short_name": "原简称"},
        principal=actor,
    )
    session.commit()

    changes = history_rows(session, action="update")[0].changes
    assert list(changes) == ["name"]


def test_ac3_no_effective_change_writes_no_history_row(session, org_id, user_id) -> None:
    company, actor = _seed_company(session, org_id, user_id)
    update_company(session, company=company, payload={"name": "原名企业"}, principal=actor)
    session.commit()

    assert history_rows(session, action="update") == []


def test_ac3_company_tracks_the_eight_spec_fields() -> None:
    assert registry.tracked_fields("company") == (
        "name",
        "short_name",
        "uscc",
        "industry_code",
        "lifecycle_status",
        "owner_user_id",
        "staff_size",
        "health_score",
    )
