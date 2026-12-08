"""生成 README 里的 5 个样例响应（真实调用接口，输出 JSON）。

用法：
  python tools/emit_samples.py
  python tools/emit_samples.py --out docs/samples.responses.json
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(REPO_ROOT))

from fastapi.testclient import TestClient  # noqa: E402

from app.config import Settings  # noqa: E402
from app.db import Database  # noqa: E402
from app.main import create_app  # noqa: E402
from tests.seed_data import EDITOR_HEADERS, SALES_HEADERS, seed_rules  # noqa: E402

URL = "/api/admin/commission/simulate"


def main() -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument("--out", default="")
    args = parser.parse_args()

    url = os.environ.get("COMMISSION_TEST_DATABASE_URL", "")
    if not url:
        print("缺少 COMMISSION_TEST_DATABASE_URL", file=sys.stderr)
        return 2

    samples = json.loads((REPO_ROOT / "docs" / "samples.json").read_text(encoding="utf-8"))
    db = Database(url)
    settings = Settings(database_url=url, rate_limit_per_minute=1000000)
    app = create_app(settings=settings, database=db)
    ids = seed_rules(db)

    out = []
    with TestClient(app) as client:
        for sample in samples:
            headers = EDITOR_HEADERS if sample["role"] == "rule_editor" else SALES_HEADERS
            body = dict(sample["request"])
            if sample["role"] == "rule_editor":
                body["draft_version_id"] = str(ids["draft_version_id"])
            resp = client.post(URL, json=body, headers=headers)
            out.append({
                "id": sample["id"],
                "title": sample["title"],
                "role": sample["role"],
                "request": body,
                "status": resp.status_code,
                "response": resp.json(),
            })

    payload = json.dumps(out, ensure_ascii=False, indent=2)
    if args.out:
        target = Path(args.out)
        if not target.is_absolute():
            target = REPO_ROOT / target
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(payload + "\n", encoding="utf-8")
        print(f"written: {target}")
    else:
        print(payload)
    db.dispose()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

