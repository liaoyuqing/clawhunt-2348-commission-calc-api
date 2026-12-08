"""规则与版本读取（只读）。

所有查询都在只读事务中执行；本模块不含任何 INSERT / UPDATE / DELETE。
"""
from __future__ import annotations

import uuid
from datetime import date

from sqlalchemy import select
from sqlalchemy.orm import Session

from .engine import AllocRow, RuleRow, TierRow, VersionRow
from .models import (
    CommissionRule,
    CommissionRuleAlloc,
    CommissionRuleTier,
    CommissionRuleVersion,
)


def _version_row(model: CommissionRuleVersion, selected_by: str) -> VersionRow:
    return VersionRow(
        id=model.id,
        name=model.name,
        status=model.status,
        effective_from=model.effective_from,
        effective_to=model.effective_to,
        selected_by=selected_by,
    )


def get_version(session: Session, version_id: uuid.UUID) -> VersionRow | None:
    model = session.get(CommissionRuleVersion, version_id)
    if model is None:
        return None
    return _version_row(model, "version_id")


def get_draft_version(session: Session, version_id: uuid.UUID) -> VersionRow | None:
    model = session.get(CommissionRuleVersion, version_id)
    if model is None:
        return None
    return _version_row(model, "draft_version_id")


def pick_active_version_by_date(
    session: Session, signed_date: date, org_id: uuid.UUID, site_id: uuid.UUID
) -> VersionRow | None:
    """按签约日期自动选择已生效版本：

    过滤条件：status=active、effective_from <= signed_date、
    (effective_to 为空 或 effective_to >= signed_date)。
    多个命中时取 effective_from 最大者（最新的生效版本）。
    """
    stmt = select(CommissionRuleVersion).where(
        CommissionRuleVersion.org_id == org_id,
        CommissionRuleVersion.site_id == site_id,
        CommissionRuleVersion.status == "active",
        CommissionRuleVersion.deleted_at.is_(None),
        CommissionRuleVersion.effective_from <= signed_date,
    )
    rows = session.scalars(stmt).all()
    candidates = [
        r
        for r in rows
        if r.effective_to is None or r.effective_to >= signed_date
    ]
    if not candidates:
        return None
    candidates.sort(key=lambda r: (r.effective_from, r.created_at), reverse=True)
    return _version_row(candidates[0], "signed_date")


def _load_tiers(session: Session, rule_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[TierRow]]:
    if not rule_ids:
        return {}
    stmt = select(CommissionRuleTier).where(
        CommissionRuleTier.rule_id.in_(rule_ids),
        CommissionRuleTier.deleted_at.is_(None),
    )
    out: dict[uuid.UUID, list[TierRow]] = {rid: [] for rid in rule_ids}
    for row in session.scalars(stmt).all():
        out.setdefault(row.rule_id, []).append(
            TierRow(
                id=row.id,
                seq=row.seq,
                cumulative_from_cents=row.cumulative_from_cents,
                cumulative_to_cents=row.cumulative_to_cents,
                rate_bp=row.rate_bp,
            )
        )
    return out


def _load_allocs(session: Session, rule_ids: list[uuid.UUID]) -> dict[uuid.UUID, list[AllocRow]]:
    if not rule_ids:
        return {}
    stmt = select(CommissionRuleAlloc).where(
        CommissionRuleAlloc.rule_id.in_(rule_ids),
        CommissionRuleAlloc.deleted_at.is_(None),
    )
    out: dict[uuid.UUID, list[AllocRow]] = {rid: [] for rid in rule_ids}
    for row in session.scalars(stmt).all():
        out.setdefault(row.rule_id, []).append(
            AllocRow(role=row.role, share_bp=row.share_bp)
        )
    return out


def list_rules_for_version(session: Session, version_id: uuid.UUID) -> list[RuleRow]:
    """取版本下全部规则行，按 priority、seq 排序（用于确定性命中）。"""
    stmt = select(CommissionRule).where(
        CommissionRule.version_id == version_id,
        CommissionRule.deleted_at.is_(None),
    )
    models = session.scalars(stmt).all()
    if not models:
        return []
    rule_ids = [m.id for m in models]
    tiers = _load_tiers(session, rule_ids)
    allocs = _load_allocs(session, rule_ids)
    rows = []
    for m in models:
        rows.append(
            RuleRow(
                id=m.id,
                priority=m.priority,
                seq=m.seq,
                deal_type=m.deal_type,
                membership_level=m.membership_level,
                space_type=m.space_type,
                lease_months_min=m.lease_months_min,
                lease_months_max=m.lease_months_max,
                lead_source=m.lead_source,
                basis=m.basis,
                rate_bp=m.rate_bp,
                fixed_amount_cents=m.fixed_amount_cents,
                tier_mode=m.tier_mode,
                cap_cents=m.cap_cents,
                min_cents=m.min_cents,
                contract_cap_cents=getattr(m, "contract_cap_cents", None),
                tiers=tiers.get(m.id, []),
                allocations=allocs.get(m.id, []),
            )
        )
    rows.sort(key=lambda r: (r.priority, r.seq))
    return rows


def count_comm_calc_records(session: Session, org_id: uuid.UUID | None = None) -> int:
    """统计 comm_calc_record 行数（AC1 断言用）。"""
    from .models import CommCalcRecord

    stmt = select(CommCalcRecord.id).where(CommCalcRecord.deleted_at.is_(None))
    if org_id is not None:
        stmt = stmt.where(CommCalcRecord.org_id == org_id)
    return len(list(session.scalars(stmt).all()))
