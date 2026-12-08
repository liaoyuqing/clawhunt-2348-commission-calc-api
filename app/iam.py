"""身份与角色（对接点：S2-IAM）。

本单不依赖 S2-IAM 的线上服务，默认使用 header 桩：从请求头解析当前操作者。
接入真实 IAM 时只需实现同样的 resolve_principal() 契约，把 HeaderIamResolver
换成调用 IAM 服务的实现即可，接口层与试算逻辑不受影响。
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field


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
    """接口桩：从请求头读取身份。真实 IAM 接入点见 README「对接点」一节。"""

    def __init__(self, default_org_id: str, default_site_id: str) -> None:
        self.default_org_id = default_org_id
        self.default_site_id = default_site_id

    def resolve_principal(self, headers) -> Principal:
        user_id = (headers.get(HEADER_USER_ID) or "").strip()
        if not user_id:
            raise IamError("IAM_IDENTITY_MISSING", "缺少身份信息：请携带 IAM 用户标识请求头", 401)
        raw_roles = headers.get(HEADER_ROLES) or ""
        roles = tuple(r.strip() for r in raw_roles.split(",") if r.strip())
        if not roles:
            raise IamError("IAM_ROLE_MISSING", "缺少角色信息：请携带角色列表请求头", 403)
        org_id = (headers.get(HEADER_ORG_ID) or self.default_org_id).strip()
        site_id = (headers.get(HEADER_SITE_ID) or self.default_site_id).strip()
        return Principal(
            user_id=user_id, roles=roles, org_id=org_id, site_id=site_id
        )


def build_resolver(settings) -> HeaderIamResolver:
    return HeaderIamResolver(settings.default_org_id, settings.default_site_id)
