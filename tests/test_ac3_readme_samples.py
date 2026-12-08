"""AC3：README 中 5 个样例请求的响应金额与手算结果一致（测试通过）。

样例与手算的唯一真源是 docs/samples.json；README 的 5 个样例直接引用该文件里的
request / expected，测试逐条比对接口真实响应。
"""
from __future__ import annotations

import json
from pathlib import Path

from tests.conftest import EDITOR_HEADERS, SALES_HEADERS

SIMULATE_URL = "/api/admin/commission/simulate"
REPO_ROOT = Path(__file__).resolve().parents[1]
SAMPLES_PATH = REPO_ROOT / "docs" / "samples.json"


def _load_samples():
    return json.loads(SAMPLES_PATH.read_text(encoding="utf-8"))


def test_ac3_samples_file_has_exactly_five_samples():
    """AC3：README 必须给出 5 个样例。"""
    samples = _load_samples()
    assert len(samples) == 5, f"期望 5 个样例，实际 {len(samples)}"
    for s in samples:
        assert s["hand_calculation"], f"样例 {s['id']} 缺少手算过程"


def test_ac3_readme_documents_all_five_samples():
    """AC3：README 文本里必须出现 5 个样例的编号与标题。"""
    readme = (REPO_ROOT / "README.md").read_text(encoding="utf-8")
    for s in _load_samples():
        assert f"样例 {s['id']}" in readme, f"README 缺少「样例 {s['id']}」"
        assert s["title"] in readme, f"README 缺少样例标题：{s['title']}"

def test_ac3_response_matches_hand_calculation(client, seeded):
    """AC3 主用例：5 个样例的响应金额与手算结果逐字段一致。"""
    samples = _load_samples()
    for s in samples:
        headers = EDITOR_HEADERS if s["role"] == "rule_editor" else SALES_HEADERS
        body = dict(s["request"])
        if s["role"] == "rule_editor":
            body["draft_version_id"] = str(seeded["draft_version_id"])
        resp = client.post(SIMULATE_URL, json=body, headers=headers)
        assert resp.status_code == 200, f"样例 {s['id']} 失败：{resp.status_code} {resp.text}"
        data = resp.json()
        exp = s["expected"]

        assert data["matched_rule"]["rate_bp"] == exp["matched_rule_rate_bp"], (
            f"样例 {s['id']} 命中费率不符：{data['matched_rule']['rate_bp']} != "
            f"{exp['matched_rule_rate_bp']}"
        )
        assert data["commission"]["gross_cents"] == exp["commission_gross_cents"], (
            f"样例 {s['id']} 毛提成不符：{data['commission']['gross_cents']} != "
            f"{exp['commission_gross_cents']}"
        )
        assert data["total_cents"] == exp["total_cents"], (
            f"样例 {s['id']} 人员合计不符：{data['total_cents']} != {exp['total_cents']}"
        )

        got_alloc = [(a["role"], a["amount_cents"]) for a in data["allocations"]]
        want_alloc = [(a["role"], a["amount_cents"]) for a in exp["allocations"]]
        assert got_alloc == want_alloc, f"样例 {s['id']} 分配不符：{got_alloc} != {want_alloc}"

        person_sum = sum(
            a["amount_cents"] for a in data["allocations"] if a["role"] in ("principal", "assist")
        )
        assert person_sum == data["total_cents"], (
            f"样例 {s['id']} 人员金额合计与 total_cents 不一致：{person_sum}"
        )

        codes = [step["code"] for step in data["trace"]]
        for required in ("basis", "discount", "rate", "gross", "alloc_principal", "total"):
            assert required in codes, f"样例 {s['id']} trace 缺少步骤 {required}: {codes}"

        assert data["explanation"], f"样例 {s['id']} 说明文本为空"
