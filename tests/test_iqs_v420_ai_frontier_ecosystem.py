"""Comprehensive tests for IQS v4.2.0 / router v2.19.0 Cross-Industry AI Frontier
Ecosystem & 5-Cohort Demographic Transmission upgrades.

Verifies:
1. Bidirectional universal radar `ai_societal_shock_radar` 1.1.0 (AISHOCK_01..06):
   preserves v4.1.0 AISHOCK_01..04 verbatim and appends AISHOCK_05 (positive Jevons /
   attack-surface / physical-verification / copyright scarcity multiplier) & AISHOCK_06
   (Agentic Commerce + 22-48 white-collar Missing Rungs & K-shaped cohort transmission).
2. Deep lens `ai_societal_deflation_deep` 1.1.0 appends AISOC_05 (5-cohort demographic
   transmission) and auto-triggers on AISHOCK_06 <= 5.0 while staying zero-overhead on immune firms.
3. Three new generalized atomic lenses (<= 51 chars each):
   - `ai_cyber_agentic_security_deep` (AICYB_01..03, NHI / Agentic runtime security)
   - `ai_science_eda_simulation_deep` (AISCI_01..03, EDA / CPO-ATE / 3D CAD / Materials / Medtech / Precision Ag)
   - `ai_media_agentic_commerce_deep` (AIMAC_01..04, Copyright IP / Live Economy / Agentic Commerce / Office REIT,
     also auto-triggered by AISHOCK_05 <= 4.0 zero-marginal-cost supply glut!)
4. Dual-track scoring gates: severe failures (<= 3.0 on gate questions) in any of the 3 new
   lenses cap `quality_score` at 5.0 while preserving pure `core_quality_score`.
"""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

from iqs_scan.workbench import dashboard_iqs_insights as ins  # noqa: E402
from iqs_scan.workbench import worker_catalog as wc  # noqa: E402


def _obs(scores: dict[str, float]) -> dict[str, dict[str, Any]]:
    return {
        qid: {"answer_status": "scored", "reported_score": float(val), "confidence": "high"}
        for qid, val in scores.items()
    }


def _profile(
    eid: str,
    ctype: str,
    industries: list[str],
    *,
    subtype: str | None = None,
) -> dict[str, Any]:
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
    entry: dict[str, Any] = {"entity_id": eid, "verified_facts": facts}
    if subtype:
        entry["business_subtype"] = subtype
    return entry


def test_v420_bidirectional_radar_and_three_new_atomic_lenses_exist():
    cat = wc.load_active_question_bank_catalog(ROOT)
    assert cat is not None
    modules = cat["modules"]
    assert len(modules) >= 85

    radar = modules["ai_societal_shock_radar"]
    assert radar["version"] == "1.1.0"
    assert [q["id"] for q in radar["questions"]] == [
        "AISHOCK_01",
        "AISHOCK_02",
        "AISHOCK_03",
        "AISHOCK_04",
        "AISHOCK_05",
        "AISHOCK_06",
    ]
    deep = modules["ai_societal_deflation_deep"]
    assert deep["version"] == "1.1.0"
    assert [q["id"] for q in deep["questions"]] == [
        "AISOC_01",
        "AISOC_02",
        "AISOC_03",
        "AISOC_04",
        "AISOC_05",
    ]

    for lid, expected_qids in (
        ("ai_cyber_agentic_security_deep", ["AICYB_01", "AICYB_02", "AICYB_03"]),
        ("ai_science_eda_simulation_deep", ["AISCI_01", "AISCI_02", "AISCI_03"]),
        ("ai_media_agentic_commerce_deep", ["AIMAC_01", "AIMAC_02", "AIMAC_03", "AIMAC_04"]),
    ):
        mod = modules[lid]
        assert mod["kind"] == "lenses"
        assert [q["id"] for q in mod["questions"]] == expected_qids
        for q in mod["questions"]:
            assert len(q["question"]) <= 51, f"{q['id']} exceeds 51 chars: {len(q['question'])}"


def test_v420_triggers_zero_overhead_on_immune_and_fires_on_subtypes_and_radar():
    cat = wc.load_active_question_bank_catalog(ROOT)
    assert cat is not None

    # 1. Immune physical utility: zero lenses triggered
    spec_util = wc._resolve_entity_profile_spec(
        "E_WATER", "p", _profile("E_WATER", "operating", ["utilities"]), cat
    )
    assert spec_util is not None
    immune = _obs({
        "AISHOCK_01": 9.0, "AISHOCK_02": 9.0, "AISHOCK_03": 9.0,
        "AISHOCK_04": 8.0, "AISHOCK_05": 6.0, "AISHOCK_06": 9.0,
    })
    assert wc.resolve_triggered_lenses(spec_util, immune, cat) == []

    # 2. AISHOCK_06 <= 5.0 triggers ai_societal_deflation_deep
    t_kshape = wc.resolve_triggered_lenses(spec_util, _obs({"AISHOCK_06": 4.0}), cat)
    assert "ai_societal_deflation_deep" in t_kshape

    # 3. AISHOCK_05 <= 4.0 (zero-marginal-cost supply glut) auto-triggers ai_media_agentic_commerce_deep
    t_glut = wc.resolve_triggered_lenses(spec_util, _obs({"AISHOCK_05": 3.0}), cat)
    assert "ai_media_agentic_commerce_deep" in t_glut

    # 4. Explicit subtype routing for all 3 new lenses
    cases = [
        ("operating", ["software"], "cybersecurity", "ai_cyber_agentic_security_deep"),
        ("operating", ["semiconductors"], "eda_ip_test", "ai_science_eda_simulation_deep"),
        ("operating", ["materials"], "ai_discovery", "ai_science_eda_simulation_deep"),
        ("operating", ["medtech"], "surgical_diagnostics", "ai_science_eda_simulation_deep"),
        ("operating", ["agriculture"], "precision_ai_breeding", "ai_science_eda_simulation_deep"),
        ("operating", ["leisure_media"], "ad_agency_stock", "ai_media_agentic_commerce_deep"),
        ("property_owner", [], "office_reit", "ai_media_agentic_commerce_deep"),
        ("insurer", [], "broker_agency", "ai_media_agentic_commerce_deep"),
    ]
    for ctype, inds, sub, expected_lens in cases:
        sp = wc._resolve_entity_profile_spec(
            f"E_{sub}", "p", _profile(f"E_{sub}", ctype, inds, subtype=sub), cat
        )
        assert sp is not None
        got = wc.resolve_triggered_lenses(sp, {}, cat)
        assert expected_lens in got, f"subtype {sub} did not trigger {expected_lens}: got {got}"


def test_v420_three_new_lenses_enforce_5_point_scoring_gate_while_preserving_core():
    qmeta = ins._load_question_meta(ROOT, {})
    qinfo = qmeta["questions"]

    for mod_id, bad_qid in (
        ("ai_cyber_agentic_security_deep", "AICYB_01"),
        ("ai_science_eda_simulation_deep", "AISCI_01"),
        ("ai_media_agentic_commerce_deep", "AIMAC_01"),
    ):
        dual = ins._compute_dual_leaderboard_scores(
            _obs({"IQS_01": 8.4, "IQS_05": 8.4, bad_qid: 3.0}),
            qinfo,
        )
        assert dual["core_quality_score"] == 8.4
        assert dual["lens_veto_capped"] is True
        assert dual["quality_score"] == 5.0
        assert any(f["module_id"] == mod_id for f in dual["lens_veto_flags"])
