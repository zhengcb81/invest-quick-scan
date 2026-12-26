"""Unit tests for invest-quick-scan v3.12.0 Buy-Side Inversion, Catalyst & Portfolio Sizing Engine:
- Stage-2 manual lens buy_side_inversion_catalyst_deep (BSIC_01..05) with zero Stage-1 overhead
- Munger-style probability x severity downside inversion (quadratic semi-deviation penalty)
- Moutai paradox test: low-yield/low-catalyst quality white horse rejected from High-Yield Core
  while durable 6%+ after-tax cash cows qualify
- Geopolitical / legal fat-tail test (e.g. NVDA/WuXi): severe tail risk triggers automatic
  single-stock weight cap haircut
- Deterministic Quarter-Kelly + cluster-capped ¥1,000,000 portfolio construction & cash preservation
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

from iqs_scan.foundation.buy_side_scenarios import (  # noqa: E402
    CandidateScenarioInput,
    DownsideScenario,
    SleeveConfig,
    UpsideCatalyst,
    construct_model_portfolio,
    evaluate_candidate,
)
from iqs_scan.workbench import worker_catalog as wc  # noqa: E402


def test_v312_buy_side_inversion_lens_registered_with_zero_stage1_overhead():
    catalog = wc.load_active_question_bank_catalog(ROOT)
    assert catalog is not None
    assert len(catalog["modules"]) >= 80
    mod = catalog["modules"]["buy_side_inversion_catalyst_deep"]
    assert mod["version"] == "2.0.0"
    assert [q["id"] for q in mod["questions"]] == [
        "BSIC_01_V4",
        "BSIC_02_V4",
        "BSIC_03_V4",
        "BSIC_04_V4",
        "BSIC_05_V4",
    ]
    # Zero Stage-1 automatic overhead on ordinary company profiles.
    profile = {
        "entity_id": "E_STAGE1_ORDINARY",
        "verified_facts": [
            {"module_id": "operating", "confidence": "high", "evidence_type": "operating_economics"},
            {"module_id": "mature", "confidence": "high", "evidence_type": "lifecycle_mature"},
            {
                "module_id": "consumer",
                "confidence": "high",
                "evidence_type": "business_activity",
                "materiality": {"revenue_share": 0.9},
            },
        ],
    }
    spec = wc._resolve_entity_profile_spec("E_STAGE1_ORDINARY", "p", profile, catalog)
    obs = {
        "IQS_14": {"answer_status": "scored", "reported_score": 9.0, "answered_at": "2026-12-26T00:00:00Z"},
        "IQS_22": {"answer_status": "scored", "reported_score": 8.0, "answered_at": "2026-12-26T00:00:00Z"},
    }
    triggered = wc.resolve_triggered_lenses(spec, obs, catalog)
    assert "buy_side_inversion_catalyst_deep" not in triggered


def test_moutai_paradox_low_yield_rejected_and_high_yield_cash_cow_admitted():
    yield_cfg = SleeveConfig(
        name="shareholder_yield",
        min_er_ann_pct=10.0,
        min_payoff_ratio=1.7,
        min_sortino=0.85,
        min_effective_yield_pct=4.8,
        max_expected_div_cut_pct=18.0,
    )
    moutai_like = CandidateScenarioInput(
        uid="CN_600519",
        name="低息高质白酒样本",
        ticker="600519.SH",
        market="A",
        sleeve="shareholder_yield",
        cluster="china_consumer",
        current_pe=23.3,
        after_tax_yield_pct=3.7,
        base_eps_cagr_pct=3.0,
        base_multiple_drift_pct=-3.0,
        iqs_quality=9.18,
        stage1_tier="core",
        downside_scenarios=(
            DownsideScenario("批价下探与消费疲软", "macro_cycle_demand", 0.30, 25.0, 10.0),
            DownsideScenario("消费税/政策预期扰动", "geopolitical_regulatory", 0.15, 18.0, 5.0),
        ),
        upside_catalysts=(
            UpsideCatalyst("宏观刺激消费回暖", "policy_rerating", 0.25, 18.0, 5.0),
        ),
    )
    cash_cow = CandidateScenarioInput(
        uid="AH_000333",
        name="高息现金牛龙头样本",
        ticker="000333.SZ",
        market="A",
        sleeve="shareholder_yield",
        cluster="china_global_mfg",
        current_pe=14.3,
        after_tax_yield_pct=6.5,
        base_eps_cagr_pct=8.0,
        base_multiple_drift_pct=4.0,
        iqs_quality=8.57,
        stage1_tier="core",
        downside_scenarios=(
            DownsideScenario("海外关税与汇率冲击", "geopolitical_regulatory", 0.20, 20.0, 10.0),
            DownsideScenario("内需家电放缓", "macro_cycle_demand", 0.25, 15.0, 8.0),
        ),
        upside_catalysts=(
            UpsideCatalyst("海外OBM与ToB放量", "margin_share_gain", 0.45, 20.0, 10.0),
            UpsideCatalyst("注销回购加码", "capital_return_stepup", 0.40, 10.0, 12.0),
        ),
    )
    ev_moutai = evaluate_candidate(moutai_like, yield_cfg)
    ev_cow = evaluate_candidate(cash_cow, yield_cfg)

    assert ev_moutai.ic_decision == "reject"
    assert ev_moutai.effective_yield_pct < 4.8
    assert ev_cow.ic_decision == "core_buy"
    assert ev_cow.effective_yield_pct > 6.0
    assert ev_cow.sortino_ratio > ev_moutai.sortino_ratio


def test_fat_tail_political_risk_triggers_cap_and_cluster_limits_enforced():
    cfg = SleeveConfig(
        name="aidd_theme",
        min_er_ann_pct=12.0,
        min_payoff_ratio=1.7,
        min_sortino=0.80,
        max_single_weight=0.16,
        tail_risk_single_cap=0.08,
        max_cluster_weight=0.28,
        min_position_weight=0.05,
        max_positions=8,
    )
    fat_tail = CandidateScenarioInput(
        uid="US_NVDA",
        name="高尾险算力龙头",
        ticker="NVDA",
        market="US",
        sleeve="aidd",
        cluster="ai_silicon_geopolitics",
        current_pe=9.5,
        after_tax_yield_pct=1.0,
        base_eps_cagr_pct=16.0,
        base_multiple_drift_pct=15.0,
        iqs_quality=8.5,
        stage1_tier="core",
        downside_scenarios=(
            DownsideScenario("政治出口管制/反垄断合规调查", "geopolitical_regulatory", 0.25, 45.0, 0.0),
            DownsideScenario("核心人才/IP分流与ASIC绕开", "legal_governance_ip", 0.20, 30.0, 0.0),
        ),
        upside_catalysts=(
            UpsideCatalyst("推理模型与生物AI算力爆发", "ai_tech_acceleration", 0.45, 45.0),
            UpsideCatalyst("调查落地估值修复", "policy_rerating", 0.35, 35.0),
        ),
    )
    steady_1 = CandidateScenarioInput(
        uid="DE_EUZ",
        name="核药同位素卡位A",
        ticker="EUZ.DE",
        market="EU",
        sleeve="aidd",
        cluster="radiopharma",
        current_pe=19.8,
        after_tax_yield_pct=1.2,
        base_eps_cagr_pct=15.0,
        base_multiple_drift_pct=5.0,
        iqs_quality=8.4,
        stage1_tier="steady",
        downside_scenarios=(
            DownsideScenario("扩产延期与爬坡慢于预期", "competition_disruption", 0.20, 20.0, 0.0),
        ),
        upside_catalysts=(
            UpsideCatalyst("Ac-225核药临床爆发", "science_product_inflection", 0.45, 35.0),
        ),
    )
    steady_2 = CandidateScenarioInput(
        uid="US_RPRX",
        name="跨模态特许权收费站",
        ticker="RPRX",
        market="US",
        sleeve="aidd",
        cluster="royalty_infra",
        current_pe=11.4,
        after_tax_yield_pct=3.5,
        base_eps_cagr_pct=10.0,
        base_multiple_drift_pct=10.0,
        iqs_quality=8.3,
        stage1_tier="steady",
        downside_scenarios=(
            DownsideScenario("药价谈判与管线不及预期", "geopolitical_regulatory", 0.20, 18.0, 5.0),
        ),
        upside_catalysts=(
            UpsideCatalyst("AI新药加速上市放量收税", "science_product_inflection", 0.45, 25.0),
        ),
    )

    evs = [evaluate_candidate(x, cfg) for x in (fat_tail, steady_1, steady_2)]
    assert evs[0].kill_switch_risk is True
    assert evs[0].ic_decision == "tail_capped_buy"

    port = construct_model_portfolio(
        evs,
        cfg,
        capital_rmb=1_000_000,
        stress_shocks=(("中美科技制裁", "出口管制升级", {"ai_silicon_geopolitics": 45.0, "radiopharma": 10.0}),),
    )
    assert port.invested_rmb + port.cash_reserve_rmb == 1_000_000
    nvda_pos = next(p for p in port.positions if p.uid == "US_NVDA")
    assert nvda_pos.weight_pct <= 8.0
    assert port.cash_reserve_rmb > 0  # Only 3 stocks -> respects single caps and keeps remaining in cash
    assert len(port.stress_tests) == 1
    assert port.stress_tests[0].portfolio_drawdown_pct > 0.0


def test_zero_edge_bubble_pool_holds_100_percent_cash():
    cfg = SleeveConfig(name="bubble_check", min_er_ann_pct=12.0, min_payoff_ratio=1.8, min_sortino=0.9)
    bubble = CandidateScenarioInput(
        uid="US_BUBBLE",
        name="高估值泡沫软件",
        ticker="BUB",
        market="US",
        sleeve="ai_software",
        cluster="expensive_ai_saas",
        current_pe=120.0,
        after_tax_yield_pct=0.0,
        base_eps_cagr_pct=25.0,
        base_multiple_drift_pct=-35.0,
        iqs_quality=8.5,
        stage1_tier="wait_valuation",
        downside_scenarios=(
            DownsideScenario("估值杀至合理倍数", "valuation_capex_trap", 0.45, 55.0, 0.0),
        ),
        upside_catalysts=(
            UpsideCatalyst("AI超预期续涨", "ai_tech_acceleration", 0.25, 30.0),
        ),
    )
    ev = evaluate_candidate(bubble, cfg)
    assert ev.ic_decision == "reject"
    port = construct_model_portfolio([ev], cfg, capital_rmb=1_000_000)
    assert port.position_count == 0
    assert port.cash_reserve_rmb == 1_000_000
    assert port.cash_pct == 100.0
