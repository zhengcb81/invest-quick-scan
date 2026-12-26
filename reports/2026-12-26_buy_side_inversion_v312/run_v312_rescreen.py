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
from iqs_scan.foundation.buy_side_scenarios import (  # noqa: E402
    CandidateScenarioInput,
    EvaluatedCandidate,
    ModelPortfolio,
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
    evaluated = [evaluate_candidate(c, config) for c in candidates]
    portfolio = construct_model_portfolio(
        evaluated,
        config,
        capital_rmb=CAPITAL_RMB,
        stress_shocks=stress_shocks,
    )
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

    # Full evaluated candidates table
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

    # Selected holdings full scenario audit
    lines.append("#### 入选组合标的的逐条芒格反向情景与催化拆解")
    lines.append("")
    for p in port.positions:
        e = ev_by_uid[p.uid]
        lines.append(
            f"- **{e.name} (`{e.ticker}`)** — 权重 **{p.weight_pct:.1f}% ({fmt_rmb(p.amount_rmb)})** | "
            f"年化 $E[R]={e.expected_return_ann_pct:.1f}\\%$ | $Y_{{\\text{{eff}}}}={e.effective_yield_pct:.2f}\\%$ | "
            f"$\\text{{ED}}=-{e.expected_downside_pct:.1f}\\%$ | $\\sigma_{{\\text{{down}}}}={e.downside_vol_pct:.1f}\\%$ | "
            f"备注：{esc_md_dollar(e.notes)}"
        )
        downs = "；".join(
            f"{esc_md_dollar(s.name)}（概率 {s.probability*100:.0f}%，股价 -{s.price_impact_pct:.0f}%"
            + (f"，股息/回购 -{s.dividend_cut_pct:.0f}%" if s.dividend_cut_pct > 0 else "")
            + "）"
            for s in e.downside_scenarios
        )
        ups = "；".join(
            f"{esc_md_dollar(u.name)}（概率 {u.probability*100:.0f}%，股价 +{u.price_impact_pct:.0f}%"
            + (f"，股息/回购 +{u.dividend_boost_pct:.0f}%" if u.dividend_boost_pct > 0 else "")
            + "）"
            for u in e.upside_catalysts
        )
        lines.append(f"  - **反向情景（杀估值/杀盈利/杀股息）**：{downs}")
        lines.append(f"  - **正向催化（重估/超预期/提回报）**：{ups}")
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
        "# IQS v3.12.0 买方二阶段深度复筛与 ¥100万量化模型组合报告",
        "",
        "> **生成日期**：2026-12-26 | **题库版本**：`IQS v3.12.0 / router v2.15.0`（76模块 / 324题，新增 Stage-2 人工激活透镜 `buy_side_inversion_catalyst_deep` `BSIC_01..05`，一阶段快筛零增量）| **量化引擎**：`scripts/iqs_scan/foundation/buy_side_scenarios.py`",
        "",
        "## 一、买方深度复盘：为什么一阶段名单偏大，以及 v3.12.0 的五项结构性升级",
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
    ]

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
        in_port = {p.uid for p in port.positions}
        active_cls = " active" if idx == 0 else ""

        tabs_html.append(
            f'<button class="tab-btn{active_cls}" onclick="showTab(\'{tid}\', this)">'
            f'{_esc(cfg.name)} <span class="tab-pill">{port.position_count}只 · E[R] {port.portfolio_er_ann_pct:.1f}%</span>'
            f"</button>"
        )

        # Allocation bar segments
        bar_segs: list[str] = []
        legend_items: list[str] = []
        for p_idx, pos in enumerate(port.positions):
            color = palette[p_idx % len(palette)]
            bar_segs.append(
                f'<div class="alloc-seg" style="width:{pos.weight_pct}%;background:{color}" '
                f'title="{_esc(pos.name)} {pos.weight_pct:.1f}% ({fmt_rmb(pos.amount_rmb)})">'
                f"{pos.weight_pct:.0f}%</div>"
            )
            legend_items.append(
                f'<span class="legend-item"><i style="background:{color}"></i>'
                f"{_esc(pos.name)} {pos.weight_pct:.1f}%</span>"
            )
        if port.cash_pct > 0:
            bar_segs.append(
                f'<div class="alloc-seg cash" style="width:{port.cash_pct}%" '
                f'title="现金储备 {port.cash_pct:.1f}% ({fmt_rmb(port.cash_reserve_rmb)})">'
                f"现金 {port.cash_pct:.0f}%</div>"
            )
            legend_items.append(
                f'<span class="legend-item"><i style="background:#94a3b8"></i>现金储备 {port.cash_pct:.1f}%</span>'
            )

        # Portfolio rows
        port_rows: list[str] = []
        for rank, pos in enumerate(port.positions, 1):
            dec_cn, dec_css = DECISION_LABELS[pos.ic_decision]
            port_rows.append(
                f"<tr>"
                f"<td>{rank}</td>"
                f"<td><strong>{_esc(pos.name)}</strong><div class='sub'>{_esc(pos.ticker)} · {_esc(pos.market)}</div></td>"
                f"<td><span class='cluster-tag'>{_esc(clabel(pos.cluster))}</span></td>"
                f"<td class='num'><strong>{pos.weight_pct:.1f}%</strong></td>"
                f"<td class='num'><strong>{fmt_rmb(pos.amount_rmb)}</strong></td>"
                f"<td><span class='badge {dec_css}'>{dec_cn}</span></td>"
                f"<td class='num pos'>{pos.expected_return_ann_pct:.1f}%</td>"
                f"<td class='num'>{pos.effective_yield_pct:.2f}%</td>"
                f"<td class='num neg'>-{pos.expected_downside_pct:.1f}%</td>"
                f"<td class='num'>{pos.downside_vol_pct:.1f}%</td>"
                f"<td class='num'>{pos.payoff_ratio:.2f}x</td>"
                f"<td class='num'>{pos.sortino_ratio:.2f}</td>"
                f"<td class='num'>{pos.kelly_raw_pct:.1f}%</td>"
                f"<td>{_esc(pos.binding_constraint)}</td>"
                f"</tr>"
            )
        if port.cash_reserve_rmb > 0:
            port_rows.append(
                f"<tr class='cash-row'>"
                f"<td>-</td><td><strong>现金储备（货币/短债）</strong><div class='sub'>CASH</div></td>"
                f"<td><span class='cluster-tag'>现金储备</span></td>"
                f"<td class='num'><strong>{port.cash_pct:.1f}%</strong></td>"
                f"<td class='num'><strong>{fmt_rmb(port.cash_reserve_rmb)}</strong></td>"
                f"<td><span class='badge cash'>风险缓冲</span></td>"
                f"<td class='num'>{cfg.risk_free_ann_pct:.1f}%</td>"
                f"<td class='num'>{cfg.risk_free_ann_pct:.2f}%</td>"
                f"<td class='num'>0.0%</td><td class='num'>0.0%</td>"
                f"<td class='num'>-</td><td class='num'>-</td><td class='num'>-</td>"
                f"<td>1/4凯利与单票/同簇约束自然留存</td></tr>"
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

        # Candidate evaluation rows with expandable scenario detail
        cand_rows: list[str] = []
        for e in ev_list:
            dec_cn, dec_css = DECISION_LABELS[e.ic_decision]
            star = "★ " if e.uid in in_port else ""
            down_items = "".join(
                f"<li><strong>{_esc(s.name)}</strong> [{_esc(s.category)}]：概率 <b>{s.probability*100:.0f}%</b>，"
                f"股价冲击 <span class='neg'>-{s.price_impact_pct:.0f}%</span>"
                + (f"，股息/回购削减 <span class='neg'>-{s.dividend_cut_pct:.0f}%</span>" if s.dividend_cut_pct > 0 else "")
                + (f"（前瞻指标：{_esc(s.trigger_sign)}）" if s.trigger_sign else "")
                + "</li>"
                for s in e.downside_scenarios
            )
            up_items = "".join(
                f"<li><strong>{_esc(u.name)}</strong> [{_esc(u.category)}]：概率 <b>{u.probability*100:.0f}%</b>，"
                f"股价弹性 <span class='pos'>+{u.price_impact_pct:.0f}%</span>"
                + (f"，回报提升 <span class='pos'>+{u.dividend_boost_pct:.0f}%</span>" if u.dividend_boost_pct > 0 else "")
                + f"（窗口 {u.horizon_months} 个月）</li>"
                for u in e.upside_catalysts
            )
            cand_rows.append(
                f"<tr class='cand-row' data-decision='{e.ic_decision}' data-text='{_esc((e.name + ' ' + e.ticker + ' ' + clabel(e.cluster)).lower())}'>"
                f"<td><span class='badge {dec_css}'>{star}{dec_cn}</span></td>"
                f"<td><strong>{_esc(e.name)}</strong><div class='sub'>{_esc(e.ticker)} · {_esc(clabel(e.cluster))}</div></td>"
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

        panels_html.append(
            f"""
            <section id="panel-{tid}" class="tab-panel{active_cls}">
              <div class="kpi-grid">
                <div class="kpi"><div class="kpi-label">漏斗收紧（原核心 → 实盘）</div><div class="kpi-val">{t['prior_core_count']} → {port.position_count} 只</div><div class="kpi-sub">复筛 {counts['total']} 家 · 通过 {counts['core_buy']+counts['tail_capped_buy']} 家 · 淘汰 {counts['reject']} 家</div></div>
                <div class="kpi"><div class="kpi-label">股票配置 / 现金储备</div><div class="kpi-val">{port.invested_pct:.1f}% / {port.cash_pct:.1f}%</div><div class="kpi-sub">{fmt_rmb(port.invested_rmb)} + {fmt_rmb(port.cash_reserve_rmb)} 现金</div></div>
                <div class="kpi"><div class="kpi-label">组合年化期望回报 E[R]</div><div class="kpi-val pos">{port.portfolio_er_ann_pct:.2f}%</div><div class="kpi-sub">风险调整有效回报 Y_eff = {port.portfolio_effective_yield_pct:.2f}%</div></div>
                <div class="kpi"><div class="kpi-label">组合赔率 / 下行波动 σ</div><div class="kpi-val">{port.portfolio_payoff_ratio:.2f}x / {port.portfolio_downside_vol_proxy_pct:.1f}%</div><div class="kpi-sub">有效分散度 N_eff = {port.effective_n:.2f} · Top3 = {port.top3_weight_pct:.1f}%</div></div>
              </div>

              <div class="card">
                <h3>{_esc(cfg.name)} — 权重分配条与风险簇约束</h3>
                <div class="alloc-bar">{''.join(bar_segs)}</div>
                <div class="legend">{''.join(legend_items)}</div>
                <div class="cluster-pills">{cluster_pills}</div>
                <div class="table-wrap">
                  <table>
                    <thead>
                      <tr>
                        <th>#</th><th>公司</th><th>风险簇</th><th class="num">权重</th><th class="num">金额(¥)</th>
                        <th>结论</th><th class="num">年化E[R]</th><th class="num">Y_eff</th>
                        <th class="num">期望下行</th><th class="num">下行σ</th><th class="num">赔率</th>
                        <th class="num">Sortino</th><th class="num">1/4凯利</th><th>量化约束原因</th>
                      </tr>
                    </thead>
                    <tbody>{''.join(port_rows)}</tbody>
                  </table>
                </div>
              </div>

              <div class="card">
                <h3>相关性尾部压力测试（¥100万组合最坏情景回撤）</h3>
                <div class="table-wrap">
                  <table>
                    <thead><tr><th>压力情景</th><th>冲击传导机制</th><th class="num">组合回撤</th><th class="num">预计损益</th><th>最大受损簇</th></tr></thead>
                    <tbody>{stress_rows}</tbody>
                  </table>
                </div>
              </div>

              <div class="card">
                <div class="card-head">
                  <h3>全量二阶段审查明细（共 {counts['total']} 家 · 点击右侧箭头展开逐条反向情景与正向催化）</h3>
                  <div class="filters">
                    <input type="text" placeholder="搜索公司/代码/风险簇..." oninput="filterTable('{tid}')" id="search-{tid}" />
                    <select onchange="filterTable('{tid}')" id="dec-{tid}">
                      <option value="all">全部状态 ({counts['total']})</option>
                      <option value="core_buy">核心买入 ({counts['core_buy']})</option>
                      <option value="tail_capped_buy">尾险限仓买入 ({counts['tail_capped_buy']})</option>
                      <option value="watch_wait_price">观察待价 ({counts['watch_wait_price']})</option>
                      <option value="reject">淘汰/证伪 ({counts['reject']})</option>
                    </select>
                  </div>
                </div>
                <div class="table-wrap">
                  <table id="table-{tid}">
                    <thead>
                      <tr>
                        <th>裁决</th><th>公司</th><th class="num">PE</th><th class="num">税后回报</th><th class="num">Y_eff</th>
                        <th class="num">2Y基准</th><th class="num">期望下行</th><th class="num">下行σ</th><th class="num">期望催化</th>
                        <th class="num">年化E[R]</th><th class="num">赔率</th><th class="num">Sortino</th><th>最大左尾 &amp; 最大催化（点击展开）</th>
                      </tr>
                    </thead>
                    <tbody>{''.join(cand_rows)}</tbody>
                  </table>
                </div>
              </div>
            </section>
            """
        )

    return f"""<!DOCTYPE html>
<html lang="zh-CN">
<head>
<meta charset="utf-8" />
<meta name="viewport" content="width=device-width, initial-scale=1" />
<title>IQS v3.12.0 买方反向情景、催化量化与 ¥100万模型组合看板</title>
<style>
  :root {{
    --bg: #f8fafc; --card: #ffffff; --text: #0f172a; --muted: #475569;
    --border: #e2e8f0; --accent: #1d4ed8; --pos: #047857; --neg: #b91c1c;
  }}
  * {{ box-sizing: border-box; }}
  body {{ margin: 0; font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", "PingFang SC", "Microsoft YaHei", sans-serif; background: var(--bg); color: var(--text); line-height: 1.5; }}
  header {{ background: linear-gradient(135deg, #0f172a 0%, #1e3a8a 100%); color: #fff; padding: 26px 28px; }}
  header h1 {{ margin: 0 0 8px 0; font-size: 22px; }}
  header p {{ margin: 0; color: #cbd5e1; font-size: 13px; max-width: 1120px; }}
  .container {{ max-width: 1480px; margin: 0 auto; padding: 20px; }}
  .tabs {{ display: flex; flex-wrap: wrap; gap: 10px; margin-bottom: 18px; }}
  .tab-btn {{ border: 1px solid var(--border); background: #fff; color: var(--text); padding: 10px 14px; border-radius: 10px; cursor: pointer; font-weight: 600; font-size: 13px; transition: all .15s; }}
  .tab-btn:hover {{ border-color: var(--accent); }}
  .tab-btn.active {{ background: #1e3a8a; color: #fff; border-color: #1e3a8a; }}
  .tab-pill {{ font-weight: 500; font-size: 11px; background: rgba(148,163,184,0.2); padding: 2px 7px; border-radius: 99px; margin-left: 6px; }}
  .tab-btn.active .tab-pill {{ background: rgba(255,255,255,0.22); color: #fff; }}
  .tab-panel {{ display: none; }}
  .tab-panel.active {{ display: block; }}
  .kpi-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(240px, 1fr)); gap: 14px; margin-bottom: 16px; }}
  .kpi {{ background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 15px 18px; }}
  .kpi-label {{ font-size: 12px; color: var(--muted); }}
  .kpi-val {{ font-size: 22px; font-weight: 700; margin: 4px 0; }}
  .kpi-sub {{ font-size: 12px; color: var(--muted); }}
  .card {{ background: var(--card); border: 1px solid var(--border); border-radius: 12px; padding: 18px; margin-bottom: 18px; }}
  .card h3 {{ margin: 0 0 12px 0; font-size: 16px; }}
  .card-head {{ display: flex; flex-wrap: wrap; justify-content: space-between; align-items: center; gap: 10px; margin-bottom: 12px; }}
  .card-head h3 {{ margin: 0; }}
  .filters {{ display: flex; gap: 8px; flex-wrap: wrap; }}
  .filters input, .filters select {{ padding: 6px 10px; border: 1px solid var(--border); border-radius: 8px; font-size: 13px; }}
  .alloc-bar {{ display: flex; height: 28px; border-radius: 8px; overflow: hidden; margin-bottom: 10px; background: #e2e8f0; }}
  .alloc-seg {{ color: #fff; font-size: 11px; font-weight: 700; display: flex; align-items: center; justify-content: center; white-space: nowrap; overflow: hidden; }}
  .alloc-seg.cash {{ background: #94a3b8; }}
  .legend {{ display: flex; flex-wrap: wrap; gap: 12px; font-size: 12px; color: var(--muted); margin-bottom: 10px; }}
  .legend-item i {{ display: inline-block; width: 10px; height: 10px; border-radius: 2px; margin-right: 5px; vertical-align: middle; }}
  .cluster-pills {{ display: flex; flex-wrap: wrap; gap: 8px; margin-bottom: 14px; }}
  .cluster-pill {{ font-size: 12px; background: #f1f5f9; border: 1px solid #cbd5e1; border-radius: 999px; padding: 3px 10px; }}
  .table-wrap {{ overflow-x: auto; }}
  table {{ width: 100%; border-collapse: collapse; font-size: 12.5px; }}
  th, td {{ padding: 8px 9px; border-bottom: 1px solid var(--border); text-align: left; vertical-align: top; }}
  th {{ background: #f8fafc; color: #334155; font-weight: 600; white-space: nowrap; }}
  .num {{ text-align: right; white-space: nowrap; font-variant-numeric: tabular-nums; }}
  .sub {{ font-size: 11px; color: var(--muted); }}
  .pos {{ color: var(--pos); }}
  .neg {{ color: var(--neg); }}
  .cash-row {{ background: #f8fafc; }}
  .cluster-tag {{ display: inline-block; background: #eff6ff; color: #1e40af; padding: 2px 7px; border-radius: 6px; font-size: 11px; white-space: nowrap; }}
  .badge {{ display: inline-block; padding: 2px 8px; border-radius: 999px; font-size: 11px; font-weight: 600; white-space: nowrap; }}
  .badge.buy {{ background: #dcfce7; color: #166534; }}
  .badge.capped {{ background: #fef3c7; color: #92400e; }}
  .badge.watch {{ background: #e0f2fe; color: #075985; }}
  .badge.reject {{ background: #fee2e2; color: #991b1b; }}
  .badge.cash {{ background: #e2e8f0; color: #334155; }}
  details summary {{ cursor: pointer; color: #1e293b; font-size: 12px; }}
  .detail-box {{ margin-top: 8px; padding: 10px 12px; background: #f8fafc; border-radius: 8px; border: 1px solid var(--border); }}
  .reason-line {{ font-size: 12px; margin-bottom: 5px; }}
  .detail-grid {{ display: grid; grid-template-columns: repeat(auto-fit, minmax(280px, 1fr)); gap: 12px; margin-top: 8px; }}
  .detail-grid h5 {{ margin: 0 0 6px 0; font-size: 12px; color: #334155; }}
  .detail-grid ul {{ margin: 0; padding-left: 16px; font-size: 12px; }}
  .detail-grid li {{ margin-bottom: 4px; }}
</style>
</head>
<body>
<header>
  <h1>IQS v3.12.0 买方二阶段反向情景、催化量化与 ¥100万模型组合看板</h1>
  <p>基于芒格反向思维（概率 × 股价/股息冲击）、二次方左尾半标准差 σ_down、Kill-Switch 地缘/合规单票硬限仓（≤8%）、风险调整有效回报率 Y_eff 与 1/4 凯利+同簇相关性上限（≤28%）的确定性组合构建引擎。覆盖全部 4 大既有专题候选池（共 {sum(t['counts']['total'] for t in tracks)} 家）。</p>
</header>
<div class="container">
  <div class="tabs">{''.join(tabs_html)}</div>
  {''.join(panels_html)}
</div>
<script>
function showTab(tid, btn) {{
  document.querySelectorAll('.tab-panel').forEach(p => p.classList.remove('active'));
  document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
  document.getElementById('panel-' + tid).classList.add('active');
  btn.classList.add('active');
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
        "schema_version": "iqs_buy_side_v3.12.0",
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
