"""限流：每人每分钟 60 次。"""
from __future__ import annotations

from tests.conftest import SALES_HEADERS

SIMULATE_URL = "/api/admin/commission/simulate"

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


def test_rate_limit_blocks_61st_call_in_same_minute(client, seeded):
    """前 60 次放行，第 61 次返回 429。"""
    for i in range(60):
        resp = client.post(SIMULATE_URL, json=BASE_BODY, headers=SALES_HEADERS)
        assert resp.status_code == 200, f"call {i + 1} failed: {resp.status_code} {resp.text}"

    resp = client.post(SIMULATE_URL, json=BASE_BODY, headers=SALES_HEADERS)
    assert resp.status_code == 429, resp.text
    data = resp.json()
    assert data["code"] == "RATE_LIMIT_EXCEEDED", data
    assert data["detail"]["limit"] == 60, data
    assert int(resp.headers.get("Retry-After", "0")) > 0, resp.headers


def test_rate_limit_is_per_user(client, seeded):
    """限流按人计：另一个用户不受影响。"""
    for _ in range(60):
        client.post(SIMULATE_URL, json=BASE_BODY, headers=SALES_HEADERS)
    blocked = client.post(SIMULATE_URL, json=BASE_BODY, headers=SALES_HEADERS)
    assert blocked.status_code == 429

    other = dict(SALES_HEADERS)
    other["x-iam-user-id"] = "sales-rep-002"
    ok = client.post(SIMULATE_URL, json=BASE_BODY, headers=other)
    assert ok.status_code == 200, ok.text
