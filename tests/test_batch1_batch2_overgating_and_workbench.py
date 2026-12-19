"""Comprehensive unit tests for Batch 1 (over-gating cleanup) and Batch 2
(canonical model routing, WAL workbench.sqlite, and worker/insights query optimization).
"""
from __future__ import annotations

import copy
import io
import json
import os
import sqlite3
import sys
import urllib.error
import urllib.request
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

import pytest

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

from iqs_scan.answers import standard_answers as sa  # noqa: E402
from iqs_scan.execution import thin_scan  # noqa: E402
from iqs_scan.providers import model_config  # noqa: E402
from iqs_scan.providers import provider_transport  # noqa: E402
from iqs_scan.workbench import background_worker as bw  # noqa: E402
from iqs_scan.workbench import dashboard_company_projection as proj  # noqa: E402
from iqs_scan.workbench import dashboard_execution as de  # noqa: E402
from iqs_scan.workbench import dashboard_iqs_insights as ins  # noqa: E402
from iqs_scan.workbench import dashboard_return_bridge as rb  # noqa: E402
from iqs_scan.workbench import iqs_queries  # noqa: E402
from iqs_scan.workbench.dashboard_service import DashboardService  # noqa: E402
from iqs_scan.workbench.iqs_temporal_vendor import assess as temporal_assess  # noqa: E402
from iqs_scan.workbench.workbench_store import WorkbenchStore, migrate_workbench_state  # noqa: E402


# ---------------------------------------------------------------------------
# Item 1: Decouple runtime_dir / provider / generation controls from bundles
# ---------------------------------------------------------------------------
def test_item1_recovery_fields_and_legacy_u25_live_runtime_never_mismatch(tmp_path: Path):
    for forbidden in ("runtime_dir", "provider", "pack_size", "thinking", "max_output_tokens"):
        assert forbidden not in de._RECOVERY_FIELDS

    # Set up active workspace runtime dir (u25-flash-v1/runtime) + model policy
    active_rt = tmp_path / "runs" / "u25-flash-v1" / "runtime"
    active_rt.mkdir(parents=True)
    policy_path = active_rt / "llm_apis.json"
    policy_path.write_text(
        json.dumps(
            {
                "default_provider": "minimax",
                "providers": {"minimax": {"model": "MiniMax-M4"}},
                "quick_scan_model_policy": {
                    "models": [
                        {"provider_config_ref": "minimax", "model": "MiniMax-M4"},
                    ]
                },
            }
        ),
        encoding="utf-8",
    )
    (active_rt / "quick_scan_rate_cards.json").write_text(
        json.dumps({"rate_cards": []}), encoding="utf-8"
    )
    stockqa_root = tmp_path / "StockQAbyLLM"
    stockqa_root.mkdir(parents=True)
    (stockqa_root / "main_with_llm.py").write_text("# runner\n", encoding="utf-8")

    qfile = tmp_path / "bundles" / "q.json"
    qfile.parent.mkdir(parents=True)
    qfile.write_text("[]", encoding="utf-8")
    state_root = tmp_path / "state"
    state_root.mkdir(parents=True)

    # Legacy bundle still carries old u25-live/runtime and provider="glm"
    legacy_bundle = {
        "entity_id": "ENT_LEGACY",
        "company": "Legacy Co",
        "questions": str(qfile),
        "runtime_dir": str(tmp_path / "runs" / "u25-live" / "runtime"),
        "provider": "glm",
        "pack_size": 99,
        "thinking": "disabled",
        "max_output_tokens": 100,
    }
    gw = de.ExecutionGateway(
        {
            "iqs_root": str(ROOT),
            "stockqa_root": str(stockqa_root),
            "runtime_dir": str(active_rt),
            "model_policy_path": str(policy_path),
            "state_root": str(state_root),
            "bundles": {"legacy-bundle": legacy_bundle},
        }
    )

    root_resolved, runtime_resolved, _adm, missing = gw._deployment(legacy_bundle)
    assert root_resolved == stockqa_root
    assert runtime_resolved == active_rt
    assert "runtime_dir" not in missing
    assert "provider" not in missing
    assert "model_policy_runtime_mismatch" not in missing
    controls = gw._active_runtime_controls(legacy_bundle)
    assert controls["provider"] == "minimax"
    assert Path(controls["runtime_dir"]) == active_rt

    # Active settings path resolves cleanly even when policy path lives outside runtime_dir
    alt_policy = tmp_path / "alt" / "custom_policy.json"
    alt_policy.parent.mkdir(parents=True)
    alt_policy.write_text(policy_path.read_text(encoding="utf-8"), encoding="utf-8")
    gw_alt = de.ExecutionGateway(
        {
            "iqs_root": str(ROOT),
            "stockqa_root": str(stockqa_root),
            "runtime_dir": str(active_rt),
            "model_policy_path": str(alt_policy),
            "state_root": str(state_root),
            "bundles": {"legacy-bundle": legacy_bundle},
        }
    )
    resolved_settings, resolved_stockqa = gw_alt._settings_path()
    assert resolved_settings == alt_policy.resolve()
    assert resolved_stockqa == stockqa_root.resolve()


# ---------------------------------------------------------------------------
# Item 2: Phantom $0-subscription budget cap & shared load_zero_cost_models
# ---------------------------------------------------------------------------
def test_item2_shared_zero_cost_models_inspects_nested_policy_rate_cards_and_routing(tmp_path: Path):
    rt = tmp_path / "runtime"
    rt.mkdir(parents=True)
    policy_path = rt / "llm_apis.json"
    policy_path.write_text(
        json.dumps(
            {
                "default_provider": "minimax",
                "providers": {
                    "minimax": {"model": "MiniMax-M4"},
                    "glm": {"model": "glm-5.4"},
                    "mimo": {"model": "mimo-v2.6-pro"},
                },
                "quick_scan_model_policy": {
                    "models": [
                        {"provider_config_ref": "minimax", "model": "MiniMax-M4", "zero_cost": True},
                        {"provider_config_ref": "glm", "model": "glm-5.4"},
                        {"provider_config_ref": "mimo", "model": "mimo-v2.6-pro"},
                    ]
                },
            }
        ),
        encoding="utf-8",
    )
    (rt / "quick_scan_rate_cards.json").write_text(
        json.dumps(
            {
                "rate_cards": [
                    {
                        "provider": "glm",
                        "model": "glm-5.4",
                        "rates": {
                            "input_per_million_tokens": "0",
                            "output_per_million_tokens": "0",
                            "cached_input_per_million_tokens": "0",
                        },
                    },
                    {
                        "provider": "mimo",
                        "model": "mimo-v2.6-pro",
                        "rates": {
                            "input_per_million_tokens": "0.44",
                            "output_per_million_tokens": "0.87",
                            "cached_input_per_million_tokens": "0.036",
                        },
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    cfg = {"runtime_dir": str(rt), "model_policy_path": str(policy_path)}
    z_canonical = model_config.load_zero_cost_models(tmp_path, cfg)
    z_worker = bw._load_zero_cost_models(tmp_path, cfg)
    z_insights = ins._load_zero_cost_models(tmp_path, cfg)

    assert z_canonical == z_worker == z_insights
    assert ("minimax", "minimax-m4") in z_canonical
    assert ("glm", "glm-5.4") in z_canonical
    assert ("mimo", "mimo-v2.6-pro") not in z_canonical

    # Verify spend breakdown separates committed_payg_micros from total committed_micros
    work_db = tmp_path / "work.sqlite"
    now_epoch = datetime(2026, 12, 19, 12, 0, tzinfo=timezone.utc).timestamp()
    con = sqlite3.connect(work_db)
    con.execute(
        """
        CREATE TABLE quick_scan_budget_attempt (
            budget_attempt_id TEXT PRIMARY KEY,
            provider TEXT,
            model_requested TEXT,
            currency TEXT,
            reserved_cost_micros INTEGER,
            actual_cost_micros INTEGER,
            status TEXT,
            created_at REAL,
            send_intent_at REAL
        )
        """
    )
    con.executemany(
        "INSERT INTO quick_scan_budget_attempt VALUES (?,?,?,?,?,?,?,?,?)",
        [
            ("a1", "minimax", "MiniMax-M4", "USD", 500_000, None, "in_flight", now_epoch, now_epoch),
            ("a2", "glm", "glm-5.4", "USD", 500_000, None, "reserved", now_epoch, now_epoch),
            ("a3", "mimo", "mimo-v2.6-pro", "USD", 50_000, None, "in_flight", now_epoch, now_epoch),
            ("a4", "mimo", "mimo-v2.6-pro", "USD", 50_000, 100_000, "settled", now_epoch, now_epoch),
        ],
    )
    con.commit()
    con.close()

    bd = bw.read_work_db_daily_utc_spend_breakdown(
        work_db, now_epoch=now_epoch, zero_cost_models=z_canonical
    )
    assert bd["settled_micros"] == 100_000
    assert bd["reserved_payg_micros"] == 50_000
    assert bd["reserved_micros"] == 1_050_000
    assert bd["committed_payg_micros"] == 150_000
    assert bd["committed_micros"] == 1_150_000
    assert bw.read_work_db_daily_utc_spend_micros(
        work_db, now_epoch=now_epoch, zero_cost_models=z_canonical
    ) == 150_000


# ---------------------------------------------------------------------------
# Item 3: Stale job auto-expiry + per-entity busy + always-on Step A.0/A
# ---------------------------------------------------------------------------
def test_item3_stale_job_files_auto_expire_by_dead_pid_and_ttl(tmp_path: Path, monkeypatch):
    prep_dir = tmp_path / "preparation-jobs"
    prep_dir.mkdir(parents=True)
    now_dt = datetime(2026, 12, 19, 12, 0, 0, tzinfo=timezone.utc)
    now_epoch = now_dt.timestamp()

    # 1. Dead PID -> expires immediately even though timestamp is 10s ago
    (prep_dir / "prepjob_deadpid.json").write_text(
        json.dumps(
            {
                "job_id": "prepjob_deadpid",
                "state": "preparing",
                "entity_id": "ENT_DEAD",
                "pid": 999991,
                "updated_at": (now_dt - timedelta(seconds=10)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            }
        ),
        encoding="utf-8",
    )
    # 2. Alive PID + fresh timestamp -> stays active and preserves entity_id
    (prep_dir / "prepjob_alive.json").write_text(
        json.dumps(
            {
                "job_id": "prepjob_alive",
                "state": "preparing",
                "entity_id": "ENT_ALIVE",
                "pid": 424242,
                "updated_at": (now_dt - timedelta(minutes=5)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            }
        ),
        encoding="utf-8",
    )
    # 3. Stale timestamp (> 30m TTL) -> expires cleanly
    (prep_dir / "prepjob_stale.json").write_text(
        json.dumps(
            {
                "job_id": "prepjob_stale",
                "state": "preparing",
                "entity_id": "ENT_STALE",
                "updated_at": (now_dt - timedelta(minutes=45)).strftime("%Y-%m-%dT%H:%M:%SZ"),
            }
        ),
        encoding="utf-8",
    )
    # 4. Stale corrupt JSON file (mtime 45m ago) -> expires cleanly instead of deadlocking forever
    corrupt_stale = prep_dir / "prepjob_corrupt_old.json"
    corrupt_stale.write_text("{broken", encoding="utf-8")
    old_mtime = now_epoch - 2700
    os.utime(corrupt_stale, (old_mtime, old_mtime))

    monkeypatch.setattr(bw, "_is_pid_alive", lambda pid: pid == 424242)
    active = bw._scan_active_job_files(
        prep_dir,
        pattern="prepjob_*.json",
        active_states=bw._ACTIVE_PREP_JOB_STATES,
        now_epoch=now_epoch,
        stale_ttl_seconds=1800.0,
    )
    assert active == [{"job_id": "prepjob_alive", "state": "preparing", "entity_id": "ENT_ALIVE"}]


def test_item3_per_entity_busy_allows_step_a0_step_a_and_other_entities(tmp_path: Path, monkeypatch):
    state_root = tmp_path / "state"
    state_root.mkdir(parents=True)
    ws = tmp_path / "ws"
    ws.mkdir(parents=True)
    qfile = tmp_path / "q.json"
    qfile.write_text("[]", encoding="utf-8")

    cfg_path = tmp_path / "dashboard.local.json"
    cfg_path.write_text(
        json.dumps(
            {
                "workspace_root": str(ws),
                "state_root": str(state_root),
                "universe_id": "U1",
                "execution_bundles": {
                    "b-deliver": {
                        "entity_id": "ENT_DELIVER",
                        "company": "Deliver Co",
                        "questions": str(qfile),
                    },
                    "b-busy": {
                        "entity_id": "ENT_BUSY",
                        "company": "Busy Co",
                        "questions": str(qfile),
                    },
                },
            }
        ),
        encoding="utf-8",
    )

    reconcile_calls: list[Any] = []
    monkeypatch.setattr(
        bw,
        "reconcile_stale_work_db_budget_attempts",
        lambda *a, **kw: reconcile_calls.append(a) or [],
    )
    delivered_ids: list[str] = []
    prepared_entities: list[str] = []

    class FakeOwner:
        def __init__(self, _cfg):
            pass

        def universe_list(self, _u):
            return {
                "members": [
                    {"entity_id": "ENT_BUSY", "membership_status": "active"},
                    {"entity_id": "ENT_FREE", "membership_status": "active"},
                ]
            }

        def coverage(self):
            return {"by_entity": {}}

    class FakeExecution:
        def __init__(self, cfg):
            self.bundles = dict(cfg.get("execution_bundles") or {})

        def replace_registered_bundles(self, bundles):
            self.bundles = dict(bundles)

        def tasks(self, **_k):
            return {
                "tasks": [
                    {
                        "run_id": "run-busy-1",
                        "bundle_id": "b-busy",
                        "entity_id": "ENT_BUSY",
                        "process_state": "running",
                        "launcher_state": "running",
                    }
                ]
            }

        def preview(self, payload, **_k):
            bid = payload["bundle_id"]
            if bid in {"b-deliver", "b-busy"}:
                return {
                    "bundle_id": bid,
                    "can_start": False,
                    "readonly_recovery": True,
                    "inspection": {"work_items": [{"question_id": "Q1", "status": "result_ready"}]},
                }
            return {"bundle_id": bid, "can_start": True, "readonly_recovery": False}

        def start(self, payload):
            return {
                "status": "started",
                "run": {
                    "run_id": "run-free-1",
                    "bundle_id": payload["bundle_id"],
                    "entity_id": "ENT_FREE",
                    "process_state": "process_exited",
                    "exit_code": 0,
                },
            }

    class FakePrepare:
        def __init__(self, _cfg):
            pass

        def bank_preview(self, req):
            prepared_entities.append(req["entity_id"])
            return {"preview_id": "p1", "preview_token": "t1", "can_apply": True, "gaps": []}

        def apply(self, _req):
            return {
                "status": "prepared",
                "execution_bundles": [
                    {
                        "bundle_id": "b-free",
                        "execution_bundle": {
                            "entity_id": "ENT_FREE",
                            "company": "Free Co",
                            "questions": str(qfile),
                        },
                    }
                ],
            }

    class FakeBatch:
        def __init__(self, _e, _d):
            pass

        def list(self, **_k):
            return {"batches": [], "total": 0}

    def fake_deliver(bundle_id, **_k):
        delivered_ids.append(bundle_id)
        return {"status": "delivered"}

    tick = bw.run_iqs_background_tick(
        cfg_path,
        max_companies=1,
        iqs_root=tmp_path,
        owner_factory=FakeOwner,
        execution_factory=FakeExecution,
        prepare_factory=FakePrepare,
        batch_factory=FakeBatch,
        deliver_fn=fake_deliver,
        spend_reader=lambda *_a, **_k: 0,
    )
    assert len(reconcile_calls) >= 1, "Step A.0 must always run even with active entity task"
    assert "b-deliver" in delivered_ids, "Step A must still deliver non-busy entity"
    assert "b-busy" not in delivered_ids, "Step A must skip busy entity"
    assert prepared_entities == ["ENT_FREE"], "ENT_BUSY skipped while ENT_FREE launches normally"
    assert tick["status"] == "completed"
    assert [c["entity_id"] for c in tick["companies"]] == ["ENT_FREE"]


# ---------------------------------------------------------------------------
# Item 4: Split cooldown exponential backoff + failover-friendly assess_reuse
# ---------------------------------------------------------------------------
def test_item4_split_cooldown_transient_backoff_permanent_3d_and_delivery_pending_never(tmp_path: Path):
    state_root = tmp_path / "state"
    state_root.mkdir(parents=True)
    t0 = datetime(2026, 12, 19, 10, 0, 0, tzinfo=timezone.utc)

    # 1. delivery_pending NEVER cools down
    hist_pending = [
        {
            "tick_id": "t-pend",
            "finished_at": t0.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "companies": [{"entity_id": "ENT_PEND", "status": "delivery_pending"}],
        }
    ]
    assert bw.cooled_down_entities(state_root, now_utc=t0 + timedelta(seconds=10), tick_history=hist_pending) == set()

    # 2. Permanent prepare_blocked cools down for full 3 days
    hist_perm = [
        {
            "tick_id": "t-perm",
            "finished_at": t0.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "companies": [{"entity_id": "ENT_PERM", "status": "prepare_blocked", "error_code": "entity_not_found"}],
        }
    ]
    assert bw.cooled_down_entities(state_root, now_utc=t0 + timedelta(days=2, hours=23), tick_history=hist_perm) == {"ENT_PERM"}
    assert bw.cooled_down_entities(state_root, now_utc=t0 + timedelta(days=3, minutes=1), tick_history=hist_perm) == set()

    # 3. Transient failure exponential backoff: 5m -> 30m -> 2h (with tick_id dedup!)
    hist_t1 = [
        {
            "tick_id": "t-1",
            "finished_at": t0.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "companies": [{"entity_id": "ENT_T", "status": "failed", "error_code": "child_exit_1"}],
        },
        # Duplicate tick_id (as produced when runs.jsonl + status.json both contain latest tick)
        {
            "tick_id": "t-1",
            "finished_at": t0.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "companies": [{"entity_id": "ENT_T", "status": "failed", "error_code": "child_exit_1"}],
        },
    ]
    assert bw.cooled_down_entities(state_root, now_utc=t0 + timedelta(minutes=4), tick_history=hist_t1) == {"ENT_T"}
    assert bw.cooled_down_entities(state_root, now_utc=t0 + timedelta(minutes=6), tick_history=hist_t1) == set()

    # 2nd consecutive transient failure -> 30m backoff
    t1 = t0 + timedelta(minutes=10)
    hist_t2 = [
        hist_t1[0],
        {
            "tick_id": "t-2",
            "finished_at": t1.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "companies": [{"entity_id": "ENT_T", "status": "failed", "error_code": "http_429"}],
        },
    ]
    assert bw.cooled_down_entities(state_root, now_utc=t1 + timedelta(minutes=20), tick_history=hist_t2) == {"ENT_T"}
    assert bw.cooled_down_entities(state_root, now_utc=t1 + timedelta(minutes=31), tick_history=hist_t2) == set()

    # 3rd consecutive transient failure -> 2h backoff
    t2 = t1 + timedelta(minutes=35)
    hist_t3 = [
        *hist_t2,
        {
            "tick_id": "t-3",
            "finished_at": t2.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "companies": [{"entity_id": "ENT_T", "status": "execution_failed", "error_code": "timeout"}],
        },
    ]
    assert bw.cooled_down_entities(state_root, now_utc=t2 + timedelta(minutes=90), tick_history=hist_t3) == {"ENT_T"}
    assert bw.cooled_down_entities(state_root, now_utc=t2 + timedelta(minutes=125), tick_history=hist_t3) == set()

    # Recovery resets consecutive failure ladder back to 5m on a subsequent failure
    t3 = t2 + timedelta(hours=3)
    t4 = t3 + timedelta(hours=1)
    hist_reset = [
        *hist_t3,
        {
            "tick_id": "t-ok",
            "finished_at": t3.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "companies": [{"entity_id": "ENT_T", "status": "completed"}],
        },
        {
            "tick_id": "t-4",
            "finished_at": t4.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "companies": [{"entity_id": "ENT_T", "status": "failed"}],
        },
    ]
    assert bw.cooled_down_entities(state_root, now_utc=t4 + timedelta(minutes=6), tick_history=hist_reset) == set()


def test_item4_temporal_assess_reuses_across_4tier_provider_model_failover():
    from iqs_scan.workbench.iqs_temporal_vendor import (
        load_observation_clock_policies,
        resolve_policy,
    )

    catalog, bindings = load_observation_clock_policies()
    policy = catalog["IQS_01"]
    binding = bindings[policy["question_id"]]
    selection = resolve_policy("legacy-min-ttl/1.0.0", ttl_hours=2160)
    question_policy = {**policy, "policy_selection": selection}

    base_obs = {
        "observation_id": "obs_1",
        "observed_at": "2026-12-18T10:00:00Z",
        "entity_id": "ENT_1",
        "identity_revision": 1,
        "scope": "entity",
        "question_id": policy["question_id"],
        "field_id": policy["field_id"],
        "question_version": "1.0.0",
        "question_definition_sha256": binding["definition_sha256"],
        "question_semantic_sha256": "a" * 64,
        "module_package_id": "pkg_1",
        "module_release_id": binding["module_release_id"],
        "template_version": "1.0.0",
        "information_cutoff": "2026-12-18",
        "event_invalidated_at": None,
        "execution": {
            "provider": "minimax",
            "model_resolved": "MiniMax-M4",
        },
        "answer": {
            "status": "scored",
            "score": 8,
            "information_as_of": "2026-12-18",
            "basis": "trailing",
            "evidence": [],
        },
    }
    common_context = {
        "entity_id": "ENT_1",
        "identity_revision": 1,
        "scope": "entity",
        "scope_id": "ENT_1",
        "question_id": policy["question_id"],
        "question_version": "1.0.0",
        "question_definition_sha256": binding["definition_sha256"],
        "question_semantic_sha256": "a" * 64,
        "module_package_id": "pkg_1",
        "module_release_id": binding["module_release_id"],
        "template_version": "1.0.0",
        "minimum_check_level": "unverified_model_output",
    }

    # Failover from MiniMax-M4 -> GLM-5.4 / MiMo / DeepSeek MUST reuse the fresh observation!
    for prov, mod in (
        ("glm", "glm-5.4"),
        ("mimo", "mimo-v2.6-pro"),
        ("deepseek", "deepseek-flash"),
    ):
        decision = temporal_assess.assess_reuse(
            base_obs,
            question_policy,
            now_utc="2026-12-19T10:00:00Z",
            information_cutoff="2026-12-19",
            context={**common_context, "provider": prov, "model": mod},
        )
        assert decision["decision"] == "reuse_candidate", (prov, mod, decision)
        assert "provider_changed" not in decision["reason_codes"]
        assert "model_changed" not in decision["reason_codes"]

    # PiT safety preserved: observation from AFTER requested cutoff MUST NOT be reused
    pit_decision = temporal_assess.assess_reuse(
        base_obs,
        question_policy,
        now_utc="2026-12-19T10:00:00Z",
        information_cutoff="2026-12-17",
        context={**common_context, "provider": "glm", "model": "glm-5.4"},
    )
    assert pit_decision["decision"] == "blocked_context"
    assert "cutoff_changed" in pit_decision["reason_codes"]

    # Rubric/definition change still blocks reuse
    rubric_decision = temporal_assess.assess_reuse(
        base_obs,
        question_policy,
        now_utc="2026-12-19T10:00:00Z",
        information_cutoff="2026-12-19",
        context={**common_context, "question_definition_sha256": "b" * 64, "provider": "glm", "model": "glm-5.4"},
    )
    assert rubric_decision["decision"] == "blocked_context"
    assert "semantic_change" in rubric_decision["reason_codes"]


# ---------------------------------------------------------------------------
# Item 5: Paid-answer discard & bridge/transport over-gates
# ---------------------------------------------------------------------------
def test_item5_standard_answers_and_thin_scan_relaxations():
    tests_dir = str(ROOT / "tests")
    if tests_dir not in sys.path:
        sys.path.insert(0, tests_dir)
    from test_standard_answers import fixture

    manifest, answers, receipts = fixture(fact=False)
    question = manifest["questions"][0]
    body = copy.deepcopy(next(iter(answers.values())))

    # 1. Partial diagnostic metrics allowed on insufficient_evidence (score still must be None)
    insuff = copy.deepcopy(body)
    insuff["status"] = "insufficient_evidence"
    insuff["score"] = None
    insuff["missing_fields"] = ["segment_margin"]
    insuff["metrics"] = [
        {
            "metric_id": "revenue_growth",
            "value": 12.5,
            "unit": "percent",
            "currency": None,
            "unit_detail": "%",
            "period_start": "2025-01-01",
            "period_end": "2025-12-31",
            "basis": "trailing",
            "definition": "Year-over-year revenue growth rate",
            "evidence_ids": [insuff["evidence"][0]["id"]],
        }
    ]
    validated_insuff = sa.validate_content(insuff, question, "2026-09-22")
    assert validated_insuff["status"] == "insufficient_evidence"
    assert len(validated_insuff["metrics"]) == 1

    # 2. Selective future-citation drop preserves paid answer when valid citation remains
    mixed = copy.deepcopy(body)
    mixed["evidence"] = [
        {
            "id": "E1",
            "title": "Valid Annual Report",
            "url": "http://www.cninfo.com.cn/new/disclosure/detail?key=abc123",
            "published_at": "2026-09-20",
            "claim": "Valid disclosed revenue figure.",
        },
        {
            "id": "E2",
            "title": "Post-cutoff commentary",
            "url": "https://example.org/future-note",
            "published_at": "2026-09-28",
            "claim": "Future note beyond cutoff+1d.",
        },
    ]
    cleaned = sa.validate_content(mixed, question, "2026-09-22")
    assert [e["id"] for e in cleaned["evidence"]] == ["E1"]

    # 3. Local CWP citation satisfies provenance without forcing external web search
    cwp_ans = copy.deepcopy(body)
    cwp_ans["evidence"] = [
        {
            "id": "E1",
            "title": "FY2025 Annual Report",
            "url": "cwp://sources/src_abc123#p14",
            "source_id": "src_abc123",
            "locator": "page:14",
            "published_at": "2026-04-15",
            "claim": "Audited revenue from CWP filing.",
        }
    ]
    cwp_receipt = copy.deepcopy(receipts)
    req_entry = next(iter(cwp_receipt["requests"].values()))
    req_entry["search_status"] = "unverified"
    req_entry["search_receipt_id"] = None
    built = sa.build_observations(manifest, {question["id"]: cwp_ans}, cwp_receipt)
    assert len(built["observations"]) == 1

    # 4. thin_scan allows http:// official CN disclosure URLs & matches UTM-canonicalized URLs
    assert thin_scan._is_allowed_search_url("http://www.cninfo.com.cn/new/disclosure/detail?key=123&stock=600519") is True
    assert thin_scan._is_allowed_search_url("http://untrusted.example.com/page") is False
    sources = [
        {
            "url": "http://www.cninfo.com.cn/new/disclosure/detail?key=123&stock=600519",
            "title": "CNINFO Disclosure",
            "date": "2026-09-20",
            "summary": "Official filing.",
        }
    ]
    raw_llm = {
        "status": "scored",
        "score": 8,
        "summary": "Official filing confirmed.",
        "evidence": [
            "https://www.cninfo.com.cn/new/disclosure/detail?stock=600519&key=123&utm_source=search"
        ],
    }
    cleaned_thin, problems = thin_scan.clean_answer(raw_llm, sources)
    assert problems == []
    assert cleaned_thin["status"] == "scored"
    assert cleaned_thin["score"] == 8
    assert cleaned_thin["evidence"][0]["url"] == "http://www.cninfo.com.cn/new/disclosure/detail?key=123&stock=600519"


def test_item5_provider_transport_classifies_402_429_400_and_redacts_secrets(monkeypatch):
    cases = [
        (
            402,
            json.dumps(
                {
                    "error": {
                        "code": "insufficient_balance",
                        "message": "Account balance is insufficient for sk-live1234567890abcdef and Bearer secret_tok_999",
                    }
                }
            ),
            "insufficient_balance",
            "insufficient_balance",
        ),
        (
            429,
            json.dumps({"error": {"code": "rate_limit_exceeded", "message": "RPM limit exceeded"}}),
            "rate_limit_rpm",
            "rate_limit_exceeded",
        ),
        (
            400,
            json.dumps({"error": {"code": "invalid_parameter", "message": "Unknown param reasoning_effort"}}),
            "invalid_param",
            "invalid_parameter",
        ),
    ]
    for status_code, body, expected_class, expected_code in cases:
        def _fake_open(_req, timeout=None, _sc=status_code, _b=body):
            raise urllib.error.HTTPError(
                "https://api.example.invalid/v1/chat/completions",
                _sc,
                "Err",
                None,
                io.BytesIO(_b.encode("utf-8")),
            )

        monkeypatch.setattr(urllib.request, "urlopen", _fake_open)
        code, payload = provider_transport.post_json(
            "https://api.example.invalid/v1/chat/completions",
            "my-super-secret-api-key-12345",
            {"model": "test"},
            5,
        )
        assert code == status_code
        assert payload["error"] == "http_error"
        assert payload["http_error_class"] == expected_class
        assert payload["provider_error_code"] == expected_code
        dumped = json.dumps(payload)
        assert "my-super-secret-api-key-12345" not in dumped
        assert "sk-live1234567890abcdef" not in dumped
        assert "secret_tok_999" not in dumped


def test_item5_return_bridge_accepts_case_and_cn_en_variants_and_rejects_unrelated():
    assert rb._names_compatible("贵州茅台酒股份有限公司", "Kweichow Moutai Co., Ltd.") is True
    assert rb._names_compatible("MICROSOFT CORP", "Microsoft Corporation") is True
    assert rb._names_compatible("Tencent Holdings Limited", "腾讯控股有限公司") is True
    assert rb._names_compatible("Microsoft Corp", "Apple Inc.") is False
    assert rb._names_compatible("贵州茅台酒股份有限公司", "五粮液股份有限公司") is False


# ---------------------------------------------------------------------------
# Item 6: Canonical model_routing loader
# ---------------------------------------------------------------------------
def test_item6_canonical_model_routing_unified_and_legacy_fallback(tmp_path: Path):
    rt = tmp_path / "runtime"
    rt.mkdir(parents=True)
    routing_file = rt / "model_routing.json"
    routing_file.write_text(
        json.dumps(
            {
                "schema_version": "1.0.0",
                "default_provider": "minimax",
                "generation_defaults": {"pack_size": 10, "thinking": False, "max_output_tokens": 12000},
                "providers": {
                    "minimax": {
                        "provider": "minimax",
                        "model": "MiniMax-M4",
                        "endpoint": "https://api.minimaxi.com/v1/chat/completions",
                        "api_key_env": "MINIMAX_API_KEY",
                    },
                    "mimo_pro": {
                        "provider": "mimo",
                        "model": "mimo-v2.6-pro",
                        "endpoint": "https://api.xiaomimimo.com/v1/chat/completions",
                        "api_key_env": "MIMO_API_KEY",
                    },
                },
                "models": [
                    {
                        "id": "minimax-m4",
                        "provider_config_ref": "minimax",
                        "provider": "minimax",
                        "model": "MiniMax-M4",
                        "priority": 1,
                        "zero_cost": True,
                        "max_in_flight": 6,
                    },
                    {
                        "id": "mimo-pro",
                        "provider_config_ref": "mimo_pro",
                        "provider": "mimo",
                        "model": "mimo-v2.6-pro",
                        "priority": 2,
                        "input_rate": 0.44,
                        "output_rate": 0.87,
                        "max_in_flight": 2,
                    },
                ],
            }
        ),
        encoding="utf-8",
    )
    routing = model_config.load_model_routing(
        iqs_root=ROOT,
        config={"runtime_dir": str(rt)},
    )
    assert routing["default_provider"] == "minimax"
    assert [m["id"] for m in routing["models"][:2]] == ["minimax-m4", "mimo-pro"]
    assert ("minimax", "minimax-m4") in routing["zero_cost_models"]
    assert ("mimo", "mimo-v2.6-pro") not in routing["zero_cost_models"]
    assert routing["generation_defaults"]["pack_size"] == 10
    assert routing["generation_defaults"]["max_output_tokens"] == 12000
    assert model_config.classify_failover_error(402, error_code="insufficient_balance")["category"] == "insufficient_balance"
    assert model_config.classify_failover_error(429, body_snippet="RPM limit exceeded")["category"] == "rate_limit_rpm"
    assert model_config.classify_failover_error(429, body_snippet="TPM token limit")["category"] == "rate_limit_tpm"
    assert model_config.classify_failover_error(400, body_snippet="invalid param")["category"] == "invalid_param"


# ---------------------------------------------------------------------------
# Item 7: WAL SQLite WorkbenchStore + DashboardService zero-JSON-rewrite + migration
# ---------------------------------------------------------------------------
def test_item7_workbench_store_wal_crud_service_integration_and_migration(tmp_path: Path):
    state_root = tmp_path / "state"
    state_root.mkdir(parents=True)
    ws = tmp_path / "ws"
    ws.mkdir(parents=True)
    qfile = tmp_path / "q.json"
    qfile.write_text("[]", encoding="utf-8")

    # 1. Verify WAL journal mode and CRUD + conflict protection
    store = WorkbenchStore(state_root)
    assert not store.exists()  # Lazy creation
    assert store.list_bundles() == {}
    assert not store.exists()  # Read-only never creates DB

    b1 = {"entity_id": "ENT_1", "scope": "entity", "scope_id": "ENT_1", "questions": str(qfile)}
    store.put_bundles({"bundle-1": b1})
    assert store.exists()
    con = sqlite3.connect(store.db_path)
    try:
        mode = con.execute("PRAGMA journal_mode").fetchone()[0]
    finally:
        con.close()
    assert str(mode).lower() == "wal"

    # Idempotent repeat succeeds; conflicting mutation raises ValueError("prepared_bundle_conflict")
    store.put_bundles({"bundle-1": b1})
    with pytest.raises(ValueError, match="prepared_bundle_conflict"):
        store.put_bundles({"bundle-1": {**b1, "entity_id": "ENT_OTHER"}})

    # 2. DashboardService._register_prepared persists to workbench.sqlite WITHOUT rewriting dashboard.local.json
    cfg_path = tmp_path / "dashboard.local.json"
    initial_doc = {
        "workspace_root": str(ws),
        "state_root": str(state_root),
        "universe_id": "U1",
        "execution_bundles": {"bundle-json": b1},
    }
    cfg_path.write_text(json.dumps(initial_doc, indent=2), encoding="utf-8")
    before_bytes = cfg_path.read_bytes()

    svc1 = DashboardService(root=ROOT, config_path=cfg_path)
    svc2 = DashboardService(root=ROOT, config_path=cfg_path)
    assert set(svc1.config["execution_bundles"]) == {"bundle-1", "bundle-json"}

    b2 = {"entity_id": "ENT_2", "scope": "entity", "scope_id": "ENT_2", "questions": str(qfile)}
    deployment = {
        k: v
        for k, v in svc1.config.items()
        if k not in {"execution_bundles", "import_bundles"}
    }
    svc1._register_prepared(
        {"status": "prepared", "execution_bundles": [{"bundle_id": "bundle-new", "execution_bundle": b2}]},
        deployment,
    )
    assert cfg_path.read_bytes() == before_bytes, "dashboard.local.json must NOT be rewritten on bundle registration"
    # Second DashboardService instance observes the new bundle via WAL DB fingerprint invalidation on request!
    code, setup_reply = svc2.dispatch("GET", "/api/product/setup")
    assert code == 200
    assert "bundle-new" in setup_reply["data"]["config"]["execution_bundles"]

    # 3. Migration parity + timestamped backup
    (state_root / "run-demo-1.json").write_text(
        json.dumps({"run_id": "run-demo-1", "bundle_id": "bundle-json", "entity_id": "ENT_1", "process_state": "process_exited"}),
        encoding="utf-8",
    )
    report = migrate_workbench_state(
        cfg_path, state_root=state_root, create_backup=True, strip_json_bundles=True
    )
    assert report["backup_path"] and Path(report["backup_path"]).is_file()
    assert report["total_bundles_in_db"] >= 3
    assert report["imported_runs"] >= 1
    assert json.loads(cfg_path.read_text(encoding="utf-8"))["execution_bundles"] == {}
    svc3 = DashboardService(root=ROOT, config_path=cfg_path)
    assert {"bundle-1", "bundle-json", "bundle-new"} <= set(svc3.config["execution_bundles"])


# ---------------------------------------------------------------------------
# Item 8: Single tick_history read, cached SQL ROW_NUMBER() queries, profile cache invalidation
# ---------------------------------------------------------------------------
def test_item8_single_tick_history_read_and_cached_sql_queries_and_profile_invalidation(
    tmp_path: Path, monkeypatch
):
    state_root = tmp_path / "state"
    state_root.mkdir(parents=True)
    ws = tmp_path / "ws"
    obs_db = ws / "data" / "quick_scan" / "scan_observations.sqlite"
    obs_db.parent.mkdir(parents=True)

    con = sqlite3.connect(obs_db)
    con.executescript(
        """
        CREATE TABLE quick_scan_observation (
            observation_id TEXT PRIMARY KEY,
            entity_id TEXT,
            question_id TEXT,
            observed_at TEXT,
            provider TEXT,
            model_resolved TEXT,
            answer_status TEXT,
            reported_score REAL,
            import_sequence INTEGER,
            payload_json TEXT
        );
        INSERT INTO quick_scan_observation VALUES
            ('o1', 'ENT_A', 'IQS_01', '2026-12-17T10:00:00Z', 'minimax', 'MiniMax-M4', 'scored', 6.0, 1, '{"question_definition_sha256":"d1"}'),
            ('o2', 'ENT_A', 'IQS_01', '2026-12-18T10:00:00Z', 'glm', 'glm-5.4', 'scored', 8.0, 2, '{"question_definition_sha256":"d2"}');
        """
    )
    con.commit()
    con.close()

    # 1. SQL ROW_NUMBER() + mtime/WAL cache opens SQLite once across repeated calls and invalidates on write
    iqs_queries.clear_query_caches()
    open_calls = 0
    real_open = iqs_queries._open_readonly_sqlite

    def counting_open(p):
        nonlocal open_calls
        open_calls += 1
        return real_open(p)

    monkeypatch.setattr(iqs_queries, "_open_readonly_sqlite", counting_open)

    latest1, totals1 = iqs_queries.read_observations_summary_and_latest_cached(obs_db)
    latest2, totals2 = iqs_queries.read_observations_summary_and_latest_cached(obs_db)
    latest3 = iqs_queries.read_latest_entity_observations_cached(obs_db)
    assert open_calls == 1, f"expected single SQLite open, got {open_calls}"
    assert totals1 == totals2 == (1, 2, 1, "2026-12-18T10:00:00Z")
    assert latest1["ENT_A"]["IQS_01"]["definition_sha256"] == "d2"
    assert latest2 == latest1 == latest3

    # Mutate obs_db -> cache invalidates immediately
    con = sqlite3.connect(obs_db)
    con.execute(
        "INSERT INTO quick_scan_observation VALUES ('o3', 'ENT_A', 'IQS_01', '2026-12-19T10:00:00Z', 'glm', 'glm-5.4', 'scored', 9.0, 3, '{\"question_definition_sha256\":\"d3\"}')"
    )
    con.commit()
    con.close()
    st = os.stat(obs_db)
    os.utime(obs_db, ns=(st.st_atime_ns, st.st_mtime_ns + 1_000_000_000))

    latest4, totals4 = iqs_queries.read_observations_summary_and_latest_cached(obs_db)
    assert open_calls == 2
    assert totals4 == (1, 3, 1, "2026-12-19T10:00:00Z")
    assert latest4["ENT_A"]["IQS_01"]["definition_sha256"] == "d3"

    # 2. Single tick_history read per tick in background_worker (even with cooldown_days=0)
    (state_root / "iqs-background-runs.jsonl").write_text(
        json.dumps({"tick_id": "t1", "finished_at": "2026-12-19T09:00:00Z", "companies": []}) + "\n",
        encoding="utf-8",
    )
    cfg_path = tmp_path / "dashboard.local.json"
    cfg_path.write_text(
        json.dumps({"workspace_root": str(ws), "state_root": str(state_root), "universe_id": "U1"}),
        encoding="utf-8",
    )

    jsonl_reads = 0
    real_read_text = Path.read_text

    def spy_read_text(self, *args, **kwargs):
        nonlocal jsonl_reads
        if self.name == "iqs-background-runs.jsonl":
            jsonl_reads += 1
        return real_read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", spy_read_text)

    class EmptyOwner:
        def __init__(self, _c):
            pass

        def universe_list(self, _u):
            return {"members": [{"entity_id": "ENT_A", "membership_status": "active"}]}

        def coverage(self):
            return {"by_entity": {}}

    class EmptyExec:
        def __init__(self, _c):
            pass

        def tasks(self, **_k):
            return {"tasks": []}

    class EmptyBatch:
        def __init__(self, _e, _d):
            pass

        def list(self, **_k):
            return {"batches": [], "total": 0}

    bw.run_iqs_background_tick(
        cfg_path,
        cooldown_days=0,
        dry_run=True,
        iqs_root=ROOT,
        owner_factory=EmptyOwner,
        execution_factory=EmptyExec,
        batch_factory=EmptyBatch,
        spend_reader=lambda *_a, **_k: 0,
    )
    assert jsonl_reads == 1, f"expected 1 read of runs.jsonl per tick, got {jsonl_reads}"

    # 3. _PROFILE_SPECS_CACHE invalidates when routing_profiles or config mtime changes
    key_a = ins._profile_specs_cache_key(
        ROOT, "pkg_1", {"p1": {"entity_id": "E1", "verified_facts": [{"module_id": "software"}]}}, config_path=cfg_path
    )
    key_b = ins._profile_specs_cache_key(
        ROOT, "pkg_1", {"p1": {"entity_id": "E1", "verified_facts": [{"module_id": "semiconductors"}]}}, config_path=cfg_path
    )
    assert key_a != key_b
    st_cfg = os.stat(cfg_path)
    os.utime(cfg_path, ns=(st_cfg.st_atime_ns, st_cfg.st_mtime_ns + 2_000_000_000))
    key_a_after_mtime = ins._profile_specs_cache_key(
        ROOT, "pkg_1", {"p1": {"entity_id": "E1", "verified_facts": [{"module_id": "software"}]}}, config_path=cfg_path
    )
    assert key_a_after_mtime != key_a


def test_item8c_execution_gateway_fingerprint_pair_and_preview_passthrough(tmp_path: Path, monkeypatch):
    qfile = tmp_path / "q.json"
    qfile.write_text('[{"id":"Q1"}]', encoding="utf-8")
    mfile = tmp_path / "m.json"
    mfile.write_text('{"questions":[]}', encoding="utf-8")
    bundle = {
        "entity_id": "ENT_FP",
        "company": "FP Co",
        "questions": str(qfile),
        "manifest": str(mfile),
    }
    gw = de.ExecutionGateway(
        {
            "iqs_root": str(ROOT),
            "state_root": str(tmp_path / "state"),
            "bundles": {"b-fp": bundle},
        }
    )

    read_counts = 0
    real_read_bytes = Path.read_bytes

    def counting_read_bytes(self):
        nonlocal read_counts
        if self in {qfile, mfile}:
            read_counts += 1
        return real_read_bytes(self)

    monkeypatch.setattr(Path, "read_bytes", counting_read_bytes)
    rec_fp, exec_fp = gw._fingerprint_pair(bundle, include_execution=True)
    # Single pass hashes each file ONCE instead of reading them twice/thrice
    assert read_counts == 2
    assert rec_fp == gw._fingerprint(bundle, execution=False)
    assert exec_fp == gw._fingerprint(bundle, execution=True)

