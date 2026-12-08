"""提成试算引擎：纯函数式计算，不触碰数据库。

计算顺序（每一步都会写进 trace）：
  1. 计提基数 base = 收款 - 不计提金额
  2. 折扣后基数 discounted = base * (10000 - discount_bp) // 10000
  3. 费率 rate_bp：阶梯模式按累计已计提落档，否则取规则行费率
  4. 毛提成 gross = discounted * rate_bp // 10000 + 固定金额
  5. 合同封顶：合同已计提 + 本笔 <= 合同封顶
  6. 下限 / 上限修正
  7. 分配：主业务员份额 + 协助池（无人协助时协助池归主业务员）

金额一律以「分」为整数；除法一律向下取整，池内剩余分按「最大余数法」补齐，
保证分配合计恰好等于提成总额，不丢分也不多分。
"""
from __future__ import annotations

import uuid
from dataclasses import dataclass, field

from .schemas import SimulateRequest


class SimulationError(Exception):
    """业务级错误（参数范围、命中失败、越权）。"""

    def __init__(self, code: str, message: str, http_status: int = 422, detail=None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status
        self.detail = detail


@dataclass
class RuleRow:
    id: uuid.UUID
    priority: int
    seq: int
    deal_type: str
    membership_level: str
    space_type: str
    lease_months_min: int
    lease_months_max: int
    lead_source: str | None
    basis: str
    rate_bp: int
    fixed_amount_cents: int
    tier_mode: str
    cap_cents: int | None
    min_cents: int | None
    contract_cap_cents: int | None
    tiers: list["TierRow"] = field(default_factory=list)
    allocations: list["AllocRow"] = field(default_factory=list)


@dataclass
class TierRow:
    id: uuid.UUID
    seq: int
    cumulative_from_cents: int
    cumulative_to_cents: int | None
    rate_bp: int


@dataclass
class AllocRow:
    role: str
    share_bp: int


@dataclass
class VersionRow:
    id: uuid.UUID
    name: str
    status: str
    effective_from: object
    effective_to: object | None
    selected_by: str


@dataclass
class TraceStep:
    step: int
    code: str
    title: str
    detail: str
    amount_cents: int | None = None
    running_cents: int | None = None


@dataclass
class AllocationResult:
    role: str
    user_id: str | None
    slot: str
    share_bp: int
    amount_cents: int


@dataclass
class SimulationResult:
    version: VersionRow
    rule: RuleRow
    tier: TierRow | None
    basis: dict
    commission: dict
    allocations: list[AllocationResult]
    total_cents: int
    trace: list[TraceStep]
    explanation: str


def _allocate_by_largest_remainder(total_cents: int, shares: list[tuple[str, int]]) -> dict[str, int]:
    """按份额（bp）分配总额，使用最大余数法保证合计等于 total_cents。

    shares: [(key, share_bp), ...]，share_bp 之和应为 10000。
    """
    if not shares:
        return {}
    share_sum = sum(s for _, s in shares)
    if share_sum <= 0:
        return {k: 0 for k, _ in shares}
    raw = []
    for key, share_bp in shares:
        numerator = total_cents * share_bp
        floor_value = numerator // share_sum
        remainder = numerator - floor_value * share_sum
        raw.append([key, floor_value, remainder, share_bp])
    allocated = sum(item[1] for item in raw)
    leftover = total_cents - allocated
    # 余数大者优先补 1 分；余数相同按 key 排序，保证结果确定可复算。
    order = sorted(range(len(raw)), key=lambda i: (-raw[i][2], raw[i][0]))
    idx = 0
    while leftover > 0 and order:
        raw[order[idx % len(order)]][1] += 1
        leftover -= 1
        idx += 1
    return {item[0]: item[1] for item in raw}


def _select_tier(rule: RuleRow, cumulative_before_cents: int) -> TierRow | None:
    if rule.tier_mode != "cumulative" or not rule.tiers:
        return None
    ordered = sorted(rule.tiers, key=lambda t: (t.cumulative_from_cents, t.seq))
    for tier in ordered:
        upper = tier.cumulative_to_cents
        if cumulative_before_cents >= tier.cumulative_from_cents and (
            upper is None or cumulative_before_cents < upper
        ):
            return tier
    return None


def simulate(req: SimulateRequest, version: VersionRow, rule: RuleRow) -> SimulationResult:
    """执行一次试算并返回金额、trace 与说明文本。"""
    trace: list[TraceStep] = []
    step = 0

    def add(code: str, title: str, detail: str, amount=None, running=None) -> None:
        nonlocal step
        step += 1
        trace.append(TraceStep(step, code, title, detail, amount, running))

    if req.excluded_cents > req.payment_cents:
        raise SimulationError(
            "EXCLUDED_EXCEEDS_PAYMENT",
            "不计提金额不能大于收款金额",
            422,
            {"payment_cents": req.payment_cents, "excluded_cents": req.excluded_cents},
        )

    # 1) 计提基数
    base = req.payment_cents - req.excluded_cents
    add(
        "basis",
        "计提基数",
        f"收款 {req.payment_cents} 分 - 不计提金额 {req.excluded_cents} 分 = {base} 分",
        base,
        base,
    )

    # 2) 折扣
    discount_factor = 10000 - req.discount_bp
    discounted = base * discount_factor // 10000
    add(
        "discount",
        "折扣",
        f"折扣 {req.discount_bp} bp（万分之 {req.discount_bp}）→ 基数乘以 "
        f"{discount_factor}/10000 = {discounted} 分",
        discounted,
        discounted,
    )

    # 3) 费率（阶梯）
    tier = _select_tier(rule, req.cumulative_before_cents)
    if tier is not None:
        rate_bp = tier.rate_bp
        upper_text = "无上限" if tier.cumulative_to_cents is None else str(tier.cumulative_to_cents)
        add(
            "rate",
            "阶梯费率",
            f"累计已计提 {req.cumulative_before_cents} 分落在阶梯 "
            f"[{tier.cumulative_from_cents}, {upper_text}) 分 → 费率 {rate_bp} bp",
            rate_bp,
            discounted,
        )
    else:
        rate_bp = rule.rate_bp
        if rule.tier_mode == "cumulative":
            note = "（累计已计提未落入任何阶梯，回退到规则行费率）"
        else:
            note = ""
        add(
            "rate",
            "费率",
            f"规则行费率 {rate_bp} bp{note}",
            rate_bp,
            discounted,
        )

    # 4) 毛提成
    gross = discounted * rate_bp // 10000 + rule.fixed_amount_cents
    add(
        "gross",
        "毛提成",
        f"{discounted} 分 × {rate_bp}/10000 = {discounted * rate_bp // 10000} 分"
        + (f"，加固定金额 {rule.fixed_amount_cents} 分" if rule.fixed_amount_cents else "")
        + f" = {gross} 分",
        gross,
        gross,
    )

    # 5) 合同封顶
    contract_capped = False
    if rule.contract_cap_cents is not None:
        room = max(0, rule.contract_cap_cents - req.contract_accrued_cents)
        if gross > room:
            add(
                "contract_cap",
                "合同封顶",
                f"合同封顶 {rule.contract_cap_cents} 分，已计提 {req.contract_accrued_cents} 分，"
                f"剩余额度 {room} 分 < 毛提成 {gross} 分 → 截断为 {room} 分",
                room,
                room,
            )
            gross = room
            contract_capped = True
        else:
            add(
                "contract_cap",
                "合同封顶",
                f"合同封顶 {rule.contract_cap_cents} 分，已计提 {req.contract_accrued_cents} 分，"
                f"剩余额度 {room} 分 ≥ 毛提成 {gross} 分 → 不触发封顶",
                gross,
                gross,
            )
    else:
        add(
            "contract_cap",
            "合同封顶",
            "该规则未配置合同封顶，按合同已计提 "
            f"{req.contract_accrued_cents} 分不额外截断",
            gross,
            gross,
        )

    # 6) 下限 / 上限
    min_applied = False
    cap_applied = False
    if rule.min_cents is not None and gross < rule.min_cents:
        add(
            "min",
            "下限",
            f"下限 {rule.min_cents} 分 > 当前 {gross} 分 → 抬升为 {rule.min_cents} 分",
            rule.min_cents,
            rule.min_cents,
        )
        gross = rule.min_cents
        min_applied = True
    if rule.cap_cents is not None and gross > rule.cap_cents:
        add(
            "cap",
            "上限",
            f"上限 {rule.cap_cents} 分 < 当前 {gross} 分 → 截断为 {rule.cap_cents} 分",
            rule.cap_cents,
            rule.cap_cents,
        )
        gross = rule.cap_cents
        cap_applied = True
    if rule.min_cents is None and rule.cap_cents is None:
        add("limit", "上下限", "该规则未配置下限与上限，金额不做修正", gross, gross)

    # 7) 分配：先按角色份额切分总额，再把协助池按 assist_count 平分
    alloc_rows = sorted(rule.allocations, key=lambda a: a.role)
    role_shares = [(a.role, a.share_bp) for a in alloc_rows]
    role_amounts = _allocate_by_largest_remainder(gross, role_shares)

    allocations: list[AllocationResult] = []
    person_total = 0

    principal_bucket = role_amounts.get("principal", 0)
    principal_share_bp = next((s for r, s in role_shares if r == "principal"), 0)
    assist_share_bp = next((s for r, s in role_shares if r == "assist"), 0)
    assist_bucket = role_amounts.get("assist", 0)
    principal_user = req.principal_user_id or None

    if req.assist_count == 0 and assist_bucket > 0:
        # 没有协助人：协助池全额转给主业务员，不凭空消失
        add(
            "alloc_assist",
            "协助池",
            f"协助池份额 {assist_bucket} 分；本次 assist_count=0，协助池全额归主业务员",
            assist_bucket,
            principal_bucket + assist_bucket,
        )
        principal_bucket += assist_bucket
        principal_share_bp += assist_share_bp
        assist_bucket = 0

    if principal_bucket > 0 or "principal" in role_amounts:
        allocations.append(
            AllocationResult("principal", principal_user, "主业务员", principal_share_bp, principal_bucket)
        )
        person_total += principal_bucket
        add(
            "alloc_principal",
            "主业务员份额",
            f"主业务员分得 {principal_bucket} 分",
            principal_bucket,
            principal_bucket,
        )

    if req.assist_count > 0 and assist_bucket > 0:
        keys = [f"assist_{i + 1}" for i in range(req.assist_count)]
        split = _allocate_by_largest_remainder(assist_bucket, [(k, 1) for k in keys])
        user_ids = list(req.assist_user_ids or [])
        for i, key in enumerate(keys):
            amount = split.get(key, 0)
            uid = user_ids[i] if i < len(user_ids) else None
            allocations.append(
                AllocationResult("assist", uid, f"协助业务员{i + 1}", assist_share_bp, amount)
            )
            person_total += amount
        add(
            "alloc_assist",
            "协助池",
            f"协助池 {assist_bucket} 分，按 assist_count={req.assist_count} 平分："
            + "，".join(f"{k}={split.get(k, 0)} 分" for k in keys),
            assist_bucket,
            person_total,
        )

    for role, share_bp in role_shares:
        if role in ("principal", "assist"):
            continue
        amount = role_amounts.get(role, 0)
        allocations.append(AllocationResult(role, None, "平台留存", share_bp, amount))
        add(
            "alloc_other",
            "非人员份额",
            f"非人员份额 {role} {share_bp} bp → {amount} 分（平台留存，不计入人员合计）",
            amount,
            person_total,
        )

    total_cents = person_total
    add(
        "total",
        "合计",
        f"分给人员的提成合计 {total_cents} 分（毛提成 {gross} 分）",
        total_cents,
        total_cents,
    )
    basis = {
        "payment_cents": req.payment_cents,
        "excluded_cents": req.excluded_cents,
        "contract_accrued_cents": req.contract_accrued_cents,
        "cumulative_before_cents": req.cumulative_before_cents,
        "discount_bp": req.discount_bp,
        "base_cents": base,
        "discounted_cents": discounted,
    }
    commission = {
        "gross_cents": gross,
        "cap_cents": rule.cap_cents,
        "min_cents": rule.min_cents,
        "cap_applied": cap_applied,
        "min_applied": min_applied,
    }

    explanation = _build_explanation(req, version, rule, tier, basis, commission, allocations, total_cents)
    return SimulationResult(
        version=version,
        rule=rule,
        tier=tier,
        basis=basis,
        commission=commission,
        allocations=allocations,
        total_cents=total_cents,
        trace=trace,
        explanation=explanation,
    )


def _build_explanation(
    req, version, rule, tier, basis, commission, allocations, total_cents
) -> str:
    lines = []
    lines.append(
        f"命中版本《{version.name}》（{version.status}，生效日 {version.effective_from}），"
        f"选择方式 {version.selected_by}。"
    )
    lines.append(
        f"命中规则行（优先级 {rule.priority}，序 {rule.seq}）：成交类型 {rule.deal_type} / "
        f"会员等级 {rule.membership_level} / 空间类型 {rule.space_type} / "
        f"租期 {rule.lease_months_min}~{rule.lease_months_max} 月 / "
        f"线索来源 {rule.lead_source or '不限'}。"
    )
    lines.append(
        f"计提基数 = 收款 {basis['payment_cents']} 分 - 不计提 {basis['excluded_cents']} 分 "
        f"= {basis['base_cents']} 分；折扣 {basis['discount_bp']} bp 后 = "
        f"{basis['discounted_cents']} 分。"
    )
    if tier is not None:
        lines.append(
            f"阶梯费率：累计已计提 {basis['cumulative_before_cents']} 分落在 "
            f"[{tier.cumulative_from_cents}, {tier.cumulative_to_cents if tier.cumulative_to_cents is not None else '无上限'}) 分，"
            f"费率 {tier.rate_bp} bp。"
        )
    else:
        lines.append(f"费率 {rule.rate_bp} bp。")
    limit_bits = []
    if commission["cap_applied"]:
        limit_bits.append(f"触发上限 {commission['cap_cents']} 分")
    if commission["min_applied"]:
        limit_bits.append(f"触发下限 {commission['min_cents']} 分")
    if limit_bits:
        lines.append("金额修正：" + "、".join(limit_bits) + "。")
    parts = []
    for alloc in allocations:
        who = alloc.user_id or alloc.slot
        parts.append(f"{who} {alloc.amount_cents} 分")
    lines.append("分配：" + "，".join(parts) + f"；本笔合计 {total_cents} 分。")
    return "".join(lines)
