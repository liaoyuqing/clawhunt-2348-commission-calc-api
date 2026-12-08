"""规则夹具数据：测试与样例生成共用同一份数据，保证 README 样例与测试断言同源。"""
from __future__ import annotations

import uuid
from datetime import date, datetime, timezone

from sqlalchemy import text
from sqlalchemy.orm import Session

from app.models import (
    CommissionRule,
    CommissionRuleAlloc,
    CommissionRuleTier,
    CommissionRuleVersion,
)

ORG_ID = uuid.UUID("11111111-1111-4111-8111-111111111111")
SITE_ID = uuid.UUID("22222222-2222-4222-8222-222222222222")
EDITOR_ID = uuid.UUID("33333333-3333-4333-8333-333333333333")

TABLES = (
    "comm_calc_record",
    "commission_rule_alloc",
    "commission_rule_tier",
    "commission_rule",
    "commission_rule_version",
)


def _insert(session, model, **kwargs):
    """用 ORM 会话插入一行；flush 后默认值（主键、时间戳）已落到实例上。"""
    obj = model(
        org_id=ORG_ID, site_id=SITE_ID, created_by=EDITOR_ID, updated_by=EDITOR_ID, **kwargs
    )
    session.add(obj)
    session.flush()
    return obj


def truncate_all(db) -> None:
    with db.engine.begin() as conn:
        for table in TABLES:
            conn.execute(text(f"TRUNCATE TABLE {table} CASCADE"))


def seed_rules(db) -> dict:
    """写入夹具规则数据，返回关键 id。

    全部写入在同一个事务里完成并提交，保证外键顺序正确。
    """
    truncate_all(db)
    session = Session(db.engine)
    try:
        ids = _seed_with_session(session)
        session.commit()
        return ids
    finally:
        session.close()


def _seed_with_session(session) -> dict:

    active = _insert(
        session, CommissionRuleVersion,
        name="2026 上半年生效版", status="active",
        effective_from=date(2026, 1, 1), effective_to=date(2026, 12, 31),
        remark="夹具：已生效版本",
    )
    draft = _insert(session, CommissionRuleVersion,
        name="2026 下半年草稿版", status="draft",
        effective_from=date(2026, 7, 1), effective_to=None,
        remark="夹具：草稿版本",
    )

    standard = _insert(session, CommissionRule, version_id=active.id, priority=10, seq=1,
        deal_type="new_sign", membership_level="gold", space_type="office",
        lease_months_min=1, lease_months_max=36, lead_source=None, basis="payment_net",
        rate_bp=800, fixed_amount_cents=0, tier_mode="none", cap_cents=None, min_cents=None,
        contract_cap_cents=None,
    )
    for role, share in (("principal", 7000), ("assist", 2000), ("platform", 1000)):
        _insert(session, CommissionRuleAlloc, rule_id=standard.id, role=role, share_bp=share)

    tier_rule = _insert(session, CommissionRule, version_id=active.id, priority=20, seq=1,
        deal_type="renewal", membership_level="silver", space_type="office",
        lease_months_min=1, lease_months_max=36, lead_source=None, basis="payment_net",
        rate_bp=500, fixed_amount_cents=1000, tier_mode="cumulative", cap_cents=None,
        min_cents=None, contract_cap_cents=None,
    )
    for role, share in (("principal", 6000), ("assist", 3000), ("platform", 1000)):
        _insert(session, CommissionRuleAlloc, rule_id=tier_rule.id, role=role, share_bp=share)
    for seq, (lo, hi, rate) in enumerate(
        [(0, 10000000, 600), (10000000, 50000000, 500), (50000000, None, 400)], start=1
    ):
        _insert(session, CommissionRuleTier, rule_id=tier_rule.id, seq=seq,
            cumulative_from_cents=lo, cumulative_to_cents=hi, rate_bp=rate,
        )

    capped = _insert(session, CommissionRule, version_id=active.id, priority=30, seq=1,
        deal_type="expansion", membership_level="bronze", space_type="meeting",
        lease_months_min=1, lease_months_max=24, lead_source=None, basis="payment_net",
        rate_bp=1000, fixed_amount_cents=0, tier_mode="none", cap_cents=50000, min_cents=5000,
        contract_cap_cents=80000,
    )
    for role, share in (("principal", 8000), ("assist", 1000), ("platform", 1000)):
        _insert(session, CommissionRuleAlloc, rule_id=capped.id, role=role, share_bp=share)

    lead = _insert(session, CommissionRule, version_id=active.id, priority=5, seq=1,
        deal_type="new_sign", membership_level="gold", space_type="office",
        lease_months_min=1, lease_months_max=36, lead_source="referral", basis="payment_net",
        rate_bp=1000, fixed_amount_cents=0, tier_mode="none", cap_cents=None, min_cents=None,
        contract_cap_cents=None,
    )
    for role, share in (("principal", 9000), ("assist", 500), ("platform", 500)):
        _insert(session, CommissionRuleAlloc, rule_id=lead.id, role=role, share_bp=share)

    draft_rule = _insert(session, CommissionRule, version_id=draft.id, priority=10, seq=1,
        deal_type="new_sign", membership_level="gold", space_type="office",
        lease_months_min=1, lease_months_max=36, lead_source=None, basis="payment_net",
        rate_bp=2000, fixed_amount_cents=0, tier_mode="none", cap_cents=None, min_cents=None,
        contract_cap_cents=None,
    )
    for role, share in (("principal", 10000), ("platform", 0)):
        _insert(session, CommissionRuleAlloc, rule_id=draft_rule.id, role=role, share_bp=share)

    return {
        "active_version_id": active.id,
        "draft_version_id": draft.id,
        "standard_rule_id": standard.id,
        "tier_rule_id": tier_rule.id,
        "capped_rule_id": capped.id,
        "lead_rule_id": lead.id,
        "draft_rule_id": draft_rule.id,
    }


def count_calc_records(db) -> int:
    with db.engine.connect() as conn:
        sql = "SELECT count(*) FROM comm_calc_record WHERE deleted_at IS NULL"
        return conn.execute(text(sql)).scalar_one()



SALES_HEADERS = {
    "x-iam-user-id": "sales-rep-001",
    "x-iam-roles": "sales_rep",
    "x-iam-org-id": str(ORG_ID),
    "x-iam-site-id": str(SITE_ID),
}

EDITOR_HEADERS = {
    "x-iam-user-id": "rule-editor-001",
    "x-iam-roles": "rule_editor",
    "x-iam-org-id": str(ORG_ID),
    "x-iam-site-id": str(SITE_ID),
}
