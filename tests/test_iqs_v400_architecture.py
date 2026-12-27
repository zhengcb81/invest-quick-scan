"""Comprehensive architecture & plug-and-play verification for IQS v4.0.0 / router v2.16.0.

Verifies:
1. True zero-Python-code plug-and-play extensibility (drop 1 JSON + sync_and_publish_bank.py).
2. All 4 new atomic industry subtype lenses (chain_retail_fnb, power_grid_ai_infra,
   specialty_materials, bank_differentiation) with <= 90 char questions and zero overhead on unrelated companies.
3. SSOT metadata.supersedes_lenses mutual exclusion & MAX_TRIGGERED_LENSES = 4 priority capping.
4. Clean deprecation of legacy `recovery` and `global_expansion_deep` (merged into cross_border 4.0.0)
   while keeping historical v3.0-v3.12 packages 100% readable.
5. Deduplication of `types/operating.json` 4.0.0 (OPERATING_03_V4 replaces IQS_10; OPERATING_01_V4 deducts SBC).
6. Dual-track scoring gates: pure `core_quality_score` preserved while `red_flag` lenses cap `quality_score`
   at 4.5 and `paradigm_disruption` / `ice_cube_yield` / `severe_left_tail` lenses cap at 5.0.
7. Multi-tag `business_subtypes`, `facts.json v2.0.0` (`exclude_types` + FACT_25/26),
   `metric-registry.json v2.0.0` (44 metrics), and compact fact context rendering.
"""
from __future__ import annotations

import json
import shutil
import sys
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

import sync_and_publish_bank as sync_pub  # noqa: E402

from iqs_scan.questions import question_manifest as qm  # noqa: E402
from iqs_scan.questions import question_prompts as qp  # noqa: E402
from iqs_scan.workbench import dashboard_iqs_insights as ins  # noqa: E402
from iqs_scan.workbench import worker_catalog as wc  # noqa: E402


def _make_profile_entry(
    eid: str,
    ctype: str,
    industries: list[str],
    stage: str = "mature",
    *,
    subtype: str | None = None,
    subtypes: list[str] | None = None,
    overlays: list[str] | None = None,
) -> dict[str, Any]:
    facts: list[dict[str, Any]] = [
        {"module_id": ctype, "confidence": "high", "evidence_type": f"{ctype}_economics"},
        {"module_id": stage, "confidence": "high", "evidence_type": f"lifecycle_{stage}"},
    ]
    for ind in industries:
        facts.append({
            "module_id": ind,
            "confidence": "high",
            "evidence_type": "business_activity",
            "materiality": {"revenue_share": round(0.9 / len(industries), 2)},
        })
    for ov in overlays or ():
        facts.append({"module_id": ov, "confidence": "high", "evidence_type": f"exposure_{ov}"})
    entry: dict[str, Any] = {"entity_id": eid, "verified_facts": facts}
    if subtype:
        entry["business_subtype"] = subtype
    if subtypes:
        entry["business_subtypes"] = subtypes
    return entry


def _obs(scores: dict[str, float]) -> dict[str, dict[str, Any]]:
    return {
        qid: {"answer_status": "scored", "reported_score": float(val), "confidence": "high"}
        for qid, val in scores.items()
    }


def test_v400_atomicity_operating_dedup_and_four_new_subtype_lenses():
    cat = wc.load_active_question_bank_catalog(ROOT)
    assert cat is not None
    modules = cat["modules"]
    assert len(modules) >= 80

    # 1. OPERATING_03_V4 replaces IQS_10 (eliminates triple-ROIC) and OPERATING_01_V4 replaces IQS_11
    op_qs = {q["id"]: q for q in modules["operating"]["questions"]}
    assert op_qs["OPERATING_01_V4"]["replaces"] == ["IQS_11"]
    assert op_qs["OPERATING_01_V4"]["supersedes"] == "OPERATING_01"
    assert "SBC" in op_qs["OPERATING_01_V4"]["question"]
    assert op_qs["OPERATING_03_V4"]["replaces"] == ["IQS_10"]
    assert op_qs["OPERATING_03_V4"]["comparison_role"] == "core"
    assert op_qs["OPERATING_03_V4"]["construct_id"] == "IQS_10"
    assert op_qs["OPERATING_03_V4"]["supersedes"] == "OPERATING_03"

    # 2. Deprecated modules remain in archive for backward compatibility, skipped in active routing/triggers
    assert modules["recovery"].get("deprecated_in") == "4.0.0"
    assert modules["global_expansion_deep"].get("deprecated_in") == "4.0.0"
    assert "global_expansion_deep" not in (cat["lens_triggers"].get("overlay_lenses") or {}).get("cross_border", [])

    # 3. All 4 new industry subtype lenses are atomic (3 questions, each <= 90 chars) and trigger cleanly
    new_lenses = {
        "chain_retail_fnb_deep": ("operating", ["retail"], "chain_fnb"),
        "power_grid_ai_infra_deep": ("operating", ["industrial"], "power_grid_ai_infra"),
        "specialty_materials_deep": ("operating", ["materials"], "specialty_formulation"),
        "bank_differentiation_deep": ("bank", [], "retail_wealth"),
    }
    for lid, (ctype, inds, sub) in new_lenses.items():
        mod = modules[lid]
        assert len(mod["questions"]) == 3
        for q in mod["questions"]:
            assert len(q["question"]) <= 90, f"{q['id']} exceeds 90 chars"
        spec = wc._resolve_entity_profile_spec(
            f"E_{lid}", "p", _make_profile_entry(f"E_{lid}", ctype, inds, subtype=sub), cat
        )
        assert spec is not None
        assert lid in wc.resolve_triggered_lenses(spec, {}, cat)

    # Zero overhead on unrelated company
    plain = wc._resolve_entity_profile_spec(
        "E_PLAIN", "p", _make_profile_entry("E_PLAIN", "operating", ["utilities"]), cat
    )
    assert plain is not None
    assert wc.resolve_triggered_lenses(plain, {}, cat) == []

    # 4. Every v4.0 atomized _V4 question is concise (<= 90 chars)
    for mod in modules.values():
        for q in mod["questions"]:
            if q["id"].endswith("_V4"):
                assert len(q["question"]) <= 90, f"{q['id']} too long: {len(q['question'])}"


def test_v400_supersedes_lenses_suppression_and_multitag_business_subtypes():
    cat = wc.load_active_question_bank_catalog(ROOT)
    assert cat is not None

    # 1. ai_software_moat_deep suppresses generic workflow_lockin_deep even when ARCH_07=9
    saas_spec = wc._resolve_entity_profile_spec(
        "E_SAAS",
        "p",
        _make_profile_entry("E_SAAS", "operating", ["software"], subtype="enterprise_saas", overlays=["cross_border"]),
        cat,
    )
    assert saas_spec is not None
    saas_lenses = wc.resolve_triggered_lenses(saas_spec, _obs({"ARCH_07": 9.0}), cat)
    assert "ai_software_moat_deep" in saas_lenses
    assert "workflow_lockin_deep" not in saas_lenses
    assert "global_expansion_deep" not in saas_lenses

    # 2. aidd_enablers_manufacturing_deep suppresses generic razor_blade_deep even when ARCH_03=9
    tools_spec = wc._resolve_entity_profile_spec(
        "E_TOOLS",
        "p",
        _make_profile_entry("E_TOOLS", "operating", ["medtech"], subtype="life_science_tools"),
        cat,
    )
    assert tools_spec is not None
    tools_lenses = wc.resolve_triggered_lenses(tools_spec, _obs({"ARCH_03": 9.0}), cat)
    assert "aidd_enablers_manufacturing_deep" in tools_lenses
    assert "razor_blade_deep" not in tools_lenses

    # 3. exchange_data_infra_deep suppresses generic toll_pricing_deep even when ARCH_06=9
    exch_spec = wc._resolve_entity_profile_spec(
        "E_EXCH",
        "p",
        _make_profile_entry("E_EXCH", "capital_markets", [], subtype="exchange_clearing"),
        cat,
    )
    assert exch_spec is not None
    exch_lenses = wc.resolve_triggered_lenses(exch_spec, _obs({"ARCH_06": 9.0}), cat)
    assert "exchange_data_infra_deep" in exch_lenses
    assert "toll_pricing_deep" not in exch_lenses

    # 4. Multi-tag business_subtypes activates multiple subtype lenses cleanly + renders in prompt
    combo_spec = wc._resolve_entity_profile_spec(
        "E_COMBO",
        "p",
        _make_profile_entry(
            "E_COMBO",
            "operating",
            ["industrial", "materials"],
            subtypes=["industrial.power_grid_ai_infra", "materials.specialty_formulation"],
        ),
        cat,
    )
    assert combo_spec is not None
    combo_lenses = wc.resolve_triggered_lenses(combo_spec, {}, cat)
    assert combo_lenses == ["power_grid_ai_infra_deep", "specialty_materials_deep"]


def test_v400_lens_scoring_gates_preserve_pure_core_quality_score():
    qmeta = ins._load_question_meta(ROOT, {})
    qinfo = qmeta["questions"]

    # Case 1: Red-flag lens confirmed (min <= 3.0) caps quality_score at 4.5 while core_quality_score stays 8.0
    dual_rf = ins._compute_dual_leaderboard_scores(
        _obs({"IQS_01": 8.0, "IQS_05": 8.0, "IQS_12": 4.0, "ACCTFLAG_01": 2.0, "ACCTFLAG_02": 4.0, "ACCTFLAG_03": 5.0}),
        qinfo,
    )
    assert dual_rf["core_quality_score"] == 6.67
    assert dual_rf["veto_capped"] is False
    assert dual_rf["lens_veto_capped"] is True
    assert dual_rf["quality_score"] == 4.5
    assert dual_rf["lens_veto_flags"][0]["module_id"] == "accounting_redflags_deep"

    # Case 2: Paradigm disruption (AI software gate AISOFT_01_V4 <= 3.0) caps at 5.0, core_quality_score stays 8.5
    dual_ai = ins._compute_dual_leaderboard_scores(
        _obs({"IQS_01": 8.5, "IQS_05": 8.5, "AISOFT_01_V4": 3.0, "AISOFT_02_V4": 6.0}),
        qinfo,
    )
    assert dual_ai["core_quality_score"] == 8.5
    assert dual_ai["lens_veto_capped"] is True
    assert dual_ai["quality_score"] == 5.0

    # Case 3: High-yield ice-cube trap (SHYIELD_04_V4 <= 3.0) caps at 5.0, core_quality_score stays 7.5
    dual_yield = ins._compute_dual_leaderboard_scores(
        _obs({"IQS_01": 7.5, "IQS_05": 7.5, "SHYIELD_04_V4": 2.0}),
        qinfo,
    )
    assert dual_yield["core_quality_score"] == 7.5
    assert dual_yield["lens_veto_capped"] is True
    assert dual_yield["quality_score"] == 5.0

    # Case 4: Stage-2 severe geopolitical left-tail (BSIC_01_V4 <= 3.0) caps at 5.0, core_quality_score stays 9.0
    dual_bsic = ins._compute_dual_leaderboard_scores(
        _obs({"IQS_01": 9.0, "IQS_05": 9.0, "BSIC_01_V4": 2.0}),
        qinfo,
    )
    assert dual_bsic["core_quality_score"] == 9.0
    assert dual_bsic["lens_veto_capped"] is True
    assert dual_bsic["quality_score"] == 5.0

    # Case 5: Healthy company with strong lens scores stays completely uncapped
    dual_ok = ins._compute_dual_leaderboard_scores(
        _obs({"IQS_01": 8.5, "IQS_05": 8.5, "AISOFT_01_V4": 9.0, "AISOFT_02_V4": 8.0}),
        qinfo,
    )
    assert dual_ok["core_quality_score"] == 8.5
    assert dual_ok["quality_score"] == 8.5
    assert dual_ok["lens_veto_capped"] is False
    assert dual_ok["lens_veto_flags"] == []


def test_v400_facts_v2_exclude_types_metric_registry_v2_and_compact_fact_context():
    facts_doc = json.loads((ROOT / "questions" / "facts.json").read_text(encoding="utf-8-sig"))
    assert facts_doc["version"] == "2.0.0"
    fact_ids = {f["id"] for f in facts_doc["questions"]}
    assert {"FACT_25", "FACT_26"} <= fact_ids

    bank_profile = {"company_type": "bank", "industry_modules": [], "stage": "mature", "overlays": []}
    op_profile = {"company_type": "operating", "industry_modules": ["software"], "stage": "mature", "overlays": []}
    bank_facts = {f["id"] for f in qm.select_fact_questions(facts_doc, bank_profile, "full")}
    op_facts = {f["id"] for f in qm.select_fact_questions(facts_doc, op_profile, "full")}
    # Industrial revenue/unit-economics facts FACT_04..09 are cleanly skipped on banks!
    for skipped_id in ("FACT_04", "FACT_05", "FACT_06", "FACT_07", "FACT_08", "FACT_09"):
        assert skipped_id not in bank_facts
        assert skipped_id in op_facts
    assert {"FACT_25", "FACT_26"} <= bank_facts

    mreg = json.loads((ROOT / "questions" / "metric-registry.json").read_text(encoding="utf-8-sig"))
    assert mreg["version"] == "2.0.0"
    assert len(mreg["metrics"]) >= 44
    mids = set(mreg["metrics"].keys())
    assert {
        "shareholder.dividend_yield_after_tax",
        "shareholder.net_buyback_yield",
        "liquidity.adv_30d_usd",
        "risk.expected_downside_pct",
        "risk.effective_yield_pct",
    } <= mids

    rendered = qp.render_compact_fact_context(
        {"FACT_01": {"summary": "全球核心工业自动化龙头"}, "FACT_25": {"summary": "过去3年股息+注销回购合计6.5%"}},
        max_chars=500,
    )
    assert "FACT_01" in rendered and "FACT_25" in rendered and len(rendered) <= 500


def test_v400_plug_and_play_new_framework_lens_requires_zero_python_edits(tmp_path: Path):
    """End-to-end proof: drop ONE JSON file + run sync_and_publish_bank.py -> everything activates."""
    shutil.copytree(ROOT / "questions", tmp_path / "questions")
    shutil.copytree(ROOT / "schemas", tmp_path / "schemas")

    brand_new_lens = {
        "version": "1.0.0",
        "module_id": "quantum_hardware_deep",
        "kind": "lenses",
        "name": "深挖·量子计算硬件纠错与商业化门槛",
        "applies_when": "当硬件子类型为 quantum_compute 时自动触发，检验逻辑量子比特纠错与伪概念风险。",
        "activation": {
            "mode": "manual",
            "required_evidence": ["hardware.quantum_compute 子类型触发或研究者手动启用"],
            "exclude_when": [],
            "minimum_confidence": "high",
        },
        "dependencies": [],
        "conflicts": [],
        "introduced_in": "4.1.0",
        "metadata": {
            "ttl_hours": 1440,
            "alert_label": "量子硬件/伪概念",
            "alert_category": "paradigm_disruption",
            "scoring_gate": {
                "max_quality_cap": 4.8,
                "gate_question_ids": ["QHARD_01"],
                "question_threshold": 3.0,
                "reason": "量子计算纠错伪概念封顶",
            },
            "supersedes_lenses": ["critical_part_deep"],
            "scoring_context": "量子计算硬件深挖透镜（即插即用演示）：核验逻辑量子比特纠错保真度与商业化现金流。",
            "subtype_contexts": {
                "hardware.quantum_compute": "看逻辑比特保真度、低温稀释制冷机供应链与商业化真实订单。",
            },
            "triggers": {
                "subtypes": ["hardware.quantum_compute"],
            },
        },
        "questions": [
            {
                "id": "QHARD_01",
                "dimension": "moat",
                "priority": 2,
                "aggregation": "diagnostic",
                "question": "逻辑量子比特纠错阈值是否经同行评审硬验证，而非纯物理比特数字游戏？",
                "evidence": ["顶刊逻辑比特纠错保真度", "真实云端付费算力调用"],
                "anchors": {"1": "纯概念炒作无纠错突破", "5": "实验原型进展但距商业化远", "10": "纠错与商业订单双突破"},
                "metric_id": "score.qhard_01",
                "construct_id": None,
                "comparison_role": "diagnostic",
                "rubric_version": "1.0.0",
                "scope": "entity",
            }
        ],
    }
    (tmp_path / "questions" / "lenses" / "quantum_hardware_deep.json").write_text(
        json.dumps(brand_new_lens, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )

    # ONE command, ZERO Python edits!
    prev_ver = json.loads((tmp_path / "questions" / "catalog.json").read_text(encoding="utf-8-sig"))["version"]
    synced = sync_pub.sync_bank_registries(tmp_path, bump="minor")
    assert synced["catalog_version"] == sync_pub._bump_semver(prev_ver, "minor")
    assert synced["module_count"] >= 81
    published = sync_pub.publish_all(tmp_path)
    assert published["modules"] == synced["module_count"]

    # Reload catalog from tmp_path and verify TTL, triggers, supersedes, alerts, and scoring gate!
    cat = wc.load_active_question_bank_catalog(tmp_path, module_package_id=published["fact_bank_package_id"])
    assert cat is not None
    assert cat["module_ttl_hours"]["quantum_hardware_deep"] == 1440
    assert wc.resolve_question_ttl_hours(
        "QHARD_01",
        default_ttl_hours=4320,
        dimension_ttl_hours=wc.DEFAULT_DIMENSION_TTL_HOURS,
        question_ttl_keys=cat["question_ttl_keys"],
        module_ttl_hours=cat["module_ttl_hours"],
    ) == 1440

    q_spec = wc._resolve_entity_profile_spec(
        "E_QUANTUM",
        "p",
        _make_profile_entry("E_QUANTUM", "operating", ["hardware"], subtype="quantum_compute"),
        cat,
    )
    assert q_spec is not None
    # Triggers quantum_hardware_deep AND suppresses critical_part_deep automatically!
    lenses = wc.resolve_triggered_lenses(q_spec, _obs({"ARCH_02": 8.0}), cat)
    assert lenses == ["quantum_hardware_deep"]

    # Leaderboard insights automatically applies the new lens's alert_label & scoring_gate=4.8!
    qmeta = ins._load_question_meta(tmp_path, {"prepare": {"module_package_id": published["fact_bank_package_id"]}})
    assert "quantum_hardware_deep" in qmeta["non_sector_ids"]
    obs = _obs({"IQS_01": 8.0, "IQS_05": 8.0, "QHARD_01": 2.0})
    alerts = ins._extract_lens_alerts(obs, qmeta["questions"])
    assert alerts[0]["label"] == "量子硬件/伪概念"
    assert alerts[0]["category"] == "paradigm_disruption"
    dual = ins._compute_dual_leaderboard_scores(obs, qmeta["questions"])
    assert dual["core_quality_score"] == 8.0
    assert dual["quality_score"] == 4.8
    assert dual["lens_veto_capped"] is True
    assert dual["lens_veto_flags"][0]["label"] == "量子计算纠错伪概念封顶"
