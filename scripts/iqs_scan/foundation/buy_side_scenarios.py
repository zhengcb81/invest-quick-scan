"""Quantitative Stage-2 Buy-Side Inversion, Catalyst & Portfolio Sizing Engine.

Implements Munger-style downside inversion (probability x stock/dividend impact),
upside catalyst modeling (probability x upside), quadratic left-tail risk
penalization (downside semi-deviation), risk-adjusted effective shareholder
yield, and deterministic Quarter-Kelly + cluster-capped model portfolio sizing.

Pure stdlib, zero external dependencies, deterministic, and strictly typed.
"""

from __future__ import annotations

import math
from dataclasses import asdict, dataclass, field
from typing import Any, Mapping, Sequence


@dataclass(frozen=True)
class DownsideScenario:
    """One discrete Munger-inversion downside scenario over a 24-month horizon."""

    name: str
    category: str
    probability: float  # 0.0..1.0 over 24 months
    price_impact_pct: float  # Positive magnitude in %, e.g. 40.0 => -40% drawdown
    dividend_cut_pct: float = 0.0  # 0.0..100.0 % reduction to dividend/buyback
    trigger_sign: str = ""

    def __post_init__(self) -> None:
        if not 0.0 <= self.probability <= 1.0:
            raise ValueError(f"probability out of [0,1]: {self.probability}")
        if not 0.0 <= self.price_impact_pct <= 100.0:
            raise ValueError(f"price_impact_pct out of [0,100]: {self.price_impact_pct}")
        if not 0.0 <= self.dividend_cut_pct <= 100.0:
            raise ValueError(f"dividend_cut_pct out of [0,100]: {self.dividend_cut_pct}")


@dataclass(frozen=True)
class UpsideCatalyst:
    """One discrete positive catalyst event over a 24-month horizon."""

    name: str
    category: str
    probability: float  # 0.0..1.0 over 24 months
    price_impact_pct: float  # Positive incremental stock gain in %
    dividend_boost_pct: float = 0.0  # Incremental payout increase in %
    horizon_months: int = 24

    def __post_init__(self) -> None:
        if not 0.0 <= self.probability <= 1.0:
            raise ValueError(f"probability out of [0,1]: {self.probability}")
        if self.price_impact_pct < 0.0:
            raise ValueError(f"price_impact_pct must be >= 0: {self.price_impact_pct}")
        if self.dividend_boost_pct < 0.0:
            raise ValueError(f"dividend_boost_pct must be >= 0: {self.dividend_boost_pct}")


@dataclass(frozen=True)
class CandidateScenarioInput:
    """Verified Stage-1 facts + Stage-2 buy-side inversion & catalyst inputs."""

    uid: str
    name: str
    ticker: str
    market: str
    sleeve: str
    cluster: str
    current_pe: float | None
    after_tax_yield_pct: float  # Annualized after-tax dividend + net cancellation buyback
    base_eps_cagr_pct: float  # Conservative base annual EPS/FCF-per-share growth %
    base_multiple_drift_pct: float  # 24-month cumulative valuation mean-reversion %
    iqs_quality: float
    stage1_tier: str
    downside_scenarios: tuple[DownsideScenario, ...]
    upside_catalysts: tuple[UpsideCatalyst, ...]
    notes: str = ""
    secondary_factors: tuple[str, ...] = ()
    ai_shock_grade: str = "B"  # A(免疫/受益) | B(温和可控) | C(显性暴露) | D(高危震中)
    ai_shock_note: str = ""


@dataclass(frozen=True)
class SleeveConfig:
    """Explicit quantitative hurdles and risk-budget rules for one investment sleeve."""

    name: str
    risk_free_ann_pct: float = 2.5
    min_er_ann_pct: float = 10.0
    min_payoff_ratio: float = 1.7
    min_sortino: float = 0.85
    min_effective_yield_pct: float = 0.0
    max_expected_div_cut_pct: float = 100.0
    max_severe_tail_pct: float = 75.0
    max_single_weight: float = 0.16
    tail_risk_single_cap: float = 0.08
    max_cluster_weight: float = 0.28
    min_position_weight: float = 0.05
    max_positions: int = 10
    kelly_fraction: float = 0.25
    max_secondary_factor_caps: tuple[tuple[str, float], ...] = ()


@dataclass(frozen=True)
class EvaluatedCandidate:
    """Deterministic Stage-2 buy-side quantitative scorecard for one candidate."""

    uid: str
    name: str
    ticker: str
    market: str
    sleeve: str
    cluster: str
    stage1_tier: str
    current_pe: float | None
    iqs_quality: float
    after_tax_yield_pct: float
    base_eps_cagr_pct: float
    base_multiple_drift_pct: float
    base_return_2y_pct: float
    expected_downside_pct: float
    downside_vol_pct: float
    severe_tail_pct: float
    kill_switch_risk: bool
    expected_upside_catalyst_pct: float
    total_upside_2y_pct: float
    expected_return_2y_pct: float
    expected_return_ann_pct: float
    expected_div_cut_pct: float
    effective_yield_pct: float
    payoff_ratio: float
    sortino_ratio: float
    kelly_raw_weight: float
    tail_cap_pct: float
    ic_decision: str  # core_buy | tail_capped_buy | watch_wait_price | reject
    ic_reasons: tuple[str, ...]
    top_downside_summary: str
    top_catalyst_summary: str
    downside_scenarios: tuple[DownsideScenario, ...] = field(default_factory=tuple)
    upside_catalysts: tuple[UpsideCatalyst, ...] = field(default_factory=tuple)
    notes: str = ""
    secondary_factors: tuple[str, ...] = ()
    ai_shock_grade: str = "B"
    ai_shock_note: str = ""

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class PortfolioPosition:
    """One sized position in the deterministic model portfolio."""

    uid: str
    name: str
    ticker: str
    market: str
    cluster: str
    weight_pct: float
    amount_rmb: int
    ic_decision: str
    expected_return_ann_pct: float
    effective_yield_pct: float
    expected_downside_pct: float
    downside_vol_pct: float
    payoff_ratio: float
    sortino_ratio: float
    kelly_raw_pct: float
    binding_constraint: str
    secondary_factors: tuple[str, ...] = ()
    ai_shock_grade: str = "B"


@dataclass(frozen=True)
class StressScenarioResult:
    """Portfolio drawdown under one correlated systemic macro/political shock."""

    name: str
    description: str
    portfolio_drawdown_pct: float
    loss_rmb: int
    hardest_hit_clusters: tuple[str, ...]


@dataclass(frozen=True)
class ModelPortfolio:
    """Complete deterministic model portfolio with risk-budget & stress diagnostics."""

    sleeve_name: str
    capital_rmb: int
    invested_rmb: int
    cash_reserve_rmb: int
    invested_pct: float
    cash_pct: float
    position_count: int
    effective_n: float
    top3_weight_pct: float
    portfolio_er_ann_pct: float
    portfolio_effective_yield_pct: float
    portfolio_expected_downside_pct: float
    portfolio_downside_vol_proxy_pct: float
    portfolio_payoff_ratio: float
    cluster_weights_pct: dict[str, float]
    positions: tuple[PortfolioPosition, ...]
    stress_tests: tuple[StressScenarioResult, ...]

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def evaluate_candidate(
    item: CandidateScenarioInput,
    config: SleeveConfig,
) -> EvaluatedCandidate:
    """Compute exact probability-weighted return, left-tail risk, and IC verdict."""
    base_return_2y = 2.0 * (item.after_tax_yield_pct + item.base_eps_cagr_pct) + item.base_multiple_drift_pct

    expected_downside = sum(s.probability * s.price_impact_pct for s in item.downside_scenarios)
    downside_var = sum(s.probability * ((s.price_impact_pct / 100.0) ** 2) for s in item.downside_scenarios)
    downside_vol = math.sqrt(downside_var) * 100.0

    credible_tails = [s.price_impact_pct for s in item.downside_scenarios if s.probability >= 0.10]
    severe_tail = max(credible_tails) if credible_tails else 0.0

    # Exogenous / catastrophic kill-switch detection:
    # either a single event with E[loss] >= 10% AND severity >= 35%, OR >=15% prob of >=40% cliff.
    kill_switch = any(
        (s.probability * s.price_impact_pct >= 10.0 and s.price_impact_pct >= 35.0)
        or (s.probability >= 0.15 and s.price_impact_pct >= 40.0)
        for s in item.downside_scenarios
    )

    expected_upside_cat = sum(c.probability * c.price_impact_pct for c in item.upside_catalysts)
    total_upside_2y = max(0.0, base_return_2y) + expected_upside_cat
    expected_return_2y = base_return_2y + expected_upside_cat - expected_downside

    if expected_return_2y > -95.0:
        expected_return_ann = ((1.0 + expected_return_2y / 100.0) ** 0.5 - 1.0) * 100.0
    else:
        expected_return_ann = expected_return_2y / 2.0

    expected_div_cut = min(95.0, sum(s.probability * s.dividend_cut_pct for s in item.downside_scenarios))
    expected_div_boost = min(50.0, sum(c.probability * c.dividend_boost_pct for c in item.upside_catalysts))
    # Asymmetric conservatism: deduct 100% of expected dividend cuts, credit 50% of upside boosts.
    effective_yield = max(
        0.0,
        item.after_tax_yield_pct * (1.0 - expected_div_cut / 100.0 + 0.5 * expected_div_boost / 100.0),
    )

    payoff_ratio = total_upside_2y / max(5.0, expected_downside)
    rf_2y = ((1.0 + config.risk_free_ann_pct / 100.0) ** 2 - 1.0) * 100.0
    excess_2y = expected_return_2y - rf_2y
    sortino = excess_2y / max(8.0, downside_vol)

    kelly_denom = max(0.10, downside_vol / 100.0) ** 2
    kelly_raw = config.kelly_fraction * max(0.0, excess_2y / 100.0) / kelly_denom

    tail_cap = config.tail_risk_single_cap if kill_switch else config.max_single_weight

    failed_reasons: list[str] = []
    if expected_return_ann < config.min_er_ann_pct:
        failed_reasons.append(
            f"年化期望回报 {expected_return_ann:.1f}% < 门槛 {config.min_er_ann_pct:.1f}%"
        )
    if payoff_ratio < config.min_payoff_ratio:
        failed_reasons.append(
            f"赔率比 {payoff_ratio:.2f}x < 门槛 {config.min_payoff_ratio:.2f}x"
        )
    if sortino < config.min_sortino:
        failed_reasons.append(
            f"下行调整边际 Sortino {sortino:.2f} < 门槛 {config.min_sortino:.2f}"
        )
    if config.min_effective_yield_pct > 0.0 and effective_yield < config.min_effective_yield_pct:
        failed_reasons.append(
            f"风险调整有效回报率 {effective_yield:.2f}% < 红利硬门槛 {config.min_effective_yield_pct:.2f}%"
        )
    if expected_div_cut > config.max_expected_div_cut_pct:
        failed_reasons.append(
            f"预期股息/回购削减 {expected_div_cut:.1f}% > 上限 {config.max_expected_div_cut_pct:.1f}%"
        )
    if severe_tail > config.max_severe_tail_pct:
        failed_reasons.append(
            f"重度左尾跌幅 -{severe_tail:.0f}% > 硬上限 -{config.max_severe_tail_pct:.0f}%"
        )

    ic_reasons: tuple[str, ...]
    if not failed_reasons:
        ic_decision = "tail_capped_buy" if kill_switch else "core_buy"
        ic_reasons = (
            (f"通过全部买方量化门槛；存在重度尾险(-{severe_tail:.0f}%)触发单票硬限仓≤{tail_cap * 100:.0f}%",)
            if kill_switch
            else ("通过全部买方量化门槛，具备核心配置资格",)
        )
    elif (
        expected_return_ann >= config.risk_free_ann_pct + 2.0
        and len(failed_reasons) <= 2
        and severe_tail <= config.max_severe_tail_pct
        and (config.min_effective_yield_pct == 0.0 or effective_yield >= config.min_effective_yield_pct * 0.72)
    ):
        ic_decision = "watch_wait_price"
        ic_reasons = tuple(failed_reasons)
    else:
        ic_decision = "reject"
        ic_reasons = tuple(failed_reasons)

    top_down = max(
        item.downside_scenarios,
        key=lambda s: s.probability * s.price_impact_pct,
        default=None,
    )
    top_cat = max(
        item.upside_catalysts,
        key=lambda c: c.probability * c.price_impact_pct,
        default=None,
    )
    top_down_str = (
        f"{top_down.name}({top_down.probability * 100:.0f}%×-{top_down.price_impact_pct:.0f}%"
        + (f", 息-{top_down.dividend_cut_pct:.0f}%" if top_down.dividend_cut_pct > 0 else "")
        + ")"
        if top_down
        else "无显著单点左尾"
    )
    top_cat_str = (
        f"{top_cat.name}({top_cat.probability * 100:.0f}%×+{top_cat.price_impact_pct:.0f}%)"
        if top_cat
        else "无明确硬催化"
    )

    return EvaluatedCandidate(
        uid=item.uid,
        name=item.name,
        ticker=item.ticker,
        market=item.market,
        sleeve=item.sleeve,
        cluster=item.cluster,
        stage1_tier=item.stage1_tier,
        current_pe=item.current_pe,
        iqs_quality=round(item.iqs_quality, 2),
        after_tax_yield_pct=round(item.after_tax_yield_pct, 2),
        base_eps_cagr_pct=round(item.base_eps_cagr_pct, 2),
        base_multiple_drift_pct=round(item.base_multiple_drift_pct, 2),
        base_return_2y_pct=round(base_return_2y, 2),
        expected_downside_pct=round(expected_downside, 2),
        downside_vol_pct=round(downside_vol, 2),
        severe_tail_pct=round(severe_tail, 1),
        kill_switch_risk=kill_switch,
        expected_upside_catalyst_pct=round(expected_upside_cat, 2),
        total_upside_2y_pct=round(total_upside_2y, 2),
        expected_return_2y_pct=round(expected_return_2y, 2),
        expected_return_ann_pct=round(expected_return_ann, 2),
        expected_div_cut_pct=round(expected_div_cut, 2),
        effective_yield_pct=round(effective_yield, 2),
        payoff_ratio=round(payoff_ratio, 2),
        sortino_ratio=round(sortino, 2),
        kelly_raw_weight=round(kelly_raw, 4),
        tail_cap_pct=round(tail_cap * 100.0, 1),
        ic_decision=ic_decision,
        ic_reasons=ic_reasons,
        top_downside_summary=top_down_str,
        top_catalyst_summary=top_cat_str,
        downside_scenarios=item.downside_scenarios,
        upside_catalysts=item.upside_catalysts,
        notes=item.notes,
        secondary_factors=item.secondary_factors,
        ai_shock_grade=item.ai_shock_grade,
        ai_shock_note=item.ai_shock_note,
    )


def _solve_constrained_weights(
    selected: Sequence[EvaluatedCandidate],
    config: SleeveConfig,
) -> tuple[dict[str, float], dict[str, str]]:
    """Allocate fractional-Kelly weights under single-name, tail-risk, cluster, and macro-factor caps."""
    if not selected:
        return {}, {}

    caps: dict[str, float] = {
        c.uid: (config.tail_risk_single_cap if c.kill_switch_risk else config.max_single_weight)
        for c in selected
    }
    raw: dict[str, float] = {c.uid: max(0.0, c.kelly_raw_weight) for c in selected}
    total_raw = sum(raw.values())
    if total_raw <= 0.0:
        return {}, {}

    # Preserve cash naturally if total Quarter-Kelly conviction across all stocks is < 100%.
    target_invested = min(1.0, total_raw)

    # Initial proportional weights capped by individual stock raw Kelly and single-name cap.
    weights: dict[str, float] = {
        c.uid: min(caps[c.uid], raw[c.uid] * (target_invested / total_raw))
        for c in selected
    }

    by_cluster: dict[str, list[str]] = {}
    for c in selected:
        by_cluster.setdefault(c.cluster, []).append(c.uid)

    sec_cap_map: dict[str, float] = dict(config.max_secondary_factor_caps)
    by_sec_factor: dict[str, list[str]] = {}
    for c in selected:
        for sf in c.secondary_factors:
            if sf in sec_cap_map:
                by_sec_factor.setdefault(sf, []).append(c.uid)

    for _ in range(40):
        # 1. Enforce primary industry cluster caps.
        for uids in by_cluster.values():
            csum = sum(weights[u] for u in uids)
            if csum > config.max_cluster_weight + 1e-9:
                scale = config.max_cluster_weight / csum
                for u in uids:
                    weights[u] *= scale

        # 2. Enforce secondary cross-cluster macro-factor caps (e.g. AI employment / middle-class deflation).
        for sf, uids in by_sec_factor.items():
            cap_val = sec_cap_map[sf]
            fsum = sum(weights[u] for u in uids)
            if fsum > cap_val + 1e-9:
                scale = cap_val / fsum
                for u in uids:
                    weights[u] *= scale

        # 3. Enforce individual caps.
        for u in list(weights):
            if weights[u] > caps[u]:
                weights[u] = caps[u]

        # 4. Redistribute remaining target budget to unconstrained stocks up to their caps.
        current_total = sum(weights.values())
        deficit = target_invested - current_total
        if deficit <= 1e-6:
            break

        eligible_headroom: dict[str, float] = {}
        for c in selected:
            u = c.uid
            stock_room = max(0.0, min(caps[u], raw[u]) - weights[u])
            cluster_used = sum(weights[x] for x in by_cluster[c.cluster])
            cluster_room = max(0.0, config.max_cluster_weight - cluster_used)
            sec_room = 1.0
            for sf in c.secondary_factors:
                if sf in sec_cap_map:
                    sf_used = sum(weights[x] for x in by_sec_factor[sf])
                    sec_room = min(sec_room, max(0.0, sec_cap_map[sf] - sf_used))
            room = min(stock_room, cluster_room, sec_room)
            if room > 1e-6:
                eligible_headroom[u] = room

        if not eligible_headroom:
            break

        room_weight_sum = sum(raw[u] for u in eligible_headroom)
        if room_weight_sum <= 1e-9:
            break

        added_any = False
        for u, room in eligible_headroom.items():
            add = min(room, deficit * (raw[u] / room_weight_sum))
            if add > 1e-9:
                weights[u] += add
                added_any = True
        if not added_any:
            break

    reasons: dict[str, str] = {}
    for c in selected:
        u = c.uid
        w = weights[u]
        cluster_sum = sum(weights[x] for x in by_cluster[c.cluster])
        binding_sf = next(
            (
                (sf, sec_cap_map[sf])
                for sf in c.secondary_factors
                if sf in sec_cap_map and sum(weights[x] for x in by_sec_factor[sf]) >= sec_cap_map[sf] - 1e-3
            ),
            None,
        )
        if c.kill_switch_risk and w >= config.tail_risk_single_cap - 1e-3:
            reasons[u] = f"尾险单票硬顶({config.tail_risk_single_cap * 100:.0f}%)"
        elif w >= config.max_single_weight - 1e-3:
            reasons[u] = f"单票上限({config.max_single_weight * 100:.0f}%)"
        elif binding_sf is not None:
            reasons[u] = f"跨簇AI因子上限({binding_sf[0]}≤{binding_sf[1] * 100:.0f}%)"
        elif cluster_sum >= config.max_cluster_weight - 1e-3:
            reasons[u] = f"同簇相关上限({c.cluster}≤{config.max_cluster_weight * 100:.0f}%)"
        elif w >= raw[u] - 1e-3:
            reasons[u] = "1/4凯利自然封顶"
        else:
            reasons[u] = "1/4凯利比例风险预算"
    return weights, reasons


def construct_model_portfolio(
    evaluated: Sequence[EvaluatedCandidate],
    config: SleeveConfig,
    *,
    capital_rmb: int = 1_000_000,
    stress_shocks: Sequence[tuple[str, str, Mapping[str, float]]] = (),
) -> ModelPortfolio:
    """Build a deterministic ¥1,000,000 model portfolio from evaluated candidates."""
    admitted = [
        c for c in evaluated if c.ic_decision in ("core_buy", "tail_capped_buy") and c.kelly_raw_weight > 0.0
    ]
    # Rank by downside-adjusted edge (Sortino) first, then annualized E[R], then effective yield.
    admitted.sort(
        key=lambda c: (c.sortino_ratio, c.expected_return_ann_pct, c.effective_yield_pct),
        reverse=True,
    )

    # Select up to max_positions while preventing one crowded cluster from starving others.
    selected: list[EvaluatedCandidate] = []
    cluster_counts: dict[str, int] = {}
    max_per_cluster = max(2, math.ceil(config.max_cluster_weight / max(0.05, config.min_position_weight)))
    for c in admitted:
        if len(selected) >= config.max_positions:
            break
        if cluster_counts.get(c.cluster, 0) >= max_per_cluster:
            continue
        selected.append(c)
        cluster_counts[c.cluster] = cluster_counts.get(c.cluster, 0) + 1

    weights, reasons = _solve_constrained_weights(selected, config)

    # Prune sub-scale dust positions (< min_position_weight) iteratively.
    while selected:
        dust = [c.uid for c in selected if weights.get(c.uid, 0.0) < config.min_position_weight - 1e-6]
        if not dust:
            break
        # Drop the smallest dust position and re-solve so freed risk budget flows cleanly.
        weakest_uid = min(dust, key=lambda u: weights.get(u, 0.0))
        selected = [c for c in selected if c.uid != weakest_uid]
        weights, reasons = _solve_constrained_weights(selected, config)

    # Quantize to 1,000 RMB increments; residual stays cleanly in cash reserve (or exact sum).
    unit = 1_000
    amounts: dict[str, int] = {}
    for c in selected:
        raw_amt = int(round(weights[c.uid] * capital_rmb / unit)) * unit
        cap_amt = int(
            math.floor(
                (config.tail_risk_single_cap if c.kill_switch_risk else config.max_single_weight)
                * capital_rmb
                / unit
            )
        ) * unit
        amounts[c.uid] = min(raw_amt, cap_amt)

    # Ensure total invested never exceeds capital_rmb.
    while sum(amounts.values()) > capital_rmb and amounts:
        largest_uid = max(amounts, key=lambda u: amounts[u])
        amounts[largest_uid] -= unit

    invested_rmb = sum(amounts.values())
    cash_reserve_rmb = capital_rmb - invested_rmb
    invested_pct = round(invested_rmb / capital_rmb * 100.0, 2) if capital_rmb > 0 else 0.0
    cash_pct = round(cash_reserve_rmb / capital_rmb * 100.0, 2) if capital_rmb > 0 else 0.0

    positions: list[PortfolioPosition] = []
    for c in sorted(selected, key=lambda x: amounts[x.uid], reverse=True):
        amt = amounts[c.uid]
        if amt <= 0:
            continue
        w_pct = round(amt / capital_rmb * 100.0, 2)
        positions.append(
            PortfolioPosition(
                uid=c.uid,
                name=c.name,
                ticker=c.ticker,
                market=c.market,
                cluster=c.cluster,
                weight_pct=w_pct,
                amount_rmb=amt,
                ic_decision=c.ic_decision,
                expected_return_ann_pct=c.expected_return_ann_pct,
                effective_yield_pct=c.effective_yield_pct,
                expected_downside_pct=c.expected_downside_pct,
                downside_vol_pct=c.downside_vol_pct,
                payoff_ratio=c.payoff_ratio,
                sortino_ratio=c.sortino_ratio,
                kelly_raw_pct=round(c.kelly_raw_weight * 100.0, 1),
                binding_constraint=reasons.get(c.uid, ""),
                secondary_factors=c.secondary_factors,
                ai_shock_grade=c.ai_shock_grade,
            )
        )

    w_eq = [p.amount_rmb / capital_rmb for p in positions]
    invested_w = sum(w_eq)
    if invested_w > 0.0:
        norm_w = [w / invested_w for w in w_eq]
        effective_n = round(1.0 / sum(w * w for w in norm_w), 2)
    else:
        effective_n = 0.0

    top3_weight = round(sum(p.weight_pct for p in positions[:3]), 2)
    cash_w = cash_reserve_rmb / capital_rmb if capital_rmb > 0 else 0.0

    port_er_ann = round(
        sum((p.amount_rmb / capital_rmb) * p.expected_return_ann_pct for p in positions)
        + cash_w * config.risk_free_ann_pct,
        2,
    )
    port_eff_yield = round(
        sum((p.amount_rmb / capital_rmb) * p.effective_yield_pct for p in positions)
        + cash_w * config.risk_free_ann_pct,
        2,
    )
    port_ed = round(
        sum((p.amount_rmb / capital_rmb) * p.expected_downside_pct for p in positions),
        2,
    )
    # Conservative intra-cluster (0.65), shared-secondary-macro-factor (0.55), and cross-cluster (0.25) proxy.
    by_uid_eval = {c.uid: c for c in selected}
    port_var = 0.0
    for p1 in positions:
        w1 = p1.amount_rmb / capital_rmb
        v1 = p1.downside_vol_pct / 100.0
        sf1 = set(p1.secondary_factors)
        for p2 in positions:
            w2 = p2.amount_rmb / capital_rmb
            v2 = p2.downside_vol_pct / 100.0
            if p1.uid == p2.uid:
                rho = 1.0
            elif p1.cluster == p2.cluster:
                rho = 0.65
            elif sf1 and sf1.intersection(p2.secondary_factors):
                rho = 0.55
            else:
                rho = 0.25
            port_var += w1 * w2 * rho * v1 * v2
    port_downside_vol = round(math.sqrt(max(0.0, port_var)) * 100.0, 2)

    port_total_upside = (
        sum((p.amount_rmb / capital_rmb) * by_uid_eval[p.uid].total_upside_2y_pct for p in positions)
        + cash_w * (((1.0 + config.risk_free_ann_pct / 100.0) ** 2 - 1.0) * 100.0)
    )
    port_payoff = round(port_total_upside / max(3.0, port_ed), 2) if positions else 0.0

    cluster_weights: dict[str, float] = {}
    for p in positions:
        cluster_weights[p.cluster] = round(cluster_weights.get(p.cluster, 0.0) + p.weight_pct, 2)
    if cash_pct > 0.0:
        cluster_weights["cash_reserve"] = cash_pct

    stress_results: list[StressScenarioResult] = []
    for s_name, s_desc, shock_map in stress_shocks:
        dd = 0.0
        cluster_hits: dict[str, float] = {}
        for p in positions:
            if p.uid in shock_map:
                hit = shock_map[p.uid]
            else:
                sf_hits = [shock_map[sf] for sf in p.secondary_factors if sf in shock_map]
                if sf_hits:
                    hit = max(sf_hits)
                else:
                    hit = shock_map.get(p.cluster, shock_map.get("*", 0.0))
            contrib = (p.amount_rmb / capital_rmb) * hit
            dd += contrib
            if hit > 0.0:
                cluster_hits[p.cluster] = cluster_hits.get(p.cluster, 0.0) + contrib
        top_clusters = tuple(
            k for k, _ in sorted(cluster_hits.items(), key=lambda kv: kv[1], reverse=True)[:3]
        )
        stress_results.append(
            StressScenarioResult(
                name=s_name,
                description=s_desc,
                portfolio_drawdown_pct=round(dd, 2),
                loss_rmb=int(round(capital_rmb * dd / 100.0)),
                hardest_hit_clusters=top_clusters,
            )
        )

    return ModelPortfolio(
        sleeve_name=config.name,
        capital_rmb=capital_rmb,
        invested_rmb=invested_rmb,
        cash_reserve_rmb=cash_reserve_rmb,
        invested_pct=invested_pct,
        cash_pct=cash_pct,
        position_count=len(positions),
        effective_n=effective_n,
        top3_weight_pct=top3_weight,
        portfolio_er_ann_pct=port_er_ann,
        portfolio_effective_yield_pct=port_eff_yield,
        portfolio_expected_downside_pct=port_ed,
        portfolio_downside_vol_proxy_pct=port_downside_vol,
        portfolio_payoff_ratio=port_payoff,
        cluster_weights_pct=cluster_weights,
        positions=tuple(positions),
        stress_tests=tuple(stress_results),
    )


__all__ = [
    "CandidateScenarioInput",
    "DownsideScenario",
    "EvaluatedCandidate",
    "ModelPortfolio",
    "PortfolioPosition",
    "SleeveConfig",
    "StressScenarioResult",
    "UpsideCatalyst",
    "construct_model_portfolio",
    "evaluate_candidate",
]
