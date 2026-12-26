"""Tests for the headless finite single-tick background worker and 3-tier Flash model config."""
from __future__ import annotations

import json
import os
import sqlite3
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as xml_et

import pytest

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

from iqs_scan.providers import model_config, model_invocation  # noqa: E402
from iqs_scan.workbench import background_worker as bw  # noqa: E402
from iqs_scan.workbench.dashboard_locks import control_lock  # noqa: E402

_TASK_NS = {"t": "http://schemas.microsoft.com/windows/2004/02/mit/task"}


def _create_work_db(
    path: Path,
    rows: list[tuple[Any, ...]],
    *,
    include_currency: bool = True,
) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    try:
        if include_currency:
            conn.execute(
                """
                CREATE TABLE quick_scan_budget_attempt (
                    budget_attempt_id TEXT PRIMARY KEY,
                    currency TEXT NOT NULL DEFAULT 'USD',
                    status TEXT NOT NULL,
                    reserved_cost_micros INTEGER NOT NULL,
                    actual_cost_micros INTEGER,
                    created_at REAL NOT NULL,
                    send_intent_at REAL
                )
                """
            )
            conn.executemany(
                """
                INSERT INTO quick_scan_budget_attempt (
                    budget_attempt_id, currency, status, reserved_cost_micros,
                    actual_cost_micros, created_at, send_intent_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?)
                """,
                rows,
            )
        else:
            conn.execute(
                """
                CREATE TABLE quick_scan_budget_attempt (
                    budget_attempt_id TEXT PRIMARY KEY,
                    status TEXT NOT NULL,
                    reserved_cost_micros INTEGER NOT NULL,
                    actual_cost_micros INTEGER,
                    created_at REAL NOT NULL,
                    send_intent_at REAL
                )
                """
            )
            conn.executemany(
                """
                INSERT INTO quick_scan_budget_attempt (
                    budget_attempt_id, status, reserved_cost_micros,
                    actual_cost_micros, created_at, send_intent_at
                ) VALUES (?, ?, ?, ?, ?, ?)
                """,
                rows,
            )
        conn.commit()
    finally:
        conn.close()
    return path


def _write_dashboard_config(
    tmp_path: Path,
    *,
    execution_bundles: dict[str, Any] | None = None,
    prepare_extra: dict[str, Any] | None = None,
    universe_id: str = "UNI_TEST_01",
) -> tuple[Path, Path]:
    state_root = tmp_path / "state"
    workspace_root = tmp_path / "workspace"
    runtime_dir = tmp_path / "runtime"
    workspace_root.mkdir(parents=True, exist_ok=True)
    runtime_dir.mkdir(parents=True, exist_ok=True)
    config_path = tmp_path / "dashboard.local.json"
    doc: dict[str, Any] = {
        "schema_version": "1.0.0",
        "workspace_root": str(workspace_root),
        "workspace_kind": "isolated_research",
        "workspace_label": "test-workspace",
        "state_root": str(state_root),
        "runtime_dir": str(runtime_dir),
        "universe_id": universe_id,
        "execution_bundles": execution_bundles or {},
        "import_bundles": {},
        "prepare": prepare_extra or {},
        "batch": {"max_concurrency": 1},
        "timeout_seconds": 30,
    }
    config_path.write_text(json.dumps(doc, ensure_ascii=False, indent=2), encoding="utf-8")
    return config_path, state_root


def _synthetic_execution_bundle(tmp_path: Path, entity_id: str, bundle_id: str) -> dict[str, Any]:
    bundle_dir = tmp_path / "bundles" / bundle_id
    return {
        "entity_id": entity_id,
        "company": f"Synthetic Issuer {entity_id}",
        "provider": "minimax",
        "questions": str(bundle_dir / "questions.json"),
        "manifest": str(bundle_dir / "manifest.json"),
        "identity_snapshot": str(bundle_dir / "identity.json"),
        "c06_authority": str(bundle_dir / "authority.json"),
        "owner_config": str(bundle_dir / "owner-config.json"),
        "admission_config": str(bundle_dir / "admission.json"),
        "inspection_request": str(bundle_dir / "inspect.json"),
        "runtime_dir": str(tmp_path / "runtime"),
        "confirmation_id": f"rc2_{bundle_id}",
    }


def _assert_no_paths_or_secrets(payload: Any, *, forbidden_tokens: list[str]) -> None:
    serialized = json.dumps(payload, ensure_ascii=False)
    for token in forbidden_tokens:
        assert token not in serialized, f"Leaked forbidden token {token!r} in {serialized}"
    assert ":\\" not in serialized, f"Leaked Windows drive path in {serialized}"
    assert ":/" not in serialized, f"Leaked drive path in {serialized}"


# ---------------------------------------------------------------------------
# 1. Read-only daily UTC spend check & work.sqlite discovery
# ---------------------------------------------------------------------------
def test_read_work_db_daily_utc_spend_absent_does_not_create_file(tmp_path: Path):
    missing = tmp_path / "nonexistent" / "work.sqlite"
    assert bw.read_work_db_daily_utc_spend_micros(missing) == 0
    assert not missing.exists()
    assert not missing.parent.exists()
    assert bw.read_work_db_daily_utc_spend_micros(None) == 0


def test_read_work_db_daily_utc_spend_utc_cutoff_statuses_and_chinese_path(tmp_path: Path):
    now_dt = datetime(2026, 12, 16, 14, 30, 0, tzinfo=timezone.utc)
    midnight = datetime(2026, 12, 16, 0, 0, 0, tzinfo=timezone.utc).timestamp()
    db_path = tmp_path / "中文路径 测试" / "work.sqlite"
    _create_work_db(
        db_path,
        [
            # Before UTC midnight -> excluded
            ("a_old_settled", "USD", "settled", 900_000, 500_000, midnight - 60, midnight - 10),
            # Exact UTC midnight settled -> uses actual_cost_micros
            ("a_settled", "USD", "settled", 800_000, 125_000, midnight, midnight),
            # Reserved/in_flight/uncertain/outcome_uncertain/response_unpriced/failure_unpriced -> uses reserved_cost_micros
            ("a_reserved", "USD", "reserved", 200_000, None, midnight + 10, None),  # COALESCE fallback to created_at
            ("a_inflight", "USD", "in_flight", 150_000, None, midnight - 100, midnight + 5),  # send_intent_at wins
            ("a_uncertain", "USD", "uncertain", 75_000, None, midnight + 20, midnight + 20),
            ("a_outcome_uncertain", "USD", "outcome_uncertain", 50_000, None, midnight + 30, midnight + 30),
            ("a_unpriced", "USD", "response_unpriced", 100_000, None, midnight + 40, midnight + 40),
            ("a_fail_unpriced", "USD", "failure_unpriced", 77_000, None, midnight + 45, midnight + 45),
            # Non-USD row -> excluded from USD budget cap
            ("a_cny_settled", "CNY", "settled", 500_000, 500_000, midnight + 48, midnight + 48),
            # Ignored statuses -> contribute 0
            ("a_failed", "USD", "failed", 999_000, None, midnight + 50, midnight + 50),
            ("a_released", "USD", "released", 888_000, None, midnight + 60, midnight + 60),
        ],
    )
    total = bw.read_work_db_daily_utc_spend_micros(db_path, now_epoch=now_dt.timestamp())
    assert total == 125_000 + 200_000 + 150_000 + 75_000 + 50_000 + 100_000 + 77_000


def test_read_work_db_daily_utc_spend_fails_closed_on_corrupt_db_and_zero_on_empty_db(tmp_path: Path):
    # Empty fresh SQLite DB without quick_scan_budget_attempt table -> cleanly returns 0
    empty_db = tmp_path / "empty.sqlite"
    conn = sqlite3.connect(empty_db)
    conn.close()
    assert bw.read_work_db_daily_utc_spend_micros(empty_db) == 0

    # Corrupt existing work.sqlite -> MUST fail closed (raise sqlite3.Error), never return 0!
    corrupt_db = tmp_path / "corrupt.sqlite"
    corrupt_db.write_bytes(b"not a valid sqlite database file")
    with pytest.raises(sqlite3.Error):
        bw.read_work_db_daily_utc_spend_micros(corrupt_db)


def test_resolve_work_db_path_from_deployment_json_and_runtime_parent(tmp_path: Path):
    work_a = tmp_path / "ledger-a" / "work.sqlite"
    deployment = tmp_path / "deployment.json"
    deployment.write_text(json.dumps({"work_store": str(work_a)}), encoding="utf-8")
    assert bw.resolve_work_db_path({"prepare": {"admission_config": str(deployment)}}) == work_a

    # Fallback to runtime_dir.parent / work.sqlite when deployment.json is absent
    runtime_parent = tmp_path / "u25"
    runtime_dir = runtime_parent / "runtime"
    runtime_dir.mkdir(parents=True)
    work_b = runtime_parent / "work.sqlite"
    work_b.write_bytes(b"")
    assert bw.resolve_work_db_path({"runtime_dir": str(runtime_dir)}) == work_b


# ---------------------------------------------------------------------------
# 2. Lock contention & interactive dashboard contention
# ---------------------------------------------------------------------------
def test_lock_contention_returns_already_running_without_clobbering_status(tmp_path: Path):
    config_path, state_root = _write_dashboard_config(tmp_path)
    state_root.mkdir(parents=True, exist_ok=True)
    status_file = state_root / "iqs-background-status.json"
    runs_file = state_root / "iqs-background-runs.jsonl"
    sentinel = {"schema_version": bw.STATUS_SCHEMA_VERSION, "tick_id": "sentinel-previous"}
    status_file.write_text(json.dumps(sentinel), encoding="utf-8")

    with control_lock(state_root / "iqs-background-worker.lock"):
        result = bw.run_iqs_background_tick(
            config_path,
            iqs_root=tmp_path,
            spend_reader=lambda *_a, **_k: 0,
        )

    assert result["status"] == "already_running"
    assert result["stop_reason"] == "already_running"
    assert result["status"] in bw.CLEAN_EXIT_STATUSES
    assert json.loads(status_file.read_text(encoding="utf-8")) == sentinel
    assert not runs_file.exists()


@pytest.mark.parametrize("busy_source", ["task", "batch"])
def test_dashboard_busy_yields_cleanly_without_clobbering_status(tmp_path: Path, busy_source: str):
    config_path, state_root = _write_dashboard_config(tmp_path)
    state_root.mkdir(parents=True, exist_ok=True)
    status_file = state_root / "iqs-background-status.json"
    sentinel = {"schema_version": bw.STATUS_SCHEMA_VERSION, "tick_id": "keep-me"}
    status_file.write_text(json.dumps(sentinel), encoding="utf-8")

    class FakeOwner:
        def __init__(self, _cfg): pass
        def universe_list(self, _u): raise AssertionError("must not query owner when busy")
        def coverage(self): raise AssertionError("must not query coverage when busy")

    class FakeExecution:
        def __init__(self, _cfg): pass
        def tasks(self, **_k):
            if busy_source == "task":
                return {"tasks": [{"run_id": "run-1", "process_state": "running", "launcher_state": "running"}]}
            return {"tasks": [{"run_id": "run-0", "process_state": "process_exited", "exit_code": 0}]}

    class FakeBatch:
        def __init__(self, _exec, _dir): pass
        def list(self):
            if busy_source == "batch":
                return {"batches": [{"batch_id": "batch-1", "state": "needs_original_inspection", "persisted_state": "running"}]}
            return {"batches": []}

    result = bw.run_iqs_background_tick(
        config_path,
        iqs_root=tmp_path,
        owner_factory=FakeOwner,
        execution_factory=FakeExecution,
        batch_factory=FakeBatch,
        prepare_factory=lambda _c: (_ for _ in ()).throw(AssertionError("must not prepare when busy")),
        spend_reader=lambda *_a, **_k: 0,
    )

    assert result["status"] == "dashboard_busy"
    assert result["stop_reason"] == "dashboard_busy"
    assert result["status"] in bw.CLEAN_EXIT_STATUSES
    assert json.loads(status_file.read_text(encoding="utf-8")) == sentinel
    assert not (state_root / "iqs-background-runs.jsonl").exists()


# ---------------------------------------------------------------------------
# 3. Pre-company daily UTC USD cap stop
# ---------------------------------------------------------------------------
def test_daily_budget_cap_stops_before_any_company_launch(tmp_path: Path):
    config_path, state_root = _write_dashboard_config(tmp_path)

    class FakeOwner:
        def __init__(self, _cfg): pass
        def universe_list(self, _u):
            return {"members": [{"entity_id": "ENT_A", "membership_status": "active"}]}
        def coverage(self):
            return {"by_entity": {}}

    class FakeExecution:
        def __init__(self, _cfg): pass
        def tasks(self, **_k): return {"tasks": []}

    class FakeBatch:
        def __init__(self, _e, _d): pass
        def list(self): return {"batches": []}

    prepare_called = False

    def fail_prepare(_cfg):
        nonlocal prepare_called
        prepare_called = True
        raise AssertionError("prepare must not be called when daily cap reached")

    result = bw.run_iqs_background_tick(
        config_path,
        daily_usd_cap=2.00,
        iqs_root=tmp_path,
        owner_factory=FakeOwner,
        execution_factory=FakeExecution,
        batch_factory=FakeBatch,
        prepare_factory=fail_prepare,
        spend_reader=lambda *_a, **_k: 2_000_000,
    )

    assert not prepare_called
    assert result["status"] == "daily_budget_cap_reached"
    assert result["stop_reason"] == "daily_budget_cap_reached"
    assert result["today_spent_usd"] == 2.0
    assert result["daily_cap_usd"] == 2.0
    assert result["companies"] == []
    assert (state_root / "iqs-background-status.json").is_file()


# ---------------------------------------------------------------------------
# 4. Candidate prioritization, cooldown, and StockWiki search fallback
# ---------------------------------------------------------------------------
def test_candidate_selection_prioritizes_incomplete_nearest_completion_then_unscanned_and_skips_cooldown(tmp_path: Path):
    state_root = tmp_path / "state"
    state_root.mkdir(parents=True)
    now = datetime(2026, 12, 16, 12, 0, 0, tzinfo=timezone.utc)
    # ENT_UNSCANNED_COOL failed 1 day ago (within 3-day cooldown -> skipped)
    # ENT_OLD_FAIL failed 5 days ago (expired -> eligible)
    # ENT_RECOVERED failed 1 day ago, then succeeded 12h ago (-> eligible)
    history = [
        {
            "finished_at": "2026-12-11T10:00:00Z",
            "companies": [{"entity_id": "ENT_OLD_FAIL", "status": "failed"}],
        },
        {
            "finished_at": "2026-12-15T10:00:00Z",
            "companies": [
                {"entity_id": "ENT_UNSCANNED_COOL", "status": "prepare_blocked"},
                {"entity_id": "ENT_RECOVERED", "status": "prepare_blocked"},
            ],
        },
        {
            "finished_at": "2026-12-16T00:00:00Z",
            "companies": [{"entity_id": "ENT_RECOVERED", "status": "completed"}],
        },
    ]
    (state_root / "iqs-background-runs.jsonl").write_text(
        "\n".join(json.dumps(item) for item in history) + "\n", encoding="utf-8"
    )
    cooled = bw.cooled_down_entities(state_root, now_utc=now, cooldown_days=3)
    assert cooled == {"ENT_UNSCANNED_COOL"}

    class FakeOwner:
        def universe_list(self, _u):
            return {
                "members": [
                    {"entity_id": "ENT_REMOVED", "membership_status": "logically_removed"},
                    {"entity_id": "ENT_COMPLETE", "membership_status": "active"},
                    {"entity_id": "ENT_INCOMPLETE_Z_NEAR", "membership_status": "active"},
                    {"entity_id": "ENT_INCOMPLETE_B", "membership_status": "active"},
                    {"entity_id": "ENT_INCOMPLETE_A", "membership_status": "active"},
                    {"entity_id": "ENT_UNSCANNED_B", "membership_status": "active"},
                    {"entity_id": "ENT_UNSCANNED_A", "membership_status": "active"},
                    {"entity_id": "ENT_UNSCANNED_COOL", "membership_status": "active"},
                    {"entity_id": "ENT_OLD_FAIL", "membership_status": "active"},
                    {"entity_id": "ENT_RECOVERED", "membership_status": "active"},
                ]
            }

        def coverage(self):
            return {
                "target_questions": 24,
                "by_entity": {
                    "ENT_COMPLETE": {"scored_questions": 24, "observation_count": 24},
                    "ENT_INCOMPLETE_Z_NEAR": {"scored_questions": 22, "observation_count": 22},
                    "ENT_INCOMPLETE_A": {"scored_questions": 10, "observation_count": 12},
                    "ENT_INCOMPLETE_B": {"scored_questions": 5, "observation_count": 5},
                    "ENT_RECOVERED": {"scored_questions": 2, "observation_count": 2},
                },
            }

    selected = bw.select_background_candidates(
        FakeOwner(), universe_id="UNI_TEST", cooled_down=cooled, target_questions=24
    )
    assert selected["universe_total"] == 9
    assert selected["scanned_complete"] == 1
    assert selected["incomplete_count"] == 4
    assert selected["unscanned_count"] == 4
    assert selected["cooled_down_count"] == 1
    assert selected["eligible_entity_ids"] == [
        # Incomplete nearest completion first (fewest remaining / highest answered descending)
        "ENT_INCOMPLETE_Z_NEAR",
        "ENT_INCOMPLETE_A",
        "ENT_INCOMPLETE_B",
        "ENT_RECOVERED",
        # Completely unscanned next, deterministic by entity_id
        "ENT_OLD_FAIL",
        "ENT_UNSCANNED_A",
        "ENT_UNSCANNED_B",
    ]


def test_candidate_selection_falls_back_to_paginated_owner_search():
    class StockWikiLikeOwner:
        def universe_list(self, _u):
            return {
                "members": [
                    {"entity_id": "ENT_1", "membership_status": "active"},
                    {"entity_id": "ENT_2", "membership_status": "active"},
                    {"entity_id": "ENT_3", "membership_status": "active"},
                ]
            }

        def coverage(self):
            # Real StockWiki coverage() has aggregate fields only, no by_entity.
            return {"total_entities": 3, "by_field": {"score.q1": {"scored": 2}}}

        def search(self, _query, *, limit=100, offset=0, snapshot=None):
            pages = {
                0: {
                    "rows": [
                        {"entity_id": "ENT_1", "score_fields": {"q1": {"status": "scored"}, "q2": {"status": "scored"}}},
                        {"entity_id": "ENT_2", "score_fields": {"q1": {"status": "scored"}}},
                    ],
                    "snapshot": {"id": "snap-1"},
                    "next_offset": 2,
                },
                2: {
                    "rows": [{"entity_id": "ENT_3", "score_fields": {}}],
                    "snapshot": {"id": "snap-1"},
                    "next_offset": None,
                },
            }
            return pages[offset]

    selected = bw.select_background_candidates(
        StockWikiLikeOwner(), universe_id="UNI_TEST", target_questions=2
    )
    assert selected["universe_total"] == 3
    assert selected["scanned_complete"] == 1
    assert selected["incomplete_count"] == 1
    assert selected["unscanned_count"] == 1
    assert selected["eligible_entity_ids"] == ["ENT_2", "ENT_3"]


# ---------------------------------------------------------------------------
# 5. dry_run=True zero side effects
# ---------------------------------------------------------------------------
def test_dry_run_has_zero_side_effects(tmp_path: Path):
    config_path, state_root = _write_dashboard_config(tmp_path)
    config_before = config_path.read_bytes()

    class FakeOwner:
        def __init__(self, _cfg): pass
        def universe_list(self, _u):
            return {
                "members": [
                    {"entity_id": "ENT_DONE", "membership_status": "active"},
                    {"entity_id": "ENT_NEW_B", "membership_status": "active"},
                    {"entity_id": "ENT_NEW_A", "membership_status": "active"},
                ]
            }
        def coverage(self):
            return {"target_questions": 24, "by_entity": {"ENT_DONE": {"scored_questions": 24, "observation_count": 24}}}

    class FakeExecution:
        def __init__(self, _cfg): pass
        def tasks(self, **_k): return {"tasks": []}
        def preview(self, *_a, **_k): raise AssertionError("dry_run must not preview execution")
        def start(self, *_a, **_k): raise AssertionError("dry_run must not start execution")

    class FakeBatch:
        def __init__(self, _e, _d): pass
        def list(self): return {"batches": []}

    result = bw.run_iqs_background_tick(
        config_path,
        daily_usd_cap=2.5,
        max_companies=1,
        dry_run=True,
        iqs_root=tmp_path,
        owner_factory=FakeOwner,
        execution_factory=FakeExecution,
        batch_factory=FakeBatch,
        prepare_factory=lambda _c: (_ for _ in ()).throw(AssertionError("dry_run must not prepare")),
        deliver_fn=lambda *_a, **_k: (_ for _ in ()).throw(AssertionError("dry_run must not deliver")),
        spend_reader=lambda *_a, **_k: 500_000,
    )

    assert result["status"] == "dry_run"
    assert result["stop_reason"] == "dry_run"
    assert result["entity_ids"] == ["ENT_NEW_A"]
    assert result["today_spent_usd"] == 0.5
    assert result["daily_cap_usd"] == 2.5
    assert result["universe_total"] == 3
    assert result["scanned_complete"] == 1
    assert result["unscanned_count"] == 2
    assert not state_root.exists()
    assert config_path.read_bytes() == config_before
    _assert_no_paths_or_secrets(result, forbidden_tokens=[str(tmp_path)])


# ---------------------------------------------------------------------------
# 6. Happy path: deliver-pending -> prepare -> execute -> deliver + status
# ---------------------------------------------------------------------------
def test_happy_path_deliver_pending_prepare_execute_deliver_and_readonly_status(tmp_path: Path):
    secret_canary = "test-secret-canary-99999"
    existing_ready_id = "bundle-ready-01"
    existing_done_id = "bundle-done-02"
    existing_pending_id = "bundle-pending-03"
    config_path, state_root = _write_dashboard_config(
        tmp_path,
        execution_bundles={
            existing_ready_id: _synthetic_execution_bundle(tmp_path, "ENT_PRIOR_1", existing_ready_id),
            existing_done_id: _synthetic_execution_bundle(tmp_path, "ENT_PRIOR_2", existing_done_id),
            existing_pending_id: _synthetic_execution_bundle(tmp_path, "ENT_PRIOR_3", existing_pending_id),
        },
    )

    events: list[tuple[str, Any]] = []
    delivered_bundles: list[str] = []
    new_bundle_id = "dashboard-new001-1"
    new_bundle_doc = _synthetic_execution_bundle(tmp_path, "ENT_TARGET_B", new_bundle_id)

    class FakeOwner:
        def __init__(self, _cfg): pass
        def universe_list(self, _u):
            return {
                "members": [
                    {"entity_id": "ENT_COMPLETE_1", "membership_status": "active"},
                    {"entity_id": "ENT_TARGET_A", "membership_status": "active"},
                    {"entity_id": "ENT_TARGET_B", "membership_status": "active"},
                ]
            }
        def coverage(self):
            return {
                "target_questions": 24,
                "by_entity": {
                    "ENT_COMPLETE_1": {"scored_questions": 24, "observation_count": 24},
                    "ENT_TARGET_B": {"scored_questions": 6, "observation_count": 8},
                },
            }

    class FakePrepare:
        def __init__(self, _cfg): pass
        def bank_preview(self, payload):
            assert set(payload) == {"entity_id", "as_of", "mode"}
            events.append(("bank_preview", dict(payload)))
            return {
                "preview_id": "prepare_" + "a" * 32,
                "preview_token": "tok_1234",
                "can_prepare": True,
                "can_apply": True,
                "gaps": [],
            }
        def apply(self, payload):
            assert payload == {"preview_id": "prepare_" + "a" * 32, "preview_token": "tok_1234"}
            events.append(("apply", dict(payload)))
            return {
                "status": "prepared",
                "question_count_total": 24,
                "execution_bundles": [
                    {"bundle_id": new_bundle_id, "execution_bundle": new_bundle_doc}
                ],
            }

    class FakeExecution:
        def __init__(self, cfg):
            self.bundles = dict(cfg.get("execution_bundles") or {})
            self._polls = 0
        def replace_registered_bundles(self, bundles):
            self.bundles = dict(bundles)
        def tasks(self, *, run_ids=None, bundle_ids=None, inspect_owner=False, limit=50):
            if run_ids == ["run-new-1"]:
                self._polls += 1
                state = "running" if self._polls == 1 else "process_exited"
                return {
                    "tasks": [{
                        "run_id": "run-new-1",
                        "bundle_id": new_bundle_id,
                        "entity_id": "ENT_TARGET_B",
                        "process_state": state,
                        "launcher_state": "running",
                        "exit_code": 0 if state == "process_exited" else None,
                        "result_path": str(tmp_path / "secret-result.json"),
                    }]
                }
            return {"tasks": []}
        def preview(self, payload, *, read_only=False):
            bid = payload["bundle_id"]
            assert bid in self.bundles, f"bundle {bid} was not registered before preview"
            if read_only:
                if bid == existing_ready_id:
                    return {"bundle_id": bid, "inspection": {"work_items": [{"question_id": "Q1", "status": "result_ready"}]}}
                if bid == existing_done_id:
                    return {"bundle_id": bid, "inspection": {"work_items": [{"question_id": "Q1", "status": "delivered"}]}}
                return {"bundle_id": bid, "inspection": {"work_items": [{"question_id": "Q1", "status": "pending"}]}}
            events.append(("exec_preview", bid))
            return {"bundle_id": bid, "can_start": True, "readonly_recovery": False}
        def start(self, payload):
            bid = payload["bundle_id"]
            assert bid in self.bundles
            events.append(("exec_start", bid))
            return {
                "status": "started",
                "run": {
                    "run_id": "run-new-1",
                    "bundle_id": bid,
                    "entity_id": "ENT_TARGET_B",
                    "process_state": "running",
                },
            }

    class FakeBatch:
        def __init__(self, _e, _d): pass
        def list(self): return {"batches": []}

    def fake_deliver(bundle_id, *, execution, receiver, workspace, diagnostic_root):
        delivered_bundles.append(bundle_id)
        events.append(("deliver", bundle_id))
        return {"status": "delivered", "items": [{"bundle_id": bundle_id, "status": "imported"}]}

    clock = [1000.0]

    def fake_mono() -> float:
        return clock[0]

    def fake_sleep(seconds: float) -> None:
        clock[0] += seconds

    now_dt = datetime(2026, 12, 16, 9, 0, 0, tzinfo=timezone.utc)
    result = bw.run_iqs_background_tick(
        config_path,
        daily_usd_cap=2.00,
        max_companies=1,
        tick_seconds=1200.0,
        poll_interval_seconds=2.0,
        iqs_root=tmp_path,
        owner_factory=FakeOwner,
        execution_factory=FakeExecution,
        prepare_factory=FakePrepare,
        batch_factory=FakeBatch,
        deliver_fn=fake_deliver,
        spend_reader=lambda *_a, **_k: 350_000,
        now_fn=lambda: now_dt,
        monotonic_fn=fake_mono,
        sleep_fn=fake_sleep,
    )

    assert result["status"] == "completed"
    assert delivered_bundles == [existing_ready_id, new_bundle_id]
    assert [name for name, _ in events] == [
        "deliver",
        "bank_preview",
        "apply",
        "exec_preview",
        "exec_start",
        "deliver",
    ]
    assert result["pending_deliveries"] == [{
        "bundle_id": existing_ready_id,
        "entity_id": "ENT_PRIOR_1",
        "status": "delivered",
        "delivered": True,
    }]
    assert len(result["companies"]) == 1
    comp = result["companies"][0]
    assert comp["entity_id"] == "ENT_TARGET_B"
    assert comp["bundle_id"] == new_bundle_id
    assert comp["status"] == "completed"
    assert comp["delivered"] is True

    # Verify bundle was persisted in WAL workbench.sqlite without rewriting dashboard.local.json,
    # and reloads cleanly in a fresh DashboardService / worker config load.
    from iqs_scan.workbench.dashboard_service import DashboardService
    from iqs_scan.workbench.workbench_store import WorkbenchStore

    persisted_db_bundles = WorkbenchStore(state_root).list_bundles()
    assert new_bundle_id in persisted_db_bundles
    reloaded_svc = DashboardService(root=tmp_path, config_path=config_path)
    assert new_bundle_id in reloaded_svc.config["execution_bundles"]

    # Verify observability files exist, are valid JSON/JSONL, and leak ZERO paths or secrets
    status_path = state_root / "iqs-background-status.json"
    runs_path = state_root / "iqs-background-runs.jsonl"
    assert status_path.is_file()
    assert runs_path.is_file()
    status_doc = json.loads(status_path.read_text(encoding="utf-8"))
    runs_lines = [json.loads(line) for line in runs_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert status_doc == result
    assert runs_lines == [result]
    forbidden = [str(tmp_path), secret_canary, "dashboard.local.json", "secret-result.json"]
    _assert_no_paths_or_secrets(status_doc, forbidden_tokens=forbidden)
    _assert_no_paths_or_secrets(runs_lines, forbidden_tokens=forbidden)

    # Verify read-only status report matches required fields and leaks zero paths
    report = bw.read_iqs_background_status(
        config_path,
        daily_usd_cap=2.00,
        iqs_root=tmp_path,
        owner_factory=FakeOwner,
        execution_factory=FakeExecution,
        batch_factory=FakeBatch,
        spend_reader=lambda *_a, **_k: 350_000,
        now_fn=lambda: now_dt,
    )
    assert report["universe_total"] == 3
    assert report["scanned_complete"] == 1
    assert report["incomplete_count"] == 1
    assert report["unscanned_count"] == 1
    assert report["today_spent_usd"] == 0.35
    assert report["daily_cap_usd"] == 2.0
    assert report["active_tasks"] == []
    assert report["last_tick"] == status_doc
    _assert_no_paths_or_secrets(report, forbidden_tokens=forbidden)


# ---------------------------------------------------------------------------
# 7. Windows Task Scheduler XML rendering
# ---------------------------------------------------------------------------
def test_windows_task_xml_defaults_pythonw_symlink_and_chinese_paths(tmp_path: Path):
    base_dir = tmp_path / "base-python"
    base_dir.mkdir()
    base_py = base_dir / "python.exe"
    base_py.write_bytes(b"")

    venv_scripts = tmp_path / "中文目录 & env" / ".venv" / "Scripts"
    venv_scripts.mkdir(parents=True)
    venv_pythonw = venv_scripts / "pythonw.exe"
    venv_pythonw.write_bytes(b"")
    venv_python = venv_scripts / "python.exe"
    try:
        os.symlink(base_py, venv_python)
    except (OSError, NotImplementedError):
        venv_python.write_bytes(b"")

    script = tmp_path / "中文目录 & env" / "scripts" / "iqs_background_worker.py"
    cfg = tmp_path / "中文目录 & env" / "config" / "dashboard.local.json"
    xml_text = bw.render_windows_task_xml(
        script_path=script,
        dashboard_config_path=cfg,
        python_executable=venv_python,
        working_directory=tmp_path / "中文目录 & env",
        start_boundary="2026-12-16T10:00:00",
        user_id="S-1-5-21-1000",
    )

    assert xml_text.startswith('<?xml version="1.0" encoding="UTF-16"?>\n')
    # Round-trip UTF-16 bytes as schtasks.exe requires
    encoded = xml_text.encode("utf-16")
    root = xml_et.fromstring(encoded.decode("utf-16"))
    assert root.findtext("t:RegistrationInfo/t:URI", namespaces=_TASK_NS) == r"\InvestQuickScan-Background-Worker"
    assert root.findtext("t:Triggers/t:LogonTrigger/t:Delay", namespaces=_TASK_NS) == "PT5M"
    assert root.findtext("t:Triggers/t:TimeTrigger/t:Repetition/t:Interval", namespaces=_TASK_NS) == "PT30M"
    assert root.findtext("t:Settings/t:ExecutionTimeLimit", namespaces=_TASK_NS) == "PT45M"
    assert root.findtext("t:Settings/t:MultipleInstancesPolicy", namespaces=_TASK_NS) == "IgnoreNew"
    assert root.findtext("t:Settings/t:DisallowStartIfOnBatteries", namespaces=_TASK_NS) == "false"
    assert root.findtext("t:Settings/t:StopIfGoingOnBatteries", namespaces=_TASK_NS) == "false"
    assert root.findtext("t:Settings/t:StartWhenAvailable", namespaces=_TASK_NS) == "true"
    assert root.findtext("t:Principals/t:Principal/t:LogonType", namespaces=_TASK_NS) == "InteractiveToken"
    assert root.findtext("t:Principals/t:Principal/t:RunLevel", namespaces=_TASK_NS) == "LeastPrivilege"

    command = root.findtext("t:Actions/t:Exec/t:Command", namespaces=_TASK_NS)
    assert command == str(venv_pythonw), "must use sibling pythonw.exe without resolving symlink to base python"
    args_text = root.findtext("t:Actions/t:Exec/t:Arguments", namespaces=_TASK_NS) or ""
    assert "中文目录 & env" in args_text
    assert "tick" in args_text


def test_cli_shim_print_xml_only_runs_cleanly(tmp_path: Path):
    cfg, _ = _write_dashboard_config(tmp_path)
    result = subprocess.run(
        [
            sys.executable,
            "-B",
            "-X",
            "utf8",
            str(ROOT / "scripts/iqs_background_worker.py"),
            "install-windows-task",
            "--config",
            str(cfg),
            "--print-xml-only",
        ],
        capture_output=True,
        text=True,
        encoding="utf-8",
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        timeout=20,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    assert 'encoding="UTF-16"' in result.stdout
    assert r"\InvestQuickScan-Background-Worker" in result.stdout


# ---------------------------------------------------------------------------
# 8. config/models.json 4-tier flagship-first order & transport forwarding
# ---------------------------------------------------------------------------
def test_models_json_four_tier_flagship_order_and_transport_forwarding(monkeypatch):
    entries = model_config.models()
    assert [m["id"] for m in entries[:4]] == ["minimax", "glm", "mimo_pro", "deepseek"]

    minimax, glm, mimo_pro, deepseek = entries[:4]
    assert minimax["model"] == "MiniMax-M4"
    assert minimax["endpoint"] == "https://api.minimaxi.com/v1/chat/completions"
    assert minimax["key_env"] == "MINIMAX_API_KEY"
    assert minimax["reasoning_effort"] == "low"

    assert glm["model"] == "glm-5.4"
    assert glm["endpoint"] == "https://api.z.ai/api/coding/paas/v4/chat/completions"
    assert glm["key_env"] == "ZAI_API_KEY"
    assert glm["reasoning_effort"] == "medium"

    assert mimo_pro["model"] == "mimo-v2.6-pro"
    assert mimo_pro["endpoint"] == "https://api.xiaomimimo.com/v1/chat/completions"
    assert mimo_pro["key_env"] == "MIMO_API_KEY"
    assert mimo_pro["thinking"] == "enabled"

    assert deepseek["model"] == "deepseek-flash"
    assert deepseek["endpoint"] == "https://api.deepseek.com/chat/completions"
    assert deepseek["key_env"] == "DEEPSEEK_API_KEY"
    assert deepseek["reasoning_effort"] == "low"

    search_entries = model_config.search()
    assert search_entries[0]["id"] == "deepseek-search"
    assert search_entries[0]["endpoint"] == "https://api.deepseek.com/v1/tools/search"
    assert search_entries[0]["cost_micros"] == 700

    # Verify HTTP payload forwarding and ZAI_API_KEY handling
    captured: list[tuple[str, str, dict[str, Any]]] = []

    def fake_transport(url: str, key: str, body: dict[str, Any], _timeout: float):
        captured.append((url, key, body))
        return 200, {
            "choices": [{"message": {"content": '{"status":"scored","score":7}'}}],
            "usage": {"prompt_tokens": 10, "completion_tokens": 5},
        }

    monkeypatch.delenv("ZAI_API_KEY", raising=False)
    missing = model_invocation.ask_model(glm, "hello", transport=fake_transport)
    assert missing == {"error": "model_missing_credentials:ZAI_API_KEY"}
    assert captured == []

    monkeypatch.setenv("MINIMAX_API_KEY", "test-minimax-key")
    monkeypatch.setenv("ZAI_API_KEY", "test-zai-key")
    monkeypatch.setenv("MIMO_API_KEY", "test-mimo-key")
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-deepseek-key")

    res_minimax = model_invocation.ask_model(minimax, "prompt-1", transport=fake_transport)
    res_glm = model_invocation.ask_model(glm, "prompt-2", transport=fake_transport)
    res_mimo = model_invocation.ask_model(mimo_pro, "prompt-3", transport=fake_transport)
    res_ds = model_invocation.ask_model(deepseek, "prompt-4", transport=fake_transport)
    assert res_minimax["score"] == 7
    assert res_glm["score"] == 7
    assert res_mimo["score"] == 7
    assert res_ds["score"] == 7

    assert captured[0][1] == "test-minimax-key"
    assert captured[0][2]["reasoning_effort"] == "low"
    assert "thinking" not in captured[0][2]

    assert captured[1][0] == "https://api.z.ai/api/coding/paas/v4/chat/completions"
    assert captured[1][1] == "test-zai-key"
    assert captured[1][2]["model"] == "glm-5.4"
    assert captured[1][2]["reasoning_effort"] == "medium"

    assert captured[2][1] == "test-mimo-key"
    assert captured[2][2]["thinking"] == {"type": "enabled"}
    assert "reasoning_effort" not in captured[2][2]

    assert captured[3][1] == "test-deepseek-key"
    assert captured[3][2]["model"] == "deepseek-flash"
    assert captured[3][2]["reasoning_effort"] == "low"


# ---------------------------------------------------------------------------
# 9. Round 1 Audit Regression Tests (P1-1..P1-6, P2-1, P2-2, P2-4)
# ---------------------------------------------------------------------------
def _create_delivery_work_db(
    path: Path,
    work_items: list[tuple[str, str, str, str, str]],
    deliveries: list[tuple[str, str]],
) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    try:
        conn.execute(
            """
            CREATE TABLE work_item (
                work_item_id TEXT PRIMARY KEY,
                entity_id TEXT NOT NULL,
                scope TEXT NOT NULL,
                scope_id TEXT NOT NULL,
                status TEXT NOT NULL
            )
            """
        )
        conn.execute(
            """
            CREATE TABLE quick_scan_result_delivery (
                work_item_id TEXT UNIQUE NOT NULL,
                state TEXT NOT NULL
            )
            """
        )
        conn.executemany(
            "INSERT INTO work_item (work_item_id, entity_id, scope, scope_id, status) VALUES (?, ?, ?, ?, ?)",
            work_items,
        )
        conn.executemany(
            "INSERT INTO quick_scan_result_delivery (work_item_id, state) VALUES (?, ?)",
            deliveries,
        )
        conn.commit()
    finally:
        conn.close()
    return path


def test_p1_1_o1_sqlite_prefilter_partial_bundles_and_tick_status_on_failed_delivery(tmp_path: Path):
    work_db = _create_delivery_work_db(
        tmp_path / "work.sqlite",
        work_items=[
            # Unsealed result_ready (no delivery row yet) -> EXCLUDED from Step A
            # (Step D seals via zero-cost readonly_recovery without pending loops!)
            ("wi-1", "ENT_01", "entity", "ENT_01", "result_ready"),
            # Partial bundle: result_ready (ready) + failed sibling -> exportable!
            ("wi-2a", "ENT_02", "entity", "ENT_02", "result_ready"),
            ("wi-2b", "ENT_02", "entity", "ENT_02", "failed"),
            # send_uncertain -> exportable
            ("wi-3", "ENT_03", "entity", "ENT_03", "result_ready"),
            # Rejected delivery -> MUST BE EXCLUDED (never loop forever!)
            ("wi-4", "ENT_04", "entity", "ENT_04", "result_ready"),
            # Blocked delivery -> MUST BE EXCLUDED
            ("wi-5", "ENT_05", "entity", "ENT_05", "result_ready"),
            # Already delivered -> MUST BE EXCLUDED
            ("wi-6", "ENT_06", "entity", "ENT_06", "delivered"),
        ],
        deliveries=[
            ("wi-2a", "ready"),
            ("wi-3", "send_uncertain"),
            ("wi-4", "rejected"),
            ("wi-5", "blocked"),
            ("wi-6", "delivered"),
        ],
    )
    scopes = bw.read_exportable_delivery_scopes(work_db)
    assert scopes == {
        ("ENT_02", "entity", "ENT_02"),
        ("ENT_03", "entity", "ENT_03"),
    }

    # Build 70 registered bundles; only the 2 sealed exportable scopes should trigger execution.preview!
    bundles: dict[str, Any] = {}
    for idx in range(1, 71):
        eid = f"ENT_{idx:02d}"
        bid = f"bundle-{idx:02d}"
        doc = _synthetic_execution_bundle(tmp_path, eid, bid)
        doc["scope"] = "entity"
        doc["scope_id"] = eid
        bundles[bid] = doc

    config_path, _ = _write_dashboard_config(tmp_path, execution_bundles=bundles)
    previewed: list[str] = []
    delivered: list[str] = []

    class FakeOwner:
        def __init__(self, _cfg): pass
        def universe_list(self, _u): return {"members": []}
        def coverage(self): return {"by_entity": {}}

    class FakeExecution:
        def __init__(self, _cfg): pass
        def tasks(self, **_k): return {"tasks": []}
        def preview(self, payload, *, read_only=False):
            bid = payload["bundle_id"]
            previewed.append(bid)
            if bid == "bundle-02":
                # Partial bundle with failed sibling still delivers!
                return {
                    "bundle_id": bid,
                    "inspection": {
                        "work_items": [
                            {"question_id": "Q1", "status": "result_ready"},
                            {"question_id": "Q2", "status": "failed"},
                        ]
                    },
                }
            return {
                "bundle_id": bid,
                "inspection": {"work_items": [{"question_id": "Q1", "status": "result_ready"}]},
            }

    class FakeBatch:
        def __init__(self, _e, _d): pass
        def list(self, **_k): return {"batches": [], "total": 0}

    def fake_deliver(bundle_id, **_k):
        delivered.append(bundle_id)
        return {"status": "delivered"}

    res = bw.run_iqs_background_tick(
        config_path,
        work_db_path=work_db,
        iqs_root=tmp_path,
        owner_factory=FakeOwner,
        execution_factory=FakeExecution,
        batch_factory=FakeBatch,
        deliver_fn=fake_deliver,
        spend_reader=lambda *_a, **_k: 0,
    )
    assert previewed == ["bundle-02", "bundle-03"]
    assert delivered == ["bundle-02", "bundle-03"]
    assert res["status"] == "completed"

    # When pending deliveries all fail (delivered=False) and cap is reached,
    # tick_status MUST stay daily_budget_cap_reached (not falsely "completed").
    res_capped = bw.run_iqs_background_tick(
        config_path,
        daily_usd_cap=1.00,
        work_db_path=work_db,
        iqs_root=tmp_path,
        owner_factory=FakeOwner,
        execution_factory=FakeExecution,
        batch_factory=FakeBatch,
        deliver_fn=lambda _bid, **_k: {"status": "pending"},
        spend_reader=lambda *_a, **_k: 1_500_000,
    )
    assert len(res_capped["pending_deliveries"]) == 2
    assert all(item["delivered"] is False for item in res_capped["pending_deliveries"])
    assert res_capped["stop_reason"] == "daily_budget_cap_reached"
    assert res_capped["status"] == "daily_budget_cap_reached"


@pytest.mark.parametrize(
    "scenario",
    [
        "readonly_recovery_seals_first",
        "nonzero_exit_still_best_effort_delivers",
        "needs_original_inspection_fails",
        "delivery_pending_not_completed",
        "already_all_delivered_skips_start_and_deliver",
    ],
)
def test_p1_2_execution_sealing_best_effort_delivery_and_failure_states(tmp_path: Path, scenario: str):
    config_path, state_root = _write_dashboard_config(tmp_path)
    new_bundle_id = "bundle-p12-1"
    new_bundle_doc = _synthetic_execution_bundle(tmp_path, "ENT_X", new_bundle_id)
    events: list[str] = []

    class FakeOwner:
        def __init__(self, _cfg): pass
        def universe_list(self, _u): return {"members": [{"entity_id": "ENT_X", "membership_status": "active"}]}
        def coverage(self): return {"by_entity": {}}

    class FakePrepare:
        def __init__(self, _cfg): pass
        def bank_preview(self, _p):
            return {"preview_id": "prepare_" + "b" * 32, "preview_token": "tok", "can_apply": True, "gaps": []}
        def apply(self, _p):
            return {
                "status": "prepared",
                "execution_bundles": [{"bundle_id": new_bundle_id, "execution_bundle": new_bundle_doc}],
            }

    class FakeExecution:
        def __init__(self, cfg):
            self.bundles = dict(cfg.get("execution_bundles") or {})
        def replace_registered_bundles(self, bundles):
            self.bundles = dict(bundles)
        def tasks(self, **_k):
            return {"tasks": []}
        def preview(self, payload, *, read_only=False):
            events.append("preview")
            if scenario == "readonly_recovery_seals_first":
                return {
                    "bundle_id": payload["bundle_id"],
                    "can_start": True,
                    "readonly_recovery": True,
                    "inspection": {"work_items": [{"question_id": "Q1", "status": "result_ready"}]},
                }
            if scenario == "already_all_delivered_skips_start_and_deliver":
                return {
                    "bundle_id": payload["bundle_id"],
                    "can_start": True,
                    "readonly_recovery": True,
                    "inspection": {"work_items": [{"question_id": "Q1", "status": "delivered"}]},
                }
            return {"bundle_id": payload["bundle_id"], "can_start": True, "readonly_recovery": False}
        def start(self, payload):
            events.append("start")
            if scenario == "nonzero_exit_still_best_effort_delivers":
                return {"status": "started", "run": {"run_id": "r1", "bundle_id": payload["bundle_id"], "process_state": "process_exited", "exit_code": 2}}
            if scenario == "needs_original_inspection_fails":
                return {"status": "attached", "run": {"run_id": "r1", "bundle_id": payload["bundle_id"], "process_state": "needs_original_inspection"}}
            return {"status": "started", "run": {"run_id": "r1", "bundle_id": payload["bundle_id"], "process_state": "process_exited", "exit_code": 0}}

    class FakeBatch:
        def __init__(self, _e, _d): pass
        def list(self, **_k): return {"batches": [], "total": 0}

    def fake_deliver(bundle_id, **_k):
        events.append("deliver")
        if scenario == "delivery_pending_not_completed":
            return {"status": "pending"}
        return {"status": "delivered"}

    now_dt = datetime(2026, 12, 16, 10, 0, 0, tzinfo=timezone.utc)
    res = bw.run_iqs_background_tick(
        config_path,
        iqs_root=tmp_path,
        owner_factory=FakeOwner,
        execution_factory=FakeExecution,
        prepare_factory=FakePrepare,
        batch_factory=FakeBatch,
        deliver_fn=fake_deliver,
        spend_reader=lambda *_a, **_k: 0,
        now_fn=lambda: now_dt,
    )
    comp = res["companies"][0]
    if scenario == "readonly_recovery_seals_first":
        assert events == ["preview", "start", "deliver"]
        assert comp["status"] == "completed"
        assert comp["delivered"] is True
    elif scenario == "nonzero_exit_still_best_effort_delivers":
        assert events == ["preview", "start", "deliver"]
        assert comp["status"] == "failed"
        assert comp["error_code"] == "child_exit_2"
        assert comp["delivered"] is False
    elif scenario == "needs_original_inspection_fails":
        assert events == ["preview", "start"]
        assert comp["status"] == "failed"
        assert comp["error_code"] == "needs_original_inspection"
        assert comp["delivered"] is False
    elif scenario == "delivery_pending_not_completed":
        assert events == ["preview", "start", "deliver"]
        assert comp["status"] == "delivery_pending"
        assert comp["delivered"] is False
        # delivery_pending must NEVER enter 3-day cooldown so the next tick can finish delivery
        assert "ENT_X" not in bw.cooled_down_entities(state_root, now_utc=now_dt, cooldown_days=3)
    elif scenario == "already_all_delivered_skips_start_and_deliver":
        assert events == ["preview"]
        assert comp["status"] == "completed"
        assert comp["delivered"] is True


def test_p1_3_candidate_terminal_statuses_default_36_and_cached_does_not_starve(tmp_path: Path):
    assert bw.DEFAULT_TARGET_QUESTIONS == 36
    # 36 fields mixing scored, answered, insufficient_evidence, not_applicable, ambiguous -> COMPLETE
    all_36_fields: dict[str, dict[str, str]] = {}
    terminal_statuses = ["scored", "answered", "insufficient_evidence", "not_applicable", "ambiguous"]
    for i in range(36):
        all_36_fields[f"q{i+1}"] = {"status": terminal_statuses[i % len(terminal_statuses)]}

    class SearchOwner:
        def __init__(self, _cfg=None): pass
        def universe_list(self, _u):
            return {
                "members": [
                    {"entity_id": "ENT_COMPLETE_MIXED", "membership_status": "active"},
                    {"entity_id": "ENT_A_CACHED", "membership_status": "active"},
                    {"entity_id": "ENT_B_REAL", "membership_status": "active"},
                ]
            }
        def coverage(self):
            return {"total_entities": 3, "by_field": {}}
        def search(self, _q, *, limit=100, offset=0, snapshot=None):
            return {
                "rows": [
                    {"entity_id": "ENT_COMPLETE_MIXED", "score_fields": all_36_fields},
                ],
                "next_offset": None,
            }

    sel = bw.select_background_candidates(SearchOwner(), universe_id="U1")
    assert sel["scanned_complete"] == 1
    assert sel["incomplete_count"] == 0
    assert sel["unscanned_count"] == 2
    assert sel["eligible_entity_ids"] == ["ENT_A_CACHED", "ENT_B_REAL"]

    # Now verify in a live tick that ENT_A_CACHED returning status=="cached" does NOT
    # consume max_companies=1, so ENT_B_REAL still executes in the same tick, AND
    # ENT_A_CACHED is skipped on the subsequent tick via recently_cached_entities.
    config_path, state_root = _write_dashboard_config(tmp_path)
    b_doc = _synthetic_execution_bundle(tmp_path, "ENT_B_REAL", "bundle-b")
    prepared_entities: list[str] = []

    class FakePrepare:
        def __init__(self, _cfg): pass
        def bank_preview(self, req):
            eid = req["entity_id"]
            prepared_entities.append(eid)
            return {"preview_id": f"prepare_{eid}", "preview_token": eid, "can_apply": True, "gaps": []}
        def apply(self, req):
            if req["preview_token"] == "ENT_A_CACHED":
                return {"status": "cached", "execution_bundles": []}
            return {"status": "prepared", "execution_bundles": [{"bundle_id": "bundle-b", "execution_bundle": b_doc}]}

    class FakeExecution:
        def __init__(self, cfg): self.bundles = dict(cfg.get("execution_bundles") or {})
        def replace_registered_bundles(self, bundles): self.bundles = dict(bundles)
        def tasks(self, **_k): return {"tasks": []}
        def preview(self, p, **_k): return {"bundle_id": p["bundle_id"], "can_start": True, "readonly_recovery": False}
        def start(self, p): return {"status": "started", "run": {"run_id": "rb", "bundle_id": p["bundle_id"], "process_state": "process_exited", "exit_code": 0}}

    class FakeBatch:
        def __init__(self, _e, _d): pass
        def list(self, **_k): return {"batches": [], "total": 0}

    now_dt = datetime(2026, 12, 16, 11, 0, 0, tzinfo=timezone.utc)
    tick1 = bw.run_iqs_background_tick(
        config_path,
        max_companies=1,
        iqs_root=tmp_path,
        owner_factory=SearchOwner,
        execution_factory=FakeExecution,
        prepare_factory=FakePrepare,
        batch_factory=FakeBatch,
        deliver_fn=lambda _bid, **_k: {"status": "delivered"},
        spend_reader=lambda *_a, **_k: 0,
        now_fn=lambda: now_dt,
    )
    assert prepared_entities == ["ENT_A_CACHED", "ENT_B_REAL"]
    assert [(c["entity_id"], c["status"]) for c in tick1["companies"]] == [
        ("ENT_A_CACHED", "cached"),
        ("ENT_B_REAL", "completed"),
    ]
    assert "ENT_A_CACHED" in bw.recently_cached_entities(state_root, now_utc=now_dt, cooldown_days=3)

    # Second tick dry-run skips ENT_A_CACHED automatically
    tick2_dry = bw.run_iqs_background_tick(
        config_path,
        dry_run=True,
        iqs_root=tmp_path,
        owner_factory=SearchOwner,
        execution_factory=FakeExecution,
        batch_factory=FakeBatch,
        spend_reader=lambda *_a, **_k: 0,
        now_fn=lambda: now_dt + bw.timedelta(hours=1),
    )
    assert tick2_dry["entity_ids"] == ["ENT_B_REAL"]


def test_p1_4_tick_timeout_pauses_drains_and_delivers_cleanly(tmp_path: Path):
    config_path, _ = _write_dashboard_config(tmp_path)
    b_doc = _synthetic_execution_bundle(tmp_path, "ENT_SLOW", "bundle-slow")
    controls: list[tuple[str, str]] = []
    delivered: list[str] = []
    clock = [100.0]

    def fake_mono() -> float:
        return clock[0]

    def fake_sleep(seconds: float) -> None:
        clock[0] += seconds

    class FakeOwner:
        def __init__(self, _cfg): pass
        def universe_list(self, _u): return {"members": [{"entity_id": "ENT_SLOW", "membership_status": "active"}]}
        def coverage(self): return {"by_entity": {}}

    class FakePrepare:
        def __init__(self, _cfg): pass
        def bank_preview(self, _p): return {"preview_id": "prepare_" + "c" * 32, "preview_token": "t", "can_apply": True, "gaps": []}
        def apply(self, _p): return {"status": "prepared", "execution_bundles": [{"bundle_id": "bundle-slow", "execution_bundle": b_doc}]}

    class FakeExecution:
        def __init__(self, cfg):
            self.bundles = dict(cfg.get("execution_bundles") or {})
            self.paused = False
        def replace_registered_bundles(self, bundles): self.bundles = dict(bundles)
        def preview(self, p, **_k): return {"bundle_id": p["bundle_id"], "can_start": True, "readonly_recovery": False}
        def start(self, p):
            return {"status": "started", "run": {"run_id": "run-slow", "bundle_id": p["bundle_id"], "process_state": "running"}}
        def control(self, run_id, action):
            controls.append((run_id, action))
            if action == "pause":
                self.paused = True
            return {"state": "draining"}
        def tasks(self, *, run_ids=None, **_k):
            if run_ids == ["run-slow"]:
                state = "process_exited" if self.paused else "running"
                return {"tasks": [{"run_id": "run-slow", "bundle_id": "bundle-slow", "process_state": state, "exit_code": 0 if self.paused else None}]}
            return {"tasks": []}

    class FakeBatch:
        def __init__(self, _e, _d): pass
        def list(self, **_k): return {"batches": [], "total": 0}

    res = bw.run_iqs_background_tick(
        config_path,
        tick_seconds=6.0,
        min_company_remaining_seconds=1.0,
        poll_interval_seconds=3.0,
        drain_grace_seconds=10.0,
        iqs_root=tmp_path,
        owner_factory=FakeOwner,
        execution_factory=FakeExecution,
        prepare_factory=FakePrepare,
        batch_factory=FakeBatch,
        deliver_fn=lambda bid, **_k: (delivered.append(bid) or {"status": "delivered"}),
        spend_reader=lambda *_a, **_k: 0,
        monotonic_fn=fake_mono,
        sleep_fn=fake_sleep,
    )
    assert controls == [("run-slow", "pause")]
    assert delivered == ["bundle-slow"]
    assert res["stop_reason"] == "tick_time_budget_reached"
    assert res["status"] == "tick_time_budget_reached"
    assert res["companies"][0]["status"] == "timed_out"
    assert res["companies"][0]["delivered"] is True


def test_p1_5_unknown_stop_evidence_fails_closed_and_batch_list_paginates(tmp_path: Path):
    config_path, _ = _write_dashboard_config(tmp_path)

    class FakeOwner:
        def __init__(self, _cfg): pass
        def universe_list(self, _u): return {"members": []}
        def coverage(self): return {"by_entity": {}}

    class UnknownEvidenceExecution:
        def __init__(self, _cfg): pass
        def active_references(self):
            return {"tasks": [{"run_id": "run-unk", "bundle_id": "b1", "entity_id": "E1", "process_state": "needs_original_inspection", "pid": 4321}]}
        def process_stop_evidence(self, _task):
            return "unknown"

    class AbsentEvidenceExecution:
        def __init__(self, _cfg): pass
        def active_references(self):
            return {"tasks": [{"run_id": "run-dead", "bundle_id": "b1", "entity_id": "E1", "process_state": "needs_original_inspection", "pid": 4321}]}
        def process_stop_evidence(self, _task):
            return "absent"

    class EmptyBatch:
        def __init__(self, _e, _d): pass
        def list(self, **_k): return {"batches": [], "total": 0}

    # "unknown" stop evidence MUST fail closed as dashboard_busy
    res_unknown = bw.run_iqs_background_tick(
        config_path,
        iqs_root=tmp_path,
        owner_factory=FakeOwner,
        execution_factory=UnknownEvidenceExecution,
        batch_factory=EmptyBatch,
        spend_reader=lambda *_a, **_k: 0,
    )
    assert res_unknown["status"] == "dashboard_busy"

    # "absent" stop evidence is in STOPPED_PROCESS_EVIDENCE -> NOT busy
    res_absent = bw.run_iqs_background_tick(
        config_path,
        iqs_root=tmp_path,
        owner_factory=FakeOwner,
        execution_factory=AbsentEvidenceExecution,
        batch_factory=EmptyBatch,
        spend_reader=lambda *_a, **_k: 0,
    )
    assert res_absent["status"] == "queue_empty"

    # Paginated batch_gateway.list() catches an active batch on page 2 (index 105 > 50/100)
    all_batches = [{"batch_id": f"batch-{i:03d}", "state": "completed"} for i in range(110)]
    all_batches[105] = {"batch_id": "batch-105", "state": "running"}
    seen_offsets: list[int] = []

    class PaginatedBatch:
        def __init__(self, _e, _d): pass
        def list(self, *, limit=50, offset=0):
            seen_offsets.append(offset)
            return {"batches": all_batches[offset:offset + limit], "total": len(all_batches)}

    res_page2 = bw.run_iqs_background_tick(
        config_path,
        iqs_root=tmp_path,
        owner_factory=FakeOwner,
        execution_factory=AbsentEvidenceExecution,
        batch_factory=PaginatedBatch,
        spend_reader=lambda *_a, **_k: 0,
    )
    assert seen_offsets == [0, 100]
    assert res_page2["status"] == "dashboard_busy"
    assert res_page2["active_batches"] == 1


def test_p1_6_prepare_company_handles_multi_subject_selection():
    calls: list[dict[str, Any]] = []

    class MultiSubjectPrepare:
        def bank_preview(self, req):
            calls.append(dict(req))
            if "subject_key" not in req:
                return {
                    "can_apply": False,
                    "gaps": ["subject_selection_required"],
                    "available_subjects": [
                        {"analysis_subject_id": "subj_old", "analysis_subject_revision": 1, "status": "active"},
                        {"analysis_subject_id": "subj_best", "analysis_subject_revision": 3, "status": "active"},
                        {"analysis_subject_id": "subj_archived", "analysis_subject_revision": 9, "status": "retired"},
                    ],
                }
            return {
                "preview_id": "prepare_" + "d" * 32,
                "preview_token": "tok-subj",
                "can_apply": True,
                "gaps": [],
            }
        def apply(self, req):
            return {"status": "prepared", "preview_token": req["preview_token"]}

    preview, applied = bw._prepare_company(
        MultiSubjectPrepare(),
        entity_id="ENT_AMEC",
        as_of="2026-12-16",
        mode="quick",
    )
    assert preview["can_apply"] is True
    assert applied == {"status": "prepared", "preview_token": "tok-subj"}
    assert len(calls) == 2
    assert calls[1]["subject_key"] == "subj_best@3"
    assert "scope_selector" not in calls[1]


def test_p2_1_current_windows_user_sid_handles_gbk_bytes_and_empty_stdout(monkeypatch):
    monkeypatch.setattr(bw.os, "name", "nt")

    class FakeProc:
        def __init__(self, returncode: int, stdout: bytes | None):
            self.returncode = returncode
            self.stdout = stdout

    # Raw non-UTF8 GBK Chinese username bytes + valid SID
    monkeypatch.setattr(
        bw.subprocess,
        "run",
        lambda *_a, **_k: FakeProc(0, b'"\xd6\xd0\xce\xc4\\user","S-1-5-21-1234-5678-1001"\r\n'),
    )
    assert bw._current_windows_user_sid() == "S-1-5-21-1234-5678-1001"

    # Empty / None stdout returns None without AttributeError or UnicodeDecodeError
    monkeypatch.setattr(bw.subprocess, "run", lambda *_a, **_k: FakeProc(0, b""))
    assert bw._current_windows_user_sid() is None
    monkeypatch.setattr(bw.subprocess, "run", lambda *_a, **_k: FakeProc(0, None))
    assert bw._current_windows_user_sid() is None


def test_p2_2_reasoning_controls_reject_conflict_and_invalid_values(tmp_path: Path, monkeypatch):
    with pytest.raises(ValueError, match="conflicting reasoning_effort and thinking"):
        model_config.validate_reasoning_controls("low", "disabled")
    with pytest.raises(ValueError, match="unsupported reasoning_effort"):
        model_config.validate_reasoning_controls("turbo", None)
    with pytest.raises(ValueError, match="unsupported thinking"):
        model_config.validate_reasoning_controls(None, "maybe")

    bad_cfg = tmp_path / "models.json"
    bad_cfg.write_text(
        json.dumps({
            "models": [{
                "id": "bad",
                "model": "bad-1",
                "endpoint": "https://example.invalid/v1/chat/completions",
                "api_key_env": "TEST_BAD_KEY",
                "reasoning_effort": "low",
                "thinking": "disabled",
            }],
            "search": [{
                "id": "search-1",
                "endpoint": "https://example.invalid/v1/search",
                "api_key_env": "TEST_SEARCH_KEY",
            }],
        }),
        encoding="utf-8",
    )
    with pytest.raises(ValueError, match="conflicting reasoning_effort and thinking"):
        model_config.load(bad_cfg)

    monkeypatch.setenv("TEST_BAD_KEY", "test-bad-key")
    with pytest.raises(ValueError, match="conflicting reasoning_effort and thinking"):
        model_invocation.ask_model(
            {
                "id": "bad",
                "model": "bad-1",
                "endpoint": "https://example.invalid/v1/chat/completions",
                "key_env": "TEST_BAD_KEY",
                "reasoning_effort": "low",
                "thinking": "disabled",
            },
            "hello",
            transport=lambda *_a: (200, {}),
        )


def test_p2_4_status_cooldown_active_jobs_and_dynamic_windows_xml(tmp_path: Path):
    config_path, state_root = _write_dashboard_config(tmp_path)
    prep_dir = state_root / "preparation-jobs"
    deliv_dir = state_root / "delivery-jobs"
    prep_dir.mkdir(parents=True)
    deliv_dir.mkdir(parents=True)
    (prep_dir / "prepjob_active.json").write_text(
        json.dumps({"job_id": "prepjob_active", "state": "preparing"}), encoding="utf-8"
    )
    (deliv_dir / "deliveryjob_corrupt.json").write_text("{corrupt json", encoding="utf-8")

    now_dt = datetime(2026, 12, 16, 12, 0, 0, tzinfo=timezone.utc)
    (state_root / "iqs-background-runs.jsonl").write_text(
        json.dumps({
            "finished_at": "2026-12-16T08:00:00Z",
            "companies": [{"entity_id": "ENT_COOLED", "status": "prepare_blocked"}],
        }) + "\n",
        encoding="utf-8",
    )

    class FakeOwner:
        def __init__(self, _cfg): pass
        def universe_list(self, _u):
            return {"members": [{"entity_id": "ENT_COOLED", "membership_status": "active"}]}
        def coverage(self): return {"by_entity": {}}

    class FakeExecution:
        def __init__(self, _cfg): pass
        def tasks(self, **_k): return {"tasks": []}

    class FakeBatch:
        def __init__(self, _e, _d): pass
        def list(self, **_k): return {"batches": [], "total": 0}

    status = bw.read_iqs_background_status(
        config_path,
        iqs_root=tmp_path,
        owner_factory=FakeOwner,
        execution_factory=FakeExecution,
        batch_factory=FakeBatch,
        spend_reader=lambda *_a, **_k: 0,
        now_fn=lambda: now_dt,
    )
    assert status["cooled_down_count"] == 1
    assert len(status["active_preparation_jobs"]) == 1
    assert status["active_preparation_jobs"][0]["state"] == "preparing"
    assert len(status["active_delivery_jobs"]) == 1
    assert status["active_delivery_jobs"][0]["state"] == "needs_original_inspection"

    busy = bw.run_iqs_background_tick(
        config_path,
        iqs_root=tmp_path,
        owner_factory=FakeOwner,
        execution_factory=FakeExecution,
        batch_factory=FakeBatch,
        spend_reader=lambda *_a, **_k: 0,
        now_fn=lambda: now_dt,
    )
    assert busy["status"] == "dashboard_busy"
    assert busy["active_preparation_jobs"] == 1
    assert busy["active_delivery_jobs"] == 1

    # Fractional tick_seconds preserves 0.5 (never truncates to 0) & scales ExecutionTimeLimit dynamically
    xml_frac = bw.render_windows_task_xml(
        script_path=tmp_path / "worker.py",
        dashboard_config_path=config_path,
        python_executable=tmp_path / "python.exe",
        tick_seconds=0.5,
        start_boundary="2026-12-16T10:00:00",
    )
    root_frac = xml_et.fromstring(xml_frac)
    assert "--tick-seconds 0.5" in (root_frac.findtext("t:Actions/t:Exec/t:Arguments", namespaces=_TASK_NS) or "")
    assert root_frac.findtext("t:Settings/t:ExecutionTimeLimit", namespaces=_TASK_NS) == "PT45M"

    xml_long = bw.render_windows_task_xml(
        script_path=tmp_path / "worker.py",
        dashboard_config_path=config_path,
        python_executable=tmp_path / "python.exe",
        tick_seconds=3600.0,
        start_boundary="2026-12-16T10:00:00",
    )
    root_long = xml_et.fromstring(xml_long)
    assert "--tick-seconds 3600" in (root_long.findtext("t:Actions/t:Exec/t:Arguments", namespaces=_TASK_NS) or "")
    assert root_long.findtext("t:Settings/t:ExecutionTimeLimit", namespaces=_TASK_NS) == "PT85M"


# ---------------------------------------------------------------------------
# 10. Round 2 Re-Audit Regression Tests (P0-NEW-1, P2-NEW-2)
# ---------------------------------------------------------------------------
def test_p0_new_1_finished_historical_prep_and_delivery_jobs_do_not_block(tmp_path: Path):
    config_path, state_root = _write_dashboard_config(tmp_path)
    prep_dir = state_root / "preparation-jobs"
    deliv_dir = state_root / "delivery-jobs"
    prep_dir.mkdir(parents=True)
    deliv_dir.mkdir(parents=True)

    # Historical/finished prep & delivery jobs MUST NOT cause dashboard_busy
    (prep_dir / "prepjob_hist_inspect.json").write_text(
        json.dumps({"job_id": "prepjob_hist_inspect", "state": "needs_original_inspection", "finished_at": "2026-12-10T01:00:00Z"}),
        encoding="utf-8",
    )
    (prep_dir / "prepjob_hist_pending.json").write_text(
        json.dumps({"job_id": "prepjob_hist_pending", "state": "registration_pending", "finished_at": "2026-12-10T02:00:00Z"}),
        encoding="utf-8",
    )
    (prep_dir / "prepjob_hist_owner.json").write_text(
        json.dumps({"job_id": "prepjob_hist_owner", "state": "owner_prepared"}),
        encoding="utf-8",
    )
    (prep_dir / "prepjob_done_preparing.json").write_text(
        json.dumps({"job_id": "prepjob_done_preparing", "state": "preparing", "finished_at": "2026-12-10T03:00:00Z"}),
        encoding="utf-8",
    )
    (deliv_dir / "deliveryjob_hist_partial.json").write_text(
        json.dumps({"job_id": "deliveryjob_hist_partial", "state": "partial", "finished_at": "2026-12-10T04:00:00Z"}),
        encoding="utf-8",
    )
    (deliv_dir / "deliveryjob_hist_inspect.json").write_text(
        json.dumps({"job_id": "deliveryjob_hist_inspect", "state": "needs_original_inspection", "finished_at": "2026-12-10T05:00:00Z"}),
        encoding="utf-8",
    )
    (deliv_dir / "deliveryjob_done_running.json").write_text(
        json.dumps({"job_id": "deliveryjob_done_running", "state": "running", "finished_at": "2026-12-10T06:00:00Z"}),
        encoding="utf-8",
    )

    class FakeOwner:
        def __init__(self, _cfg): pass
        def universe_list(self, _u): return {"members": []}
        def coverage(self): return {"by_entity": {}}

    class FakeExecution:
        def __init__(self, _cfg): pass
        def tasks(self, **_k): return {"tasks": []}

    class FakeBatch:
        def __init__(self, _e, _d): pass
        def list(self, **_k): return {"batches": [], "total": 0}

    status = bw.read_iqs_background_status(
        config_path,
        iqs_root=tmp_path,
        owner_factory=FakeOwner,
        execution_factory=FakeExecution,
        batch_factory=FakeBatch,
        spend_reader=lambda *_a, **_k: 0,
    )
    assert status["active_preparation_jobs"] == []
    assert status["active_delivery_jobs"] == []

    tick = bw.run_iqs_background_tick(
        config_path,
        iqs_root=tmp_path,
        owner_factory=FakeOwner,
        execution_factory=FakeExecution,
        batch_factory=FakeBatch,
        spend_reader=lambda *_a, **_k: 0,
    )
    assert tick["status"] == "queue_empty"

    # Truly active states without finished_at STILL block as dashboard_busy
    (prep_dir / "prepjob_live.json").write_text(
        json.dumps({"job_id": "prepjob_live", "state": "registration_in_progress"}),
        encoding="utf-8",
    )
    busy_prep = bw.run_iqs_background_tick(
        config_path,
        iqs_root=tmp_path,
        owner_factory=FakeOwner,
        execution_factory=FakeExecution,
        batch_factory=FakeBatch,
        spend_reader=lambda *_a, **_k: 0,
    )
    assert busy_prep["status"] == "dashboard_busy"
    assert busy_prep["active_preparation_jobs"] == 1
    assert busy_prep["active_delivery_jobs"] == 0
    (prep_dir / "prepjob_live.json").unlink()

    (deliv_dir / "deliveryjob_live.json").write_text(
        json.dumps({"job_id": "deliveryjob_live", "state": "running"}),
        encoding="utf-8",
    )
    busy_deliv = bw.run_iqs_background_tick(
        config_path,
        iqs_root=tmp_path,
        owner_factory=FakeOwner,
        execution_factory=FakeExecution,
        batch_factory=FakeBatch,
        spend_reader=lambda *_a, **_k: 0,
    )
    assert busy_deliv["status"] == "dashboard_busy"
    assert busy_deliv["active_preparation_jobs"] == 0
    assert busy_deliv["active_delivery_jobs"] == 1
    (deliv_dir / "deliveryjob_live.json").unlink()

    # Corrupt/unreadable JSON job file STILL fails closed as dashboard_busy
    (deliv_dir / "deliveryjob_corrupt.json").write_text("{corrupt", encoding="utf-8")
    busy_corrupt = bw.run_iqs_background_tick(
        config_path,
        iqs_root=tmp_path,
        owner_factory=FakeOwner,
        execution_factory=FakeExecution,
        batch_factory=FakeBatch,
        spend_reader=lambda *_a, **_k: 0,
    )
    assert busy_corrupt["status"] == "dashboard_busy"
    assert busy_corrupt["active_delivery_jobs"] == 1


def test_p2_new_2_multi_bundle_timeout_after_first_bundle_drain_reports_delivered_false(tmp_path: Path):
    config_path, _ = _write_dashboard_config(tmp_path)
    b1_doc = _synthetic_execution_bundle(tmp_path, "ENT_DUAL", "bundle-dual-entity")
    b2_doc = _synthetic_execution_bundle(tmp_path, "ENT_DUAL", "bundle-dual-security")
    delivered: list[str] = []
    started: list[str] = []
    clock = [100.0]

    def fake_mono() -> float:
        return clock[0]

    def fake_sleep(seconds: float) -> None:
        clock[0] += seconds

    class FakeOwner:
        def __init__(self, _cfg): pass
        def universe_list(self, _u): return {"members": [{"entity_id": "ENT_DUAL", "membership_status": "active"}]}
        def coverage(self): return {"by_entity": {}}

    class FakePrepare:
        def __init__(self, _cfg): pass
        def bank_preview(self, _p): return {"preview_id": "prepare_" + "e" * 32, "preview_token": "t", "can_apply": True, "gaps": []}
        def apply(self, _p):
            return {
                "status": "prepared",
                "execution_bundles": [
                    {"bundle_id": "bundle-dual-entity", "execution_bundle": b1_doc},
                    {"bundle_id": "bundle-dual-security", "execution_bundle": b2_doc},
                ],
            }

    class FakeExecution:
        def __init__(self, cfg):
            self.bundles = dict(cfg.get("execution_bundles") or {})
            self.paused = False
        def replace_registered_bundles(self, bundles): self.bundles = dict(bundles)
        def preview(self, p, **_k): return {"bundle_id": p["bundle_id"], "can_start": True, "readonly_recovery": False}
        def start(self, p):
            started.append(p["bundle_id"])
            return {"status": "started", "run": {"run_id": "run-dual-1", "bundle_id": p["bundle_id"], "process_state": "running"}}
        def control(self, run_id, action):
            if action == "pause":
                self.paused = True
            return {"state": "draining"}
        def tasks(self, *, run_ids=None, **_k):
            if run_ids == ["run-dual-1"]:
                state = "process_exited" if self.paused else "running"
                return {"tasks": [{"run_id": "run-dual-1", "bundle_id": "bundle-dual-entity", "process_state": state, "exit_code": 0 if self.paused else None}]}
            return {"tasks": []}

    class FakeBatch:
        def __init__(self, _e, _d): pass
        def list(self, **_k): return {"batches": [], "total": 0}

    res = bw.run_iqs_background_tick(
        config_path,
        tick_seconds=6.0,
        min_company_remaining_seconds=1.0,
        poll_interval_seconds=3.0,
        drain_grace_seconds=10.0,
        iqs_root=tmp_path,
        owner_factory=FakeOwner,
        execution_factory=FakeExecution,
        prepare_factory=FakePrepare,
        batch_factory=FakeBatch,
        deliver_fn=lambda bid, **_k: (delivered.append(bid) or {"status": "delivered"}),
        spend_reader=lambda *_a, **_k: 0,
        monotonic_fn=fake_mono,
        sleep_fn=fake_sleep,
    )
    assert started == ["bundle-dual-entity"]
    assert delivered == ["bundle-dual-entity"]
    assert res["stop_reason"] == "tick_time_budget_reached"
    assert res["status"] == "tick_time_budget_reached"
    assert len(res["companies"]) == 1
    assert res["companies"][0]["status"] == "timed_out"
    assert res["companies"][0]["delivered"] is False


# ---------------------------------------------------------------------------
# 10. 90-day TTL freshness, question-bank upgrade detection & multi-stage queue
# ---------------------------------------------------------------------------
_FACT_PKG_ID = "pkg_275761474d11d99f115bec6824ad722452f564b20cc88e2761532097dad03129"


def _create_observations_db(path: Path, rows: list[tuple[str, str, str, str, dict[str, Any]]]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    try:
        conn.execute(
            """
            CREATE TABLE quick_scan_observation (
                observation_id TEXT PRIMARY KEY,
                entity_id TEXT NOT NULL,
                question_id TEXT NOT NULL,
                observed_at TEXT NOT NULL,
                answer_status TEXT NOT NULL,
                payload_json TEXT NOT NULL
            )
            """
        )
        conn.executemany(
            """
            INSERT INTO quick_scan_observation (
                observation_id, entity_id, question_id, observed_at, answer_status, payload_json
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            [
                (
                    f"obs_{idx}_{eid}_{qid}",
                    eid,
                    qid,
                    obs_at,
                    status,
                    json.dumps(payload, ensure_ascii=False),
                )
                for idx, (eid, qid, obs_at, status, payload) in enumerate(rows)
            ],
        )
        conn.commit()
    finally:
        conn.close()
    return path


def _sample_routing_profile(entity_id: str, *, industry: str = "materials") -> dict[str, Any]:
    return {
        "entity_id": entity_id,
        "label": f"Synthetic {entity_id}",
        "verified_facts": [
            {
                "module_id": "operating",
                "confidence": "high",
                "evidence_type": "operating_economics",
                "rationale": "Operating manufacturer",
                "sources": [
                    {
                        "title": "Filing",
                        "url": "https://example.invalid/operating",
                        "published_at": "2026-12-01",
                        "entity_id": entity_id,
                        "claim": "operating",
                    }
                ],
            },
            {
                "module_id": industry,
                "confidence": "high",
                "evidence_type": "business_activity",
                "materiality": {"revenue_share": 0.8},
                "rationale": f"Primary {industry} business",
                "sources": [
                    {
                        "title": "Filing",
                        "url": f"https://example.invalid/{industry}",
                        "published_at": "2026-12-01",
                        "entity_id": entity_id,
                        "claim": industry,
                    }
                ],
            },
            {
                "module_id": "mature",
                "confidence": "high",
                "evidence_type": "lifecycle_mature",
                "rationale": "Mature issuer",
                "sources": [
                    {
                        "title": "Filing",
                        "url": "https://example.invalid/mature",
                        "published_at": "2026-12-01",
                        "entity_id": entity_id,
                        "claim": "mature",
                    }
                ],
            },
        ],
    }


def _obs_rows_for_questions(
    entity_id: str,
    hashes: dict[str, tuple[str, str]],
    *,
    observed_at: str,
    pkg_id: str,
    release_id: str,
    override_hashes: dict[str, tuple[str, str]] | None = None,
    override_times: dict[str, str] | None = None,
    skip_qids: set[str] | None = None,
) -> list[tuple[str, str, str, str, dict[str, Any]]]:
    rows: list[tuple[str, str, str, str, dict[str, Any]]] = []
    for qid, (def_sha, sem_sha) in hashes.items():
        if skip_qids and qid in skip_qids:
            continue
        if override_hashes and qid in override_hashes:
            def_sha, sem_sha = override_hashes[qid]
        ts = override_times.get(qid, observed_at) if override_times else observed_at
        rows.append((
            entity_id,
            qid,
            ts,
            "scored" if not qid.startswith("FACT_") else "answered",
            {
                "module_package_id": pkg_id,
                "module_release_id": release_id,
                "question_definition_sha256": def_sha,
                "question_semantic_sha256": sem_sha,
            },
        ))
    return rows


def test_ttl_90d_expiry_and_question_bank_upgrade_detection(tmp_path: Path):
    catalog = bw.load_active_question_bank_catalog(ROOT, module_package_id=_FACT_PKG_ID)
    assert catalog is not None
    assert len(catalog["basic_question_ids"]) == 36
    assert catalog["has_fact_bank"] is True
    assert len(catalog["general_fact_ids"]) == 24

    now = datetime(2026, 12, 17, 12, 0, 0, tzinfo=timezone.utc)
    fresh_ts = "2026-09-20T12:00:00Z"     # 88 days ago -> FRESH within 90d (2160h)
    expired_ts = "2026-09-16T12:00:00Z"   # 92 days ago -> EXPIRED (>90d)
    recent_ts = "2026-12-16T12:00:00Z"    # 1 day ago

    rows: list[tuple[str, str, str, str, dict[str, Any]]] = []
    # ENT_FRESH: 36/36 scanned 88 days ago with current hashes -> COMPLETE
    rows.extend(
        _obs_rows_for_questions(
            "ENT_FRESH",
            catalog["basic_hashes"],
            observed_at=fresh_ts,
            pkg_id=catalog["module_package_id"],
            release_id=catalog["module_release_id"],
        )
    )
    # ENT_EXPIRED_ALL: 36/36 scanned 92 days ago -> stale_or_upgraded, full bank refresh (question_ids=None)
    rows.extend(
        _obs_rows_for_questions(
            "ENT_EXPIRED_ALL",
            catalog["basic_hashes"],
            observed_at=expired_ts,
            pkg_id=catalog["module_package_id"],
            release_id=catalog["module_release_id"],
        )
    )
    # ENT_UPGRADED_2Q: 36/36 scanned 1 day ago, but IQS_01 def_sha & PORTER_02 sem_sha changed -> re-queue ONLY 2q
    rows.extend(
        _obs_rows_for_questions(
            "ENT_UPGRADED_2Q",
            catalog["basic_hashes"],
            observed_at=recent_ts,
            pkg_id=catalog["module_package_id"],
            release_id=catalog["module_release_id"],
            override_hashes={
                "IQS_01": ("old_def_sha", catalog["basic_hashes"]["IQS_01"][1]),
                "PORTER_02": (catalog["basic_hashes"]["PORTER_02"][0], "old_sem_sha"),
            },
        )
    )
    # ENT_PARTIAL_EXPIRED: 34 fresh + 2 expired -> re-queue ONLY those 2q
    rows.extend(
        _obs_rows_for_questions(
            "ENT_PARTIAL_EXPIRED",
            catalog["basic_hashes"],
            observed_at=recent_ts,
            pkg_id=catalog["module_package_id"],
            release_id=catalog["module_release_id"],
            override_times={"IQS_05": expired_ts, "DUPONT_01": expired_ts},
        )
    )

    obs_db = _create_observations_db(tmp_path / "scan_observations.sqlite", rows)
    loaded = bw.read_latest_entity_observations(obs_db)
    assert loaded is not None

    class FakeOwner:
        def universe_list(self, _u):
            return {
                "members": [
                    {"entity_id": eid, "membership_status": "active"}
                    for eid in ("ENT_FRESH", "ENT_EXPIRED_ALL", "ENT_UPGRADED_2Q", "ENT_PARTIAL_EXPIRED")
                ]
            }

        def coverage(self):
            return {}

    selection = bw.select_background_candidates(
        FakeOwner(),
        universe_id="UNI_TEST",
        stage="basic",
        ttl_hours=2160,
        now_utc=now,
        observations_by_entity=loaded,
        question_catalog=catalog,
    )
    assert selection["active_stage"] == "basic"
    assert selection["scanned_complete"] == 1
    assert selection["stale_or_upgraded_count"] == 3
    assert selection["eligible_entity_ids"] == ["ENT_EXPIRED_ALL", "ENT_PARTIAL_EXPIRED", "ENT_UPGRADED_2Q"]

    plans = {p["entity_id"]: p for p in selection["eligible_plans"]}
    assert plans["ENT_EXPIRED_ALL"]["question_ids"] is None  # all 36 expired -> full basic
    assert plans["ENT_EXPIRED_ALL"]["expired_count"] == 36
    assert set(plans["ENT_PARTIAL_EXPIRED"]["question_ids"]) == {"IQS_05", "DUPONT_01"}
    assert plans["ENT_PARTIAL_EXPIRED"]["expired_count"] == 2
    assert set(plans["ENT_UPGRADED_2Q"]["question_ids"]) == {"IQS_01", "PORTER_02"}
    assert plans["ENT_UPGRADED_2Q"]["upgraded_count"] == 2


def test_multistage_auto_progression_basic_to_specialized_to_facts_to_complete(tmp_path: Path):
    catalog = bw.load_active_question_bank_catalog(ROOT, module_package_id=_FACT_PKG_ID)
    assert catalog is not None
    now = datetime(2026, 12, 17, 12, 0, 0, tzinfo=timezone.utc)
    fresh_ts = "2026-12-16T12:00:00Z"

    routing_profiles = {
        "prof_alpha": _sample_routing_profile("ENT_ALPHA", industry="materials"),
    }
    spec_alpha = bw._resolve_entity_profile_spec(
        "ENT_ALPHA", "prof_alpha", routing_profiles["prof_alpha"], catalog
    )
    assert spec_alpha is not None
    assert len(spec_alpha["specialized_question_ids"]) == 12
    assert len(spec_alpha["fact_ids"]) == 27  # 24 general + OPERATING + MATERIALS + MATURE

    class FakeOwner:
        def universe_list(self, _u):
            return {
                "members": [
                    {"entity_id": "ENT_ALPHA", "membership_status": "active"},
                    {"entity_id": "ENT_BETA", "membership_status": "active"},
                ]
            }

        def coverage(self):
            return {}

    # Phase 1: ENT_BETA missing basic -> auto stays in Stage 1 (basic)
    rows_p1 = _obs_rows_for_questions(
        "ENT_ALPHA",
        catalog["basic_hashes"],
        observed_at=fresh_ts,
        pkg_id=catalog["module_package_id"],
        release_id=catalog["module_release_id"],
    )
    obs_p1 = bw.read_latest_entity_observations(_create_observations_db(tmp_path / "p1.sqlite", rows_p1))
    sel1 = bw.select_background_candidates(
        FakeOwner(),
        universe_id="UNI_TEST",
        stage="auto",
        ttl_hours=2160,
        now_utc=now,
        observations_by_entity=obs_p1,
        question_catalog=catalog,
        routing_profiles=routing_profiles,
    )
    assert sel1["active_stage"] == "basic"
    assert sel1["eligible_entity_ids"] == ["ENT_BETA"]
    assert sel1["stages"]["basic"]["complete_count"] == 1
    assert sel1["stages"]["specialized"]["applicable_entities"] == 1
    assert sel1["stages"]["facts"]["applicable_entities"] == 2

    # Phase 2: Both complete fresh basic -> auto advances to Stage 2 (specialized) for ENT_ALPHA
    rows_p2 = [
        *rows_p1,
        *_obs_rows_for_questions(
            "ENT_BETA",
            catalog["basic_hashes"],
            observed_at=fresh_ts,
            pkg_id=catalog["module_package_id"],
            release_id=catalog["module_release_id"],
        ),
    ]
    obs_p2 = bw.read_latest_entity_observations(_create_observations_db(tmp_path / "p2.sqlite", rows_p2))
    sel2 = bw.select_background_candidates(
        FakeOwner(),
        universe_id="UNI_TEST",
        stage="auto",
        ttl_hours=2160,
        now_utc=now,
        observations_by_entity=obs_p2,
        question_catalog=catalog,
        routing_profiles=routing_profiles,
    )
    assert sel2["active_stage"] == "specialized"
    assert sel2["eligible_entity_ids"] == ["ENT_ALPHA"]
    plan2 = sel2["eligible_plans"][0]
    assert plan2["mode"] == "full"
    assert plan2["profile_id"] == "prof_alpha"
    assert len(plan2["question_ids"]) == 12
    assert all(not q.startswith(("IQS_", "DUPONT_", "PORTER_")) for q in plan2["question_ids"])

    # Phase 3: ENT_ALPHA also completes fresh specialized -> auto advances to Stage 3 (facts), chunked to 15
    rows_p3 = [
        *rows_p2,
        *_obs_rows_for_questions(
            "ENT_ALPHA",
            spec_alpha["specialized_hashes"],
            observed_at=fresh_ts,
            pkg_id=catalog["module_package_id"],
            release_id=catalog["module_release_id"],
        ),
    ]
    obs_p3 = bw.read_latest_entity_observations(_create_observations_db(tmp_path / "p3.sqlite", rows_p3))
    sel3 = bw.select_background_candidates(
        FakeOwner(),
        universe_id="UNI_TEST",
        stage="auto",
        ttl_hours=2160,
        facts_batch_size=15,
        now_utc=now,
        observations_by_entity=obs_p3,
        question_catalog=catalog,
        routing_profiles=routing_profiles,
    )
    assert sel3["active_stage"] == "facts"
    assert sel3["eligible_entity_ids"] == ["ENT_ALPHA", "ENT_BETA"]
    plans3 = {p["entity_id"]: p for p in sel3["eligible_plans"]}
    assert plans3["ENT_ALPHA"]["mode"] == "full"
    assert plans3["ENT_ALPHA"]["profile_id"] == "prof_alpha"
    assert plans3["ENT_ALPHA"]["question_ids"] == spec_alpha["fact_ids"][:15]
    assert plans3["ENT_BETA"]["mode"] == "full"
    assert plans3["ENT_BETA"]["profile_id"] is None
    assert plans3["ENT_BETA"]["question_ids"] == catalog["general_fact_ids"][:15]

    # Phase 4: Both complete fresh facts -> active_stage == "complete", 0 eligible
    rows_p4 = [
        *rows_p3,
        *_obs_rows_for_questions(
            "ENT_ALPHA",
            spec_alpha["fact_hashes"],
            observed_at=fresh_ts,
            pkg_id=catalog["module_package_id"],
            release_id=catalog["module_release_id"],
        ),
        *_obs_rows_for_questions(
            "ENT_BETA",
            catalog["general_fact_hashes"],
            observed_at=fresh_ts,
            pkg_id=catalog["module_package_id"],
            release_id=catalog["module_release_id"],
        ),
    ]
    obs_p4 = bw.read_latest_entity_observations(_create_observations_db(tmp_path / "p4.sqlite", rows_p4))
    sel4 = bw.select_background_candidates(
        FakeOwner(),
        universe_id="UNI_TEST",
        stage="auto",
        ttl_hours=2160,
        now_utc=now,
        observations_by_entity=obs_p4,
        question_catalog=catalog,
        routing_profiles=routing_profiles,
    )
    assert sel4["active_stage"] == "complete"
    assert sel4["eligible_entity_ids"] == []
    assert sel4["stages"]["basic"]["complete_count"] == 2
    assert sel4["stages"]["specialized"]["complete_count"] == 1
    assert sel4["stages"]["facts"]["complete_count"] == 2


def test_stage_scoped_cooldown_and_release_invalidated_cached_skip(tmp_path: Path):
    state_root = tmp_path / "state"
    state_root.mkdir(parents=True)
    now = datetime(2026, 12, 17, 12, 0, 0, tzinfo=timezone.utc)
    history = [
        {
            "finished_at": "2026-12-16T12:00:00Z",
            "active_stage": "basic",
            "module_release_id": "modrel_old",
            "companies": [
                {"entity_id": "ENT_A", "stage": "basic", "status": "prepare_blocked"},
                {"entity_id": "ENT_B", "stage": "basic", "status": "cached", "module_release_id": "modrel_old"},
            ],
        }
    ]
    (state_root / "iqs-background-runs.jsonl").write_text(
        "\n".join(json.dumps(h) for h in history) + "\n", encoding="utf-8"
    )
    # Cooldown in basic does NOT block specialized or facts!
    assert bw.cooled_down_entities(state_root, now_utc=now, stage="basic") == {"ENT_A"}
    assert bw.cooled_down_entities(state_root, now_utc=now, stage="specialized") == set()
    assert bw.cooled_down_entities(state_root, now_utc=now, stage="facts") == set()

    # Cached skip applies under same release, but invalidates when bank upgrades to modrel_new!
    assert bw.recently_cached_entities(
        state_root, now_utc=now, stage="basic", active_release_id="modrel_old"
    ) == {"ENT_B"}
    assert bw.recently_cached_entities(
        state_root, now_utc=now, stage="basic", active_release_id="modrel_new"
    ) == set()
    assert bw.recently_cached_entities(
        state_root, now_utc=now, stage="specialized", active_release_id="modrel_old"
    ) == set()


def test_tick_reads_owner_ttl_and_forwards_profile_and_subset_for_specialized(tmp_path: Path):
    catalog = bw.load_active_question_bank_catalog(ROOT, module_package_id=_FACT_PKG_ID)
    assert catalog is not None
    now = datetime(2026, 12, 17, 12, 0, 0, tzinfo=timezone.utc)
    fresh_ts = "2026-12-16T12:00:00Z"

    routing_profiles = {
        "prof_ent1": _sample_routing_profile("ENT_1", industry="semiconductors"),
    }
    config_path, state_root = _write_dashboard_config(
        tmp_path,
        prepare_extra={
            "module_package_id": _FACT_PKG_ID,
            "routing_profiles": routing_profiles,
        },
    )
    # Write 90-day policy (2160h) under owner-workspace/config/quick_scan_refresh.json
    ws_root = tmp_path / "workspace"
    (ws_root / "config").mkdir(parents=True, exist_ok=True)
    (ws_root / "config" / "quick_scan_refresh.json").write_text(
        json.dumps({"ttl_hours": 2160}), encoding="utf-8"
    )
    obs_db = ws_root / "data" / "quick_scan" / "scan_observations.sqlite"
    _create_observations_db(
        obs_db,
        _obs_rows_for_questions(
            "ENT_1",
            catalog["basic_hashes"],
            observed_at=fresh_ts,
            pkg_id=catalog["module_package_id"],
            release_id=catalog["module_release_id"],
        ),
    )

    seen_requests: list[dict[str, Any]] = []

    class FakeOwner:
        def __init__(self, _cfg): pass
        def universe_list(self, _u):
            return {"members": [{"entity_id": "ENT_1", "membership_status": "active"}]}
        def coverage(self):
            return {}

    class FakePrepare:
        def __init__(self, _cfg): pass
        def bank_preview(self, req):
            seen_requests.append(dict(req))
            return {"preview_id": "prepare_" + "a" * 32, "preview_token": "tok", "can_apply": True, "gaps": []}
        def apply(self, _req):
            return {"status": "cached"}

    class FakeExecution:
        def __init__(self, _cfg): pass
        def tasks(self, **_k): return {"tasks": []}

    class FakeBatch:
        def __init__(self, _e, _d): pass
        def list(self, **_k): return {"batches": [], "total": 0}

    res = bw.run_iqs_background_tick(
        config_path,
        iqs_root=ROOT,
        owner_factory=FakeOwner,
        prepare_factory=FakePrepare,
        execution_factory=FakeExecution,
        batch_factory=FakeBatch,
        spend_reader=lambda *_a, **_k: 0,
        now_fn=lambda: now,
    )
    assert res["ttl_hours"] == 2160
    assert res["active_stage"] == "specialized"
    assert len(seen_requests) == 1
    req = seen_requests[0]
    assert req["entity_id"] == "ENT_1"
    assert req["mode"] == "full"
    assert req["profile_id"] == "prof_ent1"
    assert len(req["question_ids"]) == 12
    assert res["companies"][0]["stage"] == "specialized"
    assert res["companies"][0]["profile_id"] == "prof_ent1"
    assert res["companies"][0]["requested_question_count"] == 12
    _assert_no_paths_or_secrets(res, forbidden_tokens=[str(tmp_path), str(ROOT)])


def test_daily_budget_headroom_check_stops_cleanly_before_launch_and_avoids_false_cooldown(
    tmp_path: Path,
):
    budget_policy = tmp_path / "budget-policy.json"
    budget_policy.write_text(
        json.dumps({"budget": {"currency": "USD", "max_cost_per_attempt": 0.25, "max_daily_utc_cost": 2.0}}),
        encoding="utf-8",
    )
    deployment = tmp_path / "deployment.json"
    deployment.write_text(
        json.dumps({"budget_policy_file": str(budget_policy), "work_store": str(tmp_path / "work.sqlite")}),
        encoding="utf-8",
    )
    config_path, state_root = _write_dashboard_config(
        tmp_path,
        prepare_extra={"admission_config": str(deployment)},
    )
    assert bw.resolve_min_attempt_reserve_micros({"prepare": {"admission_config": str(deployment)}}) == 250_000

    prepared_called: list[str] = []

    class FakeOwner:
        def __init__(self, _cfg): pass
        def universe_list(self, _u):
            return {"members": [{"entity_id": "ENT_HEADROOM", "membership_status": "active"}]}
        def coverage(self):
            return {}

    class FakePrepare:
        def __init__(self, _cfg): pass
        def bank_preview(self, req):
            prepared_called.append(req["entity_id"])
            raise AssertionError("must not prepare when remaining daily budget < max_cost_per_attempt")

    class FakeExecution:
        def __init__(self, _cfg): pass
        def tasks(self, **_k): return {"tasks": []}

    class FakeBatch:
        def __init__(self, _e, _d): pass
        def list(self, **_k): return {"batches": [], "total": 0}

    # Spent $1.883539 / $2.00 -> remaining $0.116 < $0.25 reservation floor -> clean stop, exit 0!
    res = bw.run_iqs_background_tick(
        config_path,
        daily_usd_cap=2.00,
        iqs_root=tmp_path,
        owner_factory=FakeOwner,
        prepare_factory=FakePrepare,
        execution_factory=FakeExecution,
        batch_factory=FakeBatch,
        spend_reader=lambda *_a, **_k: 1_883_539,
    )
    assert prepared_called == []
    assert res["status"] == "daily_budget_cap_reached"
    assert res["stop_reason"] == "daily_budget_cap_reached"
    assert res["status"] in bw.CLEAN_EXIT_STATUSES
    assert res["companies"] == []
    assert bw.cooled_down_entities(state_root, now_utc=datetime.now(timezone.utc), stage="basic") == set()


def test_mid_company_daily_budget_exhaustion_delivers_partial_and_avoids_false_cooldown(
    tmp_path: Path,
):
    budget_policy = tmp_path / "budget-policy.json"
    budget_policy.write_text(
        json.dumps({"budget": {"currency": "USD", "max_cost_per_attempt": 0.25, "max_daily_utc_cost": 2.0}}),
        encoding="utf-8",
    )
    deployment = tmp_path / "deployment.json"
    deployment.write_text(
        json.dumps({"budget_policy_file": str(budget_policy), "work_store": str(tmp_path / "work.sqlite")}),
        encoding="utf-8",
    )
    config_path, state_root = _write_dashboard_config(
        tmp_path,
        prepare_extra={"admission_config": str(deployment)},
    )
    now = datetime(2026, 12, 18, 20, 0, 0, tzinfo=timezone.utc)
    # Spend starts at $1.70 (headroom $0.30 >= $0.25), then after child starts rises to $1.86 (< $0.25 left)
    spend_state = {"micros": 1_700_000}
    delivered_bundles: list[str] = []

    class FakeOwner:
        def __init__(self, _cfg): pass
        def universe_list(self, _u):
            return {"members": [{"entity_id": "ENT_MIDCAP", "membership_status": "active"}]}
        def coverage(self):
            return {}

    class FakePrepare:
        def __init__(self, _cfg): pass
        def bank_preview(self, _req):
            return {"preview_id": "prepare_" + "b" * 32, "preview_token": "tok", "can_apply": True, "gaps": []}
        def apply(self, _req):
            return {"status": "applied", "company_preparation_id": "prepare_" + "b" * 32}

    class FakeExecution:
        def __init__(self, _cfg): pass
        def tasks(self, **_k): return {"tasks": []}
        def replace_registered_bundles(self, _b): pass
        def preview(self, _req): return {"can_start": True, "work_items": []}
        def start(self, _req):
            # Child hits daily_budget_exhausted and exits 1 after spending $0.16
            spend_state["micros"] = 1_860_000
            return {"run": {"run_id": "run_mid", "process_state": "process_exited", "exit_code": 1}}

    class FakeBatch:
        def __init__(self, _e, _d): pass
        def list(self, **_k): return {"batches": [], "total": 0}

    class FakeService:
        def __init__(self, **_k):
            self.config = {"execution_bundles": {"b-1": _synthetic_execution_bundle(tmp_path, "ENT_MIDCAP", "b-1")}}
        def _register_prepared(self, _apply, _dep):
            return {"bundle_ids": ["b-1"]}

    res = bw.run_iqs_background_tick(
        config_path,
        daily_usd_cap=2.00,
        iqs_root=tmp_path,
        owner_factory=FakeOwner,
        prepare_factory=FakePrepare,
        execution_factory=FakeExecution,
        batch_factory=FakeBatch,
        service_factory=FakeService,
        deliver_fn=lambda bid, **_k: delivered_bundles.append(bid) or {"status": "delivered"},
        spend_reader=lambda *_a, **_k: spend_state["micros"],
        now_fn=lambda: now,
    )
    assert delivered_bundles == ["b-1"]
    assert res["status"] == "daily_budget_cap_reached"
    assert res["stop_reason"] == "daily_budget_cap_reached"
    assert res["status"] in bw.CLEAN_EXIT_STATUSES
    assert res["companies"][0]["status"] == "daily_budget_cap_reached"
    assert bw.cooled_down_entities(state_root, now_utc=now, stage="basic") == set()


def test_render_windows_task_xml_forwards_zero_min_remaining_seconds(tmp_path: Path):
    xml_text = bw.render_windows_task_xml(
        script_path=tmp_path / "iqs_background_worker.py",
        dashboard_config_path=tmp_path / "dashboard.local.json",
        python_executable=Path(sys.executable),
        interval_minutes=1,
        max_companies=10,
        max_concurrent_companies=3,
        tick_seconds=2400.0,
        min_company_remaining_seconds=0.0,
    )
    root = xml_et.fromstring(xml_text.split("\n", 1)[1])
    interval = root.find(".//t:Repetition/t:Interval", _TASK_NS)
    args = root.find(".//t:Exec/t:Arguments", _TASK_NS)
    assert interval is not None and interval.text == "PT1M"
    assert args is not None and "--min-company-remaining-seconds 0" in (args.text or "")
    assert "--max-companies 10" in (args.text or "")
    assert "--max-concurrent-companies 3" in (args.text or "")


def test_run_iqs_background_tick_runs_multiple_companies_concurrently_and_refills(tmp_path: Path):
    config_path, _state_root = _write_dashboard_config(tmp_path)
    now = datetime(2026, 12, 18, 21, 0, 0, tzinfo=timezone.utc)
    clock = [0.0]

    def fake_mono() -> float:
        return clock[0]

    def fake_sleep(seconds: float) -> None:
        clock[0] += seconds

    active_runs: dict[str, int] = {}
    max_observed_active = [0]
    started_order: list[str] = []
    delivered_order: list[str] = []

    class FakeOwner:
        def __init__(self, _cfg): pass
        def universe_list(self, _u):
            return {
                "members": [
                    {"entity_id": "ENT_A", "membership_status": "active"},
                    {"entity_id": "ENT_B", "membership_status": "active"},
                    {"entity_id": "ENT_C", "membership_status": "active"},
                ]
            }
        def coverage(self):
            return {}

    class FakePrepare:
        def __init__(self, _cfg): pass
        def bank_preview(self, req):
            eid = req["entity_id"]
            return {"preview_id": f"prepare_{eid}", "preview_token": "tok", "can_apply": True, "gaps": []}
        def apply(self, req):
            return {"status": "applied", "company_preparation_id": req["preview_id"]}

    class FakeExecution:
        def __init__(self, _cfg): pass
        def tasks(self, **_k):
            out = []
            for run_id, polls_left in list(active_runs.items()):
                if polls_left <= 0:
                    out.append({"run_id": run_id, "process_state": "process_exited", "exit_code": 0})
                else:
                    active_runs[run_id] = polls_left - 1
                    out.append({"run_id": run_id, "process_state": "running"})
            return {"tasks": out}
        def replace_registered_bundles(self, _b): pass
        def preview(self, _req): return {"can_start": True, "work_items": []}
        def start(self, req):
            bid = req["bundle_id"]
            run_id = f"run_{bid}"
            started_order.append(bid)
            # ENT_A finishes after 1 poll, ENT_B after 2 polls, ENT_C after 1 poll
            active_runs[run_id] = 1 if bid != "bundle-ENT_B" else 2
            running_now = sum(1 for v in active_runs.values() if v > 0)
            max_observed_active[0] = max(max_observed_active[0], running_now)
            return {"run": {"run_id": run_id, "process_state": "running"}}

    class FakeBatch:
        def __init__(self, _e, _d): pass
        def list(self, **_k): return {"batches": [], "total": 0}

    class FakeService:
        def __init__(self, **_k):
            self.config = {"execution_bundles": {}}
        def _register_prepared(self, apply_result, _dep):
            eid = apply_result["company_preparation_id"].removeprefix("prepare_")
            bid = f"bundle-{eid}"
            self.config["execution_bundles"][bid] = _synthetic_execution_bundle(tmp_path, eid, bid)
            return {"bundle_ids": [bid]}

    res = bw.run_iqs_background_tick(
        config_path,
        daily_usd_cap=2.00,
        max_companies=3,
        max_concurrent_companies=2,
        tick_seconds=600.0,
        min_company_remaining_seconds=0.0,
        poll_interval_seconds=1.0,
        iqs_root=tmp_path,
        owner_factory=FakeOwner,
        prepare_factory=FakePrepare,
        execution_factory=FakeExecution,
        batch_factory=FakeBatch,
        service_factory=FakeService,
        deliver_fn=lambda bid, **_k: delivered_order.append(bid) or {"status": "delivered"},
        spend_reader=lambda *_a, **_k: 0,
        now_fn=lambda: now,
        monotonic_fn=fake_mono,
        sleep_fn=fake_sleep,
    )
    assert max_observed_active[0] == 2
    assert started_order == ["bundle-ENT_A", "bundle-ENT_B", "bundle-ENT_C"]
    assert set(delivered_order) == {"bundle-ENT_A", "bundle-ENT_B", "bundle-ENT_C"}
    assert res["status"] == "completed"
    assert res["stop_reason"] == "max_companies_reached"
    assert len(res["companies"]) == 3
    assert all(c["status"] == "completed" and c["delivered"] is True for c in res["companies"])


def test_reconcile_stale_work_db_budget_attempts_unlocks_dead_slots_and_spend(tmp_path: Path):
    """reconcile_stale_work_db_budget_attempts settles dead timed-out/crashed slots via QuickScanWorkStore."""
    stockqa_root = Path(r"C:\Users\郑曾波\Projects\StockQAbyLLM")
    if not stockqa_root.is_dir():
        pytest.skip("StockQAbyLLM sibling repo not present")
    if str(stockqa_root) not in sys.path:
        sys.path.insert(0, str(stockqa_root))
    from src.utils.quick_scan_work_store import QuickScanWorkStore

    clock_now = [1_800_000_000.0]
    work_db = tmp_path / "work.sqlite"
    store = QuickScanWorkStore(work_db, clock=lambda: clock_now[0])
    policy = {
        "configured": True,
        "policy_id": "POL_bg_stale",
        "policy_version": "v1",
        "budget": {
            "currency": "USD",
            "max_cost": 50.0,
            "max_requests": 1000,
            "max_cost_per_attempt": 0.25,
        },
        "dispatch": {"max_in_flight_total": 3},
        "cost_policy": {
            "pricing_basis": "user_cap",
            "reserve_before_dispatch": True,
            "unknown_actual_cost_action": "retain_reservation_and_pause",
        },
        "routes": [
            {
                "id": "glm-54-secondary",
                "quota_group": "glm-coding",
                "max_in_flight": 1,
                "provider_config_ref": "glm",
                "model": "glm-5.4",
            },
            {
                "id": "deepseek-search-primary",
                "quota_group": "deepseek_tools_search",
                "max_in_flight": 1,
                "provider_config_ref": "deepseek",
                "model": "deepseek-search",
            },
        ],
        "quota_groups": [
            {"id": "glm-coding", "max_in_flight": 1},
            {"id": "deepseek_tools_search", "max_in_flight": 1},
        ],
    }
    store.configure_quick_scan_budget(policy)
    store.reserve_budget_attempt(
        policy,
        budget_attempt_id="DISPATCH_glm_dead",
        route_id="glm-54-secondary",
        provider="glm",
        model_requested="glm-5.4",
        quota_group="glm-coding",
    )
    store.record_budget_outcome("DISPATCH_glm_dead", outcome="unknown", http_status_code=None)
    store.reserve_budget_attempt(
        policy,
        budget_attempt_id="DISPATCH_ds_crash",
        route_id="deepseek-search-primary",
        provider="deepseek",
        model_requested="deepseek-search",
        quota_group="deepseek_tools_search",
    )

    clock_now[0] += 605.0
    assert bw.read_work_db_daily_utc_spend_micros(work_db, now_epoch=clock_now[0]) == 500_000

    reconciled = bw.reconcile_stale_work_db_budget_attempts(
        work_db,
        stockqa_root=stockqa_root,
        now_epoch=clock_now[0],
    )
    assert [r["budget_attempt_id"] for r in reconciled] == [
        "DISPATCH_glm_dead",
        "DISPATCH_ds_crash",
    ]
    assert bw.read_work_db_daily_utc_spend_micros(work_db, now_epoch=clock_now[0]) == 1_000
    assert bw.reconcile_stale_work_db_budget_attempts(
        tmp_path / "missing.sqlite", stockqa_root=stockqa_root
    ) == []


def test_cross_midnight_unfinished_cutoff_and_failed_entity_demotion(tmp_path: Path):
    """Unfinished work_items reuse their original cutoff across UTC midnight; recently failed entities move to tail."""
    config_path, state_root = _write_dashboard_config(tmp_path)
    work_db = tmp_path / "work.sqlite"
    conn = sqlite3.connect(work_db)
    try:
        conn.execute(
            "CREATE TABLE work_item (work_item_id TEXT PRIMARY KEY, entity_id TEXT, status TEXT)"
        )
        conn.execute(
            "CREATE TABLE quick_scan_owner_refresh_binding (work_item_id TEXT PRIMARY KEY, binding_json TEXT)"
        )
        conn.execute("INSERT INTO work_item VALUES ('W1', 'ENT_CARRYOVER', 'pending')")
        conn.execute(
            "INSERT INTO quick_scan_owner_refresh_binding VALUES ('W1', ?)",
            (json.dumps({"information_cutoff": "2026-12-17"}),),
        )
        conn.commit()
    finally:
        conn.close()

    now = datetime(2026, 12, 19, 10, 0, 0, tzinfo=timezone.utc)
    cutoffs = bw.read_unfinished_entity_cutoffs(work_db, now_utc=now, ttl_hours=2160)
    assert cutoffs == {"ENT_CARRYOVER": "2026-12-17"}

    # Record ENT_BROKEN as recently failed in tick history -> must be demoted behind ENT_HEALTHY even with cooldown_days=0.
    state_root.mkdir(parents=True, exist_ok=True)
    (state_root / "iqs-background-runs.jsonl").write_text(
        json.dumps(
            {
                "started_at": "2026-12-19T09:00:00Z",
                "finished_at": "2026-12-19T09:05:00Z",
                "active_stage": "basic",
                "companies": [
                    {
                        "entity_id": "ENT_BROKEN",
                        "stage": "basic",
                        "status": "failed",
                        "error_code": "native_question_work_unavailable",
                        "finished_at": "2026-12-19T09:05:00Z",
                    }
                ],
            }
        )
        + "\n",
        encoding="utf-8",
    )

    seen_prepare_calls: list[tuple[str, str]] = []

    class FakeOwner:
        def __init__(self, _cfg): pass
        def universe_list(self, _u):
            return {
                "members": [
                    {"entity_id": "ENT_BROKEN", "membership_status": "active"},
                    {"entity_id": "ENT_CARRYOVER", "membership_status": "active"},
                ]
            }
        def coverage(self): return {}

    class FakePrepare:
        def __init__(self, _cfg): pass
        def bank_preview(self, req):
            seen_prepare_calls.append((req["entity_id"], req["as_of"]))
            if req["entity_id"] == "ENT_BROKEN":
                raise RuntimeError("native_question_work_unavailable")
            return {"preview_id": f"prepare_{req['entity_id']}", "preview_token": "tok", "can_apply": True, "gaps": []}
        def apply(self, req):
            return {"status": "applied", "company_preparation_id": req["preview_id"]}

    class FakeExecution:
        def __init__(self, _cfg): pass
        def tasks(self, **_k): return {"tasks": []}
        def replace_registered_bundles(self, _b): pass
        def preview(self, _req): return {"can_start": True, "work_items": []}
        def start(self, req):
            return {"run": {"run_id": f"run_{req['bundle_id']}", "process_state": "process_exited", "exit_code": 0}}

    class FakeBatch:
        def __init__(self, _e, _d): pass
        def list(self, **_k): return {"batches": [], "total": 0}

    class FakeService:
        def __init__(self, **_k): self.config = {"execution_bundles": {}}
        def _register_prepared(self, apply_result, _dep):
            eid = apply_result["company_preparation_id"].removeprefix("prepare_")
            bid = f"bundle-{eid}"
            self.config["execution_bundles"][bid] = _synthetic_execution_bundle(tmp_path, eid, bid)
            return {"bundle_ids": [bid]}

    res = bw.run_iqs_background_tick(
        config_path,
        max_companies=1,
        max_concurrent_companies=1,
        cooldown_days=0,
        iqs_root=tmp_path,
        work_db_path=work_db,
        owner_factory=FakeOwner,
        prepare_factory=FakePrepare,
        execution_factory=FakeExecution,
        batch_factory=FakeBatch,
        service_factory=FakeService,
        deliver_fn=lambda _bid, **_k: {"status": "delivered"},
        spend_reader=lambda *_a, **_k: 0,
        now_fn=lambda: now,
    )
    # ENT_CARRYOVER was promoted ahead of ENT_BROKEN AND prepared with its original 2026-12-17 cutoff!
    assert seen_prepare_calls == [("ENT_CARRYOVER", "2026-12-17")]
    assert res["status"] == "completed"
    assert res["companies"][0]["entity_id"] == "ENT_CARRYOVER"
    assert res["companies"][0]["delivered"] is True


def test_tick_status_mixed_failed_and_timed_out_and_cooldown_days_persisted(tmp_path: Path):
    """Mixed failed + timed_out with 0 succeeded must report 'failed' (never 'completed') and persist cooldown_days."""
    config_path, state_root = _write_dashboard_config(tmp_path)
    b1 = _synthetic_execution_bundle(tmp_path, "ENT_FAIL", "bundle-fail")
    b2 = _synthetic_execution_bundle(tmp_path, "ENT_SLOW", "bundle-slow")

    clock = [100.0]

    def fake_mono() -> float:
        return clock[0]

    def fake_sleep(seconds: float) -> None:
        clock[0] += seconds

    class FakeOwner:
        def __init__(self, _cfg): pass
        def universe_list(self, _u):
            return {
                "members": [
                    {"entity_id": "ENT_FAIL", "membership_status": "active"},
                    {"entity_id": "ENT_SLOW", "membership_status": "active"},
                ]
            }
        def coverage(self): return {"by_entity": {}}

    class FakePrepare:
        def __init__(self, _cfg): pass
        def bank_preview(self, req):
            eid = req["entity_id"]
            return {"preview_id": f"prepare_{eid}", "preview_token": eid, "can_apply": True, "gaps": []}
        def apply(self, req):
            if req["preview_token"] == "ENT_FAIL":
                return {"status": "prepared", "execution_bundles": [{"bundle_id": "bundle-fail", "execution_bundle": b1}]}
            return {"status": "prepared", "execution_bundles": [{"bundle_id": "bundle-slow", "execution_bundle": b2}]}

    class FakeExecution:
        def __init__(self, cfg):
            self.bundles = dict(cfg.get("execution_bundles") or {})
        def replace_registered_bundles(self, bundles):
            self.bundles = dict(bundles)
        def preview(self, p, **_k):
            return {"bundle_id": p["bundle_id"], "can_start": True, "readonly_recovery": False}
        def start(self, p):
            if p["bundle_id"] == "bundle-fail":
                return {"status": "started", "run": {"run_id": "run-fail", "bundle_id": "bundle-fail", "process_state": "process_exited", "exit_code": 2}}
            return {"status": "started", "run": {"run_id": "run-slow", "bundle_id": "bundle-slow", "process_state": "running"}}
        def control(self, _run_id, _action):
            return {"state": "draining"}
        def tasks(self, *, run_ids=None, **_k):
            if run_ids == ["run-slow"]:
                return {"tasks": [{"run_id": "run-slow", "bundle_id": "bundle-slow", "process_state": "running"}]}
            return {"tasks": []}

    class FakeBatch:
        def __init__(self, _e, _d): pass
        def list(self, **_k): return {"batches": [], "total": 0}

    res = bw.run_iqs_background_tick(
        config_path,
        max_companies=2,
        max_concurrent_companies=2,
        cooldown_days=0,
        tick_seconds=6.0,
        min_company_remaining_seconds=1.0,
        poll_interval_seconds=3.0,
        drain_grace_seconds=1.0,
        iqs_root=tmp_path,
        owner_factory=FakeOwner,
        execution_factory=FakeExecution,
        prepare_factory=FakePrepare,
        batch_factory=FakeBatch,
        deliver_fn=lambda _bid, **_k: {"status": "pending"},
        spend_reader=lambda *_a, **_k: 0,
        monotonic_fn=fake_mono,
        sleep_fn=fake_sleep,
    )
    assert res["status"] == "failed"
    assert res["cooldown_days"] == 0
    statuses = {c["entity_id"]: c["status"] for c in res["companies"]}
    assert statuses == {"ENT_FAIL": "failed", "ENT_SLOW": "timed_out"}

    status_doc = json.loads((state_root / "iqs-background-status.json").read_text(encoding="utf-8"))
    assert status_doc["cooldown_days"] == 0
    assert status_doc["status"] == "failed"

    # Mixed completed + failed -> "partial" (and in CLEAN_EXIT_STATUSES)
    partial_dir = tmp_path / "partial"
    partial_dir.mkdir()
    partial_cfg, _ = _write_dashboard_config(partial_dir)

    class PartialExecution(FakeExecution):
        def start(self, p):
            if p["bundle_id"] == "bundle-fail":
                return {"status": "started", "run": {"run_id": "run-fail", "bundle_id": "bundle-fail", "process_state": "process_exited", "exit_code": 2}}
            return {"status": "started", "run": {"run_id": "run-ok", "bundle_id": "bundle-slow", "process_state": "process_exited", "exit_code": 0}}

    res_partial = bw.run_iqs_background_tick(
        partial_cfg,
        max_companies=2,
        max_concurrent_companies=2,
        cooldown_days=2,
        tick_seconds=60.0,
        min_company_remaining_seconds=1.0,
        poll_interval_seconds=1.0,
        iqs_root=partial_dir,
        owner_factory=FakeOwner,
        execution_factory=PartialExecution,
        prepare_factory=FakePrepare,
        batch_factory=FakeBatch,
        deliver_fn=lambda bid, **_k: {"status": "delivered"} if bid == "bundle-slow" else {"status": "pending"},
        spend_reader=lambda *_a, **_k: 0,
        monotonic_fn=fake_mono,
        sleep_fn=fake_sleep,
    )
    assert res_partial["status"] == "partial"
    assert res_partial["status"] in bw.CLEAN_EXIT_STATUSES
    assert res_partial["cooldown_days"] == 2
    partial_statuses = {c["entity_id"]: c["status"] for c in res_partial["companies"]}
    assert partial_statuses == {"ENT_FAIL": "failed", "ENT_SLOW": "completed"}


def test_observation_backed_incomplete_nearest_completion_priority_and_failed_demotion(tmp_path: Path):
    """Observation-backed planner finishes incomplete companies nearest 36/36 first while still demoting recent hard failures."""
    catalog = bw.load_active_question_bank_catalog(ROOT, module_package_id=_FACT_PKG_ID)
    assert catalog is not None
    basic_qids = list(catalog["basic_question_ids"])
    assert len(basic_qids) == 36

    now = datetime(2026, 12, 19, 12, 0, 0, tzinfo=timezone.utc)
    recent_ts = "2026-12-19T06:00:00Z"
    expired_ts = "2026-09-01T00:00:00Z"

    rows: list[tuple[str, str, str, str, dict[str, Any]]] = []
    # Complete (36/36)
    rows.extend(
        _obs_rows_for_questions(
            "ENT_COMPLETE",
            catalog["basic_hashes"],
            observed_at=recent_ts,
            pkg_id=catalog["module_package_id"],
            release_id=catalog["module_release_id"],
        )
    )
    # 34/36 (2 remaining) - alphabetical tie-break ENT_34_A before ENT_34_Z
    for eid in ("ENT_34_Z", "ENT_34_A"):
        rows.extend(
            _obs_rows_for_questions(
                eid,
                catalog["basic_hashes"],
                observed_at=recent_ts,
                pkg_id=catalog["module_package_id"],
                release_id=catalog["module_release_id"],
                skip_qids=set(basic_qids[-2:]),
            )
        )
    # 20/36 (16 remaining)
    rows.extend(
        _obs_rows_for_questions(
            "ENT_20",
            catalog["basic_hashes"],
            observed_at=recent_ts,
            pkg_id=catalog["module_package_id"],
            release_id=catalog["module_release_id"],
            skip_qids=set(basic_qids[20:]),
        )
    )
    # 5/36 (31 remaining)
    rows.extend(
        _obs_rows_for_questions(
            "ENT_05",
            catalog["basic_hashes"],
            observed_at=recent_ts,
            pkg_id=catalog["module_package_id"],
            release_id=catalog["module_release_id"],
            skip_qids=set(basic_qids[5:]),
        )
    )
    # Stale 36/36 (>90d expired)
    rows.extend(
        _obs_rows_for_questions(
            "ENT_STALE",
            catalog["basic_hashes"],
            observed_at=expired_ts,
            pkg_id=catalog["module_package_id"],
            release_id=catalog["module_release_id"],
        )
    )

    obs_db = _create_observations_db(tmp_path / "scan_observations.sqlite", rows)
    loaded = bw.read_latest_entity_observations(obs_db)
    assert loaded is not None

    class FakeOwner:
        def __init__(self, _cfg=None): pass
        def universe_list(self, _u):
            return {
                "members": [
                    {"entity_id": eid, "membership_status": "active"}
                    for eid in (
                        "ENT_00_B",
                        "ENT_00_A",
                        "ENT_05",
                        "ENT_20",
                        "ENT_34_Z",
                        "ENT_34_A",
                        "ENT_COMPLETE",
                        "ENT_STALE",
                    )
                ]
            }
        def coverage(self): return {}

    sel = bw.select_background_candidates(
        FakeOwner(),
        universe_id="UNI_TEST",
        stage="basic",
        ttl_hours=2160,
        now_utc=now,
        observations_by_entity=loaded,
        question_catalog=catalog,
    )
    assert sel["scanned_complete"] == 1
    assert sel["incomplete_count"] == 4
    assert sel["unscanned_count"] == 2
    assert sel["stale_or_upgraded_count"] == 1
    assert sel["eligible_entity_ids"] == [
        "ENT_34_A",
        "ENT_34_Z",
        "ENT_20",
        "ENT_05",
        "ENT_00_A",
        "ENT_00_B",
        "ENT_STALE",
    ]
    plans_by_eid = {p["entity_id"]: p for p in sel["eligible_plans"]}
    assert set(plans_by_eid["ENT_34_A"]["question_ids"]) == set(basic_qids[-2:])
    assert plans_by_eid["ENT_00_A"]["question_ids"] is None

    # Now verify under run_iqs_background_tick(cooldown_days=0, dry_run=True):
    # - ENT_34_A recently hard-failed -> demoted to tail
    # - ENT_34_Z only timed_out (NOT a hard failure!) -> stays FIRST so it finishes 36/36!
    config_path, state_root = _write_dashboard_config(
        tmp_path,
        prepare_extra={"module_package_id": _FACT_PKG_ID},
    )
    state_root.mkdir(parents=True, exist_ok=True)
    (state_root / "iqs-background-runs.jsonl").write_text(
        json.dumps({
            "started_at": "2026-12-19T11:00:00Z",
            "finished_at": "2026-12-19T11:10:00Z",
            "active_stage": "basic",
            "companies": [
                {"entity_id": "ENT_34_A", "stage": "basic", "status": "failed", "finished_at": "2026-12-19T11:10:00Z"},
                {"entity_id": "ENT_34_Z", "stage": "basic", "status": "timed_out", "finished_at": "2026-12-19T11:10:00Z"},
            ],
        }) + "\n",
        encoding="utf-8",
    )

    class FakeExecution:
        def __init__(self, _cfg): pass
        def tasks(self, **_k): return {"tasks": []}

    class FakeBatch:
        def __init__(self, _e, _d): pass
        def list(self, **_k): return {"batches": [], "total": 0}

    dry = bw.run_iqs_background_tick(
        config_path,
        max_companies=7,
        cooldown_days=0,
        dry_run=True,
        stage="basic",
        iqs_root=ROOT,
        observations_db_path=obs_db,
        owner_factory=FakeOwner,
        execution_factory=FakeExecution,
        batch_factory=FakeBatch,
        spend_reader=lambda *_a, **_k: 0,
        now_fn=lambda: now,
    )
    assert dry["entity_ids"] == [
        "ENT_34_Z",
        "ENT_20",
        "ENT_05",
        "ENT_00_A",
        "ENT_00_B",
        "ENT_STALE",
        "ENT_34_A",
    ]


def test_tick_receipts_log_settled_spend_matching_monitor_and_keep_conservative_cap(tmp_path: Path):
    """Tick receipts & status record settled actual_cost_micros matching monitor while cap checks stay conservative."""
    from iqs_scan.workbench import dashboard_iqs_insights as ins

    config_path, state_root = _write_dashboard_config(tmp_path)
    state_root.mkdir(parents=True, exist_ok=True)
    work_db = state_root / "work.sqlite"
    now_dt = datetime.now(timezone.utc)
    midnight = now_dt.replace(hour=0, minute=0, second=0, microsecond=0).timestamp()

    conn = sqlite3.connect(work_db)
    try:
        conn.execute(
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
        conn.executemany(
            "INSERT INTO quick_scan_budget_attempt VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
            [
                # Settled PAYG + search = $0.489310
                ("a_search", "deepseek-search-primary", "deepseek_search", "external_retrieval_v1", "USD", 700, 9_310, 0, "settled", 200, midnight + 10, midnight + 10, midnight + 12),
                ("a_mimo_done", "mimo-pro-tertiary", "mimo", "mimo-v2.6-pro", "USD", 50_000, 480_000, 0, "settled", 200, midnight + 20, midnight + 20, midnight + 25),
                # In-flight $0-rate subscription models ($0.05 reserved each -> excluded from today_spent_usd & today_reserved_usd)
                ("a_glm_flight", "glm-54-secondary", "glm", "glm-5.4", "USD", 50_000, None, 1, "in_flight", None, midnight + 30, midnight + 30, None),
                ("a_mm_flight", "minimax-m4-primary", "minimax", "MiniMax-M4", "USD", 50_000, None, 1, "in_flight", None, midnight + 35, midnight + 35, None),
                # In-flight PAYG model ($0.05 reserved -> recorded in today_reserved_usd, NOT today_spent_usd)
                ("a_mimo_flight", "mimo-pro-tertiary", "mimo", "mimo-v2.6-pro", "USD", 50_000, None, 1, "in_flight", None, midnight + 40, midnight + 40, None),
            ],
        )
        conn.commit()
    finally:
        conn.close()

    class FakeOwner:
        def __init__(self, _cfg): pass
        def universe_list(self, _u): return {"members": []}
        def coverage(self): return {"by_entity": {}}

    class FakeExecution:
        def __init__(self, _cfg): pass
        def tasks(self, **_k): return {"tasks": []}

    class FakeBatch:
        def __init__(self, _e, _d): pass
        def list(self, **_k): return {"batches": [], "total": 0}

    tick = bw.run_iqs_background_tick(
        config_path,
        daily_usd_cap=2.00,
        iqs_root=ROOT,
        work_db_path=work_db,
        owner_factory=FakeOwner,
        execution_factory=FakeExecution,
        batch_factory=FakeBatch,
        now_fn=lambda: now_dt,
    )
    assert tick["today_spent_micros"] == 489_310
    assert tick["today_spent_usd"] == 0.48931
    assert tick["today_reserved_micros"] == 50_000
    assert tick["today_reserved_usd"] == 0.05

    status_rep = bw.read_iqs_background_status(
        config_path,
        daily_usd_cap=2.00,
        iqs_root=ROOT,
        work_db_path=work_db,
        owner_factory=FakeOwner,
        execution_factory=FakeExecution,
        batch_factory=FakeBatch,
        now_fn=lambda: now_dt,
    )
    cfg_doc = json.loads(config_path.read_text(encoding="utf-8"))
    monitor = ins.read_background_monitor(config_path, cfg_doc, iqs_root=ROOT, daily_usd_cap=2.00)

    assert status_rep["today_spent_usd"] == 0.48931
    assert status_rep["today_reserved_usd"] == 0.05
    assert monitor["today_spent_usd"] == 0.48931
    assert monitor["today_reserved_usd"] == 0.05
    assert monitor["recent_ticks"][0]["today_spent_usd"] == monitor["today_spent_usd"]
    assert monitor["recent_ticks"][0]["today_reserved_usd"] == monitor["today_reserved_usd"]

    # Daily budget cap enforcement uses committed_payg_micros = settled + reserved_payg:
    # - $0-subscription models (MiniMax-M4, GLM-5.4) reserve $0.10 total, which is diagnostic ONLY
    #   and MUST NOT trigger phantom daily_budget_cap_reached at cap=$0.60 ($0.48931 + $0.05 = $0.53931 < $0.60)!
    # - True PAYG committed spend ($0.48931 + $0.05 = $0.53931) DOES trigger daily_budget_cap_reached at cap=$0.53!
    class OneCompanyOwner(FakeOwner):
        def universe_list(self, _u):
            return {"members": [{"entity_id": "ENT_CAP", "membership_status": "active"}]}

    # At $0.60 cap: $0-sub reservations must NOT cause daily_budget_cap_reached
    dry_not_capped = bw.run_iqs_background_tick(
        config_path,
        daily_usd_cap=0.60,
        dry_run=True,
        iqs_root=ROOT,
        work_db_path=work_db,
        owner_factory=OneCompanyOwner,
        execution_factory=FakeExecution,
        batch_factory=FakeBatch,
        now_fn=lambda: now_dt,
    )
    assert dry_not_capped["stop_reason"] == "dry_run"
    assert dry_not_capped["entity_ids"] == ["ENT_CAP"]

    # At $0.53 cap: settled ($0.48931) + PAYG reserved ($0.05) = $0.53931 >= $0.53 -> stops cleanly!
    capped = bw.run_iqs_background_tick(
        config_path,
        daily_usd_cap=0.53,
        iqs_root=ROOT,
        work_db_path=work_db,
        owner_factory=OneCompanyOwner,
        execution_factory=FakeExecution,
        batch_factory=FakeBatch,
        prepare_factory=lambda _c: (_ for _ in ()).throw(AssertionError("must stop on committed PAYG cap")),
        now_fn=lambda: now_dt,
    )
    assert capped["status"] == "daily_budget_cap_reached"
    assert capped["stop_reason"] == "daily_budget_cap_reached"
    assert capped["today_spent_usd"] == 0.48931
    assert capped["today_reserved_usd"] == 0.05


def test_dimension_tiered_ttl_and_financial_fact_exclusion_and_market_expectations(tmp_path: Path):
    pkg_330_facts = "pkg_c02ef60ffde19af1252a8259cae6bafd275190f33f483f18828e9bef656ba933"
    catalog = bw.load_active_question_bank_catalog(ROOT, module_package_id=pkg_330_facts)
    assert catalog is not None
    assert len(catalog["basic_question_ids"]) == 36
    assert catalog["question_ttl_keys"]["IQS_22"] == ("valuation", "common")
    assert catalog["question_ttl_keys"]["EXP_01"] == ("valuation", "market_expectations")
    assert catalog["question_ttl_keys"]["EXP_02"] == ("growth", "market_expectations")
    assert catalog["question_ttl_keys"]["IQS_05"] == ("moat", "common")

    # Verify per-dimension TTL resolution: valuation & market_expectations=14d, growth/cyclical=90d, moat=180d
    assert bw.resolve_question_ttl_hours(
        "IQS_22",
        default_ttl_hours=2160,
        dimension_ttl_hours=bw.DEFAULT_DIMENSION_TTL_HOURS,
        question_ttl_keys=catalog["question_ttl_keys"],
    ) == 336
    assert bw.resolve_question_ttl_hours(
        "EXP_02",
        default_ttl_hours=2160,
        dimension_ttl_hours=bw.DEFAULT_DIMENSION_TTL_HOURS,
        question_ttl_keys=catalog["question_ttl_keys"],
    ) == 336
    assert bw.resolve_question_ttl_hours(
        "IQS_19",
        default_ttl_hours=2160,
        dimension_ttl_hours=bw.DEFAULT_DIMENSION_TTL_HOURS,
        question_ttl_keys=catalog["question_ttl_keys"],
    ) == 2160
    assert bw.resolve_question_ttl_hours(
        "CYCLICAL_01",
        default_ttl_hours=2160,
        dimension_ttl_hours=bw.DEFAULT_DIMENSION_TTL_HOURS,
        question_ttl_keys=catalog["question_ttl_keys"],
    ) == 2160
    assert bw.resolve_question_ttl_hours(
        "IQS_05",
        default_ttl_hours=2160,
        dimension_ttl_hours=bw.DEFAULT_DIMENSION_TTL_HOURS,
        question_ttl_keys=catalog["question_ttl_keys"],
    ) == 4320

    # Verify 30-day-old basic observations: ONLY valuation (IQS_22..24, 14d TTL) expire; moat/growth/dupont stay fresh!
    now = datetime(2026, 12, 20, 12, 0, 0, tzinfo=timezone.utc)
    thirty_days_ago = "2026-11-20T12:00:00Z"
    rows = _obs_rows_for_questions(
        "ENT_TIER",
        catalog["basic_hashes"],
        observed_at=thirty_days_ago,
        pkg_id=catalog["module_package_id"],
        release_id=catalog["module_release_id"],
    )
    obs_db = _create_observations_db(tmp_path / "tier.sqlite", rows)
    loaded = bw.read_latest_entity_observations(obs_db)

    class SingleOwner:
        def universe_list(self, _u):
            return {"members": [{"entity_id": "ENT_TIER", "membership_status": "active"}]}
        def coverage(self):
            return {}

    sel = bw.select_background_candidates(
        SingleOwner(),
        universe_id="UNI_TIER",
        stage="basic",
        ttl_hours=2160,
        dimension_ttl_hours=bw.DEFAULT_DIMENSION_TTL_HOURS,
        now_utc=now,
        observations_by_entity=loaded,
        question_catalog=catalog,
    )
    assert sel["stale_or_upgraded_count"] == 1
    assert set(sel["eligible_plans"][0]["question_ids"]) == {"IQS_22", "IQS_23", "IQS_24"}

    # Verify routed operating company automatically includes market_expectations (EXP_01..04) + keeps FACT_04..09
    op_profile = _sample_routing_profile("ENT_OP", industry="materials")
    op_spec = bw._resolve_entity_profile_spec("ENT_OP", "prof_op", op_profile, catalog)
    assert op_spec is not None
    assert {"EXP_01", "EXP_02", "EXP_03", "EXP_04"}.issubset(set(op_spec["specialized_question_ids"]))
    assert {"FACT_04", "FACT_06", "FACT_08"}.issubset(set(op_spec["fact_ids"]))

    # Verify routed bank excludes physical supply-chain facts FACT_04..09 while keeping FACT_BANK and EXP_01..04
    bank_profile = {
        "entity_id": "ENT_BANK",
        "verified_facts": [
            {"module_id": "bank", "confidence": "high", "evidence_type": "bank_economics", "rationale": "bank", "sources": []},
            {"module_id": "mature", "confidence": "high", "evidence_type": "lifecycle_mature", "rationale": "mature", "sources": []},
        ],
    }
    bank_spec = bw._resolve_entity_profile_spec("ENT_BANK", "prof_bank", bank_profile, catalog)
    assert bank_spec is not None
    assert {"EXP_01", "EXP_02", "EXP_03", "EXP_04"}.issubset(set(bank_spec["specialized_question_ids"]))
    assert "FACT_BANK" in bank_spec["fact_ids"]
    assert not ({"FACT_04", "FACT_05", "FACT_06", "FACT_07", "FACT_08", "FACT_09"} & set(bank_spec["fact_ids"]))

    # Verify 3.4.0 facts-enabled package routes moat_archetypes (ARCH_01..04) into specialized with 180d TTL
    pkg_340_facts = "pkg_8d5c273d43056eb8eb91c66d5450ea5b9206145f81c6c7e8f1d42aa9e874ea0b"
    cat_340 = bw.load_active_question_bank_catalog(ROOT, module_package_id=pkg_340_facts)
    assert cat_340 is not None
    assert len(cat_340["basic_question_ids"]) == 36
    for arch_qid in ("ARCH_01", "ARCH_02", "ARCH_03", "ARCH_04"):
        assert cat_340["question_ttl_keys"][arch_qid] == ("moat", "moat_archetypes")
        assert bw.resolve_question_ttl_hours(
            arch_qid,
            default_ttl_hours=2160,
            dimension_ttl_hours=bw.DEFAULT_DIMENSION_TTL_HOURS,
            question_ttl_keys=cat_340["question_ttl_keys"],
        ) == 4320
    op_spec_340 = bw._resolve_entity_profile_spec("ENT_OP", "prof_op", op_profile, cat_340)
    assert op_spec_340 is not None
    assert {"ARCH_01", "ARCH_02", "ARCH_03", "ARCH_04"}.issubset(set(op_spec_340["specialized_question_ids"]))

    # Verify owner workspace config can disable per-dimension TTL via use_dimension_ttl=false
    ws_cfg = tmp_path / "ws_optout"
    (ws_cfg / "config").mkdir(parents=True)
    (ws_cfg / "config" / "quick_scan_refresh.json").write_text(
        json.dumps({"ttl_hours": 720, "use_dimension_ttl": False}), encoding="utf-8"
    )
    pol = bw.read_owner_refresh_policy({"workspace_root": str(ws_cfg)})
    assert pol == {"ttl_hours": 720, "dimension_ttl_hours": None}


def test_radar_hit_triggers_conditional_archetype_deep_dive_lenses_only(tmp_path: Path):
    from iqs_scan.questions import question_sets as qs
    from iqs_scan.questions import routing as route_engine
    from iqs_scan.workbench.dashboard_prepare import (
        DashboardPrepareError,
        PrepareGateway,
    )

    pkg_350_facts = "pkg_553998864d33a333db3210c14f054f930a499371f930aa78d0d1c2a4e97ddaf6"
    cat = bw.load_active_question_bank_catalog(ROOT, module_package_id=pkg_350_facts)
    assert cat is not None

    # All 12 deep-dive lens questions resolve to 180d (4320h) TTL
    for qid in (
        "MIDDLEMAN_01", "MIDDLEMAN_02", "MIDDLEMAN_03",
        "CRITPART_01", "CRITPART_02", "CRITPART_03",
        "RAZOR_01", "RAZOR_02", "RAZOR_03",
        "NETWORK_01", "NETWORK_02", "NETWORK_03",
    ):
        assert bw.resolve_question_ttl_hours(
            qid,
            default_ttl_hours=2160,
            dimension_ttl_hours=bw.DEFAULT_DIMENSION_TTL_HOURS,
            question_ttl_keys=cat["question_ttl_keys"],
        ) == 4320

    profiles = {
        "prof_hit": _sample_routing_profile("ENT_HIT", industry="materials"),
        "prof_none": _sample_routing_profile("ENT_NONE", industry="materials"),
        "prof_done": _sample_routing_profile("ENT_DONE", industry="materials"),
    }
    spec_hit = bw._resolve_entity_profile_spec("ENT_HIT", "prof_hit", profiles["prof_hit"], cat)
    spec_none = bw._resolve_entity_profile_spec("ENT_NONE", "prof_none", profiles["prof_none"], cat)
    spec_done = bw._resolve_entity_profile_spec("ENT_DONE", "prof_done", profiles["prof_done"], cat)
    assert spec_hit is not None and spec_none is not None and spec_done is not None

    # Base specialized plan never includes deep-dive lenses before radar hit
    assert not (set(spec_hit["specialized_question_ids"]) & {"MIDDLEMAN_01", "CRITPART_01", "RAZOR_01", "NETWORK_01"})

    now = datetime(2026, 12, 23, 12, 0, 0, tzinfo=timezone.utc)
    fresh_ts = "2026-12-22T12:00:00Z"

    def _spec_rows(eid: str, spec_obj: dict, radar_overrides: dict[str, tuple[str, float | None]]) -> list[tuple]:
        out = []
        for idx, (qid, (def_sha, sem_sha)) in enumerate(spec_obj["specialized_hashes"].items(), 1):
            status, score = radar_overrides.get(qid, ("scored", 7.0))
            payload = json.dumps({
                "question_definition_sha256": def_sha,
                "question_semantic_sha256": sem_sha,
                "module_package_id": cat["module_package_id"],
                "module_release_id": cat["module_release_id"],
            })
            out.append((
                f"obs_{eid}_{idx}", eid, qid, fresh_ts, status, score, idx, payload,
            ))
        return out

    # Pre-compute canonical CRITPART_01..03 hashes via compose_from_route to prove exact fingerprint match
    route_input = {
        "entity_id": "ENT_DONE",
        "identity_ref": "fixture:ENT_DONE",
        "company": "Done Co",
        "ticker": "600003",
        "exchange": "SSE",
        "as_of": "2026-12-23",
        "security_id": "SEC_DONE",
        "requested_mode": "full",
        "verified_facts": profiles["prof_done"]["verified_facts"],
    }
    decision = route_engine.resolve_route_decision(
        route_input,
        package_id=pkg_350_facts,
        user_policy={"enabled_lenses": ["critical_part_deep"]},
        now_utc="2026-12-23T12:00:00Z",
        root=ROOT,
    )
    out_dir = tmp_path / "compose_done"
    qs.compose_from_route(
        decision,
        out_dir,
        now_utc="2026-12-23T12:00:00Z",
        expected_route_decision_id=decision["decision_id"],
        answer_format="standard-1",
        root=ROOT,
    )
    manifest_done = json.loads((out_dir / "manifest.json").read_text(encoding="utf-8"))
    manifest_crit = {
        q["id"]: (q["definition_sha256"], q["semantic_sha256"])
        for q in manifest_done["questions"]
        if q["module_id"] == "critical_part_deep"
    }
    assert set(manifest_crit) == {"CRITPART_01", "CRITPART_02", "CRITPART_03"}

    obs_db = tmp_path / "radar_obs.sqlite"
    con = sqlite3.connect(obs_db)
    con.execute(
        """
        CREATE TABLE quick_scan_observation (
            observation_id TEXT PRIMARY KEY,
            entity_id TEXT,
            question_id TEXT,
            observed_at TEXT,
            answer_status TEXT,
            reported_score REAL,
            import_sequence INTEGER,
            payload_json TEXT
        )
        """
    )
    all_rows = []
    # ENT_HIT: ARCH_01=9.0 & ARCH_03=6.0 trigger middleman_deep + razor_blade_deep; ARCH_02=N/A & ARCH_04=3.0 do NOT
    all_rows.extend(_spec_rows("ENT_HIT", spec_hit, {
        "ARCH_01": ("scored", 9.0),
        "ARCH_02": ("not_applicable", None),
        "ARCH_03": ("scored", 6.0),
        "ARCH_04": ("scored", 3.0),
    }))
    # ENT_NONE: all radar questions N/A or <=4 -> 0 extra questions queued
    all_rows.extend(_spec_rows("ENT_NONE", spec_none, {
        "ARCH_01": ("not_applicable", None),
        "ARCH_02": ("not_applicable", None),
        "ARCH_03": ("scored", 4.0),
        "ARCH_04": ("not_applicable", None),
    }))
    # ENT_DONE: ARCH_02=8.0 + CRITPART_01..03 already completed with exact compose_from_route hashes -> complete!
    all_rows.extend(_spec_rows("ENT_DONE", spec_done, {
        "ARCH_01": ("not_applicable", None),
        "ARCH_02": ("scored", 8.0),
        "ARCH_03": ("not_applicable", None),
        "ARCH_04": ("not_applicable", None),
    }))
    for idx, (qid, (def_sha, sem_sha)) in enumerate(sorted(manifest_crit.items()), 100):
        all_rows.append((
            f"obs_ENT_DONE_{idx}", "ENT_DONE", qid, fresh_ts, "scored", 8.0, idx,
            json.dumps({
                "question_definition_sha256": def_sha,
                "question_semantic_sha256": sem_sha,
                "module_package_id": cat["module_package_id"],
                "module_release_id": cat["module_release_id"],
            }),
        ))
    con.executemany(
        "INSERT INTO quick_scan_observation VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        all_rows,
    )
    con.commit()
    con.close()

    loaded = bw.read_latest_entity_observations(obs_db)
    assert loaded is not None
    assert loaded["ENT_HIT"]["ARCH_01"]["reported_score"] == 9.0

    class MultiOwner:
        def universe_list(self, _u):
            return {
                "members": [
                    {"entity_id": "ENT_HIT", "membership_status": "active"},
                    {"entity_id": "ENT_NONE", "membership_status": "active"},
                    {"entity_id": "ENT_DONE", "membership_status": "active"},
                ]
            }

        def coverage(self):
            return {}

    sel = bw.select_background_candidates(
        MultiOwner(),
        universe_id="UNI_RADAR",
        stage="specialized",
        ttl_hours=2160,
        dimension_ttl_hours=bw.DEFAULT_DIMENSION_TTL_HOURS,
        now_utc=now,
        observations_by_entity=loaded,
        question_catalog=cat,
        routing_profiles=profiles,
    )
    assert sel["scanned_complete"] == 2  # ENT_NONE (no triggers) + ENT_DONE (deep-dive fresh with byte-exact hashes)
    assert len(sel["eligible_plans"]) == 1
    hit_plan = sel["eligible_plans"][0]
    assert hit_plan["entity_id"] == "ENT_HIT"
    assert hit_plan["enabled_lenses"] == ["middleman_deep", "razor_blade_deep"]
    assert hit_plan["question_ids"] == [
        "MIDDLEMAN_01", "MIDDLEMAN_02", "MIDDLEMAN_03",
        "RAZOR_01", "RAZOR_02", "RAZOR_03",
    ]

    # Verify _prepare_company forwards enabled_lenses cleanly
    seen_requests: list[dict] = []

    class _FakePreparer:
        def bank_preview(self, req):
            seen_requests.append(dict(req))
            return {"can_apply": True, "preview_id": "prepare_" + "a" * 32, "preview_token": "tok"}

        def apply(self, payload):
            return {"status": "prepared", **payload}

    bw._prepare_company(
        _FakePreparer(),
        entity_id="ENT_HIT",
        as_of="2026-12-23",
        mode="full",
        profile_id="prof_hit",
        question_ids=hit_plan["question_ids"],
        enabled_lenses=hit_plan["enabled_lenses"],
    )
    assert seen_requests[0]["enabled_lenses"] == ["middleman_deep", "razor_blade_deep"]
    assert seen_requests[0]["question_ids"] == hit_plan["question_ids"]

    # Verify PrepareGateway rejects invalid enabled_lenses payloads cleanly
    preparer = PrepareGateway({"iqs_root": str(ROOT), "state_root": str(tmp_path), "prepare": {}})
    for bad_lenses in ("middleman_deep", [""], ["middleman_deep", "middleman_deep"]):
        with pytest.raises(DashboardPrepareError) as exc_info:
            preparer.bank_preview({
                "entity_id": "ENT_HIT",
                "as_of": "2026-12-23",
                "mode": "full",
                "enabled_lenses": bad_lenses,
            })
        assert exc_info.value.code == "enabled_lenses_invalid"


def test_declarative_lens_triggers_v360_archetypes_redflags_subtypes_overlays(tmp_path: Path):
    from iqs_scan.questions import question_sets as qs
    from iqs_scan.questions import routing as route_engine

    pkg_360_facts = "pkg_435f7789dc3e72167b77fcb71443e9143b19f1af15d3d58dd4cb7f769b9d4ed9"
    cat = bw.load_active_question_bank_catalog(ROOT, module_package_id=pkg_360_facts)
    assert cat is not None
    assert "lens_triggers" in cat and "construct_to_qids" in cat

    # TTL tiers: ARCH_05..07 & subtype lenses = 180d (4320h), red-flag lenses = 90d (2160h), SHYIELD_01 (valuation) = 14d (336h)
    for qid in ("ARCH_05", "ARCH_06", "ARCH_07", "SCALESHR_01", "TOLLPRIC_01", "WORKFLOW_01", "SEMIEQ_01"):
        assert bw.resolve_question_ttl_hours(
            qid,
            default_ttl_hours=2160,
            dimension_ttl_hours=bw.DEFAULT_DIMENSION_TTL_HOURS,
            question_ttl_keys=cat["question_ttl_keys"],
        ) == 4320
    for qid in ("ACCTFLAG_01", "GOVFLAG_01", "SOLVENCY_01", "SOLVENCY_03"):
        assert bw.resolve_question_ttl_hours(
            qid,
            default_ttl_hours=2160,
            dimension_ttl_hours=bw.DEFAULT_DIMENSION_TTL_HOURS,
            question_ttl_keys=cat["question_ttl_keys"],
        ) == 2160
    assert bw.resolve_question_ttl_hours(
        "SHYIELD_01",
        default_ttl_hours=2160,
        dimension_ttl_hours=bw.DEFAULT_DIMENSION_TTL_HOURS,
        question_ttl_keys=cat["question_ttl_keys"],
    ) == 336

    # Aerospace & defense industry routes AEROSPACE_DEFENSE_01..04 + FACT_AEROSPACE_DEFENSE
    aero_profile = _sample_routing_profile("ENT_AERO", industry="aerospace_defense")
    aero_spec = bw._resolve_entity_profile_spec("ENT_AERO", "prof_aero", aero_profile, cat)
    assert aero_spec is not None
    assert {"AEROSPACE_DEFENSE_01", "AEROSPACE_DEFENSE_02", "AEROSPACE_DEFENSE_03", "AEROSPACE_DEFENSE_04"}.issubset(
        set(aero_spec["specialized_question_ids"])
    )
    assert {"ARCH_05", "ARCH_06", "ARCH_07"}.issubset(set(aero_spec["specialized_question_ids"]))
    assert "FACT_AEROSPACE_DEFENSE" in aero_spec["fact_ids"]

    # Layer 1 (subtype_lenses) + Layer 2 (overlay_lenses)
    def _mk_spec(eid: str, ctype: str, ind: str | None, subtype: str | None = None, overlays: list[str] | None = None):
        def _src(tag: str) -> list[dict]:
            return [{
                "title": f"Filing {tag}",
                "url": f"https://example.invalid/{tag}",
                "published_at": "2026-12-01",
                "entity_id": eid,
                "claim": tag,
            }]
        facts: list[dict] = [
            {"module_id": ctype, "confidence": "high", "evidence_type": f"{ctype}_economics", "rationale": ctype, "sources": _src(ctype)},
            {"module_id": "mature", "confidence": "high", "evidence_type": "lifecycle_mature", "rationale": "mature", "sources": _src("mature")},
        ]
        if ind:
            facts.append({
                "module_id": ind,
                "confidence": "high",
                "evidence_type": "business_activity",
                "materiality": {"revenue_share": 0.8},
                "rationale": ind,
                "sources": _src(ind),
            })
        for ov in overlays or ():
            facts.append({
                "module_id": ov,
                "confidence": "high",
                "evidence_type": f"exposure_{ov}",
                "rationale": ov,
                "sources": _src(ov),
            })
        profile_entry: dict = {"entity_id": eid, "verified_facts": facts}
        if subtype:
            profile_entry["business_subtype"] = subtype
        return bw._resolve_entity_profile_spec(eid, f"prof_{eid}", profile_entry, cat), facts

    semi_eq_spec, semi_eq_facts = _mk_spec("ENT_SEMIEQ", "operating", "semiconductors", subtype="equipment", overlays=["cross_border"])
    semi_fab_spec, _ = _mk_spec("ENT_SEMIFAB", "operating", "semiconductors", subtype="foundry")
    baijiu_spec, _ = _mk_spec("ENT_BAIJIU", "operating", "consumer", subtype="baijiu_luxury")
    plain_cons_spec, _ = _mk_spec("ENT_PLAIN_C", "operating", "consumer")
    pharma_spec, _ = _mk_spec("ENT_PHARMA", "operating", "healthcare", subtype="drug_developer")
    cxo_spec, _ = _mk_spec("ENT_CXO", "operating", "healthcare", subtype="research_services")
    exch_spec, _ = _mk_spec("ENT_EXCH", "capital_markets", None, subtype="exchange_clearing")
    bank_spec, _ = _mk_spec("ENT_BANK_RF", "bank", None)

    assert bw.resolve_triggered_lenses(semi_eq_spec, None, cat) == ["global_expansion_deep", "semi_equip_mat_deep"]
    assert bw.resolve_triggered_lenses(semi_fab_spec, None, cat) == ["semi_foundry_osat_deep"]
    assert bw.resolve_triggered_lenses(baijiu_spec, None, cat) == ["premium_baijiu_luxury_deep"]
    assert bw.resolve_triggered_lenses(plain_cons_spec, None, cat) == []
    assert bw.resolve_triggered_lenses(pharma_spec, None, cat) == ["pharma_biotech_deep"]
    assert bw.resolve_triggered_lenses(cxo_spec, None, cat) == ["healthcare_services_cxo_deep"]
    assert bw.resolve_triggered_lenses(exch_spec, None, cat) == ["exchange_data_infra_deep"]

    # Layer 3 (observation_triggers): ARCH_05..07 + construct_id red-flags + deep value
    def _obs(scores: dict[str, float]) -> dict[str, dict]:
        return {qid: {"answer_status": "scored", "reported_score": val} for qid, val in scores.items()}

    assert bw.resolve_triggered_lenses(
        plain_cons_spec,
        _obs({"ARCH_05": 8.0, "ARCH_06": 5.0, "ARCH_07": 4.0}),
        cat,
    ) == ["scale_shared_deep", "toll_pricing_deep"]

    assert bw.resolve_triggered_lenses(
        plain_cons_spec,
        _obs({"IQS_12": 3.0, "IQS_13": 4.0, "IQS_16": 2.0, "IQS_22": 7.0}),
        cat,
    ) == [
        "accounting_redflags_deep",
        "governance_redflags_deep",
        "shareholder_yield_asset_deep",
        "solvency_stress_deep",
    ]
    # IQS_22 == 6.0 does NOT trigger shareholder_yield_asset_deep (threshold is >= 7.0)
    assert bw.resolve_triggered_lenses(plain_cons_spec, _obs({"IQS_22": 6.0}), cat) == []

    # Construct-ID matching works transparently through type-replacement question IDs (BANK_01/04/06)
    assert bw.resolve_triggered_lenses(
        bank_spec,
        _obs({"BANK_04": 3.0, "BANK_01": 4.0, "BANK_06": 7.0, "IQS_13": 8.0}),
        cat,
    ) == [
        "accounting_redflags_deep",
        "shareholder_yield_asset_deep",
        "solvency_stress_deep",
    ]

    # Capping safety: even if >8 lenses match simultaneously, cap cleanly at MAX_TRIGGERED_LENSES=8 keeping all 3 red flags
    many_obs = _obs({
        "ARCH_01": 7.0, "ARCH_02": 7.0, "ARCH_03": 7.0, "ARCH_04": 7.0,
        "ARCH_05": 8.0, "ARCH_06": 9.0, "ARCH_07": 9.0,
        "IQS_12": 2.0, "IQS_13": 2.0, "IQS_16": 2.0, "IQS_22": 9.0,
    })
    capped = bw.resolve_triggered_lenses(semi_eq_spec, many_obs, cat)
    assert len(capped) == bw.MAX_TRIGGERED_LENSES == 8
    assert {"accounting_redflags_deep", "governance_redflags_deep", "solvency_stress_deep"}.issubset(set(capped))

    # Exact byte-for-byte fingerprint parity with compose_from_route across multi-layer triggered lenses
    multi_obs = _obs({"ARCH_07": 8.0, "IQS_12": 3.0})
    expanded_qids, expanded_hashes, triggered_lenses = bw.expand_specialized_spec_with_triggered_lenses(
        semi_eq_spec, multi_obs, cat
    )
    assert triggered_lenses == [
        "accounting_redflags_deep",
        "global_expansion_deep",
        "semi_equip_mat_deep",
        "workflow_lockin_deep",
    ]
    route_input = {
        "entity_id": "ENT_SEMIEQ",
        "identity_ref": "fixture:ENT_SEMIEQ",
        "company": "SemiEquip Co",
        "ticker": "688001",
        "exchange": "SSE",
        "as_of": "2026-12-24",
        "security_id": "SEC_SEMIEQ",
        "requested_mode": "full",
        "verified_facts": semi_eq_facts,
    }
    decision = route_engine.resolve_route_decision(
        route_input,
        package_id=pkg_360_facts,
        user_policy={"enabled_lenses": triggered_lenses},
        now_utc="2026-12-24T12:00:00Z",
        root=ROOT,
    )
    out_dir = tmp_path / "compose_v360"
    qs.compose_from_route(
        decision,
        out_dir,
        now_utc="2026-12-24T12:00:00Z",
        expected_route_decision_id=decision["decision_id"],
        answer_format="standard-1",
        root=ROOT,
    )
    manifest = json.loads((out_dir / "manifest.json").read_text(encoding="utf-8"))
    manifest_lenses = {
        q["id"]: (q["definition_sha256"], q["semantic_sha256"])
        for q in manifest["questions"]
        if q["module_id"] in set(triggered_lenses)
    }
    assert len(manifest_lenses) == 12
    for qid, expected_pair in manifest_lenses.items():
        assert qid in expanded_qids
        assert expanded_hashes[qid] == expected_pair



