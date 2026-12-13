"""验收 2：业务更新抛异常回滚后，crm_change_log 中没有对应记录。

对应验收标准 2。两层验证：
1) 会话层：record_change 与业务 UPDATE 在同一事务，rollback 后两者都不落库；
2) HTTP 层：注入「历史已写入、业务未提交」的失败，接口返回 500 后查库没有新历史、业务字段也未变。
"""
from __future__ import annotations

from sqlalchemy import select
from sqlalchemy.orm import sessionmaker

from crm.companies.service import create_company
from crm.history.recorder import Actor, record_change
from crm.models.change_log import ChangeLog
from crm.models.company import Company
from tests.support import history_rows, principal, snapshot_of


def test_ac2_rollback_discards_business_write_and_history(session, engine, org_id, user_id) -> None:
    actor_principal = principal(org_id, user_id)
    company = create_company(
        session,
        principal=actor_principal,
        payload={"name": "回滚测试企业", "short_name": "回滚", "health_score": 60},
    )
    session.commit()
    company_id = company.id
    original_name = company.name

    before = snapshot_of(company)
    company.name = "不应保留的新名字"
    record_change(
        session,
        "company",
        company.id,
        "update",
        before,
        snapshot_of(company),
        Actor(id=user_id),
        reason="模拟业务失败前的历史写入",
    )
    session.flush()
    # 同一事务内历史行已可见（说明不是异步/独立事务）
    assert len(history_rows(session)) == 2

    session.rollback()  # 模拟业务抛异常后的回滚

    fresh = sessionmaker(bind=engine, expire_on_commit=False, future=True)()
    try:
        restored = fresh.get(Company, company_id)
        assert restored is not None
        assert restored.name == original_name, "业务字段必须回滚"
        rows = fresh.execute(select(ChangeLog)).scalars().all()
        assert [row.action for row in rows] == ["create"], "更新历史必须随业务一起回滚"
    finally:
        fresh.close()


def test_ac2_http_failure_after_history_write_leaves_no_row(client, headers, monkeypatch) -> None:
    created = client.post(
        "/api/crm/companies",
        json={"name": "接口回滚企业", "health_score": 60},
        headers=headers,
    )
    assert created.status_code == 201
    company_id = created.json()["data"]["id"]

    monkeypatch.setenv("CRM_FAIL_AFTER_HISTORY", "1")
    failed = client.patch(
        f"/api/crm/companies/{company_id}",
        json={"name": "不该出现的名字", "reason": "故障注入：历史写完后失败"},
        headers=headers,
    )
    assert failed.status_code == 500
    assert failed.json()["error"]["code"] == "SIMULATED_FAILURE"
    monkeypatch.delenv("CRM_FAIL_AFTER_HISTORY")

    detail = client.get(f"/api/crm/companies/{company_id}", headers=headers)
    assert detail.json()["data"]["name"] == "接口回滚企业"

    history = client.get(f"/api/crm/companies/{company_id}/history", headers=headers)
    items = history.json()["data"]["items"]
    assert [item["action"] for item in items] == ["create"]
    assert all(item["changes"].get("name", {}).get("new") != "不该出现的名字" for item in items)
