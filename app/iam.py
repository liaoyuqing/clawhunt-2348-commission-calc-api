"""身份与角色（对接点：S2-IAM）。

两种模式，由 COMMISSION_IAM_MODE 决定，启动时由 Settings.validate_for_startup() 把关：

  header-mock  测试/演示专用桩，从请求头读身份。会信任客户端自带的角色头，
               因此默认关闭，必须显式 COMMISSION_ALLOW_INSECURE_HEADER_IAM=1，
               且只允许单实例部署。**不得用于生产。**
  external     生产模式。必须配置 COMMISSION_IAM_INTROSPECT_URL 指向 S2-IAM 令牌
               内省接口，角色以 IAM 返回为准，绝不回退到请求头。
"""
from __future__ import annotations

from dataclasses import dataclass

from .config import IAM_MODE_HEADER_MOCK, ConfigError


ROLE_SALES_REP = "sales_rep"
ROLE_RULE_EDITOR = "rule_editor"

HEADER_USER_ID = "x-iam-user-id"
HEADER_ROLES = "x-iam-roles"
HEADER_ORG_ID = "x-iam-org-id"
HEADER_SITE_ID = "x-iam-site-id"


class IamError(Exception):
    def __init__(self, code: str, message: str, http_status: int = 403) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status


@dataclass(frozen=True)
class Principal:
    user_id: str
    roles: tuple[str, ...]
    org_id: str
    site_id: str

    def has_role(self, role: str) -> bool:
        return role in self.roles

    @property
    def can_simulate_draft(self) -> bool:
        """只有规则编辑者可以试算草稿版本。"""
        return ROLE_RULE_EDITOR in self.roles


class HeaderIamResolver:
    """测试/演示用身份桩：从请求头读取身份与角色。

    安全性说明：任何客户端都能自带 x-iam-roles，因此本桩默认关闭。
    Settings.validate_for_startup() 会强制要求显式开关 + 单实例部署。
    生产环境改用 ExternalIamResolver。
    """

    is_test_only = True

    def __init__(self, default_org_id: str, default_site_id: str) -> None:
        self.default_org_id = default_org_id
        self.default_site_id = default_site_id

    def resolve_principal(self, headers) -> Principal:
        user_id = (headers.get(HEADER_USER_ID) or "").strip()
        if not user_id:
            raise IamError(
                "IAM_IDENTITY_MISSING", "缺少身份信息：请携带 IAM 用户标识请求头", 401
            )
        raw_roles = headers.get(HEADER_ROLES) or ""
        roles = tuple(r.strip() for r in raw_roles.split(",") if r.strip())
        if not roles:
            raise IamError(
                "IAM_ROLE_MISSING", "缺少角色信息：请携带角色列表请求头", 403
            )
        org_id = (headers.get(HEADER_ORG_ID) or self.default_org_id).strip()
        site_id = (headers.get(HEADER_SITE_ID) or self.default_site_id).strip()
        return Principal(
            user_id=user_id, roles=roles, org_id=org_id, site_id=site_id
        )


class ExternalIamResolver:
    """生产模式对接点：向 S2-IAM 做令牌内省，角色以 IAM 为准。

    本工单依赖 S2-IAM，尚未拿到其内省接口契约，因此这里只固定接缝与失败语义：
    构造即抛错（启动失败），避免进程在"看起来能跑、实际没校验"的状态下上线。
    接入时按下面注释实现 resolve_principal()，其余代码不用改。
    """

    is_test_only = False

    def __init__(self, introspect_url: str) -> None:
        if not introspect_url:
            raise ConfigError("ExternalIamResolver 需要 S2-IAM 内省接口地址")
        self.introspect_url = introspect_url
        raise ConfigError(
            "iam_mode=external 已配置，但 ExternalIamResolver 尚未实现：本工单依赖"
            " S2-IAM，需按 app/iam.py 中该类的注释对接令牌内省接口后再上线。"
        )

    def resolve_principal(self, headers) -> Principal:  # pragma: no cover
        # 接入 S2-IAM 后：
        #   1. 从 Authorization 头取 Bearer 令牌；
        #   2. POST {introspect_url} 换取 user_id / roles / org_id / site_id；
        #   3. 校验 org_id/site_id 落在该用户的数据范围内；
        #   4. 返回 Principal(...)；令牌无效时抛 IamError(401)。
        raise NotImplementedError("接入 S2-IAM 令牌内省接口后实现")


def build_resolver(settings):
    """按模式选择解析器。校验已在 Settings.validate_for_startup() 完成。"""
    if settings.iam_mode == IAM_MODE_HEADER_MOCK:
        return HeaderIamResolver(settings.default_org_id, settings.default_site_id)
    return ExternalIamResolver(settings.iam_introspect_url)
