"""企业接口的请求体（响应统一走 envelope，不单独定义响应模型）。"""
from __future__ import annotations

import uuid

from pydantic import BaseModel, ConfigDict, Field, model_validator

# 这些列在库里是 NOT NULL：更新时显式传 null 必须在请求校验阶段就 422，
# 不能等到 flush 时抛 IntegrityError（那会变成 500）。
NON_NULLABLE_UPDATE_FIELDS = ("name", "lifecycle_status")


class _Base(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CompanyCreate(_Base):
    name: str = Field(min_length=1, max_length=200)
    short_name: str | None = Field(default=None, max_length=100)
    uscc: str | None = Field(default=None, max_length=18)
    industry_code: str | None = Field(default=None, max_length=20)
    lifecycle_status: str | None = Field(default=None, max_length=32)
    owner_user_id: uuid.UUID | None = None
    staff_size: int | None = Field(default=None, ge=0, le=1_000_000)
    health_score: int | None = Field(default=None, ge=0, le=100)
    reason: str | None = Field(default=None, max_length=500)


class CompanyUpdate(_Base):
    name: str | None = Field(default=None, min_length=1, max_length=200)
    short_name: str | None = Field(default=None, max_length=100)
    uscc: str | None = Field(default=None, max_length=18)
    industry_code: str | None = Field(default=None, max_length=20)
    lifecycle_status: str | None = Field(default=None, max_length=32)
    owner_user_id: uuid.UUID | None = None
    staff_size: int | None = Field(default=None, ge=0, le=1_000_000)
    health_score: int | None = Field(default=None, ge=0, le=100)
    reason: str | None = Field(default=None, max_length=500)

    @model_validator(mode="after")
    def _reject_explicit_null(self):
        for field in NON_NULLABLE_UPDATE_FIELDS:
            if field in self.model_fields_set and getattr(self, field, None) is None:
                raise ValueError(f"{field} 不能为 null")
        return self


class CompanyStatusChange(_Base):
    lifecycle_status: str = Field(min_length=1, max_length=32)
    reason: str | None = Field(default=None, max_length=500)


class CompanyMerge(_Base):
    target_company_id: uuid.UUID
    reason: str | None = Field(default=None, max_length=500)
