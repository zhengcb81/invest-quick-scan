"""Finite single-tick headless background worker for InvestQuickScan.

Runs one bounded tick per invocation (never an infinite daemon loop), reuses
StockQA's existing ``work.sqlite`` (strictly read-only for daily UTC spend and
O(1) deliverable-scope pre-filtering) and ``dashboard.local.json`` without
creating a second task database, coordinates safely with interactive
``open_dashboard.py`` sessions, delegates prepare -> execute -> deliver to the
canonical workbench gateways, and writes secret-free, pathless observability
receipts.
"""
from __future__ import annotations

import argparse
import contextlib
import copy
import json
import logging
import math
import os
import re
import secrets
import sqlite3
import subprocess
import sys
import tempfile
import time
from collections.abc import Callable, Mapping, Sequence
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from pathlib import Path
from typing import Any
from xml.etree import ElementTree as xml_et

from iqs_scan import REPO_ROOT

from ..foundation.api import atomic_write_json
from .dashboard_batches import BatchGateway
from .dashboard_configuration_file import DashboardConfigurationFile
from .dashboard_execution import ExecutionGateway
from .dashboard_import_delivery import deliver_scope
from .dashboard_locks import ControlBusyError, control_lock
from .dashboard_owner import OwnerGateway
from .dashboard_prepare import PrepareGateway
from .dashboard_service import DashboardService

__all__ = [
    "CLEAN_EXIT_STATUSES",
    "DEFAULT_TARGET_QUESTIONS",
    "DEFAULT_WINDOWS_TASK_NAME",
    "REPORT_SCHEMA_VERSION",
    "STATUS_SCHEMA_VERSION",
    "cooled_down_entities",
    "install_windows_task",
    "main",
    "read_exportable_delivery_scopes",
    "read_iqs_background_status",
    "read_work_db_daily_utc_spend_micros",
    "recently_cached_entities",
    "render_windows_task_xml",
    "resolve_work_db_path",
    "run_iqs_background_tick",
    "select_background_candidates",
    "uninstall_windows_task",
]

_LOGGER = logging.getLogger(__name__)

STATUS_SCHEMA_VERSION = "iqs-bg-worker-status/1"
REPORT_SCHEMA_VERSION = "iqs-bg-worker-report/1"
DEFAULT_WINDOWS_TASK_NAME = r"\InvestQuickScan-Background-Worker"
DEFAULT_TARGET_QUESTIONS = 36
USD_MICROS = 1_000_000

CLEAN_EXIT_STATUSES = frozenset({
    "completed",
    "already_running",
    "dashboard_busy",
    "daily_budget_cap_reached",
    "queue_empty",
    "tick_time_budget_reached",
    "dry_run",
})

# Conservatively sum reserved_cost_micros for ALL active/uncertain/unpriced
# non-settled statuses (matching StockQA budget_journal.py).
_RESERVED_BUDGET_STATUSES = (
    "reserved",
    "in_flight",
    "uncertain",
    "outcome_uncertain",
    "response_unpriced",
    "failure_unpriced",
)
_HARD_FAILURE_STATUSES = frozenset({
    "failed",
    "prepare_failed",
    "prepare_blocked",
    "execution_failed",
    "delivery_pending",
    "blocked",
})
_SUCCESS_STATUSES = frozenset({"completed", "cached", "delivered"})
_COMPLETED_FIELD_STATUSES = frozenset({
    "scored",
    "answered",
    "insufficient_evidence",
    "not_applicable",
    "ambiguous",
})
_STOPPED_PROCESS_EVIDENCE = frozenset({
    "known_local_exit",
    "absent",
    "original_pid_reused",
})
# Only states where an interactive dashboard thread is actively executing I/O.
_ACTIVE_PREP_JOB_STATES = frozenset({
    "preparing",
    "registration_in_progress",
})
_ACTIVE_DELIVERY_JOB_STATES = frozenset({
    "running",
})
_SAFE_CODE_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,120}$")
_WINDOWS_SID_RE = re.compile(r"S-1-[0-9-]+")

_TASK_NAMESPACE = "http://schemas.microsoft.com/windows/2004/02/mit/task"
_TASK_DESCRIPTION = "InvestQuickScan headless finite single-tick background scan worker"
_CREATE_NO_WINDOW = int(getattr(subprocess, "CREATE_NO_WINDOW", 0))
xml_et.register_namespace("", _TASK_NAMESPACE)


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _utc_iso(value: datetime) -> str:
    return value.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_utc_timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _safe_error_code(error: BaseException | str | None, fallback: str = "worker_error") -> str:
    raw = getattr(error, "code", None) if isinstance(error, BaseException) else error
    if isinstance(raw, str) and _SAFE_CODE_RE.fullmatch(raw):
        return raw
    if isinstance(error, BaseException):
        name = type(error).__name__
        if _SAFE_CODE_RE.fullmatch(name):
            return name
    return fallback


def _safe_codes(values: Any) -> list[str]:
    if not isinstance(values, (list, tuple)):
        return []
    out: list[str] = []
    for item in values:
        if isinstance(item, str) and _SAFE_CODE_RE.fullmatch(item):
            out.append(item)
    return out


def _positive_int(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{name} must be a positive integer")
    return value


def _nonnegative_int(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be a non-negative integer")
    return value


def _positive_float(value: Any, name: str) -> float:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or value <= 0
    ):
        raise ValueError(f"{name} must be a positive finite number")
    return float(value)


def _nonnegative_float(value: Any, name: str) -> float:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or value < 0
    ):
        raise ValueError(f"{name} must be a non-negative finite number")
    return float(value)


def _usd_to_micros(value: float | int | Decimal) -> int:
    if isinstance(value, bool):
        raise ValueError("daily_usd_cap must be a non-negative finite number")
    if isinstance(value, float) and not math.isfinite(value):
        raise ValueError("daily_usd_cap must be a non-negative finite number")
    dec = Decimal(str(value))
    if dec < 0:
        raise ValueError("daily_usd_cap must be a non-negative finite number")
    return int((dec * Decimal(USD_MICROS)).quantize(Decimal("1")))


def _micros_to_usd(micros: int) -> float:
    return round(int(micros) / USD_MICROS, 6)


def _read_json_if_file(path: Path | str | None) -> dict[str, Any] | None:
    if not path:
        return None
    candidate = Path(path)
    if not candidate.is_file():
        return None
    try:
        loaded = json.loads(candidate.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    return loaded if isinstance(loaded, dict) else None


def resolve_work_db_path(config: Mapping[str, Any]) -> Path | None:
    """Locate StockQA's ``work.sqlite`` from dashboard configuration without creating files."""
    prepare = config.get("prepare")
    if isinstance(prepare, Mapping):
        admission = _read_json_if_file(prepare.get("admission_config"))
        if admission and isinstance(admission.get("work_store"), str) and admission["work_store"].strip():
            return Path(admission["work_store"].strip())

    execution_bundles = config.get("execution_bundles")
    if isinstance(execution_bundles, Mapping):
        for bundle in execution_bundles.values():
            if not isinstance(bundle, Mapping):
                continue
            admission = _read_json_if_file(bundle.get("admission_config"))
            if admission and isinstance(admission.get("work_store"), str) and admission["work_store"].strip():
                return Path(admission["work_store"].strip())

    import_bundles = config.get("import_bundles")
    if isinstance(import_bundles, Mapping):
        for bundle in import_bundles.values():
            if isinstance(bundle, Mapping) and isinstance(bundle.get("work_store"), str) and bundle["work_store"].strip():
                return Path(bundle["work_store"].strip())

    runtime_candidates: list[Path] = []
    for raw_runtime in (
        prepare.get("runtime_dir") if isinstance(prepare, Mapping) else None,
        config.get("runtime_dir"),
    ):
        if isinstance(raw_runtime, str) and raw_runtime.strip():
            runtime_path = Path(raw_runtime.strip())
            runtime_candidates.append(runtime_path / "work.sqlite")
            runtime_candidates.append(runtime_path.parent / "work.sqlite")
    state_root = config.get("state_root")
    if isinstance(state_root, str) and state_root.strip():
        runtime_candidates.append(Path(state_root.strip()) / "work.sqlite")

    for candidate in runtime_candidates:
        if candidate.is_file():
            return candidate
    return runtime_candidates[0] if runtime_candidates else None


def _open_readonly_sqlite(path: Path) -> sqlite3.Connection:
    uri = f"{path.resolve().as_uri()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=5.0)
    try:
        conn.execute("PRAGMA query_only = ON")
    except Exception:
        conn.close()
        raise
    return conn


def read_work_db_daily_utc_spend_micros(
    work_db_path: Path | str | None,
    *,
    now_epoch: float | None = None,
    currency: str = "USD",
) -> int:
    """Read today's UTC spend in micro-USD from ``work.sqlite`` strictly read-only.

    Returns ``0`` cleanly ONLY when the database file does not exist or when a
    fresh empty database lacks ``quick_scan_budget_attempt``. Fails closed
    (re-raising ``sqlite3.Error``) if an existing database cannot be opened or
    queried, so a corrupt/locked ledger can never bypass ``daily_usd_cap``.
    """
    if not work_db_path:
        return 0
    path = Path(work_db_path)
    if not path.is_file():
        return 0
    now_ts = time.time() if now_epoch is None else float(now_epoch)
    now_dt = datetime.fromtimestamp(now_ts, tz=timezone.utc)
    utc_midnight_epoch = datetime(
        now_dt.year, now_dt.month, now_dt.day, tzinfo=timezone.utc
    ).timestamp()
    placeholders = ",".join("?" for _ in _RESERVED_BUDGET_STATUSES)

    conn = _open_readonly_sqlite(path)
    with contextlib.closing(conn):
        has_table = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='quick_scan_budget_attempt'"
        ).fetchone()
        if has_table is None:
            return 0
        columns = {
            row[1]
            for row in conn.execute("PRAGMA table_info(quick_scan_budget_attempt)").fetchall()
        }
        has_currency = "currency" in columns
        query = (
            "SELECT COALESCE(SUM("
            "CASE "
            "WHEN status = 'settled' THEN COALESCE(actual_cost_micros, 0) "
            f"WHEN status IN ({placeholders}) THEN COALESCE(reserved_cost_micros, 0) "
            "ELSE 0 "
            "END"
            "), 0) "
            "FROM quick_scan_budget_attempt "
            "WHERE COALESCE(send_intent_at, created_at) >= ?"
        )
        params: list[Any] = [*_RESERVED_BUDGET_STATUSES, utc_midnight_epoch]
        if has_currency and currency:
            query += " AND currency = ?"
            params.append(currency)
        row = conn.execute(query, params).fetchone()
    if not row or row[0] is None:
        return 0
    return max(0, int(row[0]))


def read_exportable_delivery_scopes(
    work_db_path: Path | str | None,
) -> set[tuple[str, str, str]] | None:
    """O(1) read-only SQLite query for ``(entity_id, scope, scope_id)`` with exportable work.

    Returns ``None`` only when ``work.sqlite`` does not exist or lacks the
    ``work_item`` table (allowing mock/in-memory callers without a SQLite DB to
    fall back to gateway inspection). Otherwise returns the exact set of scopes
    having ``work_item.status = 'result_ready'`` and a sealed exportable
    ``quick_scan_result_delivery.state IN ('ready', 'send_uncertain')`` —
    strictly excluding unsealed, ``'rejected'``, ``'blocked'``, ``'conflict'``,
    and ``'delivered'`` rows so Step A never loops returning ``pending``.
    """
    if not work_db_path:
        return None
    path = Path(work_db_path)
    if not path.is_file():
        return None
    conn = _open_readonly_sqlite(path)
    with contextlib.closing(conn):
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name IN ('work_item', 'quick_scan_result_delivery')"
            ).fetchall()
        }
        if "work_item" not in tables:
            return None
        if "quick_scan_result_delivery" in tables:
            rows = conn.execute(
                "SELECT DISTINCT w.entity_id, w.scope, w.scope_id "
                "FROM work_item w "
                "INNER JOIN quick_scan_result_delivery d ON d.work_item_id = w.work_item_id "
                "WHERE w.status = 'result_ready' "
                "AND d.state IN ('ready', 'send_uncertain')"
            ).fetchall()
        else:
            rows = conn.execute(
                "SELECT DISTINCT entity_id, scope, scope_id "
                "FROM work_item WHERE status = 'result_ready'"
            ).fetchall()
    return {
        (str(entity_id), str(scope), str(scope_id))
        for entity_id, scope, scope_id in rows
        if entity_id and scope and scope_id
    }


def _is_task_active(task: Mapping[str, Any], execution: Any = None) -> bool:
    if not isinstance(task, Mapping) or task.get("reference_error"):
        return False
    if task.get("launcher_state") == "retired":
        return False
    state = task.get("process_state")
    if state in {"running", "starting", "needs_original_inspection"}:
        if execution is not None and callable(getattr(execution, "process_stop_evidence", None)):
            # Fail closed on "present", "present_exited", and "unknown";
            # treat as stopped ONLY on positive STOPPED_PROCESS_EVIDENCE.
            return execution.process_stop_evidence(task) not in _STOPPED_PROCESS_EVIDENCE
        return True
    return False


def _is_batch_active(batch: Mapping[str, Any]) -> bool:
    if not isinstance(batch, Mapping):
        return False
    state = batch.get("state")
    if state in {"running", "draining"}:
        return True
    if state == "needs_original_inspection" and batch.get("persisted_state") in {"running", "draining"}:
        return True
    return False


def _sanitize_active_task(task: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "run_id": task.get("run_id"),
        "bundle_id": task.get("bundle_id"),
        "entity_id": task.get("entity_id"),
        "process_state": task.get("process_state"),
        "launcher_state": task.get("launcher_state"),
    }


def _scan_active_job_files(
    directory: Path,
    *,
    pattern: str,
    active_states: frozenset[str],
) -> list[dict[str, Any]]:
    """Read-only scan for active preparation/delivery job files under ``state_root``."""
    if not directory.is_dir():
        return []
    found: list[dict[str, Any]] = []
    for path in sorted(directory.glob(pattern)):
        if not path.is_file():
            continue
        try:
            doc = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            # Fail closed when a job file is unreadable/mid-write.
            found.append({"job_id": path.stem, "state": "needs_original_inspection"})
            continue
        if not isinstance(doc, Mapping):
            found.append({"job_id": path.stem, "state": "needs_original_inspection"})
            continue
        state = str(doc.get("state") or "")
        if state in active_states and not doc.get("finished_at"):
            found.append({
                "job_id": str(doc.get("job_id") or path.stem),
                "state": state,
            })
    return found


def _collect_all_tasks(execution: Any) -> list[Mapping[str, Any]]:
    if callable(getattr(execution, "active_references", None)):
        refs = execution.active_references() or {}
        rows = refs.get("tasks") if isinstance(refs.get("tasks"), list) else refs.get("items")
        if isinstance(rows, list):
            return [row for row in rows if isinstance(row, Mapping)]
    collected: list[Mapping[str, Any]] = []
    offset = 0
    for _ in range(100):
        try:
            reply = execution.tasks(inspect_owner=False, limit=2000, offset=offset)
        except TypeError:
            try:
                reply = execution.tasks(inspect_owner=False, limit=2000)
            except TypeError:
                reply = execution.tasks()
            rows = (reply or {}).get("tasks") or []
            return [row for row in rows if isinstance(row, Mapping)]
        rows = (reply or {}).get("tasks") or []
        collected.extend(row for row in rows if isinstance(row, Mapping))
        next_offset = (reply or {}).get("next_offset")
        if not isinstance(next_offset, int) or next_offset <= offset or not rows:
            break
        offset = next_offset
    return collected


def _collect_all_batches(batch_gateway: Any) -> list[dict[str, Any]]:
    active_batches: list[dict[str, Any]] = []
    seen_ids: set[str] = set()
    offset = 0
    for _ in range(500):
        try:
            reply = batch_gateway.list(limit=100, offset=offset)
            paginated = True
        except TypeError:
            reply = batch_gateway.list()
            paginated = False
        rows = (reply or {}).get("batches") or []
        for row in rows:
            if not isinstance(row, Mapping):
                continue
            bid = row.get("batch_id")
            if isinstance(bid, str) and bid in seen_ids:
                continue
            if isinstance(bid, str):
                seen_ids.add(bid)
            if _is_batch_active(row):
                active_batches.append({
                    "batch_id": bid,
                    "state": row.get("state"),
                })
        if not paginated or not rows:
            break
        total = (reply or {}).get("total")
        offset += len(rows)
        if not isinstance(total, int) or offset >= total:
            break
    if not active_batches and callable(getattr(batch_gateway, "active", None)):
        try:
            if batch_gateway.active():
                active_batches.append({"batch_id": None, "state": "active"})
        except Exception:
            active_batches.append({"batch_id": None, "state": "needs_original_inspection"})
    return active_batches


def _collect_active_work(
    execution: Any,
    batch_gateway: Any,
    *,
    state_root: Path | None = None,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    active_tasks = [
        _sanitize_active_task(row)
        for row in _collect_all_tasks(execution)
        if _is_task_active(row, execution)
    ]
    active_batches = _collect_all_batches(batch_gateway) if batch_gateway is not None else []
    active_prep_jobs: list[dict[str, Any]] = []
    active_delivery_jobs: list[dict[str, Any]] = []
    if state_root is not None:
        active_prep_jobs = _scan_active_job_files(
            state_root / "preparation-jobs",
            pattern="prepjob_*.json",
            active_states=_ACTIVE_PREP_JOB_STATES,
        )
        active_delivery_jobs = _scan_active_job_files(
            state_root / "delivery-jobs",
            pattern="deliveryjob_*.json",
            active_states=_ACTIVE_DELIVERY_JOB_STATES,
        )
    return active_tasks, active_batches, active_prep_jobs, active_delivery_jobs


def _read_tick_history(state_root: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    runs_path = state_root / "iqs-background-runs.jsonl"
    if runs_path.is_file():
        try:
            for line in runs_path.read_text(encoding="utf-8").splitlines():
                stripped = line.strip()
                if not stripped:
                    continue
                try:
                    item = json.loads(stripped)
                except ValueError:
                    continue
                if isinstance(item, dict):
                    records.append(item)
        except OSError:
            pass
    status_doc = _read_json_if_file(state_root / "iqs-background-status.json")
    if status_doc is not None:
        records.append(status_doc)
    return records


def cooled_down_entities(
    state_root: Path,
    *,
    now_utc: datetime | None = None,
    cooldown_days: int = 3,
) -> set[str]:
    """Return entity IDs cooled down due to recent hard failures in observability logs."""
    _nonnegative_int(cooldown_days, "cooldown_days")
    if cooldown_days == 0:
        return set()
    reference = now_utc or _utc_now()
    cutoff = reference - timedelta(days=cooldown_days)

    latest_failure: dict[str, datetime] = {}
    latest_success: dict[str, datetime] = {}
    for tick in _read_tick_history(state_root):
        tick_ts = _parse_utc_timestamp(tick.get("finished_at") or tick.get("started_at"))
        companies = tick.get("companies")
        if not isinstance(companies, list):
            continue
        for entry in companies:
            if not isinstance(entry, dict):
                continue
            entity_id = entry.get("entity_id")
            if not isinstance(entity_id, str) or not entity_id.strip():
                continue
            entry_ts = _parse_utc_timestamp(entry.get("finished_at")) or tick_ts
            if entry_ts is None:
                continue
            status = str(entry.get("status") or "")
            if status in _HARD_FAILURE_STATUSES:
                prev = latest_failure.get(entity_id)
                if prev is None or entry_ts > prev:
                    latest_failure[entity_id] = entry_ts
            elif status in _SUCCESS_STATUSES:
                prev = latest_success.get(entity_id)
                if prev is None or entry_ts > prev:
                    latest_success[entity_id] = entry_ts

    excluded: set[str] = set()
    for entity_id, fail_ts in latest_failure.items():
        succ_ts = latest_success.get(entity_id)
        if succ_ts is not None and succ_ts > fail_ts:
            continue
        if fail_ts >= cutoff:
            excluded.add(entity_id)
    return excluded


def recently_cached_entities(
    state_root: Path,
    *,
    now_utc: datetime | None = None,
    cooldown_days: int = 3,
) -> set[str]:
    """Return entity IDs recently confirmed all-cached so they do not starve later ticks."""
    _nonnegative_int(cooldown_days, "cooldown_days")
    if cooldown_days == 0:
        return set()
    reference = now_utc or _utc_now()
    cutoff = reference - timedelta(days=cooldown_days)

    latest_cached: dict[str, datetime] = {}
    for tick in _read_tick_history(state_root):
        tick_ts = _parse_utc_timestamp(tick.get("finished_at") or tick.get("started_at"))
        companies = tick.get("companies")
        if not isinstance(companies, list):
            continue
        for entry in companies:
            if not isinstance(entry, dict):
                continue
            entity_id = entry.get("entity_id")
            if not isinstance(entity_id, str) or not entity_id.strip():
                continue
            if str(entry.get("status") or "") != "cached":
                continue
            entry_ts = _parse_utc_timestamp(entry.get("finished_at")) or tick_ts
            if entry_ts is None:
                continue
            prev = latest_cached.get(entity_id)
            if prev is None or entry_ts > prev:
                latest_cached[entity_id] = entry_ts

    return {eid for eid, ts in latest_cached.items() if ts >= cutoff}


def _extract_entity_coverage_map(
    owner: Any,
    coverage_doc: Mapping[str, Any],
    *,
    default_target_questions: int,
) -> dict[str, dict[str, Any]]:
    stats: dict[str, dict[str, Any]] = {}
    global_target = coverage_doc.get("target_questions")
    fallback_target = (
        int(global_target)
        if isinstance(global_target, int) and not isinstance(global_target, bool) and global_target > 0
        else default_target_questions
    )

    def _ingest_entry(entity_id: str, row: Mapping[str, Any]) -> None:
        score_fields = row.get("score_fields")
        completed_raw = row.get("completed_questions")
        if completed_raw is None and isinstance(score_fields, Mapping):
            # Count ALL terminal statuses (scored, answered, insufficient_evidence,
            # not_applicable, ambiguous) so finished companies with N/A or
            # insufficient_evidence items are classified as complete, not incomplete.
            completed_raw = sum(
                1
                for item in score_fields.values()
                if isinstance(item, Mapping) and item.get("status") in _COMPLETED_FIELD_STATUSES
            )
        if completed_raw is None:
            completed_raw = row.get("scored_questions")
        if completed_raw is None:
            completed_raw = row.get("scored")
        obs_raw = row.get("observation_count")
        if obs_raw is None:
            obs_raw = row.get("observations")
        if obs_raw is None and isinstance(score_fields, Mapping):
            obs_raw = len(score_fields) if score_fields else (1 if row.get("observation_date") else 0)
        scored_val = (
            int(completed_raw)
            if isinstance(completed_raw, int) and not isinstance(completed_raw, bool)
            else 0
        )
        obs_val = (
            int(obs_raw)
            if isinstance(obs_raw, int) and not isinstance(obs_raw, bool)
            else scored_val
        )
        target_raw = row.get("target_questions")
        target_val = (
            int(target_raw)
            if isinstance(target_raw, int) and not isinstance(target_raw, bool) and target_raw > 0
            else fallback_target
        )
        complete_flag = row.get("complete") if isinstance(row.get("complete"), bool) else None
        stats[entity_id] = {
            "scored_questions": max(0, scored_val),
            "observation_count": max(0, obs_val),
            "target_questions": target_val,
            "complete": complete_flag,
        }

    by_entity = coverage_doc.get("by_entity")
    if isinstance(by_entity, Mapping):
        for entity_id, row in by_entity.items():
            if isinstance(entity_id, str) and isinstance(row, Mapping):
                _ingest_entry(entity_id, row)
        return stats

    entities = coverage_doc.get("entities")
    if isinstance(entities, Mapping):
        for entity_id, row in entities.items():
            if isinstance(entity_id, str) and isinstance(row, Mapping):
                _ingest_entry(entity_id, row)
        return stats
    if isinstance(entities, list):
        for row in entities:
            if isinstance(row, Mapping) and isinstance(row.get("entity_id"), str):
                _ingest_entry(row["entity_id"], row)
        return stats

    # Real StockWiki coverage() returns library-level aggregates; paginate search()
    # read-only when available to derive per-entity observation/completion progress.
    if callable(getattr(owner, "search", None)):
        offset = 0
        snapshot = None
        seen_pages = 0
        while seen_pages < 200:
            seen_pages += 1
            try:
                page = owner.search("", limit=100, offset=offset, snapshot=snapshot)
            except Exception:
                _LOGGER.debug("Optional owner.search coverage read unavailable", exc_info=True)
                break
            if not isinstance(page, Mapping):
                break
            rows = page.get("rows")
            if not isinstance(rows, list) or not rows:
                break
            for row in rows:
                if isinstance(row, Mapping) and isinstance(row.get("entity_id"), str):
                    _ingest_entry(row["entity_id"], row)
            if isinstance(page.get("snapshot"), dict):
                snapshot = page["snapshot"]
            next_offset = page.get("next_offset")
            if not isinstance(next_offset, int) or next_offset <= offset:
                break
            offset = next_offset
    return stats


def select_background_candidates(
    owner: Any,
    *,
    universe_id: str,
    cooled_down: set[str] | frozenset[str] = frozenset(),
    recently_cached: set[str] | frozenset[str] = frozenset(),
    target_questions: int = DEFAULT_TARGET_QUESTIONS,
) -> dict[str, Any]:
    """Deterministically rank incomplete/unscanned active universe entities."""
    universe_reply = owner.universe_list(universe_id) or {}
    coverage_reply = owner.coverage() or {}
    raw_members = universe_reply.get("members") or []
    active_members: dict[str, Mapping[str, Any]] = {}
    for member in raw_members:
        if not isinstance(member, Mapping):
            continue
        entity_id = member.get("entity_id")
        if not isinstance(entity_id, str) or not entity_id.strip():
            continue
        status = member.get("membership_status", member.get("status"))
        if status is not None and status != "active":
            continue
        active_members.setdefault(entity_id, member)

    per_entity = _extract_entity_coverage_map(
        owner,
        coverage_reply if isinstance(coverage_reply, Mapping) else {},
        default_target_questions=target_questions,
    )

    unscanned: list[str] = []
    incomplete: list[str] = []
    complete_ids: list[str] = []
    for entity_id in sorted(active_members):
        info = per_entity.get(entity_id)
        if info is None:
            member = active_members[entity_id]
            scored_m = member.get("completed_questions", member.get("scored_questions", 0))
            obs_m = member.get("observation_count", scored_m)
            target_m = member.get("target_questions", target_questions)
            info = {
                "scored_questions": int(scored_m) if isinstance(scored_m, int) and not isinstance(scored_m, bool) else 0,
                "observation_count": int(obs_m) if isinstance(obs_m, int) and not isinstance(obs_m, bool) else 0,
                "target_questions": int(target_m) if isinstance(target_m, int) and not isinstance(target_m, bool) and target_m > 0 else target_questions,
                "complete": member.get("complete") if isinstance(member.get("complete"), bool) else None,
            }
        obs_count = info["observation_count"]
        scored_count = info["scored_questions"]
        target = info["target_questions"]
        explicit_complete = info["complete"]

        if explicit_complete is True or (explicit_complete is not False and obs_count > 0 and scored_count >= target):
            complete_ids.append(entity_id)
        elif obs_count == 0 and scored_count == 0:
            unscanned.append(entity_id)
        else:
            incomplete.append(entity_id)

    ordered_pending = [*unscanned, *incomplete]
    cooled_pending = [eid for eid in ordered_pending if eid in cooled_down]
    eligible = [
        entity_id
        for entity_id in ordered_pending
        if entity_id not in cooled_down and entity_id not in recently_cached
    ]
    return {
        "universe_total": len(active_members),
        "scanned_complete": len(complete_ids),
        "incomplete_count": len(incomplete),
        "unscanned_count": len(unscanned),
        "cooled_down_count": len(cooled_pending),
        "eligible_entity_ids": eligible,
    }


def _work_items_from_preview(preview: Mapping[str, Any]) -> list[dict[str, Any]]:
    inspection = preview.get("inspection")
    if not isinstance(inspection, Mapping):
        return []
    raw = inspection.get("work_items")
    if isinstance(raw, list):
        return [row for row in raw if isinstance(row, dict)]
    if isinstance(raw, Mapping):
        return [
            {**row, "question_id": key}
            for key, row in raw.items()
            if isinstance(row, Mapping)
        ]
    return []


def _bundle_matches_exportable_scopes(
    bundle: Mapping[str, Any],
    exportable_scopes: set[tuple[str, str, str]],
) -> bool:
    entity_id = bundle.get("entity_id")
    if not isinstance(entity_id, str) or not entity_id:
        return False
    scope = bundle.get("scope")
    scope_id = bundle.get("scope_id")
    if isinstance(scope, str) and scope and isinstance(scope_id, str) and scope_id:
        return (entity_id, scope, scope_id) in exportable_scopes
    if isinstance(bundle.get("security_scope_id"), str) and bundle["security_scope_id"]:
        return (entity_id, "security", bundle["security_scope_id"]) in exportable_scopes
    return any(eid == entity_id for eid, _, _ in exportable_scopes)


def _deliver_finished_undelivered_bundles(
    *,
    config: Mapping[str, Any],
    execution: Any,
    receiver_factory: Callable[[dict[str, Any]], Any],
    state_root: Path,
    work_db_path: Path | None,
    deliver_fn: Callable[..., dict[str, Any]],
    started_mono: float,
    tick_seconds: float,
    monotonic_fn: Callable[[], float],
) -> list[dict[str, Any]]:
    bundles = config.get("execution_bundles")
    if not isinstance(bundles, Mapping) or not bundles:
        return []

    exportable_scopes = read_exportable_delivery_scopes(work_db_path)
    if exportable_scopes is not None and not exportable_scopes:
        return []

    outcomes: list[dict[str, Any]] = []
    for bundle_id in sorted(bundles):
        if tick_seconds - (monotonic_fn() - started_mono) <= 0:
            break
        bundle = bundles[bundle_id]
        if not isinstance(bundle, Mapping):
            continue
        if exportable_scopes is not None and not _bundle_matches_exportable_scopes(
            bundle, exportable_scopes
        ):
            continue
        entity_id = bundle.get("entity_id")
        try:
            preview = execution.preview({"bundle_id": bundle_id}, read_only=True)
        except Exception:
            _LOGGER.debug("Skipping bundle %s during pending-delivery scan", bundle_id, exc_info=True)
            continue
        if not isinstance(preview, Mapping):
            continue
        work_items = _work_items_from_preview(preview)
        if not work_items:
            continue
        statuses = {row.get("status") for row in work_items}
        # Support partial bundles: export any bundle with result_ready items
        # (even if siblings failed/pending), as long as no item is actively leased.
        if "result_ready" not in statuses or "leased" in statuses:
            continue
        try:
            delivery = deliver_fn(
                bundle_id,
                execution=execution,
                receiver=receiver_factory,
                workspace=config.get("workspace_root", ""),
                diagnostic_root=state_root,
            )
            delivery_status = str((delivery or {}).get("status") or "unknown")
            outcomes.append({
                "bundle_id": bundle_id,
                "entity_id": entity_id,
                "status": delivery_status,
                "delivered": delivery_status == "delivered",
            })
        except Exception as error:
            _LOGGER.debug("Pending bundle delivery failed for %s", bundle_id, exc_info=True)
            outcomes.append({
                "bundle_id": bundle_id,
                "entity_id": entity_id,
                "status": "failed",
                "delivered": False,
                "error_code": _safe_error_code(error, "delivery_failed"),
            })
    return outcomes


def _is_run_terminal(run: Mapping[str, Any]) -> bool:
    state = run.get("process_state")
    if state in {"process_exited", "launch_failed", "observed_stopped", "needs_original_inspection"}:
        return True
    if state in {"starting", "running"}:
        return False
    return True


def _poll_run(
    execution: Any,
    *,
    run_id: str | None,
    bundle_id: str,
    default: dict[str, Any],
) -> dict[str, Any]:
    try:
        if run_id:
            polled = execution.tasks(run_ids=[run_id], inspect_owner=False, limit=1)
        else:
            polled = execution.tasks(bundle_ids=[bundle_id], inspect_owner=False, limit=10)
    except TypeError:
        polled = execution.tasks()
    rows = (polled or {}).get("tasks") or []
    matched = (
        [r for r in rows if isinstance(r, dict) and r.get("run_id") == run_id]
        if run_id
        else [r for r in rows if isinstance(r, dict) and r.get("bundle_id") == bundle_id]
    )
    return matched[0] if matched else default


def _persist_observability(state_root: Path, payload: Mapping[str, Any]) -> None:
    state_root.mkdir(parents=True, exist_ok=True)
    atomic_write_json(
        state_root / "iqs-background-status.json",
        payload,
        ensure_ascii=False,
        indent=2,
    )
    runs_path = state_root / "iqs-background-runs.jsonl"
    line = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), allow_nan=False) + "\n"
    with runs_path.open("a", encoding="utf-8") as stream:
        stream.write(line)
        stream.flush()


def _select_canonical_subject_key(subjects: Any) -> str | None:
    if not isinstance(subjects, list) or not subjects:
        return None
    candidates: list[tuple[int, int, str]] = []
    for row in subjects:
        if not isinstance(row, Mapping):
            continue
        raw_key = row.get("subject_key") or row.get("key")
        rev = row.get("analysis_subject_revision")
        if isinstance(raw_key, str) and raw_key.strip():
            subject_key = raw_key.strip()
            if not isinstance(rev, int) or isinstance(rev, bool):
                _, sep, suffix = subject_key.rpartition("@")
                rev = int(suffix) if sep and suffix.isdecimal() else 0
        else:
            subject_id = row.get("analysis_subject_id")
            if (
                isinstance(subject_id, str)
                and subject_id.strip()
                and isinstance(rev, int)
                and not isinstance(rev, bool)
            ):
                subject_key = f"{subject_id.strip()}@{rev}"
            else:
                continue
        status_rank = 0 if row.get("status", "active") == "active" else 1
        candidates.append((status_rank, -int(rev), subject_key))
    if not candidates:
        return None
    candidates.sort()
    return candidates[0][2]


def _prepare_company(
    preparer: Any,
    *,
    entity_id: str,
    as_of: str,
    mode: str,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    request: dict[str, Any] = {"entity_id": entity_id, "as_of": as_of, "mode": mode}
    preview = preparer.bank_preview(request)
    if not isinstance(preview, dict):
        raise ValueError("prepare_preview_invalid")

    # Handle multi-listing security selection, multi-subject selection, or
    # issuer-only bootstrap cleanly when the initial preview reports those gaps.
    gaps = set(preview.get("gaps") or [])
    if not preview.get("can_apply", preview.get("can_prepare", False)):
        retry_request = dict(request)
        changed = False
        if "security_selection_required" in gaps:
            listings = [
                row
                for row in (preview.get("available_listings") or [])
                if isinstance(row, Mapping) and isinstance(row.get("security_id"), str) and row["security_id"]
            ]
            active_listings = [
                row for row in listings if row.get("listing_status") == "active"
            ] or listings
            if active_listings:
                active_listings.sort(key=lambda row: str(row.get("security_id") or ""))
                retry_request["security_id"] = active_listings[0]["security_id"]
                changed = True
        subjects = preview.get("available_subjects")
        if not subjects:
            subjects = preview.get("subject_candidates")
        if "subject_selection_required" in gaps and subjects:
            chosen_subject = _select_canonical_subject_key(subjects)
            if chosen_subject is not None:
                retry_request["subject_key"] = chosen_subject
                changed = True
        elif (
            "subject_authority_missing" in gaps
            or "subject_not_found" in gaps
            or (preview.get("selected_subject") is None and not subjects)
        ) and "scope_selector" not in retry_request and "subject_key" not in retry_request:
            retry_request["scope_selector"] = "issuer_only"
            changed = True
        if changed:
            preview = preparer.bank_preview(retry_request)
            if not isinstance(preview, dict):
                raise ValueError("prepare_preview_invalid")

    if not preview.get("can_apply", preview.get("can_prepare", False)):
        return preview, None

    apply_result = preparer.apply({
        "preview_id": preview["preview_id"],
        "preview_token": preview["preview_token"],
    })
    if not isinstance(apply_result, dict):
        raise ValueError("prepare_apply_invalid")
    return preview, apply_result


def _load_validated_config(
    dashboard_config_path: Path | str,
    *,
    iqs_root: Path | str | None = None,
) -> tuple[Path, Path, dict[str, Any]]:
    root = Path(iqs_root).resolve() if iqs_root is not None else REPO_ROOT.resolve()
    config_path = Path(dashboard_config_path).resolve()
    config = DashboardConfigurationFile(config_path).load(root)
    return root, config_path, config


def _build_gateway_configs(root: Path, config: Mapping[str, Any]) -> tuple[dict[str, Any], dict[str, Any], dict[str, Any]]:
    settings = {
        key: copy.deepcopy(value)
        for key, value in config.items()
        if key not in {"execution_bundles", "import_bundles"}
    }
    owner_cfg = {
        **settings,
        "iqs_root": str(root),
        "bundles": copy.deepcopy(config.get("import_bundles") or {}),
    }
    exec_bundles = copy.deepcopy(config.get("execution_bundles") or {})
    exec_cfg = {
        **settings,
        "iqs_root": str(root),
        "execution_bundles": exec_bundles,
        "bundles": exec_bundles,
    }
    prepare_cfg = {**settings, "iqs_root": str(root)}
    return owner_cfg, exec_cfg, prepare_cfg


def run_iqs_background_tick(
    dashboard_config_path: Path | str,
    *,
    daily_usd_cap: float = 2.00,
    max_companies: int = 1,
    tick_seconds: float = 1200.0,
    min_company_remaining_seconds: float = 300.0,
    cooldown_days: int = 3,
    dry_run: bool = False,
    mode: str = "quick",
    as_of: str | None = None,
    target_questions: int = DEFAULT_TARGET_QUESTIONS,
    poll_interval_seconds: float = 2.0,
    drain_grace_seconds: float = 60.0,
    iqs_root: Path | str | None = None,
    work_db_path: Path | str | None = None,
    owner_factory: Callable[[dict[str, Any]], Any] | None = None,
    execution_factory: Callable[[dict[str, Any]], Any] | None = None,
    prepare_factory: Callable[[dict[str, Any]], Any] | None = None,
    batch_factory: Callable[[Any, Path], Any] | None = None,
    service_factory: Callable[..., Any] | None = None,
    deliver_fn: Callable[..., dict[str, Any]] | None = None,
    spend_reader: Callable[..., int] | None = None,
    now_fn: Callable[[], datetime] = _utc_now,
    monotonic_fn: Callable[[], float] = time.monotonic,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Execute one finite background scan tick."""
    daily_cap_micros = _usd_to_micros(daily_usd_cap)
    eff_max_companies = _positive_int(max_companies, "max_companies")
    eff_tick_seconds = _positive_float(tick_seconds, "tick_seconds")
    eff_min_remaining = _nonnegative_float(
        min_company_remaining_seconds, "min_company_remaining_seconds"
    )
    eff_cooldown_days = _nonnegative_int(cooldown_days, "cooldown_days")
    eff_poll_interval = _positive_float(poll_interval_seconds, "poll_interval_seconds")
    eff_drain_grace = _nonnegative_float(drain_grace_seconds, "drain_grace_seconds")
    eff_target_questions = _positive_int(target_questions, "target_questions")
    if mode not in {"quick", "full"}:
        raise ValueError("mode must be 'quick' or 'full'")

    root, config_path, config = _load_validated_config(dashboard_config_path, iqs_root=iqs_root)
    state_root = Path(config["state_root"])
    universe_id = str(config.get("universe_id") or "default")
    resolved_work_db = Path(work_db_path) if work_db_path is not None else resolve_work_db_path(config)
    reader = spend_reader or read_work_db_daily_utc_spend_micros
    deliver = deliver_fn or deliver_scope

    started_utc = now_fn()
    started_mono = monotonic_fn()
    tick_id = f"iqs-bg-{started_utc.strftime('%Y%m%dT%H%M%SZ')}-{secrets.token_hex(4)}"
    cutoff_date = as_of or started_utc.date().isoformat()

    owner_cfg, exec_cfg, prepare_cfg = _build_gateway_configs(root, config)
    make_owner = owner_factory or OwnerGateway
    make_execution = execution_factory or ExecutionGateway
    make_prepare = prepare_factory or PrepareGateway

    def _make_batch(execution_obj: Any) -> Any:
        batches_dir = state_root / "batches"
        if batch_factory is not None:
            return batch_factory(execution_obj, batches_dir)
        return BatchGateway(execution_obj, batches_dir, autostart=False, diagnostic_root=state_root)

    def _receiver_factory(bundles: dict[str, Any]) -> Any:
        return make_owner({**owner_cfg, "bundles": copy.deepcopy(bundles)})

    def _today_spend() -> int:
        return int(reader(resolved_work_db, now_epoch=now_fn().timestamp()))

    def _run_body() -> dict[str, Any]:
        owner = make_owner(owner_cfg)
        execution = make_execution(exec_cfg)
        batches = _make_batch(execution)

        if not dry_run:
            active_tasks, active_batches, active_prep_jobs, active_delivery_jobs = _collect_active_work(
                execution, batches, state_root=state_root
            )
            if active_tasks or active_batches or active_prep_jobs or active_delivery_jobs:
                spent_now = _today_spend()
                finished_utc = now_fn()
                return {
                    "schema_version": STATUS_SCHEMA_VERSION,
                    "tick_id": tick_id,
                    "started_at": _utc_iso(started_utc),
                    "finished_at": _utc_iso(finished_utc),
                    "status": "dashboard_busy",
                    "stop_reason": "dashboard_busy",
                    "active_tasks": len(active_tasks),
                    "active_batches": len(active_batches),
                    "active_preparation_jobs": len(active_prep_jobs),
                    "active_delivery_jobs": len(active_delivery_jobs),
                    "today_spent_micros": spent_now,
                    "daily_cap_micros": daily_cap_micros,
                    "today_spent_usd": _micros_to_usd(spent_now),
                    "daily_cap_usd": _micros_to_usd(daily_cap_micros),
                    "pending_deliveries": [],
                    "companies": [],
                }

        # Step A: Deliver finished undelivered bundles first (zero LLM cost, O(1) SQLite pre-filter).
        pending_deliveries: list[dict[str, Any]] = []
        if not dry_run:
            pending_deliveries = _deliver_finished_undelivered_bundles(
                config=config,
                execution=execution,
                receiver_factory=_receiver_factory,
                state_root=state_root,
                work_db_path=resolved_work_db,
                deliver_fn=deliver,
                started_mono=started_mono,
                tick_seconds=eff_tick_seconds,
                monotonic_fn=monotonic_fn,
            )

        # Step B: Daily UTC USD budget gate (fails closed on corrupt/unreadable work.sqlite).
        spent_micros = _today_spend()
        cooled = cooled_down_entities(
            state_root, now_utc=started_utc, cooldown_days=eff_cooldown_days
        )
        cached_skip = recently_cached_entities(
            state_root, now_utc=started_utc, cooldown_days=eff_cooldown_days
        )

        # Step C: Deterministic candidate selection (read-only, zero LLM calls).
        selection = select_background_candidates(
            owner,
            universe_id=universe_id,
            cooled_down=cooled,
            recently_cached=cached_skip,
            target_questions=eff_target_questions,
        )
        eligible = selection["eligible_entity_ids"]

        if dry_run:
            selected_ids = eligible[:eff_max_companies]
            if spent_micros >= daily_cap_micros:
                dry_stop = "daily_budget_cap_reached"
            elif not selected_ids:
                dry_stop = "queue_empty"
            else:
                dry_stop = "dry_run"
            finished_utc = now_fn()
            return {
                "schema_version": STATUS_SCHEMA_VERSION,
                "tick_id": tick_id,
                "started_at": _utc_iso(started_utc),
                "finished_at": _utc_iso(finished_utc),
                "dry_run": True,
                "status": "dry_run",
                "stop_reason": dry_stop,
                "entity_ids": selected_ids,
                "universe_total": selection["universe_total"],
                "scanned_complete": selection["scanned_complete"],
                "incomplete_count": selection["incomplete_count"],
                "unscanned_count": selection["unscanned_count"],
                "cooled_down_count": selection["cooled_down_count"],
                "today_spent_micros": spent_micros,
                "daily_cap_micros": daily_cap_micros,
                "today_spent_usd": _micros_to_usd(spent_micros),
                "daily_cap_usd": _micros_to_usd(daily_cap_micros),
                "pending_deliveries": [],
                "companies": [],
            }

        companies_out: list[dict[str, Any]] = []
        executed_companies = 0
        stop_reason = "max_companies_reached"

        if spent_micros >= daily_cap_micros:
            stop_reason = "daily_budget_cap_reached"
        elif not eligible:
            stop_reason = "queue_empty"
        else:
            preparer = make_prepare(prepare_cfg)
            service_holder: list[Any] = []

            def _get_service() -> Any:
                if not service_holder:
                    if service_factory is not None:
                        service_holder.append(service_factory(root=root, config_path=config_path))
                    else:
                        service_holder.append(
                            DashboardService(
                                root=root,
                                config_path=config_path,
                                owner_factory=owner_factory,
                                execution_factory=execution_factory,
                                prepare_factory=prepare_factory,
                            )
                        )
                return service_holder[0]

            for entity_id in eligible:
                if executed_companies >= eff_max_companies:
                    stop_reason = "max_companies_reached"
                    break

                spent_micros = _today_spend()
                if spent_micros >= daily_cap_micros:
                    stop_reason = "daily_budget_cap_reached"
                    break

                remaining_seconds = eff_tick_seconds - (monotonic_fn() - started_mono)
                if remaining_seconds < eff_min_remaining:
                    stop_reason = "tick_time_budget_reached"
                    break

                company_started_mono = monotonic_fn()
                bundle_ids: list[str] = []
                company_status = "completed"
                delivered_all = False
                error_code: str | None = None
                gaps_out: list[str] = []

                try:
                    preview, apply_result = _prepare_company(
                        preparer,
                        entity_id=entity_id,
                        as_of=cutoff_date,
                        mode=mode,
                    )
                    if apply_result is None:
                        company_status = "prepare_blocked"
                        gaps_out = _safe_codes(preview.get("gaps"))
                        error_code = gaps_out[0] if gaps_out else "preparation_blocked"
                    elif apply_result.get("status") == "cached":
                        # Zero-cost cache hit: record and skip without counting
                        # against max_companies so subsequent candidates proceed.
                        company_status = "cached"
                        delivered_all = True
                    else:
                        svc = _get_service()
                        svc_config = svc.config
                        deployment = {
                            k: v
                            for k, v in svc_config.items()
                            if k not in {"execution_bundles", "import_bundles"}
                        }
                        registered = svc._register_prepared(apply_result, deployment)
                        bundle_ids = list(registered.get("bundle_ids") or [])
                        if hasattr(execution, "replace_registered_bundles"):
                            execution.replace_registered_bundles(svc.config["execution_bundles"])

                        if not bundle_ids:
                            company_status = "prepare_failed"
                            error_code = "no_prepared_bundles"
                        else:
                            timed_out = False
                            all_bundle_delivered = True
                            any_failed = False

                            for bundle_index, bundle_id in enumerate(bundle_ids):
                                rem = eff_tick_seconds - (monotonic_fn() - started_mono)
                                if rem <= 0:
                                    timed_out = True
                                    all_bundle_delivered = False
                                    break

                                exec_preview = execution.preview({"bundle_id": bundle_id})
                                if not isinstance(exec_preview, Mapping):
                                    any_failed = True
                                    all_bundle_delivered = False
                                    error_code = "execution_preview_invalid"
                                    break

                                preview_items = _work_items_from_preview(exec_preview)
                                already_all_delivered = bool(preview_items) and all(
                                    row.get("status") == "delivered" for row in preview_items
                                )
                                if already_all_delivered:
                                    continue
                                readonly_recovery = exec_preview.get("readonly_recovery") is True
                                need_start = True

                                if need_start:
                                    if not exec_preview.get("can_start"):
                                        if not readonly_recovery:
                                            any_failed = True
                                            all_bundle_delivered = False
                                            blocked = _safe_codes(exec_preview.get("blocked_reasons"))
                                            error_code = blocked[0] if blocked else "execution_not_ready"
                                            break
                                        need_start = False

                                if need_start:
                                    # Handles both paid execution and zero-cost
                                    # readonly_recovery (--seal-deliveries --recover-checkpoints).
                                    started_reply = execution.start({"bundle_id": bundle_id})
                                    run = dict((started_reply or {}).get("run") or {})
                                    run_id = run.get("run_id")

                                    while not _is_run_terminal(run):
                                        rem = eff_tick_seconds - (monotonic_fn() - started_mono)
                                        if rem <= 0:
                                            timed_out = True
                                            break
                                        sleep_fn(min(eff_poll_interval, max(0.0, rem)))
                                        run = _poll_run(
                                            execution,
                                            run_id=run_id,
                                            bundle_id=bundle_id,
                                            default=run,
                                        )

                                    if timed_out:
                                        # Gracefully pause and drain so the child exits
                                        # cleanly without a broken stdout pipe or orphaned run.
                                        if run_id and callable(getattr(execution, "control", None)):
                                            try:
                                                execution.control(run_id, "pause")
                                            except Exception:
                                                _LOGGER.debug(
                                                    "Pause control failed for %s during drain",
                                                    run_id,
                                                    exc_info=True,
                                                )
                                        drain_deadline = monotonic_fn() + eff_drain_grace
                                        while not _is_run_terminal(run):
                                            drain_rem = drain_deadline - monotonic_fn()
                                            if drain_rem <= 0:
                                                break
                                            sleep_fn(min(eff_poll_interval, max(0.0, drain_rem)))
                                            run = _poll_run(
                                                execution,
                                                run_id=run_id,
                                                bundle_id=bundle_id,
                                                default=run,
                                            )
                                        # Best-effort delivery if child finished cleanly during drain.
                                        if run.get("process_state") in {"process_exited", "observed_stopped"}:
                                            try:
                                                drained_delivery = deliver(
                                                    bundle_id,
                                                    execution=execution,
                                                    receiver=_receiver_factory,
                                                    workspace=config.get("workspace_root", ""),
                                                    diagnostic_root=state_root,
                                                )
                                                if str((drained_delivery or {}).get("status") or "") != "delivered":
                                                    all_bundle_delivered = False
                                            except Exception:
                                                all_bundle_delivered = False
                                        else:
                                            all_bundle_delivered = False
                                        if bundle_index + 1 < len(bundle_ids):
                                            all_bundle_delivered = False
                                        break

                                    final_state = run.get("process_state")
                                    exit_code = run.get("exit_code")
                                    if final_state == "needs_original_inspection":
                                        any_failed = True
                                        error_code = "needs_original_inspection"
                                        all_bundle_delivered = False
                                        break
                                    if final_state == "launch_failed":
                                        any_failed = True
                                        error_code = "launch_failed"
                                        all_bundle_delivered = False
                                        break
                                    if final_state not in {"process_exited", "observed_stopped"}:
                                        any_failed = True
                                        error_code = _safe_error_code(
                                            str(final_state or ""), "execution_state_unknown"
                                        )
                                        all_bundle_delivered = False
                                        break
                                    if (
                                        final_state == "process_exited"
                                        and isinstance(exit_code, int)
                                        and exit_code != 0
                                    ):
                                        # Best-effort deliver any paid result_ready answers
                                        # produced before the non-zero exit so nothing is stranded.
                                        try:
                                            deliver(
                                                bundle_id,
                                                execution=execution,
                                                receiver=_receiver_factory,
                                                workspace=config.get("workspace_root", ""),
                                                diagnostic_root=state_root,
                                            )
                                        except Exception:
                                            _LOGGER.debug(
                                                "Best-effort delivery after non-zero exit failed for %s",
                                                bundle_id,
                                                exc_info=True,
                                            )
                                        any_failed = True
                                        error_code = f"child_exit_{exit_code}"
                                        all_bundle_delivered = False
                                        continue

                                delivery = deliver(
                                    bundle_id,
                                    execution=execution,
                                    receiver=_receiver_factory,
                                    workspace=config.get("workspace_root", ""),
                                    diagnostic_root=state_root,
                                )
                                delivery_status = str((delivery or {}).get("status") or "pending")
                                if delivery_status != "delivered":
                                    all_bundle_delivered = False
                                    error_code = error_code or f"delivery_{_safe_error_code(delivery_status, 'incomplete')}"

                            if timed_out:
                                company_status = "timed_out"
                                delivered_all = all_bundle_delivered
                                stop_reason = "tick_time_budget_reached"
                            elif any_failed:
                                company_status = "failed"
                                delivered_all = False
                            elif all_bundle_delivered:
                                company_status = "completed"
                                delivered_all = True
                            else:
                                # Never claim completed when delivery failed/pending;
                                # mark delivery_pending so cooldown prevents infinite retry.
                                company_status = "delivery_pending"
                                delivered_all = False
                                error_code = error_code or "delivery_incomplete"
                except Exception as error:
                    _LOGGER.debug("Company background execution failed for %s", entity_id, exc_info=True)
                    company_status = "failed"
                    delivered_all = False
                    error_code = _safe_error_code(error, "company_execution_failed")

                receipt: dict[str, Any] = {
                    "entity_id": entity_id,
                    "bundle_id": bundle_ids[0] if bundle_ids else None,
                    "bundle_ids": bundle_ids,
                    "status": company_status,
                    "delivered": delivered_all,
                    "elapsed_seconds": round(max(0.0, monotonic_fn() - company_started_mono), 3),
                    "finished_at": _utc_iso(now_fn()),
                }
                if error_code:
                    receipt["error_code"] = error_code
                if gaps_out:
                    receipt["gaps"] = gaps_out
                companies_out.append(receipt)

                if company_status != "cached":
                    executed_companies += 1

                if company_status == "timed_out":
                    stop_reason = "tick_time_budget_reached"
                    break
            else:
                if executed_companies < eff_max_companies:
                    stop_reason = "queue_empty"

        final_spent_micros = _today_spend()
        finished_utc = now_fn()

        any_delivered_pending = any(item.get("delivered") is True for item in pending_deliveries)
        if not companies_out and not any_delivered_pending and stop_reason in {
            "daily_budget_cap_reached",
            "queue_empty",
            "tick_time_budget_reached",
        }:
            tick_status = stop_reason
        elif (
            companies_out
            and all(item["status"] in _HARD_FAILURE_STATUSES for item in companies_out)
            and not any_delivered_pending
        ):
            tick_status = "failed"
        elif (
            companies_out
            and all(item["status"] == "timed_out" for item in companies_out)
            and not any_delivered_pending
        ):
            tick_status = "tick_time_budget_reached"
        else:
            tick_status = "completed"

        payload: dict[str, Any] = {
            "schema_version": STATUS_SCHEMA_VERSION,
            "tick_id": tick_id,
            "started_at": _utc_iso(started_utc),
            "finished_at": _utc_iso(finished_utc),
            "status": tick_status,
            "stop_reason": stop_reason,
            "universe_id": universe_id,
            "universe_total": selection["universe_total"],
            "scanned_complete": selection["scanned_complete"],
            "incomplete_count": selection["incomplete_count"],
            "unscanned_count": selection["unscanned_count"],
            "cooled_down_count": selection["cooled_down_count"],
            "today_spent_micros": final_spent_micros,
            "daily_cap_micros": daily_cap_micros,
            "today_spent_usd": _micros_to_usd(final_spent_micros),
            "daily_cap_usd": _micros_to_usd(daily_cap_micros),
            "pending_deliveries": pending_deliveries,
            "companies": companies_out,
        }
        _persist_observability(state_root, payload)
        return payload

    if dry_run:
        return _run_body()

    state_root.mkdir(parents=True, exist_ok=True)
    lock_path = state_root / "iqs-background-worker.lock"
    try:
        with control_lock(lock_path):
            return _run_body()
    except ControlBusyError:
        spent_now = _today_spend()
        finished_utc = now_fn()
        return {
            "schema_version": STATUS_SCHEMA_VERSION,
            "tick_id": tick_id,
            "started_at": _utc_iso(started_utc),
            "finished_at": _utc_iso(finished_utc),
            "status": "already_running",
            "stop_reason": "already_running",
            "today_spent_micros": spent_now,
            "daily_cap_micros": daily_cap_micros,
            "today_spent_usd": _micros_to_usd(spent_now),
            "daily_cap_usd": _micros_to_usd(daily_cap_micros),
            "pending_deliveries": [],
            "companies": [],
        }


def read_iqs_background_status(
    dashboard_config_path: Path | str,
    *,
    daily_usd_cap: float = 2.00,
    target_questions: int = DEFAULT_TARGET_QUESTIONS,
    cooldown_days: int = 3,
    iqs_root: Path | str | None = None,
    work_db_path: Path | str | None = None,
    owner_factory: Callable[[dict[str, Any]], Any] | None = None,
    execution_factory: Callable[[dict[str, Any]], Any] | None = None,
    batch_factory: Callable[[Any, Path], Any] | None = None,
    spend_reader: Callable[..., int] | None = None,
    now_fn: Callable[[], datetime] = _utc_now,
) -> dict[str, Any]:
    """Pure read-only observability snapshot for the headless background worker."""
    daily_cap_micros = _usd_to_micros(daily_usd_cap)
    eff_target_questions = _positive_int(target_questions, "target_questions")
    eff_cooldown_days = _nonnegative_int(cooldown_days, "cooldown_days")
    root, _, config = _load_validated_config(dashboard_config_path, iqs_root=iqs_root)
    state_root = Path(config["state_root"])
    universe_id = str(config.get("universe_id") or "default")
    resolved_work_db = Path(work_db_path) if work_db_path is not None else resolve_work_db_path(config)
    reader = spend_reader or read_work_db_daily_utc_spend_micros
    observed = now_fn()

    owner_cfg, exec_cfg, _ = _build_gateway_configs(root, config)
    owner = (owner_factory or OwnerGateway)(owner_cfg)
    execution = (execution_factory or ExecutionGateway)(exec_cfg)
    batches_dir = state_root / "batches"
    if batch_factory is not None:
        batches = batch_factory(execution, batches_dir)
    elif batches_dir.is_dir():
        batches = BatchGateway(execution, batches_dir, autostart=False, diagnostic_root=state_root)
    else:
        batches = None

    cooled = cooled_down_entities(state_root, now_utc=observed, cooldown_days=eff_cooldown_days)
    selection = select_background_candidates(
        owner,
        universe_id=universe_id,
        cooled_down=cooled,
        target_questions=eff_target_questions,
    )
    spent_micros = int(reader(resolved_work_db, now_epoch=observed.timestamp()))
    active_tasks, active_batches, active_prep_jobs, active_delivery_jobs = _collect_active_work(
        execution, batches, state_root=state_root
    )
    last_tick = _read_json_if_file(state_root / "iqs-background-status.json")

    return {
        "schema_version": REPORT_SCHEMA_VERSION,
        "observed_at": _utc_iso(observed),
        "universe_id": universe_id,
        "universe_total": selection["universe_total"],
        "scanned_complete": selection["scanned_complete"],
        "incomplete_count": selection["incomplete_count"],
        "unscanned_count": selection["unscanned_count"],
        "cooled_down_count": selection["cooled_down_count"],
        "today_spent_micros": spent_micros,
        "daily_cap_micros": daily_cap_micros,
        "today_spent_usd": _micros_to_usd(spent_micros),
        "daily_cap_usd": _micros_to_usd(daily_cap_micros),
        "active_tasks": active_tasks,
        "active_batches": active_batches,
        "active_preparation_jobs": active_prep_jobs,
        "active_delivery_jobs": active_delivery_jobs,
        "last_tick": last_tick,
    }


def _xml_node(
    parent: xml_et.Element,
    name: str,
    text: str | None = None,
    **attributes: str,
) -> xml_et.Element:
    element = xml_et.SubElement(parent, f"{{{_TASK_NAMESPACE}}}{name}", attributes)
    if text is not None:
        element.text = text
    return element


def _resolve_windows_launcher(python_executable: Path | str) -> Path:
    """Resolve sibling ``pythonw.exe`` without resolving symlinks first."""
    abs_path = Path(os.path.abspath(os.fspath(python_executable)))
    if abs_path.name.lower() == "pythonw.exe":
        return abs_path
    sibling = abs_path.with_name("pythonw.exe")
    if sibling.is_file():
        return sibling
    return abs_path


def _current_windows_user_sid() -> str | None:
    if os.name != "nt":
        return None
    try:
        result = subprocess.run(
            ["whoami.exe", "/user", "/fo", "csv", "/nh"],
            capture_output=True,
            check=False,
            timeout=8,
            creationflags=_CREATE_NO_WINDOW,
        )
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode != 0 or not result.stdout:
        return None
    raw = (
        bytes(result.stdout)
        if isinstance(result.stdout, (bytes, bytearray))
        else str(result.stdout).encode("ascii", errors="ignore")
    )
    text = raw.decode("ascii", errors="ignore")
    match = _WINDOWS_SID_RE.search(text)
    return match.group(0) if match is not None else None


def render_windows_task_xml(
    *,
    script_path: Path | str,
    dashboard_config_path: Path | str,
    python_executable: Path | str,
    task_name: str = DEFAULT_WINDOWS_TASK_NAME,
    interval_minutes: int = 30,
    daily_usd_cap: float = 2.00,
    max_companies: int = 1,
    tick_seconds: float = 1200.0,
    working_directory: Path | str | None = None,
    start_boundary: str | None = None,
    user_id: str | None = None,
) -> str:
    """Render a UTF-16 Windows Task Scheduler 1.3 XML definition."""
    _positive_int(interval_minutes, "interval_minutes")
    _usd_to_micros(daily_usd_cap)
    _positive_int(max_companies, "max_companies")
    eff_tick_seconds = _positive_float(tick_seconds, "tick_seconds")
    if not isinstance(task_name, str) or not task_name.strip():
        raise ValueError("task_name must be a non-empty string")
    uri = task_name if task_name.startswith("\\") else "\\" + task_name
    launcher = _resolve_windows_launcher(python_executable)
    boundary = start_boundary or (
        datetime.now().replace(microsecond=0) + timedelta(minutes=1)
    ).isoformat()
    resolved_script = Path(os.path.abspath(os.fspath(script_path)))
    resolved_config = Path(os.path.abspath(os.fspath(dashboard_config_path)))
    work_dir = (
        Path(os.path.abspath(os.fspath(working_directory)))
        if working_directory is not None
        else REPO_ROOT.resolve()
    )
    exec_limit_minutes = max(45, math.ceil(eff_tick_seconds / 60.0) + 25)

    task = xml_et.Element(f"{{{_TASK_NAMESPACE}}}Task", {"version": "1.3"})
    registration = _xml_node(task, "RegistrationInfo")
    _xml_node(registration, "Description", _TASK_DESCRIPTION)
    _xml_node(registration, "URI", uri)

    triggers = _xml_node(task, "Triggers")
    logon = _xml_node(triggers, "LogonTrigger")
    _xml_node(logon, "Enabled", "true")
    _xml_node(logon, "Delay", "PT5M")
    if user_id:
        _xml_node(logon, "UserId", user_id)

    periodic = _xml_node(triggers, "TimeTrigger")
    repetition = _xml_node(periodic, "Repetition")
    _xml_node(repetition, "Interval", f"PT{interval_minutes}M")
    _xml_node(repetition, "StopAtDurationEnd", "false")
    _xml_node(periodic, "StartBoundary", boundary)
    _xml_node(periodic, "Enabled", "true")

    principals = _xml_node(task, "Principals")
    principal = _xml_node(principals, "Principal", id="Author")
    if user_id:
        _xml_node(principal, "UserId", user_id)
    _xml_node(principal, "LogonType", "InteractiveToken")
    _xml_node(principal, "RunLevel", "LeastPrivilege")

    settings = _xml_node(task, "Settings")
    for field_name, field_value in (
        ("MultipleInstancesPolicy", "IgnoreNew"),
        ("DisallowStartIfOnBatteries", "false"),
        ("StopIfGoingOnBatteries", "false"),
        ("StartWhenAvailable", "true"),
        ("RunOnlyIfIdle", "false"),
        ("ExecutionTimeLimit", f"PT{exec_limit_minutes}M"),
        ("Enabled", "true"),
    ):
        _xml_node(settings, field_name, field_value)

    actions = _xml_node(task, "Actions", Context="Author")
    exec_action = _xml_node(actions, "Exec")
    _xml_node(exec_action, "Command", str(launcher))
    arguments = subprocess.list2cmdline([
        "-B",
        "-X",
        "utf8",
        str(resolved_script),
        "tick",
        "--config",
        str(resolved_config),
        "--daily-usd-cap",
        f"{Decimal(str(daily_usd_cap)):f}",
        "--max-companies",
        str(max_companies),
        "--tick-seconds",
        f"{eff_tick_seconds:g}",
    ])
    _xml_node(exec_action, "Arguments", arguments)
    _xml_node(exec_action, "WorkingDirectory", str(work_dir))

    body = xml_et.tostring(task, encoding="unicode")
    return '<?xml version="1.0" encoding="UTF-16"?>\n' + body


def install_windows_task(
    *,
    script_path: Path | str,
    dashboard_config_path: Path | str,
    python_executable: Path | str,
    task_name: str = DEFAULT_WINDOWS_TASK_NAME,
    interval_minutes: int = 30,
    daily_usd_cap: float = 2.00,
    max_companies: int = 1,
    tick_seconds: float = 1200.0,
    working_directory: Path | str | None = None,
) -> dict[str, Any]:
    """Create or replace the current user's Windows Scheduled Task via ``schtasks``."""
    if os.name != "nt":
        raise RuntimeError("Windows Task Scheduler requires Windows")
    sid = _current_windows_user_sid()
    definition = render_windows_task_xml(
        script_path=script_path,
        dashboard_config_path=dashboard_config_path,
        python_executable=python_executable,
        task_name=task_name,
        interval_minutes=interval_minutes,
        daily_usd_cap=daily_usd_cap,
        max_companies=max_companies,
        tick_seconds=tick_seconds,
        working_directory=working_directory,
        user_id=sid,
    )
    with tempfile.TemporaryDirectory(prefix="iqs-bg-worker-task-") as tmp_dir:
        xml_path = Path(tmp_dir) / "task.xml"
        xml_path.write_text(definition, encoding="utf-16")
        result = subprocess.run(
            ["schtasks.exe", "/Create", "/TN", task_name, "/XML", str(xml_path), "/F"],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            timeout=20,
            creationflags=_CREATE_NO_WINDOW,
            check=False,
        )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).decode("oem", errors="replace").strip()
        raise RuntimeError(f"schtasks /Create failed (exit {result.returncode}): {detail}")
    return {
        "installed": True,
        "task_name": task_name,
        "interval_minutes": interval_minutes,
    }


def uninstall_windows_task(*, task_name: str = DEFAULT_WINDOWS_TASK_NAME) -> dict[str, Any]:
    """Delete the Windows Scheduled Task via ``schtasks``."""
    if os.name != "nt":
        raise RuntimeError("Windows Task Scheduler requires Windows")
    result = subprocess.run(
        ["schtasks.exe", "/Delete", "/TN", task_name, "/F"],
        stdin=subprocess.DEVNULL,
        capture_output=True,
        timeout=15,
        creationflags=_CREATE_NO_WINDOW,
        check=False,
    )
    if result.returncode != 0:
        detail = (result.stderr or result.stdout).decode("oem", errors="replace").strip()
        raise RuntimeError(f"schtasks /Delete failed (exit {result.returncode}): {detail}")
    return {"uninstalled": True, "task_name": task_name}


def _resolve_repo_path(path: Path) -> Path:
    if path.is_absolute() or path.exists():
        return path
    candidate = REPO_ROOT / path
    return candidate if candidate.exists() else path


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="iqs_background_worker",
        description="Headless finite single-tick background worker for InvestQuickScan",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    tick = sub.add_parser("tick", help="Run one bounded background scan tick")
    tick.add_argument("--config", type=Path, default=Path("config/dashboard.local.json"))
    tick.add_argument("--daily-usd-cap", type=float, default=2.00)
    tick.add_argument("--max-companies", type=int, default=1)
    tick.add_argument("--tick-seconds", type=float, default=1200.0)
    tick.add_argument("--min-company-remaining-seconds", type=float, default=300.0)
    tick.add_argument("--cooldown-days", type=int, default=3)
    tick.add_argument("--target-questions", type=int, default=DEFAULT_TARGET_QUESTIONS)
    tick.add_argument("--mode", choices=("quick", "full"), default="quick")
    tick.add_argument("--as-of", default=None)
    tick.add_argument("--dry-run", action="store_true")

    status = sub.add_parser("status", help="Read-only background scan queue & budget status")
    status.add_argument("--config", type=Path, default=Path("config/dashboard.local.json"))
    status.add_argument("--daily-usd-cap", type=float, default=2.00)
    status.add_argument("--cooldown-days", type=int, default=3)
    status.add_argument("--target-questions", type=int, default=DEFAULT_TARGET_QUESTIONS)

    install = sub.add_parser(
        "install-windows-task",
        help="Install (or preview) the Windows Task Scheduler job",
    )
    install.add_argument("--task-name", default=DEFAULT_WINDOWS_TASK_NAME)
    install.add_argument("--interval-minutes", type=int, default=30)
    install.add_argument("--python", type=Path, default=Path(sys.executable))
    install.add_argument("--config", type=Path, default=Path("config/dashboard.local.json"))
    install.add_argument("--daily-usd-cap", type=float, default=2.00)
    install.add_argument("--max-companies", type=int, default=1)
    install.add_argument("--tick-seconds", type=float, default=1200.0)
    install.add_argument("--print-xml-only", action="store_true")

    uninstall = sub.add_parser(
        "uninstall-windows-task",
        help="Uninstall the Windows Task Scheduler job",
    )
    uninstall.add_argument("--task-name", default=DEFAULT_WINDOWS_TASK_NAME)
    return parser


def main(
    argv: Sequence[str] | None = None,
    *,
    script_path: Path | None = None,
) -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    if hasattr(sys.stderr, "reconfigure"):
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")

    parser = _build_parser()
    args = parser.parse_args(argv)

    if args.command == "tick":
        result = run_iqs_background_tick(
            _resolve_repo_path(args.config),
            daily_usd_cap=args.daily_usd_cap,
            max_companies=args.max_companies,
            tick_seconds=args.tick_seconds,
            min_company_remaining_seconds=args.min_company_remaining_seconds,
            cooldown_days=args.cooldown_days,
            target_questions=args.target_questions,
            mode=args.mode,
            as_of=args.as_of,
            dry_run=args.dry_run,
        )
        print(json.dumps(result, ensure_ascii=False))
        return 0 if result.get("status") in CLEAN_EXIT_STATUSES else 1

    if args.command == "status":
        report = read_iqs_background_status(
            _resolve_repo_path(args.config),
            daily_usd_cap=args.daily_usd_cap,
            cooldown_days=args.cooldown_days,
            target_questions=args.target_questions,
        )
        print(json.dumps(report, ensure_ascii=False))
        return 0

    if args.command == "install-windows-task":
        resolved_script = (
            Path(script_path).resolve()
            if script_path is not None
            else (REPO_ROOT / "scripts/iqs_background_worker.py").resolve()
        )
        resolved_config = _resolve_repo_path(args.config)
        if args.print_xml_only:
            xml_text = render_windows_task_xml(
                script_path=resolved_script,
                dashboard_config_path=resolved_config,
                python_executable=args.python,
                task_name=args.task_name,
                interval_minutes=args.interval_minutes,
                daily_usd_cap=args.daily_usd_cap,
                max_companies=args.max_companies,
                tick_seconds=args.tick_seconds,
                working_directory=REPO_ROOT,
            )
            print(xml_text)
            return 0
        installed = install_windows_task(
            script_path=resolved_script,
            dashboard_config_path=resolved_config,
            python_executable=args.python,
            task_name=args.task_name,
            interval_minutes=args.interval_minutes,
            daily_usd_cap=args.daily_usd_cap,
            max_companies=args.max_companies,
            tick_seconds=args.tick_seconds,
            working_directory=REPO_ROOT,
        )
        print(json.dumps(installed, ensure_ascii=False))
        return 0

    if args.command == "uninstall-windows-task":
        removed = uninstall_windows_task(task_name=args.task_name)
        print(json.dumps(removed, ensure_ascii=False))
        return 0

    parser.error(f"unsupported command: {args.command}")
    return 2
