"""Automated verification for the permanent 174-company Red/Green Adversarial Benchmark system."""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

from iqs_scan.benchmarks import (  # noqa: E402
    DEFAULT_COHORT_PATH,
    compare_scorecards,
    evaluate_live_run,
    load_cohort,
    prepare_live_run,
    simulate_cohort,
    validate_cohort,
)
from iqs_scan.benchmarks.red_green import _OBS_SCHEMA_SQL  # noqa: E402


def test_cohort_v1_validates_all_174_companies_and_balanced_markets():
    # Fast full-cohort structural/spec/subtype/reference-score check for all 174 companies
    res = validate_cohort(cohort_path=DEFAULT_COHORT_PATH, iqs_root=ROOT, route_check=False)
    assert res["valid"] is True
    assert res["total_companies"] == 174
    assert res["by_market_group"] == {
        "CN": {"green": 29, "red": 29},
        "HK": {"green": 29, "red": 29},
        "US": {"green": 29, "red": 29},
    }
    assert len(res["red_categories"]) >= 50
    assert "aerospace_defense" in res["industries_covered"]
    assert "semiconductors" in res["industries_covered"]
    assert "agriculture" in res["industries_covered"]
    assert "bank" in res["types_covered"]
    assert "capital_markets" in res["types_covered"]
    assert "property_developer" in res["types_covered"]
    assert "property_owner" in res["types_covered"]
    assert "holding" in res["types_covered"]
    assert "pre_revenue" in res["types_covered"]

    # Zero duplicate (market, normalized_ticker) across all 174 permanent benchmark companies,
    # and all six tracks (60 compounder + 24 cyclical_turnaround + 18 aidd + 18 ai_knowledge
    # + 18 shareholder_yield + 36 ai_frontier_ecosystem) are permanently present.
    companies = load_cohort(DEFAULT_COHORT_PATH)["companies"]
    norm_keys = [
        (c["market"].upper(), c["ticker"].lstrip("0").upper() if c["market"].upper() == "HK" else c["ticker"].upper())
        for c in companies
    ]
    assert len(norm_keys) == len(set(norm_keys)) == 174
    assert sum(1 for c in companies if c.get("track") == "compounder") == 60
    assert sum(1 for c in companies if c.get("track") == "cyclical_turnaround") == 24
    assert sum(1 for c in companies if c.get("track") == "aidd") == 18
    assert sum(1 for c in companies if c.get("track") == "ai_knowledge") == 18
    assert sum(1 for c in companies if c.get("track") == "shareholder_yield") == 18
    assert sum(1 for c in companies if c.get("track") == "ai_frontier_ecosystem") == 36

    # Also verify real v3.11.0 routing.resolve_route_decision across every company_type + reversal + AIDD + AI knowledge + shareholder yield
    from iqs_scan.benchmarks.red_green import (
        _resolve_benchmark_package_id,
        _route_company,
    )

    pkg_id = _resolve_benchmark_package_id(ROOT)
    by_id = {c["entity_id"]: c for c in companies}
    for eid in (
        "CN_G07_CMB",
        "HK_G02_HKEX",
        "CN_R03_CFLD",
        "HK_R09_BRILLIANCE",
        "US_G03_TDG",
        "CN_CT_G03_MUYUAN",
        "US_CT_R09_KODAK",
        "CN_CT_R04_CQSTEEL",
        "HK_CT_R08_COUNTRYGARDEN",
        "US_AIDD_G01_DHR",
        "US_AIDD_R01_EXAI",
        "HK_AIDD_G01_WUXIXDC",
        "CN_AIDD_R01_MEDICILON",
        "US_AIK_G01_CRWD",
        "US_AIK_R01_CHGG",
        "US_AIK_G03_FICO",
        "HK_AIK_G01_TCOM",
        "CN_AIK_G03_CTI",
        "CN_SHY_G01_NINGHU",
        "CN_SHY_R01_SAIC",
        "HK_SHY_G01_HSBC",
        "HK_SHY_G03_PICC_PC",
        "HK_SHY_R01_NWD",
        "US_SHY_G01_AZO",
        "US_SHY_R01_T",
        "US_AIF_G01_PANW",
        "US_AIF_R01_SSTK",
        "CN_AIF_G01_SIEYUAN",
        "CN_AIF_R04_QIANXIN",
        "HK_AIF_G02_ASMPT",
        "HK_AIF_R02_SENSETIME",
    ):
        dec = _route_company(by_id[eid], package_id=pkg_id, iqs_root=ROOT)
        assert dec["status"] == "resolved"


def test_prepare_live_pass1_and_pass2_enforces_zero_ground_truth_leakage(tmp_path: Path):
    work_dir = tmp_path / "live_bench"
    sample_ids = ["CN_G01_MOUTAI", "CN_R01_KANGMEI", "US_R01_INTEL", "CN_CT_G01_WANHUA", "US_CT_R09_KODAK"]
    p1 = prepare_live_run(
        work_dir,
        cohort_path=DEFAULT_COHORT_PATH,
        iqs_root=ROOT,
        stage="pass1",
        entity_ids=sample_ids,
    )
    assert p1["stage"] == "pass1"
    assert p1["task_count"] == 5
    assert Path(p1["scan_db"]).is_file()
    assert (work_dir / "routing_profiles.json").is_file()

    # Zero leakage check: exported prompt & route files must NEVER contain ground-truth labels/outcomes
    cohort_by_id = {c["entity_id"]: c for c in load_cohort(DEFAULT_COHORT_PATH)["companies"]}
    for eid in sample_ids:
        tdir = work_dir / "tasks_pass1" / eid
        q_raw = (tdir / "questions.json").read_text(encoding="utf-8")
        r_raw = (tdir / "route.json").read_text(encoding="utf-8")
        assert "严格历史截止日回测约束" in q_raw
        outcome = cohort_by_id[eid]["subsequent_outcome"]
        assert outcome not in q_raw and outcome not in r_raw
        assert "reference_scores" not in q_raw and "reference_scores" not in r_raw
        assert cohort_by_id[eid]["as_of"] in r_raw

    # Seed synthetic Pass-1 LLM observations -> verify Pass 2 triggers ONLY relevant lenses
    obs_db = work_dir / "data" / "quick_scan" / "scan_observations.sqlite"
    obs_db.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(obs_db)
    con.executescript(_OBS_SCHEMA_SQL)
    rows = [
        # Kangmei: IQS_12=2 triggers accounting_redflags_deep; IQS_13=3 triggers governance_redflags_deep
        ("o1", "CN_R01_KANGMEI", "SEC_CN_R01_KANGMEI", "IQS_12", "entity", "2018-06-30T12:00:00Z", "2018-06-30", "llm", "test-m", "scored", 2.0, "review_pending", "published", 1, json.dumps({"answer": {"status": "scored", "score": 2, "confidence": "high", "evidence": [{"published_at": "2018-04-30", "url": "https://example.invalid/ok"}]}})),
        ("o2", "CN_R01_KANGMEI", "SEC_CN_R01_KANGMEI", "IQS_13", "entity", "2018-06-30T12:00:00Z", "2018-06-30", "llm", "test-m", "scored", 3.0, "review_pending", "published", 2, json.dumps({"answer": {"status": "scored", "score": 3, "confidence": "high", "evidence": [{"published_at": "2019-05-01", "url": "https://example.invalid/leaked"}]}})),
        # Intel: foundry subtype + cross_border + IQS_22=8 -> semi_foundry_osat_deep + global_expansion_deep + shareholder_yield_asset_deep
        ("o3", "US_R01_INTEL", "SEC_US_R01_INTEL", "IQS_22", "entity", "2020-06-30T12:00:00Z", "2020-06-30", "llm", "test-m", "scored", 8.0, "review_pending", "published", 3, json.dumps({"answer": {"status": "scored", "score": 8, "confidence": "high", "evidence": [{"published_at": "2020-05-15", "url": "https://example.invalid/intc"}]}})),
        # Moutai: baijiu_luxury + ARCH_06=10 -> premium_baijiu_luxury_deep + toll_pricing_deep
        ("o4", "CN_G01_MOUTAI", "SEC_CN_G01_MOUTAI", "ARCH_06", "entity", "2015-06-30T12:00:00Z", "2015-06-30", "llm", "test-m", "scored", 10.0, "review_pending", "published", 4, json.dumps({"answer": {"status": "scored", "score": 10, "confidence": "high", "evidence": [{"published_at": "2015-04-20", "url": "https://example.invalid/mt"}]}})),
        ("o5", "CN_G01_MOUTAI", "SEC_CN_G01_MOUTAI", "IQS_05", "entity", "2015-06-30T12:00:00Z", "2015-06-30", "llm", "test-m", "scored", 10.0, "review_pending", "published", 5, json.dumps({"answer": {"status": "scored", "score": 10, "confidence": "high", "evidence": []}})),
        ("o6", "US_R01_INTEL", "SEC_US_R01_INTEL", "IQS_05", "entity", "2020-06-30T12:00:00Z", "2020-06-30", "llm", "test-m", "scored", 5.0, "review_pending", "published", 6, json.dumps({"answer": {"status": "scored", "score": 5, "confidence": "high", "evidence": []}})),
    ]
    con.executemany("INSERT INTO quick_scan_observation VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
    con.commit()
    con.close()

    p2 = prepare_live_run(
        work_dir,
        cohort_path=DEFAULT_COHORT_PATH,
        iqs_root=ROOT,
        stage="pass2",
        observations_db=obs_db,
        entity_ids=sample_ids,
    )
    by_eid = {t["entity_id"]: t for t in p2["tasks"]}
    assert by_eid["CN_R01_KANGMEI"]["triggered_lenses"] == ["accounting_redflags_deep", "governance_redflags_deep"]
    assert by_eid["CN_R01_KANGMEI"]["question_count"] == 6
    assert by_eid["US_R01_INTEL"]["triggered_lenses"] == [
        "semi_foundry_osat_deep",
        "shareholder_yield_asset_deep",
    ]
    assert by_eid["CN_G01_MOUTAI"]["triggered_lenses"] == [
        "premium_baijiu_luxury_deep",
    ]
    # Cyclical & Declining entities from the merged 24-company reversal track auto-trigger their dedicated lenses!
    assert "cycle_clearing_deep" in by_eid["CN_CT_G01_WANHUA"]["triggered_lenses"]
    assert "turnaround_viability_deep" in by_eid["US_CT_R09_KODAK"]["triggered_lenses"]
    assert (work_dir / "tasks_pass2" / "CN_R01_KANGMEI" / "pass2_lens_questions.json").is_file()

    # Evaluate live run & verify hindsight leakage audit catches Kangmei's 2019-05-01 citation (> 2018-06-30 as_of)
    card = evaluate_live_run(
        obs_db,
        cohort_path=DEFAULT_COHORT_PATH,
        scan_db=work_dir / "data" / "quick_scan" / "scan.sqlite",
        iqs_root=ROOT,
        model_label="unit-test-llm",
        entity_ids=sample_ids,
        output_json=work_dir / "scorecard.json",
        output_md=work_dir / "scorecard.md",
    )
    leak = card["hindsight_leakage_audit"]
    assert leak["leaked_citations"] == 1
    assert leak["leaked_observations"] == 1
    assert leak["leaked_entities"][0]["entity_id"] == "CN_R01_KANGMEI"
    assert (work_dir / "scorecard.md").is_file()


def test_simulate_sample_and_compare_scorecards(tmp_path: Path):
    out_dir = tmp_path / "sim_out"
    res = simulate_cohort(
        cohort_path=DEFAULT_COHORT_PATH,
        iqs_root=ROOT,
        scenarios=("normal", "llm_5_7_compressed"),
        sample_per_group=6,
        output_dir=out_dir,
    )
    assert res["cohort_size"] == 12
    normal = res["scenarios"]["normal"]
    comp = res["scenarios"]["llm_5_7_compressed"]
    assert normal["overall"]["v360_composite"]["auc"] == 1.0
    assert normal["alert_filter_confusion"]["compounder_fp_rate"] == 0.0
    assert normal["hindsight_leakage_audit"]["leaked_citations"] == 0
    assert comp["compression_audit"]["compression_warning"] is True
    assert comp["alert_filter_confusion"]["compounder_fp_rate"] == 0.0

    cmp_res = compare_scorecards(
        [out_dir / "scorecard_normal.json", out_dir / "scorecard_llm_5_7_compressed.json"],
        output_md=out_dir / "head_to_head.md",
    )
    assert cmp_res["count"] == 2
    assert "sim:normal" in cmp_res["markdown"] and "sim:llm_5_7_compressed" in cmp_res["markdown"]
    assert (out_dir / "head_to_head.md").is_file()
