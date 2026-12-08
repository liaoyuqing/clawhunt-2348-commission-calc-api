"""请求 / 响应模型。

金额一律以「分」为单位的整数；折扣以基点（bp）表示，10000 bp = 100%。
"""
from __future__ import annotations

import uuid
from datetime import date, datetime

from pydantic import BaseModel, ConfigDict, Field


MAX_AMOUNT_CENTS = 10 ** 11


class SimulateRequest(BaseModel):
    """试算请求体。未知字段一律拒绝（extra=forbid）。"""

    model_config = ConfigDict(extra="forbid")

    version_id: uuid.UUID | None = Field(
        default=None,
        description="已生效规则版本 id；不传时按 signed_date 自动选择版本",
    )
    draft_version_id: uuid.UUID | None = Field(
        default=None, description="草稿版本 id；仅规则编辑者可试算",
    )
    signed_date: date = Field(description="签约日期，决定命中版本与租期匹配")
    deal_type: str = Field(min_length=1, max_length=32, description="成交类型")
    membership_level: str = Field(min_length=1, max_length=32, description="会员等级")
    space_type: str = Field(min_length=1, max_length=32, description="空间类型")
    lease_months: int = Field(ge=1, le=600, description="租期月数")
    lead_source: str | None = Field(default=None, max_length=32, description="线索来源")
    discount_bp: int = Field(default=0, ge=0, le=10000, description="折扣基点")
    payment_cents: int = Field(default=0, ge=0, le=MAX_AMOUNT_CENTS, description="收款金额（分）")
    excluded_cents: int = Field(
        default=0, ge=0, le=MAX_AMOUNT_CENTS, description="不计提金额，如押金（分）"
    )
    cumulative_before_cents: int = Field(
        default=0, ge=0, le=MAX_AMOUNT_CENTS, description="本笔之前累计已计提（分）"
    )
    contract_accrued_cents: int = Field(
        default=0, ge=0, le=MAX_AMOUNT_CENTS, description="合同已计提金额（分）"
    )
    assist_count: int = Field(default=0, ge=0, le=2, description="协助业务员人数")
    principal_user_id: str | None = Field(default=None, max_length=64, description="主业务员 id（可选）")
    assist_user_ids: list[str] = Field(
        default_factory=list, max_length=2, description="协助业务员 id 列表（可选）"
    )


class ActorView(BaseModel):
    user_id: str
    roles: list[str]
    org_id: str
    site_id: str


class VersionView(BaseModel):
    id: uuid.UUID
    name: str
    status: str
    effective_from: date
    effective_to: date | None = None
    selected_by: str = Field(description="version_id / draft_version_id / signed_date")


class MatchedRuleView(BaseModel):
    id: uuid.UUID
    priority: int
    seq: int
    deal_type: str
    membership_level: str
    space_type: str
    lease_months_min: int
    lease_months_max: int
    lead_source: str | None = None
    basis: str
    rate_bp: int
    fixed_amount_cents: int
    tier_mode: str
    cap_cents: int | None = None
    min_cents: int | None = None


class TierView(BaseModel):
    id: uuid.UUID
    seq: int
    cumulative_from_cents: int
    cumulative_to_cents: int | None = None
    rate_bp: int


class BasisView(BaseModel):
    payment_cents: int
    excluded_cents: int
    contract_accrued_cents: int
    cumulative_before_cents: int
    discount_bp: int
    base_cents: int
    discounted_cents: int


class CommissionView(BaseModel):
    gross_cents: int
    cap_cents: int | None = None
    min_cents: int | None = None
    cap_applied: bool = False
    min_applied: bool = False


class AllocationView(BaseModel):
    role: str
    user_id: str | None = None
    share_bp: int
    amount_cents: int


class TraceStepView(BaseModel):
    step: int
    code: str
    title: str
    detail: str
    amount_cents: int | None = None
    running_cents: int | None = None


class SimulateResponse(BaseModel):
    request_id: str
    simulated_at: datetime
    actor: ActorView
    version: VersionView
    matched_rule: MatchedRuleView
    tier: TierView | None = None
    basis: BasisView
    commission: CommissionView
    allocations: list[AllocationView]
    total_cents: int
    trace: list[TraceStepView]
    explanation: str


class ErrorResponse(BaseModel):
    code: str
    message: str
    detail: object | None = None
