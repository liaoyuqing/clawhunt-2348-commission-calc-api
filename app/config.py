"""应用配置：所有可调参数只从环境变量读取，仓库内不保存任何密钥。

启动前必须调用 validate_for_startup()：任何一条安全前置条件不满足就直接抛错让进程
起不来（fail-closed），而不是带着不安全默认值上线。
"""
from __future__ import annotations

import os


class ConfigError(RuntimeError):
    """配置不满足安全前置条件。启动即失败，不允许降级运行。"""


IAM_MODE_HEADER_MOCK = "header-mock"
IAM_MODE_EXTERNAL = "external"
ALLOWED_IAM_MODES = (IAM_MODE_HEADER_MOCK, IAM_MODE_EXTERNAL)

DEPLOY_SINGLE = "single"
DEPLOY_MULTI = "multi"
ALLOWED_DEPLOYMENT_MODES = (DEPLOY_SINGLE, DEPLOY_MULTI)


def _env_flag(name: str) -> bool:
    return os.environ.get(name, "").strip().lower() in ("1", "true", "yes", "on")


class Settings:
    """集中式配置对象。测试可传入 overrides 覆盖个别参数。"""

    def __init__(self, **overrides: object) -> None:
        self.database_url: str = os.environ.get("COMMISSION_DATABASE_URL", "")
        self.redis_url: str = os.environ.get("COMMISSION_REDIS_URL", "")
        self.rate_limit_per_minute: int = int(
            os.environ.get("COMMISSION_RATE_LIMIT_PER_MINUTE", "60")
        )
        self.rate_limit_window_seconds: int = int(
            os.environ.get("COMMISSION_RATE_LIMIT_WINDOW_SECONDS", "60")
        )
        # 默认 external（fail-closed）：不显式选择测试桩，就必须接真实 IAM。
        self.iam_mode: str = os.environ.get("COMMISSION_IAM_MODE", IAM_MODE_EXTERNAL)
        self.iam_introspect_url: str = os.environ.get(
            "COMMISSION_IAM_INTROSPECT_URL", ""
        )
        # 身份桩只能显式开启，且只能单实例。
        self.allow_insecure_header_iam: bool = _env_flag(
            "COMMISSION_ALLOW_INSECURE_HEADER_IAM"
        )
        # 多实例部署时限流必须走 Redis，否则每实例各算一份，阈值被放大 N 倍。
        self.deployment_mode: str = os.environ.get(
            "COMMISSION_DEPLOYMENT_MODE", DEPLOY_SINGLE
        )
        self.default_org_id: str = os.environ.get(
            "COMMISSION_DEFAULT_ORG_ID", "11111111-1111-4111-8111-111111111111"
        )
        self.default_site_id: str = os.environ.get(
            "COMMISSION_DEFAULT_SITE_ID", "22222222-2222-4222-8222-222222222222"
        )
        for key, value in overrides.items():
            setattr(self, key, value)

    # --- 安全前置条件 -------------------------------------------------

    def validate_for_startup(self) -> None:
        """启动自检。任何一条不满足都抛 ConfigError，让进程起不来。

        覆盖三类风险：
          1. 身份被客户端自称：header-mock 桩默认关闭，开启需显式开关；
          2. 身份桩进生产：多实例禁止使用身份桩；
          3. 限流被实例数放大：多实例必须配置 Redis 后端。
        """
        if self.iam_mode not in ALLOWED_IAM_MODES:
            raise ConfigError(
                f"COMMISSION_IAM_MODE 只接受 {ALLOWED_IAM_MODES}，收到 {self.iam_mode!r}"
            )
        if self.deployment_mode not in ALLOWED_DEPLOYMENT_MODES:
            raise ConfigError(
                "COMMISSION_DEPLOYMENT_MODE 只接受 "
                f"{ALLOWED_DEPLOYMENT_MODES}，收到 {self.deployment_mode!r}"
            )

        if self.iam_mode == IAM_MODE_HEADER_MOCK:
            if not self.allow_insecure_header_iam:
                raise ConfigError(
                    "header-mock 身份桩会信任客户端自带的角色头，只允许测试/演示使用。"
                    "必须显式设置 COMMISSION_ALLOW_INSECURE_HEADER_IAM=1 才可启用。"
                )
            if self.deployment_mode != DEPLOY_SINGLE:
                raise ConfigError(
                    "header-mock 身份桩只能单实例运行：多实例下没有任何共享校验，"
                    "等于把角色判定完全交给调用方。"
                )
        else:
            if not self.iam_introspect_url:
                raise ConfigError(
                    "iam_mode=external 必须配置 COMMISSION_IAM_INTROSPECT_URL，"
                    "指向 S2-IAM 的令牌内省接口；未配置时启动失败，"
                    "不得回退到信任请求头。"
                )

        if self.deployment_mode == DEPLOY_MULTI and not self.redis_url:
            raise ConfigError(
                "多实例部署必须配置 COMMISSION_REDIS_URL：进程内限流在多实例下"
                "每个实例各记一份，实际阈值被放大到 实例数 x 每分钟上限。"
            )

    def require_database_url(self) -> str:
        if not self.database_url:
            raise ConfigError(
                "缺少数据库连接：请通过环境变量 COMMISSION_DATABASE_URL 指定连接串"
            )
        return self.database_url
