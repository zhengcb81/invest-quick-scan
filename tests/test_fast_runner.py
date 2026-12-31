"""Unit & end-to-end offline tests for the direct concurrent fast runner."""
from __future__ import annotations

import json
import sqlite3
import sys
import threading
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

from iqs_scan.workbench import background_worker as bw  # noqa: E402
from iqs_scan.workbench import fast_runner as fr  # noqa: E402
from iqs_scan.workbench.dashboard_iqs_insights import (  # noqa: E402
    read_background_monitor,
    read_company_answers,
    read_leaderboard,
)


def _seed_workspace(ws: Path, entities: list[tuple[str, str, str]]) -> Path:
    db_dir = ws / "data" / "quick_scan"
    db_dir.mkdir(parents=True, exist_ok=True)
    scan_db = db_dir / "scan.sqlite"
    con = sqlite3.connect(scan_db)
    try:
        con.executescript(
            """
            CREATE TABLE quick_scan_universe (
                universe_id TEXT PRIMARY KEY,
                name TEXT NOT NULL
            );
            CREATE TABLE quick_scan_entity (
                entity_id TEXT PRIMARY KEY,
                identity_schema_version TEXT NOT NULL,
                identity_state TEXT NOT NULL,
                identity_revision INTEGER NOT NULL,
                canonical_name TEXT NOT NULL,
                incorporation_country TEXT NOT NULL,
                scope_attestation_id TEXT NOT NULL
            );
            CREATE TABLE quick_scan_member (
                universe_id TEXT NOT NULL,
                entity_id TEXT NOT NULL,
                membership_status TEXT NOT NULL,
                priority INTEGER NOT NULL DEFAULT 100
            );
            CREATE TABLE quick_scan_security (
                security_id TEXT PRIMARY KEY,
                entity_id TEXT NOT NULL,
                market TEXT NOT NULL,
                exchange_raw TEXT NOT NULL,
                exchange TEXT NOT NULL,
                ticker TEXT NOT NULL,
                currency TEXT NOT NULL,
                security_type TEXT NOT NULL,
                listing_status TEXT NOT NULL
            );
            """
        )
        con.execute("INSERT INTO quick_scan_universe VALUES ('UNI_FAST', 'Fast Test Pool')")
        for eid, name, ticker in entities:
            con.execute(
                "INSERT INTO quick_scan_entity VALUES (?, '2.0.0', 'verified', 1, ?, 'CN', 'ATT_1')",
                (eid, name),
            )
            con.execute("INSERT INTO quick_scan_member VALUES ('UNI_FAST', ?, 'active', 100)", (eid,))
            con.execute(
                "INSERT INTO quick_scan_security VALUES (?, ?, 'CN', 'SSE', 'XSHG', ?, 'CNY', 'ordinary', 'active')",
                (f"SEC_{eid}", eid, ticker),
            )
        con.commit()
    finally:
        con.close()
    return scan_db


def test_fast_budget_ledger_enforces_daily_cap_and_reconciles_stale(tmp_path: Path):
    work_db = tmp_path / "work.sqlite"
    now = [1798740000.0]
    ledger = fr.FastBudgetLedger(
        work_db,
        daily_cap_micros=1_500,
        policy_id="pol_test",
        policy_version="v1",
        zero_cost_models=frozenset({("glm", "glm-5.4")}),
        now_epoch_fn=lambda: now[0],
    )
    a1 = ledger.begin_attempt(
        route_id="deepseek-search-primary",
        provider="deepseek_search",
        model_requested="external_retrieval_v1",
        quota_group="deepseek_tools_search",
        reserved_cost_micros=700,
        pricing_ref="test",
        is_zero_cost=False,
    )
    ledger.settle_attempt(a1, http_status_code=200, actual_cost_micros=700, cost_source_ref="test")

    # Zero-cost GLM call is always admitted while under cap and adds 0 to settled USD.
    g1 = ledger.begin_attempt(
        route_id="glm-54-secondary",
        provider="glm",
        model_requested="glm-5.4",
        quota_group="glm-coding",
        reserved_cost_micros=1,
        pricing_ref="glm-zero",
        is_zero_cost=True,
    )
    ledger.settle_attempt(g1, http_status_code=200, actual_cost_micros=0, cost_source_ref="glm-zero")

    a2 = ledger.begin_attempt(
        route_id="deepseek-search-primary",
        provider="deepseek_search",
        model_requested="external_retrieval_v1",
        quota_group="deepseek_tools_search",
        reserved_cost_micros=700,
        pricing_ref="test",
        is_zero_cost=False,
    )
    # 700 settled + 700 reserved = 1400; another 700 would exceed 1500 -> DailyBudgetCapError!
    with pytest.raises(fr.DailyBudgetCapError):
        ledger.begin_attempt(
            route_id="deepseek-search-primary",
            provider="deepseek_search",
            model_requested="external_retrieval_v1",
            quota_group="deepseek_tools_search",
            reserved_cost_micros=700,
            pricing_ref="test",
            is_zero_cost=False,
        )

    # Simulate crash & stale reconciliation after 400s
    now[0] += 400.0
    healed = ledger.reconcile_stale_fast_attempts(max_age_seconds=360.0)
    assert healed == 1
    settled, reserved = ledger.today_spend_breakdown()
    assert settled == 700
    assert reserved == 0
    assert a2.startswith("FAST_")


def test_extract_and_normalize_handles_think_tags_fences_and_long_summary():
    long_summary = "深度分析：" + ("竞争壁垒稳固且现金流充沛。" * 600)  # > 7000 chars (R7 must allow!)
    raw = (
        "<think>internal chain of thought</think>\n```json\n"
        + json.dumps(
            {
                "question_id": "IQS_01",
                "response_kind": "score",
                "status": "scored",
                "score": 8,
                "summary": long_summary,
                "confidence": "high",
                "evidence": [
                    {
                        "id": "E1",
                        "title": "Annual Report",
                        "url": "https://www.cninfo.com.cn/doc/123",
                        "published_at": "2026-10-30",
                        "claim": "ROIC > 20%",
                    }
                ],
            },
            ensure_ascii=False,
        )
        + "\n```"
    )
    parsed = fr._extract_json_object(raw)
    assert parsed is not None
    norm = fr._normalize_standard_answer(
        parsed,
        question_id="IQS_01",
        response_kind="score",
        search_entries=[],
    )
    assert norm is not None
    assert norm["status"] == "scored"
    assert norm["score"] == 8
    assert len(norm["summary"]) > 7000
    assert norm["evidence"][0]["url"] == "https://www.cninfo.com.cn/doc/123"


def test_run_iqs_fast_tick_saturates_4_slots_and_feeds_dashboard(tmp_path: Path):
    ws = tmp_path / "ws"
    state_root = tmp_path / "state"
    rt_dir = tmp_path / "runtime"
    rt_dir.mkdir(parents=True)
    _seed_workspace(ws, [("ENT_FAST_A", "快跑测试A", "600001")])

    cfg_path = tmp_path / "dashboard.local.json"
    cfg_path.write_text(
        json.dumps(
            {
                "schema_version": "1.0.0",
                "workspace_root": str(ws),
                "workspace_kind": "isolated_research",
                "workspace_label": "fast-test",
                "state_root": str(state_root),
                "runtime_dir": str(rt_dir),
                "universe_id": "UNI_FAST",
                "execution_bundles": {},
                "import_bundles": {},
                "prepare": {"runtime_dir": str(rt_dir)},
                "batch": {"max_concurrency": 1},
                "timeout_seconds": 30,
            }
        ),
        encoding="utf-8",
    )

    # Create a real scan_observations.sqlite using simple ingest_fn that mirrors StockWiki schema
    obs_db = ws / "data" / "quick_scan" / "scan_observations.sqlite"
    con = sqlite3.connect(obs_db)
    con.executescript(
        """
        CREATE TABLE quick_scan_observation (
            observation_id TEXT PRIMARY KEY,
            entity_id TEXT NOT NULL,
            security_id TEXT,
            listing_id TEXT,
            segment_id TEXT,
            source_binding_ref TEXT,
            identity_revision INTEGER,
            analysis_subject_id TEXT,
            analysis_subject_revision INTEGER,
            primary_issuer_id TEXT,
            field_id TEXT NOT NULL,
            question_id TEXT NOT NULL,
            scope TEXT NOT NULL,
            observed_at TEXT NOT NULL,
            information_cutoff TEXT NOT NULL,
            payload_sha256 TEXT NOT NULL,
            item_id TEXT NOT NULL,
            package_id TEXT NOT NULL,
            exec_key TEXT NOT NULL UNIQUE,
            provider TEXT,
            model_resolved TEXT,
            answer_status TEXT NOT NULL,
            reported_score INTEGER,
            qualification_status TEXT NOT NULL,
            publication_status TEXT NOT NULL,
            import_sequence INTEGER NOT NULL,
            imported_at TEXT NOT NULL,
            payload_json TEXT NOT NULL
        );
        """
    )
    con.commit()
    con.close()

    barrier = threading.Barrier(4, timeout=5.0)
    barrier_passed = {"ok": False}
    lock = threading.Lock()
    seq = [0]

    def _fake_search(query, *, cutoff_date, today_date):
        return (
            200,
            [
                {
                    "title": "Official Disclosure",
                    "url": "https://www.cninfo.com.cn/disclosure/1",
                    "published_at": "2026-10-30",
                    "publisher": "cninfo",
                    "snippet": "Strong competitive moat and 30% ROE.",
                }
            ],
            1,
        )

    def _fake_llm(*, provider, model, system_prompt, user_prompt):
        if not barrier_passed["ok"]:
            try:
                barrier.wait()
                barrier_passed["ok"] = True
            except threading.BrokenBarrierError:
                pass
        qid = "IQS_01"
        for line in user_prompt.splitlines():
            if line.startswith("[") and "]" in line:
                qid = line[1 : line.index("]")]
                break
        body = json.dumps(
            {
                "question_id": qid,
                "response_kind": "score",
                "status": "scored",
                "score": 8,
                "summary": f"Grounded answer for {qid}",
                "information_as_of": "2026-12-31",
                "period_start": "2026-01-01",
                "period_end": "2026-09-30",
                "basis": "current",
                "trend": "improving",
                "confidence": "high",
                "metrics": [],
                "items": [],
                "evidence": [
                    {
                        "id": "E1",
                        "title": "Official Disclosure",
                        "url": "https://www.cninfo.com.cn/disclosure/1",
                        "published_at": "2026-10-30",
                        "claim": "Strong ROE",
                    }
                ],
                "counterevidence": "Cyclical risk",
                "watch_triggers": ["Margin dip"],
                "missing_fields": [],
                "coverage": {"status": "complete_for_scope", "reason": "Complete"},
            },
            ensure_ascii=False,
        )
        return 200, body, model, f"resp_{qid}", None

    def _fake_ingest(obs: dict) -> dict:
        with lock:
            seq[0] += 1
            s = seq[0]
            c = sqlite3.connect(obs_db)
            try:
                c.execute(
                    """
                    INSERT INTO quick_scan_observation (
                        observation_id, entity_id, security_id, field_id, question_id, scope,
                        observed_at, information_cutoff, payload_sha256, item_id, package_id,
                        exec_key, provider, model_resolved, answer_status, reported_score,
                        qualification_status, publication_status, import_sequence, imported_at, payload_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'review_pending', 'published', ?, ?, ?)
                    """,
                    (
                        f"obs_{s}",
                        obs["entity_id"],
                        obs.get("security_id"),
                        obs["field_id"],
                        obs["question_id"],
                        obs["scope"],
                        obs["observed_at"],
                        obs["information_cutoff"],
                        f"sha_{s}",
                        f"itm_{s}",
                        f"pkg_{s}",
                        f"exec_{s}",
                        obs["execution"]["provider"],
                        obs["execution"]["model_resolved"],
                        obs["answer"]["status"],
                        obs["answer"]["score"],
                        s,
                        obs["observed_at"],
                        json.dumps(obs, ensure_ascii=False),
                    ),
                )
                c.commit()
            finally:
                c.close()
        return {"status": "accepted", "observation_id": f"obs_{s}"}

    report = fr.run_iqs_fast_tick(
        cfg_path,
        daily_usd_cap=2.0,
        max_companies=1,
        glm_concurrency=4,
        search_concurrency=4,
        tick_seconds=60.0,
        stage="basic",
        now_fn=lambda: datetime(2026, 12, 31, 20, 35, 0, tzinfo=timezone.utc),
        search_fn=_fake_search,
        llm_fn=_fake_llm,
        ingest_fn=_fake_ingest,
    )
    assert barrier_passed["ok"] is True
    assert report["status"] == "ok"
    assert report["scanned_complete"] == 1
    assert report["fast_stats"]["succeeded"] >= 24
    assert report["fast_stats"]["failed"] == 0

    # Verify Windows task XML renders fast-tick cleanly when --engine fast is selected
    xml_out = bw.render_windows_task_xml(
        script_path=ROOT / "scripts" / "iqs_background_worker.py",
        dashboard_config_path=cfg_path,
        python_executable=sys.executable,
        interval_minutes=1,
        daily_usd_cap=2.0,
        max_companies=30,
        tick_seconds=2400,
        engine="fast",
        glm_concurrency=4,
        search_concurrency=4,
    )
    assert "fast-tick" in xml_out
    assert "--glm-concurrency 4" in xml_out

    # Verify Dashboard monitor, leaderboard, and company answers all read the results cleanly!
    cfg_doc = json.loads(cfg_path.read_text(encoding="utf-8"))
    mon = read_background_monitor(cfg_path, cfg_doc, iqs_root=ROOT)
    assert mon["stages"]["basic"]["complete_count"] == 1
    assert mon["total_observations_count"] >= 24
    ans = read_company_answers(cfg_doc, "ENT_FAST_A", iqs_root=ROOT)
    assert len(ans["answers"]) >= 24
    lb = read_leaderboard(cfg_doc, iqs_root=ROOT)
    assert any(r["entity_id"] == "ENT_FAST_A" for r in lb["items"])
