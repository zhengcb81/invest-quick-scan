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


def _create_work_db(path: Path, rows: list[tuple[Any, ...]]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(path)
    try:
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
            ("a_old_settled", "settled", 900_000, 500_000, midnight - 60, midnight - 10),
            # Exact UTC midnight settled -> uses actual_cost_micros
            ("a_settled", "settled", 800_000, 125_000, midnight, midnight),
            # Reserved/in_flight/uncertain/outcome_uncertain/response_unpriced -> uses reserved_cost_micros
            ("a_reserved", "reserved", 200_000, None, midnight + 10, None),  # COALESCE fallback to created_at
            ("a_inflight", "in_flight", 150_000, None, midnight - 100, midnight + 5),  # send_intent_at wins
            ("a_uncertain", "uncertain", 75_000, None, midnight + 20, midnight + 20),
            ("a_outcome_uncertain", "outcome_uncertain", 50_000, None, midnight + 30, midnight + 30),
            ("a_unpriced", "response_unpriced", 100_000, None, midnight + 40, midnight + 40),
            # Ignored statuses -> contribute 0
            ("a_failed", "failed", 999_000, None, midnight + 50, midnight + 50),
            ("a_released", "released", 888_000, None, midnight + 60, midnight + 60),
            ("a_fail_unpriced", "failure_unpriced", 777_000, None, midnight + 70, midnight + 70),
        ],
    )
    total = bw.read_work_db_daily_utc_spend_micros(db_path, now_epoch=now_dt.timestamp())
    assert total == 125_000 + 200_000 + 150_000 + 75_000 + 50_000 + 100_000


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
def test_candidate_selection_prioritizes_unscanned_then_incomplete_and_skips_cooldown(tmp_path: Path):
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
                {"entity_id": "ENT_UNSCANNED_COOL", "status": "failed"},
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
                    "ENT_INCOMPLETE_A": {"scored_questions": 10, "observation_count": 12},
                    "ENT_INCOMPLETE_B": {"scored_questions": 5, "observation_count": 5},
                    "ENT_RECOVERED": {"scored_questions": 2, "observation_count": 2},
                },
            }

    selected = bw.select_background_candidates(
        FakeOwner(), universe_id="UNI_TEST", cooled_down=cooled, target_questions=24
    )
    assert selected["universe_total"] == 8
    assert selected["scanned_complete"] == 1
    assert selected["incomplete_count"] == 3
    assert selected["unscanned_count"] == 4
    assert selected["cooled_down_count"] == 1
    assert selected["eligible_entity_ids"] == [
        # Completely unscanned first, deterministic by entity_id
        "ENT_OLD_FAIL",
        "ENT_UNSCANNED_A",
        "ENT_UNSCANNED_B",
        # Incomplete next, deterministic by entity_id
        "ENT_INCOMPLETE_A",
        "ENT_INCOMPLETE_B",
        "ENT_RECOVERED",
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
    assert selected["eligible_entity_ids"] == ["ENT_3", "ENT_2"]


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
    new_bundle_doc = _synthetic_execution_bundle(tmp_path, "ENT_TARGET_A", new_bundle_id)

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
                        "entity_id": "ENT_TARGET_A",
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
                    "entity_id": "ENT_TARGET_A",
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
    assert comp["entity_id"] == "ENT_TARGET_A"
    assert comp["bundle_id"] == new_bundle_id
    assert comp["status"] == "completed"
    assert comp["delivered"] is True

    # Verify bundle was registered into dashboard.local.json via DashboardService._register_prepared
    persisted_cfg = json.loads(config_path.read_text(encoding="utf-8"))
    assert new_bundle_id in persisted_cfg["execution_bundles"]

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
# 8. config/models.json unified 3-tier Flash order & transport forwarding
# ---------------------------------------------------------------------------
def test_models_json_unified_three_tier_flash_order_and_transport_forwarding(monkeypatch):
    entries = model_config.models()
    assert [m["id"] for m in entries[:3]] == ["minimax", "glm", "mimo"]

    minimax, glm, mimo = entries[:3]
    assert minimax["model"] == "MiniMax-M3.1-Flash"
    assert minimax["endpoint"] == "https://api.minimaxi.com/v1/chat/completions"
    assert minimax["key_env"] == "MINIMAX_API_KEY"
    assert minimax["reasoning_effort"] == "low"

    assert glm["model"] == "glm-5.3-flash"
    assert glm["endpoint"] == "https://api.z.ai/api/coding/paas/v4/chat/completions"
    assert glm["key_env"] == "ZAI_API_KEY"
    assert glm["reasoning_effort"] == "low"

    assert mimo["model"] == "mimo-v2.6-flash"
    assert mimo["endpoint"] == "https://api.xiaomimimo.com/v1/chat/completions"
    assert mimo["key_env"] == "MIMO_API_KEY"
    assert mimo["thinking"] == "disabled"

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

    res_minimax = model_invocation.ask_model(minimax, "prompt-1", transport=fake_transport)
    res_glm = model_invocation.ask_model(glm, "prompt-2", transport=fake_transport)
    res_mimo = model_invocation.ask_model(mimo, "prompt-3", transport=fake_transport)
    assert res_minimax["score"] == 7
    assert res_glm["score"] == 7
    assert res_mimo["score"] == 7

    assert captured[0][1] == "test-minimax-key"
    assert captured[0][2]["reasoning_effort"] == "low"
    assert "thinking" not in captured[0][2]

    assert captured[1][0] == "https://api.z.ai/api/coding/paas/v4/chat/completions"
    assert captured[1][1] == "test-zai-key"
    assert captured[1][2]["model"] == "glm-5.3-flash"
    assert captured[1][2]["reasoning_effort"] == "low"

    assert captured[2][1] == "test-mimo-key"
    assert captured[2][2]["thinking"] == {"type": "disabled"}
    assert "reasoning_effort" not in captured[2][2]
