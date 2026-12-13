"""企业对象（本单只接入 company，其余 7 个对象各自提交流程时再接入）。"""
from __future__ import annotations

import uuid
from datetime import datetime

from sqlalchemy import DateTime, ForeignKey, Integer, String, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import Base, TimestampMixin


class Company(Base, TimestampMixin):
    __tablename__ = "crm_company"

    name: Mapped[str] = mapped_column(String(200), nullable=False)
    short_name: Mapped[str | None] = mapped_column(String(100), nullable=True)
    uscc: Mapped[str | None] = mapped_column(String(18), nullable=True, index=True)
    industry_code: Mapped[str | None] = mapped_column(String(20), nullable=True)
    lifecycle_status: Mapped[str] = mapped_column(String(32), nullable=False, default="prospect")
    owner_user_id: Mapped[uuid.UUID | None] = mapped_column(Uuid(as_uuid=True), nullable=True, index=True)
    staff_size: Mapped[int | None] = mapped_column(Integer, nullable=True)
    health_score: Mapped[int | None] = mapped_column(Integer, nullable=True)

    # 合并血缘：被并入的企业指向存续企业；用于 include_merged 的历史聚合。
    merged_into_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid(as_uuid=True), ForeignKey("crm_company.id", ondelete="RESTRICT"), nullable=True, index=True
    )
    merged_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    def __repr__(self) -> str:  # pragma: no cover - 便于调试输出
        return f"<Company {self.id} {self.name!r} status={self.lifecycle_status}>"
