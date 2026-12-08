"""参数范围校验与边界用例。

金额 0 ~ 10^11 分；折扣 0 ~ 10000 bp；assist_count 0 ~ 2。
"""
from __future__ import annotations

from tests.conftest import SALES_HEADERS

SIMULATE_URL = "/api/admin/commission/simulate"
MAX_AMOUNT = 10 ** 11

BASE_BODY = {
    "signed_date": "2026-06-15",
    "deal_type": "new_sign",
    "membership_level": "gold",
    "space_type": "office",
    "lease_months": 12,
    "lead_source": "referral",
    "discount_bp": 500,
    "payment_cents": 1000000,
    "excluded_cents": 100000,
    "cumulative_before_cents": 0,
    "contract_accrued_cents": 0,
    "assist_count": 1,
}


def _post(client, **overrides):
    body = dict(BASE_BODY)
    body.update(overrides)
    return client.post(SIMULATE_URL, json=body, headers=SALES_HEADERS)


def test_amount_upper_boundary_accepted(client, seeded):
    """金额上界 10^11 分可接受。"""
    resp = _post(client, payment_cents=MAX_AMOUNT, excluded_cents=0)
    assert resp.status_code == 200, resp.text


def test_amount_above_upper_boundary_rejected(client, seeded):
    """金额超过 10^11 分 → 422。"""
    resp = _post(client, payment_cents=MAX_AMOUNT + 1)
    assert resp.status_code == 422, resp.text


def test_negative_amount_rejected(client, seeded):
    """负金额 → 422。"""
    resp = _post(client, payment_cents=-1)
    assert resp.status_code == 422, resp.text


def test_discount_boundaries(client, seeded):
    """折扣 0 与 10000 均合法；10001 与 -1 非法。"""
    assert _post(client, discount_bp=0).status_code == 200
    assert _post(client, discount_bp=10000).status_code == 200
    assert _post(client, discount_bp=10001).status_code == 422
    assert _post(client, discount_bp=-1).status_code == 422


def test_assist_count_boundaries(client, seeded):
    """assist_count 0 / 1 / 2 合法；3 非法。"""
    assert _post(client, assist_count=0).status_code == 200
    assert _post(client, assist_count=1).status_code == 200
    assert _post(client, assist_count=2).status_code == 200
    assert _post(client, assist_count=3).status_code == 422


def test_excluded_cents_greater_than_payment_is_rejected(client, seeded):
    """不计提金额大于收款金额 → 422。"""
    resp = _post(client, payment_cents=1000, excluded_cents=1001)
    assert resp.status_code == 422, resp.text
    assert resp.json()["code"] == "EXCLUDED_EXCEEDS_PAYMENT", resp.text


def test_unknown_field_rejected(client, seeded):
    """未知字段一律拒绝（extra=forbid）。"""
    resp = _post(client, not_a_real_field=1)
    assert resp.status_code == 422, resp.text


def test_missing_identity_returns_401(anon_client, seeded):
    """缺少身份请求头 → 401。"""
    resp = anon_client.post(SIMULATE_URL, json=BASE_BODY, headers={"x-iam-roles": "sales_rep"})
    assert resp.status_code == 401, resp.text


def test_version_not_found_returns_404(client, seeded):
    """指定不存在的版本 → 404。"""
    resp = _post(client, version_id="99999999-9999-4999-8999-999999999999")
    assert resp.status_code == 404, resp.text
    assert resp.json()["code"] == "VERSION_NOT_FOUND", resp.text


def test_no_matching_rule_returns_422(client, seeded):
    """条件不命中任何规则行 → 422。"""
    resp = _post(client, space_type="nonexistent_space")
    assert resp.status_code == 422, resp.text
    assert resp.json()["code"] == "RULE_NOT_MATCHED", resp.text


def test_no_active_version_for_date_returns_404(client, seeded):
    """签约日期落在所有生效区间之外 → 404。"""
    resp = _post(client, signed_date="2025-01-01")
    assert resp.status_code == 404, resp.text
