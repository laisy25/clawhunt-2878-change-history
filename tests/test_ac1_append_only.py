"""验收 1：crm_change_log 只追加 —— UPDATE / DELETE 被触发器拒绝。

对应验收标准 1：对 crm_change_log 执行 UPDATE 或 DELETE 被触发器拒绝（测试断言）。
额外覆盖：TRUNCATE、零行 UPDATE（语句级触发器），以及应用角色在 ACL 层没有 UPDATE/DELETE 权限。
"""
from __future__ import annotations

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError

from crm.companies.service import create_company
from tests.support import history_rows, principal

APP_ROLE = "crm_app_append_only_probe"


def _seed(session, org_id):
    company = create_company(
        session,
        principal=principal(org_id),
        payload={"name": "只追加测试企业", "health_score": 60},
    )
    session.commit()
    return company


def test_ac1_update_is_rejected_by_trigger(session, org_id) -> None:
    _seed(session, org_id)
    row = history_rows(session)[0]

    with pytest.raises(DBAPIError) as info:
        session.execute(
            text("UPDATE crm_change_log SET reason = 'tampered' WHERE id = :id"),
            {"id": row.id},
        )

    origin = info.value.orig
    assert origin.sqlstate == "42501", "应返回 insufficient_privilege（42501）"
    assert "append-only" in str(origin)
    session.rollback()


def test_ac1_delete_is_rejected_by_trigger(session, org_id) -> None:
    _seed(session, org_id)
    row = history_rows(session)[0]

    with pytest.raises(DBAPIError) as info:
        session.execute(text("DELETE FROM crm_change_log WHERE id = :id"), {"id": row.id})

    assert info.value.orig.sqlstate == "42501"
    assert "append-only" in str(info.value.orig)
    session.rollback()


def test_ac1_truncate_is_rejected_by_trigger(session, org_id) -> None:
    _seed(session, org_id)

    with pytest.raises(DBAPIError) as info:
        session.execute(text("TRUNCATE TABLE crm_change_log"))

    assert info.value.orig.sqlstate == "42501"
    assert "append-only" in str(info.value.orig)
    session.rollback()


def test_ac1_update_matching_zero_rows_is_still_rejected(session, org_id) -> None:
    """语句级触发器：即使 WHERE 命中 0 行，也不允许发出 UPDATE。"""
    _seed(session, org_id)

    with pytest.raises(DBAPIError) as info:
        session.execute(text("UPDATE crm_change_log SET reason = 'x' WHERE false"))

    assert info.value.orig.sqlstate == "42501"
    session.rollback()


def test_ac1_upsert_on_conflict_do_update_is_rejected(session, org_id) -> None:
    """INSERT ... ON CONFLICT DO UPDATE 也不能成为改写历史的旁路。"""
    _seed(session, org_id)
    row = history_rows(session)[0]
    session.commit()

    with pytest.raises(DBAPIError) as info:
        session.execute(
            text(
                "INSERT INTO crm_change_log "
                "(id, org_id, object_type, object_id, action, changes, actor_type, reason) "
                "VALUES (:id, :org, 'company', :oid, 'update', '{}'::jsonb, 'system', 'overwritten') "
                "ON CONFLICT (id) DO UPDATE SET reason = EXCLUDED.reason"
            ),
            {"id": row.id, "org": row.org_id, "oid": row.object_id},
        )

    assert info.value.orig.sqlstate == "42501"
    assert "append-only" in str(info.value.orig)
    session.rollback()


def test_ac1_app_role_has_no_update_delete_privilege(engine) -> None:
    """数据库层第二道防线：给应用角色只授 SELECT/INSERT，UPDATE/DELETE 在 ACL 就被拒。"""
    with engine.connect() as conn:
        is_superuser = conn.execute(
            text("SELECT rolsuper FROM pg_roles WHERE rolname = current_user")
        ).scalar()
    if not is_superuser:
        pytest.skip("需要超级用户才能创建探针角色")

    try:
        with engine.begin() as conn:
            conn.execute(text(f"DROP ROLE IF EXISTS {APP_ROLE}"))
            conn.execute(text(f"CREATE ROLE {APP_ROLE} NOLOGIN"))
            conn.execute(text(f"GRANT SELECT, INSERT ON TABLE crm_change_log TO {APP_ROLE}"))

        with engine.connect() as conn:
            update_ok = conn.execute(
                text(f"SELECT has_table_privilege('{APP_ROLE}', 'crm_change_log', 'UPDATE')")
            ).scalar()
            delete_ok = conn.execute(
                text(f"SELECT has_table_privilege('{APP_ROLE}', 'crm_change_log', 'DELETE')")
            ).scalar()
            insert_ok = conn.execute(
                text(f"SELECT has_table_privilege('{APP_ROLE}', 'crm_change_log', 'INSERT')")
            ).scalar()
            assert update_ok is False
            assert delete_ok is False
            assert insert_ok is True

            conn.execute(text(f"SET ROLE {APP_ROLE}"))
            with pytest.raises(DBAPIError) as info:
                conn.execute(text("UPDATE crm_change_log SET reason = 'x'"))
            conn.rollback()

        assert info.value.orig.sqlstate == "42501"
        assert "permission denied" in str(info.value.orig).lower()
    finally:
        with engine.begin() as conn:
            conn.execute(text(f"DROP OWNED BY {APP_ROLE}"))
            conn.execute(text(f"DROP ROLE IF EXISTS {APP_ROLE}"))
