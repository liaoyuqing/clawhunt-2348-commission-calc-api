"""业务表模型。

约定：主键统一 UUID；业务表统一带 org_id / site_id / created_at / created_by /
updated_at / deleted_at（软删除）；金额一律以「分」存整数。
"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone

from sqlalchemy import BigInteger, Date, DateTime, ForeignKey, Index, Integer, String, Text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import DeclarativeBase, Mapped, mapped_column


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


class Base(DeclarativeBase):
    pass


class UUIDPrimaryKey:
    id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), primary_key=True, default=uuid.uuid4
    )


class AuditColumns:
    org_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    site_id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow
    )
    created_by: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, default=utcnow, onupdate=utcnow
    )
    updated_by: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    deleted_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True, index=True
    )


class CommissionRuleVersion(UUIDPrimaryKey, AuditColumns, Base):
    """提成规则版本：draft=草稿，active=已生效，archived=已归档。"""

    __tablename__ = "commission_rule_version"

    name: Mapped[str] = mapped_column(String(120), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, index=True)
    effective_from: Mapped[date] = mapped_column(Date, nullable=False)
    effective_to: Mapped[date | None] = mapped_column(Date, nullable=True)
    remark: Mapped[str | None] = mapped_column(Text, nullable=True)

    __table_args__ = (Index("ix_commission_rule_version_scope", "org_id", "site_id", "status"),)


class CommissionRule(UUIDPrimaryKey, AuditColumns, Base):
    """规则行：按成交类型 / 会员等级 / 空间类型 / 租期 / 线索来源匹配。"""

    __tablename__ = "commission_rule"

    version_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("commission_rule_version.id"), nullable=False, index=True
    )
    priority: Mapped[int] = mapped_column(Integer, nullable=False, default=100)
    seq: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    deal_type: Mapped[str] = mapped_column(String(32), nullable=False)
    membership_level: Mapped[str] = mapped_column(String(32), nullable=False)
    space_type: Mapped[str] = mapped_column(String(32), nullable=False)
    lease_months_min: Mapped[int] = mapped_column(Integer, nullable=False)
    lease_months_max: Mapped[int] = mapped_column(Integer, nullable=False)
    lead_source: Mapped[str | None] = mapped_column(String(32), nullable=True)
    basis: Mapped[str] = mapped_column(String(32), nullable=False, default="payment_net")
    rate_bp: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    fixed_amount_cents: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    tier_mode: Mapped[str] = mapped_column(String(32), nullable=False, default="none")
    cap_cents: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    min_cents: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    contract_cap_cents: Mapped[int | None] = mapped_column(BigInteger, nullable=True)

    __table_args__ = (
        Index("ix_commission_rule_version_priority", "version_id", "priority", "seq"),
    )


class CommissionRuleTier(UUIDPrimaryKey, AuditColumns, Base):
    """费率阶梯：按累计已计提金额（分）区间给出覆盖费率。"""

    __tablename__ = "commission_rule_tier"

    rule_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("commission_rule.id"), nullable=False, index=True
    )
    seq: Mapped[int] = mapped_column(Integer, nullable=False, default=1)
    cumulative_from_cents: Mapped[int] = mapped_column(BigInteger, nullable=False)
    cumulative_to_cents: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    rate_bp: Mapped[int] = mapped_column(Integer, nullable=False)


class CommissionRuleAlloc(UUIDPrimaryKey, AuditColumns, Base):
    """分配规则：主业务员份额与协助业务员份额池（万分比）。"""

    __tablename__ = "commission_rule_alloc"

    rule_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("commission_rule.id"), nullable=False, index=True
    )
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    share_bp: Mapped[int] = mapped_column(Integer, nullable=False)


class CommCalcRecord(UUIDPrimaryKey, AuditColumns, Base):
    """提成结算记录（由结算模块写入）。

    试算接口只读该表用于「调用前后行数不变」的断言，绝不写入。
    """

    __tablename__ = "comm_calc_record"

    contract_id: Mapped[str] = mapped_column(String(64), nullable=False)
    version_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    rule_id: Mapped[uuid.UUID | None] = mapped_column(UUID(as_uuid=True), nullable=True)
    total_cents: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    settled_cents: Mapped[int] = mapped_column(BigInteger, nullable=False, default=0)
    remark: Mapped[str | None] = mapped_column(Text, nullable=True)
