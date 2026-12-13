"""8 个 CRM 对象的跟踪字段注册。

company 是本单完整接入的对象（8 个业务字段 + health_score 抖动阈值）；
其余 7 个对象先给出合理默认字段集，各自工单落地时可用 replace=True 覆盖。
"""
from __future__ import annotations

from decimal import Decimal

from app.core.settings import HEALTH_DELTA_ENV

from .registry import FieldRule, registry

registry.register(
    "company",
    [
        "name",
        "short_name",
        "uscc",
        "industry_code",
        "lifecycle_status",
        "owner_user_id",
        "staff_size",
        FieldRule(
            "health_score",
            min_delta_env=HEALTH_DELTA_ENV,
            default_min_delta=Decimal("10"),
        ),
    ],
    note="企业主档：8 个业务字段；health_score 变化小于 CRM_HEALTH_LOG_MIN_DELTA 时不记录",
)

registry.register(
    "contact",
    [
        FieldRule("name", mask="name"),
        FieldRule("phone", mask="phone"),
        FieldRule("email", mask="email"),
        "title",
        "company_id",
        "owner_user_id",
    ],
    note="联系人：姓名/手机/邮箱落库前脱敏",
)

registry.register(
    "membership",
    ["status", "tier", "start_at", "end_at", "company_id"],
    note="会员身份",
)

registry.register(
    "interaction",
    ["channel", "subject", "outcome", "contact_id", "company_id"],
    note="互动记录",
)

registry.register(
    "lead",
    ["status", "owner_user_id", "score", "company_id", "source"],
    note="线索",
)

registry.register(
    "opportunity",
    ["stage", "amount_cents", "probability", "owner_user_id", "company_id"],
    note="商机（金额单位为分）",
)

registry.register(
    "contract",
    ["status", "amount_cents", "signed_at", "company_id"],
    note="合同（金额单位为分）",
)

registry.register(
    "payment_plan",
    ["status", "amount_cents", "due_date", "contract_id"],
    note="回款计划（金额单位为分）",
)
