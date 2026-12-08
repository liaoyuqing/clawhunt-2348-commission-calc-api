"""AC2：业务员试算草稿版本返回 403（测试通过）。"""
from __future__ import annotations

from tests.conftest import EDITOR_HEADERS, SALES_HEADERS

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


def test_ac2_sales_rep_draft_version_returns_403(client, seeded):
    """AC2 主用例：业务员（sales_rep）试算草稿版本 → 403。"""
    body = dict(BASE_BODY)
    body["draft_version_id"] = str(seeded["draft_version_id"])
    resp = client.post(SIMULATE_URL, json=body, headers=SALES_HEADERS)
    assert resp.status_code == 403, f"expected 403, got {resp.status_code}: {resp.text}"
    data = resp.json()
    assert data["code"] == "DRAFT_VERSION_FORBIDDEN", data
    assert "草稿" in data["message"], data


def test_ac2_sales_rep_draft_with_other_bad_params_still_403(client, seeded):
    """AC2：越权优先于参数校验以外的其它错误码，仍然是 403。"""
    body = dict(BASE_BODY)
    body["draft_version_id"] = str(seeded["draft_version_id"])
    body["payment_cents"] = 0
    resp = client.post(SIMULATE_URL, json=body, headers=SALES_HEADERS)
    assert resp.status_code == 403, resp.text


def test_ac2_sales_rep_can_simulate_active_version(client, seeded):
    """反向对照：业务员试算已生效版本 → 200。"""
    body = dict(BASE_BODY)
    resp = client.post(SIMULATE_URL, json=body, headers=SALES_HEADERS)
    assert resp.status_code == 200, resp.text
    assert resp.json()["version"]["status"] == "active"


def test_ac2_rule_editor_can_simulate_draft_version(client, seeded):
    """反向对照：规则编辑者试算草稿版本 → 200，且命中草稿规则行。"""
    body = dict(BASE_BODY)
    body["draft_version_id"] = str(seeded["draft_version_id"])
    resp = client.post(SIMULATE_URL, json=body, headers=EDITOR_HEADERS)
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["version"]["status"] == "draft"
    assert data["version"]["selected_by"] == "draft_version_id"
    assert str(data["matched_rule"]["id"]) == str(seeded["draft_rule_id"])
