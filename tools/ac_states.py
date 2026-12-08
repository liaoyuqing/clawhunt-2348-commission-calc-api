"""生成机器可读的验收状态表（AC / 状态项 / 期望值 / 实测值 / 证据文件）。

用法：
  COMMISSION_TEST_DATABASE_URL=... python tools/ac_states.py

输出写到 stdout，同时由调用方重定向到 docs/checks/ac-states.log。
"""
from __future__ import annotations

import json
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

# 本工具是测试取证脚本。app.main 在模块级按环境变量构建默认 app，生产默认
# iam_mode=external（fail-closed）；这里显式切到 header-mock 身份桩，
# 与 tests/conftest.py 的做法一致。必须在 import app.* 之前设置。
os.environ.setdefault("COMMISSION_IAM_MODE", "header-mock")
os.environ.setdefault("COMMISSION_ALLOW_INSECURE_HEADER_IAM", "1")
os.environ.setdefault("COMMISSION_DEPLOYMENT_MODE", "single")

from fastapi.testclient import TestClient  # noqa: E402

from app.config import Settings  # noqa: E402
from app.db import Database  # noqa: E402
from app.main import create_app  # noqa: E402
from tests.seed_data import (  # noqa: E402
    EDITOR_HEADERS,
    SALES_HEADERS,
    count_calc_records,
    seed_rules,
)

URL = "/api/admin/commission/simulate"
ROWS: list[dict] = []


def row(ac: str, item: str, expect, actual, evidence: str, ok: bool) -> None:
    ROWS.append({
        "ac": ac,
        "item": item,
        "expected": expect,
        "actual": actual,
        "evidence": evidence,
        "status": "PASS" if ok else "FAIL",
    })


def main() -> int:
    url = os.environ.get("COMMISSION_TEST_DATABASE_URL", "")
    if not url:
        print("缺少 COMMISSION_TEST_DATABASE_URL", file=sys.stderr)
        return 2

    db = Database(url)
    # 本工具是测试取证脚本：显式启用 header-mock 身份桩（生产默认 external）。
    settings = Settings(
        database_url=url,
        rate_limit_per_minute=1000000,
        iam_mode="header-mock",
        allow_insecure_header_iam=True,
        deployment_mode="single",
    )
    app = create_app(settings=settings, database=db)
    ids = seed_rules(db)

    body = {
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

    with TestClient(app) as client:
        # ---- AC1：调用 100 次后 comm_calc_record 行数不变 ----
        before = count_calc_records(db)
        codes = []
        for _ in range(100):
            codes.append(client.post(URL, json=body, headers=SALES_HEADERS).status_code)
        after = count_calc_records(db)
        row("AC1", "连续调用 100 次全部成功", "200 x 100",
            f"200 x {codes.count(200)}", "docs/checks/pytest.log", codes.count(200) == 100)
        row("AC1", "comm_calc_record 行数", f"{before}", f"{after}",
            "docs/checks/ac-states.log", before == after)
        row("AC1", "试算不产生任何记录", "0 行", f"{after} 行",
            "docs/checks/ac-states.log", after == 0)

        # ---- AC2：业务员试算草稿版本返回 403 ----
        draft_body = dict(body)
        draft_body["draft_version_id"] = str(ids["draft_version_id"])
        resp = client.post(URL, json=draft_body, headers=SALES_HEADERS)
        row("AC2", "业务员试算草稿版本 HTTP 状态", "403", str(resp.status_code),
            "docs/checks/pytest.log", resp.status_code == 403)
        row("AC2", "业务员试算草稿版本错误码", "DRAFT_VERSION_FORBIDDEN",
            resp.json().get("code", ""), "docs/checks/ac-states.log",
            resp.json().get("code") == "DRAFT_VERSION_FORBIDDEN")
        resp2 = client.post(URL, json=body, headers=SALES_HEADERS)
        row("AC2", "业务员试算已生效版本（反向对照）", "200", str(resp2.status_code),
            "docs/checks/pytest.log", resp2.status_code == 200)
        resp3 = client.post(URL, json=draft_body, headers=EDITOR_HEADERS)
        row("AC2", "规则编辑者试算草稿版本（反向对照）", "200", str(resp3.status_code),
            "docs/checks/pytest.log", resp3.status_code == 200)

    # ---- AC3：README 5 个样例响应金额与手算一致 ----
    samples = json.loads((REPO_ROOT / "docs" / "samples.json").read_text(encoding="utf-8"))
    responses = json.loads(
        (REPO_ROOT / "docs" / "samples.responses.json").read_text(encoding="utf-8")
    )
    by_id = {r["id"]: r for r in responses}
    for s in samples:
        r = by_id[s["id"]]["response"]
        exp = s["expected"]
        ok_rate = r["matched_rule"]["rate_bp"] == exp["matched_rule_rate_bp"]
        ok_gross = r["commission"]["gross_cents"] == exp["commission_gross_cents"]
        ok_total = r["total_cents"] == exp["total_cents"]
        got = [[a["role"], a["amount_cents"]] for a in r["allocations"]]
        want = [[a["role"], a["amount_cents"]] for a in exp["allocations"]]
        ok_alloc = got == want
        row(f"AC3", f"样例 {s['id']} 命中费率(bp)", exp["matched_rule_rate_bp"],
            r["matched_rule"]["rate_bp"], "README.md 第 4 节", ok_rate)
        row(f"AC3", f"样例 {s['id']} 毛提成(分)", exp["commission_gross_cents"],
            r["commission"]["gross_cents"], "README.md 第 4 节", ok_gross)
        row(f"AC3", f"样例 {s['id']} 人员合计(分)", exp["total_cents"], r["total_cents"],
            "README.md 第 4 节", ok_total)
        row(f"AC3", f"样例 {s['id']} 每人金额", json.dumps(want, ensure_ascii=False),
            json.dumps(got, ensure_ascii=False), "README.md 第 4 节", ok_alloc)

    # ---- 输出 ----
    width_ac = max(len(r["ac"]) for r in ROWS)
    width_item = max(len(r["item"]) for r in ROWS)
    print("AC | 状态项 | 期望值 | 实测值 | 状态 | 证据文件")
    print("-" * 120)
    for r in ROWS:
        print(
            f'{r["ac"].ljust(width_ac)} | {r["item"].ljust(width_item)} | {r["expected"]} | '
            f'{r["actual"]} | {r["status"]} | {r["evidence"]}'
        )
    failed = [r for r in ROWS if r["status"] != "PASS"]
    print("-" * 120)
    print(f'合计 {len(ROWS)} 项，PASS {len(ROWS) - len(failed)} 项，FAIL {len(failed)} 项')
    db.dispose()
    return 0 if not failed else 1


if __name__ == "__main__":
    raise SystemExit(main())

