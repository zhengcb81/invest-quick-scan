"""Unit tests for read-only IQS background monitor, leaderboard, company answers, and --api-only."""
from __future__ import annotations

import json
import sqlite3
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from iqs_scan.workbench import dashboard_iqs_insights as ins  # noqa: E402
from iqs_scan.workbench import open_dashboard  # noqa: E402


def _seed_dbs(tmp_path: Path) -> tuple[Path, dict]:
    ws = tmp_path / "owner-ws"
    qs_dir = ws / "data" / "quick_scan"
    qs_dir.mkdir(parents=True, exist_ok=True)
    state_root = tmp_path / "state"
    state_root.mkdir(parents=True, exist_ok=True)

    scan_db = qs_dir / "scan.sqlite"
    con = sqlite3.connect(scan_db)
    con.executescript(
        """
        CREATE TABLE quick_scan_entity (
            entity_id TEXT PRIMARY KEY,
            canonical_name TEXT,
            incorporation_country TEXT,
            identity_state TEXT
        );
        CREATE TABLE quick_scan_security (
            security_id TEXT PRIMARY KEY,
            entity_id TEXT,
            market TEXT,
            exchange TEXT,
            ticker TEXT,
            currency TEXT,
            listing_status TEXT
        );
        CREATE TABLE quick_scan_member (
            universe_id TEXT,
            entity_id TEXT,
            membership_status TEXT,
            priority INTEGER
        );
        INSERT INTO quick_scan_entity VALUES
            ('ENT_A', '公司甲', 'CN', 'verified'),
            ('ENT_B', '公司乙', 'HK', 'verified'),
            ('ENT_C', '公司丙', 'US', 'verified');
        INSERT INTO quick_scan_security VALUES
            ('SEC_A', 'ENT_A', 'CN', 'SSE', '600001', 'CNY', 'active'),
            ('SEC_B', 'ENT_B', 'HK', 'HKEX', '00700', 'HKD', 'active'),
            ('SEC_C', 'ENT_C', 'US', 'NASDAQ', 'MSFT', 'USD', 'active');
        INSERT INTO quick_scan_member VALUES
            ('UNI_TEST', 'ENT_A', 'active', 1),
            ('UNI_TEST', 'ENT_B', 'active', 2),
            ('UNI_TEST', 'ENT_C', 'active', 3);
        """
    )
    con.commit()
    con.close()

    obs_db = qs_dir / "scan_observations.sqlite"
    con = sqlite3.connect(obs_db)
    con.executescript(
        """
        CREATE TABLE quick_scan_observation (
            observation_id TEXT PRIMARY KEY,
            entity_id TEXT,
            security_id TEXT,
            question_id TEXT,
            scope TEXT,
            observed_at TEXT,
            information_cutoff TEXT,
            provider TEXT,
            model_resolved TEXT,
            answer_status TEXT,
            reported_score REAL,
            qualification_status TEXT,
            publication_status TEXT,
            import_sequence INTEGER,
            payload_json TEXT
        );
        """
    )
    payload_a1 = {
        "answer": {
            "summary": "公司甲护城河深厚，规模优势明显。",
            "score": 8,
            "confidence": "high",
            "trend": "improving",
            "basis": "trailing",
            "counterevidence": "下游价格波动仍需跟踪。",
            "coverage": {"status": "full", "reason": "多源交叉验证"},
            "evidence": [
                {
                    "id": "E1",
                    "title": "2025年报",
                    "url": "https://example.com/a1",
                    "published_at": "2026-04-01",
                    "claim": "毛利率保持行业第一。",
                }
            ],
            "missing_fields": [],
            "watch_triggers": ["毛利率跌破30%"],
        }
    }
    payload_a2 = {
        "answer": {
            "summary": "公司甲现金流稳健。",
            "score": 7,
            "confidence": "medium",
            "evidence": [],
        }
    }
    payload_b1 = {
        "answer": {
            "summary": "公司乙竞争加剧，利润率承压。",
            "score": 5,
            "confidence": "low",
            "evidence": [],
        }
    }
    con.executemany(
        "INSERT INTO quick_scan_observation VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        [
            (
                "obs_a1", "ENT_A", "SEC_A", "IQS_05", "entity", "2026-12-18T10:00:00Z",
                "2026-12-18", "glm", "glm-5.4", "scored", 8.0, "review_pending", "published",
                1, json.dumps(payload_a1, ensure_ascii=False),
            ),
            (
                "obs_a2", "ENT_A", "SEC_A", "IQS_10", "entity", "2026-12-18T10:05:00Z",
                "2026-12-18", "minimax", "MiniMax-M4", "scored", 7.0, "review_pending", "published",
                2, json.dumps(payload_a2, ensure_ascii=False),
            ),
            (
                "obs_b1", "ENT_B", "SEC_B", "IQS_05", "entity", "2026-12-18T09:00:00Z",
                "2026-12-18", "glm", "glm-5.4", "scored", 5.0, "review_pending", "published",
                3, json.dumps(payload_b1, ensure_ascii=False),
            ),
        ],
    )
    con.commit()
    con.close()

    cfg = {
        "workspace_root": str(ws),
        "state_root": str(state_root),
        "universe_id": "UNI_TEST",
        "prepare": {
            "module_package_id": "pkg_275761474d11d99f115bec6824ad722452f564b20cc88e2761532097dad03129"
        },
    }
    cfg_path = tmp_path / "dashboard.local.json"
    cfg_path.write_text(json.dumps(cfg), encoding="utf-8")
    return cfg_path, cfg


def test_read_leaderboard_ranking_filtering_and_question_slice(tmp_path: Path):
    _, cfg = _seed_dbs(tmp_path)

    full = ins.read_leaderboard(cfg, iqs_root=ROOT, sort_by="avg_score", sort_dir="desc")
    assert full["schema_version"] == "iqs-leaderboard/1"
    assert full["total_universe"] == 3
    assert full["companies_with_answers"] == 2
    assert [row["entity_id"] for row in full["items"]] == ["ENT_A", "ENT_B", "ENT_C"]
    assert full["items"][0]["avg_reported_score"] == 7.5
    assert full["items"][0]["dimension_scores"]["moat"] == 8.0
    assert full["items"][0]["dimension_scores"]["financial"] == 7.0
    assert full["items"][2]["avg_reported_score"] is None
    assert full["items"][2]["completion_status"] == "unscanned"

    # Filter by market + min_avg_score
    cn_high = ins.read_leaderboard(cfg, iqs_root=ROOT, market="CN", min_avg_score=7.0)
    assert [row["entity_id"] for row in cn_high["items"]] == ["ENT_A"]

    # Filter & sort by a specific question
    q_slice = ins.read_leaderboard(
        cfg,
        iqs_root=ROOT,
        question_id="IQS_05",
        min_question_score=6.0,
        sort_by="question_score",
        sort_dir="desc",
    )
    assert [row["entity_id"] for row in q_slice["items"]] == ["ENT_A"]
    assert q_slice["items"][0]["selected_question"]["reported_score"] == 8.0
    assert "护城河深厚" in q_slice["items"][0]["selected_question"]["summary_excerpt"]


def test_read_company_answers_enriches_question_text_and_evidence(tmp_path: Path):
    _, cfg = _seed_dbs(tmp_path)
    res = ins.read_company_answers(cfg, "ENT_A", iqs_root=ROOT)
    assert res["schema_version"] == "iqs-company-answers/1"
    assert res["canonical_name"] == "公司甲"
    assert res["ticker"] == "600001"
    assert res["answered_count"] == 2
    assert res["avg_reported_score"] == 7.5
    by_qid = {row["question_id"]: row for row in res["answers"]}
    assert "竞争优势" in by_qid["IQS_05"]["question_text"]
    assert by_qid["IQS_05"]["dimension"] == "moat"
    assert by_qid["IQS_05"]["counterevidence"] == "下游价格波动仍需跟踪。"
    assert by_qid["IQS_05"]["evidence"][0]["url"] == "https://example.com/a1"
    assert by_qid["IQS_05"]["watch_triggers"] == ["毛利率跌破30%"]


def test_open_dashboard_api_only_plan_without_ui_root(tmp_path: Path, capsys: pytest.CaptureFixture[str]):
    cfg_path = tmp_path / "dashboard.local.json"
    cfg_path.write_text(
        json.dumps(
            {
                "workspace_root": str(tmp_path / "ws"),
                "state_root": str(tmp_path / "state"),
                "universe_id": "default",
            }
        ),
        encoding="utf-8",
    )
    rc = open_dashboard.main(
        ["--api-only", "--plan", "--data-root", str(ROOT), "--dashboard-config", str(cfg_path)],
        default_data_root=ROOT,
    )
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["api_only"] is True
    assert payload["ui_static_root"] is None


def test_api_only_link_returns_unavailable_without_dead_urls(tmp_path: Path):
    from iqs_scan.workbench.dashboard_service import DashboardService

    cfg_path, _ = _seed_dbs(tmp_path)

    # --api-only mode (ui_served=False): never bind runtime origin, never publish dead routes
    api_only_svc = DashboardService(root=ROOT, config_path=cfg_path, ui_served=False)
    assert api_only_svc.bind_runtime_origin("http://127.0.0.1:48765/") is None

    code, reply = api_only_svc.dispatch("GET", "/api/product/link")
    assert code == 200
    link = reply["data"]
    assert link["status"] == "unavailable"
    assert link["mode"] == "unavailable"
    assert link["base_origin"] is None
    assert link["supported_context"] == []
    assert link["routes"] == {"results": None, "history": None, "facts": None, "launch": None}
    assert link["return_to"] is None
    assert set(link.keys()) == {
        "service_id",
        "base_origin",
        "route_template_version",
        "supported_context",
        "mode",
        "status",
        "routes",
        "return_to",
    }

    st_code, st_reply = api_only_svc.dispatch("GET", "/api/product/status")
    assert st_code == 200
    assert st_reply["data"]["ui_served"] is False
    assert st_reply["data"]["api_only"] is True

    # Normal UI-served mode (ui_served=True) preserves deeplink behavior
    ui_svc = DashboardService(root=ROOT, config_path=cfg_path, ui_served=True)
    assert ui_svc.bind_runtime_origin("http://127.0.0.1:48765/") == "http://127.0.0.1:48765"
    ui_code, ui_reply = ui_svc.dispatch("GET", "/api/product/link")
    assert ui_code == 200
    assert ui_reply["data"]["mode"] == "deeplink"
    assert ui_reply["data"]["routes"]["results"] == "http://127.0.0.1:48765/#/results"


def test_config_stat_cache_and_entity_read_cache_behavior(tmp_path: Path, monkeypatch):
    import os

    from iqs_scan.workbench.dashboard_configuration_file import (
        DashboardConfigurationFile,
    )
    from iqs_scan.workbench.dashboard_service import DashboardService

    cfg_path, _ = _seed_dbs(tmp_path)
    read_calls = 0
    real_read = DashboardConfigurationFile.read

    def counting_read(self):
        nonlocal read_calls
        read_calls += 1
        return real_read(self)

    monkeypatch.setattr(DashboardConfigurationFile, "read", counting_read)

    entity_calls: list[str] = []

    class CountingOwner:
        def __init__(self, _cfg):
            pass

        def status(self):
            return {"available": True, "network_calls": 0}

        def entity(self, entity_id: str):
            entity_calls.append(entity_id)
            if entity_id == "ENT_MISSING":
                raise ins.ProductError("entity_not_found", "No entity", 404)
            return {
                "entity": {"entity_id": entity_id, "canonical_name": f"Name-{entity_id}"},
                "groups": [],
            }

        def history(self, _entity_id: str):
            return {"observations": [], "available": True}

    svc = DashboardService(
        root=ROOT,
        config_path=cfg_path,
        owner_factory=CountingOwner,
        ui_served=False,
    )
    assert read_calls == 1

    # Repeated GETs hit config stat cache without re-reading/hashing dashboard.local.json
    for _ in range(4):
        code, _ = svc.dispatch("GET", "/api/product/link")
        assert code == 200
    assert read_calls == 1

    # Repeated /api/product/entity hits the EntityReadCache when scan.sqlite exists
    c1, r1 = svc.dispatch("GET", "/api/product/entity?id=ENT_A")
    c2, r2 = svc.dispatch("GET", "/api/product/entity?id=ENT_A")
    assert c1 == 200 and c2 == 200
    assert r1["data"]["entity"]["entity_id"] == "ENT_A"
    assert r2["data"]["entity"]["entity_id"] == "ENT_A"
    assert entity_calls == ["ENT_A"]

    # Mutating scan.sqlite invalidates the entity cache immediately
    scan_db = Path(svc.config["workspace_root"]) / "data" / "quick_scan" / "scan.sqlite"
    con = sqlite3.connect(scan_db)
    con.execute("UPDATE quick_scan_entity SET canonical_name = '公司甲更新' WHERE entity_id = 'ENT_A'")
    con.commit()
    con.close()
    # Bump mtime explicitly to be resilient to coarse filesystem timer resolution
    st = os.stat(scan_db)
    os.utime(scan_db, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))

    c3, _ = svc.dispatch("GET", "/api/product/entity?id=ENT_A")
    assert c3 == 200
    assert entity_calls == ["ENT_A", "ENT_A"]

    # Errors (404) are never cached
    c_miss1, _ = svc.dispatch("GET", "/api/product/entity?id=ENT_MISSING")
    c_miss2, _ = svc.dispatch("GET", "/api/product/entity?id=ENT_MISSING")
    assert c_miss1 == 404 and c_miss2 == 404
    assert entity_calls.count("ENT_MISSING") == 2

    # Atomic replace of config file invalidates config stat cache
    updated_doc = json.loads(cfg_path.read_text(encoding="utf-8"))
    updated_doc["workspace_label"] = "reloaded-label"
    tmp_cfg = cfg_path.with_suffix(".tmp")
    tmp_cfg.write_text(json.dumps(updated_doc), encoding="utf-8")
    os.replace(tmp_cfg, cfg_path)

    _, setup_reply = svc.dispatch("GET", "/api/product/setup")
    assert setup_reply["data"]["config"]["workspace_label"] == "reloaded-label"
    assert read_calls == 2


def test_background_monitor_payg_spend_cooldown_dedup_ticks_and_single_read(tmp_path: Path, monkeypatch):
    from datetime import datetime, timezone

    cfg_path, cfg = _seed_dbs(tmp_path)
    state_root = Path(cfg["state_root"])
    ws = Path(cfg["workspace_root"])
    obs_db = ws / "data" / "quick_scan" / "scan_observations.sqlite"

    # Insert a duplicate older observation for (ENT_A, IQS_05) so total=4, unique=3
    con = sqlite3.connect(obs_db)
    con.execute(
        "INSERT INTO quick_scan_observation VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            "obs_a1_old", "ENT_A", "SEC_A", "IQS_05", "entity", "2026-12-17T10:00:00Z",
            "2026-12-17", "glm", "glm-5.4", "scored", 6.0, "review_pending", "published",
            0, json.dumps({"answer": {"summary": "old", "score": 6}}),
        ),
    )
    con.commit()
    con.close()

    # Seed work.sqlite with settled + in-flight $0 subscription + in-flight PAYG attempts
    work_db = state_root / "work.sqlite"
    now_dt = datetime.now(timezone.utc)
    midnight = now_dt.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()
    con = sqlite3.connect(work_db)
    con.execute(
        """
        CREATE TABLE quick_scan_budget_attempt (
            budget_attempt_id TEXT PRIMARY KEY,
            route_id TEXT,
            provider TEXT,
            model_requested TEXT,
            currency TEXT NOT NULL DEFAULT 'USD',
            reserved_cost_micros INTEGER NOT NULL,
            actual_cost_micros INTEGER,
            in_flight INTEGER NOT NULL DEFAULT 0,
            status TEXT NOT NULL,
            http_status_code INTEGER,
            created_at REAL NOT NULL,
            send_intent_at REAL,
            completed_at REAL
        )
        """
    )
    con.executemany(
        "INSERT INTO quick_scan_budget_attempt VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
        [
            # Yesterday -> excluded
            ("a_old", "mimo-pro-tertiary", "mimo", "mimo-v2.6-pro", "USD", 50_000, 99_000, 0, "settled", 200, midnight - 100, midnight - 50, midnight - 40),
            # Settled search ($0.0007)
            ("a_search", "deepseek-search-primary", "deepseek_search", "external_retrieval_v1", "USD", 700, 700, 0, "settled", 200, midnight + 10, midnight + 10, midnight + 12),
            # Settled PAYG ($0.012)
            ("a_mimo_done", "mimo-pro-tertiary", "mimo", "mimo-v2.6-pro", "USD", 50_000, 12_000, 0, "settled", 200, midnight + 20, midnight + 20, midnight + 25),
            # Cross-midnight created yesterday, send_intent_at today ($0.005) -> INCLUDED
            ("a_cross", "mimo-pro-tertiary", "mimo", "mimo-v2.6-pro", "USD", 50_000, 5_000, 0, "settled", 200, midnight - 30, midnight + 5, midnight + 9),
            # Settled $0 subscription model ($0 actual, $0.05 reserved)
            ("a_glm_done", "glm-54-secondary", "glm", "glm-5.4", "USD", 50_000, 0, 0, "settled", 200, midnight + 30, midnight + 30, midnight + 35),
            # In-flight $0 subscription model ($0.05 reserved -> must NOT inflate spent or PAYG reserved!)
            ("a_mm_flight", "minimax-m4-primary", "minimax", "MiniMax-M4", "USD", 50_000, None, 1, "in_flight", None, midnight + 40, midnight + 40, None),
            # In-flight PAYG model ($0.05 reserved -> counted in today_reserved_usd ONLY, NOT today_spent_usd!)
            ("a_mimo_flight", "mimo-pro-tertiary", "mimo", "mimo-v2.6-pro", "USD", 50_000, None, 1, "in_flight", None, midnight + 45, midnight + 45, None),
        ],
    )
    con.commit()
    con.close()

    # Seed status JSON (explicit cooldown_days=0) and runs JSONL (buggy historical "completed" with 0 succeeded)
    (state_root / "iqs-background-status.json").write_text(
        json.dumps({"tick_id": "t2", "cooldown_days": 0, "cooled_down_count": 0}),
        encoding="utf-8",
    )
    (state_root / "iqs-background-runs.jsonl").write_text(
        "\n".join(
            [
                json.dumps({
                    "tick_id": "t1",
                    "started_at": now_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "finished_at": now_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "status": "completed",
                    "stop_reason": "tick_time_budget_reached",
                    "companies": [
                        {"entity_id": "ENT_A", "status": "failed", "delivered": False},
                        {"entity_id": "ENT_B", "status": "timed_out", "delivered": False},
                    ],
                }),
                json.dumps({
                    "tick_id": "t2",
                    "started_at": now_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "finished_at": now_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    "status": "completed",
                    "stop_reason": "tick_time_budget_reached",
                    "companies": [
                        {"entity_id": "ENT_A", "status": "completed", "delivered": True},
                        {"entity_id": "ENT_B", "status": "failed", "delivered": False},
                    ],
                }),
            ]
        ) + "\n",
        encoding="utf-8",
    )

    # Seed two active run files for the SAME entity (one draining, one running) -> must dedup preferring running
    (state_root / "run-draining.json").write_text(
        json.dumps({"run_id": "run-draining", "entity_id": "ENT_A", "process_state": "running", "launcher_state": "draining"}),
        encoding="utf-8",
    )
    (state_root / "run-active.json").write_text(
        json.dumps({"run_id": "run-active", "entity_id": "ENT_A", "process_state": "running", "launcher_state": "running"}),
        encoding="utf-8",
    )

    # Count reads of iqs-background-runs.jsonl to guarantee single-read per request
    runs_reads = 0
    real_read_text = Path.read_text

    def spy_read_text(self, *args, **kwargs):
        nonlocal runs_reads
        if self.name == "iqs-background-runs.jsonl":
            runs_reads += 1
        return real_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", spy_read_text)

    mon = ins.read_background_monitor(cfg_path, cfg, iqs_root=ROOT)
    assert runs_reads == 1, f"expected 1 read of runs.jsonl, got {runs_reads}"
    assert mon["cooldown_days"] == 0
    assert mon["cooled_down_count"] == 0
    assert mon["total_observations_count"] == 4
    assert mon["unique_observations_count"] == 3
    assert mon["today_spent_usd"] == 0.0177
    assert mon["today_spent_usd"] == round(sum(m["spent_usd"] for m in mon["today_model_calls"]), 6)
    assert mon["today_reserved_usd"] == 0.05
    assert mon["today_in_flight_count"] == 2
    assert len(mon["active_tasks"]) == 1
    assert mon["active_tasks"][0]["run_id"] == "run-active"
    assert mon["active_tasks"][0]["launcher_state"] == "running"

    ticks_by_id = {t["tick_id"]: t for t in mon["recent_ticks"]}
    assert ticks_by_id["t1"]["status"] == "failed"
    assert ticks_by_id["t1"]["display_status"] == "failed"
    assert ticks_by_id["t2"]["status"] == "partial"
    assert ticks_by_id["t2"]["display_status"] == "partial"

    # Settling $0 subscription attempt never drops today_spent_usd backward
    con = sqlite3.connect(work_db)
    con.execute("UPDATE quick_scan_budget_attempt SET status='settled', in_flight=0, actual_cost_micros=0, http_status_code=200 WHERE budget_attempt_id='a_mm_flight'")
    con.commit()
    con.close()
    mon_after = ins.read_background_monitor(cfg_path, cfg, iqs_root=ROOT)
    assert mon_after["today_spent_usd"] == 0.0177
    assert mon_after["today_reserved_usd"] == 0.05
    assert mon_after["today_in_flight_count"] == 1


def test_leaderboard_sectors_min_scored_cn_aliases_and_question_filter(tmp_path: Path):
    cfg_path, cfg = _seed_dbs(tmp_path)
    ws = Path(cfg["workspace_root"])
    scan_db = ws / "data" / "quick_scan" / "scan.sqlite"
    obs_db = ws / "data" / "quick_scan" / "scan_observations.sqlite"

    # Make ENT_B Tencent, ENT_C MICROSOFT CORP, add quick_scan_source_binding, and StockWiki companies.yaml
    con = sqlite3.connect(scan_db)
    con.executescript(
        """
        UPDATE quick_scan_entity SET canonical_name = 'Tencent Holdings Limited' WHERE entity_id = 'ENT_B';
        UPDATE quick_scan_entity SET canonical_name = 'MICROSOFT CORP' WHERE entity_id = 'ENT_C';
        CREATE TABLE quick_scan_source_binding (
            binding_ref TEXT,
            entity_id TEXT,
            source_canonical_name TEXT,
            ticker TEXT,
            status TEXT
        );
        INSERT INTO quick_scan_source_binding VALUES
            ('B1', 'ENT_A', '超级芯片龙头股份', '600001', 'active');
        """
    )
    con.commit()
    con.close()

    # Add an insufficient_evidence answer on ENT_B
    con = sqlite3.connect(obs_db)
    con.execute(
        "INSERT INTO quick_scan_observation VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            "obs_b_insuff", "ENT_B", "SEC_B", "IQS_10", "entity", "2026-12-18T11:00:00Z",
            "2026-12-18", "glm", "glm-5.4", "insufficient_evidence", None, "review_pending", "published",
            4, json.dumps({"answer": {"summary": "证据不足"}}),
        ),
    )
    con.commit()
    con.close()

    sw_root = tmp_path / "stockwiki"
    (sw_root / "config").mkdir(parents=True)
    (sw_root / "config" / "companies.yaml").write_text(
        "companies:\n"
        "- ticker: 600001.SH\n"
        "  name: 公司甲\n"
        "  aliases:\n"
        "  - 甲司别名\n",
        encoding="utf-8",
    )
    cfg["stockwiki_root"] = str(sw_root)
    cfg["prepare"]["routing_profiles"] = {
        "prof_a": {"entity_id": "ENT_A", "verified_facts": [{"module_id": "operating", "confidence": "high"}, {"module_id": "semiconductors", "confidence": "high"}, {"module_id": "mature", "confidence": "high"}]},
        "prof_b": {"entity_id": "ENT_B", "verified_facts": [{"module_id": "internet", "confidence": "high"}, {"module_id": "scaling", "confidence": "medium"}]},
        "prof_c": {"entity_id": "ENT_C", "verified_facts": [{"module_id": "software", "confidence": "high"}]},
    }

    full = ins.read_leaderboard(cfg, iqs_root=ROOT)
    by_eid = {item["entity_id"]: item for item in full["items"]}
    assert by_eid["ENT_A"]["sector"] == "semiconductors"
    assert by_eid["ENT_A"]["sector_label"] == "半导体"
    assert by_eid["ENT_B"]["sector"] == "internet"
    assert by_eid["ENT_B"]["sector_label"] == "互联网平台"
    assert by_eid["ENT_B"]["insufficient_evidence_count"] == 1
    assert by_eid["ENT_C"]["sector"] == "software"
    assert by_eid["ENT_C"]["sector_label"] == "软件与云"
    assert {s["sector"] for s in full["available_sectors"]} == {"semiconductors", "internet", "software"}

    # Sector filter
    semi = ins.read_leaderboard(cfg, iqs_root=ROOT, sector="semiconductors")
    assert [r["entity_id"] for r in semi["items"]] == ["ENT_A"]

    # min_scored filter
    scored2 = ins.read_leaderboard(cfg, iqs_root=ROOT, min_scored=2)
    assert [r["entity_id"] for r in scored2["items"]] == ["ENT_A"]

    # Chinese alias search: built-in CN alias, source_binding, companies.yaml, and sector_label
    assert [r["entity_id"] for r in ins.read_leaderboard(cfg, iqs_root=ROOT, query="微软")["items"]] == ["ENT_C"]
    assert [r["entity_id"] for r in ins.read_leaderboard(cfg, iqs_root=ROOT, query="腾讯")["items"]] == ["ENT_B"]
    assert [r["entity_id"] for r in ins.read_leaderboard(cfg, iqs_root=ROOT, query="超级芯片龙头")["items"]] == ["ENT_A"]
    assert [r["entity_id"] for r in ins.read_leaderboard(cfg, iqs_root=ROOT, query="甲司别名")["items"]] == ["ENT_A"]
    assert [r["entity_id"] for r in ins.read_leaderboard(cfg, iqs_root=ROOT, query="半导体")["items"]] == ["ENT_A"]

    # Single-question filter excludes companies that did not answer that question
    q_only = ins.read_leaderboard(cfg, iqs_root=ROOT, question_id="IQS_05")
    assert [r["entity_id"] for r in q_only["items"]] == ["ENT_A", "ENT_B"]
    assert all(r["selected_question"] is not None for r in q_only["items"])


def test_company_answers_404_metrics_honest_dates_dim_summary_and_missing_basic(tmp_path: Path):
    cfg_path, cfg = _seed_dbs(tmp_path)
    ws = Path(cfg["workspace_root"])
    obs_db = ws / "data" / "quick_scan" / "scan_observations.sqlite"

    # Update obs_a1 with metrics + explicit None information_as_of, and add an unscored insufficient_evidence answer in a new dimension (growth -> IQS_16 or business -> IQS_01)
    con = sqlite3.connect(obs_db)
    p_a1 = {
        "answer": {
            "summary": "护城河深厚。",
            "score": 8,
            "confidence": "high",
            "basis": "trailing",
            "information_as_of": None,
            "metrics": [
                {
                    "metric_id": "financial.gross_margin",
                    "value": 52.4,
                    "unit": "percent",
                    "unit_detail": "百分比",
                    "currency": None,
                    "period_start": "2025-01-01",
                    "period_end": "2025-12-31",
                    "basis": "trailing",
                    "definition": "合并毛利率",
                },
                {
                    "metric_id": "financial.revenue",
                    "value": 423700000000,
                    "unit": "currency",
                    "unit_detail": "人民币元",
                    "currency": "CNY",
                    "period_start": "2025-01-01",
                    "period_end": "2025-12-31",
                    "basis": "trailing",
                    "definition": "合并营业收入",
                },
                {
                    "metric_id": "valuation.pe_ttm",
                    "value": 18.5,
                    "unit": "multiple",
                    "unit_detail": "倍",
                    "currency": None,
                },
                {
                    "metric_id": "financial.debt_to_equity",
                    "value": 0.42,
                    "unit": "ratio",
                },
                {
                    "metric_id": "custom.no_unit_field",
                    "value": 100,
                    "unit_detail": "件",
                },
            ],
            "evidence": [],
        }
    }
    con.execute(
        "UPDATE quick_scan_observation SET payload_json = ? WHERE observation_id = 'obs_a1'",
        (json.dumps(p_a1, ensure_ascii=False),),
    )
    con.execute(
        "INSERT INTO quick_scan_observation VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
        (
            "obs_a_insuff", "ENT_A", "SEC_A", "IQS_01", "entity", "2026-12-18T10:10:00Z",
            "2026-12-18", "glm", "glm-5.4", "insufficient_evidence", None, "review_pending", "published",
            5, json.dumps({"answer": {"summary": "证据不足", "information_as_of": "2026-10-31", "basis": "current"}}),
        ),
    )
    con.commit()
    con.close()

    cfg["prepare"]["routing_profiles"] = {
        "prof_a": {"entity_id": "ENT_A", "verified_facts": [{"module_id": "materials", "confidence": "high"}]},
    }

    # Unknown entity raises 404 ProductError
    with pytest.raises(ins.ProductError) as exc_info:
        ins.read_company_answers(cfg, "ENT_NONEXISTENT_999", iqs_root=ROOT)
    assert exc_info.value.status == 404
    assert exc_info.value.code == "not_found"

    # Known unscanned entity returns 200 with all basic questions listed as missing
    unscanned = ins.read_company_answers(cfg, "ENT_C", iqs_root=ROOT)
    assert unscanned["answered_count"] == 0
    assert len(unscanned["missing_basic_questions"]) == unscanned["basic_target_count"]

    res = ins.read_company_answers(cfg, "ENT_A", iqs_root=ROOT)
    assert res["sector"] == "materials"
    assert res["sector_label"] == "化工与材料"
    assert res["insufficient_evidence_count"] == 1
    assert res["basic_answered_count"] + len(res["missing_basic_questions"]) == res["basic_target_count"]

    by_qid = {a["question_id"]: a for a in res["answers"]}
    # Honest dates: None information_as_of is NOT overwritten by information_cutoff!
    assert by_qid["IQS_05"]["information_as_of"] is None
    assert by_qid["IQS_05"]["information_cutoff"] == "2026-12-18"
    assert by_qid["IQS_05"]["basis"] == "trailing"
    assert by_qid["IQS_05"]["metrics"] == [
        {
            "metric_id": "financial.gross_margin",
            "value": 52.4,
            "unit": "percent",
            "unit_detail": "百分比",
            "currency": None,
            "period_start": "2025-01-01",
            "period_end": "2025-12-31",
            "basis": "trailing",
            "definition": "合并毛利率",
        },
        {
            "metric_id": "financial.revenue",
            "value": 423700000000,
            "unit": "currency",
            "unit_detail": "人民币元",
            "currency": "CNY",
            "period_start": "2025-01-01",
            "period_end": "2025-12-31",
            "basis": "trailing",
            "definition": "合并营业收入",
        },
        {
            "metric_id": "valuation.pe_ttm",
            "value": 18.5,
            "unit": "multiple",
            "unit_detail": "倍",
            "currency": None,
            "period_start": None,
            "period_end": None,
            "basis": None,
            "definition": None,
        },
        {
            "metric_id": "financial.debt_to_equity",
            "value": 0.42,
            "unit": "ratio",
            "unit_detail": "ratio",
            "currency": None,
            "period_start": None,
            "period_end": None,
            "basis": None,
            "definition": None,
        },
        {
            "metric_id": "custom.no_unit_field",
            "value": 100,
            "unit": None,
            "unit_detail": "件",
            "currency": None,
            "period_start": None,
            "period_end": None,
            "basis": None,
            "definition": None,
        },
    ]
    assert by_qid["IQS_01"]["information_as_of"] == "2026-10-31"
    assert by_qid["IQS_01"]["information_cutoff"] == "2026-12-18"

    # dimension_summary covers ALL answered dimensions (including 0-scored business) in canonical DIMENSION_LABELS order
    dims = [d["dimension"] for d in res["dimension_summary"]]
    assert dims == ["business", "moat", "financial"]
    biz_summary = res["dimension_summary"][0]
    assert biz_summary == {
        "dimension": "business",
        "label": "商业模式",
        "avg_score": None,
        "answered_count": 1,
        "scored_count": 0,
        "insufficient_count": 1,
    }
    assert list(res["dimension_scores"].keys()) == ["moat", "financial"]


def test_open_dashboard_api_only_http_end_to_end(tmp_path: Path):
    import os
    import queue
    import subprocess
    import threading
    import urllib.error
    import urllib.request

    cfg_path, cfg = _seed_dbs(tmp_path)
    cfg["prepare"]["routing_profiles"] = {
        "prof_a": {"entity_id": "ENT_A", "verified_facts": [{"module_id": "semiconductors", "confidence": "high"}]},
    }
    cfg_path.write_text(json.dumps(cfg), encoding="utf-8")

    env = {
        **{k: v for k, v in os.environ.items() if k.upper() in {"SYSTEMROOT", "WINDIR", "PATH", "PATHEXT", "COMSPEC", "PYTHONUSERBASE"}},
        "TEMP": str(tmp_path),
        "TMP": str(tmp_path),
        "PYTHONUTF8": "1",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    proc = subprocess.Popen(
        [
            sys.executable, "-B", "-X", "utf8",
            str(ROOT / "scripts" / "open_dashboard.py"),
            "--api-only", "--no-refresh", "--port", "0",
            "--dashboard-config", str(cfg_path),
        ],
        cwd=tmp_path,
        env=env,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        encoding="utf-8",
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    lines: queue.Queue[str] = queue.Queue()
    reader = threading.Thread(target=lambda: lines.put(proc.stdout.readline()), daemon=True)
    reader.start()
    try:
        ready = json.loads(lines.get(timeout=30))
        assert ready["status"] == "ready"
        assert ready["api_only"] is True
        base = ready["url"]

        # Root static UI returns 404 in --api-only mode
        with pytest.raises(urllib.error.HTTPError) as root_err:
            urllib.request.urlopen(base, timeout=10)
        assert root_err.value.code == 404

        # /api/product/health returns immediately without bundle/config overhead
        with urllib.request.urlopen(base + "api/product/health", timeout=10) as resp:
            health_wire = json.loads(resp.read())
        assert health_wire["ok"] is True
        assert health_wire["data"] == {"status": "ok", "api_only": True, "ui_served": False}

        # /api/product/link reports unavailable with zero dead URLs
        with urllib.request.urlopen(base + "api/product/link", timeout=10) as resp:
            link = json.loads(resp.read())["data"]
        assert link["status"] == "unavailable"
        assert link["mode"] == "unavailable"
        assert link["base_origin"] is None
        assert link["routes"] == {"results": None, "history": None, "facts": None, "launch": None}

        # /api/product/leaderboard supports sector & min_scored query params
        with urllib.request.urlopen(base + "api/product/leaderboard?sector=semiconductors&min_scored=2", timeout=10) as resp:
            lb = json.loads(resp.read())["data"]
        assert [row["entity_id"] for row in lb["items"]] == ["ENT_A"]

        # /api/product/company/answers returns HTTP 404 for unknown entity
        with pytest.raises(urllib.error.HTTPError) as ans_err:
            urllib.request.urlopen(base + "api/product/company/answers?id=ENT_DOES_NOT_EXIST", timeout=10)
        assert ans_err.value.code == 404

        # /api/product/background/status succeeds cleanly
        with urllib.request.urlopen(base + "api/product/background/status", timeout=10) as resp:
            bg = json.loads(resp.read())["data"]
        assert bg["schema_version"] == "iqs-background-monitor/1"
        assert "unique_observations_count" in bg
        assert "today_reserved_usd" in bg
    finally:
        if proc.poll() is None:
            proc.terminate()
        proc.wait(timeout=10)
        reader.join(timeout=2)
        if proc.stdout:
            proc.stdout.close()
        if proc.stderr:
            proc.stderr.close()


def test_health_endpoint_zero_reload_and_status_ttl_cache(tmp_path: Path, monkeypatch):
    import os
    from types import SimpleNamespace

    from iqs_scan.workbench import dashboard_service
    from iqs_scan.workbench.dashboard_configuration_file import (
        DashboardConfigurationFile,
    )
    from iqs_scan.workbench.dashboard_service import DashboardService

    cfg_path, _ = _seed_dbs(tmp_path)
    clock = [100.0]
    monkeypatch.setattr(dashboard_service, "time", SimpleNamespace(monotonic=lambda: clock[0]))

    read_calls = 0
    real_read = DashboardConfigurationFile.read

    def counting_read(self):
        nonlocal read_calls
        read_calls += 1
        return real_read(self)

    monkeypatch.setattr(DashboardConfigurationFile, "read", counting_read)

    owner_status_calls = 0
    exec_status_calls = 0

    class CountingOwner:
        def __init__(self, _cfg):
            pass

        def status(self):
            nonlocal owner_status_calls
            owner_status_calls += 1
            return {"available": True, "network_calls": 0}

    class CountingExecution:
        def __init__(self, _cfg):
            pass

        def status(self):
            nonlocal exec_status_calls
            exec_status_calls += 1
            return {"available": True, "configured": True, "bundles": [], "registered_bundles": []}

        def active_references(self):
            return {"tasks": []}

    svc = DashboardService(
        root=ROOT,
        config_path=cfg_path,
        owner_factory=CountingOwner,
        execution_factory=CountingExecution,
        ui_served=False,
    )
    assert read_calls == 1

    # /api/product/health does zero config reloads, zero owner/execution status checks
    for _ in range(5):
        h_code, h_reply = svc.dispatch("GET", "/api/product/health")
        assert h_code == 200
        assert h_reply["ok"] is True
        assert h_reply["data"] == {"status": "ok", "api_only": True, "ui_served": False}
    assert read_calls == 1
    assert owner_status_calls == 0
    assert exec_status_calls == 0

    # /api/product/status caches for 5s keyed on config revision/stat
    s1_code, s1 = svc.dispatch("GET", "/api/product/status")
    assert s1_code == 200
    assert owner_status_calls == 1 and exec_status_calls == 1
    s1["data"]["owner"]["mutated_by_caller"] = True

    clock[0] += 2.0
    s2_code, s2 = svc.dispatch("GET", "/api/product/status")
    assert s2_code == 200
    assert owner_status_calls == 1 and exec_status_calls == 1
    assert "mutated_by_caller" not in s2["data"]["owner"]

    # After 5s TTL expires, /api/product/status refreshes cleanly
    clock[0] += 3.5
    s3_code, _ = svc.dispatch("GET", "/api/product/status")
    assert s3_code == 200
    assert owner_status_calls == 2 and exec_status_calls == 2

    # Atomic config change immediately invalidates the status cache before 5s TTL
    clock[0] += 1.0
    updated_doc = json.loads(cfg_path.read_text(encoding="utf-8"))
    updated_doc["workspace_label"] = "status-cache-invalidated"
    tmp_cfg = cfg_path.with_suffix(".tmp")
    tmp_cfg.write_text(json.dumps(updated_doc), encoding="utf-8")
    os.replace(tmp_cfg, cfg_path)

    s4_code, s4 = svc.dispatch("GET", "/api/product/status")
    assert s4_code == 200
    assert s4["data"]["data"]["workspace_label"] == "status-cache-invalidated"
    assert read_calls == 2
    assert owner_status_calls == 3 and exec_status_calls == 3


def test_leaderboard_dual_scores_critical_veto_cap_and_trend_counts(tmp_path: Path):
    ws = tmp_path / "ws_dual"
    state_root = tmp_path / "state_dual"
    state_root.mkdir(parents=True)
    scan_db = ws / "data" / "quick_scan" / "quick_scan.sqlite"
    obs_db = ws / "data" / "quick_scan" / "scan_observations.sqlite"
    scan_db.parent.mkdir(parents=True, exist_ok=True)

    con = sqlite3.connect(scan_db)
    con.executescript(
        """
        CREATE TABLE entity (entity_id TEXT PRIMARY KEY, canonical_name TEXT, primary_listing_id TEXT);
        CREATE TABLE security_listing (
            security_id TEXT PRIMARY KEY, entity_id TEXT, ticker TEXT, exchange_raw TEXT,
            market TEXT, is_primary INTEGER, listing_status TEXT
        );
        CREATE TABLE universe_membership (universe_id TEXT, entity_id TEXT, status TEXT);
        """
    )
    con.executemany(
        "INSERT INTO entity VALUES (?, ?, ?)",
        [
            ("ENT_CLEAN", "优质低估公司", "SEC_CLEAN"),
            ("ENT_VETO", "触发否决公司", "SEC_VETO"),
            ("ENT_BANK_VETO", "银行否决公司", "SEC_BANK"),
        ],
    )
    con.executemany(
        "INSERT INTO security_listing VALUES (?, ?, ?, ?, ?, ?, ?)",
        [
            ("SEC_CLEAN", "ENT_CLEAN", "600100", "SSE", "CN", 1, "active"),
            ("SEC_VETO", "ENT_VETO", "600200", "SSE", "CN", 1, "active"),
            ("SEC_BANK", "ENT_BANK_VETO", "600300", "SSE", "CN", 1, "active"),
        ],
    )
    con.executemany(
        "INSERT INTO universe_membership VALUES (?, ?, ?)",
        [("UNI_DUAL", "ENT_CLEAN", "active"), ("UNI_DUAL", "ENT_VETO", "active"), ("UNI_DUAL", "ENT_BANK_VETO", "active")],
    )
    con.commit()
    con.close()

    def _obs_payload(score: float, *, confidence: str = "high", trend: str = "stable") -> str:
        return json.dumps({
            "answer": {
                "status": "scored",
                "score": score,
                "confidence": confidence,
                "trend": trend,
                "summary": f"score={score}",
                "evidence": [],
            }
        }, ensure_ascii=False)

    con = sqlite3.connect(obs_db)
    con.executescript(
        """
        CREATE TABLE quick_scan_observation (
            observation_id TEXT PRIMARY KEY, entity_id TEXT, security_id TEXT, question_id TEXT,
            scope TEXT, observed_at TEXT, information_cutoff TEXT, provider TEXT, model_resolved TEXT,
            answer_status TEXT, reported_score REAL, qualification_status TEXT, publication_status TEXT,
            import_sequence INTEGER, payload_json TEXT
        );
        """
    )
    rows = [
        # ENT_CLEAN: high quality (business=8, moat=8), terrible diagnostic DUPONT_01=1 (MUST be excluded from quality_score),
        # attractive valuation/expectations (IQS_22=9, EXP_01=9, IQS_19=7), 2 improving + 1 deteriorating (non-diagnostic)
        ("c1", "ENT_CLEAN", "SEC_CLEAN", "IQS_01", "entity", "2026-12-20T10:00:00Z", "2026-12-20", "glm", "glm-5.4", "scored", 8.0, "review_pending", "published", 1, _obs_payload(8, confidence="high", trend="improving")),
        ("c2", "ENT_CLEAN", "SEC_CLEAN", "IQS_05", "entity", "2026-12-20T10:00:00Z", "2026-12-20", "glm", "glm-5.4", "scored", 8.0, "review_pending", "published", 2, _obs_payload(8, confidence="high", trend="improving")),
        ("c3", "ENT_CLEAN", "SEC_CLEAN", "DUPONT_01", "entity", "2026-12-20T10:00:00Z", "2026-12-20", "glm", "glm-5.4", "scored", 1.0, "review_pending", "published", 3, _obs_payload(1, confidence="high", trend="deteriorating")),
        ("c4", "ENT_CLEAN", "SEC_CLEAN", "IQS_22", "security", "2026-12-20T10:00:00Z", "2026-12-20", "glm", "glm-5.4", "scored", 9.0, "review_pending", "published", 4, _obs_payload(9, confidence="high", trend="stable")),
        ("c5", "ENT_CLEAN", "SEC_CLEAN", "EXP_01", "security", "2026-12-20T10:00:00Z", "2026-12-20", "glm", "glm-5.4", "scored", 9.0, "review_pending", "published", 5, _obs_payload(9, confidence="high", trend="stable")),
        ("c6", "ENT_CLEAN", "SEC_CLEAN", "IQS_19", "entity", "2026-12-20T10:00:00Z", "2026-12-20", "glm", "glm-5.4", "scored", 7.0, "review_pending", "published", 6, _obs_payload(7, confidence="high", trend="deteriorating")),
        # ENT_VETO: high moat/business (9/9) BUT IQS_12 (critical accounting) = 2 -> capped at 4.5!
        ("v1", "ENT_VETO", "SEC_VETO", "IQS_01", "entity", "2026-12-20T10:00:00Z", "2026-12-20", "glm", "glm-5.4", "scored", 9.0, "review_pending", "published", 7, _obs_payload(9, confidence="high", trend="stable")),
        ("v2", "ENT_VETO", "SEC_VETO", "IQS_05", "entity", "2026-12-20T10:00:00Z", "2026-12-20", "glm", "glm-5.4", "scored", 9.0, "review_pending", "published", 8, _obs_payload(9, confidence="high", trend="stable")),
        ("v3", "ENT_VETO", "SEC_VETO", "IQS_12", "entity", "2026-12-20T10:00:00Z", "2026-12-20", "glm", "glm-5.4", "scored", 2.0, "review_pending", "published", 9, _obs_payload(2, confidence="high", trend="deteriorating")),
        ("v4", "ENT_VETO", "SEC_VETO", "IQS_22", "security", "2026-12-20T10:00:00Z", "2026-12-20", "glm", "glm-5.4", "scored", 4.0, "review_pending", "published", 10, _obs_payload(4, confidence="high", trend="stable")),
        # ENT_BANK_VETO: BANK_04 replaces critical IQS_12 with score 3.0 -> ALSO triggers critical veto cap!
        ("b1", "ENT_BANK_VETO", "SEC_BANK", "IQS_01", "entity", "2026-12-20T10:00:00Z", "2026-12-20", "glm", "glm-5.4", "scored", 8.0, "review_pending", "published", 11, _obs_payload(8, confidence="high", trend="stable")),
        ("b2", "ENT_BANK_VETO", "SEC_BANK", "BANK_04", "entity", "2026-12-20T10:00:00Z", "2026-12-20", "glm", "glm-5.4", "scored", 3.0, "review_pending", "published", 12, _obs_payload(3, confidence="high", trend="deteriorating")),
    ]
    con.executemany(
        "INSERT INTO quick_scan_observation VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        rows,
    )
    con.commit()
    con.close()

    cfg = {
        "workspace_root": str(ws),
        "state_root": str(state_root),
        "universe_id": "UNI_DUAL",
        "prepare": {
            "module_package_id": "pkg_c02ef60ffde19af1252a8259cae6bafd275190f33f483f18828e9bef656ba933",
        },
    }

    lb_qual = ins.read_leaderboard(cfg, iqs_root=ROOT, sort_by="quality_score", sort_dir="desc")
    by_id = {row["entity_id"]: row for row in lb_qual["items"]}
    assert [row["entity_id"] for row in lb_qual["items"]] == ["ENT_CLEAN", "ENT_VETO", "ENT_BANK_VETO"]

    clean = by_id["ENT_CLEAN"]
    assert clean["quality_score"] == 8.0
    assert clean["quality_score_uncapped"] == 8.0
    assert clean["veto_flags"] == []
    assert clean["veto_capped"] is False
    assert clean["attractiveness_score"] == 8.2  # 0.6 * 9.0 + 0.4 * 7.0
    assert clean["improving_count"] == 2
    assert clean["deteriorating_count"] == 1  # DUPONT_01 deteriorating is excluded

    veto = by_id["ENT_VETO"]
    assert veto["quality_score_uncapped"] == 6.67  # (9*20 + 9*20 + 2*20) / 60
    assert veto["quality_score"] == 4.5
    assert veto["veto_capped"] is True
    assert len(veto["veto_flags"]) == 1
    assert veto["veto_flags"][0]["question_id"] == "IQS_12"

    bank_veto = by_id["ENT_BANK_VETO"]
    assert bank_veto["quality_score"] == 4.5
    assert bank_veto["veto_capped"] is True
    assert bank_veto["veto_flags"][0]["question_id"] == "BANK_04"
    assert bank_veto["veto_flags"][0]["construct_id"] == "IQS_12"

    # exclude_vetoed filters out both vetoed companies
    clean_only = ins.read_leaderboard(cfg, iqs_root=ROOT, exclude_vetoed=True, min_quality_score=7.0)
    assert [row["entity_id"] for row in clean_only["items"]] == ["ENT_CLEAN"]

    # sort_by attractiveness_score ranks highest attractiveness first
    lb_attr = ins.read_leaderboard(cfg, iqs_root=ROOT, sort_by="attractiveness_score", sort_dir="desc")
    assert lb_attr["items"][0]["entity_id"] == "ENT_CLEAN"
    assert lb_attr["items"][1]["entity_id"] == "ENT_VETO"


def test_leaderboard_moat_archetype_badges_filters_and_diagnostic_isolation(tmp_path: Path):
    ws = tmp_path / "ws_arch"
    state_root = tmp_path / "state_arch"
    state_root.mkdir(parents=True)
    scan_db = ws / "data" / "quick_scan" / "quick_scan.sqlite"
    obs_db = ws / "data" / "quick_scan" / "scan_observations.sqlite"
    scan_db.parent.mkdir(parents=True, exist_ok=True)

    con = sqlite3.connect(scan_db)
    con.executescript(
        """
        CREATE TABLE entity (entity_id TEXT PRIMARY KEY, canonical_name TEXT, primary_listing_id TEXT);
        CREATE TABLE security_listing (
            security_id TEXT PRIMARY KEY, entity_id TEXT, ticker TEXT, exchange_raw TEXT,
            market TEXT, is_primary INTEGER, listing_status TEXT
        );
        CREATE TABLE universe_membership (universe_id TEXT, entity_id TEXT, status TEXT);
        """
    )
    con.executemany(
        "INSERT INTO entity VALUES (?, ?, ?)",
        [
            ("ENT_PIPE", "伟星示例管业", "SEC_PIPE"),
            ("ENT_TRAP", "伪中介回扣公司", "SEC_TRAP"),
            ("ENT_PLAIN", "普通制造业", "SEC_PLAIN"),
        ],
    )
    con.executemany(
        "INSERT INTO security_listing VALUES (?, ?, ?, ?, ?, ?, ?)",
        [
            ("SEC_PIPE", "ENT_PIPE", "002372", "SZSE", "CN", 1, "active"),
            ("SEC_TRAP", "ENT_TRAP", "600999", "SSE", "CN", 1, "active"),
            ("SEC_PLAIN", "ENT_PLAIN", "600888", "SSE", "CN", 1, "active"),
        ],
    )
    con.executemany(
        "INSERT INTO universe_membership VALUES (?, ?, ?)",
        [("UNI_ARCH", "ENT_PIPE", "active"), ("UNI_ARCH", "ENT_TRAP", "active"), ("UNI_ARCH", "ENT_PLAIN", "active")],
    )
    con.commit()
    con.close()

    def _p(status: str, score: float | None, trend: str = "stable") -> str:
        return json.dumps({
            "answer": {
                "status": status,
                "score": score,
                "confidence": "high",
                "trend": trend,
                "summary": f"{status}:{score}",
                "evidence": [],
            }
        }, ensure_ascii=False)

    con = sqlite3.connect(obs_db)
    con.executescript(
        """
        CREATE TABLE quick_scan_observation (
            observation_id TEXT PRIMARY KEY, entity_id TEXT, security_id TEXT, question_id TEXT,
            scope TEXT, observed_at TEXT, information_cutoff TEXT, provider TEXT, model_resolved TEXT,
            answer_status TEXT, reported_score REAL, qualification_status TEXT, publication_status TEXT,
            import_sequence INTEGER, payload_json TEXT
        );
        """
    )
    rows = [
        # ENT_PIPE: core IQS_05=8.0, verified ARCH_01=9.0 + partial ARCH_02=5.5 + not_applicable ARCH_04
        ("p1", "ENT_PIPE", "SEC_PIPE", "IQS_05", "entity", "2026-12-23T10:00:00Z", "2026-12-23", "glm", "glm-5.4", "scored", 8.0, "review_pending", "published", 1, _p("scored", 8.0, "improving")),
        ("p2", "ENT_PIPE", "SEC_PIPE", "ARCH_01", "entity", "2026-12-23T10:00:00Z", "2026-12-23", "glm", "glm-5.4", "scored", 9.0, "review_pending", "published", 2, _p("scored", 9.0, "deteriorating")),
        ("p3", "ENT_PIPE", "SEC_PIPE", "ARCH_02", "entity", "2026-12-23T10:00:00Z", "2026-12-23", "glm", "glm-5.4", "scored", 5.5, "review_pending", "published", 3, _p("scored", 5.5, "stable")),
        ("p4", "ENT_PIPE", "SEC_PIPE", "ARCH_04", "entity", "2026-12-23T10:00:00Z", "2026-12-23", "glm", "glm-5.4", "not_applicable", None, "review_pending", "published", 4, _p("not_applicable", None)),
        # ENT_TRAP: core IQS_05=7.0, trap ARCH_01=2.0 (must NOT pollute quality_score=7.0!) + verified ARCH_03=8.0
        ("t1", "ENT_TRAP", "SEC_TRAP", "IQS_05", "entity", "2026-12-23T10:00:00Z", "2026-12-23", "glm", "glm-5.4", "scored", 7.0, "review_pending", "published", 5, _p("scored", 7.0)),
        ("t2", "ENT_TRAP", "SEC_TRAP", "ARCH_01", "entity", "2026-12-23T10:00:00Z", "2026-12-23", "glm", "glm-5.4", "scored", 2.0, "review_pending", "published", 6, _p("scored", 2.0)),
        ("t3", "ENT_TRAP", "SEC_TRAP", "ARCH_03", "entity", "2026-12-23T10:00:00Z", "2026-12-23", "glm", "glm-5.4", "scored", 8.0, "review_pending", "published", 7, _p("scored", 8.0)),
        # ENT_PLAIN: core IQS_05=7.5, all archetypes not_applicable
        ("n1", "ENT_PLAIN", "SEC_PLAIN", "IQS_05", "entity", "2026-12-23T10:00:00Z", "2026-12-23", "glm", "glm-5.4", "scored", 7.5, "review_pending", "published", 8, _p("scored", 7.5)),
        ("n2", "ENT_PLAIN", "SEC_PLAIN", "ARCH_01", "entity", "2026-12-23T10:00:00Z", "2026-12-23", "glm", "glm-5.4", "not_applicable", None, "review_pending", "published", 9, _p("not_applicable", None)),
    ]
    con.executemany(
        "INSERT INTO quick_scan_observation VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        rows,
    )
    con.commit()
    con.close()

    cfg = {
        "workspace_root": str(ws),
        "state_root": str(state_root),
        "universe_id": "UNI_ARCH",
        "prepare": {
            "module_package_id": "pkg_8d5c273d43056eb8eb91c66d5450ea5b9206145f81c6c7e8f1d42aa9e874ea0b",
        },
    }

    lb_all = ins.read_leaderboard(cfg, iqs_root=ROOT, sort_by="quality_score", sort_dir="desc")
    by_id = {row["entity_id"]: row for row in lb_all["items"]}

    # Diagnostic isolation: ARCH_01..04 do not alter core quality_score or trend counts
    assert by_id["ENT_PIPE"]["quality_score"] == 8.0
    assert by_id["ENT_PIPE"]["improving_count"] == 1
    assert by_id["ENT_PIPE"]["deteriorating_count"] == 0
    assert by_id["ENT_TRAP"]["quality_score"] == 7.0
    assert by_id["ENT_PLAIN"]["moat_archetypes"] == []

    # Badge extraction skips not_applicable and sorts highest score first
    assert by_id["ENT_PIPE"]["moat_archetypes"] == [
        {"archetype": "friendly_middleman", "question_id": "ARCH_01", "label": "友好中介", "score": 9.0, "tier": "verified"},
        {"archetype": "critical_component", "question_id": "ARCH_02", "label": "低占比关键部件", "score": 5.5, "tier": "partial"},
    ]
    assert by_id["ENT_TRAP"]["moat_archetypes"] == [
        {"archetype": "razor_blade", "question_id": "ARCH_03", "label": "高值耗材/售后", "score": 8.0, "tier": "verified"},
        {"archetype": "friendly_middleman", "question_id": "ARCH_01", "label": "友好中介", "score": 2.0, "tier": "trap"},
    ]

    # Universe-wide archetype counts
    avail = {a["archetype"]: a for a in lb_all["available_moat_archetypes"]}
    assert avail["friendly_middleman"]["verified_count"] == 1
    assert avail["friendly_middleman"]["scored_count"] == 2
    assert avail["critical_component"]["verified_count"] == 0
    assert avail["critical_component"]["scored_count"] == 1
    assert avail["razor_blade"]["verified_count"] == 1
    assert avail["network_effects"]["scored_count"] == 0

    # Filters: any_verified (>=7 default), specific archetype (>=7 default), specific with min=0 (includes trap)
    any_ver = ins.read_leaderboard(cfg, iqs_root=ROOT, moat_archetype="any_verified", sort_by="quality_score")
    assert [row["entity_id"] for row in any_ver["items"]] == ["ENT_PIPE", "ENT_TRAP"]

    fm_ver = ins.read_leaderboard(cfg, iqs_root=ROOT, moat_archetype="friendly_middleman")
    assert [row["entity_id"] for row in fm_ver["items"]] == ["ENT_PIPE"]

    fm_all = ins.read_leaderboard(cfg, iqs_root=ROOT, moat_archetype="friendly_middleman", min_archetype_score=0.0)
    assert {row["entity_id"] for row in fm_all["items"]} == {"ENT_PIPE", "ENT_TRAP"}

    cc_partial = ins.read_leaderboard(cfg, iqs_root=ROOT, moat_archetype="critical_component", min_archetype_score=5.0)
    assert [row["entity_id"] for row in cc_partial["items"]] == ["ENT_PIPE"]

    with pytest.raises(ins.ProductError):
        ins.read_leaderboard(cfg, iqs_root=ROOT, moat_archetype="unknown_archetype")
    with pytest.raises(ins.ProductError):
        ins.read_leaderboard(cfg, iqs_root=ROOT, moat_archetype="friendly_middleman", min_archetype_score=11.0)

    # HTTP route layer forwards moat_archetype & min_archetype_score cleanly
    from iqs_scan.workbench.dashboard_service import DashboardService

    cfg_path = tmp_path / "dash_arch.json"
    cfg_path.write_text(json.dumps(cfg), encoding="utf-8")
    svc = DashboardService(ROOT, config_path=cfg_path)
    code_ok, wire_ok = svc.dispatch(
        "GET",
        "/api/product/leaderboard?moat_archetype=friendly_middleman&min_archetype_score=0",
    )
    assert code_ok == 200
    assert {row["entity_id"] for row in wire_ok["data"]["items"]} == {"ENT_PIPE", "ENT_TRAP"}
    code_ver, wire_ver = svc.dispatch("GET", "/api/product/leaderboard?moat_archetype=any_verified")
    assert code_ver == 200
    assert [row["entity_id"] for row in wire_ver["data"]["items"]] == ["ENT_PIPE", "ENT_TRAP"]
    code_bad, _ = svc.dispatch("GET", "/api/product/leaderboard?moat_archetype=bogus")
    assert code_bad == 400


def test_leaderboard_v360_seven_moat_archetypes_and_aerospace_sector(tmp_path: Path):
    ws = tmp_path / "ws_v360"
    qdir = ws / "data" / "quick_scan"
    qdir.mkdir(parents=True)
    state_root = tmp_path / "state_v360"
    state_root.mkdir()

    scan_db = qdir / "scan.sqlite"
    con = sqlite3.connect(scan_db)
    con.executescript(
        """
        CREATE TABLE quick_scan_entity (
            entity_id TEXT PRIMARY KEY,
            canonical_name TEXT,
            incorporation_country TEXT,
            identity_state TEXT
        );
        CREATE TABLE quick_scan_security (
            security_id TEXT PRIMARY KEY,
            entity_id TEXT,
            market TEXT,
            exchange TEXT,
            ticker TEXT,
            currency TEXT,
            listing_status TEXT
        );
        CREATE TABLE quick_scan_member (
            universe_id TEXT,
            entity_id TEXT,
            membership_status TEXT,
            priority INTEGER
        );
        """
    )
    con.executemany(
        "INSERT INTO quick_scan_entity VALUES (?, ?, ?, ?)",
        [
            ("ENT_CLUB", "ScaleClub Co", "US", "active"),
            ("ENT_AERO", "AeroDefense Co", "CN", "active"),
        ],
    )
    con.executemany(
        "INSERT INTO quick_scan_security VALUES (?, ?, ?, ?, ?, ?, ?)",
        [
            ("SEC_CLUB", "ENT_CLUB", "US", "NASDAQ", "CLUB", "USD", "active"),
            ("SEC_AERO", "ENT_AERO", "CN", "SSE", "600893", "CNY", "active"),
        ],
    )
    con.executemany(
        "INSERT INTO quick_scan_member VALUES (?, ?, ?, ?)",
        [
            ("UNI_360", "ENT_CLUB", "active", 1),
            ("UNI_360", "ENT_AERO", "active", 2),
        ],
    )
    con.commit()
    con.close()

    def _p(status: str, score: int | None) -> str:
        return json.dumps({
            "answer": {
                "status": status,
                "score": score,
                "confidence": "high",
                "trend": "stable",
                "summary": f"summary {status}",
            }
        })

    obs_db = qdir / "scan_observations.sqlite"
    con = sqlite3.connect(obs_db)
    con.executescript(
        """
        CREATE TABLE quick_scan_observation (
            observation_id TEXT PRIMARY KEY,
            entity_id TEXT,
            security_id TEXT,
            question_id TEXT,
            scope TEXT,
            observed_at TEXT,
            information_cutoff TEXT,
            provider TEXT,
            model_resolved TEXT,
            answer_status TEXT,
            reported_score REAL,
            review_status TEXT,
            publication_status TEXT,
            import_sequence INTEGER,
            payload_json TEXT
        );
        """
    )
    con.executemany(
        "INSERT INTO quick_scan_observation VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            ("c1", "ENT_CLUB", "SEC_CLUB", "IQS_05", "entity", "2026-12-24T10:00:00Z", "2026-12-24", "glm", "glm-5.4", "scored", 8.0, "review_pending", "published", 1, _p("scored", 8)),
            ("c2", "ENT_CLUB", "SEC_CLUB", "ARCH_05", "entity", "2026-12-24T10:00:00Z", "2026-12-24", "glm", "glm-5.4", "scored", 9.0, "review_pending", "published", 2, _p("scored", 9)),
            ("c3", "ENT_CLUB", "SEC_CLUB", "ARCH_06", "entity", "2026-12-24T10:00:00Z", "2026-12-24", "glm", "glm-5.4", "scored", 7.0, "review_pending", "published", 3, _p("scored", 7)),
            ("a1", "ENT_AERO", "SEC_AERO", "IQS_05", "entity", "2026-12-24T10:00:00Z", "2026-12-24", "glm", "glm-5.4", "scored", 7.0, "review_pending", "published", 4, _p("scored", 7)),
            ("a2", "ENT_AERO", "SEC_AERO", "ARCH_07", "entity", "2026-12-24T10:00:00Z", "2026-12-24", "glm", "glm-5.4", "scored", 8.0, "review_pending", "published", 5, _p("scored", 8)),
        ],
    )
    con.commit()
    con.close()

    cfg = {
        "workspace_root": str(ws),
        "state_root": str(state_root),
        "universe_id": "UNI_360",
        "prepare": {
            "module_package_id": "pkg_435f7789dc3e72167b77fcb71443e9143b19f1af15d3d58dd4cb7f769b9d4ed9",
            "routing_profiles": {
                "prof_aero": {
                    "entity_id": "ENT_AERO",
                    "verified_facts": [
                        {"module_id": "aerospace_defense", "confidence": "high"},
                    ],
                },
            },
        },
    }

    lb = ins.read_leaderboard(cfg, iqs_root=ROOT, sort_by="quality_score", sort_dir="desc")
    assert [a["archetype"] for a in lb["available_moat_archetypes"]] == [
        "friendly_middleman",
        "critical_component",
        "razor_blade",
        "network_effects",
        "scale_shared",
        "toll_pricing",
        "workflow_lockin",
    ]
    by_id = {row["entity_id"]: row for row in lb["items"]}
    assert by_id["ENT_AERO"]["sector"] == "aerospace_defense"
    assert by_id["ENT_AERO"]["sector_label"] == "国防军工与航空航天"
    assert by_id["ENT_CLUB"]["quality_score"] == 8.0
    assert [t["archetype"] for t in by_id["ENT_CLUB"]["moat_archetypes"]] == ["scale_shared", "toll_pricing"]
    assert [t["archetype"] for t in by_id["ENT_AERO"]["moat_archetypes"]] == ["workflow_lockin"]

    for arch_key, expected_eids in (
        ("scale_shared", ["ENT_CLUB"]),
        ("toll_pricing", ["ENT_CLUB"]),
        ("workflow_lockin", ["ENT_AERO"]),
        ("any_verified", ["ENT_CLUB", "ENT_AERO"]),
    ):
        filtered = ins.read_leaderboard(cfg, iqs_root=ROOT, moat_archetype=arch_key, sort_by="quality_score")
        assert [row["entity_id"] for row in filtered["items"]] == expected_eids
    assert by_id["ENT_CLUB"]["lens_alerts"] == []
    assert by_id["ENT_AERO"]["lens_alerts"] == []


def test_leaderboard_surfaces_lens_alerts_and_supports_exclude_lens_alerts_filter(tmp_path: Path):
    from iqs_scan.workbench.dashboard_service import DashboardService

    ws = tmp_path / "ws_alerts"
    qdir = ws / "data" / "quick_scan"
    qdir.mkdir(parents=True)
    state_root = tmp_path / "state_alerts"
    state_root.mkdir()

    scan_db = qdir / "scan.sqlite"
    con = sqlite3.connect(scan_db)
    con.executescript(
        """
        CREATE TABLE quick_scan_entity (
            entity_id TEXT PRIMARY KEY, canonical_name TEXT,
            incorporation_country TEXT, identity_state TEXT
        );
        CREATE TABLE quick_scan_security (
            security_id TEXT PRIMARY KEY, entity_id TEXT,
            market TEXT, exchange TEXT, ticker TEXT,
            currency TEXT, listing_status TEXT
        );
        CREATE TABLE quick_scan_member (
            universe_id TEXT, entity_id TEXT,
            membership_status TEXT, priority INTEGER
        );
        """
    )
    con.executemany(
        "INSERT INTO quick_scan_entity VALUES (?, ?, ?, ?)",
        [
            ("ENT_CLEAN", "Clean Compounder", "US", "active"),
            ("ENT_SLOW_TRAP", "SlowBleed Semi", "US", "active"),
            ("ENT_REDFLAG", "Compressed Fraud", "CN", "active"),
        ],
    )
    con.executemany(
        "INSERT INTO quick_scan_security VALUES (?, ?, ?, ?, ?, ?, ?)",
        [
            ("SEC_CLEAN", "ENT_CLEAN", "US", "NASDAQ", "CLN", "USD", "active"),
            ("SEC_TRAP", "ENT_SLOW_TRAP", "US", "NASDAQ", "INTC", "USD", "active"),
            ("SEC_RF", "ENT_REDFLAG", "CN", "SSE", "600518", "CNY", "active"),
        ],
    )
    con.executemany(
        "INSERT INTO quick_scan_member VALUES (?, ?, ?, ?)",
        [
            ("UNI_ALERTS", "ENT_CLEAN", "active", 1),
            ("UNI_ALERTS", "ENT_SLOW_TRAP", "active", 2),
            ("UNI_ALERTS", "ENT_REDFLAG", "active", 3),
        ],
    )
    con.commit()
    con.close()

    def _p(score: int) -> str:
        return json.dumps({
            "answer": {
                "status": "scored",
                "score": score,
                "confidence": "high",
                "trend": "stable",
                "summary": f"score={score}",
            }
        })

    obs_db = qdir / "scan_observations.sqlite"
    con = sqlite3.connect(obs_db)
    con.executescript(
        """
        CREATE TABLE quick_scan_observation (
            observation_id TEXT PRIMARY KEY, entity_id TEXT, security_id TEXT, question_id TEXT,
            scope TEXT, observed_at TEXT, information_cutoff TEXT, provider TEXT, model_resolved TEXT,
            answer_status TEXT, reported_score REAL, qualification_status TEXT, publication_status TEXT,
            import_sequence INTEGER, payload_json TEXT
        );
        """
    )
    con.executemany(
        "INSERT INTO quick_scan_observation VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            # ENT_CLEAN: high core + high lens -> ZERO lens_alerts
            ("a1", "ENT_CLEAN", "SEC_CLEAN", "IQS_05", "entity", "2026-12-24T10:00:00Z", "2026-12-24", "glm", "glm-5.4", "scored", 8.0, "review_pending", "published", 1, _p(8)),
            ("a2", "ENT_CLEAN", "SEC_CLEAN", "SHYIELD_01", "entity", "2026-12-24T10:00:00Z", "2026-12-24", "glm", "glm-5.4", "scored", 8.0, "review_pending", "published", 2, _p(8)),
            ("a3", "ENT_CLEAN", "SEC_CLEAN", "SHYIELD_02", "entity", "2026-12-24T10:00:00Z", "2026-12-24", "glm", "glm-5.4", "scored", 9.0, "review_pending", "published", 3, _p(9)),
            # ENT_SLOW_TRAP: NO critical veto (IQS_12=8), yet semi_foundry_osat_deep=3.33 (severe) + shareholder_yield=4.33 (warning)
            ("b1", "ENT_SLOW_TRAP", "SEC_TRAP", "IQS_05", "entity", "2026-12-24T10:00:00Z", "2026-12-24", "glm", "glm-5.4", "scored", 6.0, "review_pending", "published", 4, _p(6)),
            ("b2", "ENT_SLOW_TRAP", "SEC_TRAP", "IQS_12", "entity", "2026-12-24T10:00:00Z", "2026-12-24", "glm", "glm-5.4", "scored", 8.0, "review_pending", "published", 5, _p(8)),
            ("b3", "ENT_SLOW_TRAP", "SEC_TRAP", "SEMIFAB_01", "entity", "2026-12-24T10:00:00Z", "2026-12-24", "glm", "glm-5.4", "scored", 3.0, "review_pending", "published", 6, _p(3)),
            ("b4", "ENT_SLOW_TRAP", "SEC_TRAP", "SEMIFAB_02", "entity", "2026-12-24T10:00:00Z", "2026-12-24", "glm", "glm-5.4", "scored", 4.0, "review_pending", "published", 7, _p(4)),
            ("b5", "ENT_SLOW_TRAP", "SEC_TRAP", "SEMIFAB_03", "entity", "2026-12-24T10:00:00Z", "2026-12-24", "glm", "glm-5.4", "scored", 3.0, "review_pending", "published", 8, _p(3)),
            ("b6", "ENT_SLOW_TRAP", "SEC_TRAP", "SHYIELD_01", "entity", "2026-12-24T10:00:00Z", "2026-12-24", "glm", "glm-5.4", "scored", 5.0, "review_pending", "published", 9, _p(5)),
            ("b7", "ENT_SLOW_TRAP", "SEC_TRAP", "SHYIELD_02", "entity", "2026-12-24T10:00:00Z", "2026-12-24", "glm", "glm-5.4", "scored", 4.0, "review_pending", "published", 10, _p(4)),
            ("b8", "ENT_SLOW_TRAP", "SEC_TRAP", "SHYIELD_03", "entity", "2026-12-24T10:00:00Z", "2026-12-24", "glm", "glm-5.4", "scored", 4.0, "review_pending", "published", 11, _p(4)),
            # ENT_REDFLAG: LLM-compressed IQS_12=4 (bypasses <=3 veto cap!), but accounting_redflags_deep avg=4.33 -> SEVERE red_flag alert!
            ("c1", "ENT_REDFLAG", "SEC_RF", "IQS_12", "entity", "2026-12-24T10:00:00Z", "2026-12-24", "glm", "glm-5.4", "scored", 4.0, "review_pending", "published", 12, _p(4)),
            ("c2", "ENT_REDFLAG", "SEC_RF", "ACCTFLAG_01", "entity", "2026-12-24T10:00:00Z", "2026-12-24", "glm", "glm-5.4", "scored", 4.0, "review_pending", "published", 13, _p(4)),
            ("c3", "ENT_REDFLAG", "SEC_RF", "ACCTFLAG_02", "entity", "2026-12-24T10:00:00Z", "2026-12-24", "glm", "glm-5.4", "scored", 4.0, "review_pending", "published", 14, _p(4)),
            ("c4", "ENT_REDFLAG", "SEC_RF", "ACCTFLAG_03", "entity", "2026-12-24T10:00:00Z", "2026-12-24", "glm", "glm-5.4", "scored", 5.0, "review_pending", "published", 15, _p(5)),
        ],
    )
    con.commit()
    con.close()

    cfg = {
        "workspace_root": str(ws),
        "state_root": str(state_root),
        "universe_id": "UNI_ALERTS",
        "prepare": {
            "module_package_id": "pkg_435f7789dc3e72167b77fcb71443e9143b19f1af15d3d58dd4cb7f769b9d4ed9",
        },
    }

    lb_all = ins.read_leaderboard(cfg, iqs_root=ROOT, sort_by="quality_score")
    by_id = {row["entity_id"]: row for row in lb_all["items"]}
    assert by_id["ENT_CLEAN"]["lens_alerts"] == []
    # Slow-bleed trap has NO hard veto, yet gets severe subtype alert first + warning yield alert second
    assert by_id["ENT_SLOW_TRAP"]["veto_flags"] == []
    assert by_id["ENT_SLOW_TRAP"]["lens_alerts"] == [
        {
            "module_id": "semi_foundry_osat_deep",
            "label": "晶圆代工封测",
            "category": "subtype",
            "severity": "severe",
            "avg_score": 3.33,
            "min_score": 3.0,
            "scored_count": 3,
        },
        {
            "module_id": "shareholder_yield_asset_deep",
            "label": "隐蔽资产/股东回报",
            "category": "alpha",
            "severity": "warning",
            "avg_score": 4.33,
            "min_score": 4.0,
            "scored_count": 3,
        },
    ]
    # Compressed fraud bypasses <=3 veto cap, yet red_flag lens avg=4.33 triggers severe alert
    assert by_id["ENT_REDFLAG"]["veto_capped"] is False
    assert by_id["ENT_REDFLAG"]["lens_alerts"] == [
        {
            "module_id": "accounting_redflags_deep",
            "label": "财务排雷",
            "category": "red_flag",
            "severity": "severe",
            "avg_score": 4.33,
            "min_score": 4.0,
            "scored_count": 3,
        }
    ]

    # exclude_lens_alerts hides both alerted traps and preserves clean compounder
    lb_clean = ins.read_leaderboard(cfg, iqs_root=ROOT, exclude_lens_alerts=True)
    assert [row["entity_id"] for row in lb_clean["items"]] == ["ENT_CLEAN"]

    # HTTP route forwarding check
    cfg_path = tmp_path / "dash_alerts.json"
    cfg_path.write_text(json.dumps(cfg), encoding="utf-8")
    svc = DashboardService(ROOT, config_path=cfg_path)
    code, wire = svc.dispatch("GET", "/api/product/leaderboard?exclude_lens_alerts=true")
    assert code == 200
    assert [row["entity_id"] for row in wire["data"]["items"]] == ["ENT_CLEAN"]

    # Company detail answers endpoint exposes identical quality/veto/archetype/lens_alerts parity
    detail_trap = ins.read_company_answers(cfg, "ENT_SLOW_TRAP", iqs_root=ROOT)
    assert detail_trap["quality_score"] == by_id["ENT_SLOW_TRAP"]["quality_score"]
    assert detail_trap["veto_flags"] == []
    assert detail_trap["veto_capped"] is False
    assert detail_trap["moat_archetypes"] == []
    assert detail_trap["lens_alerts"] == by_id["ENT_SLOW_TRAP"]["lens_alerts"]

    code_det, wire_det = svc.dispatch("GET", "/api/product/company/answers?id=ENT_REDFLAG")
    assert code_det == 200
    assert wire_det["data"]["lens_alerts"] == by_id["ENT_REDFLAG"]["lens_alerts"]
    assert wire_det["data"]["quality_score"] == by_id["ENT_REDFLAG"]["quality_score"]




