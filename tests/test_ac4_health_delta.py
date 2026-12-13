"""验收 4：health_score 抖动阈值。

对应验收标准 4：60→65 不记录、60→72 记录。
阈值来自环境变量 CRM_HEALTH_LOG_MIN_DELTA（默认 10），每次调用实时读取，改环境变量立即生效。
"""
from __future__ import annotations

from crm.companies.service import create_company, update_company
from tests.support import history_rows, principal


def _company_at(session, org_id, user_id, health_score: int):
    actor = principal(org_id, user_id)
    company = create_company(
        session,
        principal=actor,
        payload={"name": "健康度测试企业", "health_score": health_score},
    )
    session.commit()
    return company, actor


def test_ac4_small_delta_not_recorded(session, org_id, user_id) -> None:
    company, actor = _company_at(session, org_id, user_id, 60)

    update_company(session, company=company, payload={"health_score": 65}, principal=actor)
    session.commit()

    assert history_rows(session, action="update") == [], "变化 5 < 阈值 10，不应产生历史行"
    assert company.health_score == 65, "业务字段本身仍要更新"


def test_ac4_large_delta_recorded(session, org_id, user_id) -> None:
    company, actor = _company_at(session, org_id, user_id, 60)

    update_company(session, company=company, payload={"health_score": 72}, principal=actor)
    session.commit()

    updates = history_rows(session, action="update")
    assert len(updates) == 1
    assert updates[0].changes == {"health_score": {"old": 60, "new": 72}}


def test_ac4_delta_equal_to_threshold_is_recorded(session, org_id, user_id) -> None:
    """口径：小于阈值才忽略，等于阈值要记。"""
    company, actor = _company_at(session, org_id, user_id, 60)

    update_company(session, company=company, payload={"health_score": 70}, principal=actor)
    session.commit()

    assert history_rows(session, action="update")[0].changes == {"health_score": {"old": 60, "new": 70}}


def test_ac4_small_delta_with_rename_records_only_name(session, org_id, user_id) -> None:
    company, actor = _company_at(session, org_id, user_id, 60)

    update_company(
        session,
        company=company,
        payload={"name": "健康度测试企业（新）", "health_score": 65},
        principal=actor,
    )
    session.commit()

    changes = history_rows(session, action="update")[0].changes
    assert list(changes) == ["name"], "抖动字段被阈值过滤，只有真实字段变化进 changes"


def test_ac4_threshold_is_configurable_by_env(session, org_id, user_id, monkeypatch) -> None:
    monkeypatch.setenv("CRM_HEALTH_LOG_MIN_DELTA", "3")
    company, actor = _company_at(session, org_id, user_id, 60)

    update_company(session, company=company, payload={"health_score": 65}, principal=actor)
    session.commit()

    updates = history_rows(session, action="update")
    assert len(updates) == 1
    assert updates[0].changes == {"health_score": {"old": 60, "new": 65}}


def test_ac4_invalid_threshold_fails_fast(monkeypatch) -> None:
    from app.core.envelope import AppError
    from app.core.settings import health_log_min_delta

    monkeypatch.setenv("CRM_HEALTH_LOG_MIN_DELTA", "not-a-number")
    try:
        health_log_min_delta()
    except AppError as exc:
        assert exc.status_code == 500 and exc.code == "CONFIG_INVALID"
    else:  # pragma: no cover
        raise AssertionError("非法阈值必须报配置错误")
