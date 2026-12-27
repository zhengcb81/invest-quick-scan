"""Comprehensive tests for IQS v4.1.0 / router v2.17.0 AI Societal Negative Externalities,
US vs China Sovereign Policy Intervention & Cross-Cluster Risk-Factor Capping.

Verifies:
1. Universal radar `common_extensions/ai_societal_shock_radar` (AISHOCK_01..04) runs
   automatically on ALL companies (including non-tech utilities/consumer/banks/pharma)
   with atomic <=90-char questions covering both 2-phase AI labor/deflation and
   US (QE/UBI inflation + AI tax) vs China (anti-layoff / SOE rigid labor / deflation).
2. Auto-triggered deep lens `lenses/ai_societal_deflation_deep` (AISOC_01..04):
   - ZERO overhead on immune companies (all radar scores > 5.0, e.g. water utility).
   - Automatically fires when ANY radar question <= 5.0 (white-collar collapse,
     middle-class deflation, phase-2 automation cliff, or China anti-layoff rigid labor).
3. Dual-track scoring gate: severe exposure (AISOC_01/02/03 <= 3.0) caps final
   `quality_score` at 5.0 while preserving pure historical `core_quality_score`.
4. Stage-2 buy-side engine cross-cluster `max_secondary_factor_caps` prevents two stocks
   in DIFFERENT industry clusters (e.g. recruitment + vocational edu) from stacking
   above the combined employment-factor limit, and supports factor-level AI stress shocks.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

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
from iqs_scan.workbench import dashboard_iqs_insights as ins  # noqa: E402
from iqs_scan.workbench import worker_catalog as wc  # noqa: E402


def _obs(scores: dict[str, float]) -> dict[str, dict[str, Any]]:
    return {
        qid: {"answer_status": "scored", "reported_score": float(val), "confidence": "high"}
        for qid, val in scores.items()
    }


def _profile(eid: str, ctype: str, industries: list[str]) -> dict[str, Any]:
    facts: list[dict[str, Any]] = [
        {"module_id": ctype, "confidence": "high", "evidence_type": f"{ctype}_economics"},
        {"module_id": "mature", "confidence": "high", "evidence_type": "lifecycle_mature"},
    ]
    for ind in industries:
        facts.append({
            "module_id": ind,
            "confidence": "high",
            "evidence_type": "business_activity",
            "materiality": {"revenue_share": 0.9},
        })
    return {"entity_id": eid, "verified_facts": facts}


def test_v410_ai_societal_radar_universal_and_atomic():
    cat = wc.load_active_question_bank_catalog(ROOT)
    assert cat is not None
    modules = cat["modules"]
    assert len(modules) >= 82

    radar = modules["ai_societal_shock_radar"]
    deep = modules["ai_societal_deflation_deep"]
    assert radar["kind"] == "common_extensions"
    assert radar["activation"]["mode"] == "automatic"
    assert [q["id"] for q in radar["questions"][:4]] == [
        "AISHOCK_01",
        "AISHOCK_02",
        "AISHOCK_03",
        "AISHOCK_04",
    ]
    assert deep["kind"] == "lenses"
    assert [q["id"] for q in deep["questions"][:4]] == [
        "AISOC_01",
        "AISOC_02",
        "AISOC_03",
        "AISOC_04",
    ]
    # All 8 questions obey v4.x atomic length discipline (<= 90 chars)
    for mod in (radar, deep):
        for q in mod["questions"]:
            assert len(q["question"]) <= 90, f"{q['id']} exceeds 90 chars: {len(q['question'])}"

    # Verify US QE/UBI vs China anti-layoff/SOE divergence is explicitly embedded
    joined = " ".join(q["question"] for q in (*radar["questions"], *deep["questions"]))
    assert "QE" in joined and "UBI" in joined
    assert "限裁员" in joined and "国企" in joined

    # Radar auto-attaches to ordinary non-tech companies (utilities, consumer, bank)
    for eid, ctype, inds in (
        ("E_WATER", "operating", ["utilities"]),
        ("E_APPAREL", "operating", ["consumer"]),
        ("E_BANK", "bank", []),
    ):
        spec = wc._resolve_entity_profile_spec(eid, "p", _profile(eid, ctype, inds), cat)
        assert spec is not None
        assert "ai_societal_shock_radar" in spec["specialized_module_ids"]
        for qid in ("AISHOCK_01", "AISHOCK_02", "AISHOCK_03", "AISHOCK_04"):
            assert qid in spec["specialized_question_ids"]


def test_v410_conditional_trigger_zero_overhead_on_immune_and_fires_on_exposed():
    cat = wc.load_active_question_bank_catalog(ROOT)
    assert cat is not None
    spec_util = wc._resolve_entity_profile_spec(
        "E_GD_WATER", "p", _profile("E_GD_WATER", "operating", ["utilities"]), cat
    )
    assert spec_util is not None

    # Immune physical monopoly (all radar scores > 5.0): ZERO deep-lens overhead
    immune_obs = _obs({"AISHOCK_01": 9.0, "AISHOCK_02": 9.0, "AISHOCK_03": 9.0, "AISHOCK_04": 8.0})
    assert "ai_societal_deflation_deep" not in wc.resolve_triggered_lenses(spec_util, immune_obs, cat)

    # Exposed company on ANY of the 4 axes (<= 5.0): deep lens fires automatically!
    for qid in ("AISHOCK_01", "AISHOCK_02", "AISHOCK_03", "AISHOCK_04"):
        scores = {"AISHOCK_01": 8.0, "AISHOCK_02": 8.0, "AISHOCK_03": 8.0, "AISHOCK_04": 8.0}
        scores[qid] = 4.0
        triggered = wc.resolve_triggered_lenses(spec_util, _obs(scores), cat)
        assert "ai_societal_deflation_deep" in triggered, f"{qid}=4.0 failed to trigger deep lens"


def test_v410_dual_track_scoring_gate_caps_exposed_white_horse_at_5():
    qmeta = ins._load_question_meta(ROOT, {})
    qinfo = qmeta["questions"]

    # Historical 8.5 white horse trapped by China anti-layoff rigid labor (AISOC_03 = 3.0)
    dual_trapped = ins._compute_dual_leaderboard_scores(
        _obs({"IQS_01": 8.5, "IQS_05": 8.5, "AISHOCK_04": 3.0, "AISOC_03": 3.0, "AISOC_01": 5.0}),
        qinfo,
    )
    assert dual_trapped["core_quality_score"] == 8.5
    assert dual_trapped["lens_veto_capped"] is True
    assert dual_trapped["quality_score"] == 5.0
    assert dual_trapped["lens_veto_flags"][0]["module_id"] == "ai_societal_deflation_deep"

    # Resilient company passing deep audit stays uncapped
    dual_safe = ins._compute_dual_leaderboard_scores(
        _obs({"IQS_01": 8.5, "IQS_05": 8.5, "AISHOCK_01": 5.0, "AISOC_01": 7.0, "AISOC_02": 7.0, "AISOC_03": 8.0}),
        qinfo,
    )
    assert dual_safe["core_quality_score"] == 8.5
    assert dual_safe["quality_score"] == 8.5
    assert dual_safe["lens_veto_capped"] is False


def test_v410_buy_side_cross_cluster_secondary_factor_cap_and_stress_shock():
    cfg = SleeveConfig(
        name="high_yield_ai_guarded",
        min_er_ann_pct=10.0,
        min_payoff_ratio=1.8,
        min_sortino=0.8,
        min_effective_yield_pct=5.0,
        max_single_weight=0.16,
        tail_risk_single_cap=0.08,
        max_cluster_weight=0.25,
        min_position_weight=0.05,
        max_positions=6,
        max_secondary_factor_caps=(("china_labor_employment", 0.16),),
    )

    def _mk(uid: str, name: str, cluster: str, sec: tuple[str, ...], grade: str) -> CandidateScenarioInput:
        return CandidateScenarioInput(
            uid=uid,
            name=name,
            ticker=uid,
            market="HK",
            sleeve="shareholder_yield",
            cluster=cluster,
            current_pe=10.0,
            after_tax_yield_pct=6.0,
            base_eps_cagr_pct=8.0,
            base_multiple_drift_pct=0.0,
            iqs_quality=8.0,
            stage1_tier="core",
            downside_scenarios=(
                DownsideScenario("周期波动", "macro_cycle_demand", 0.25, 18.0, 8.0),
                DownsideScenario("竞争压力", "competition", 0.20, 15.0, 5.0),
            ),
            upside_catalysts=(
                UpsideCatalyst("估值修复", "policy_rerating", 0.45, 18.0, 8.0),
            ),
            secondary_factors=sec,
            ai_shock_grade=grade,
        )

    # Two stocks in DIFFERENT industry clusters sharing hidden factor `china_labor_employment`
    cands = [
        _mk("EDU_1", "职教样本", "china_niche_service_edu", ("china_labor_employment",), "C"),
        _mk("JOB_1", "招聘样本", "china_internet_logistics", ("china_labor_employment",), "D"),
        _mk("WAT_1", "水务样本", "hk_utility_telecom", (), "A"),
        _mk("MFG_1", "出海制造A", "china_global_mfg", (), "A"),
        _mk("SNK_1", "口红零食", "china_consumer_brand", (), "A"),
        _mk("FIN_1", "跨境金融", "hk_crossborder_financial", (), "B"),
    ]
    evals = [evaluate_candidate(c, cfg) for c in cands]
    port = construct_model_portfolio(
        evals,
        cfg,
        capital_rmb=1_000_000,
        stress_shocks=(
            (
                "AI白领塌方+中国限裁员通缩",
                "就业暴露股重挫而水务与出海制造抗跌",
                {"china_labor_employment": 35.0, "hk_utility_telecom": 3.0, "*": 8.0},
            ),
        ),
    )
    labor_w = sum(p.weight_pct for p in port.positions if "china_labor_employment" in p.secondary_factors)
    assert labor_w <= 16.2, f"Cross-cluster employment exposure exceeded 16% cap: {labor_w}%"
    assert any("跨簇AI因子上限" in p.binding_constraint for p in port.positions)
    assert len(port.stress_tests) == 1
    assert port.stress_tests[0].portfolio_drawdown_pct < 15.0
