"""Unit & Adversarial Benchmark tests for invest-quick-scan v3.8.0 AIDD Value-Chain Engine:
- Declarative subtype_lenses triggers for aidd_discovery_platform_deep & aidd_enablers_manufacturing_deep
- Zero extra questions for non-AIDD companies
- Real v3.8.0 routing, scoring, lens_alerts on AI-washing / FTE-CRO traps
- Permanent 18-company cross-market AIDD Red/Green benchmark validation & stress simulation
"""
from __future__ import annotations

import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

from iqs_scan.benchmarks import (  # noqa: E402
    prepare_live_run,
    simulate_cohort,
    validate_cohort,
)
from iqs_scan.benchmarks.red_green import _OBS_SCHEMA_SQL  # noqa: E402
from iqs_scan.workbench import dashboard_iqs_insights as ins  # noqa: E402
from iqs_scan.workbench import worker_catalog as wc  # noqa: E402

AIDD_BENCH_PATH = ROOT / "benchmarks" / "red_green" / "aidd.v1.json"


def _make_profile(eid: str, ctype: str, industry: str, stage: str, subtype: str | None) -> dict:
    facts = [
        {"module_id": ctype, "confidence": "high", "evidence_type": f"{ctype}_economics"},
        {"module_id": stage, "confidence": "high", "evidence_type": f"lifecycle_{stage}"},
        {"module_id": industry, "confidence": "high", "evidence_type": "business_activity", "materiality": {"revenue_share": 0.9}},
    ]
    entry = {"entity_id": eid, "verified_facts": facts}
    if subtype:
        entry["business_subtype"] = subtype
    return entry


def test_aidd_declarative_subtype_triggers_and_zero_overhead_for_non_aidd():
    catalog = wc.load_active_question_bank_catalog(ROOT)
    assert catalog is not None
    assert "aidd_discovery_platform_deep" in catalog["modules"]
    assert "aidd_enablers_manufacturing_deep" in catalog["modules"]
    assert len(catalog["modules"]) >= 80
    assert [q["id"] for q in catalog["modules"]["aidd_discovery_platform_deep"]["questions"]] == [
        "AIDDDISC_01_V4", "AIDDDISC_02_V4", "AIDDDISC_03_V4", "AIDDDISC_04_V4", "AIDDDISC_05_V4",
    ]
    assert [q["id"] for q in catalog["modules"]["aidd_enablers_manufacturing_deep"]["questions"]] == [
        "AIDDENAB_01_V4", "AIDDENAB_02_V4", "AIDDENAB_03_V4", "AIDDENAB_04_V4", "AIDDENAB_05_V4",
    ]

    # 1. AI biotech triggers aidd_discovery_platform_deep (v4.0 supersedes generic pharma_biotech_deep)
    biotech_spec = wc._resolve_entity_profile_spec(
        "E_AI_BIO", "p1", _make_profile("E_AI_BIO", "pre_revenue", "healthcare", "validation", "aidd_biotech"), catalog
    )
    assert biotech_spec is not None
    biotech_lenses = wc.resolve_triggered_lenses(biotech_spec, {}, catalog)
    assert "aidd_discovery_platform_deep" in biotech_lenses
    assert "pharma_biotech_deep" not in biotech_lenses
    assert "aidd_enablers_manufacturing_deep" not in biotech_lenses

    # 2. Bio-AI software triggers aidd_discovery_platform_deep only
    sw_spec = wc._resolve_entity_profile_spec(
        "E_BIO_SW", "p2", _make_profile("E_BIO_SW", "operating", "software", "scaling", "bio_ai_platform"), catalog
    )
    sw_lenses = wc.resolve_triggered_lenses(sw_spec, {}, catalog)
    assert "aidd_discovery_platform_deep" in sw_lenses
    assert "aidd_enablers_manufacturing_deep" not in sw_lenses

    # 3. Life science tools, consumables/excipients, pharma automation, and AIDD CDMO trigger aidd_enablers_manufacturing_deep
    for eid, ind, sub, expect_cxo in (
        ("E_TOOLS", "medtech", "life_science_tools", False),
        ("E_RESIN", "materials", "bio_consumables_excipients", False),
        ("E_EQUIP", "industrial", "pharma_automation", False),
        ("E_CDMO", "healthcare", "aidd_cdmo_cro", True),
    ):
        spec = wc._resolve_entity_profile_spec(
            eid, f"p_{eid}", _make_profile(eid, "operating", ind, "scaling", sub), catalog
        )
        lenses = wc.resolve_triggered_lenses(spec, {}, catalog)
        assert "aidd_enablers_manufacturing_deep" in lenses
        assert "aidd_discovery_platform_deep" not in lenses
        if expect_cxo:
            assert "healthcare_services_cxo_deep" in lenses

    # 4. Non-AIDD consumer company receives ZERO AIDD lenses!
    baijiu_spec = wc._resolve_entity_profile_spec(
        "E_NON_AIDD", "p_non", _make_profile("E_NON_AIDD", "operating", "consumer", "mature", "baijiu_luxury"), catalog
    )
    baijiu_lenses = wc.resolve_triggered_lenses(baijiu_spec, {}, catalog)
    assert "aidd_discovery_platform_deep" not in baijiu_lenses
    assert "aidd_enablers_manufacturing_deep" not in baijiu_lenses
    assert "premium_baijiu_luxury_deep" in baijiu_lenses


def test_aidd_lens_alerts_and_ttl_and_zero_core_denominator_pollution():
    assert "aidd_discovery_platform_deep" in ins.LENS_ALERT_LABELS
    assert "aidd_enablers_manufacturing_deep" in ins.LENS_ALERT_LABELS
    assert "aidd_discovery_platform_deep" in ins._NON_SECTOR_MODULE_IDS
    assert "aidd_enablers_manufacturing_deep" in ins._NON_SECTOR_MODULE_IDS
    assert wc._VOLATILE_MODULE_TTL_HOURS["aidd_discovery_platform_deep"] == 2160
    assert wc._VOLATILE_MODULE_TTL_HOURS["aidd_enablers_manufacturing_deep"] == 2160


def test_aidd_18_company_benchmark_validates_routes_and_separates_traps(tmp_path: Path):
    val = validate_cohort(cohort_path=AIDD_BENCH_PATH, iqs_root=ROOT, route_check=True)
    assert val["valid"] is True
    assert val["total_companies"] == 18
    assert val["by_market_group"] == {
        "CN": {"green": 3, "red": 3},
        "HK": {"green": 3, "red": 3},
        "US": {"green": 3, "red": 3},
    }

    # Verify Pass-2 triggers AIDD lenses properly across the full chain
    work_dir = tmp_path / "aidd_live"
    sample = ["US_AIDD_G01_DHR", "US_AIDD_R01_EXAI", "HK_AIDD_G01_WUXIXDC", "CN_AIDD_R01_MEDICILON"]
    prepare_live_run(work_dir, cohort_path=AIDD_BENCH_PATH, iqs_root=ROOT, stage="pass1", entity_ids=sample)
    obs_db = work_dir / "data" / "quick_scan" / "scan_observations.sqlite"
    obs_db.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(obs_db)
    con.executescript(_OBS_SCHEMA_SQL)
    con.commit()
    con.close()
    p2 = prepare_live_run(
        work_dir, cohort_path=AIDD_BENCH_PATH, iqs_root=ROOT,
        stage="pass2", observations_db=obs_db, entity_ids=sample,
    )
    by_eid = {t["entity_id"]: t for t in p2["tasks"]}
    assert "aidd_enablers_manufacturing_deep" in by_eid["US_AIDD_G01_DHR"]["triggered_lenses"]
    assert "aidd_discovery_platform_deep" in by_eid["US_AIDD_R01_EXAI"]["triggered_lenses"]
    assert "aidd_enablers_manufacturing_deep" in by_eid["HK_AIDD_G01_WUXIXDC"]["triggered_lenses"]
    assert "aidd_enablers_manufacturing_deep" in by_eid["CN_AIDD_R01_MEDICILON"]["triggered_lenses"]

    # Stress simulation across normal + LLM 5-7 compression confirms clean Green vs Red separation
    sim = simulate_cohort(
        cohort_path=AIDD_BENCH_PATH,
        iqs_root=ROOT,
        scenarios=("normal", "llm_5_7_compressed"),
        output_dir=tmp_path / "aidd_sim",
    )
    assert sim["cohort_size"] == 18
    assert sim["scenarios"]["normal"]["overall"]["v360_composite"]["auc"] == 1.0
    assert sim["scenarios"]["normal"]["alert_filter_confusion"]["compounder_fp_rate"] == 0.0
    assert sim["scenarios"]["llm_5_7_compressed"]["overall"]["v360_composite"]["auc"] == 1.0
    assert sim["scenarios"]["llm_5_7_compressed"]["alert_filter_confusion"]["compounder_fp_rate"] == 0.0
