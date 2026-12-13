"""crm_change_log（通用变更历史，只追加）+ crm_company（企业对象最小主档）

Revision ID: 20261213_0001
Revises:
Create Date: 2026-12-13
"""
from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "20261213_0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OBJECT_TYPES = ("company", "contact", "membership", "interaction", "lead", "opportunity", "contract", "payment_plan")
ACTIONS = ("create", "update", "delete", "restore", "merge", "split", "status_change", "event")
ACTOR_TYPES = ("user", "service", "system")

APPEND_ONLY_FUNCTION = """
CREATE OR REPLACE FUNCTION crm_change_log_reject_mutation() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'crm_change_log is append-only: % is rejected', TG_OP
        USING ERRCODE = '42501',
              HINT = 'Append a compensating record instead of updating or deleting history.';
END;
$$;
"""


def _quote(values: Sequence[str]) -> str:
    return ", ".join(f"'{value}'" for value in values)


def upgrade() -> None:
    # ── 企业对象（本单接入的最小主档） ────────────────────────────────────
    op.create_table(
        "crm_company",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("site_id", sa.Uuid(), nullable=True),
        sa.Column("name", sa.String(length=200), nullable=False),
        sa.Column("short_name", sa.String(length=100), nullable=True),
        sa.Column("uscc", sa.String(length=18), nullable=True),
        sa.Column("industry_code", sa.String(length=20), nullable=True),
        sa.Column("lifecycle_status", sa.String(length=32), nullable=False, server_default="prospect"),
        sa.Column("owner_user_id", sa.Uuid(), nullable=True),
        sa.Column("staff_size", sa.Integer(), nullable=True),
        sa.Column("health_score", sa.Integer(), nullable=True),
        sa.Column("merged_into_id", sa.Uuid(), nullable=True),
        sa.Column("merged_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("created_by", sa.Uuid(), nullable=True),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.ForeignKeyConstraint(["merged_into_id"], ["crm_company.id"], name="fk_crm_company_merged_into"),
        sa.PrimaryKeyConstraint("id"),
    )
    op.create_index("ix_crm_company_org_id", "crm_company", ["org_id"])
    op.create_index("ix_crm_company_site_id", "crm_company", ["site_id"])
    op.create_index("ix_crm_company_uscc", "crm_company", ["uscc"])
    op.create_index("ix_crm_company_owner_user_id", "crm_company", ["owner_user_id"])
    op.create_index("ix_crm_company_merged_into_id", "crm_company", ["merged_into_id"])
    op.create_index("ix_crm_company_deleted_at", "crm_company", ["deleted_at"])

    # ── 变更历史（只追加） ────────────────────────────────────────────────
    op.create_table(
        "crm_change_log",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("org_id", sa.Uuid(), nullable=False),
        sa.Column("site_id", sa.Uuid(), nullable=True),
        sa.Column("object_type", sa.String(length=32), nullable=False),
        sa.Column("object_id", sa.Uuid(), nullable=False),
        sa.Column("action", sa.String(length=32), nullable=False),
        sa.Column(
            "changes",
            postgresql.JSONB(astext_type=sa.Text()),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
        sa.Column("actor_id", sa.Uuid(), nullable=True),
        sa.Column("actor_type", sa.String(length=16), nullable=False),
        sa.Column("request_id", sa.String(length=64), nullable=True),
        sa.Column("operation_id", sa.Uuid(), nullable=True),
        sa.Column("reason", sa.Text(), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.text("now()")),
        sa.CheckConstraint(f"object_type IN ({_quote(OBJECT_TYPES)})", name="ck_crm_change_log_object_type"),
        sa.CheckConstraint(f"action IN ({_quote(ACTIONS)})", name="ck_crm_change_log_action"),
        sa.CheckConstraint(f"actor_type IN ({_quote(ACTOR_TYPES)})", name="ck_crm_change_log_actor_type"),
        sa.CheckConstraint("jsonb_typeof(changes) = 'object'", name="ck_crm_change_log_changes_is_object"),
        sa.PrimaryKeyConstraint("id"),
    )
    # 查询主路径：某租户某对象的最近变更。
    op.execute(
        "CREATE INDEX ix_crm_change_log_object_time "
        "ON crm_change_log (org_id, object_type, object_id, created_at DESC)"
    )
    op.create_index("ix_crm_change_log_operation_id", "crm_change_log", ["operation_id"])

    op.execute(
        "COMMENT ON TABLE crm_change_log IS "
        "'CRM 通用变更历史，只追加：触发器拒绝 UPDATE/DELETE/TRUNCATE；changes={字段:{old,new}}'"
    )

    # ── 只追加防线 1：触发器（应用账号/owner 都拦得住） ───────────────────
    op.execute(APPEND_ONLY_FUNCTION)
    for operation in ("UPDATE", "DELETE", "TRUNCATE"):
        op.execute(
            f"CREATE TRIGGER trg_crm_change_log_no_{operation.lower()} "
            f"BEFORE {operation} ON crm_change_log "
            "FOR EACH STATEMENT EXECUTE FUNCTION crm_change_log_reject_mutation()"
        )

    # ── 只追加防线 2：表级授权（PUBLIC 一律无 DML 权限） ───────────────────
    # 真实环境再按 scripts/harden_append_only.sql 给应用角色只授 SELECT/INSERT。
    op.execute("REVOKE UPDATE, DELETE, TRUNCATE, REFERENCES, TRIGGER ON TABLE crm_change_log FROM PUBLIC")


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS trg_crm_change_log_no_update ON crm_change_log")
    op.execute("DROP TRIGGER IF EXISTS trg_crm_change_log_no_delete ON crm_change_log")
    op.execute("DROP TRIGGER IF EXISTS trg_crm_change_log_no_truncate ON crm_change_log")
    op.execute("DROP FUNCTION IF EXISTS crm_change_log_reject_mutation()")
    op.drop_index("ix_crm_change_log_operation_id", table_name="crm_change_log")
    op.execute("DROP INDEX IF EXISTS ix_crm_change_log_object_time")
    op.drop_table("crm_change_log")

    op.drop_index("ix_crm_company_deleted_at", table_name="crm_company")
    op.drop_index("ix_crm_company_merged_into_id", table_name="crm_company")
    op.drop_index("ix_crm_company_owner_user_id", table_name="crm_company")
    op.drop_index("ix_crm_company_uscc", table_name="crm_company")
    op.drop_index("ix_crm_company_site_id", table_name="crm_company")
    op.drop_index("ix_crm_company_org_id", table_name="crm_company")
    op.drop_table("crm_company")
