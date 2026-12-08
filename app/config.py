"""应用配置：所有可调参数只从环境变量读取，仓库内不保存任何密钥。"""
from __future__ import annotations

import os


class Settings:
    """集中式配置对象。测试可传入 overrides 覆盖个别参数。"""

    def __init__(self, **overrides: object) -> None:
        self.database_url: str = os.environ.get("COMMISSION_DATABASE_URL", "")
        self.redis_url: str = os.environ.get("COMMISSION_REDIS_URL", "")
        self.rate_limit_per_minute: int = int(os.environ.get("COMMISSION_RATE_LIMIT_PER_MINUTE", "60"))
        self.rate_limit_window_seconds: int = int(os.environ.get("COMMISSION_RATE_LIMIT_WINDOW_SECONDS", "60"))
        self.iam_mode: str = os.environ.get("COMMISSION_IAM_MODE", "header-mock")
        self.default_org_id: str = os.environ.get(
            "COMMISSION_DEFAULT_ORG_ID", "11111111-1111-4111-8111-111111111111"
        )
        self.default_site_id: str = os.environ.get(
            "COMMISSION_DEFAULT_SITE_ID", "22222222-2222-4222-8222-222222222222"
        )
        for key, value in overrides.items():
            setattr(self, key, value)

    def require_database_url(self) -> str:
        if not self.database_url:
            raise RuntimeError(
                "缺少数据库连接：请通过环境变量 COMMISSION_DATABASE_URL 指定测试库连接串"
            )
        return self.database_url
