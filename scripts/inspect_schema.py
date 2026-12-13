#!/usr/bin/env python
"""打印数据库结构快照：迁移版本、列、索引、触发器、CHECK、当前账号 ACL。

用法：DATABASE_URL=... python scripts/inspect_schema.py
"""
from __future__ import annotations

import os
import sys

from sqlalchemy import create_engine, text


def _scalar(conn, sql: str, **params):
    return conn.execute(text(sql), params).scalar()


def main() -> int:
    url = (os.getenv("DATABASE_URL") or "").strip()
    if not url:
        print("DATABASE_URL 未设置", file=sys.stderr)
        return 2

    engine = create_engine(url, future=True)
    with engine.connect() as conn:
        version = _scalar(
            conn,
            "SELECT to_regclass('public.alembic_version') IS NOT NULL",
        )
        head = None
        if version:
            head = _scalar(conn, "SELECT version_num FROM alembic_version")

        pg_version = _scalar(conn, "SHOW server_version")
        print("== 连接 ==")
        print(f"PostgreSQL {pg_version}")
        print(f"当前数据库: {_scalar(conn, 'SELECT current_database()')}")
        print(f"当前账号: {_scalar(conn, 'SELECT current_user')}")
        print(f"alembic_version: {head or '(空)'}")

        exists = _scalar(conn, "SELECT to_regclass('public.crm_change_log') IS NOT NULL")
        print("\n== 表 crm_change_log ==")
        print(f"存在: {exists}")
        if exists:
            columns = conn.execute(
                text(
                    "SELECT column_name, data_type, is_nullable "
                    "FROM information_schema.columns "
                    "WHERE table_schema='public' AND table_name='crm_change_log' "
                    "ORDER BY ordinal_position"
                )
            ).all()
            print(f"列数: {len(columns)}")
            for name, dtype, nullable in columns:
                print(f"  - {name}: {dtype}{'' if nullable == 'YES' else ' NOT NULL'}")

            indexes = conn.execute(
                text(
                    "SELECT indexname, indexdef FROM pg_indexes "
                    "WHERE schemaname='public' AND tablename='crm_change_log' ORDER BY indexname"
                )
            ).all()
            print("索引:")
            for name, definition in indexes:
                print(f"  - {name}: {definition.split(' USING ')[-1]}")

            triggers = conn.execute(
                text(
                    "SELECT tgname, pg_get_triggerdef(oid) FROM pg_trigger "
                    "WHERE tgrelid='crm_change_log'::regclass AND NOT tgisinternal ORDER BY tgname"
                )
            ).all()
            print(f"触发器 ({len(triggers)}):")
            for name, definition in triggers:
                print(f"  - {name}: {definition.split(' ON ')[0]} ON crm_change_log")

            checks = conn.execute(
                text(
                    "SELECT conname FROM pg_constraint "
                    "WHERE conrelid='crm_change_log'::regclass AND contype='c' ORDER BY conname"
                )
            ).scalars()
            print("CHECK 约束:", ", ".join(checks))

            acl = conn.execute(
                text(
                    "SELECT has_table_privilege(current_user, 'crm_change_log', 'SELECT'), "
                    "has_table_privilege(current_user, 'crm_change_log', 'INSERT'), "
                    "has_table_privilege(current_user, 'crm_change_log', 'UPDATE'), "
                    "has_table_privilege(current_user, 'crm_change_log', 'DELETE'), "
                    "has_table_privilege(current_user, 'crm_change_log', 'TRUNCATE')"
                )
            ).one()
            print(
                "当前账号表权限: "
                f"SELECT={acl[0]} INSERT={acl[1]} UPDATE={acl[2]} DELETE={acl[3]} TRUNCATE={acl[4]}"
            )
            print(f"历史行数: {_scalar(conn, 'SELECT count(*) FROM crm_change_log')}")

        company_exists = _scalar(conn, "SELECT to_regclass('public.crm_company') IS NOT NULL")
        print("\n== 表 crm_company ==")
        print(f"存在: {company_exists}")
        if company_exists:
            print(f"企业数: {_scalar(conn, 'SELECT count(*) FROM crm_company')}")

        function_exists = _scalar(
            conn,
            "SELECT count(*) FROM pg_proc WHERE proname = 'crm_change_log_reject_mutation'",
        )
        print(f"\n触发器函数 crm_change_log_reject_mutation: {'存在' if function_exists else '不存在'}")

    engine.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
