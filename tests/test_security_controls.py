"""安全前置条件的负向用例：配置不满足时必须让进程起不来（fail-closed）。

对应评审意见 [safety]：
  - x-iam-roles 可被任何客户端自称 admin；
  - 默认进程内限流在多实例下把 60/min 放大成 N x 60。
这两条都必须由启动自检拦住，而不是靠部署文档口头约定。
"""
from __future__ import annotations

import pytest

from app.config import ConfigError, Settings
from app.main import create_app
from app.ratelimit import build_limiter

# 占位连接串（不存在的域名，不含任何凭据）：这些用例只验证配置校验，不连库。
_DB_URL = "postgresql+psycopg://db.example.invalid/commission"


def _base(**overrides) -> Settings:
    """构造一个各项都合法的基准配置，再按用例覆盖单点。"""
    kwargs = dict(
        database_url=_DB_URL,
        iam_mode="header-mock",
        allow_insecure_header_iam=True,
        deployment_mode="single",
    )
    kwargs.update(overrides)
    return Settings(**kwargs)


def test_baseline_config_passes_startup_validation():
    """反向对照：基准配置必须通过，否则后面的负向用例可能只是在测别的错。"""
    _base().validate_for_startup()


def test_header_mock_without_explicit_optin_fails_startup():
    """身份桩默认必须关闭：没显式开关就启动失败。"""
    settings = _base(allow_insecure_header_iam=False)
    with pytest.raises(ConfigError) as exc:
        settings.validate_for_startup()
    assert "COMMISSION_ALLOW_INSECURE_HEADER_IAM" in str(exc.value)


def test_default_iam_mode_is_external_not_header_mock():
    """不设置环境变量时默认走 external，绝不默认信任请求头。"""
    import os

    saved = os.environ.pop("COMMISSION_IAM_MODE", None)
    try:
        assert Settings(database_url=_DB_URL).iam_mode == "external"
    finally:
        if saved is not None:
            os.environ["COMMISSION_IAM_MODE"] = saved


def test_external_iam_without_introspect_url_fails_startup():
    """external 模式必须接真实 IAM：缺内省地址就启动失败，不静默回退请求头。"""
    settings = _base(iam_mode="external", iam_introspect_url="")
    with pytest.raises(ConfigError) as exc:
        settings.validate_for_startup()
    assert "COMMISSION_IAM_INTROSPECT_URL" in str(exc.value)


def test_header_mock_rejected_in_multi_instance_deployment():
    """身份桩不得进多实例：多实例下没有任何共享校验。"""
    settings = _base(deployment_mode="multi", redis_url="redis://127.0.0.1:6379/0")
    with pytest.raises(ConfigError) as exc:
        settings.validate_for_startup()
    assert "多实例" in str(exc.value)


def test_multi_instance_without_redis_fails_startup():
    """多实例 + 无 Redis → 启动失败（进程内限流会被实例数放大）。"""
    settings = _base(
        iam_mode="external",
        iam_introspect_url="https://iam.internal/introspect",
        deployment_mode="multi",
        redis_url="",
    )
    with pytest.raises(ConfigError) as exc:
        settings.validate_for_startup()
    assert "COMMISSION_REDIS_URL" in str(exc.value)


def test_multi_instance_limiter_refuses_in_process_fallback():
    """即使绕过配置校验，build_limiter 也不会在多实例下退回进程内窗口。"""
    settings = _base(
        deployment_mode="multi",
        redis_url="",
    )
    with pytest.raises(ConfigError):
        build_limiter(settings)


def test_create_app_fails_fast_on_unsafe_config():
    """create_app() 必须先跑启动自检：不安全配置连 app 都构建不出来。"""
    settings = _base(allow_insecure_header_iam=False)
    with pytest.raises(ConfigError):
        create_app(settings=settings)


def test_unknown_iam_mode_rejected():
    settings = _base(iam_mode="trust-me")
    with pytest.raises(ConfigError) as exc:
        settings.validate_for_startup()
    assert "COMMISSION_IAM_MODE" in str(exc.value)


def test_unknown_deployment_mode_rejected():
    settings = _base(deployment_mode="cluster")
    with pytest.raises(ConfigError) as exc:
        settings.validate_for_startup()
    assert "COMMISSION_DEPLOYMENT_MODE" in str(exc.value)
