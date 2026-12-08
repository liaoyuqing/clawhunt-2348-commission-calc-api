"""FastAPI 应用：POST /api/admin/commission/simulate

关键约束：
  * 整个处理过程在 READ ONLY 事务中执行，绝不写数据库；
  * 业务员只能试算已生效版本，试算草稿版本返回 403；
  * 限流每人每分钟 60 次；
  * 金额范围 0 ~ 10^11 分，折扣 0 ~ 10000 bp，assist_count 0 ~ 2。
"""
from __future__ import annotations

import os
import uuid
from contextlib import asynccontextmanager
from datetime import datetime, timezone

from fastapi import Depends, FastAPI, Header, Request
from fastapi.responses import JSONResponse

from .config import Settings
from .db import Database
from .engine import SimulationError, simulate
from .iam import IamError, Principal, build_resolver
from .ratelimit import RateLimitExceeded, build_limiter
from .repository import (
    get_draft_version,
    get_version,
    list_rules_for_version,
    pick_active_version_by_date,
)
from .schemas import SimulateRequest, SimulateResponse


def create_app(settings: Settings | None = None, database: Database | None = None) -> FastAPI:
    settings = settings or Settings()
    # 启动自检必须先于任何组件构建：配置不满足安全前置条件就让进程起不来，
    # 避免带着「身份可被自称」或「限流可被实例数放大」的状态对外服务。
    settings.validate_for_startup()
    db = database or Database(settings.require_database_url())
    iam_resolver = build_resolver(settings)
    limiter = build_limiter(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        yield
        db.dispose()

    app = FastAPI(
        title="会员空间平台 · 提成试算接口",
        version="1.0.0",
        description="供规则编辑者与业务员在不产生任何记录的情况下试算提成。",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.database = db
    app.state.limiter = limiter

    def _error(status: int, code: str, message: str, detail=None) -> JSONResponse:
        payload = {"code": code, "message": message}
        if detail is not None:
            payload["detail"] = detail
        return JSONResponse(status_code=status, content=payload)

    @app.exception_handler(IamError)
    async def _iam_error_handler(request: Request, exc: IamError):
        return _error(exc.http_status, exc.code, exc.message)

    @app.exception_handler(SimulationError)
    async def _sim_error_handler(request: Request, exc: SimulationError):
        return _error(exc.http_status, exc.code, exc.message, exc.detail)

    @app.exception_handler(RateLimitExceeded)
    async def _rate_error_handler(request: Request, exc: RateLimitExceeded):
        response = _error(
            429, "RATE_LIMIT_EXCEEDED", str(exc), {"limit": exc.limit, "retry_after": exc.retry_after}
        )
        response.headers["Retry-After"] = str(exc.retry_after)
        return response

    def resolve_principal(
        x_iam_user_id: str | None = Header(default=None),
        x_iam_roles: str | None = Header(default=None),
        x_iam_org_id: str | None = Header(default=None),
        x_iam_site_id: str | None = Header(default=None),
    ) -> Principal:
        class _H:
            pass

        h = _H()
        h.get = lambda k: {
            "x-iam-user-id": x_iam_user_id,
            "x-iam-roles": x_iam_roles,
            "x-iam-org-id": x_iam_org_id,
            "x-iam-site-id": x_iam_site_id,
        }.get(k)
        return iam_resolver.resolve_principal(h)

    @app.post(
        "/api/admin/commission/simulate",
        response_model=SimulateResponse,
        status_code=200,
        tags=["commission"],
    )
    def simulate_commission(
        payload: SimulateRequest,
        request: Request,
        principal: Principal = Depends(resolve_principal),
    ):
        """只读试算：不写库、不产生记录。"""
        limiter.check(principal.user_id)

        org_id = uuid.UUID(principal.org_id)
        site_id = uuid.UUID(principal.site_id)

        with db.read_only_session() as session:
            version = None
            selected_by = ""
            if payload.draft_version_id is not None:
                # 草稿版本：只有规则编辑者可以试算，业务员 403。
                if not principal.can_simulate_draft:
                    raise IamError(
                        "DRAFT_VERSION_FORBIDDEN",
                        "业务员只能试算已生效版本，草稿版本仅规则编辑者可试算",
                        403,
                    )
                version = get_draft_version(session, payload.draft_version_id)
                selected_by = "draft_version_id"
            elif payload.version_id is not None:
                version = get_version(session, payload.version_id)
                selected_by = "version_id"
            else:
                version = pick_active_version_by_date(
                    session, payload.signed_date, org_id, site_id
                )
                selected_by = "signed_date"

            if version is None:
                raise SimulationError(
                    "VERSION_NOT_FOUND",
                    "未找到可试算的提成规则版本",
                    404,
                    {
                        "version_id": str(payload.version_id) if payload.version_id else None,
                        "draft_version_id": str(payload.draft_version_id),
                        "signed_date": payload.signed_date.isoformat(),
                    },
                )

            if payload.draft_version_id is None and version.status != "active":
                # 业务员指定 version_id 但该版本不是已生效版本 → 403。
                if not principal.can_simulate_draft:
                    raise IamError(
                        "DRAFT_VERSION_FORBIDDEN",
                        "业务员只能试算已生效版本，草稿版本仅规则编辑者可试算",
                        403,
                        {"version_status": version.status},
                    )

            rules = list_rules_for_version(session, version.id)
            if not rules:
                raise SimulationError(
                    "RULE_NOT_FOUND",
                    "该版本下没有可用的规则行",
                    404,
                    {"version_id": str(version.id)},
                )

            matched = _match_rule(rules, payload)
            if matched is None:
                raise SimulationError(
                    "RULE_NOT_MATCHED",
                    "没有命中任何规则行，请检查成交类型 / 会员等级 / 空间类型 / 租期 / 线索来源",
                    422,
                    {
                        "candidates": [
                            {
                                "rule_id": str(r.id),
                                "priority": r.priority,
                                "deal_type": r.deal_type,
                                "membership_level": r.membership_level,
                                "space_type": r.space_type,
                                "lease_months_min": r.lease_months_min,
                                "lease_months_max": r.lease_months_max,
                                "lead_source": r.lead_source,
                            }
                            for r in rules
                        ],
                    },
                )

            result = simulate(payload, version, matched)

        response = SimulateResponse(
            request_id=str(uuid.uuid4()),
            simulated_at=datetime.now(timezone.utc),
            actor={
                "user_id": principal.user_id,
                "roles": list(principal.roles),
                "org_id": principal.org_id,
                "site_id": principal.site_id,
            },
            version={
                "id": version.id,
                "name": version.name,
                "status": version.status,
                "effective_from": version.effective_from,
                "effective_to": version.effective_to,
                "selected_by": selected_by,
            },
            matched_rule={
                "id": result.rule.id,
                "priority": result.rule.priority,
                "seq": result.rule.seq,
                "deal_type": result.rule.deal_type,
                "membership_level": result.rule.membership_level,
                "space_type": result.rule.space_type,
                "lease_months_min": result.rule.lease_months_min,
                "lease_months_max": result.rule.lease_months_max,
                "lead_source": result.rule.lead_source,
                "basis": result.rule.basis,
                "rate_bp": result.rule.rate_bp,
                "fixed_amount_cents": result.rule.fixed_amount_cents,
                "tier_mode": result.rule.tier_mode,
                "cap_cents": result.rule.cap_cents,
                "min_cents": result.rule.min_cents,
            },
            tier=(
                {
                    "id": result.tier.id,
                    "seq": result.tier.seq,
                    "cumulative_from_cents": result.tier.cumulative_from_cents,
                    "cumulative_to_cents": result.tier.cumulative_to_cents,
                    "rate_bp": result.tier.rate_bp,
                }
                if result.tier
                else None
            ),
            basis=result.basis,
            commission=result.commission,
            allocations=[
                {
                    "role": a.role,
                    "user_id": a.user_id,
                    "share_bp": a.share_bp,
                    "amount_cents": a.amount_cents,
                }
                for a in result.allocations
            ],
            total_cents=result.total_cents,
            trace=[
                {
                    "step": s.step,
                    "code": s.code,
                    "title": s.title,
                    "detail": s.detail,
                    "amount_cents": s.amount_cents,
                    "running_cents": s.running_cents,
                }
                for s in result.trace
            ],
            explanation=result.explanation,
        )
        return response

    @app.get("/healthz")
    def healthz():
        return {"status": "ok", "version": app.version}

    return app


def _match_rule(rules, payload: SimulateRequest):
    """确定性命中：条件全匹配 + lead_source 精确优先于不限，priority 小者优先。"""
    matches = []
    for rule in rules:
        if rule.deal_type != payload.deal_type:
            continue
        if rule.membership_level != payload.membership_level:
            continue
        if rule.space_type != payload.space_type:
            continue
        if not (rule.lease_months_min <= payload.lease_months <= rule.lease_months_max):
            continue
        if rule.lead_source is not None and rule.lead_source != payload.lead_source:
            continue
        matches.append(rule)
    if not matches:
        return None
    matches.sort(
        key=lambda r: (
            0 if r.lead_source is not None else 1,
            r.priority,
            r.seq,
        )
    )
    return matches[0]


app = None


def _maybe_build_default_app():
    """仅在配置了数据库连接时创建默认 app（便于 uvicorn 启动）。"""
    global app
    if os.environ.get("COMMISSION_DATABASE_URL"):
        app = create_app()


_maybe_build_default_app()
