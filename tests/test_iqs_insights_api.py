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
