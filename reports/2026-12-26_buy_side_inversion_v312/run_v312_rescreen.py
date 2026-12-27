"""Run IQS v3.12.0 Stage-2 Buy-Side Inversion, Catalyst & ¥1,000,000 Portfolio Rescreen.

Evaluates all 4 prior shortlisted pools (128+ candidates total) with the
deterministic Munger-inversion & Quarter-Kelly sizing engine, prints an IC
audit summary, and writes JSON, Markdown, and standalone HTML deliverables.
"""

from __future__ import annotations

import html
import json
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[2]
REPORT_DIR = Path(__file__).resolve().parent
if str(REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))
if str(REPORT_DIR) not in sys.path:
    sys.path.insert(0, str(REPORT_DIR))

from ai_societal_overlay import (  # noqa: E402
    AI_GRADE_META,
    FACTOR_LABELS,
    apply_ai_societal_overlay,
)
from bench_briefs import (  # noqa: E402
    get_bench_brief,
    get_reject_one_liner,
)
from data_scenarios_t1_t2 import (  # noqa: E402
    AIDD_CANDIDATES,
    AIDD_CONFIG,
    AIDD_STRESS_SHOCKS,
    SHYIELD_CANDIDATES,
    SHYIELD_CONFIG,
    SHYIELD_STRESS_SHOCKS,
)
from data_scenarios_t3_t4 import (  # noqa: E402
    AI_KNOW_CANDIDATES,
    AI_KNOW_CONFIG,
    AI_KNOW_STRESS_SHOCKS,
    FLAGSHIP_CANDIDATES,
    FLAGSHIP_CONFIG,
    FLAGSHIP_STRESS_SHOCKS,
)
from portfolio_briefs import (  # noqa: E402
    get_holding_brief,
    get_notable_omissions,
)
from v420_upgrade_layer import (  # noqa: E402
    COHORT_META,
    QUADRANT_META,
    V420_FACT_BANK_PKG,
    apply_v420_refinements,
    evaluate_v420_signals_for_track,
)

from iqs_scan.foundation.buy_side_scenarios import (  # noqa: E402
    CandidateScenarioInput,
    EvaluatedCandidate,
    ModelPortfolio,
    PortfolioPosition,
    SleeveConfig,
    construct_model_portfolio,
    evaluate_candidate,
)

CAPITAL_RMB = 1_000_000

CLUSTER_LABELS: dict[str, str] = {
    "china_consumer_brand": "中国消费品牌",
    "china_internet_logistics": "中国互联网与物流",
    "china_bank_domestic": "内地传统银行",
    "china_global_mfg": "中国出海制造",
    "china_niche_service_edu": "细分服务/职教",
    "china_healthcare_otc": "中国医药与OTC",
    "hk_crossborder_financial": "港股跨境金融",
    "hk_utility_telecom": "香港公用/电讯",
    "china_utility_telecom": "内地公用/电讯",
    "resource_cyclical": "资源周期",
    "us_ai_compute_geopolitics": "美国AI算力(地缘尾险)",
    "ai_silicon_geopolitics": "美国AI算力/云平台(地缘尾险)",
    "cn_cxo_geopolitics": "中国CXO(地缘法案尾险)",
    "cn_cxo_biosecure": "中国CXO(生物安全法尾险)",
    "global_nuclear_rdc": "核药/同位素瓶颈",
    "radiopharma_isotopes": "核药/同位素瓶颈",
    "global_oligo_peptide_cdmo": "小核酸/多肽瓶颈CDMO",
    "non_cn_cdmo": "非中国CDMO瓶颈(欧美日韩)",
    "biopharma_royalty_ip": "医药特许权/IP平台",
    "bio_royalty_platform": "医药特许权/IP平台",
    "global_life_sci_tools": "全球生命科学仪器耗材",
    "life_science_tools_data": "生命科学工具与真值数据",
    "cn_life_sci_tools": "国产生命科学耗材",
    "ai_cyber_bubble_saas": "高估值AI/网安泡沫簇",
    "vertical_sor_software": "垂直行业记录系统(SoR)",
    "us_hyperscaler_capex": "超大规模云/AI平台",
    "global_fin_exchange_data": "全球金融交易所与数据收费站",
    "global_payments_marketplace": "全球支付与双边交易网络",
    "global_tic_engineering": "全球工程与实体基础设施TIC",
    "eda_silicon_geopolitics": "EDA/芯片设计工具(地缘敏感)",
    "cn_tech_tic_industrial": "中国工业软件与强检TIC",
    "cn_internet_platform": "中国互联网平台",
    "china_tech_platform": "中国互联网与平台",
    "china_high_end_mfg": "中国高端制造与电网",
    "cn_global_mfg_export": "中国出海制造冠军",
    "china_pharma_medtech": "中国医药器械与核药",
    "cn_pharma_medtech": "中国医药与医疗器械",
    "china_cyclical_turnaround": "周期/困境反转簇",
    "cn_cyclical_resource": "周期与资源底部反转",
    "china_consumer_quality": "中国消费质量簇",
    "cn_consumer_turnaround": "中国消费治理/底部反转",
    "cn_utility_infra": "中国水务与跨境基建",
    "hk_financial_utility": "港股金融与公用",
    "pan_asia_financial": "泛亚跨境金融",
    "cash_reserve": "现金储备(无风险货币)",
}

DECISION_LABELS: dict[str, tuple[str, str]] = {
    "core_buy": ("核心买入", "buy"),
    "tail_capped_buy": ("尾险限仓买入", "capped"),
    "watch_wait_price": ("观察待价", "watch"),
    "reject": ("淘汰/证伪", "reject"),
}


def clabel(key: str) -> str:
    return CLUSTER_LABELS.get(key, key)


def fmt_pe(pe: float | None) -> str:
    return f"{pe:.1f}x" if pe is not None else "N/A"


def fmt_rmb(amount: int) -> str:
    return f"¥{amount:,.0f}"


def esc_md_dollar(text: str) -> str:
    """Escape literal USD '$' signs in prose so KaTeX never misparses them as math."""
    return text.replace("$", r"\$")


def evaluate_track(
    track_id: str,
    title: str,
    prior_label: str,
    prior_core_count: int,
    config: SleeveConfig,
    candidates: tuple[CandidateScenarioInput, ...],
    stress_shocks: tuple[tuple[str, str, dict[str, float]], ...],
) -> dict[str, Any]:
    config, cands_v410, stress_shocks = apply_ai_societal_overlay(
        track_id, config, candidates, stress_shocks
    )
    # 1. Baseline v4.1.0 snapshot for exact Before -> After diff auditing
    eval_v410 = [evaluate_candidate(c, config) for c in cands_v410]
    port_v410 = construct_model_portfolio(
        eval_v410,
        config,
        capital_rmb=CAPITAL_RMB,
        stress_shocks=stress_shocks,
    )
    v410_w = {p.uid: p.weight_pct for p in port_v410.positions}
    v410_ev = {e.uid: e for e in eval_v410}

    # 2. Apply v4.2.0 bidirectional AI + 5-cohort + Wave B live-earnings refinements
    cands_v420 = apply_v420_refinements(cands_v410)
    v420_signals = evaluate_v420_signals_for_track(track_id, cands_v420)
    evaluated = [evaluate_candidate(c, config) for c in cands_v420]
    # Hard v4.2.0 lens veto gate: never allow a 5.0-capped company into active portfolio
    admissible = [e for e in evaluated if not v420_signals[e.uid]["lens_veto_capped"]]
    portfolio = construct_model_portfolio(
        admissible,
        config,
        capital_rmb=CAPITAL_RMB,
        stress_shocks=stress_shocks,
    )
    v420_w = {p.uid: p.weight_pct for p in portfolio.positions}

    # Compute exact Before -> After change log per track
    change_records: list[dict[str, Any]] = []
    for e in evaluated:
        eb = v410_ev[e.uid]
        wb = v410_w.get(e.uid, 0.0)
        wa = v420_w.get(e.uid, 0.0)
        sig = v420_signals[e.uid]
        w_changed = abs(wa - wb) >= 0.05
        dec_changed = e.ic_decision != eb.ic_decision
        grade_changed = e.ai_shock_grade != eb.ai_shock_grade
        if w_changed or dec_changed or grade_changed or sig["lens_veto_capped"] or sig["v420_change_tag"]:
            change_records.append({
                "uid": e.uid,
                "ticker": e.ticker,
                "name": e.name,
                "w_before": wb,
                "w_after": wa,
                "dec_before": eb.ic_decision,
                "dec_after": e.ic_decision,
                "grade_before": eb.ai_shock_grade,
                "grade_after": e.ai_shock_grade,
                "lens_veto_capped": sig["lens_veto_capped"],
                "tag": sig["v420_change_tag"] or (
                    f"权重 {wb:.1f}%→{wa:.1f}%" if w_changed else ""
                ),
                "note": sig["v420_change_note"] or (
                    f"组合随调仓自动再平衡（{wb:.1f}% → {wa:.1f}%）" if w_changed else ""
                ),
            })

    decision_order = {"core_buy": 0, "tail_capped_buy": 1, "watch_wait_price": 2, "reject": 3}
    evaluated_sorted = sorted(
        evaluated,
        key=lambda e: (
            decision_order.get(e.ic_decision, 9),
            -e.sortino_ratio,
            -e.expected_return_ann_pct,
        ),
    )
    counts = {
        "total": len(evaluated),
        "core_buy": sum(1 for e in evaluated if e.ic_decision == "core_buy"),
        "tail_capped_buy": sum(1 for e in evaluated if e.ic_decision == "tail_capped_buy"),
        "watch_wait_price": sum(1 for e in evaluated if e.ic_decision == "watch_wait_price"),
        "reject": sum(1 for e in evaluated if e.ic_decision == "reject"),
    }
    return {
        "track_id": track_id,
        "title": title,
        "prior_label": prior_label,
        "prior_core_count": prior_core_count,
        "config": config,
        "counts": counts,
        "evaluated": evaluated_sorted,
        "portfolio": portfolio,
        "portfolio_v410": port_v410,
        "v420_signals": v420_signals,
        "v420_changes": change_records,
    }


def _md_portfolio_section(track: dict[str, Any]) -> list[str]:
    cfg: SleeveConfig = track["config"]
    port: ModelPortfolio = track["portfolio"]
    ev_list: list[EvaluatedCandidate] = track["evaluated"]
    ev_by_uid = {e.uid: e for e in ev_list}
    counts = track["counts"]
    lines: list[str] = []

    lines.append(f"## {track['title']}")
    lines.append("")
    lines.append(
        f"- **收紧漏斗**：上轮 `{track['prior_label']}`（核心名单 {track['prior_core_count']} 家，复筛候选池共 **{counts['total']}** 家）"
        f" → 二阶段量化通过 **{counts['core_buy'] + counts['tail_capped_buy']}** 家"
        f"（核心买入 `{counts['core_buy']}` + 尾险限仓买入 `{counts['tail_capped_buy']}`），"
        f"**最终入选 ¥100万实盘组合 `{port.position_count}` 只**；观察待价 `{counts['watch_wait_price']}` 家，淘汰 `{counts['reject']}` 家。"
    )
    yield_gate = (
        f"，有效回报率 $Y_{{\\text{{eff}}}} \\ge {cfg.min_effective_yield_pct:.1f}\\%$，预期削息 $\\le {cfg.max_expected_div_cut_pct:.0f}\\%$"
        if cfg.min_effective_yield_pct > 0
        else ""
    )
    lines.append(
        f"- **硬量化门槛**：无风险基准 `{cfg.risk_free_ann_pct:.1f}%`，年化期望回报 $E[R]_{{\\text{{ann}}}} \\ge {cfg.min_er_ann_pct:.1f}\\%$，"
        f"赔率比 $\\ge {cfg.min_payoff_ratio:.2f}\\text{{x}}$，下行 Sortino $\\ge {cfg.min_sortino:.2f}${yield_gate}；"
        f"普通单票上限 `{cfg.max_single_weight*100:.0f}%`，尾险单票硬顶 `{cfg.tail_risk_single_cap*100:.0f}%`，同簇相关性上限 `{cfg.max_cluster_weight*100:.0f}%`。"
    )
    lines.append("")

    # Portfolio headline KPI table
    lines.append(f"### {cfg.name} — 量化配置明细")
    lines.append("")
    lines.append(
        f"> **组合核心指标**：股票配置 **{fmt_rmb(port.invested_rmb)} ({port.invested_pct:.1f}%)** | "
        f"现金储备 **{fmt_rmb(port.cash_reserve_rmb)} ({port.cash_pct:.1f}%)** | "
        f"持仓数 **{port.position_count} 只**（有效分散度 $N_{{\\text{{eff}}}} = {port.effective_n:.2f}$，前3大占比 `{port.top3_weight_pct:.1f}%`）| "
        f"组合年化 $E[R]$ **{port.portfolio_er_ann_pct:.2f}%** | "
        f"风险调整有效回报率 $Y_{{\\text{{eff}}}}$ **{port.portfolio_effective_yield_pct:.2f}%** | "
        f"组合期望下行 **-{port.portfolio_expected_downside_pct:.1f}%** | "
        f"相关性调整下行波动 $\\sigma_{{\\text{{down}}}}$ **{port.portfolio_downside_vol_proxy_pct:.1f}%** | "
        f"组合赔率 **{port.portfolio_payoff_ratio:.2f}x**"
    )
    lines.append("")
    lines.append(
        "| # | 公司 | 代码 | 风险簇 | 权重 | 金额(¥) | 结论 | 年化E[R] | 有效回报率 | 期望下行 | 下行σ | 赔率 | Sortino | 1/4凯利原值 | 权重约束原因 |"
    )
    lines.append("|---:|---|---|---|---:|---:|---|---:|---:|---:|---:|---:|---:|---:|---|")
    for idx, p in enumerate(port.positions, 1):
        dec_cn = DECISION_LABELS[p.ic_decision][0]
        lines.append(
            f"| {idx} | **{p.name}** | `{p.ticker}` | {clabel(p.cluster)} | **{p.weight_pct:.1f}%** | "
            f"**{fmt_rmb(p.amount_rmb)}** | {dec_cn} | {p.expected_return_ann_pct:.1f}% | "
            f"{p.effective_yield_pct:.2f}% | -{p.expected_downside_pct:.1f}% | {p.downside_vol_pct:.1f}% | "
            f"{p.payoff_ratio:.2f}x | {p.sortino_ratio:.2f} | {p.kelly_raw_pct:.1f}% | {p.binding_constraint} |"
        )
    if port.cash_reserve_rmb > 0:
        lines.append(
            f"| - | **现金储备（货币/短债）** | `CASH` | 现金储备 | **{port.cash_pct:.1f}%** | "
            f"**{fmt_rmb(port.cash_reserve_rmb)}** | 风险缓冲 | {cfg.risk_free_ann_pct:.1f}% | "
            f"{cfg.risk_free_ann_pct:.2f}% | 0.0% | 0.0% | - | - | - | 凯利/单票/同簇约束后自然留存 |"
        )
    lines.append("")

    # Cluster exposure summary
    cluster_str = " · ".join(
        f"{clabel(k)} `{v:.1f}%`"
        for k, v in sorted(port.cluster_weights_pct.items(), key=lambda kv: kv[1], reverse=True)
    )
    lines.append(f"**风险簇暴露分布**：{cluster_str}")
    lines.append("")

    # Selected holdings IC decision briefs (placed right after allocation table for high-signal reading)
    lines.append(f"### 持仓个股「一页纸」买方决策卡（实盘入选 {port.position_count} 只）")
    lines.append("")
    for rank, p in enumerate(port.positions, 1):
        e = ev_by_uid[p.uid]
        brief = _get_ic_brief(p.uid)
        assert brief, f"Missing holding brief for {p.uid}"
        g_lbl, _, g_icon = _ai_grade_label(e.ai_shock_grade)
        top_downs = sorted(
            e.downside_scenarios,
            key=lambda s: s.probability * s.price_impact_pct,
            reverse=True,
        )[:2]
        top_ups = sorted(
            e.upside_catalysts,
            key=lambda u: u.probability * u.price_impact_pct,
            reverse=True,
        )[:2]
        up_total_2y = max(0.0, e.base_return_2y_pct) + e.expected_upside_catalyst_pct
        kill_note = " | **⚡ Kill-Switch 尾险硬限仓 ≤8%**" if e.ic_decision == "tail_capped_buy" else ""
        lines.append(
            f"#### {rank}. {e.name} (`{e.ticker}`) — **{p.weight_pct:.1f}% ({fmt_rmb(p.amount_rmb)})** | "
            f"`{brief['role_tag']}` | PE `{fmt_pe(e.current_pe)}` | {g_icon} `{g_lbl}`{kill_note}"
        )
        lines.append(f"- **公司画像**：{esc_md_dollar(brief['one_liner'])}")
        lines.append(f"- **🤖 AI社会冲击与中美政策干预（{g_lbl}）**：{esc_md_dollar(e.ai_shock_note)}")
        lines.append(f"- **核心亮点**：{esc_md_dollar(brief['moat_highlight'])}")
        lines.append(
            f"- **股息/回报与持续性**：税后 `{e.after_tax_yield_pct:.2f}%` → 压力折后 $Y_{{\\text{{eff}}}}={e.effective_yield_pct:.2f}\\%$。"
            f"{esc_md_dollar(brief['yield_sustainability'])}"
        )
        ups_str = "；".join(
            f"**{esc_md_dollar(u.name)}**（概率 {u.probability*100:.0f}% × 股价 +{u.price_impact_pct:.0f}%"
            + (f"，息 +{u.dividend_boost_pct:.0f}%" if u.dividend_boost_pct > 0 else "")
            + f"，{u.horizon_months}M）"
            for u in top_ups
        )
        lines.append(
            f"- **上升空间与触发点**（2Y 预期总上行 `+{up_total_2y:.1f}%` = 基准 `{e.base_return_2y_pct:+.1f}%` + 催化 `+{e.expected_upside_catalyst_pct:.1f}%`，"
            f"年化 $E[R]={e.expected_return_ann_pct:.1f}\\%$，赔率 `{e.payoff_ratio:.2f}x`）：{ups_str}"
        )
        downs_str = "；".join(
            f"**{esc_md_dollar(s.name)}**（概率 {s.probability*100:.0f}% × 股价 -{s.price_impact_pct:.0f}%"
            + (f"，息 -{s.dividend_cut_pct:.0f}%" if s.dividend_cut_pct > 0 else "")
            + "）"
            for s in top_downs
        )
        lines.append(
            f"- **核心下行风险**（期望下行 `-{e.expected_downside_pct:.1f}%`，下行 $\\sigma={e.downside_vol_pct:.1f}\\%$，最坏单点 `-{e.severe_tail_pct:.0f}%`）：{downs_str}"
        )
        lines.append(f"- **🚨 盯盘证伪红线**：{esc_md_dollar(brief['watch_redline'])}")
        lines.append("")

    # Bench & watchlist IC decision briefs (all non-portfolio core_buy / tail_capped_buy / watch_wait_price)
    in_port_uids = {p.uid for p in port.positions}
    bench_list = [e for e in ev_list if e.uid not in in_port_uids and e.ic_decision != "reject"]
    if bench_list:
        qual_n = sum(1 for e in bench_list if e.ic_decision in ("core_buy", "tail_capped_buy"))
        watch_n = len(bench_list) - qual_n
        lines.append(
            f"### 备选替补与回调观察池「一页纸」买方决策卡（共 {len(bench_list)} 只：{qual_n} 只达标候补 · {watch_n} 只观察待价）"
        )
        lines.append("")
        for b_idx, e in enumerate(bench_list, 1):
            brief = _get_ic_brief(e.uid)
            assert brief, f"Missing bench brief for {e.uid}"
            g_lbl, _, g_icon = _ai_grade_label(e.ai_shock_grade)
            top_downs = sorted(
                e.downside_scenarios,
                key=lambda s: s.probability * s.price_impact_pct,
                reverse=True,
            )[:2]
            top_ups = sorted(
                e.upside_catalysts,
                key=lambda u: u.probability * u.price_impact_pct,
                reverse=True,
            )[:2]
            up_total_2y = max(0.0, e.base_return_2y_pct) + e.expected_upside_catalyst_pct
            status_tag = (
                "⚡ 限仓候补(≤8%)"
                if e.ic_decision == "tail_capped_buy"
                else ("✅ 达标候补" if e.ic_decision == "core_buy" else "👀 观察待价")
            )
            lines.append(
                f"#### 备选 {b_idx}. {e.name} (`{e.ticker}`) — **{status_tag}** | "
                f"`{brief['role_tag']}` | PE `{fmt_pe(e.current_pe)}` | {g_icon} `{g_lbl}`"
            )
            lines.append(f"- **公司画像**：{esc_md_dollar(brief['one_liner'])}")
            lines.append(f"- **🤖 AI社会冲击与中美政策干预（{g_lbl}）**：{esc_md_dollar(e.ai_shock_note)}")
            entry_t = brief.get("entry_trigger") or "；".join(e.ic_reasons)
            lines.append(f"- **🔄 暂未进组合 & 换入/买点条件**：{esc_md_dollar(entry_t)}")
            lines.append(f"- **核心亮点**：{esc_md_dollar(brief['moat_highlight'])}")
            lines.append(
                f"- **股息/回报与持续性**：税后 `{e.after_tax_yield_pct:.2f}%` → 压力折后 $Y_{{\\text{{eff}}}}={e.effective_yield_pct:.2f}\\%$。"
                f"{esc_md_dollar(brief['yield_sustainability'])}"
            )
            ups_str = "；".join(
                f"**{esc_md_dollar(u.name)}**（概率 {u.probability*100:.0f}% × 股价 +{u.price_impact_pct:.0f}%"
                + (f"，息 +{u.dividend_boost_pct:.0f}%" if u.dividend_boost_pct > 0 else "")
                + f"，{u.horizon_months}M）"
                for u in top_ups
            )
            lines.append(
                f"- **上升空间与触发点**（2Y 预期总上行 `+{up_total_2y:.1f}%` = 基准 `{e.base_return_2y_pct:+.1f}%` + 催化 `+{e.expected_upside_catalyst_pct:.1f}%`，"
                f"年化 $E[R]={e.expected_return_ann_pct:.1f}\\%$，赔率 `{e.payoff_ratio:.2f}x`）：{ups_str}"
            )
            downs_str = "；".join(
                f"**{esc_md_dollar(s.name)}**（概率 {s.probability*100:.0f}% × 股价 -{s.price_impact_pct:.0f}%"
                + (f"，息 -{s.dividend_cut_pct:.0f}%" if s.dividend_cut_pct > 0 else "")
                + "）"
                for s in top_downs
            )
            lines.append(
                f"- **核心下行风险**（期望下行 `-{e.expected_downside_pct:.1f}%`，下行 $\\sigma={e.downside_vol_pct:.1f}\\%$，最坏单点 `-{e.severe_tail_pct:.0f}%`）：{downs_str}"
            )
            lines.append(f"- **🚨 盯盘证伪红线**：{esc_md_dollar(brief['watch_redline'])}")
            lines.append("")

    # Notable omissions spotlight
    omissions = get_notable_omissions(track["track_id"])
    if omissions:
        lines.append("#### 为什么没买这些熟面孔？（买方纪律对照）")
        lines.append("")
        for item in omissions:
            oe = ev_by_uid[item["uid"]]
            dec_cn = DECISION_LABELS[oe.ic_decision][0]
            lines.append(
                f"- **{oe.name} (`{oe.ticker}`)** [{dec_cn} | PE `{fmt_pe(oe.current_pe)}` | "
                f"$Y_{{\\text{{eff}}}}={oe.effective_yield_pct:.2f}\\%$ | 年化 $E[R]={oe.expected_return_ann_pct:.1f}\\%$ | "
                f"下行 $\\sigma={oe.downside_vol_pct:.1f}\\%$]：{esc_md_dollar(item['why'])}"
            )
        lines.append("")

    # Stress test table
    lines.append("#### 极端相关性压力测试（假设尾部冲击同步爆发）")
    lines.append("")
    lines.append("| 压力情景 | 冲击传导逻辑 | 组合预计回撤 | 预计损益(¥100万) | 最大受损风险簇 |")
    lines.append("|---|---|---:|---:|---|")
    for st in port.stress_tests:
        hit_str = "、".join(clabel(c) for c in st.hardest_hit_clusters) or "-"
        lines.append(
            f"| **{st.name}** | {st.description} | **-{st.portfolio_drawdown_pct:.1f}%** | "
            f"-{fmt_rmb(st.loss_rmb)} | {hit_str} |"
        )
    lines.append("")

    # Full evaluated candidates table (audit appendix)
    lines.append(f"### 全量候选股买方二阶段裁决明细（共 {len(ev_list)} 家）")
    lines.append("")
    lines.append(
        "| 状态 | 公司 | 代码 | 上轮档位 | PE | 税后回报 | 有效回报Y_eff | 2Y基准 | 期望下行ED | 下行σ | 尾险极值 | 期望催化EU | 年化E[R] | 赔率 | Sortino | 最大左尾情景 | 最大正向催化 | 裁决理由 |"
    )
    lines.append(
        "|---|---|---|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|---|---|"
    )
    in_port_uids = {p.uid for p in port.positions}
    for e in ev_list:
        dec_cn = DECISION_LABELS[e.ic_decision][0]
        if e.uid in in_port_uids:
            tag = f"**★ {dec_cn}**"
        else:
            tag = dec_cn
        reason = "；".join(e.ic_reasons)
        lines.append(
            f"| {tag} | {e.name} | `{e.ticker}` | `{e.stage1_tier}` | {fmt_pe(e.current_pe)} | "
            f"{e.after_tax_yield_pct:.2f}% | {e.effective_yield_pct:.2f}% | {e.base_return_2y_pct:+.1f}% | "
            f"-{e.expected_downside_pct:.1f}% | {e.downside_vol_pct:.1f}% | -{e.severe_tail_pct:.0f}% | "
            f"+{e.expected_upside_catalyst_pct:.1f}% | **{e.expected_return_ann_pct:.1f}%** | "
            f"{e.payoff_ratio:.2f}x | {e.sortino_ratio:.2f} | {esc_md_dollar(e.top_downside_summary)} | "
            f"{esc_md_dollar(e.top_catalyst_summary)} | {esc_md_dollar(reason)} |"
        )
    lines.append("")
    return lines


def build_markdown_report(tracks: list[dict[str, Any]]) -> str:
    # Locate spotlight case studies: Moutai (in Track 1) and NVDA + WuXi AppTec (in Track 2)
    t1_by_uid = {e.uid: e for e in tracks[0]["evaluated"]}
    t2_by_uid = {e.uid: e for e in tracks[1]["evaluated"]}
    moutai = t1_by_uid.get("CN_600519")
    nvda = t2_by_uid.get("US_NVDA")
    wuxi = t2_by_uid.get("CN_603259")
    stanchart = t1_by_uid.get("HK_02888")
    weilong = t1_by_uid.get("HK_09985")

    lines: list[str] = [
        "# IQS v4.2.0 买方深度复筛、双向 AI 冲击（5 类人群）压力测试与 ¥100万量化模型组合报告",
        "",
        f"> **生成日期**：2026-12-27 | **题库版本**：`IQS v4.2.0 / router v2.19.0`（85模块 / 357题 / 33透镜，不可变 Fact-Bank 包 `{V420_FACT_BANK_PKG}`；新增双向 6 题雷达 `AISHOCK_01..06`、5 类人群传导 `AISOC_05` 及 3 套新原子透镜 `AICYB`/`AISCI`/`AIMAC` 并同步落地 Wave B 实盘财报纠偏）| **量化引擎**：`scripts/iqs_scan/foundation/buy_side_scenarios.py`",
        "",
        "## 零、v4.1.0 → v4.2.0 新增 AI 检测与实盘复核：核心结论变动总览",
        "",
        "| 轨道 | 公司 | 代码 | 仓位变化 | 裁决/AI评级变化 | v4.2.0 变动摘要 |",
        "|---|---|---|---:|---|---|",
    ]
    for tr in tracks:
        for ch in tr["v420_changes"]:
            w_s = f"{ch['w_before']:.1f}% → **{ch['w_after']:.1f}%**" if abs(ch["w_after"] - ch["w_before"]) >= 0.05 else (f"{ch['w_after']:.1f}% (不变)" if ch["w_after"] > 0 else "—")
            g_s = f"AI {ch['grade_before']}→**{ch['grade_after']}**" if ch["grade_before"] != ch["grade_after"] else f"AI {ch['grade_after']}"
            d_s = f"{DECISION_LABELS[ch['dec_before']][0]}→**{DECISION_LABELS[ch['dec_after']][0]}**" if ch["dec_before"] != ch["dec_after"] else DECISION_LABELS[ch["dec_after"]][0]
            cap_s = " · 🔒硬封顶5.0" if ch["lens_veto_capped"] else ""
            lines.append(f"| {tr['config'].name.split('：')[0]} | **{ch['name']}** | `{ch['ticker']}` | {w_s} | {d_s} / {g_s}{cap_s} | {esc_md_dollar(ch['note'])} |")
    lines.extend([
        "",
        "## 一、买方深度复盘：为什么一阶段名单偏大，以及买方量化模型公式",
        "",
        "一阶段 IQS 题库擅长**商业模式质检与排雷**（有效踢出价值陷阱、伪高息、AI 受害者），但当它直接输出“核心池”时，会出现买方投委会最忌讳的五个系统性盲区：",
        "",
        "1. **好公司 ≠ 高回报股（“贵州茅台悖论”）**：上轮红利核心名单要求质量分与各子项均 $\\ge 7$，却**没有设置风险调整有效回报率硬底线**与**正向催化/总期望回报门槛**。结果把 3.7% 股息率、23x PE、缺乏提价与估值扩张催化的白马放进红利核心前五，反而将实打实 5.6%–7.5% 税后真金白银回报且具备高净现金或回购注销保护的次选公司挡在门外。",
        "2. **线性平均分掩盖“地缘/合规/法律/核心人才断崖”**：普通打分把 `地缘/法律风险=5分` 与 `护城河=10分` 加权平均，掩盖了**左尾坍塌的非线性伤害**。如果一家公司有 22% 概率因出口管制升级/反垄断合规调查/ASIC绕开而跌 45%，其尾部方差远大于 30% 概率跌 10% 的常规波动。v3.12.0 引入**二次方下行半标准差** $\\sigma_{\\text{down}} = \\sqrt{\\sum p_i L_i^2}$ 与**灾难尾险单票硬限仓（Kill-Switch 自动砍半至 $\\le 8\\%$）**。",
        "3. **缺失“正向催化速度”导致死钱税（Dead-Money Tax）**：便宜且不跌的公司若缺乏可验证的 24 个月内催化事件（业绩拐点、资本开支悬崖、回购注销升级、生物学/临床里程碑、政策重估），往往长期横盘跑输机会成本。",
        "4. **只看静态名义股息率，未扣除“概率加权削息风险”**：部分 6%–8% 名义高息股（如格力 Q3 利润 -43%、健康元派息超当期利润、承德露露 Q3 -39%、中电信增值税升至 9% 砍中期股息）在静态表里诱人，扣除 $\\sum p_i D_i$ 后有效回报率瞬间崩塌，而真正的高息安全股必须同时经受**盈利下滑 + 削息压力测试**。",
        "5. **名单没有转化为风险预算与相关性约束的实盘仓位**：把 30 只彼此高度相关的同质股票塞进名单不是投资决策。真正的买方组合必须回答：**“给你 ¥100 万，买哪 6–9 只？每只精确到几万块？遇到单一宏观/地缘危机最多亏多少？什么时候应该主动留现金？”**",
        "",
        "### 核心量化模型公式（24个月持有期，零拍脑袋）",
        "",
        "- **基准 24 个月总回报**：$$R_{\\text{base},2Y} = 2 \\cdot (Y_{\\text{after-tax}} + g_{\\text{EPS}}) + \\Delta M_{\\text{base}}$$",
        "- **芒格反向期望下行（Expected Downside）与二次方下行半波动（Downside Semi-Deviation）**：",
        "  $$\\text{ED} = \\sum_i p_i L_i, \\qquad \\sigma_{\\text{down}} = \\sqrt{\\sum_i p_i L_i^2}$$",
        "- **正向催化期望增量与 24 个月期望总回报**：",
        "  $$\\text{EU} = \\sum_j q_j U_j, \\qquad E[R]_{2Y} = R_{\\text{base},2Y} + \\text{EU} - \\text{ED}, \\qquad E[R]_{\\text{ann}} = (1 + E[R]_{2Y})^{1/2} - 1$$",
        "- **风险调整有效股东回报率（保守不对称：100% 扣除预期削息，仅 50% 计入预期提息）**：",
        "  $$Y_{\\text{eff}} = Y_{\\text{after-tax}} \\cdot \\left(1 - \\sum_i p_i D_i + 0.5 \\sum_j q_j B_j\\right)$$",
        "- **不对称赔率比、下行 Sortino 与 1/4 凯利风险预算**：",
        "  $$\\text{Payoff} = \\frac{\\max(0, R_{\\text{base},2Y}) + \\text{EU}}{\\max(5\\%, \\text{ED})}, \\qquad \\text{Sortino} = \\frac{E[R]_{2Y} - R_{f,2Y}}{\\max(8\\%, \\sigma_{\\text{down}})}, \\qquad f_{\\text{Kelly}} = 0.25 \\cdot \\frac{\\max(0, E[R]_{2Y} - R_{f,2Y})}{\\max(10\\%, \\sigma_{\\text{down}})^2}$$",
        "- **单票与相关性硬纪律**：若任一负面情景满足 $p_i L_i \\ge 10\\%$ 且 $L_i \\ge 35\\%$，或 $p_i \\ge 15\\%$ 且 $L_i \\ge 40\\%$，触发 **Kill-Switch 尾险硬顶**：单票上限自动从 `16%` 砍半至 `8%`；同一风险因子簇（如中国内需消费、美国AI算力地缘、中国CXO地缘）总仓位硬顶 `28%`；单只最小建仓 `5%`（杜绝零碎尘埃仓）；若总 1/4 凯利需求或约束后不足 100%，**剩余资金自动留作现金储备**，绝不为了满仓而强行塞入平庸标的。",
        "",
        "## 二、经典案例解剖：贵州茅台（红利悖论）与 英伟达 / 药明康德（地缘尾险硬限仓）",
        "",
    ])

    if moutai is not None:
        lines.append(
            f"### 案例 1：贵州茅台 (`{moutai.ticker}`) — 为什么从上轮红利核心第4名被直接淘汰？"
        )
        lines.append("")
        t1_min_y = tracks[0]["config"].min_effective_yield_pct
        lines.append(
            f"- **量化体检**：当前 PE `{fmt_pe(moutai.current_pe)}`，税后股息+回购率 `{moutai.after_tax_yield_pct:.2f}%`，"
            f"风险调整有效回报率 $Y_{{\\text{{eff}}}} = {moutai.effective_yield_pct:.2f}\\%$（远低于红利轨道硬门槛 `{t1_min_y:.2f}%`）；"
            f"2年基准回报 `{moutai.base_return_2y_pct:+.1f}%`，期望催化 `+{moutai.expected_upside_catalyst_pct:.1f}%`，"
            f"期望下行 `-{moutai.expected_downside_pct:.1f}%`（下行 $\\sigma = {moutai.downside_vol_pct:.1f}\\%$），"
            f"**年化期望回报仅 `{moutai.expected_return_ann_pct:.1f}%`**，赔率 `{moutai.payoff_ratio:.2f}x`，Sortino `{moutai.sortino_ratio:.2f}` → **裁决：`{DECISION_LABELS[moutai.ic_decision][0]}`**。"
        )
        lines.append(
            "- **芒格反向拆解**："
            + "；".join(
                f"{esc_md_dollar(s.name)}（{s.probability*100:.0f}%×-{s.price_impact_pct:.0f}%"
                + (f"，息-{s.dividend_cut_pct:.0f}%" if s.dividend_cut_pct > 0 else "")
                + "）"
                for s in moutai.downside_scenarios
            )
        )
        lines.append(
            "- **正向催化拆解**："
            + "；".join(
                f"{esc_md_dollar(u.name)}（{u.probability*100:.0f}%×+{u.price_impact_pct:.0f}%）"
                for u in moutai.upside_catalysts
            )
        )
        if stanchart is not None and weilong is not None:
            lines.append(
                f"- **对比被新机制提拔的 6%+ 真红利牛股**：例如 **{stanchart.name} (`{stanchart.ticker}`)** "
                f"（税后回报 `{stanchart.after_tax_yield_pct:.2f}%` 且含大额免税回购注销，有效回报率 `{stanchart.effective_yield_pct:.2f}%`，年化 $E[R] = {stanchart.expected_return_ann_pct:.1f}\\%$，赔率 `{stanchart.payoff_ratio:.2f}x`，Sortino `{stanchart.sortino_ratio:.2f}`）"
                f"与 **{weilong.name} (`{weilong.ticker}`)**（税后回报 `{weilong.after_tax_yield_pct:.2f}%`，有效回报率 `{weilong.effective_yield_pct:.2f}%`，年化 $E[R] = {weilong.expected_return_ann_pct:.1f}\\%$，Sortino `{weilong.sortino_ratio:.2f}`），"
                f"均以显著更优的现金回报与催化赔率晋级核心组合。"
            )
        lines.append("")

    if nvda is not None:
        lines.append(
            f"### 案例 2：英伟达 (`{nvda.ticker}`) 与 药明康德 (`{wuxi.ticker if wuxi else '603259.SH'}`) — 高壁垒但存在政治/合规/人才/IP左尾的量化处置"
        )
        lines.append("")
        lines.append(
            f"- **英伟达 (`{nvda.ticker}`) 量化体检**：PE `{fmt_pe(nvda.current_pe)}`，年化 $E[R] = {nvda.expected_return_ann_pct:.1f}\\%$，"
            f"期望下行 `-{nvda.expected_downside_pct:.1f}%`，**二次方下行半标准差高达 $\\sigma_{{\\text{{down}}}} = {nvda.downside_vol_pct:.1f}\\%$**，"
            f"重度单点左尾 `-{nvda.severe_tail_pct:.0f}%` → 触发 **Kill-Switch 尾险熔断**，"
            f"裁决：`{DECISION_LABELS[nvda.ic_decision][0]}`（1/4凯利原值 `{nvda.kelly_raw_weight*100:.1f}%`，若获选亦被硬锁死在 **$\\le {nvda.tail_cap_pct:.0f}\\%$**）。"
        )
        lines.append(
            "- **英伟达完整反向清单**："
            + "；".join(
                f"{esc_md_dollar(s.name)}（{s.probability*100:.0f}%×-{s.price_impact_pct:.0f}%）"
                for s in nvda.downside_scenarios
            )
        )
        lines.append(
            "- **英伟达正向催化清单**："
            + "；".join(
                f"{esc_md_dollar(u.name)}（{u.probability*100:.0f}%×+{u.price_impact_pct:.0f}%）"
                for u in nvda.upside_catalysts
            )
        )
        if wuxi is not None:
            lines.append(
                f"- **药明康德 (`{wuxi.ticker}`) 量化体检**：虽具极强基本面与小分子/TIDES 产能壁垒（年化 $E[R] = {wuxi.expected_return_ann_pct:.1f}\\%$，赔率 `{wuxi.payoff_ratio:.2f}x`），"
                f"但受 `{esc_md_dollar(wuxi.top_downside_summary)}` 压制导致重度尾险 `-{wuxi.severe_tail_pct:.0f}%`、$\\sigma_{{\\text{{down}}}} = {wuxi.downside_vol_pct:.1f}\\%$，"
                f"同样触发 Kill-Switch → 裁决：`{DECISION_LABELS[wuxi.ic_decision][0]}`，单票严控 **$\\le {wuxi.tail_cap_pct:.0f}\\%$**。"
            )
        lines.append("")

    # Cross-track summary table
    lines.append("## 三、四大专题二阶段收紧漏斗与 ¥100万组合总览")
    lines.append("")
    lines.append(
        "| 专题组合 | 上轮核心数 | 二阶段复筛总数 | 通过买方门槛 | 实盘入选只数 | 股票仓位 | 现金储备 | 有效分散N_eff | 组合年化E[R] | 有效回报Y_eff | 组合下行σ | 组合赔率 |"
    )
    lines.append("|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|")
    for t in tracks:
        p: ModelPortfolio = t["portfolio"]
        c = t["counts"]
        admitted_n = c["core_buy"] + c["tail_capped_buy"]
        lines.append(
            f"| **{t['config'].name}** | {t['prior_core_count']} | {c['total']} | {admitted_n} "
            f"({c['core_buy']}核心+{c['tail_capped_buy']}限仓) | **{p.position_count} 只** | "
            f"{p.invested_pct:.1f}% | {p.cash_pct:.1f}% | {p.effective_n:.2f} | "
            f"**{p.portfolio_er_ann_pct:.1f}%** | {p.portfolio_effective_yield_pct:.2f}% | "
            f"{p.portfolio_downside_vol_proxy_pct:.1f}% | {p.portfolio_payoff_ratio:.2f}x |"
        )
    lines.append("")

    for track in tracks:
        lines.extend(_md_portfolio_section(track))

    return "\n".join(lines)


def _esc(val: str) -> str:
    return html.escape(val, quote=True)


def _get_ic_brief(uid: str) -> dict[str, str]:
    """Return full IC brief regardless of whether stock rotated between portfolio and bench."""
    return get_holding_brief(uid) or get_bench_brief(uid)


def _get_any_one_liner(uid: str) -> str:
    b = _get_ic_brief(uid)
    if b:
        return b["one_liner"]
    return get_reject_one_liner(uid)


def _ai_grade_label(grade: str) -> tuple[str, str, str]:
    return AI_GRADE_META.get(grade, ("B · 温和可控", "ai-b", "⚖️"))


def _factor_chips_html(factors: tuple[str, ...]) -> str:
    if not factors:
        return "<span class='ai-fchip safe'>无显著AI社会共振因子</span>"
    chips: list[str] = []
    for f in factors:
        cls = "hedge" if f == "us_qe_inflation_hedge" else "warn"
        chips.append(f"<span class='ai-fchip {cls}'>{_esc(FACTOR_LABELS.get(f, f))}</span>")
    return "".join(chips)


def _aishock_pills_html(sig: dict[str, Any]) -> str:
    ai = sig["aishock"]
    labels = (
        ("01就业", ai["AISHOCK_01"]),
        ("02通缩", ai["AISHOCK_02"]),
        ("03物理", ai["AISHOCK_03"]),
        ("04政策", ai["AISHOCK_04"]),
        ("05正向", ai["AISHOCK_05"]),
        ("06智能体/K型", ai["AISHOCK_06"]),
    )
    parts: list[str] = []
    for lbl, val in labels:
        cls = "sp-hi" if val >= 7 else ("sp-lo" if val <= 4 else "sp-mid")
        parts.append(f"<span class='aishock-chip {cls}'>{lbl} <b>{val}</b></span>")
    return "".join(parts)


def _v420_badges_html(sig: dict[str, Any]) -> str:
    coh_lbl, coh_css = COHORT_META.get(sig["primary_cohort"], (sig["primary_cohort"], "coh-mid"))
    q_lbl, q_css = QUADRANT_META.get(sig["quadrant"], (sig["quadrant"], "q-neu"))
    out = [
        f"<span class='v42-pill {q_css}'>{_esc(q_lbl)}</span>",
        f"<span class='v42-pill {coh_css}'>{_esc(coh_lbl)}</span>",
    ]
    if sig["lens_veto_capped"]:
        out.append(
            f"<span class='v42-pill v42-cap'>🔒 v4.2.0 透镜硬封顶 {sig['v420_quality']:.1f}</span>"
        )
    if sig["v420_change_tag"]:
        out.append(f"<span class='v42-pill v42-chg'>{_esc(sig['v420_change_tag'])}</span>")
    return "".join(out)


def _render_ic_card_html(
    *,
    tid: str,
    card_id: str,
    rank_label: str,
    accent_color: str,
    e: EvaluatedCandidate,
    brief: dict[str, str],
    pos: PortfolioPosition | None,
    back_anchor: str,
    back_label: str,
    bench_group: str = "",
    v420_sig: dict[str, Any] | None = None,
) -> str:
    """Render a unified Buy-Side IC one-pager decision card for either a portfolio holding or bench stock."""
    dec_cn, dec_css = DECISION_LABELS[e.ic_decision]
    top_ups = sorted(
        e.upside_catalysts,
        key=lambda u: u.probability * u.price_impact_pct,
        reverse=True,
    )[:2]
    top_downs = sorted(
        e.downside_scenarios,
        key=lambda s: s.probability * s.price_impact_pct,
        reverse=True,
    )[:2]

    base_pos = max(0.0, e.base_return_2y_pct)
    eu_val = e.expected_upside_catalyst_pct
    up_total = base_pos + eu_val
    ed_val = e.expected_downside_pct
    bar_scale = max(up_total, ed_val, 45.0)
    left_w = min(100.0, ed_val / bar_scale * 100.0)
    base_w = min(100.0, base_pos / bar_scale * 100.0)
    cat_w = min(max(0.0, 100.0 - base_w), eu_val / bar_scale * 100.0)

    if e.after_tax_yield_pct >= 2.0:
        cut_pct = (
            (1.0 - e.effective_yield_pct / e.after_tax_yield_pct) * 100.0
            if e.after_tax_yield_pct > 0
            else 0.0
        )
        cut_note = (
            "压力下近乎零削息风险"
            if cut_pct < 2.0
            else f"情景压力已预扣 {cut_pct:.1f}% 潜在削息"
        )
        yield_box_html = (
            f"<div class='metric-panel yield-panel'>"
            f"<div class='mp-label'>💰 实得股东回报（股息+注销回购）</div>"
            f"<div class='mp-yield-line'>"
            f"<span class='y-big'>{e.after_tax_yield_pct:.2f}%</span>"
            f"<span class='y-arrow'>→ 折后 Y_eff</span>"
            f"<span class='y-eff'>{e.effective_yield_pct:.2f}%</span>"
            f"</div>"
            f"<div class='mp-sub'>{_esc(cut_note)} · 2年基准总回报 {e.base_return_2y_pct:+.1f}%</div>"
            f"</div>"
        )
    else:
        yield_box_html = (
            f"<div class='metric-panel growth-panel'>"
            f"<div class='mp-label'>📈 资本配置模式（成长再投资 / 回购）</div>"
            f"<div class='mp-yield-line'>"
            f"<span class='y-big growth-big'>2Y 基准 {e.base_return_2y_pct:+.1f}%</span>"
            f"<span class='y-arrow'>·</span>"
            f"<span class='y-muted'>税后回报 {e.after_tax_yield_pct:.1f}%</span>"
            f"</div>"
            f"<div class='mp-sub'>盈利主要滚存高 ROIC 扩张或研发壁垒 · 当前 PE {fmt_pe(e.current_pe)}</div>"
            f"</div>"
        )

    er_prefix = "+" if e.expected_return_ann_pct >= 0 else ""
    payoff_box_html = (
        f"<div class='metric-panel payoff-panel'>"
        f"<div class='mp-head-row'>"
        f"<span class='mp-label'>⚖️ 24个月上下行赔率（同比例尺直观对比）</span>"
        f"<span class='mp-badges'>"
        f"<span class='pill-er'>年化 E[R] <b>{er_prefix}{e.expected_return_ann_pct:.1f}%</b></span>"
        f"<span class='pill-pay'>赔率 <b>{e.payoff_ratio:.2f}x</b></span>"
        f"<span class='pill-sort'>Sortino <b>{e.sortino_ratio:.2f}</b></span>"
        f"</span>"
        f"</div>"
        f"<div class='asym-track'>"
        f"<div class='asym-left'>"
        f"<span class='asym-num neg'>-{ed_val:.1f}%</span>"
        f"<div class='asym-bar-wrap left'><div class='asym-bar down' style='width:{left_w:.1f}%'></div></div>"
        f"</div>"
        f"<div class='asym-axis'></div>"
        f"<div class='asym-right'>"
        f"<div class='asym-bar-wrap right'>"
        f"<div class='asym-bar up-base' style='width:{base_w:.1f}%' title='2Y 基准回报 +{base_pos:.1f}%'></div>"
        f"<div class='asym-bar up-cat' style='width:{cat_w:.1f}%' title='正向催化期望 +{eu_val:.1f}%'></div>"
        f"</div>"
        f"<span class='asym-num pos'>+{up_total:.1f}%</span>"
        f"</div>"
        f"</div>"
        f"<div class='asym-legend'>"
        f"<span class='neg'>左：期望下行 -{ed_val:.1f}%（下行σ {e.downside_vol_pct:.1f}%）</span>"
        f"<span class='pos'>右：2Y基准 +{base_pos:.1f}% + 催化 +{eu_val:.1f}%</span>"
        f"</div>"
        f"</div>"
    )

    cat_lis = "".join(
        f"<li>"
        f"<div class='ev-title'>{_esc(u.name)}</div>"
        f"<div class='ev-tags'>"
        f"<span class='ev-pill up'>概率 {u.probability*100:.0f}% × 股价 +{u.price_impact_pct:.0f}%</span>"
        + (
            f"<span class='ev-pill up-sub'>回报 +{u.dividend_boost_pct:.0f}%</span>"
            if u.dividend_boost_pct > 0
            else ""
        )
        + f"<span class='ev-win'>{u.horizon_months}M 窗口</span>"
        f"</div></li>"
        for u in top_ups
    )

    risk_lis = "".join(
        f"<li>"
        f"<div class='ev-title'>{_esc(s.name)}</div>"
        f"<div class='ev-tags'>"
        f"<span class='ev-pill down'>概率 {s.probability*100:.0f}% × 股价 -{s.price_impact_pct:.0f}%</span>"
        + (
            f"<span class='ev-pill down-sub'>削息 -{s.dividend_cut_pct:.0f}%</span>"
            if s.dividend_cut_pct > 0
            else ""
        )
        + "</div></li>"
        for s in top_downs
    )

    kill_banner = (
        "<span class='kill-banner'>⚡ 触发 Kill-Switch 地缘/合规尾险熔断 · 单票硬限仓 ≤8%</span>"
        if e.ic_decision == "tail_capped_buy"
        else ""
    )
    ai_lbl, ai_css, ai_icon = _ai_grade_label(e.ai_shock_grade)
    ai_pill_html = f"<span class='ai-pill {ai_css}'>{ai_icon} {_esc(ai_lbl)}</span>"
    v420_bar_html = ""
    if v420_sig:
        v420_bar_html = (
            f"<div class='v42-radar-row'>"
            f"<span class='v42-radar-lbl'>v4.2.0 双向雷达：</span>"
            f"{_aishock_pills_html(v420_sig)}"
            f"{_v420_badges_html(v420_sig)}"
            f"</div>"
        )
    ai_strip_html = (
        f"<div class='ai-shock-box {ai_css}'>"
        f"<div class='ai-shock-top'>"
        f"<span class='ai-shock-tag'>🤖 IQS v4.2.0 双向 AI 冲击、5 类人群与中美政策审计（{_esc(ai_lbl)}）</span>"
        f"<span class='ai-fchips'>{_factor_chips_html(e.secondary_factors)}</span>"
        f"</div>"
        f"{v420_bar_html}"
        f"<div class='ai-shock-text'>{_esc(e.ai_shock_note)}</div>"
        f"</div>"
    )

    if pos is not None:
        right_box_html = (
            f"<div class='ic-alloc-box'>"
            f"<div class='ic-weight'>{pos.weight_pct:.1f}% <span class='ic-amt'>{fmt_rmb(pos.amount_rmb)}</span></div>"
            f"<div class='ic-pe-line'>PE <b>{fmt_pe(e.current_pe)}</b> · <span class='badge {dec_css}'>{dec_cn}</span></div>"
            f"</div>"
        )
        trigger_strip_html = ""
        footer_left_html = (
            f"<span>📐 仓位量化依据：1/4 凯利原值 <b>{pos.kelly_raw_pct:.1f}%</b> → "
            f"最终约束 <b>{_esc(pos.binding_constraint)}</b></span>"
        )
        card_extra_attrs = ""
        moat_label = "为什么选它："
    else:
        status_pill = (
            "<span class='badge capped'>⚡ 限仓候补 ≤8%</span>"
            if e.ic_decision == "tail_capped_buy"
            else (
                "<span class='badge buy'>✅ 达标候补 · 可替换</span>"
                if e.ic_decision == "core_buy"
                else "<span class='badge watch'>👀 观察待价 · 等买点</span>"
            )
        )
        right_box_html = (
            f"<div class='ic-alloc-box bench-box'>"
            f"<div class='bench-status-line'>{status_pill}</div>"
            f"<div class='ic-pe-line'>PE <b>{fmt_pe(e.current_pe)}</b> · 1/4凯利 <b>{e.kelly_raw_weight*100:.1f}%</b></div>"
            f"</div>"
        )
        entry_text = brief.get("entry_trigger") or "；".join(e.ic_reasons)
        trigger_strip_html = (
            f"<div class='entry-trigger-box {'qualified' if bench_group == 'qualified' else 'watch'}'>"
            f"<span class='et-tag'>🔄 暂未进组合 &amp; 换入/买点条件</span>"
            f"{_esc(entry_text)}"
            f"</div>"
        )
        footer_left_html = (
            f"<span>📋 量化体检结论：<b>{_esc('；'.join(e.ic_reasons))}</b></span>"
        )
        search_blob = _esc(
            f"{e.name} {e.ticker} {clabel(e.cluster)} {brief['role_tag']} {brief['one_liner']} {e.ai_shock_grade} {e.ai_shock_note}".lower()
        )
        card_extra_attrs = f" data-bench-card='1' data-bench-group='{bench_group}' data-text='{search_blob}'"
        moat_label = "核心亮点："

    return f"""
                <article id="{card_id}" class="ic-card{' bench-card' if pos is None else ''}" style="border-left-color:{accent_color}"{card_extra_attrs}>
                  <div class="ic-head">
                    <div class="ic-title-block">
                      <div class="ic-title-line">
                        <span class="ic-rank" style="background:{accent_color}">{_esc(rank_label)}</span>
                        <h4 class="ic-name">{_esc(e.name)}</h4>
                        <span class="ic-meta">{_esc(e.ticker)} · {_esc(e.market)} · {_esc(clabel(e.cluster))}</span>
                        <span class="role-pill">{_esc(brief['role_tag'])}</span>
                        {ai_pill_html}
                        {kill_banner}
                      </div>
                      <div class="ic-oneliner"><span class="ol-tag">公司是谁</span>{_esc(brief['one_liner'])}</div>
                    </div>
                    {right_box_html}
                  </div>

                  {trigger_strip_html}

                  <div class="ic-metrics-row">
                    {yield_box_html}
                    {payoff_box_html}
                  </div>

                  {ai_strip_html}

                  <div class="ic-grid">
                    <div class="ic-col col-moat">
                      <div class="ic-col-head"><span>🌟 核心亮点 &amp; 持续性证明</span></div>
                      <p class="thesis-p"><span class="lbl">{moat_label}</span>{_esc(brief['moat_highlight'])}</p>
                      <p class="thesis-p"><span class="lbl">回报/造血持续性：</span>{_esc(brief['yield_sustainability'])}</p>
                    </div>

                    <div class="ic-col col-up">
                      <div class="ic-col-head">
                        <span>🚀 上升空间与核心触发点</span>
                        <span class="col-stat pos">催化均值 +{eu_val:.1f}%</span>
                      </div>
                      <ul class="ev-list">{cat_lis}</ul>
                    </div>

                    <div class="ic-col col-down">
                      <div class="ic-col-head">
                        <span>⚠️ 核心下行风险（芒格反向）</span>
                        <span class="col-stat neg">极端单点 -{e.severe_tail_pct:.0f}%</span>
                      </div>
                      <ul class="ev-list">{risk_lis}</ul>
                      <div class="redline-box">
                        <span class="rl-title">🚨 盯盘证伪红线：</span>{_esc(brief['watch_redline'])}
                      </div>
                    </div>
                  </div>

                  <div class="ic-foot">
                    {footer_left_html}
                    <a href="#{back_anchor}" class="back-top">↑ {_esc(back_label)}</a>
                  </div>
                </article>
                """


def build_html_report(tracks: list[dict[str, Any]]) -> str:
    tabs_html: list[str] = []
    panels_html: list[str] = []

    palette = [
        "#2563eb",
        "#059669",
        "#d97706",
        "#7c3aed",
        "#db2777",
        "#0891b2",
        "#4f46e5",
        "#ca8a04",
        "#dc2626",
        "#64748b",
    ]

    for idx, t in enumerate(tracks):
        tid = t["track_id"]
        port: ModelPortfolio = t["portfolio"]
        cfg: SleeveConfig = t["config"]
        counts = t["counts"]
        ev_list: list[EvaluatedCandidate] = t["evaluated"]
        ev_by_uid = {e.uid: e for e in ev_list}
        in_port = {p.uid for p in port.positions}
        bench_list = [e for e in ev_list if e.uid not in in_port and e.ic_decision != "reject"]
        bench_qual = [e for e in bench_list if e.ic_decision in ("core_buy", "tail_capped_buy")]
        bench_watch = [e for e in bench_list if e.ic_decision == "watch_wait_price"]
        active_cls = " active" if idx == 0 else ""

        tabs_html.append(
            f'<button class="tab-btn{active_cls}" onclick="showTab(\'{tid}\', this)">'
            f'{_esc(cfg.name)} <span class="tab-pill">{port.position_count}持仓 · {len(bench_list)}备选</span>'
            f"</button>"
        )

        # ---- Sub-tab 1: Active ¥1,000,000 Portfolio ----
        bar_segs: list[str] = []
        legend_items: list[str] = []
        port_rows: list[str] = []
        ic_cards: list[str] = []

        for p_idx, pos in enumerate(port.positions):
            rank = p_idx + 1
            color = palette[p_idx % len(palette)]
            e = ev_by_uid[pos.uid]
            brief = _get_ic_brief(pos.uid)
            assert brief, f"Missing holding brief for {pos.uid}"
            card_id = f"card-{tid}-{pos.uid}"
            _, ai_css, ai_icon = _ai_grade_label(e.ai_shock_grade)

            bar_segs.append(
                f'<button type="button" class="alloc-seg" style="width:{pos.weight_pct}%;background:{color}" '
                f'onclick="jumpToCard(\'{card_id}\')" '
                f'title="点击跳转至 {_esc(pos.name)} 持仓决策卡：{pos.weight_pct:.1f}% ({fmt_rmb(pos.amount_rmb)})">'
                f"{pos.weight_pct:.0f}%</button>"
            )
            legend_items.append(
                f'<button type="button" class="legend-item" onclick="jumpToCard(\'{card_id}\')">'
                f'<i style="background:{color}"></i>{_esc(pos.name)} <b>{pos.weight_pct:.1f}%</b></button>'
            )

            yield_cell = (
                f"<strong>{e.after_tax_yield_pct:.2f}%</strong>"
                f"<div class='sub'>折后 {e.effective_yield_pct:.2f}%</div>"
                if e.after_tax_yield_pct >= 1.5
                else f"<span class='muted-val'>{e.after_tax_yield_pct:.1f}%</span><div class='sub'>成长再投资</div>"
            )
            kill_mini = " <span class='mini-kill'>⚡限仓8%</span>" if pos.ic_decision == "tail_capped_buy" else ""
            chg_mini = (
                f" <span class='v42-mini-chg'>{_esc(t['v420_signals'][pos.uid]['v420_change_tag'])}</span>"
                if t["v420_signals"][pos.uid]["v420_change_tag"]
                else ""
            )
            port_rows.append(
                f"<tr class='quick-row' onclick=\"jumpToCard('{card_id}')\">"
                f"<td><span class='rank-dot' style='background:{color}'>{rank}</span></td>"
                f"<td><strong>{_esc(pos.name)}</strong>{kill_mini}{chg_mini}"
                f"<div class='sub'>{_esc(pos.ticker)} · {_esc(brief['role_tag'])}</div></td>"
                f"<td><span class='ai-badge {ai_css}'>{ai_icon} {e.ai_shock_grade}级</span>"
                f"<div class='sub'>05:{t['v420_signals'][pos.uid]['aishock']['AISHOCK_05']} / 06:{t['v420_signals'][pos.uid]['aishock']['AISHOCK_06']}</div></td>"
                f"<td class='num'><strong>{pos.weight_pct:.1f}%</strong><div class='sub'>{fmt_rmb(pos.amount_rmb)}</div></td>"
                f"<td class='num'>{fmt_pe(e.current_pe)}</td>"
                f"<td class='num'>{yield_cell}</td>"
                f"<td class='num pos'><strong>{pos.expected_return_ann_pct:.1f}%</strong></td>"
                f"<td class='num neg'>-{pos.expected_downside_pct:.1f}%<div class='sub'>σ {pos.downside_vol_pct:.1f}%</div></td>"
                f"<td class='num'><strong>{pos.payoff_ratio:.2f}x</strong></td>"
                f"<td><button type='button' class='jump-btn' onclick=\"event.stopPropagation();jumpToCard('{card_id}')\">看理由 ↓</button></td>"
                f"</tr>"
            )

            ic_cards.append(
                _render_ic_card_html(
                    tid=tid,
                    card_id=card_id,
                    rank_label=f"#{rank}",
                    accent_color=color,
                    e=e,
                    brief=brief,
                    pos=pos,
                    back_anchor=f"top-{tid}",
                    back_label="返回组合总览",
                    v420_sig=t["v420_signals"][pos.uid],
                )
            )

        if port.cash_pct > 0:
            bar_segs.append(
                f'<div class="alloc-seg cash" style="width:{port.cash_pct}%" '
                f'title="现金储备 {port.cash_pct:.1f}% ({fmt_rmb(port.cash_reserve_rmb)})">'
                f"现金 {port.cash_pct:.0f}%</div>"
            )
            legend_items.append(
                f'<span class="legend-item static"><i style="background:#94a3b8"></i>现金储备 <b>{port.cash_pct:.1f}%</b></span>'
            )
            port_rows.append(
                f"<tr class='cash-row'>"
                f"<td>-</td><td><strong>现金储备（货币/短债）</strong><div class='sub'>风险预算与同簇/跨簇AI因子约束后自然留存，不强行凑满仓</div></td>"
                f"<td><span class='ai-badge ai-a'>🛡️ 现金</span></td>"
                f"<td class='num'><strong>{port.cash_pct:.1f}%</strong><div class='sub'>{fmt_rmb(port.cash_reserve_rmb)}</div></td>"
                f"<td class='num'>-</td>"
                f"<td class='num'>{cfg.risk_free_ann_pct:.2f}%</td>"
                f"<td class='num'>{cfg.risk_free_ann_pct:.1f}%</td>"
                f"<td class='num'>0.0%</td>"
                f"<td class='num'>-</td>"
                f"<td><span class='badge cash'>风险缓冲</span></td>"
                f"</tr>"
            )

        # ---- Sub-tab 2: Bench & Watchlist Full IC Decision Cards ----
        bench_rows: list[str] = []
        bench_cards: list[str] = []
        qual_counter = 0
        watch_counter = 0
        for e in bench_list:
            brief = _get_ic_brief(e.uid)
            assert brief, f"Missing bench brief for {e.uid}"
            card_id = f"bcard-{tid}-{e.uid}"
            _, ai_css, ai_icon = _ai_grade_label(e.ai_shock_grade)
            is_qual = e.ic_decision in ("core_buy", "tail_capped_buy")
            if is_qual:
                qual_counter += 1
                rank_lbl = f"候补#{qual_counter}"
                accent = "#0d9488" if e.ic_decision == "core_buy" else "#d97706"
                group_key = "qualified"
                st_badge = (
                    "<span class='badge capped'>⚡限仓候补</span>"
                    if e.ic_decision == "tail_capped_buy"
                    else "<span class='badge buy'>✅达标候补</span>"
                )
            else:
                watch_counter += 1
                rank_lbl = f"观察#{watch_counter}"
                accent = "#0284c7"
                group_key = "watch"
                st_badge = "<span class='badge watch'>👀观察待价</span>"

            yield_cell = (
                f"<strong>{e.after_tax_yield_pct:.2f}%</strong>"
                f"<div class='sub'>折后 {e.effective_yield_pct:.2f}%</div>"
                if e.after_tax_yield_pct >= 1.5
                else f"<span class='muted-val'>{e.after_tax_yield_pct:.1f}%</span><div class='sub'>成长型</div>"
            )
            search_blob = _esc(
                f"{e.name} {e.ticker} {clabel(e.cluster)} {brief['role_tag']} {brief['one_liner']} {e.ai_shock_grade} {e.ai_shock_note}".lower()
            )
            b_sig = t["v420_signals"][e.uid]
            b_chg = f" <span class='v42-mini-chg'>{_esc(b_sig['v420_change_tag'])}</span>" if b_sig["v420_change_tag"] else ""
            bench_rows.append(
                f"<tr class='quick-row bench-row' data-bench-group='{group_key}' data-text='{search_blob}' onclick=\"jumpToCard('{card_id}')\">"
                f"<td><span class='rank-pill' style='background:{accent}'>{rank_lbl}</span></td>"
                f"<td>{st_badge}</td>"
                f"<td><strong>{_esc(e.name)}</strong>{b_chg}<div class='sub'>{_esc(e.ticker)} · {_esc(brief['role_tag'])}</div></td>"
                f"<td><span class='ai-badge {ai_css}'>{ai_icon} {e.ai_shock_grade}级</span>"
                f"<div class='sub'>05:{b_sig['aishock']['AISHOCK_05']} / 06:{b_sig['aishock']['AISHOCK_06']}</div></td>"
                f"<td class='num'>{fmt_pe(e.current_pe)}</td>"
                f"<td class='num'>{yield_cell}</td>"
                f"<td class='num {'pos' if e.expected_return_ann_pct >= cfg.min_er_ann_pct else ''}'><strong>{e.expected_return_ann_pct:.1f}%</strong></td>"
                f"<td class='num neg'>-{e.expected_downside_pct:.1f}%<div class='sub'>σ {e.downside_vol_pct:.1f}%</div></td>"
                f"<td class='num'><strong>{e.payoff_ratio:.2f}x</strong></td>"
                f"<td><button type='button' class='jump-btn' onclick=\"event.stopPropagation();jumpToCard('{card_id}')\">看理由 ↓</button></td>"
                f"</tr>"
            )

            bench_cards.append(
                _render_ic_card_html(
                    tid=tid,
                    card_id=card_id,
                    rank_label=rank_lbl,
                    accent_color=accent,
                    e=e,
                    brief=brief,
                    pos=None,
                    back_anchor=f"bench-top-{tid}",
                    back_label="返回备选速览",
                    bench_group=group_key,
                    v420_sig=b_sig,
                )
            )

        # Notable omissions spotlight (4 famous companies per track)
        omission_cards: list[str] = []
        for item in get_notable_omissions(tid):
            oe = ev_by_uid[item["uid"]]
            dec_cn, dec_css = DECISION_LABELS[oe.ic_decision]
            er_cls = "pos" if oe.expected_return_ann_pct >= cfg.min_er_ann_pct else "neg"
            omission_cards.append(
                f"""
                <div class="omit-card">
                  <div class="omit-head">
                    <div><strong>{_esc(oe.name)}</strong> <span class="sub">{_esc(oe.ticker)}</span></div>
                    <span class="badge {dec_css}">{dec_cn}</span>
                  </div>
                  <div class="omit-nums">
                    <span>PE <b>{fmt_pe(oe.current_pe)}</b></span>
                    <span>Y_eff <b>{oe.effective_yield_pct:.2f}%</b></span>
                    <span class="{er_cls}">年化E[R] <b>{oe.expected_return_ann_pct:.1f}%</b></span>
                    <span class="neg">下行σ <b>{oe.downside_vol_pct:.1f}%</b></span>
                  </div>
                  <div class="omit-why">{_esc(item['why'])}</div>
                </div>
                """
            )

        # Stress test rows
        stress_rows = "".join(
            f"<tr><td><strong>{_esc(st.name)}</strong></td>"
            f"<td>{_esc(st.description)}</td>"
            f"<td class='num neg'><strong>-{st.portfolio_drawdown_pct:.1f}%</strong></td>"
            f"<td class='num neg'>-{fmt_rmb(st.loss_rmb)}</td>"
            f"<td>{_esc('、'.join(clabel(c) for c in st.hardest_hit_clusters) or '-')}</td></tr>"
            for st in port.stress_tests
        )

        # ---- Sub-tab 3: Full Stage-2 Audit Table (with 128/128 company one-liners & jump links) ----
        cand_rows: list[str] = []
        for e in ev_list:
            dec_cn, dec_css = DECISION_LABELS[e.ic_decision]
            star = "★ " if e.uid in in_port else ""
            one_liner = _get_any_one_liner(e.uid)
            assert one_liner, f"Missing one_liner for {e.uid}"

            if e.uid in in_port:
                jump_chip = (
                    f"<button type='button' class='mini-jump' "
                    f"onclick=\"jumpAcrossSubtab('{tid}','portfolio','card-{tid}-{e.uid}')\">看持仓卡 ↗</button>"
                )
            elif e.ic_decision != "reject":
                jump_chip = (
                    f"<button type='button' class='mini-jump bench' "
                    f"onclick=\"jumpAcrossSubtab('{tid}','bench','bcard-{tid}-{e.uid}')\">看备选卡 ↗</button>"
                )
            else:
                jump_chip = ""

            down_items = "".join(
                f"<li><strong>{_esc(s.name)}</strong> [{_esc(s.category)}]：概率 <b>{s.probability*100:.0f}%</b>，"
                f"股价冲击 <span class='neg'>-{s.price_impact_pct:.0f}%</span>"
                + (
                    f"，股息/回购削减 <span class='neg'>-{s.dividend_cut_pct:.0f}%</span>"
                    if s.dividend_cut_pct > 0
                    else ""
                )
                + (f"（前瞻指标：{_esc(s.trigger_sign)}）" if s.trigger_sign else "")
                + "</li>"
                for s in e.downside_scenarios
            )
            up_items = "".join(
                f"<li><strong>{_esc(u.name)}</strong> [{_esc(u.category)}]：概率 <b>{u.probability*100:.0f}%</b>，"
                f"股价弹性 <span class='pos'>+{u.price_impact_pct:.0f}%</span>"
                + (
                    f"，回报提升 <span class='pos'>+{u.dividend_boost_pct:.0f}%</span>"
                    if u.dividend_boost_pct > 0
                    else ""
                )
                + f"（窗口 {u.horizon_months} 个月）</li>"
                for u in e.upside_catalysts
            )
            c_sig = t["v420_signals"][e.uid]
            c_chg = f" <span class='v42-mini-chg'>{_esc(c_sig['v420_change_tag'])}</span>" if c_sig["v420_change_tag"] else ""
            c_cap = " <span class='v42-mini-cap'>🔒5.0封顶</span>" if c_sig["lens_veto_capped"] else ""
            cand_rows.append(
                f"<tr class='cand-row' data-decision='{e.ic_decision}' data-text='{_esc((e.name + ' ' + e.ticker + ' ' + clabel(e.cluster) + ' ' + one_liner + ' ' + e.ai_shock_grade + ' ' + e.ai_shock_note + ' ' + c_sig['primary_cohort'] + ' ' + c_sig['v420_change_tag']).lower())}'>"
                f"<td><span class='badge {dec_css}'>{star}{dec_cn}</span>{jump_chip}</td>"
                f"<td><strong>{_esc(e.name)}</strong> <span class='ai-badge {_ai_grade_label(e.ai_shock_grade)[1]}'>{_ai_grade_label(e.ai_shock_grade)[2]}{e.ai_shock_grade}</span>{c_cap}{c_chg}<div class='sub'>{_esc(e.ticker)} · {_esc(clabel(e.cluster))} · {_esc(COHORT_META[c_sig['primary_cohort']][0])}</div></td>"
                f"<td class='num'>{fmt_pe(e.current_pe)}</td>"
                f"<td class='num'>{e.after_tax_yield_pct:.2f}%</td>"
                f"<td class='num'><strong>{e.effective_yield_pct:.2f}%</strong></td>"
                f"<td class='num'>{e.base_return_2y_pct:+.1f}%</td>"
                f"<td class='num neg'>-{e.expected_downside_pct:.1f}%</td>"
                f"<td class='num'>{e.downside_vol_pct:.1f}%</td>"
                f"<td class='num pos'>+{e.expected_upside_catalyst_pct:.1f}%</td>"
                f"<td class='num {'pos' if e.expected_return_ann_pct >= cfg.min_er_ann_pct else 'neg'}'><strong>{e.expected_return_ann_pct:.1f}%</strong></td>"
                f"<td class='num'>{e.payoff_ratio:.2f}x</td>"
                f"<td class='num'>{e.sortino_ratio:.2f}</td>"
                f"<td><details><summary>{_esc(e.top_downside_summary)} | {_esc(e.top_catalyst_summary)}</summary>"
                f"<div class='detail-box'>"
                f"<div class='reason-line'><b>公司画像：</b>{_esc(one_liner)}</div>"
                f"<div class='v42-radar-row'>{_aishock_pills_html(c_sig)}{_v420_badges_html(c_sig)}</div>"
                f"<div class='reason-line'><b>🤖 IQS v4.2.0 双向 AI 冲击（{_esc(_ai_grade_label(e.ai_shock_grade)[0])}）：</b>{_esc(e.ai_shock_note)}</div>"
                f"<div class='reason-line'><b>裁决依据：</b>{_esc('；'.join(e.ic_reasons))}</div>"
                f"<div class='reason-line'><b>实证备注：</b>{_esc(e.notes)}</div>"
                f"<div class='detail-grid'>"
                f"<div><h5>芒格反向情景（左尾拆解）</h5><ul>{down_items}</ul></div>"
                f"<div><h5>正向催化事件（弹性拆解）</h5><ul>{up_items}</ul></div>"
                f"</div></div></details></td>"
                f"</tr>"
            )

        cluster_pills = "".join(
            f"<span class='cluster-pill'>{_esc(clabel(k))} <b>{v:.1f}%</b></span>"
            for k, v in sorted(port.cluster_weights_pct.items(), key=lambda kv: kv[1], reverse=True)
        )

        # Bench filter bar pills (hide "达标候补" pill if 0 qualified overflow, e.g. AIDD)
        bench_filter_pills = [
            f"<button type='button' class='bf-pill active' data-group='all' onclick=\"setBenchGroup('{tid}','all',this)\">全部备选 ({len(bench_list)})</button>"
        ]
        if len(bench_qual) > 0:
            bench_filter_pills.append(
                f"<button type='button' class='bf-pill' data-group='qualified' onclick=\"setBenchGroup('{tid}','qualified',this)\">✅ 达标候补·可替换 ({len(bench_qual)})</button>"
            )
        bench_filter_pills.append(
            f"<button type='button' class='bf-pill' data-group='watch' onclick=\"setBenchGroup('{tid}','watch',this)\">👀 观察待价·等买点 ({len(bench_watch)})</button>"
        )

        bench_sub_summary = (
            f"{len(bench_qual)} 达标候补 · {len(bench_watch)} 观察待价"
            if len(bench_qual) > 0
            else f"{len(bench_watch)} 观察待价"
        )

        panels_html.append(
            f"""
            <section id="panel-{tid}" class="tab-panel{active_cls}">
              <div id="top-{tid}" class="kpi-grid">
                <div class="kpi"><div class="kpi-label">漏斗收紧（原核心 → 实盘 / 备选）</div><div class="kpi-val">{t['prior_core_count']} → {port.position_count} 持仓 / {len(bench_list)} 备选</div><div class="kpi-sub">复筛 {counts['total']} 家 · 淘汰 {counts['reject']} 家</div></div>
                <div class="kpi"><div class="kpi-label">股票配置 / 现金储备</div><div class="kpi-val">{port.invested_pct:.1f}% / {port.cash_pct:.1f}%</div><div class="kpi-sub">{fmt_rmb(port.invested_rmb)} + {fmt_rmb(port.cash_reserve_rmb)} 现金</div></div>
                <div class="kpi"><div class="kpi-label">组合年化期望回报 E[R]</div><div class="kpi-val pos">{port.portfolio_er_ann_pct:.2f}%</div><div class="kpi-sub">风险调整有效回报 Y_eff = {port.portfolio_effective_yield_pct:.2f}%</div></div>
                <div class="kpi"><div class="kpi-label">组合赔率 / 下行波动 σ</div><div class="kpi-val">{port.portfolio_payoff_ratio:.2f}x / {port.portfolio_downside_vol_proxy_pct:.1f}%</div><div class="kpi-sub">有效分散度 N_eff = {port.effective_n:.2f} · Top3 = {port.top3_weight_pct:.1f}%</div></div>
              </div>

              <div class="subtabs" id="subtabs-{tid}">
                <button type="button" class="subtab-btn active" data-sub="portfolio" onclick="showSubtab('{tid}','portfolio',this)">
                  🎯 ¥100万实盘组合 <span class="st-count">{port.position_count} 只决策卡</span>
                </button>
                <button type="button" class="subtab-btn" data-sub="bench" onclick="showSubtab('{tid}','bench',this)">
                  📋 备选池决策卡 <span class="st-count">{len(bench_list)} 只（{bench_sub_summary}）</span>
                </button>
                <button type="button" class="subtab-btn" data-sub="audit" onclick="showSubtab('{tid}','audit',this)">
                  🚫 淘汰池 &amp; 全量底稿 <span class="st-count">{counts['reject']} 淘汰 / 共 {counts['total']} 家</span>
                </button>
              </div>

              <!-- SUBTAB 1: PORTFOLIO -->
              <div id="sub-{tid}-portfolio" class="subtab-panel active">
                <div class="card">
                  <div class="card-head">
                    <h3>{_esc(cfg.name)} — 仓位速览（点击色条或行直达个股投委会决策卡）</h3>
                    <span class="hint-chip">同风险簇上限 ≤ {cfg.max_cluster_weight*100:.0f}% · 尾险限仓 ≤ {cfg.tail_risk_single_cap*100:.0f}%</span>
                  </div>
                  <div class="alloc-bar">{''.join(bar_segs)}</div>
                  <div class="legend">{''.join(legend_items)}</div>
                  <div class="cluster-pills">{cluster_pills}</div>
                  <div class="table-wrap">
                    <table class="quick-table">
                      <thead>
                        <tr>
                          <th>#</th><th>公司 &amp; 组合角色</th><th>AI防弹</th><th class="num">仓位 / 金额</th><th class="num">PE</th>
                          <th class="num">税后回报 → 折后</th><th class="num">年化 E[R]</th>
                          <th class="num">期望下行</th><th class="num">赔率</th><th>直达理由</th>
                        </tr>
                      </thead>
                      <tbody>{''.join(port_rows)}</tbody>
                    </table>
                  </div>
                </div>

                <div class="section-header">
                  <div>
                    <h3>🎯 实盘持仓「一页纸」买方投委会决策卡（共 {port.position_count} 只）</h3>
                    <p class="sec-sub">拒绝摊大饼：每张卡直答五个核心问题——①公司是谁 ②核心亮点与回报持续性 ③税后实得股息/回购 ④上升空间与 Top2 强催化 ⑤Top2 致命下行风险与唯一盯盘红线。</p>
                  </div>
                  <button type="button" class="cta-switch-btn" onclick="switchSubtabByName('{tid}','bench')">
                    📋 查看本赛道 {len(bench_list)} 只备选池决策卡 →
                  </button>
                </div>
                <div class="ic-cards-stack">
                  {''.join(ic_cards)}
                </div>

                <div class="card omit-section">
                  <div class="card-head">
                    <h3>🚫 为什么没买这些熟面孔？（买方纪律对照）</h3>
                    <span class="hint-chip">好公司 ≠ 好赔率 · 坚决不向估值泡沫、低息或伪高息妥协</span>
                  </div>
                  <div class="omit-grid">{''.join(omission_cards)}</div>
                </div>

                <div class="card">
                  <h3>🛡️ 相关性尾部压力测试（¥100万组合最坏情景回撤）</h3>
                  <div class="table-wrap">
                    <table>
                      <thead><tr><th>压力情景</th><th>冲击传导机制</th><th class="num">组合回撤</th><th class="num">预计损益</th><th>最大受损簇</th></tr></thead>
                      <tbody>{stress_rows}</tbody>
                    </table>
                  </div>
                </div>
              </div>

              <!-- SUBTAB 2: BENCH & WATCHLIST FULL IC CARDS -->
              <div id="sub-{tid}-bench" class="subtab-panel">
                <div id="bench-top-{tid}" class="card">
                  <div class="card-head">
                    <div>
                      <h3>📋 备选替补 &amp; 回调观察池速览（共 {len(bench_list)} 只 · 与实盘持仓同等深度决策卡）</h3>
                      <p class="sec-sub">「✅ 达标候补」已全部通过量化硬线，可随时替换组合标的；「👀 观察待价」质地过关但差一步价格/息率买点，每张卡已标明精确换入条件。</p>
                    </div>
                  </div>
                  <div class="bench-toolbar">
                    <div class="bf-pills" id="bf-pills-{tid}">{''.join(bench_filter_pills)}</div>
                    <input type="text" class="bench-search" id="bench-search-{tid}" placeholder="搜索备选公司/代码/赛道关键词..." oninput="filterBench('{tid}')" />
                  </div>
                  <div class="table-wrap">
                    <table class="quick-table" id="bench-table-{tid}">
                      <thead>
                        <tr>
                          <th>顺位</th><th>备选级别</th><th>公司 &amp; 备选角色</th><th>AI防弹</th><th class="num">PE</th>
                          <th class="num">税后回报 → 折后</th><th class="num">年化 E[R]</th>
                          <th class="num">期望下行</th><th class="num">赔率</th><th>直达卡片</th>
                        </tr>
                      </thead>
                      <tbody>{''.join(bench_rows)}</tbody>
                    </table>
                  </div>
                </div>

                <div class="section-header">
                  <div>
                    <h3>🃏 备选个股「一页纸」投委会决策卡（含换入/买点触发条件）</h3>
                    <p class="sec-sub">按顶部筛选按钮或搜索框可实时过滤下方卡片。</p>
                  </div>
                  <button type="button" class="cta-switch-btn secondary" onclick="switchSubtabByName('{tid}','portfolio')">
                    ← 返回 ¥100万实盘组合
                  </button>
                </div>
                <div class="ic-cards-stack" id="bench-cards-{tid}">
                  {''.join(bench_cards)}
                </div>
              </div>

              <!-- SUBTAB 3: REJECTS & FULL STAGE-2 AUDIT TABLE -->
              <div id="sub-{tid}-audit" class="subtab-panel">
                <div class="card">
                  <div class="card-head">
                    <div>
                      <h3>🚫 淘汰池 &amp; 全量二阶段审查明细（共 {counts['total']} 家 · 淘汰 {counts['reject']} 家）</h3>
                      <p class="sec-sub">保留 100% 审计可追溯性：每家公司展开后均含「公司画像」+ 完整芒格反向情景与正向催化；持仓/备选股可直接一键跳转决策卡。</p>
                    </div>
                    <div class="filters">
                      <input type="text" placeholder="搜索公司/代码/业务关键词..." oninput="filterTable('{tid}')" id="search-{tid}" />
                      <select onchange="filterTable('{tid}')" id="dec-{tid}">
                        <option value="all">全部状态 ({counts['total']})</option>
                        <option value="reject">仅看淘汰/证伪 ({counts['reject']})</option>
                        <option value="watch_wait_price">观察待价 ({counts['watch_wait_price']})</option>
                        <option value="core_buy">核心买入 ({counts['core_buy']})</option>
                        <option value="tail_capped_buy">尾险限仓买入 ({counts['tail_capped_buy']})</option>
                      </select>
                    </div>
                  </div>
                  <div class="table-wrap">
                    <table id="table-{tid}">
                      <thead>
                        <tr>
                          <th>裁决</th><th>公司</th><th class="num">PE</th><th class="num">税后回报</th><th class="num">Y_eff</th>
                          <th class="num">2Y基准</th><th class="num">期望下行</th><th class="num">下行σ</th><th class="num">期望催化</th>
                          <th class="num">年化E[R]</th><th class="num">赔率</th><th class="num">Sortino</th><th>最大左尾 &amp; 最大催化（点击展开画像与明细）</th>
                        </tr>
                      </thead>
                      <tbody>{''.join(cand_rows)}</tbody>
                    </table>
                  </div>
                </div>
              </div>
            </section>
            """
        )

    total_holdings = sum(t["portfolio"].position_count for t in tracks)
    total_bench = sum(
        sum(
            1
            for e in t["evaluated"]
            if e.uid not in {p.uid for p in t["portfolio"].positions}
            and e.ic_decision != "reject"
        )
        for t in tracks
    )
    total_all = sum(t["counts"]["total"] for t in tracks)

    # Build top executive v4.1.0 -> v4.2.0 conclusion change dashboard
    diff_rows_html: list[str] = []
    for tr in tracks:
        t_short = tr["config"].name.split("：")[0]
        for ch in tr["v420_changes"]:
            if not ch["tag"] and abs(ch["w_after"] - ch["w_before"]) < 0.05:
                continue
            w_cell = (
                f"{ch['w_before']:.1f}% → <strong>{ch['w_after']:.1f}%</strong>"
                if abs(ch["w_after"] - ch["w_before"]) >= 0.05
                else (f"{ch['w_after']:.1f}% (不变)" if ch["w_after"] > 0 else "—")
            )
            g_cell = (
                f"AI {ch['grade_before']} → <strong>{ch['grade_after']}</strong>"
                if ch["grade_before"] != ch["grade_after"]
                else f"AI {ch['grade_after']}"
            )
            d_cell = (
                f"{DECISION_LABELS[ch['dec_before']][0]} → <strong>{DECISION_LABELS[ch['dec_after']][0]}</strong>"
                if ch["dec_before"] != ch["dec_after"]
                else DECISION_LABELS[ch["dec_after"]][0]
            )
            diff_rows_html.append(
                f"<tr>"
                f"<td><span class='badge watch'>{_esc(t_short)}</span></td>"
                f"<td><strong>{_esc(ch['name'])}</strong> <span class='sub'>{_esc(ch['ticker'])}</span></td>"
                f"<td><span class='v42-mini-chg'>{_esc(ch['tag'])}</span></td>"
                f"<td class='num'>{w_cell}</td>"
                f"<td>{d_cell} / {g_cell}</td>"
                f"<td>{_esc(ch['note'])}</td>"
                f"</tr>"
            )

    v420_banner_html = f"""
  <div class="v42-diff-card">
    <details open>
      <summary class="v42-diff-sum">
        <div>
          <strong>🔄 IQS v4.1.0 → v4.2.0 新增 AI 正负冲击、5 类人群与 Wave B 实盘复核：核心结论变动一览（共 {len(diff_rows_html)} 项关键变动）</strong>
          <div class="sub">轨道 1（7 只）与轨道 3（8 只）核心持仓 100% 通过零换股；轨道 2 触发 TLX.AX 8% Kill-Switch 熔断；轨道 4 发生「3 进 3 出」大换血；多只标的 AI 评级正名升级或降为观察待价。</div>
        </div>
        <span class="hint-chip">点击折叠/展开明细</span>
      </summary>
      <div class="v42-diff-body">
        <div class="table-wrap">
          <table>
            <thead><tr><th>轨道</th><th>公司</th><th>v4.2.0 变动标签</th><th class="num">组合仓位</th><th>裁决 / AI 评级</th><th>核心触发机制</th></tr></thead>
            <tbody>{''.join(diff_rows_html)}</tbody>
          </table>
        </div>
      </div>
    </details>
  </div>
"""

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>IQS v4.2.0 买方投委会持仓 &amp; 备选决策书（含双向 AI 冲击、5 类人群与 Wave B 复核）</title>
<style>
  :root {{
    --bg: #f1f5f9; --card: #ffffff; --text: #0f172a; --muted: #475569;
    --border: #e2e8f0; --accent: #1d4ed8; --pos: #047857; --neg: #b91c1c;
  }}
  * {{ box-sizing: border-box; }}
  html {{ scroll-behavior: smooth; }}
  body {{ margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif; background: var(--bg); color: var(--text); line-height: 1.55; }}
  header {{ background: linear-gradient(135deg, #0f172a 0%, #1e3a8a 100%); color: #fff; padding: 24px 28px; }}
  header h1 {{ margin: 0 0 6px 0; font-size: 22px; letter-spacing: -0.2px; }}
  header p {{ margin: 0; color: #cbd5e1; font-size: 13px; max-width: 1220px; }}
  .container {{ max-width: 1380px; margin: 0 auto; padding: 20px; }}

  /* Primary Track Tabs */
  .tabs {{ display: flex; flex-wrap: wrap; gap: 10px; margin-bottom: 16px; position: sticky; top: 0; z-index: 30; background: rgba(241,245,249,0.95); backdrop-filter: blur(8px); padding: 8px 0; border-bottom: 1px solid rgba(203,213,225,0.6); }}
  .tab-btn {{ border: 1px solid #cbd5e1; background: #fff; color: var(--text); padding: 9px 14px; border-radius: 10px; cursor: pointer; font-weight: 600; font-size: 13px; transition: all .15s; box-shadow: 0 1px 2px rgba(15,23,42,0.04); }}
  .tab-btn:hover {{ border-color: var(--accent); transform: translateY(-1px); }}
  .tab-btn.active {{ background: #1e3a8a; color: #fff; border-color: #1e3a8a; }}
  .tab-pill {{ font-weight: 500; font-size: 11px; background: rgba(148,163,184,0.2); padding: 2px 7px; border-radius: 99px; margin-left: 6px; }}
  .tab-btn.active .tab-pill {{ background: rgba(255,255,255,0.22); color: #fff; }}
  .tab-panel {{ display: none; }}
  .tab-panel.active {{ display: block; }}

  /* 3-Mode Subtabs inside each track */
  .subtabs {{ display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 16px; background: #e2e8f0; padding: 5px; border-radius: 12px; }}
  .subtab-btn {{ flex: 1 1 220px; border: none; background: transparent; color: #334155; padding: 10px 14px; border-radius: 9px; cursor: pointer; font-weight: 700; font-size: 13.5px; transition: all .15s; display: flex; align-items: center; justify-content: center; gap: 8px; flex-wrap: wrap; }}
  .subtab-btn:hover {{ background: rgba(255,255,255,0.65); color: #0f172a; }}
  .subtab-btn.active {{ background: #ffffff; color: #1e3a8a; box-shadow: 0 2px 5px rgba(15,23,42,0.08); }}
  .st-count {{ font-size: 11.5px; font-weight: 600; background: #f1f5f9; color: #475569; padding: 2px 8px; border-radius: 999px; }}
  .subtab-btn.active .st-count {{ background: #eff6ff; color: #1d4ed8; }}
  .subtab-panel {{ display: none; }}
  .subtab-panel.active {{ display: block; }}

  /* KPI strip */
  .kpi-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(230px, 1fr)); gap: 12px; margin-bottom: 14px; }}
  .kpi {{ background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 14px 16px; box-shadow: 0 1px 2px rgba(15,23,42,0.03); }}
  .kpi-label {{ font-size: 12px; color: var(--muted); }}
  .kpi-val {{ font-size: 20px; font-weight: 700; margin: 3px 0; }}
  .kpi-sub {{ font-size: 12px; color: var(--muted); }}

  /* Standard card */
  .card {{ background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 18px; margin-bottom: 18px; box-shadow: 0 1px 3px rgba(15,23,42,0.04); }}
  .card h3 {{ margin: 0 0 10px 0; font-size: 16px; }}
  .card-head {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 10px; margin-bottom: 12px; }}
  .card-head h3 {{ margin: 0; }}
  .hint-chip {{ font-size: 12px; color: #475569; background: #f1f5f9; border: 1px solid #e2e8f0; border-radius: 999px; padding: 3px 10px; }}

  /* Interactive allocation bar */
  .alloc-bar {{ display: flex; height: 30px; border-radius: 8px; overflow: hidden; margin-bottom: 10px; background: #e2e8f0; }}
  .alloc-seg {{ border: none; padding: 0; margin: 0; color: #fff; font-size: 11.5px; font-weight: 700; display: flex; align-items: center; justify-content: center; white-space: nowrap; overflow: hidden; cursor: pointer; transition: filter .15s; }}
  .alloc-seg:hover {{ filter: brightness(1.12); }}
  .alloc-seg.cash {{ background: #94a3b8; cursor: default; }}
  .legend {{ display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 10px; }}
  .legend-item {{ display: inline-flex; align-items: center; gap: 5px; font-size: 12px; color: #334155; background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 999px; padding: 3px 10px; cursor: pointer; transition: all .15s; }}
  .legend-item:hover {{ border-color: #2563eb; background: #eff6ff; }}
  .legend-item.static {{ cursor: default; }}
  .legend-item.static:hover {{ border-color: #e2e8f0; background: #f8fafc; }}
  .legend-item i {{ display: inline-block; width: 9px; height: 9px; border-radius: 2px; }}
  .cluster-pills {{ display: flex; flex-wrap: wrap; gap: 7px; margin-bottom: 12px; }}
  .cluster-pill {{ font-size: 11.5px; background: #f8fafc; border: 1px dashed #cbd5e1; color: #475569; border-radius: 6px; padding: 2px 8px; }}

  /* Bench toolbar */
  .bench-toolbar {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 10px; margin-bottom: 12px; }}
  .bf-pills {{ display: flex; flex-wrap: wrap; gap: 7px; }}
  .bf-pill {{ border: 1px solid #cbd5e1; background: #f8fafc; color: #334155; padding: 6px 12px; border-radius: 999px; font-size: 12.5px; font-weight: 600; cursor: pointer; transition: all .15s; }}
  .bf-pill:hover {{ border-color: #2563eb; color: #1d4ed8; }}
  .bf-pill.active {{ background: #1e3a8a; color: #fff; border-color: #1e3a8a; }}
  .bench-search {{ padding: 6px 12px; border: 1px solid #cbd5e1; border-radius: 8px; font-size: 13px; min-width: 240px; }}

  /* Tables */
  .table-wrap {{ overflow-x: auto; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 12.5px; }}
  th, td {{ padding: 8px 9px; border-bottom: 1px solid var(--border); text-align: left; vertical-align: middle; }}
  th {{ background: #f8fafc; color: #334155; font-weight: 600; white-space: nowrap; }}
  .num {{ text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }}
  .sub {{ font-size: 11px; color: var(--muted); font-weight: 400; }}
  .muted-val {{ color: #64748b; }}
  .pos {{ color: var(--pos); }}
  .neg {{ color: var(--neg); }}
  .cash-row {{ background: #f8fafc; }}
  .quick-row {{ cursor: pointer; transition: background .12s; }}
  .quick-row:hover {{ background: #eff6ff; }}
  .rank-dot {{ display: inline-flex; align-items: center; justify-content: center; width: 22px; height: 22px; border-radius: 999px; color: #fff; font-size: 11px; font-weight: 700; }}
  .rank-pill {{ display: inline-block; color: #fff; font-size: 11px; font-weight: 700; padding: 2px 7px; border-radius: 6px; white-space: nowrap; }}
  .mini-kill {{ display: inline-block; background: #fef3c7; color: #92400e; border: 1px solid #fcd34d; border-radius: 4px; padding: 0 5px; font-size: 10.5px; font-weight: 600; margin-left: 5px; vertical-align: middle; }}
  .jump-btn {{ border: 1px solid #bfdbfe; background: #eff6ff; color: #1d4ed8; padding: 3px 9px; border-radius: 6px; font-size: 11.5px; font-weight: 600; cursor: pointer; white-space: nowrap; }}
  .jump-btn:hover {{ background: #1d4ed8; color: #fff; }}
  .mini-jump {{ display: inline-block; margin-top: 4px; border: 1px solid #bfdbfe; background: #eff6ff; color: #1d4ed8; padding: 1px 6px; border-radius: 5px; font-size: 10.5px; font-weight: 600; cursor: pointer; }}
  .mini-jump.bench {{ border-color: #99f6e4; background: #f0fdfa; color: #0f766e; }}
  .mini-jump:hover {{ filter: brightness(0.92); }}

  /* Section header */
  .section-header {{ margin: 20px 0 12px 0; display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 10px; }}
  .section-header h3 {{ margin: 0 0 3px 0; font-size: 17px; color: #0f172a; }}
  .sec-sub {{ margin: 0; font-size: 12.5px; color: var(--muted); }}
  .cta-switch-btn {{ border: 1px solid #1d4ed8; background: #eff6ff; color: #1d4ed8; padding: 7px 14px; border-radius: 9px; font-size: 12.5px; font-weight: 700; cursor: pointer; transition: all .15s; white-space: nowrap; }}
  .cta-switch-btn:hover {{ background: #1d4ed8; color: #fff; }}
  .cta-switch-btn.secondary {{ border-color: #cbd5e1; background: #fff; color: #334155; }}
  .cta-switch-btn.secondary:hover {{ background: #f1f5f9; color: #0f172a; }}

  /* IC Decision Cards */
  .ic-cards-stack {{ display: flex; flex-direction: column; gap: 16px; margin-bottom: 22px; }}
  .ic-card {{ background: #fff; border: 1px solid #cbd5e1; border-left: 5px solid #2563eb; border-radius: 12px; padding: 16px 18px 12px 18px; box-shadow: 0 2px 6px rgba(15,23,42,0.05); scroll-margin-top: 72px; transition: box-shadow .3s, transform .2s; }}
  .ic-card.flash {{ box-shadow: 0 0 0 3px #3b82f6, 0 8px 20px rgba(37,99,235,0.18); }}
  .ic-head {{ display: flex; justify-content: space-between; align-items: flex-start; gap: 14px; flex-wrap: wrap; margin-bottom: 11px; }}
  .ic-title-block {{ flex: 1 1 520px; min-width: 0; }}
  .ic-title-line {{ display: flex; align-items: center; flex-wrap: wrap; gap: 8px; margin-bottom: 7px; }}
  .ic-rank {{ color: #fff; font-size: 12px; font-weight: 700; padding: 2px 8px; border-radius: 6px; }}
  .ic-name {{ margin: 0; font-size: 17px; font-weight: 700; color: #0f172a; }}
  .ic-meta {{ font-size: 12px; color: #64748b; }}
  .role-pill {{ font-size: 11.5px; font-weight: 600; background: #eff6ff; color: #1e40af; border: 1px solid #bfdbfe; padding: 2px 9px; border-radius: 999px; }}
  .kill-banner {{ font-size: 11.5px; font-weight: 700; background: #fef3c7; color: #92400e; border: 1px solid #f59e0b; padding: 2px 9px; border-radius: 999px; }}
  .ic-oneliner {{ font-size: 13px; color: #1e293b; background: #f8fafc; border-left: 3px solid #94a3b8; padding: 6px 10px; border-radius: 0 6px 6px 0; }}
  .ol-tag {{ display: inline-block; font-size: 11px; font-weight: 700; color: #475569; background: #e2e8f0; padding: 1px 6px; border-radius: 4px; margin-right: 7px; }}
  .ic-alloc-box {{ text-align: right; background: #f8fafc; border: 1px solid #e2e8f0; border-radius: 10px; padding: 8px 14px; min-width: 175px; }}
  .bench-box {{ background: #f8fafc; border-style: dashed; border-color: #94a3b8; }}
  .bench-status-line {{ margin-bottom: 3px; }}
  .ic-weight {{ font-size: 19px; font-weight: 800; color: #0f172a; font-variant-numeric: tabular-nums; }}
  .ic-amt {{ font-size: 13px; font-weight: 600; color: #1d4ed8; margin-left: 4px; }}
  .ic-pe-line {{ font-size: 12px; color: #475569; margin-top: 2px; }}

  /* Entry trigger strip for bench cards */
  .entry-trigger-box {{ margin-bottom: 12px; padding: 8px 12px; border-radius: 9px; font-size: 12.5px; line-height: 1.5; }}
  .entry-trigger-box.qualified {{ background: #f0fdfa; border: 1px solid #5eead4; color: #115e59; }}
  .entry-trigger-box.watch {{ background: #eef2ff; border: 1px solid #c7d2fe; color: #312e81; }}
  .et-tag {{ display: inline-block; font-size: 11px; font-weight: 700; padding: 1px 7px; border-radius: 5px; margin-right: 7px; background: rgba(15,23,42,0.08); }}

  /* AI Societal Shock Rating & US/China Policy Strip */
  .ai-pill, .ai-badge {{ display: inline-block; font-size: 11px; font-weight: 700; padding: 2px 8px; border-radius: 999px; white-space: nowrap; }}
  .ai-a {{ background: #dcfce7; color: #166534; border: 1px solid #86efac; }}
  .ai-b {{ background: #e0f2fe; color: #075985; border: 1px solid #7dd3fc; }}
  .ai-c {{ background: #fef3c7; color: #92400e; border: 1px solid #fcd34d; }}
  .ai-d {{ background: #fee2e2; color: #991b1b; border: 1px solid #fca5a5; }}
  .ai-shock-box {{ margin-bottom: 12px; padding: 9px 12px; border-radius: 9px; border: 1px solid #cbd5e1; }}
  .ai-shock-box.ai-a {{ background: #f0fdf4; border-color: #86efac; }}
  .ai-shock-box.ai-b {{ background: #f0f9ff; border-color: #bae6fd; }}
  .ai-shock-box.ai-c {{ background: #fffbeb; border-color: #fcd34d; }}
  .ai-shock-box.ai-d {{ background: #fef2f2; border-color: #fca5a5; }}
  .ai-shock-top {{ display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 6px; margin-bottom: 4px; }}
  .ai-shock-tag {{ font-size: 11.5px; font-weight: 700; color: #0f172a; }}
  .ai-fchips {{ display: flex; flex-wrap: wrap; gap: 5px; }}
  .ai-fchip {{ font-size: 10.5px; font-weight: 600; padding: 1px 7px; border-radius: 5px; }}
  .ai-fchip.safe {{ background: #dcfce7; color: #166534; }}
  .ai-fchip.hedge {{ background: #dbeafe; color: #1e40af; }}
  .ai-fchip.warn {{ background: #ffedd5; color: #9a3412; }}
  .ai-shock-text {{ font-size: 12.2px; color: #1e293b; line-height: 1.5; }}

  /* Visual Metrics Row inside IC Card */
  .ic-metrics-row {{ display: grid; grid-template-columns: 1fr 1.55fr; gap: 12px; margin-bottom: 13px; }}
  .metric-panel {{ border: 1px solid #e2e8f0; border-radius: 10px; padding: 10px 13px; background: #fcfcfd; }}
  .yield-panel {{ background: linear-gradient(135deg, #f0fdf4 0%, #ffffff 100%); border-color: #bbf7d0; }}
  .growth-panel {{ background: linear-gradient(135deg, #eff6ff 0%, #ffffff 100%); border-color: #bfdbfe; }}
  .mp-label {{ font-size: 11.5px; font-weight: 700; color: #475569; margin-bottom: 4px; }}
  .mp-yield-line {{ display: flex; align-items: baseline; flex-wrap: wrap; gap: 7px; }}
  .y-big {{ font-size: 20px; font-weight: 800; color: #047857; font-variant-numeric: tabular-nums; }}
  .y-big.growth-big {{ color: #1d4ed8; font-size: 17px; }}
  .y-arrow {{ font-size: 12px; color: #64748b; }}
  .y-eff {{ font-size: 18px; font-weight: 800; color: #065f46; background: #dcfce7; padding: 0 7px; border-radius: 6px; font-variant-numeric: tabular-nums; }}
  .y-muted {{ font-size: 13px; color: #475569; font-weight: 600; }}
  .mp-sub {{ font-size: 11.5px; color: #64748b; margin-top: 3px; }}

  .mp-head-row {{ display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 6px; margin-bottom: 6px; }}
  .mp-head-row .mp-label {{ margin-bottom: 0; }}
  .mp-badges {{ display: flex; gap: 6px; flex-wrap: wrap; font-size: 11.5px; }}
  .pill-er {{ background: #dcfce7; color: #166534; padding: 1px 7px; border-radius: 6px; }}
  .pill-pay {{ background: #eff6ff; color: #1e40af; padding: 1px 7px; border-radius: 6px; }}
  .pill-sort {{ background: #f1f5f9; color: #334155; padding: 1px 7px; border-radius: 6px; }}

  .asym-track {{ display: grid; grid-template-columns: 1fr 2px 1fr; align-items: center; gap: 6px; margin: 4px 0; }}
  .asym-left {{ display: flex; align-items: center; gap: 6px; }}
  .asym-right {{ display: flex; align-items: center; gap: 6px; }}
  .asym-num {{ font-size: 12px; font-weight: 700; min-width: 48px; font-variant-numeric: tabular-nums; }}
  .asym-left .asym-num {{ text-align: right; }}
  .asym-bar-wrap {{ flex: 1; height: 12px; background: #f1f5f9; border-radius: 4px; display: flex; overflow: hidden; }}
  .asym-bar-wrap.left {{ justify-content: flex-end; }}
  .asym-bar-wrap.right {{ justify-content: flex-start; }}
  .asym-bar {{ height: 100%; }}
  .asym-bar.down {{ background: #ef4444; border-radius: 4px 0 0 4px; }}
  .asym-bar.up-base {{ background: #059669; }}
  .asym-bar.up-cat {{ background: #34d399; border-radius: 0 4px 4px 0; }}
  .asym-axis {{ width: 2px; height: 18px; background: #64748b; border-radius: 1px; }}
  .asym-legend {{ display: flex; justify-content: space-between; font-size: 11px; flex-wrap: wrap; gap: 6px; margin-top: 2px; }}

  /* Focused 3-column thesis grid */
  .ic-grid {{ display: grid; grid-template-columns: 1.15fr 1fr 1.1fr; gap: 12px; }}
  .ic-col {{ border: 1px solid #e2e8f0; border-radius: 10px; padding: 11px 13px; background: #fff; display: flex; flex-direction: column; }}
  .col-moat {{ background: #f8fafc; }}
  .col-up {{ background: #f0fdf4; border-color: #dcfce7; }}
  .col-down {{ background: #fef2f2; border-color: #fee2e2; }}
  .ic-col-head {{ display: flex; justify-content: space-between; align-items: center; gap: 6px; font-size: 12.5px; font-weight: 700; color: #0f172a; margin-bottom: 8px; padding-bottom: 5px; border-bottom: 1px solid rgba(15,23,42,0.08); }}
  .col-stat {{ font-size: 11.5px; font-weight: 700; }}
  .thesis-p {{ margin: 0 0 8px 0; font-size: 12.5px; color: #1e293b; line-height: 1.55; }}
  .thesis-p:last-child {{ margin-bottom: 0; }}
  .thesis-p .lbl {{ font-weight: 700; color: #0f172a; }}

  .ev-list {{ list-style: none; padding: 0; margin: 0; display: flex; flex-direction: column; gap: 8px; }}
  .ev-list li {{ background: rgba(255,255,255,0.82); border: 1px solid rgba(15,23,42,0.07); border-radius: 8px; padding: 7px 9px; }}
  .ev-title {{ font-size: 12.5px; font-weight: 600; color: #0f172a; margin-bottom: 4px; line-height: 1.4; }}
  .ev-tags {{ display: flex; flex-wrap: wrap; gap: 5px; align-items: center; }}
  .ev-pill {{ font-size: 11px; font-weight: 700; padding: 1px 7px; border-radius: 5px; font-variant-numeric: tabular-nums; }}
  .ev-pill.up {{ background: #dcfce7; color: #166534; }}
  .ev-pill.up-sub {{ background: #d1fae5; color: #065f46; }}
  .ev-pill.down {{ background: #fee2e2; color: #991b1b; }}
  .ev-pill.down-sub {{ background: #ffedd5; color: #9a3412; }}
  .ev-win {{ font-size: 11px; color: #64748b; }}

  .col-down .ev-list {{ margin-bottom: 9px; }}
  .redline-box {{ margin-top: auto; padding: 8px 10px; background: #fffbeb; border: 1px solid #fcd34d; border-radius: 8px; font-size: 12px; color: #78350f; line-height: 1.45; }}
  .rl-title {{ font-weight: 700; color: #92400e; }}

  .ic-foot {{ display: flex; justify-content: space-between; align-items: center; flex-wrap: wrap; gap: 8px; margin-top: 10px; padding-top: 8px; border-top: 1px dashed #e2e8f0; font-size: 11.5px; color: #64748b; }}
  .back-top {{ color: #2563eb; text-decoration: none; font-weight: 600; }}
  .back-top:hover {{ text-decoration: underline; }}

  /* Notable omissions grid */
  .omit-grid {{ display: grid; grid-template-columns: repeat(2, minmax(0, 1fr)); gap: 12px; }}
  .omit-card {{ border: 1px solid #e2e8f0; background: #f8fafc; border-radius: 10px; padding: 11px 13px; }}
  .omit-head {{ display: flex; justify-content: space-between; align-items: center; gap: 8px; margin-bottom: 6px; }}
  .omit-nums {{ display: flex; flex-wrap: wrap; gap: 10px; font-size: 11.5px; color: #475569; margin-bottom: 6px; font-variant-numeric: tabular-nums; }}
  .omit-why {{ font-size: 12.5px; color: #334155; line-height: 1.5; }}

  /* Badges & audit detail */
  .filters {{ display: flex; gap: 8px; flex-wrap: wrap; }}
  .filters input, .filters select {{ padding: 6px 10px; border: 1px solid var(--border); border-radius: 8px; font-size: 13px; }}
  .badge {{ display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 11px; font-weight: 600; white-space: nowrap; }}
  .badge.buy {{ background: #dcfce7; color: #166534; }}
  .badge.capped {{ background: #fef3c7; color: #92400e; }}
  .badge.watch {{ background: #e0f2fe; color: #075985; }}
  .badge.reject {{ background: #fee2e2; color: #991b1b; }}
  .badge.cash {{ background: #e2e8f0; color: #334155; }}
  td details summary {{ cursor: pointer; color: #1e293b; font-size: 12px; }}
  .detail-box {{ margin-top: 8px; padding: 10px 12px; background: #f8fafc; border-radius: 8px; border: 1px solid var(--border); }}
  .reason-line {{ font-size: 12px; margin-bottom: 5px; }}
  .detail-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 12px; margin-top: 8px; }}
  .detail-grid h5 {{ margin: 0 0 6px 0; font-size: 12px; color: #334155; }}
  .detail-grid ul {{ margin: 0; padding-left: 16px; font-size: 12px; }}
  .detail-grid li {{ margin-bottom: 4px; }}

  /* v4.2.0 Diff Banner & Bidirectional Radar Chips */
  .v42-diff-card {{ background: #fff; border: 1px solid #93c5fd; border-left: 5px solid #1d4ed8; border-radius: 12px; padding: 14px 18px; margin-bottom: 16px; box-shadow: 0 2px 6px rgba(29,78,216,0.07); }}
  .v42-diff-sum {{ display: flex; justify-content: space-between; align-items: center; gap: 12px; cursor: pointer; list-style: none; font-size: 14px; color: #0f172a; }}
  .v42-diff-body {{ margin-top: 12px; padding-top: 10px; border-top: 1px solid #e2e8f0; }}
  .v42-radar-row {{ display: flex; flex-wrap: wrap; align-items: center; gap: 5px; margin: 6px 0 7px 0; }}
  .v42-radar-lbl {{ font-size: 11px; font-weight: 700; color: #334155; }}
  .aishock-chip {{ display: inline-block; font-size: 10.5px; padding: 1px 6px; border-radius: 5px; font-variant-numeric: tabular-nums; }}
  .aishock-chip.sp-hi {{ background: #dcfce7; color: #166534; }}
  .aishock-chip.sp-mid {{ background: #fef3c7; color: #92400e; }}
  .aishock-chip.sp-lo {{ background: #fee2e2; color: #991b1b; }}
  .v42-pill {{ display: inline-block; font-size: 10.5px; font-weight: 700; padding: 1px 7px; border-radius: 999px; }}
  .v42-pill.q-win {{ background: #d1fae5; color: #065f46; border: 1px solid #6ee7b7; }}
  .v42-pill.q-shield {{ background: #e0f2fe; color: #075985; border: 1px solid #7dd3fc; }}
  .v42-pill.q-neu {{ background: #f1f5f9; color: #475569; border: 1px solid #cbd5e1; }}
  .v42-pill.q-exp {{ background: #fef3c7; color: #92400e; border: 1px solid #fcd34d; }}
  .v42-pill.q-trap {{ background: #fee2e2; color: #991b1b; border: 1px solid #fca5a5; }}
  .v42-pill.coh-safe {{ background: #f0fdf4; color: #166534; border: 1px solid #bbf7d0; }}
  .v42-pill.coh-upper {{ background: #ede9fe; color: #5b21b6; border: 1px solid #c4b5fd; }}
  .v42-pill.coh-mid {{ background: #e0f2fe; color: #0369a1; border: 1px solid #bae6fd; }}
  .v42-pill.coh-warn {{ background: #ffedd5; color: #9a3412; border: 1px solid #fdba74; }}
  .v42-pill.v42-cap, .v42-mini-cap {{ background: #991b1b; color: #fff; font-size: 10.5px; font-weight: 700; padding: 1px 6px; border-radius: 5px; }}
  .v42-pill.v42-chg, .v42-mini-chg {{ display: inline-block; background: #ede9fe; color: #5b21b6; border: 1px solid #c4b5fd; font-size: 10.5px; font-weight: 700; padding: 1px 6px; border-radius: 5px; vertical-align: middle; }}

  @media (max-width: 980px) {{
    .ic-metrics-row, .ic-grid, .omit-grid {{ grid-template-columns: 1fr; }}
    .ic-alloc-box {{ text-align: left; width: 100%; }}
  }}
</style>
</head>
<body>
<header>
  <h1>IQS v4.2.0 买方投委会持仓 &amp; 备选决策书（含双向 AI 冲击、5 类人群传导 &amp; Wave B 实盘复核）</h1>
  <p>升级至 IQS v4.2.0 / router v2.19.0（85模块 / 357题 / 33透镜）：全量 {total_all} 家标的接入双向 6 题雷达（AISHOCK_01..06）、五类人群传导（AISOC_05）、网安 NHI / AI 科学仿真 / 版权与智能体商业 3 套新透镜硬门禁及 Wave B 实盘财报纠偏，覆盖 {total_holdings} 只实盘持仓 + {total_bench} 只备选/观察股（共 {total_holdings + total_bench} 张一页纸决策卡）。注：全新「轨道 5：全球 AI 跨行业生态 ¥100 万组合」详见独立全景报告 v420_ai_frontier_scope_b_report.html。</p>
</header>
<div class="container">
  {v420_banner_html}
  <div class="tabs">{''.join(tabs_html)}</div>
  {''.join(panels_html)}
</div>
<script>
const benchGroupState = {{}};

function showTab(tid, btn) {{
  document.querySelectorAll('.tab-panel').forEach(p => p.classList.remove('active'));
  document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
  document.getElementById('panel-' + tid).classList.add('active');
  btn.classList.add('active');
  window.scrollTo({{ top: 0, behavior: 'smooth' }});
}}
function showSubtab(tid, subName, btn) {{
  const panel = document.getElementById('panel-' + tid);
  panel.querySelectorAll('.subtab-panel').forEach(p => p.classList.remove('active'));
  panel.querySelectorAll('.subtab-btn').forEach(b => b.classList.remove('active'));
  document.getElementById('sub-' + tid + '-' + subName).classList.add('active');
  btn.classList.add('active');
}}
function switchSubtabByName(tid, subName) {{
  const btn = document.querySelector('#subtabs-' + tid + ' .subtab-btn[data-sub="' + subName + '"]');
  if (btn) showSubtab(tid, subName, btn);
  const topEl = document.getElementById('subtabs-' + tid);
  if (topEl) topEl.scrollIntoView({{ behavior: 'smooth', block: 'start' }});
}}
function jumpAcrossSubtab(tid, subName, cardId) {{
  const btn = document.querySelector('#subtabs-' + tid + ' .subtab-btn[data-sub="' + subName + '"]');
  if (btn) showSubtab(tid, subName, btn);
  if (subName === 'bench') {{
    const allBtn = document.querySelector('#bf-pills-' + tid + ' .bf-pill[data-group="all"]');
    if (allBtn) setBenchGroup(tid, 'all', allBtn);
    const s = document.getElementById('bench-search-' + tid);
    if (s) {{ s.value = ''; filterBench(tid); }}
  }}
  setTimeout(() => jumpToCard(cardId), 40);
}}
function jumpToCard(cardId) {{
  const el = document.getElementById(cardId);
  if (!el) return;
  el.scrollIntoView({{ behavior: 'smooth', block: 'start' }});
  el.classList.remove('flash');
  void el.offsetWidth;
  el.classList.add('flash');
  setTimeout(() => el.classList.remove('flash'), 1400);
}}
function setBenchGroup(tid, group, btn) {{
  benchGroupState[tid] = group;
  document.querySelectorAll('#bf-pills-' + tid + ' .bf-pill').forEach(b => b.classList.remove('active'));
  btn.classList.add('active');
  filterBench(tid);
}}
function filterBench(tid) {{
  const group = benchGroupState[tid] || 'all';
  const q = (document.getElementById('bench-search-' + tid).value || '').trim().toLowerCase();
  document.querySelectorAll('#bench-table-' + tid + ' tbody tr.bench-row').forEach(r => {{
    const okG = group === 'all' || r.getAttribute('data-bench-group') === group;
    const okQ = !q || r.getAttribute('data-text').includes(q);
    r.style.display = (okG && okQ) ? '' : 'none';
  }});
  document.querySelectorAll('#bench-cards-' + tid + ' article[data-bench-card="1"]').forEach(c => {{
    const okG = group === 'all' || c.getAttribute('data-bench-group') === group;
    const okQ = !q || c.getAttribute('data-text').includes(q);
    c.style.display = (okG && okQ) ? '' : 'none';
  }});
}}
function filterTable(tid) {{
  const q = document.getElementById('search-' + tid).value.trim().toLowerCase();
  const dec = document.getElementById('dec-' + tid).value;
  const rows = document.querySelectorAll('#table-' + tid + ' tbody tr.cand-row');
  rows.forEach(r => {{
    const matchText = !q || r.getAttribute('data-text').includes(q);
    const matchDec = dec === 'all' || r.getAttribute('data-decision') === dec;
    r.style.display = (matchText && matchDec) ? '' : 'none';
  }});
}}
</script>
</body>
</html>
"""


def main() -> None:
    tracks = [
        evaluate_track(
            track_id="shareholder_yield",
            title="轨道 1：A+港股高股东回报（v3.11 → v3.12 深度收紧）",
            prior_label="v3.11 全体A+港股高股东回报榜",
            prior_core_count=31,
            config=SHYIELD_CONFIG,
            candidates=SHYIELD_CANDIDATES,
            stress_shocks=SHYIELD_STRESS_SHOCKS,
        ),
        evaluate_track(
            track_id="aidd",
            title="轨道 2：全球 AIDD 产业链卡脖子瓶颈（v3.10 无上限 → v3.12 地缘尾险限仓）",
            prior_label="v3.10 全球无上限 AIDD 榜",
            prior_core_count=16,
            config=AIDD_CONFIG,
            candidates=AIDD_CANDIDATES,
            stress_shocks=AIDD_STRESS_SHOCKS,
        ),
        evaluate_track(
            track_id="ai_knowledge",
            title="轨道 3：全球 AI 铁轨与抗颠覆知识收费站（v3.10 → v3.12 估值泡沫剥离）",
            prior_label="v3.10 AI软件与知识服务榜",
            prior_core_count=18,
            config=AI_KNOW_CONFIG,
            candidates=AI_KNOW_CANDIDATES,
            stress_shocks=AI_KNOW_STRESS_SHOCKS,
        ),
        evaluate_track(
            track_id="flagship_ah",
            title="轨道 4：A+H 七大核心池全市场旗舰（v3.6白马 + v3.7反转 → v3.12 精选组合）",
            prior_label="v3.6/v3.7 A+H 七大指数全市场榜",
            prior_core_count=40,
            config=FLAGSHIP_CONFIG,
            candidates=FLAGSHIP_CANDIDATES,
            stress_shocks=FLAGSHIP_STRESS_SHOCKS,
        ),
    ]

    # Write JSON
    json_payload = {
        "schema_version": "iqs_buy_side_v4.2.0",
        "iqs_bank_version": "4.2.0",
        "router_version": "2.19.0",
        "fact_bank_package_id": V420_FACT_BANK_PKG,
        "capital_rmb": CAPITAL_RMB,
        "total_candidates_evaluated": sum(t["counts"]["total"] for t in tracks),
        "tracks": [
            {
                "track_id": t["track_id"],
                "title": t["title"],
                "prior_label": t["prior_label"],
                "prior_core_count": t["prior_core_count"],
                "counts": t["counts"],
                "portfolio": t["portfolio"].to_dict(),
                "v420_changes": t["v420_changes"],
                "v420_signals": t["v420_signals"],
                "evaluated": [e.to_dict() for e in t["evaluated"]],
            }
            for t in tracks
        ],
    }
    json_path = REPORT_DIR / "v312_buy_side_results.json"
    md_path = REPORT_DIR / "v312_buy_side_inversion_portfolios.md"
    html_path = REPORT_DIR / "v312_buy_side_inversion_portfolios.html"

    json_path.write_text(json.dumps(json_payload, ensure_ascii=False, indent=2), encoding="utf-8")
    md_path.write_text(build_markdown_report(tracks), encoding="utf-8")
    html_path.write_text(build_html_report(tracks), encoding="utf-8")

    # Print full console audit summary
    print("=" * 92)
    print(f"IQS v3.12.0 BUY-SIDE RESCREEN COMPLETE | Total Evaluated: {json_payload['total_candidates_evaluated']}")
    print("=" * 92)
    for t in tracks:
        p: ModelPortfolio = t["portfolio"]
        c = t["counts"]
        print(f"\n>>> {t['title']}")
        print(
            f"    Funnel: total={c['total']} | core_buy={c['core_buy']} | tail_capped={c['tail_capped_buy']} "
            f"| watch={c['watch_wait_price']} | reject={c['reject']}"
        )
        print(
            f"    Portfolio (¥1,000,000): {p.position_count} stocks | Invested={fmt_rmb(p.invested_rmb)} ({p.invested_pct:.1f}%) "
            f"| Cash={fmt_rmb(p.cash_reserve_rmb)} ({p.cash_pct:.1f}%) | N_eff={p.effective_n:.2f}"
        )
        print(
            f"    Stats: E[R]_ann={p.portfolio_er_ann_pct:.2f}% | Y_eff={p.portfolio_effective_yield_pct:.2f}% "
            f"| ED=-{p.portfolio_expected_downside_pct:.1f}% | sigma_down={p.portfolio_downside_vol_proxy_pct:.1f}% "
            f"| Payoff={p.portfolio_payoff_ratio:.2f}x"
        )
        for idx, pos in enumerate(p.positions, 1):
            print(
                f"      {idx}. {pos.name:<10s} ({pos.ticker:<10s}) | {pos.weight_pct:5.1f}% ({fmt_rmb(pos.amount_rmb):>9s}) "
                f"| E[R]={pos.expected_return_ann_pct:5.1f}% | Y_eff={pos.effective_yield_pct:4.2f}% "
                f"| ED=-{pos.expected_downside_pct:4.1f}% | σ={pos.downside_vol_pct:4.1f}% | Payoff={pos.payoff_ratio:4.2f}x "
                f"| Sortino={pos.sortino_ratio:4.2f} | {pos.ic_decision:<15s} | {pos.binding_constraint}"
            )
        # Also print spotlight watch/reject items
        notable_out = [e for e in t["evaluated"] if e.uid not in {x.uid for x in p.positions}]
        print("    [Non-portfolio / Watch / Reject top items]:")
        for e in notable_out[:12]:
            print(
                f"      - [{e.ic_decision:<16s}] {e.name:<12s} ({e.ticker:<10s}) | E[R]={e.expected_return_ann_pct:5.1f}% "
                f"| Y_eff={e.effective_yield_pct:4.2f}% | ED=-{e.expected_downside_pct:4.1f}% | σ={e.downside_vol_pct:4.1f}% "
                f"| Payoff={e.payoff_ratio:4.2f}x | {'; '.join(e.ic_reasons)}"
            )


if __name__ == "__main__":
    main()
