"""pytest 夹具。

测试库连接串通过环境变量 COMMISSION_TEST_DATABASE_URL 提供；
未提供时全部用例跳过（skip），避免在没有数据库的环境里给出假绿。
"""
from __future__ import annotations

import os

# 必须在 import app.* 之前设置：app.main 在模块级按环境变量构建默认 app，
# 生产默认 iam_mode=external（fail-closed）。测试显式切到 header-mock 身份桩，
# 并打开「允许不安全身份桩」开关——这样测试环境的选择是白纸黑字的，
# 不会因为某个默认值悄悄变化而让套件在信任请求头的状态下继续绿。
os.environ.setdefault("COMMISSION_IAM_MODE", "header-mock")
os.environ.setdefault("COMMISSION_ALLOW_INSECURE_HEADER_IAM", "1")
os.environ.setdefault("COMMISSION_DEPLOYMENT_MODE", "single")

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


def test_settings(prepared_database, rate_limit_per_minute: int = 60) -> Settings:
    """测试专用配置。

    这里显式启用 header-mock 身份桩：它会信任客户端自带的角色头，因此生产默认
    iam_mode=external 且 Settings.validate_for_startup() 要求显式开关。测试集中在这
    一处打开，避免把「信任请求头」这件事散落到各个夹具里而看不出是测试专用。
    """
    return Settings(
        database_url=prepared_database.engine.url.render_as_string(hide_password=False),
        rate_limit_per_minute=rate_limit_per_minute,
        iam_mode="header-mock",
        allow_insecure_header_iam=True,
        deployment_mode="single",
    )


@pytest.fixture()
def client(prepared_database):
    settings = test_settings(prepared_database)
    app = create_app(settings=settings, database=prepared_database)
    with TestClient(app) as c:
        c.headers.update(SALES_HEADERS)
        yield c


@pytest.fixture()
def anon_client(prepared_database):
    """不带任何默认身份头的客户端（用于验证缺少身份 → 401）。"""
    settings = test_settings(prepared_database)
    app = create_app(settings=settings, database=prepared_database)
    with TestClient(app) as c:
        yield c

@pytest.fixture()
def client_high_limit(prepared_database):
    """限流阈值拉高的客户端：AC1 要连续调用 100 次且全部成功，
    限流本身由 tests/test_rate_limit.py 单独验证。"""
    settings = test_settings(prepared_database, rate_limit_per_minute=100000)
    app = create_app(settings=settings, database=prepared_database)
    with TestClient(app) as c:
        c.headers.update(SALES_HEADERS)
        yield c
