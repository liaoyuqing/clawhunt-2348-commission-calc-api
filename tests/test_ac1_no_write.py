"""AC1：调用 100 次后 comm_calc_record 表行数不变（测试断言）。"""
from __future__ import annotations

from tests.conftest import count_calc_records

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


def test_ac1_100_calls_do_not_change_comm_calc_record_rows(client_high_limit, seeded, prepared_database):
    """AC1：连续调用 100 次，comm_calc_record 行数完全不变。

    这里把限流阈值拉高，是为了让 100 次调用全部成功返回 200，
    证明"调用 100 次"这一动作本身不产生任何记录；限流行为由
    tests/test_rate_limit.py 单独验证。
    """
    before = count_calc_records(prepared_database)

    for i in range(100):
        resp = client_high_limit.post(SIMULATE_URL, json=BASE_BODY)
        assert resp.status_code == 200, f"call {i + 1} failed: {resp.status_code} {resp.text}"

    after = count_calc_records(prepared_database)
    assert before == after, f"row count changed: {before} -> {after}"
    assert after == 0, f"expected no rows created, got {after}"

def test_ac1_no_new_rows_in_any_table(client, seeded, prepared_database):
    """AC1 扩展：试算不得新增任何业务表的行。"""
    from sqlalchemy import text

    tables = [
        "comm_calc_record",
        "commission_rule",
        "commission_rule_alloc",
        "commission_rule_tier",
        "commission_rule_version",
    ]

    def snapshot() -> dict:
        out = {}
        with prepared_database.engine.connect() as conn:
            for table in tables:
                sql = "SELECT count(*) FROM " + table
                out[table] = conn.execute(text(sql)).scalar_one()
        return out

    before = snapshot()
    for _ in range(20):
        assert client.post(SIMULATE_URL, json=BASE_BODY).status_code == 200
    after = snapshot()
    assert before == after, f"table rows changed: {before} -> {after}"

def test_ac1_transaction_is_read_only_at_database_level(client, seeded, prepared_database):
    """AC1 扩展：写操作在只读事务里会被 PostgreSQL 直接拒绝。"""
    from sqlalchemy import text

    insert_sql = (
        "INSERT INTO comm_calc_record "
        "(id, org_id, site_id, created_at, created_by, updated_at, contract_id, "
        "total_cents, settled_cents) "
        "VALUES (gen_random_uuid(), gen_random_uuid(), gen_random_uuid(), "
        "now(), gen_random_uuid(), now(), 'probe', 0, 0)"
    )
    with prepared_database.read_only_session() as session:
        session.execute(text("SELECT count(*) FROM comm_calc_record")).scalar_one()
        try:
            session.execute(text(insert_sql))
        except Exception as exc:
            assert "read-only" in str(exc).lower(), f"unexpected error: {exc}"
        else:
            raise AssertionError("read-only transaction allowed INSERT")
