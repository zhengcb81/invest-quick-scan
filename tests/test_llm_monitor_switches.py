"""Tests for IQS background LLM model switchboard and multi-window telemetry."""
from __future__ import annotations

import json
import sqlite3
from datetime import datetime, timedelta, timezone
from pathlib import Path

from iqs_scan.workbench.fast_runner import FastBudgetLedger
from iqs_scan.workbench.llm_telemetry import (
    IQS_LLM_TELEMETRY_SCHEMA,
    read_iqs_llm_telemetry,
)
from iqs_scan.workbench.model_switches import (
    SWITCHES_SCHEMA_VERSION,
    is_provider_disabled,
    read_model_switches,
)


def _write_switches(path: Path, providers: dict) -> None:
    path.write_text(
        json.dumps(
            {
                "schema_version": SWITCHES_SCHEMA_VERSION,
                "updated_at": "2027-01-02T12:00:00Z",
                "providers": providers,
            },
            ensure_ascii=False,
        ),
        encoding="utf-8",
    )


def test_iqs_model_switches_missing_corrupt_and_scoped(tmp_path: Path) -> None:
    missing = tmp_path / "missing.json"
    assert is_provider_disabled("glm", switches_path=missing) is False
    assert read_model_switches(switches_path=missing) == {}

    corrupt = tmp_path / "corrupt.json"
    corrupt.write_text("not-json", encoding="utf-8")
    assert is_provider_disabled("glm", switches_path=corrupt) is False

    switches = tmp_path / "switches.json"
    now = datetime(2027, 1, 2, 12, 0, 0, tzinfo=timezone.utc)
    _write_switches(
        switches,
        {
            "glm": {
                "disabled": True,
                "scopes": ["invest_quick_scan"],
                "auto_reenable_at": "2027-01-02T13:00:00Z",
            },
            "minimax": {
                "disabled": True,
                "scopes": ["company_wiki"],
            },
        },
    )
    assert is_provider_disabled("glm", worker="invest_quick_scan", switches_path=switches, now=now) is True
    assert is_provider_disabled("glm", worker="company_wiki", switches_path=switches, now=now) is False
    assert is_provider_disabled("glm", worker="invest_quick_scan", switches_path=switches, now=now + timedelta(hours=2)) is False
    assert is_provider_disabled("minimax", worker="invest_quick_scan", switches_path=switches, now=now) is False


def test_read_iqs_llm_telemetry_windows_and_stuck_detection(tmp_path: Path) -> None:
    state_root = tmp_path / "state"
    ws_root = tmp_path / "ws"
    obs_dir = ws_root / "data" / "quick_scan"
    state_root.mkdir(parents=True)
    obs_dir.mkdir(parents=True)

    iqs_root = tmp_path / "iqs_repo"
    (iqs_root / "config").mkdir(parents=True)
    (iqs_root / "config" / "models.json").write_text(
        json.dumps(
            {
                "models": [
                    {"provider": "glm", "model": "glm-5.4", "input_rate": 0.0, "output_rate": 0.0},
                    {"provider": "minimax", "model": "MiniMax-M4", "input_rate": 0.0, "output_rate": 0.0},
                ]
            }
        ),
        encoding="utf-8",
    )

    now = datetime(2027, 1, 2, 12, 0, 0, tzinfo=timezone.utc)
    three_days_ago = now - timedelta(days=3)

    work_db = state_root / "work.sqlite"
    t_box = [three_days_ago.timestamp()]
    ledger = FastBudgetLedger(
        work_db,
        daily_cap_micros=2_000_000,
        policy_id="pol-1",
        policy_version="1.0",
        zero_cost_models=frozenset({("glm", "glm-5.4"), ("minimax", "minimax-m4")}),
        now_epoch_fn=lambda: t_box[0],
    )
    a1 = ledger.begin_attempt(
        route_id="glm-54",
        provider="glm",
        model_requested="glm-5.4",
        quota_group="glm-coding",
        reserved_cost_micros=1,
        pricing_ref="glm-zero",
        is_zero_cost=True,
    )
    t_box[0] += 8.0
    ledger.settle_attempt(a1, http_status_code=200, actual_cost_micros=0, cost_source_ref="glm-zero")

    t_box[0] = (now - timedelta(minutes=2)).timestamp()
    a2 = ledger.begin_attempt(
        route_id="deepseek-search",
        provider="deepseek_search",
        model_requested="external_retrieval_v1",
        quota_group="deepseek_tools_search",
        reserved_cost_micros=700,
        pricing_ref="ds-search",
        is_zero_cost=False,
    )
    t_box[0] += 1.5
    ledger.settle_attempt(a2, http_status_code=200, actual_cost_micros=700, cost_source_ref="ds-search")

    # Observations DB
    obs_db = obs_dir / "scan_observations.sqlite"
    con = sqlite3.connect(str(obs_db))
    con.execute("CREATE TABLE quick_scan_observation (entity_id TEXT, observed_at TEXT)")
    con.execute("INSERT INTO quick_scan_observation VALUES (?, ?)", ("ENT_1", three_days_ago.strftime("%Y-%m-%dT%H:%M:%SZ")))
    con.execute("INSERT INTO quick_scan_observation VALUES (?, ?)", ("ENT_2", (now - timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%SZ")))
    con.commit()
    con.close()

    (state_root / "iqs-background-status.json").write_text(
        json.dumps({
            "tick_id": "fast-tick-1",
            "started_at": (now - timedelta(minutes=3)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "finished_at": (now - timedelta(minutes=1)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            "status": "ok",
            "stop_reason": "queue_empty",
            "active_stage": "basic",
            "universe_total": 214,
            "scanned_complete": 120,
            "incomplete_count": 10,
            "unscanned_count": 84,
            "companies": [],
        }),
        encoding="utf-8",
    )

    cfg = {
        "state_root": str(state_root),
        "workspace_root": str(ws_root),
        "universe_id": "UNI_TEST",
    }
    switches = tmp_path / "switches.json"

    snap_today = read_iqs_llm_telemetry(
        cfg, iqs_root=iqs_root, window="today", switches_path=switches, now_fn=lambda: now
    )
    assert snap_today["schema_version"] == IQS_LLM_TELEMETRY_SCHEMA
    assert snap_today["llm_summary"]["search_calls"] == 1
    assert snap_today["llm_summary"]["llm_calls"] == 0
    assert snap_today["budget"]["today_spent_usd"] == 0.0007
    assert snap_today["coverage"]["window_observations_written"] == 1
    assert snap_today["coverage"]["all_time_observations"] == 2
    assert snap_today["health"]["stuck"] is False
    assert len(snap_today["daily_series"]) == 1

    snap_7d = read_iqs_llm_telemetry(
        cfg, iqs_root=iqs_root, window="7d", switches_path=switches, now_fn=lambda: now
    )
    assert snap_7d["llm_summary"]["total_calls"] == 2
    assert snap_7d["llm_summary"]["llm_calls"] == 1
    assert snap_7d["coverage"]["window_observations_written"] == 2
    assert len(snap_7d["daily_series"]) == 7

    # Simulate an orphaned in_flight attempt 20 minutes ago -> must detect stuck!
    t_box[0] = (now - timedelta(minutes=20)).timestamp()
    ledger.begin_attempt(
        route_id="glm-54",
        provider="glm",
        model_requested="glm-5.4",
        quota_group="glm-coding",
        reserved_cost_micros=1,
        pricing_ref="glm-zero",
        is_zero_cost=True,
    )
    snap_stuck = read_iqs_llm_telemetry(
        cfg, iqs_root=iqs_root, window="today", switches_path=switches, now_fn=lambda: now
    )
    assert snap_stuck["health"]["stuck"] is True
    assert snap_stuck["worker_state"] == "stuck"
    assert "in_flight_stale" in snap_stuck["health"]["reason_codes"]

    # Disabling both GLM and MiniMax puts healthy worker into paused_by_user
    _write_switches(
        switches,
        {
            "glm": {"disabled": True, "scopes": ["all"]},
            "minimax": {"disabled": True, "scopes": ["all"]},
        },
    )
    snap_paused = read_iqs_llm_telemetry(
        cfg, iqs_root=iqs_root, window="today", switches_path=switches, now_fn=lambda: now
    )
    assert "all_models_disabled_by_user" in snap_paused["health"]["reason_codes"]
