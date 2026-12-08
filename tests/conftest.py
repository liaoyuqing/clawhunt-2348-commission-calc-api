"""pytest 夹具。

测试库连接串通过环境变量 COMMISSION_TEST_DATABASE_URL 提供；
未提供时全部用例跳过（skip），避免在没有数据库的环境里给出假绿。
"""
from __future__ import annotations

import os

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.db import Database
from app.main import create_app
from app.models import Base
from tests.seed_data import (
    EDITOR_HEADERS,
    ORG_ID,
    SALES_HEADERS,
    SITE_ID,
    count_calc_records,
    seed_rules,
)

__all__ = ["EDITOR_HEADERS", "SALES_HEADERS", "ORG_ID", "SITE_ID", "count_calc_records"]


def _database_url() -> str:
    return os.environ.get("COMMISSION_TEST_DATABASE_URL", "")


@pytest.fixture(scope="session")
def database_url() -> str:
    url = _database_url()
    if not url:
        pytest.skip("未提供 COMMISSION_TEST_DATABASE_URL，跳过需要真实数据库的用例")
    return url


@pytest.fixture(scope="session")
def prepared_database(database_url: str):
    """在真实 PostgreSQL 16 上建表。"""
    db = Database(database_url)
    Base.metadata.drop_all(db.engine)
    Base.metadata.create_all(db.engine)
    yield db
    db.dispose()


@pytest.fixture()
def seeded(prepared_database):
    """每个用例独立的规则数据；返回关键 id。"""
    return seed_rules(prepared_database)


@pytest.fixture()
def client(prepared_database):
    settings = Settings(
        database_url=prepared_database.engine.url.render_as_string(hide_password=False),
        rate_limit_per_minute=60,
    )
    app = create_app(settings=settings, database=prepared_database)
    with TestClient(app) as c:
        c.headers.update(SALES_HEADERS)
        yield c


@pytest.fixture()
def anon_client(prepared_database):
    """不带任何默认身份头的客户端（用于验证缺少身份 → 401）。"""
    settings = Settings(
        database_url=prepared_database.engine.url.render_as_string(hide_password=False),
        rate_limit_per_minute=60,
    )
    app = create_app(settings=settings, database=prepared_database)
    with TestClient(app) as c:
        yield c

@pytest.fixture()
def client_high_limit(prepared_database):
    """限流阈值拉高的客户端：AC1 要连续调用 100 次且全部成功，
    限流本身由 tests/test_rate_limit.py 单独验证。"""
    settings = Settings(
        database_url=prepared_database.engine.url.render_as_string(hide_password=False),
        rate_limit_per_minute=100000,
    )
    app = create_app(settings=settings, database=prepared_database)
    with TestClient(app) as c:
        c.headers.update(SALES_HEADERS)
        yield c
