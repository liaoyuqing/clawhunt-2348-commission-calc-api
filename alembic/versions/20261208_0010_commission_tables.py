"""commission tables

Revision ID: 20261208_0010
Revises: None
Create Date: 2026-12-08

提成规则表与试算相关只读表。金额一律以「分」存整数。
"""
from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

revision: str = "20261208_0010"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def _audit_columns() -> list:
    return [
        sa.Column("id", postgresql.UUID(as_uuid=True), primary_key=True),
        sa.Column("org_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("site_id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_by", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_by", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
    ]


def upgrade() -> None:
    op.create_table(
        "commission_rule_version",
        *_audit_columns(),
        sa.Column("name", sa.String(length=120), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False),
        sa.Column("effective_from", sa.Date(), nullable=False),
        sa.Column("effective_to", sa.Date(), nullable=True),
        sa.Column("remark", sa.Text(), nullable=True),
    )
    op.create_index("ix_commission_rule_version_org_id", "commission_rule_version", ["org_id"])
    op.create_index("ix_commission_rule_version_site_id", "commission_rule_version", ["site_id"])
    op.create_index("ix_commission_rule_version_status", "commission_rule_version", ["status"])
    op.create_index("ix_commission_rule_version_deleted_at", "commission_rule_version", ["deleted_at"])
    op.create_index(
        "ix_commission_rule_version_scope",
        "commission_rule_version",
        ["org_id", "site_id", "status"],
    )

    op.create_table(
        "commission_rule",
        *_audit_columns(),
        sa.Column(
            "version_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("commission_rule_version.id"),
            nullable=False,
        ),
        sa.Column("priority", sa.Integer(), nullable=False),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("deal_type", sa.String(length=32), nullable=False),
        sa.Column("membership_level", sa.String(length=32), nullable=False),
        sa.Column("space_type", sa.String(length=32), nullable=False),
        sa.Column("lease_months_min", sa.Integer(), nullable=False),
        sa.Column("lease_months_max", sa.Integer(), nullable=False),
        sa.Column("lead_source", sa.String(length=32), nullable=True),
        sa.Column("basis", sa.String(length=32), nullable=False),
        sa.Column("rate_bp", sa.Integer(), nullable=False),
        sa.Column("fixed_amount_cents", sa.BigInteger(), nullable=False),
        sa.Column("tier_mode", sa.String(length=32), nullable=False),
        sa.Column("cap_cents", sa.BigInteger(), nullable=True),
        sa.Column("min_cents", sa.BigInteger(), nullable=True),
        sa.Column("contract_cap_cents", sa.BigInteger(), nullable=True),
    )
    op.create_index("ix_commission_rule_version_id", "commission_rule", ["version_id"])
    op.create_index("ix_commission_rule_org_id", "commission_rule", ["org_id"])
    op.create_index("ix_commission_rule_site_id", "commission_rule", ["site_id"])
    op.create_index("ix_commission_rule_deleted_at", "commission_rule", ["deleted_at"])
    op.create_index(
        "ix_commission_rule_version_priority", "commission_rule", ["version_id", "priority", "seq"]
    )

    op.create_table(
        "commission_rule_tier",
        *_audit_columns(),
        sa.Column(
            "rule_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("commission_rule.id"),
            nullable=False,
        ),
        sa.Column("seq", sa.Integer(), nullable=False),
        sa.Column("cumulative_from_cents", sa.BigInteger(), nullable=False),
        sa.Column("cumulative_to_cents", sa.BigInteger(), nullable=True),
        sa.Column("rate_bp", sa.Integer(), nullable=False),
    )
    op.create_index("ix_commission_rule_tier_rule_id", "commission_rule_tier", ["rule_id"])
    op.create_index("ix_commission_rule_tier_org_id", "commission_rule_tier", ["org_id"])
    op.create_index("ix_commission_rule_tier_site_id", "commission_rule_tier", ["site_id"])
    op.create_index("ix_commission_rule_tier_deleted_at", "commission_rule_tier", ["deleted_at"])

    op.create_table(
        "commission_rule_alloc",
        *_audit_columns(),
        sa.Column(
            "rule_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("commission_rule.id"),
            nullable=False,
        ),
        sa.Column("role", sa.String(length=32), nullable=False),
        sa.Column("share_bp", sa.Integer(), nullable=False),
    )
    op.create_index("ix_commission_rule_alloc_rule_id", "commission_rule_alloc", ["rule_id"])
    op.create_index("ix_commission_rule_alloc_org_id", "commission_rule_alloc", ["org_id"])
    op.create_index("ix_commission_rule_alloc_site_id", "commission_rule_alloc", ["site_id"])
    op.create_index("ix_commission_rule_alloc_deleted_at", "commission_rule_alloc", ["deleted_at"])

    op.create_table(
        "comm_calc_record",
        *_audit_columns(),
        sa.Column("contract_id", sa.String(length=64), nullable=False),
        sa.Column("version_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("rule_id", postgresql.UUID(as_uuid=True), nullable=True),
        sa.Column("total_cents", sa.BigInteger(), nullable=False),
        sa.Column("settled_cents", sa.BigInteger(), nullable=False),
        sa.Column("remark", sa.Text(), nullable=True),
    )
    op.create_index("ix_comm_calc_record_org_id", "comm_calc_record", ["org_id"])
    op.create_index("ix_comm_calc_record_site_id", "comm_calc_record", ["site_id"])
    op.create_index("ix_comm_calc_record_deleted_at", "comm_calc_record", ["deleted_at"])


def downgrade() -> None:
    op.drop_table("comm_calc_record")
    op.drop_table("commission_rule_alloc")
    op.drop_table("commission_rule_tier")
    op.drop_table("commission_rule")
    op.drop_table("commission_rule_version")
