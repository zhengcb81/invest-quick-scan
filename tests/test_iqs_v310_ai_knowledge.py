"""Unit & Adversarial Benchmark tests for invest-quick-scan v3.10.0 AI Software & Knowledge Services Engine:
- Declarative subtype_lenses triggers for ai_software_moat_deep & ai_knowledge_intermediary_deep
- Zero extra questions for unrelated industries
- Permanent 18-company AI Software & Knowledge Services Red/Green benchmark validation & stress simulation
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

AIK_BENCH_PATH = ROOT / "benchmarks" / "red_green" / "ai_knowledge.v1.json"


def _make_profile(eid: str, ctype: str, industry: str | None, stage: str, subtype: str | None) -> dict:
    facts = [
        {"module_id": ctype, "confidence": "high", "evidence_type": f"{ctype}_economics"},
        {"module_id": stage, "confidence": "high", "evidence_type": f"lifecycle_{stage}"},
    ]
    if industry:
        facts.append({"module_id": industry, "confidence": "high", "evidence_type": "business_activity", "materiality": {"revenue_share": 0.9}})
    entry = {"entity_id": eid, "verified_facts": facts}
    if subtype:
        entry["business_subtype"] = subtype
    return entry


def test_ai_software_and_knowledge_declarative_triggers_and_zero_overhead():
    catalog = wc.load_active_question_bank_catalog(ROOT)
    assert catalog is not None
    assert len(catalog["modules"]) >= 80
    assert [q["id"] for q in catalog["modules"]["ai_software_moat_deep"]["questions"]] == [
        "AISOFT_01_V4", "AISOFT_02_V4", "AISOFT_03_V4", "AISOFT_04_V4", "AISOFT_05_V4",
    ]
    assert [q["id"] for q in catalog["modules"]["ai_knowledge_intermediary_deep"]["questions"]] == [
        "AIKNOW_01_V4", "AIKNOW_02_V4", "AIKNOW_03_V4", "AIKNOW_04_V4", "AIKNOW_05_V4",
    ]

    # Software subtypes -> ai_software_moat_deep
    for sub in ("enterprise_saas", "cyber_data_rails", "vertical_ai_app"):
        spec = wc._resolve_entity_profile_spec(
            f"E_{sub}", "p", _make_profile(f"E_{sub}", "operating", "software", "scaling", sub), catalog
        )
        lenses = wc.resolve_triggered_lenses(spec, {}, catalog)
        assert "ai_software_moat_deep" in lenses
        assert "ai_knowledge_intermediary_deep" not in lenses

    # Knowledge & intermediary subtypes -> ai_knowledge_intermediary_deep
    for eid, ctype, ind, sub, extra_exch in (
        ("E_LEGAL", "operating", "professional_services", "legal_reg_data", False),
        ("E_TIC", "operating", "professional_services", "tic_certification", False),
        ("E_BPO", "operating", "professional_services", "consulting_bpo_staffing", False),
        ("E_MKT", "operating", "internet", "intermediary_marketplace", False),
        ("E_RATE", "capital_markets", None, "ratings_index_broker", True),
    ):
        spec = wc._resolve_entity_profile_spec(eid, "p", _make_profile(eid, ctype, ind, "mature", sub), catalog)
        lenses = wc.resolve_triggered_lenses(spec, {}, catalog)
        assert "ai_knowledge_intermediary_deep" in lenses
        assert "ai_software_moat_deep" not in lenses
        if extra_exch:
            assert "exchange_data_infra_deep" in lenses

    # Unrelated consumer company gets ZERO AI software/knowledge lenses
    non_spec = wc._resolve_entity_profile_spec(
        "E_NON", "p", _make_profile("E_NON", "operating", "consumer", "mature", "baijiu_luxury"), catalog
    )
    non_lenses = wc.resolve_triggered_lenses(non_spec, {}, catalog)
    assert "ai_software_moat_deep" not in non_lenses
    assert "ai_knowledge_intermediary_deep" not in non_lenses

    assert "ai_software_moat_deep" in ins.LENS_ALERT_LABELS
    assert "ai_knowledge_intermediary_deep" in ins.LENS_ALERT_LABELS
    assert wc._VOLATILE_MODULE_TTL_HOURS["ai_software_moat_deep"] == 2160
    assert wc._VOLATILE_MODULE_TTL_HOURS["ai_knowledge_intermediary_deep"] == 2160


def test_ai_knowledge_18_company_benchmark_validates_routes_and_separates_traps(tmp_path: Path):
    val = validate_cohort(cohort_path=AIK_BENCH_PATH, iqs_root=ROOT, route_check=True)
    assert val["valid"] is True
    assert val["total_companies"] == 18
    assert val["by_market_group"] == {
        "CN": {"green": 3, "red": 3},
        "HK": {"green": 3, "red": 3},
        "US": {"green": 3, "red": 3},
    }

    work_dir = tmp_path / "aik_live"
    sample = ["US_AIK_G01_CRWD", "US_AIK_R01_CHGG", "HK_AIK_G01_TCOM", "CN_AIK_R01_YONYOU"]
    prepare_live_run(work_dir, cohort_path=AIK_BENCH_PATH, iqs_root=ROOT, stage="pass1", entity_ids=sample)
    obs_db = work_dir / "data" / "quick_scan" / "scan_observations.sqlite"
    obs_db.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(obs_db)
    con.executescript(_OBS_SCHEMA_SQL)
    con.commit()
    con.close()
    p2 = prepare_live_run(
        work_dir, cohort_path=AIK_BENCH_PATH, iqs_root=ROOT,
        stage="pass2", observations_db=obs_db, entity_ids=sample,
    )
    by_eid = {t["entity_id"]: t for t in p2["tasks"]}
    assert "ai_software_moat_deep" in by_eid["US_AIK_G01_CRWD"]["triggered_lenses"]
    assert "ai_knowledge_intermediary_deep" in by_eid["US_AIK_R01_CHGG"]["triggered_lenses"]
    assert "ai_knowledge_intermediary_deep" in by_eid["HK_AIK_G01_TCOM"]["triggered_lenses"]
    assert "ai_software_moat_deep" in by_eid["CN_AIK_R01_YONYOU"]["triggered_lenses"]

    sim = simulate_cohort(
        cohort_path=AIK_BENCH_PATH,
        iqs_root=ROOT,
        scenarios=("normal", "llm_5_7_compressed"),
        output_dir=tmp_path / "aik_sim",
    )
    assert sim["cohort_size"] == 18
    assert sim["scenarios"]["normal"]["overall"]["v360_composite"]["auc"] == 1.0
    assert sim["scenarios"]["normal"]["alert_filter_confusion"]["compounder_fp_rate"] == 0.0
    assert sim["scenarios"]["llm_5_7_compressed"]["overall"]["v360_composite"]["auc"] == 1.0
    assert sim["scenarios"]["llm_5_7_compressed"]["alert_filter_confusion"]["compounder_fp_rate"] == 0.0
