"""Unit & Adversarial Benchmark tests for invest-quick-scan v3.7.0 Dual-Track Reversal Engine:
- Declarative module_lenses / overlay_lenses triggers for cycle_clearing_deep & turnaround_viability_deep
- Zero extra lens burden for steady non-cyclical white horses
- Three anti-falling-knife gates (structural_disruption, equity_wipeout_or_veto, chronic_trough_or_bleeding)
- Leaderboard sorting/filtering by reversal_score & reversal_status + Company Answers exposure
- 24-company CN/HK/US Cyclical-Bottom & Turnaround Red/Green adversarial backtest
"""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

from iqs_scan.benchmarks import red_green as rg  # noqa: E402
from iqs_scan.workbench import dashboard_iqs_insights as ins  # noqa: E402
from iqs_scan.workbench import worker_catalog as wc  # noqa: E402


def _seed_reversal_workspace(tmp_path: Path) -> tuple[dict, sqlite3.Connection]:
    ws = tmp_path / "ws"
    qdir = ws / "data" / "quick_scan"
    qdir.mkdir(parents=True)
    state = tmp_path / "state"
    state.mkdir()

    scan_db = qdir / "scan.sqlite"
    obs_db = qdir / "scan_observations.sqlite"
    con_s = sqlite3.connect(scan_db)
    con_s.executescript(
        """
        CREATE TABLE quick_scan_entity (entity_id TEXT PRIMARY KEY, canonical_name TEXT, incorporation_country TEXT, identity_state TEXT);
        CREATE TABLE quick_scan_security (security_id TEXT PRIMARY KEY, entity_id TEXT, market TEXT, exchange TEXT, ticker TEXT, currency TEXT, listing_status TEXT);
        CREATE TABLE quick_scan_member (universe_id TEXT, entity_id TEXT, membership_status TEXT, priority INTEGER);
        """
    )
    entities = [
        ("ENT_STEADY", "Steady Compounder", "CN", "SSE", "600001"),
        ("ENT_GOOD_CYC", "Left-End Cyclical Bottom", "HK", "HKEX", "00883"),
        ("ENT_KODAK", "Disrupted Film Trap", "US", "NYSE", "EKDKQ"),
        ("ENT_ZOMBIE", "Chronic Zombie Trough", "CN", "SSE", "688223"),
        ("ENT_WIPEOUT", "Equity Wipeout Turnaround", "CN", "SSE", "600221"),
    ]
    for idx, (eid, name, mkt, ex, tkr) in enumerate(entities, 1):
        con_s.execute("INSERT INTO quick_scan_entity VALUES (?, ?, ?, 'active')", (eid, name, mkt))
        con_s.execute("INSERT INTO quick_scan_security VALUES (?, ?, ?, ?, ?, 'CNY', 'active')", (f"SEC_{eid}", eid, mkt, ex, tkr))
        con_s.execute("INSERT INTO quick_scan_member VALUES ('UNI_V37', ?, 'active', ?)", (eid, idx))
    con_s.commit()
    con_s.close()

    con_o = sqlite3.connect(obs_db)
    con_o.executescript(
        """
        CREATE TABLE quick_scan_observation (
            observation_id TEXT PRIMARY KEY, entity_id TEXT, security_id TEXT, question_id TEXT,
            scope TEXT, observed_at TEXT, information_cutoff TEXT, provider TEXT, model_resolved TEXT,
            answer_status TEXT, reported_score REAL, qualification_status TEXT, publication_status TEXT,
            import_sequence INTEGER, payload_json TEXT
        );
        """
    )

    def _fact(eid: str, mid: str, ev: str) -> dict:
        return {
            "module_id": mid,
            "confidence": "high",
            "evidence_type": ev,
            "rationale": f"{eid} {mid}",
            "sources": [{"title": "src", "url": "https://example.invalid", "published_at": "2026-12-25", "entity_id": eid, "claim": mid}],
        }

    cfg = {
        "workspace_root": str(ws),
        "state_root": str(state),
        "universe_id": "UNI_V37",
        "prepare": {
            "routing_profiles": {
                "p1": {"entity_id": "ENT_STEADY", "verified_facts": [_fact("ENT_STEADY", "operating", "operating_economics"), _fact("ENT_STEADY", "consumer", "business_activity"), _fact("ENT_STEADY", "mature", "lifecycle_mature")]},
                "p2": {"entity_id": "ENT_GOOD_CYC", "verified_facts": [_fact("ENT_GOOD_CYC", "operating", "operating_economics"), _fact("ENT_GOOD_CYC", "resources", "business_activity"), _fact("ENT_GOOD_CYC", "mature", "lifecycle_mature"), _fact("ENT_GOOD_CYC", "cyclical", "business_cycle")]},
                "p3": {"entity_id": "ENT_KODAK", "verified_facts": [_fact("ENT_KODAK", "operating", "operating_economics"), _fact("ENT_KODAK", "hardware", "business_activity"), _fact("ENT_KODAK", "declining", "lifecycle_declining")]},
                "p4": {"entity_id": "ENT_ZOMBIE", "verified_facts": [_fact("ENT_ZOMBIE", "operating", "operating_economics"), _fact("ENT_ZOMBIE", "energy_transition", "business_activity"), _fact("ENT_ZOMBIE", "mature", "lifecycle_mature"), _fact("ENT_ZOMBIE", "cyclical", "business_cycle")]},
                "p5": {"entity_id": "ENT_WIPEOUT", "verified_facts": [_fact("ENT_WIPEOUT", "operating", "operating_economics"), _fact("ENT_WIPEOUT", "transport", "business_activity"), _fact("ENT_WIPEOUT", "turnaround", "lifecycle_turnaround"), _fact("ENT_WIPEOUT", "distressed", "default")]},
            }
        },
    }
    return cfg, con_o


def _insert_scores(con_o: sqlite3.Connection, eid: str, scores: dict[str, float], seq_start: int) -> int:
    seq = seq_start
    for qid, val in scores.items():
        seq += 1
        payload = json.dumps({"answer": {"status": "scored", "score": int(val), "confidence": "high", "trend": "stable", "summary": qid, "evidence": []}})
        con_o.execute(
            "INSERT INTO quick_scan_observation VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
            (f"o_{seq}", eid, f"SEC_{eid}", qid, "entity", "2026-12-25T08:00:00Z", "2026-12-25", "test", "test-model", "scored", val, "review_pending", "published", seq, payload),
        )
    con_o.commit()
    return seq


def test_declarative_module_lenses_trigger_only_on_cyclical_and_turnaround(tmp_path: Path):
    cfg, con_o = _seed_reversal_workspace(tmp_path)
    con_o.close()
    catalog = wc.load_active_question_bank_catalog(ROOT)
    assert catalog is not None
    profiles = cfg["prepare"]["routing_profiles"]

    steady_spec = wc._resolve_entity_profile_spec("ENT_STEADY", "p1", profiles["p1"], catalog)
    cyc_spec = wc._resolve_entity_profile_spec("ENT_GOOD_CYC", "p2", profiles["p2"], catalog)
    dec_spec = wc._resolve_entity_profile_spec("ENT_KODAK", "p3", profiles["p3"], catalog)
    turn_spec = wc._resolve_entity_profile_spec("ENT_WIPEOUT", "p5", profiles["p5"], catalog)

    # Non-cyclical mature white horse gets ZERO reversal lenses!
    assert wc.resolve_triggered_lenses(steady_spec, {}, catalog) == []
    # Cyclical gets cycle_clearing_deep automatically!
    assert "cycle_clearing_deep" in wc.resolve_triggered_lenses(cyc_spec, {}, catalog)
    assert "turnaround_viability_deep" not in wc.resolve_triggered_lenses(cyc_spec, {}, catalog)
    # Declining & Turnaround/Distressed get turnaround_viability_deep automatically!
    assert "turnaround_viability_deep" in wc.resolve_triggered_lenses(dec_spec, {}, catalog)
    assert "turnaround_viability_deep" in wc.resolve_triggered_lenses(turn_spec, {}, catalog)


def test_reversal_score_three_anti_falling_knife_gates_and_leaderboard_filters(tmp_path: Path):
    cfg, con_o = _seed_reversal_workspace(tmp_path)
    seq = 0
    # 1. Steady expensive compounder (IQS_22=5, not cyclical/turnaround) -> reversal_status=not_applicable
    seq = _insert_scores(con_o, "ENT_STEADY", {
        "IQS_01": 9, "IQS_05": 9, "IQS_10": 9, "IQS_12": 9, "IQS_13": 9, "IQS_16": 9, "IQS_18": 9,
        "IQS_22": 5, "IQS_23": 7, "IQS_24": 7, "EXP_02": 7,
    }, seq)
    # 2. Genuine left-end cyclical bottom with ugly trough trailing ROE (IQS_10=4) -> eligible, HIGH reversal_score!
    seq = _insert_scores(con_o, "ENT_GOOD_CYC", {
        "IQS_01": 7, "IQS_05": 8, "IQS_10": 4, "IQS_12": 9, "IQS_13": 8, "IQS_14": 8, "IQS_16": 9, "IQS_18": 8,
        "IQS_22": 9, "IQS_23": 9, "IQS_24": 8, "EXP_01": 8, "EXP_02": 8, "EXP_03": 8, "EXP_04": 8,
        "CYCCLR_01": 9, "CYCCLR_02": 9, "CYCCLR_03": 9,
    }, seq)
    # 3. Kodak optical-cheap structural disruption trap (IQS_22=9, IQS_18=1, TURNVIA_01=1) -> BLOCKED & capped <= 3.5!
    seq = _insert_scores(con_o, "ENT_KODAK", {
        "IQS_01": 3, "IQS_05": 2, "IQS_10": 4, "IQS_12": 7, "IQS_13": 6, "IQS_16": 7, "IQS_18": 1,
        "IQS_22": 9, "IQS_23": 5, "IQS_24": 4, "EXP_02": 2,
        "TURNVIA_01": 1, "TURNVIA_02": 2, "TURNVIA_03": 4,
    }, seq)
    # 4. Chronic zombie overcapacity (demand intact CYCCLR_01=7, no core veto, but CYCCLR_02=2 not clearing!) -> PREMATURE & capped <= 4.8!
    seq = _insert_scores(con_o, "ENT_ZOMBIE", {
        "IQS_01": 6, "IQS_05": 5, "IQS_10": 3, "IQS_12": 6, "IQS_13": 6, "IQS_16": 6, "IQS_18": 7,
        "IQS_22": 8, "IQS_23": 6, "IQS_24": 6, "EXP_02": 4,
        "CYCCLR_01": 7, "CYCCLR_02": 2, "CYCCLR_03": 5,
    }, seq)
    # 5. Equity wipeout turnaround (industry intact, but TURNVIA_03=2 wipes out minority equity!) -> BLOCKED & capped <= 3.8!
    seq = _insert_scores(con_o, "ENT_WIPEOUT", {
        "IQS_01": 6, "IQS_05": 6, "IQS_10": 4, "IQS_12": 6, "IQS_13": 5, "IQS_16": 5, "IQS_18": 8,
        "IQS_22": 8, "IQS_23": 6, "IQS_24": 6, "EXP_02": 6,
        "TURNVIA_01": 8, "TURNVIA_02": 6, "TURNVIA_03": 2,
    }, seq)
    con_o.close()

    lb = ins.read_leaderboard(cfg, iqs_root=ROOT, sort_by="reversal_score", sort_dir="desc")
    by_id = {row["entity_id"]: row for row in lb["items"]}

    assert by_id["ENT_STEADY"]["reversal_status"] == "not_applicable"
    assert by_id["ENT_STEADY"]["reversal_score"] is None

    # Good cyclical bottom wins #1 on reversal_score despite low trough IQS_10=4!
    assert lb["items"][0]["entity_id"] == "ENT_GOOD_CYC"
    assert by_id["ENT_GOOD_CYC"]["reversal_status"] == "eligible"
    assert by_id["ENT_GOOD_CYC"]["reversal_score"] >= 8.0

    # Kodak structural disruption blocked & capped <= 3.5 even with optical IQS_22=9!
    assert by_id["ENT_KODAK"]["reversal_status"] == "blocked"
    assert by_id["ENT_KODAK"]["reversal_score"] <= 3.5
    assert any(f["code"] == "structural_disruption" for f in by_id["ENT_KODAK"]["reversal_flags"])

    # Zombie overcapacity capped <= 4.8 as premature!
    assert by_id["ENT_ZOMBIE"]["reversal_status"] == "premature"
    assert by_id["ENT_ZOMBIE"]["reversal_score"] <= 4.8
    assert any(f["code"] == "chronic_trough_or_bleeding" for f in by_id["ENT_ZOMBIE"]["reversal_flags"])

    # Minority equity wipeout blocked & capped <= 3.8!
    assert by_id["ENT_WIPEOUT"]["reversal_status"] == "blocked"
    assert by_id["ENT_WIPEOUT"]["reversal_score"] <= 3.8
    assert any(f["code"] == "equity_wipeout_or_veto" for f in by_id["ENT_WIPEOUT"]["reversal_flags"])

    # Leaderboard filtering by reversal_status & min_reversal_score
    only_eligible = ins.read_leaderboard(cfg, iqs_root=ROOT, reversal_status="eligible", min_reversal_score=7.0)
    assert [r["entity_id"] for r in only_eligible["items"]] == ["ENT_GOOD_CYC"]

    only_blocked = ins.read_leaderboard(cfg, iqs_root=ROOT, reversal_status="blocked")
    assert {r["entity_id"] for r in only_blocked["items"]} == {"ENT_KODAK", "ENT_WIPEOUT"}

    # Company answers detail exposes reversal_score/status/flags cleanly
    ans_kodak = ins.read_company_answers(cfg, "ENT_KODAK", iqs_root=ROOT)
    assert ans_kodak["reversal_status"] == "blocked"
    assert ans_kodak["reversal_score"] <= 3.5
    assert any(a["module_id"] == "turnaround_viability_deep" and a["category"] == "reversal" for a in ans_kodak["lens_alerts"])


def test_cyclical_turnaround_24_company_adversarial_cohort_passes_perfectly():
    cohort_path = ROOT / "benchmarks" / "red_green" / "cyclical_turnaround.v1.json"
    val = rg.validate_cohort(cohort_path=cohort_path, iqs_root=ROOT, route_check=False)
    assert val["valid"] is True
    assert val["total_companies"] == 24
    assert val["by_market_group"] == {"CN": {"green": 4, "red": 4}, "HK": {"green": 4, "red": 4}, "US": {"green": 4, "red": 4}}

    sim = rg.simulate_cohort(
        cohort_path=cohort_path,
        iqs_root=ROOT,
        scenarios=("normal", "optical_trap_illusion", "llm_5_7_compressed"),
    )
    for sc_name in ("normal", "optical_trap_illusion"):
        sc = sim["scenarios"][sc_name]
        assert sc["overall"]["reversal_score"]["auc"] == 1.0
        assert sc["reversal_gate_confusion"]["trap_block_rate"] == 1.0
        assert sc["reversal_gate_confusion"]["winner_pass_rate"] == 1.0
    comp = sim["scenarios"]["llm_5_7_compressed"]
    assert comp["overall"]["reversal_score"]["auc"] == 1.0
    assert comp["reversal_gate_confusion"]["winner_pass_rate"] == 1.0
    assert comp["reversal_gate_confusion"]["trap_block_rate"] >= 0.75
