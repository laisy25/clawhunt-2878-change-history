"""迁移产物自检：列、索引、CHECK、触发器都必须由 Alembic 迁移建出来。"""
from __future__ import annotations

from sqlalchemy import text


def _columns(engine, table: str) -> dict[str, str]:
    with engine.connect() as conn:
        rows = conn.execute(
            text(
                "SELECT column_name, data_type FROM information_schema.columns "
                "WHERE table_schema = 'public' AND table_name = :table"
            ),
            {"table": table},
        ).all()
    return {name: dtype for name, dtype in rows}


def test_change_log_has_the_thirteen_spec_columns(engine) -> None:
    columns = _columns(engine, "crm_change_log")
    assert list(columns) and set(columns) == {
        "id",
        "org_id",
        "site_id",
        "object_type",
        "object_id",
        "action",
        "changes",
        "actor_id",
        "actor_type",
        "request_id",
        "operation_id",
        "reason",
        "created_at",
    }
    assert columns["changes"] == "jsonb"


def test_company_table_has_tracked_and_lineage_columns(engine) -> None:
    columns = _columns(engine, "crm_company")
    assert {
        "id",
        "org_id",
        "site_id",
        "name",
        "short_name",
        "uscc",
        "industry_code",
        "lifecycle_status",
        "owner_user_id",
        "staff_size",
        "health_score",
        "merged_into_id",
        "merged_at",
        "created_at",
        "created_by",
        "updated_at",
        "deleted_at",
    } <= set(columns)


def test_object_time_index_is_descending(engine) -> None:
    with engine.connect() as conn:
        indexdef = conn.execute(
            text("SELECT indexdef FROM pg_indexes WHERE indexname = 'ix_crm_change_log_object_time'")
        ).scalar()
    assert indexdef is not None
    assert "(org_id, object_type, object_id, created_at DESC)" in indexdef


def test_triggers_for_append_only_exist(engine) -> None:
    with engine.connect() as conn:
        triggers = dict(
            conn.execute(
                text(
                    "SELECT tgname, pg_get_triggerdef(oid) FROM pg_trigger "
                    "WHERE tgrelid = 'crm_change_log'::regclass AND NOT tgisinternal"
                )
            ).all()
        )
    assert set(triggers) == {
        "trg_crm_change_log_no_update",
        "trg_crm_change_log_no_delete",
        "trg_crm_change_log_no_truncate",
    }
    for definition in triggers.values():
        assert "BEFORE" in definition


def test_check_constraints_reject_unknown_enum_values(engine) -> None:
    with engine.connect() as conn:
        names = {
            row[0]
            for row in conn.execute(
                text(
                    "SELECT conname FROM pg_constraint "
                    "WHERE conrelid = 'crm_change_log'::regclass AND contype = 'c'"
                )
            ).all()
        }
    assert {
        "ck_crm_change_log_object_type",
        "ck_crm_change_log_action",
        "ck_crm_change_log_actor_type",
        "ck_crm_change_log_changes_is_object",
    } <= names


def test_invalid_action_is_rejected_by_check_constraint(session) -> None:
    import uuid

    from sqlalchemy import text as sql_text
    from sqlalchemy.exc import IntegrityError

    try:
        session.execute(
            sql_text(
                "INSERT INTO crm_change_log (id, org_id, object_type, object_id, action, changes, actor_type, created_at) "
                "VALUES (:id, :org, 'company', :oid, 'hacked', '{}'::jsonb, 'system', now())"
            ),
            {"id": uuid.uuid4(), "org": uuid.uuid4(), "oid": uuid.uuid4()},
        )
        session.flush()
    except IntegrityError as exc:
        assert exc.orig.sqlstate == "23514"
        session.rollback()
    else:  # pragma: no cover
        raise AssertionError("非法 action 必须被 CHECK 约束拒绝")
