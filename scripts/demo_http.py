#!/usr/bin/env python
"""HTTP 演示：真实 uvicorn 进程内服务 + 真实 PostgreSQL 16 + Alembic 迁移。

用法：
    DATABASE_URL=postgresql+psycopg://... python scripts/demo_http.py --reset

输出是一份可复核的请求/响应记录（标准输出），由 scripts/run_evidence.ps1 收进 evidence/http_demo.log。
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

DROP_STATEMENTS = (
    "DROP TABLE IF EXISTS crm_change_log CASCADE",
    "DROP TABLE IF EXISTS crm_company CASCADE",
    "DROP TABLE IF EXISTS alembic_version",
    "DROP FUNCTION IF EXISTS crm_change_log_reject_mutation() CASCADE",
)


def reset_database() -> None:
    from alembic import command
    from alembic.config import Config
    from sqlalchemy import create_engine, text

    url = os.environ["DATABASE_URL"]
    engine = create_engine(url, future=True)
    with engine.begin() as conn:
        for statement in DROP_STATEMENTS:
            conn.execute(text(statement))
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "migrations"))
    config.set_main_option("sqlalchemy.url", url)
    command.upgrade(config, "head")
    engine.dispose()


def pg_version() -> str:
    from sqlalchemy import create_engine, text

    engine = create_engine(os.environ["DATABASE_URL"], future=True)
    with engine.connect() as conn:
        version = conn.execute(text("SHOW server_version")).scalar()
        database = conn.execute(text("SELECT current_database()")).scalar()
    engine.dispose()
    return f"PostgreSQL {version} / {database}"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--reset", action="store_true", help="先清库并重新 alembic upgrade head")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=0, help="0 表示随机空闲端口")
    args = parser.parse_args()

    if not (os.getenv("DATABASE_URL") or "").strip():
        print("DATABASE_URL 未设置", file=sys.stderr)
        return 2

    os.environ.setdefault("APP_ENV", "test")
    if args.reset:
        reset_database()

    import uvicorn

    config = uvicorn.Config("app.main:app", host=args.host, port=args.port, log_level="warning")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 15
    while not server.started and time.time() < deadline:
        time.sleep(0.05)
    if not server.started:
        print("uvicorn 启动超时", file=sys.stderr)
        return 3

    port = server.servers[0].sockets[0].getsockname()[1]
    base = f"http://{args.host}:{port}"

    user_id = uuid.uuid4()
    org_id = uuid.uuid4()
    site_id = uuid.uuid4()
    read_write = {
        "X-User-Id": str(user_id),
        "X-Org-Id": str(org_id),
        "X-Site-Id": str(site_id),
        "X-Permissions": "crm.company.read,crm.company.write",
    }
    read_only = {**read_write, "X-Permissions": "crm.company.read"}
    write_only = {**read_write, "X-Permissions": "crm.company.write"}

    failures: list[str] = []

    def call(client: httpx.Client, method: str, path: str, *, headers=None, body=None, expect: int, note: str):
        response = client.request(method, base + path, headers=headers, json=body)
        if response.status_code != expect:
            failures.append(f"{method} {path} -> {response.status_code}（期望 {expect}）")
        print(f"\n[{note}] {method} {path}")
        print(f"  -> {response.status_code} {response.headers.get('content-type', '')}")
        print(f"  X-Request-Id: {response.headers.get('x-request-id')}")
        payload = response.json()
        if payload.get("success"):
            data = payload["data"]
            if "items" in data:
                print(
                    f"  items={len(data['items'])} limit={data.get('limit')} "
                    f"has_more={data.get('has_more')} next_cursor={'有' if data.get('next_cursor') else 'None'}"
                )
                for item in data["items"][:3]:
                    print(
                        "   - "
                        + json.dumps(
                            {
                                "object_id": item["object_id"],
                                "action": item["action"],
                                "changes": item["changes"],
                                "actor_type": item["actor_type"],
                                "request_id": item["request_id"],
                                "operation_id": item["operation_id"],
                            },
                            ensure_ascii=False,
                        )
                    )
            else:
                print("  data=" + json.dumps(data, ensure_ascii=False)[:600])
        else:
            print("  error=" + json.dumps(payload["error"], ensure_ascii=False)[:600])
        return response

    # trust_env=False：不读 *_PROXY/NO_PROXY，避免环境里的代理变量干扰回环请求。
    with httpx.Client(timeout=20.0, trust_env=False) as client:
        print("=" * 78)
        print("CRM 通用变更历史 · HTTP 演示")
        print(f"时间：{datetime.now().astimezone().isoformat(timespec='seconds')}")
        print(f"数据库：{pg_version()}")
        print(f"服务：uvicorn {base}（仅回环地址，演示用）")
        print("=" * 78)

        print("\n0) 准备数据：建 A/B 两家企业 → 改 A 名称 → A 健康度 60→65（抖动，不记） → 65→78（记录）")
        company_a = call(
            client, "POST", "/api/crm/companies", headers=read_write,
            body={"name": "演示企业A", "short_name": "A", "health_score": 60, "reason": "建档"},
            expect=201, note="建企业A",
        ).json()["data"]
        company_b = call(
            client, "POST", "/api/crm/companies", headers=read_write,
            body={"name": "演示企业B", "short_name": "B", "health_score": 55, "reason": "建档"},
            expect=201, note="建企业B",
        ).json()["data"]
        a_id, b_id = company_a["id"], company_b["id"]

        call(
            client, "PATCH", f"/api/crm/companies/{a_id}", headers=read_write,
            body={"name": "演示企业A（更名）", "reason": "工商更名"}, expect=200, note="只改 name",
        )
        call(
            client, "PATCH", f"/api/crm/companies/{a_id}", headers=read_write,
            body={"health_score": 65, "reason": "每日体检 60→65"}, expect=200, note="健康度 60→65（不记录）",
        )
        call(
            client, "PATCH", f"/api/crm/companies/{a_id}", headers=read_write,
            body={"health_score": 78, "reason": "每日体检 65→78"}, expect=200, note="健康度 65→78（记录）",
        )
        call(
            client, "POST", f"/api/crm/companies/{a_id}/status", headers=read_write,
            body={"lifecycle_status": "active", "reason": "签约入驻"}, expect=200, note="生命周期流转",
        )
        merged = call(
            client, "POST", f"/api/crm/companies/{b_id}/merge", headers=read_write,
            body={"target_company_id": a_id, "reason": "同业整合"}, expect=200, note="B 并入 A",
        ).json()["data"]
        print(f"  operation_id（两条 merge 历史共用）= {merged['operation_id']}")

        print("\n1) 默认翻页（limit 默认 20）")
        page = call(
            client, "GET", f"/api/crm/companies/{a_id}/history", headers=read_only,
            expect=200, note="默认翻页",
        ).json()["data"]
        print(f"  确认没有 60→65 的历史行：" +
              ("是" if all(
                  item["changes"].get("health_score", {}).get("new") != 65 for item in page["items"]
              ) else "否"))

        print("\n2) 游标翻页（limit=2，连续两页）")
        first = call(
            client, "GET", f"/api/crm/companies/{a_id}/history?limit=2", headers=read_only,
            expect=200, note="第 1 页",
        ).json()["data"]
        cursor = first["next_cursor"]
        print(f"  next_cursor={cursor}")
        call(
            client, "GET", f"/api/crm/companies/{a_id}/history?limit=2&cursor={cursor}", headers=read_only,
            expect=200, note="第 2 页（跟随游标）",
        )

        print("\n3) include_merged：把已并入的 B 的历史一起返回")
        call(
            client, "GET", f"/api/crm/companies/{a_id}/history?include_merged=false", headers=read_only,
            expect=200, note="include_merged=false",
        )
        call(
            client, "GET", f"/api/crm/companies/{a_id}/history?include_merged=true", headers=read_only,
            expect=200, note="include_merged=true",
        )

        print("\n4) 故障注入：历史已写入、业务未提交时失败 → 接口 500，库里没有新历史")
        before_count = len(
            client.get(f"{base}/api/crm/companies/{a_id}/history?limit=100", headers=read_only).json()["data"]["items"]
        )
        os.environ["CRM_FAIL_AFTER_HISTORY"] = "1"
        call(
            client, "PATCH", f"/api/crm/companies/{a_id}", headers=read_write,
            body={"name": "回滚掉的名字", "reason": "故障注入演示"}, expect=500, note="注入失败",
        )
        os.environ.pop("CRM_FAIL_AFTER_HISTORY", None)
        after = client.get(f"{base}/api/crm/companies/{a_id}/history?limit=100", headers=read_only).json()["data"]
        detail = client.get(f"{base}/api/crm/companies/{a_id}", headers=read_only).json()["data"]
        print(f"  历史条数 before={before_count} after={len(after['items'])}；企业名={detail['name']!r}")

        print("\n5) 权限 / 参数错误（统一信封）")
        call(
            client, "GET", f"/api/crm/companies/{a_id}/history", headers=write_only,
            expect=403, note="缺少 crm.company.read",
        )
        response = client.get(f"{base}/api/crm/companies/{a_id}/history")
        print(f"\n[无身份] GET /api/crm/companies/{a_id}/history\n  -> {response.status_code}")
        print("  error=" + json.dumps(response.json()["error"], ensure_ascii=False))
        if response.status_code != 401:
            failures.append("缺少身份应返回 401")
        call(
            client, "GET", f"/api/crm/companies/{a_id}/history?limit=101", headers=read_only,
            expect=422, note="limit 超过 100",
        )
        call(
            client, "GET", f"/api/crm/companies/{a_id}/history?cursor=broken", headers=read_only,
            expect=422, note="非法游标",
        )

        print("\n6) 直接 UPDATE 历史表：被触发器拒绝（与测试同一防线）")
        from sqlalchemy import create_engine, text
        from sqlalchemy.exc import DBAPIError

        engine = create_engine(os.environ["DATABASE_URL"], future=True)
        with engine.connect() as conn:
            try:
                conn.execute(text("UPDATE crm_change_log SET reason = 'tamper'"))
            except DBAPIError as exc:
                print(f"  sqlstate={exc.orig.sqlstate} message={str(exc.orig).strip().splitlines()[0]}")
                if exc.orig.sqlstate != "42501":
                    failures.append("UPDATE 历史表未被触发器拒绝")
            else:
                failures.append("UPDATE 历史表居然成功了")
            conn.rollback()
        engine.dispose()

    server.should_exit = True
    thread.join(timeout=10)

    print("\n" + "=" * 78)
    if failures:
        print("演示中发现异常：")
        for failure in failures:
            print(f"  - {failure}")
        return 1
    print("演示完成：所有预期状态码均符合。")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
