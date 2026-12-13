"""Alembic 环境：连接串只从 DATABASE_URL / -x 读取，模型元数据来自 crm.models。"""
from __future__ import annotations

import os
import sys
from logging.config import fileConfig
from pathlib import Path

from alembic import context
from sqlalchemy import create_engine, pool

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from crm.models import Base  # noqa: E402  —— 导入即注册全部表

config = context.config

if config.config_file_name is not None:
    fileConfig(config.config_file_name)

database_url = (os.getenv("DATABASE_URL") or config.get_main_option("sqlalchemy.url") or "").strip()
if not database_url:
    raise RuntimeError("DATABASE_URL 未设置：Alembic 需要 PostgreSQL 连接串")

target_metadata = Base.metadata


def run_migrations_offline() -> None:
    context.configure(
        url=database_url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online() -> None:
    connectable = create_engine(database_url, poolclass=pool.NullPool, future=True)
    with connectable.connect() as connection:
        context.configure(connection=connection, target_metadata=target_metadata, compare_type=True)
        with context.begin_transaction():
            context.run_migrations()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
