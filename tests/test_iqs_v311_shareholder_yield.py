"""Unit & Adversarial Benchmark tests for invest-quick-scan v3.11.0 Sustainable Shareholder Yield Engine:
- shareholder_yield_asset_deep 1.1.0 with SHYIELD_01..05 (including SHYIELD_04 mid-cycle profit durability
  against melting-ice-cube & peak-cycle traps and SHYIELD_05 3-5Y CapEx controllability & net-of-tax yield)
- Declarative observation triggers for BOTH IQS_22 >= 7.0 (including BANK_06/INSURER_06) AND IQS_14 >= 8.0
  (including HOLDING_04), with zero extra questions when neither threshold fires
- Permanent 18-company Shareholder Yield Red/Green benchmark validation, routing, pass2 trigger check & stress simulation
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
from iqs_scan.workbench import worker_catalog as wc  # noqa: E402

SHY_BENCH_PATH = ROOT / "benchmarks" / "red_green" / "shareholder_yield.v1.json"


def _make_profile(eid: str, ctype: str, industry: str | None, stage: str) -> dict:
    facts = [
        {"module_id": ctype, "confidence": "high", "evidence_type": f"{ctype}_economics"},
        {"module_id": stage, "confidence": "high", "evidence_type": f"lifecycle_{stage}"},
    ]
    if industry:
        facts.append({
            "module_id": industry,
            "confidence": "high",
            "evidence_type": "business_activity",
            "materiality": {"revenue_share": 0.9},
        })
    return {"entity_id": eid, "verified_facts": facts}


def _obs(scores: dict[str, float]) -> dict[str, dict]:
    return {
        qid: {"answer_status": "scored", "reported_score": val, "answered_at": "2026-12-26T00:00:00Z"}
        for qid, val in scores.items()
    }


def test_shareholder_yield_v311_questions_and_declarative_triggers():
    catalog = wc.load_active_question_bank_catalog(ROOT)
    assert catalog is not None
    assert len(catalog["modules"]) >= 80
    sh_mod = catalog["modules"]["shareholder_yield_asset_deep"]
    assert sh_mod["version"] == "2.0.0"
    assert [q["id"] for q in sh_mod["questions"]] == [
        "SHYIELD_01", "SHYIELD_02", "SHYIELD_03", "SHYIELD_04_V4", "SHYIELD_05_V4",
    ]

    op_spec = wc._resolve_entity_profile_spec(
        "E_OP", "p", _make_profile("E_OP", "operating", "utilities", "mature"), catalog
    )
    hold_spec = wc._resolve_entity_profile_spec(
        "E_HOLD", "p", _make_profile("E_HOLD", "holding", None, "mature"), catalog
    )
    bank_spec = wc._resolve_entity_profile_spec(
        "E_BANK", "p", _make_profile("E_BANK", "bank", None, "mature"), catalog
    )

    # IQS_14 >= 8.0 triggers shareholder_yield_asset_deep even when IQS_22 == 6.0 (fairly valued cash cow)
    assert wc.resolve_triggered_lenses(op_spec, _obs({"IQS_14": 8.0, "IQS_22": 6.0}), catalog) == [
        "shareholder_yield_asset_deep"
    ]
    # Construct replacement: HOLDING_04 replaces IQS_14 -> >= 8.0 triggers shareholder_yield_asset_deep
    assert wc.resolve_triggered_lenses(hold_spec, _obs({"HOLDING_04": 8.0, "HOLDING_06": 6.0}), catalog) == [
        "shareholder_yield_asset_deep"
    ]
    # Construct replacement: BANK_06 replaces IQS_22 -> >= 7.0 triggers shareholder_yield_asset_deep
    assert wc.resolve_triggered_lenses(bank_spec, _obs({"BANK_06": 7.0, "IQS_14": 6.0}), catalog) == [
        "shareholder_yield_asset_deep"
    ]
    # Zero overhead when neither IQS_22 >= 7.0 nor IQS_14 >= 8.0 fires
    assert wc.resolve_triggered_lenses(op_spec, _obs({"IQS_14": 7.0, "IQS_22": 6.0}), catalog) == []


def test_shareholder_yield_18_company_benchmark_validates_routes_and_separates_traps(tmp_path: Path):
    val = validate_cohort(cohort_path=SHY_BENCH_PATH, iqs_root=ROOT, route_check=True)
    assert val["valid"] is True
    assert val["total_companies"] == 18
    assert val["by_market_group"] == {
        "CN": {"green": 3, "red": 3},
        "HK": {"green": 3, "red": 3},
        "US": {"green": 3, "red": 3},
    }

    work_dir = tmp_path / "shy_live"
    sample = ["CN_SHY_G01_NINGHU", "CN_SHY_R01_SAIC", "HK_SHY_G01_HSBC", "HK_SHY_R01_NWD", "US_SHY_G01_AZO"]
    prepare_live_run(work_dir, cohort_path=SHY_BENCH_PATH, iqs_root=ROOT, stage="pass1", entity_ids=sample)
    obs_db = work_dir / "data" / "quick_scan" / "scan_observations.sqlite"
    obs_db.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(obs_db)
    con.executescript(_OBS_SCHEMA_SQL)
    import json
    def _p(score: float) -> str:
        return json.dumps({"answer": {"status": "scored", "score": score, "confidence": "high", "evidence": []}})
    rows = [
        ("s1", "CN_SHY_G01_NINGHU", "SEC_CN_SHY_G01_NINGHU", "IQS_14", "entity", "2020-06-30T12:00:00Z", "2020-06-30", "llm", "m", "scored", 9.0, "review_pending", "published", 1, _p(9)),
        ("s2", "HK_SHY_G01_HSBC", "SEC_HK_SHY_G01_HSBC", "BANK_06", "entity", "2022-06-30T12:00:00Z", "2022-06-30", "llm", "m", "scored", 8.0, "review_pending", "published", 2, _p(8)),
        ("s3", "US_SHY_G01_AZO", "SEC_US_SHY_G01_AZO", "IQS_14", "entity", "2018-06-30T12:00:00Z", "2018-06-30", "llm", "m", "scored", 10.0, "review_pending", "published", 3, _p(10)),
        ("s4", "CN_SHY_R01_SAIC", "SEC_CN_SHY_R01_SAIC", "IQS_22", "entity", "2020-06-30T12:00:00Z", "2020-06-30", "llm", "m", "scored", 7.0, "review_pending", "published", 4, _p(7)),
        ("s5", "HK_SHY_R01_NWD", "SEC_HK_SHY_R01_NWD", "PROPERTY_DEVELOPER_01", "entity", "2022-06-30T12:00:00Z", "2022-06-30", "llm", "m", "scored", 3.0, "review_pending", "published", 5, _p(3)),
    ]
    con.executemany("INSERT INTO quick_scan_observation VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
    con.commit()
    con.close()
    p2 = prepare_live_run(
        work_dir, cohort_path=SHY_BENCH_PATH, iqs_root=ROOT,
        stage="pass2", observations_db=obs_db, entity_ids=sample,
    )
    by_eid = {t["entity_id"]: t for t in p2["tasks"]}
    assert "shareholder_yield_asset_deep" in by_eid["CN_SHY_G01_NINGHU"]["triggered_lenses"]
    assert "shareholder_yield_asset_deep" in by_eid["HK_SHY_G01_HSBC"]["triggered_lenses"]
    assert "shareholder_yield_asset_deep" in by_eid["US_SHY_G01_AZO"]["triggered_lenses"]
    assert "shareholder_yield_asset_deep" in by_eid["CN_SHY_R01_SAIC"]["triggered_lenses"]
    assert "solvency_stress_deep" in by_eid["HK_SHY_R01_NWD"]["triggered_lenses"]
    assert "turnaround_viability_deep" in by_eid["HK_SHY_R01_NWD"]["triggered_lenses"]

    sim = simulate_cohort(
        cohort_path=SHY_BENCH_PATH,
        iqs_root=ROOT,
        scenarios=("normal", "llm_5_7_compressed"),
        output_dir=tmp_path / "shy_sim",
    )
    assert sim["cohort_size"] == 18
    assert sim["scenarios"]["normal"]["overall"]["v360_composite"]["auc"] == 1.0
    assert sim["scenarios"]["normal"]["alert_filter_confusion"]["compounder_fp_rate"] == 0.0
    assert sim["scenarios"]["llm_5_7_compressed"]["overall"]["v360_composite"]["auc"] == 1.0
    assert sim["scenarios"]["llm_5_7_compressed"]["alert_filter_confusion"]["compounder_fp_rate"] == 0.0
