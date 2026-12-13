"""测试夹具：真实 PostgreSQL 16 + Alembic 迁移建出来的库。

刻意不用 Base.metadata.create_all —— 触发器、CHECK、索引都是迁移的一部分，
测试必须跑在「迁移跑出来的库」上，验收项 1 才有意义。
"""
from __future__ import annotations

import os
import uuid
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from fastapi.testclient import TestClient
from sqlalchemy import create_engine, text
from sqlalchemy.orm import Session, sessionmaker

ROOT = Path(__file__).resolve().parents[1]
TEST_URL = (os.getenv("TEST_DATABASE_URL") or os.getenv("DATABASE_URL") or "").strip()
if TEST_URL:
    os.environ["DATABASE_URL"] = TEST_URL

from app.core.db import get_session  # noqa: E402
from app.main import app  # noqa: E402

DROP_STATEMENTS = (
    "DROP TABLE IF EXISTS crm_change_log CASCADE",
    "DROP TABLE IF EXISTS crm_company CASCADE",
    "DROP TABLE IF EXISTS alembic_version",
    "DROP FUNCTION IF EXISTS crm_change_log_reject_mutation() CASCADE",
)


def _alembic_config(url: str) -> Config:
    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "migrations"))
    config.set_main_option("sqlalchemy.url", url)
    return config


@pytest.fixture(scope="session")
def engine():
    if not TEST_URL:
        pytest.skip("需要 TEST_DATABASE_URL 或 DATABASE_URL 指向 PostgreSQL 16")
    eng = create_engine(TEST_URL, future=True)
    with eng.begin() as conn:
        for statement in DROP_STATEMENTS:
            conn.execute(text(statement))
    command.upgrade(_alembic_config(TEST_URL), "head")
    yield eng
    eng.dispose()


def reset_tables(engine) -> None:
    """清空业务数据；历史表只追加，清理时必须由管理员显式关掉触发器。"""
    with engine.begin() as conn:
        conn.execute(text("ALTER TABLE crm_change_log DISABLE TRIGGER USER"))
        conn.execute(text("TRUNCATE TABLE crm_change_log, crm_company CASCADE"))
        conn.execute(text("ALTER TABLE crm_change_log ENABLE TRIGGER USER"))


@pytest.fixture()
def session(engine) -> Session:
    reset_tables(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False, future=True)
    db = factory()
    try:
        yield db
    finally:
        db.rollback()
        db.close()


@pytest.fixture()
def client(engine):
    reset_tables(engine)
    factory = sessionmaker(bind=engine, expire_on_commit=False, future=True)

    def override():
        db = factory()
        try:
            yield db
            db.commit()
        except Exception:
            db.rollback()
            raise
        finally:
            db.close()

    app.dependency_overrides[get_session] = override
    with TestClient(app, raise_server_exceptions=False) as test_client:
        yield test_client
    app.dependency_overrides.pop(get_session, None)


@pytest.fixture()
def org_id() -> uuid.UUID:
    return uuid.uuid4()


@pytest.fixture()
def user_id() -> uuid.UUID:
    return uuid.uuid4()


@pytest.fixture()
def headers(org_id, user_id) -> dict[str, str]:
    return {
        "X-User-Id": str(user_id),
        "X-Org-Id": str(org_id),
        "X-Permissions": "crm.company.read,crm.company.write",
    }
