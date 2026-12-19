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

from ..foundation import module_contract as _module_contract
from ..foundation.api import atomic_write_json
from ..providers.model_config import load_zero_cost_models
from ..questions import api as _questions_api
from ..questions import module_registry as _module_registry
from ..questions import question_sets as _question_sets
from .dashboard_batches import BatchGateway
from .dashboard_configuration_file import DashboardConfigurationFile
from .dashboard_execution import ExecutionGateway
from .dashboard_import_delivery import deliver_scope
from .dashboard_locks import ControlBusyError, control_lock
from .dashboard_owner import OwnerGateway
from .dashboard_prepare import PrepareGateway
from .dashboard_service import DashboardService
from .iqs_queries import read_latest_entity_observations_cached
from .workbench_store import WorkbenchStore

__all__ = [
    "CLEAN_EXIT_STATUSES",
    "DEFAULT_FACTS_BATCH_SIZE",
    "DEFAULT_STAGE",
    "DEFAULT_TARGET_QUESTIONS",
    "DEFAULT_TTL_HOURS",
    "DEFAULT_WINDOWS_TASK_NAME",
    "REPORT_SCHEMA_VERSION",
    "STAGE_ORDER",
    "STATUS_SCHEMA_VERSION",
    "VALID_STAGES",
    "cooled_down_entities",
    "install_windows_task",
    "load_active_question_bank_catalog",
    "main",
    "read_exportable_delivery_scopes",
    "read_iqs_background_status",
    "read_latest_entity_observations",
    "read_owner_refresh_ttl_hours",
    "read_tick_history",
    "read_work_db_daily_utc_spend_breakdown",
    "read_work_db_daily_utc_spend_micros",
    "recently_cached_entities",
    "render_windows_task_xml",
    "resolve_min_attempt_reserve_micros",
    "resolve_observations_db_path",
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
DEFAULT_TTL_HOURS = 2160
DEFAULT_STAGE = "auto"
STAGE_ORDER = ("basic", "specialized", "facts")
VALID_STAGES = ("auto", *STAGE_ORDER)
DEFAULT_FACTS_BATCH_SIZE = 30
DEFAULT_STALE_JOB_TTL_SECONDS = 1800.0
USD_MICROS = 1_000_000

CLEAN_EXIT_STATUSES = frozenset({
    "completed",
    "partial",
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
# Split failure cooldown categories:
# - permanent entity/data blocks use full cooldown_days (default 3 days)
# - transient infra/rate-limit/timeout/config errors use short exponential backoff (5m -> 30m -> 2h)
# - delivery_pending / timed_out / daily_budget_cap_reached NEVER enter cooldown
_PERMANENT_BLOCK_STATUSES = frozenset({
    "prepare_blocked",
    "blocked",
})
_TRANSIENT_FAILURE_STATUSES = frozenset({
    "failed",
    "prepare_failed",
    "execution_failed",
})
_NON_COOLDOWN_STATUSES = frozenset({
    "delivery_pending",
    "timed_out",
    "daily_budget_cap_reached",
})
_HARD_FAILURE_STATUSES = _PERMANENT_BLOCK_STATUSES | _TRANSIENT_FAILURE_STATUSES
_TRANSIENT_BACKOFF_SECONDS: tuple[int, ...] = (300, 1800, 7200)
_PERMANENT_BLOCK_ERROR_CODES = frozenset({
    "entity_not_found",
    "entity_missing",
    "identity_unresolved",
    "no_active_security",
    "delisted",
    "security_selection_required",
    "subject_selection_required",
    "subject_authority_missing",
    "subject_not_found",
    "routing_profile_missing",
    "preparation_blocked",
    "no_questions_applicable",
})
_TRANSIENT_ERROR_HINTS = (
    "timeout",
    "timed_out",
    "rate_limit",
    "429",
    "500",
    "502",
    "503",
    "504",
    "connection",
    "network",
    "dns",
    "transport",
    "http_",
    "child_exit",
    "launch_failed",
    "needs_original_inspection",
    "config",
    "mismatch",
    "busy",
    "lock",
    "budget",
    "model_",
    "provider_",
    "execution_",
    "prepare_failed",
    "delivery_",
    "worker_error",
)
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


def resolve_min_attempt_reserve_micros(config: Mapping[str, Any]) -> int:
    """Read StockQA's per-attempt reservation floor (``budget.max_cost_per_attempt``) read-only.

    Returns ``0`` cleanly when no budget policy file is configured (e.g. synthetic tests).
    """
    admission_paths: list[Any] = []
    prepare = config.get("prepare")
    if isinstance(prepare, Mapping):
        admission_paths.append(prepare.get("admission_config"))
    execution_bundles = config.get("execution_bundles")
    if isinstance(execution_bundles, Mapping):
        for bundle in execution_bundles.values():
            if isinstance(bundle, Mapping):
                admission_paths.append(bundle.get("admission_config"))

    for raw_admission in admission_paths:
        admission = _read_json_if_file(raw_admission)
        if not admission:
            continue
        policy_path = admission.get("budget_policy_file")
        policy = _read_json_if_file(policy_path)
        if not policy:
            continue
        budget = policy.get("budget")
        if not isinstance(budget, Mapping):
            continue
        raw_max_attempt = budget.get("max_cost_per_attempt")
        if isinstance(raw_max_attempt, (int, float)) and not isinstance(raw_max_attempt, bool):
            try:
                micros = _usd_to_micros(raw_max_attempt)
            except ValueError:
                continue
            if micros > 0:
                return micros
    return 0


def _daily_budget_exhausted(
    spent_micros: int, daily_cap_micros: int, min_reserve_micros: int = 0
) -> bool:
    if spent_micros >= daily_cap_micros:
        return True
    if min_reserve_micros > 0 and spent_micros + min_reserve_micros > daily_cap_micros:
        return True
    return False


def resolve_observations_db_path(config: Mapping[str, Any]) -> Path | None:
    """Locate StockWiki's ``scan_observations.sqlite`` without creating files."""
    raw_ws = config.get("workspace_root")
    if isinstance(raw_ws, str) and raw_ws.strip():
        return Path(raw_ws.strip()) / "data" / "quick_scan" / "scan_observations.sqlite"
    return None


def read_owner_refresh_ttl_hours(
    config: Mapping[str, Any],
    *,
    default_ttl_hours: int = DEFAULT_TTL_HOURS,
) -> int:
    """Read ``ttl_hours`` from ``owner-workspace/config/quick_scan_refresh.json``."""
    _positive_int(default_ttl_hours, "default_ttl_hours")
    raw_ws = config.get("workspace_root")
    if isinstance(raw_ws, str) and raw_ws.strip():
        policy = _read_json_if_file(Path(raw_ws.strip()) / "config" / "quick_scan_refresh.json")
        if policy is not None:
            raw_ttl = policy.get("ttl_hours")
            if isinstance(raw_ttl, int) and not isinstance(raw_ttl, bool) and raw_ttl > 0:
                return raw_ttl
    return default_ttl_hours


def read_latest_entity_observations(
    obs_db_path: Path | str | None,
) -> dict[str, dict[str, dict[str, Any]]] | None:
    """Read the latest terminal observation per ``(entity_id, question_id)`` strictly read-only.

    Uses the shared mtime/WAL-cached SQL ``ROW_NUMBER()`` query helper so
    repeated reads avoid full-table Python JSON scans. Returns ``None`` cleanly
    when ``scan_observations.sqlite`` does not exist or lacks
    ``quick_scan_observation``.
    """
    return read_latest_entity_observations_cached(obs_db_path)


def _default_basic_profile() -> dict[str, Any]:
    return {
        "company_type": None,
        "industry_modules": [],
        "stage": None,
        "business_subtype": None,
        "cycle_sensitive": None,
        "overlays": [],
        "diagnostic_modules": ["dupont", "porter"],
        "investment_lenses": [],
    }


def load_active_question_bank_catalog(
    iqs_root: Path | str,
    *,
    module_package_id: str | None = None,
) -> dict[str, Any] | None:
    """Load the active immutable question bank package and precompute canonical hashes.

    Returns ``None`` cleanly when ``iqs_root`` has no published releases (e.g. a
    synthetic temporary test workspace).
    """
    root = Path(iqs_root)
    resolved_pkg = (
        module_package_id.strip()
        if isinstance(module_package_id, str) and module_package_id.strip()
        else None
    )
    if resolved_pkg is None:
        env_pkg = os.environ.get("IQS_MODULE_PACKAGE_ID", "").strip()
        resolved_pkg = env_pkg or None
    if resolved_pkg is None:
        try:
            resolved_pkg = _questions_api.resolve_default_routing_package_id(root=root)
        except Exception:
            _LOGGER.debug("Active routing package resolution unavailable under %s", root, exc_info=True)
            return None
    if not resolved_pkg:
        return None
    try:
        package, modules, release, contexts = _module_registry.load_package(resolved_pkg, root=root)
    except Exception:
        _LOGGER.debug("Failed to load active question package %s", resolved_pkg, exc_info=True)
        return None

    basic_profile = _default_basic_profile()
    basic_question_ids: list[str] = []
    basic_hashes: dict[str, tuple[str, str]] = {}
    for mod_id in ("common", "dupont", "porter"):
        mod = modules.get(mod_id)
        if not isinstance(mod, Mapping):
            continue
        for raw_q in sorted(mod.get("questions") or (), key=lambda item: str(item.get("id") or "")):
            qid = raw_q.get("id")
            if not isinstance(qid, str) or not qid:
                continue
            basic_question_ids.append(qid)
            def_sha = _module_contract.question_definition_sha256(raw_q)
            sem_sha = _question_sets.question_fingerprint(
                {**raw_q, "module_id": mod_id},
                basic_profile,
                contexts,
                package,
                release,
                "standard-1",
            )
            basic_hashes[qid] = (def_sha, sem_sha)

    fact_bank = package.get("format_resources", {}).get(_module_registry.FACT_BANK_RESOURCE)
    has_fact_bank = isinstance(fact_bank, Mapping) and bool(fact_bank.get("questions"))
    general_fact_ids: list[str] = []
    general_fact_hashes: dict[str, tuple[str, str]] = {}
    if has_fact_bank:
        general_selected = _question_sets.manifest_contract.select_fact_questions(
            fact_bank, basic_profile, "full"
        )
        for fq in general_selected:
            fid = fq.get("id")
            if not isinstance(fid, str) or not fid:
                continue
            general_fact_ids.append(fid)
            def_sha = _module_contract.question_definition_sha256(fq)
            sem_sha = _question_sets.question_fingerprint(
                fq, basic_profile, contexts, package, release, "standard-1"
            )
            general_fact_hashes[fid] = (def_sha, sem_sha)

    return {
        "module_package_id": str(package.get("package_id") or resolved_pkg),
        "module_release_id": str(release.get("release_id") or package.get("release_id") or ""),
        "package": package,
        "modules": modules,
        "release": release,
        "contexts": contexts,
        "basic_question_ids": basic_question_ids,
        "basic_hashes": basic_hashes,
        "fact_bank": fact_bank if has_fact_bank else None,
        "has_fact_bank": has_fact_bank,
        "general_fact_ids": general_fact_ids,
        "general_fact_hashes": general_fact_hashes,
    }


def _resolve_entity_profile_spec(
    entity_id: str,
    profile_id: str,
    profile_entry: Mapping[str, Any],
    catalog: Mapping[str, Any],
) -> dict[str, Any] | None:
    """Derive specialized modules, profile context, and canonical question hashes in-memory."""
    verified_facts = profile_entry.get("verified_facts")
    if not isinstance(verified_facts, list) or not verified_facts:
        return None
    modules = catalog.get("modules")
    if not isinstance(modules, Mapping):
        return None
    package = catalog["package"]
    release = catalog["release"]
    contexts = catalog["contexts"]

    company_type: str | None = None
    industry_modules: list[str] = []
    stage: str | None = None
    overlays: list[str] = []
    diagnostics: set[str] = {"dupont", "porter"}
    cycle_sensitive: bool | None = None
    cycle_position = "unknown"
    recovery_review = False
    business_subtype: str | None = None

    for fact in verified_facts:
        if not isinstance(fact, Mapping):
            continue
        mid = fact.get("module_id")
        if not isinstance(mid, str) or mid not in modules:
            continue
        conf = fact.get("confidence")
        if conf not in {"high", "medium"}:
            continue
        kind = modules[mid].get("kind")
        if kind == "types" and company_type is None:
            company_type = mid
        elif kind == "industries" and mid not in industry_modules:
            industry_modules.append(mid)
        elif kind == "stages":
            if mid == "cyclical":
                cycle_sensitive = True
                raw_pos = fact.get("cycle_position")
                if isinstance(raw_pos, str) and raw_pos:
                    cycle_position = raw_pos
            elif stage is None:
                stage = mid
        elif kind == "overlays" and mid not in overlays:
            overlays.append(mid)
        elif kind == "diagnostics":
            diagnostics.add(mid)
            if mid == "recovery":
                recovery_review = True
        if fact.get("evidence_type") == "business_cycle":
            cycle_sensitive = True
            raw_pos = fact.get("cycle_position")
            if isinstance(raw_pos, str) and raw_pos:
                cycle_position = raw_pos
        raw_sub = fact.get("business_subtype")
        if isinstance(raw_sub, str) and raw_sub.strip() and business_subtype is None:
            business_subtype = raw_sub.strip()

    industry_modules.sort()
    overlays.sort()
    # Router v2.5 only resolves specialized modules when type + stage are present
    # (and operating/pre_revenue companies also require at least one industry module).
    if company_type is None or stage is None:
        return None
    if company_type in {"operating", "pre_revenue"} and not industry_modules:
        return None

    # Mirror routing.py recovery_trigger rule (distressed / turnaround / declining / cycle downturn-trough-recovery).
    if (
        stage in {"turnaround", "declining"}
        or "distressed" in overlays
        or (cycle_sensitive and cycle_position in {"downturn", "trough", "recovery"})
    ):
        if "recovery" in modules:
            diagnostics.add("recovery")
            recovery_review = True

    profile_context = {
        "company_type": company_type,
        "industry_modules": industry_modules,
        "stage": stage,
        "business_subtype": business_subtype,
        "cycle_sensitive": cycle_sensitive,
        "recovery_review": recovery_review,
        "overlays": overlays,
        "diagnostic_modules": sorted(diagnostics),
        "investment_lenses": [],
    }
    specialized_module_ids: list[str] = [company_type, *industry_modules, stage]
    if cycle_sensitive and "cyclical" in modules and "cyclical" not in specialized_module_ids:
        specialized_module_ids.append("cyclical")
    specialized_module_ids.extend(overlays)
    for diag_id in sorted(diagnostics - {"dupont", "porter"}):
        if diag_id in modules:
            specialized_module_ids.append(diag_id)

    specialized_qids: list[str] = []
    specialized_hashes: dict[str, tuple[str, str]] = {}
    for mod_id in specialized_module_ids:
        mod = modules.get(mod_id)
        if not isinstance(mod, Mapping):
            continue
        for raw_q in sorted(mod.get("questions") or (), key=lambda item: str(item.get("id") or "")):
            qid = raw_q.get("id")
            if not isinstance(qid, str) or not qid or qid in specialized_hashes:
                continue
            specialized_qids.append(qid)
            def_sha = _module_contract.question_definition_sha256(raw_q)
            sem_sha = _question_sets.question_fingerprint(
                {**raw_q, "module_id": mod_id},
                profile_context,
                contexts,
                package,
                release,
                "standard-1",
            )
            specialized_hashes[qid] = (def_sha, sem_sha)

    fact_ids: list[str] = []
    fact_hashes: dict[str, tuple[str, str]] = {}
    fact_bank = catalog.get("fact_bank")
    if isinstance(fact_bank, Mapping) and fact_bank.get("questions"):
        selected_facts = _question_sets.manifest_contract.select_fact_questions(
            fact_bank, profile_context, "full"
        )
        for fq in selected_facts:
            fid = fq.get("id")
            if not isinstance(fid, str) or not fid:
                continue
            fact_ids.append(fid)
            def_sha = _module_contract.question_definition_sha256(fq)
            sem_sha = _question_sets.question_fingerprint(
                fq, profile_context, contexts, package, release, "standard-1"
            )
            fact_hashes[fid] = (def_sha, sem_sha)

    return {
        "entity_id": entity_id,
        "profile_id": profile_id,
        "profile_context": profile_context,
        "specialized_module_ids": specialized_module_ids,
        "specialized_question_ids": specialized_qids,
        "specialized_hashes": specialized_hashes,
        "fact_ids": fact_ids,
        "fact_hashes": fact_hashes,
    }


def _index_entity_routing_profiles(
    routing_profiles: Mapping[str, Any] | None,
) -> dict[str, tuple[str, Mapping[str, Any]]]:
    indexed: dict[str, tuple[str, Mapping[str, Any]]] = {}
    if not isinstance(routing_profiles, Mapping):
        return indexed
    for profile_id in sorted(routing_profiles):
        entry = routing_profiles[profile_id]
        if not isinstance(profile_id, str) or not profile_id.strip() or not isinstance(entry, Mapping):
            continue
        eid = entry.get("entity_id")
        if isinstance(eid, str) and eid.strip() and eid not in indexed:
            indexed[eid] = (profile_id, entry)
    return indexed


def _evaluate_question_freshness(
    question_ids: Sequence[str],
    entity_obs: Mapping[str, Mapping[str, Any]] | None,
    *,
    expected_hashes: Mapping[str, tuple[str, str]] | None,
    cutoff_utc: datetime,
) -> dict[str, Any]:
    """Classify each target question as fresh, missing, expired (>TTL), or upgraded (bank hash mismatch)."""
    obs_map = entity_obs or {}
    fresh: list[str] = []
    missing: list[str] = []
    expired: list[str] = []
    upgraded: list[str] = []
    needed: list[str] = []
    for qid in question_ids:
        obs = obs_map.get(qid)
        if obs is None:
            missing.append(qid)
            needed.append(qid)
            continue
        exp = expected_hashes.get(qid) if expected_hashes is not None else None
        if exp is not None:
            exp_def, exp_sem = exp
            obs_def = obs.get("definition_sha256")
            obs_sem = obs.get("semantic_sha256")
            if (obs_def and obs_def != exp_def) or (obs_sem and obs_sem != exp_sem):
                upgraded.append(qid)
                needed.append(qid)
                continue
        obs_dt = obs.get("observed_at")
        if not isinstance(obs_dt, datetime) or obs_dt < cutoff_utc:
            expired.append(qid)
            needed.append(qid)
            continue
        fresh.append(qid)

    if not needed:
        bucket = "complete"
    elif not fresh and not expired and not upgraded:
        bucket = "unscanned"
    elif missing:
        bucket = "incomplete"
    else:
        bucket = "stale_or_upgraded"

    return {
        "bucket": bucket,
        "fresh": fresh,
        "missing": missing,
        "expired": expired,
        "upgraded": upgraded,
        "needed": needed,
    }


def _open_readonly_sqlite(path: Path) -> sqlite3.Connection:
    uri = f"{path.resolve().as_uri()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=5.0)
    try:
        conn.execute("PRAGMA query_only = ON")
    except Exception:
        conn.close()
        raise
    return conn


_STALE_BUDGET_RECONCILE_INTERVAL_SECONDS = 30.0
_STALE_UNCERTAIN_SECONDS = 30.0
_STALE_IN_FLIGHT_SECONDS = 360.0
_STALE_ROUTE_COST_USD: dict[str, float] = {
    "deepseek-search-primary": 0.001,
}


def reconcile_stale_work_db_budget_attempts(
    work_db_path: Path | str | None,
    *,
    stockqa_root: Path | str | None = None,
    now_epoch: float | None = None,
    stale_uncertain_seconds: float = _STALE_UNCERTAIN_SECONDS,
    stale_in_flight_seconds: float = _STALE_IN_FLIGHT_SECONDS,
) -> list[dict[str, Any]]:
    """Settle timed-out outcome_uncertain or crashed in_flight rows in StockQA's work.sqlite.

    Delegates exclusively to ``QuickScanWorkStore.reconcile_stale_in_flight_attempts``
    so every settlement preserves immutable terminal audit rows and frees dead
    concurrency slots + phantom $0.25 reservations without bypassing schema triggers.
    Returns ``[]`` cleanly when ``work.sqlite`` or ``QuickScanWorkStore`` is unavailable.
    """
    if not work_db_path:
        return []
    path = Path(work_db_path)
    if not path.is_file():
        return []
    candidate_roots: list[Path] = []
    if stockqa_root:
        candidate_roots.append(Path(stockqa_root))
    for root_path in candidate_roots:
        resolved = str(root_path.resolve())
        if root_path.is_dir() and resolved not in sys.path:
            sys.path.insert(0, resolved)
    try:
        from src.utils.quick_scan_work_store import QuickScanWorkStore
    except Exception:
        _LOGGER.debug("QuickScanWorkStore unavailable for stale budget reconcile", exc_info=True)
        return []
    try:
        clock = (lambda: float(now_epoch)) if now_epoch is not None else time.time
        store = QuickScanWorkStore(path, clock=clock, create=False)
        reconcile = getattr(store, "reconcile_stale_in_flight_attempts", None)
        if not callable(reconcile):
            return []
        reconciled = reconcile(
            stale_uncertain_seconds=stale_uncertain_seconds,
            stale_in_flight_seconds=stale_in_flight_seconds,
            cost_by_route_usd=_STALE_ROUTE_COST_USD,
            default_cost_usd=0.0,
        )
        if reconciled:
            _LOGGER.info(
                "Auto-reconciled %d stale work.sqlite budget attempt(s): %s",
                len(reconciled),
                [item.get("budget_attempt_id") for item in reconciled],
            )
        return list(reconciled)
    except Exception:
        _LOGGER.warning("Failed to auto-reconcile stale budget attempts in %s", path, exc_info=True)
        return []


def _load_zero_cost_models(
    iqs_root: Path,
    config: Mapping[str, Any],
) -> frozenset[tuple[str, str]]:
    """Return ``(provider_lower, model_lower)`` pairs configured at $0/token (subscription).

    Delegates to the single shared canonical helper in ``iqs_scan.providers.model_config``.
    """
    return load_zero_cost_models(iqs_root, config)


def read_work_db_daily_utc_spend_breakdown(
    work_db_path: Path | str | None,
    *,
    now_epoch: float | None = None,
    currency: str = "USD",
    zero_cost_models: frozenset[tuple[str, str]] = frozenset(),
) -> dict[str, int]:
    """Read today's UTC settled vs reserved spend in micro-USD strictly read-only.

    - ``settled_micros`` sums only settled ``actual_cost_micros`` (matching
      ``dashboard_iqs_insights.read_background_monitor`` ``today_spent_usd`` so
      tick receipts never spike/drop backward from $0-subscription reservations).
    - ``reserved_micros`` sums all active/uncertain/unpriced ``reserved_cost_micros``
      strictly for diagnostic visibility.
    - ``reserved_payg_micros`` excludes ``zero_cost_models`` reservations
      (matching ``read_background_monitor`` ``today_reserved_usd``).
    - ``committed_payg_micros`` equals ``settled_micros + reserved_payg_micros``
      and is used for daily budget cap gating so $0-subscription models
      (e.g. MiniMax-M4, GLM-5.4) never trigger phantom ``daily_budget_cap_reached``.
    - ``committed_micros`` equals ``settled_micros + reserved_micros`` (diagnostic total).

    Fails closed (re-raising ``sqlite3.Error``) if an existing database cannot
    be opened or queried.
    """
    zeros = {
        "settled_micros": 0,
        "reserved_micros": 0,
        "reserved_payg_micros": 0,
        "committed_payg_micros": 0,
        "committed_micros": 0,
    }
    if not work_db_path:
        return zeros
    path = Path(work_db_path)
    if not path.is_file():
        return zeros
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
            return zeros
        columns = {
            row[1]
            for row in conn.execute("PRAGMA table_info(quick_scan_budget_attempt)").fetchall()
        }
        has_currency = "currency" in columns
        has_model_cols = {"provider", "model_requested"} <= columns
        has_reserved = "reserved_cost_micros" in columns
        reserved_expr = (
            f"CASE WHEN status IN ({placeholders}) THEN COALESCE(reserved_cost_micros, 0) ELSE 0 END"
            if has_reserved
            else "0"
        )
        params: list[Any] = []
        if has_reserved:
            params.extend(_RESERVED_BUDGET_STATUSES)
        params.append(utc_midnight_epoch)
        currency_clause = ""
        if has_currency and currency:
            currency_clause = " AND currency = ?"
            params.append(currency)

        if has_model_cols:
            query = (
                "SELECT provider, model_requested, "
                "COALESCE(SUM(CASE WHEN status = 'settled' THEN COALESCE(actual_cost_micros, 0) ELSE 0 END), 0), "
                f"COALESCE(SUM({reserved_expr}), 0) "
                "FROM quick_scan_budget_attempt "
                f"WHERE COALESCE(send_intent_at, created_at) >= ?{currency_clause} "
                "GROUP BY provider, model_requested"
            )
            rows = conn.execute(query, params).fetchall()
            settled_micros = 0
            reserved_micros = 0
            reserved_payg_micros = 0
            for prov_raw, mod_raw, row_settled, row_reserved in rows:
                s_val = max(0, int(row_settled or 0))
                r_val = max(0, int(row_reserved or 0))
                settled_micros += s_val
                reserved_micros += r_val
                prov_key = str(prov_raw or "").strip().lower()
                mod_key = str(mod_raw or "").strip().lower()
                if (prov_key, mod_key) not in zero_cost_models:
                    reserved_payg_micros += r_val
        else:
            query = (
                "SELECT "
                "COALESCE(SUM(CASE WHEN status = 'settled' THEN COALESCE(actual_cost_micros, 0) ELSE 0 END), 0), "
                f"COALESCE(SUM({reserved_expr}), 0) "
                "FROM quick_scan_budget_attempt "
                f"WHERE COALESCE(send_intent_at, created_at) >= ?{currency_clause}"
            )
            row = conn.execute(query, params).fetchone()
            settled_micros = max(0, int(row[0] or 0)) if row else 0
            reserved_micros = max(0, int(row[1] or 0)) if row else 0
            reserved_payg_micros = reserved_micros

    return {
        "settled_micros": settled_micros,
        "reserved_micros": reserved_micros,
        "reserved_payg_micros": reserved_payg_micros,
        "committed_payg_micros": settled_micros + reserved_payg_micros,
        "committed_micros": settled_micros + reserved_micros,
    }


def read_work_db_daily_utc_spend_micros(
    work_db_path: Path | str | None,
    *,
    now_epoch: float | None = None,
    currency: str = "USD",
    zero_cost_models: frozenset[tuple[str, str]] = frozenset(),
) -> int:
    """Read today's committed PAYG UTC spend (settled + PAYG reserved) in micro-USD strictly read-only.

    Excludes ``zero_cost_models`` reservations so $0-subscription models never
    trigger phantom daily cap exhaustion. Returns ``0`` cleanly ONLY when the
    database file does not exist or lacks ``quick_scan_budget_attempt``. Fails
    closed (re-raising ``sqlite3.Error``) if an existing database cannot be
    opened or queried, so a corrupt/locked ledger can never bypass ``daily_usd_cap``.
    """
    return read_work_db_daily_utc_spend_breakdown(
        work_db_path,
        now_epoch=now_epoch,
        currency=currency,
        zero_cost_models=zero_cost_models,
    )["committed_payg_micros"]


def read_unfinished_entity_cutoffs(
    work_db_path: Path | str | None,
    *,
    now_utc: datetime | None = None,
    ttl_hours: int = DEFAULT_TTL_HOURS,
) -> dict[str, str]:
    """Read existing unfinished work_item ``information_cutoff`` per entity strictly read-only.

    Allows cross-UTC-midnight background ticks to resume unfinished work under its
    original ``information_cutoff`` (when still within ``ttl_hours``) instead of
    colliding with ``native_question_work_unavailable``.
    """
    if not work_db_path:
        return {}
    path = Path(work_db_path)
    if not path.is_file():
        return {}
    reference = now_utc or _utc_now()
    min_cutoff_date = (reference - timedelta(hours=ttl_hours)).date().isoformat()
    today_date = reference.date().isoformat()
    conn = _open_readonly_sqlite(path)
    with contextlib.closing(conn):
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' "
                "AND name IN ('work_item', 'quick_scan_owner_refresh_binding')"
            ).fetchall()
        }
        if not {"work_item", "quick_scan_owner_refresh_binding"} <= tables:
            return {}
        rows = conn.execute(
            "SELECT w.entity_id, MAX(json_extract(o.binding_json, '$.information_cutoff')) "
            "FROM work_item w "
            "JOIN quick_scan_owner_refresh_binding o ON o.work_item_id = w.work_item_id "
            "WHERE w.status IN ('pending', 'leased', 'uncertain', 'result_ready') "
            "GROUP BY w.entity_id"
        ).fetchall()
    result: dict[str, str] = {}
    for entity_id, cutoff in rows:
        if not isinstance(entity_id, str) or not entity_id or not isinstance(cutoff, str):
            continue
        if len(cutoff) == 10 and min_cutoff_date <= cutoff <= today_date:
            result[entity_id] = cutoff
    return result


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


def _is_pid_alive(pid: int) -> bool | None:
    """Return True if process ``pid`` is alive, False if positively dead, None if indeterminate."""
    if isinstance(pid, bool) or not isinstance(pid, int) or pid <= 0:
        return None
    if os.name == "nt":
        try:
            import ctypes

            kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
            handle = kernel32.OpenProcess(0x1000, False, int(pid))
            if not handle:
                err = ctypes.get_last_error()
                if err == 5:  # ERROR_ACCESS_DENIED -> process exists
                    return True
                if err == 87:  # ERROR_INVALID_PARAMETER -> PID does not exist
                    return False
                return None
            try:
                exit_code = ctypes.c_ulong()
                ok = kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code))
                if not ok:
                    return None
                return exit_code.value == 259  # STILL_ACTIVE
            finally:
                kernel32.CloseHandle(handle)
        except Exception:
            return None
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return None


def _extract_job_entity_id(doc: Mapping[str, Any]) -> str | None:
    for candidate in (
        doc.get("entity_id"),
        doc.get("selection", {}).get("entity_id") if isinstance(doc.get("selection"), Mapping) else None,
        doc.get("request", {}).get("entity_id") if isinstance(doc.get("request"), Mapping) else None,
    ):
        if isinstance(candidate, str) and candidate.strip():
            return candidate.strip()
    return None


def _extract_job_timestamp_epoch(doc: Mapping[str, Any], fallback_mtime: float) -> float:
    for field in ("updated_at", "heartbeat_at", "started_at", "created_at"):
        raw = doc.get(field)
        if isinstance(raw, (int, float)) and not isinstance(raw, bool) and math.isfinite(raw):
            return float(raw)
        parsed = _parse_utc_timestamp(raw)
        if parsed is not None:
            return parsed.timestamp()
    return fallback_mtime


def _scan_active_job_files(
    directory: Path,
    *,
    pattern: str,
    active_states: frozenset[str],
    now_epoch: float | None = None,
    stale_ttl_seconds: float = DEFAULT_STALE_JOB_TTL_SECONDS,
) -> list[dict[str, Any]]:
    """Read-only scan for active preparation/delivery job files under ``state_root``.

    Crashed or abandoned job files auto-expire cleanly when their recorded PID
    is confirmed dead or their last-updated timestamp / file mtime exceeds
    ``stale_ttl_seconds`` (default 30 min), preventing permanent ``dashboard_busy``
    deadlocks.
    """
    if not directory.is_dir():
        return []
    ref_now = time.time() if now_epoch is None else float(now_epoch)
    found: list[dict[str, Any]] = []
    for path in sorted(directory.glob(pattern)):
        if not path.is_file():
            continue
        try:
            file_mtime = path.stat().st_mtime
        except OSError:
            continue
        try:
            doc = json.loads(path.read_text(encoding="utf-8-sig"))
        except (OSError, ValueError):
            # Auto-expire stale unreadable/corrupt job files beyond TTL; fail closed while fresh.
            if stale_ttl_seconds > 0 and (ref_now - file_mtime) > stale_ttl_seconds:
                _LOGGER.debug("Auto-expiring stale unreadable job file %s", path.name)
                continue
            found.append({"job_id": path.stem, "state": "needs_original_inspection"})
            continue
        if not isinstance(doc, Mapping):
            if stale_ttl_seconds > 0 and (ref_now - file_mtime) > stale_ttl_seconds:
                _LOGGER.debug("Auto-expiring stale malformed job file %s", path.name)
                continue
            found.append({"job_id": path.stem, "state": "needs_original_inspection"})
            continue
        state = str(doc.get("state") or "")
        if state not in active_states or doc.get("finished_at"):
            continue
        pid_raw = doc.get("pid")
        if not isinstance(pid_raw, int) or isinstance(pid_raw, bool):
            pid_raw = doc.get("owner_pid")
        if not isinstance(pid_raw, int) or isinstance(pid_raw, bool):
            pid_raw = doc.get("process_pid")
        if isinstance(pid_raw, int) and not isinstance(pid_raw, bool) and pid_raw > 0:
            if _is_pid_alive(pid_raw) is False:
                _LOGGER.info(
                    "Auto-expiring active job file %s: owner PID %d is no longer running",
                    path.name,
                    pid_raw,
                )
                continue
        job_ts = _extract_job_timestamp_epoch(doc, file_mtime)
        if stale_ttl_seconds > 0 and (ref_now - job_ts) > stale_ttl_seconds:
            _LOGGER.info(
                "Auto-expiring stale job file %s (age %.0fs > TTL %.0fs)",
                path.name,
                ref_now - job_ts,
                stale_ttl_seconds,
            )
            continue
        entry: dict[str, Any] = {
            "job_id": str(doc.get("job_id") or path.stem),
            "state": state,
        }
        entity_id = _extract_job_entity_id(doc)
        if entity_id:
            entry["entity_id"] = entity_id
        found.append(entry)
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
    now_epoch: float | None = None,
    stale_job_ttl_seconds: float = DEFAULT_STALE_JOB_TTL_SECONDS,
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
            now_epoch=now_epoch,
            stale_ttl_seconds=stale_job_ttl_seconds,
        )
        active_delivery_jobs = _scan_active_job_files(
            state_root / "delivery-jobs",
            pattern="deliveryjob_*.json",
            active_states=_ACTIVE_DELIVERY_JOB_STATES,
            now_epoch=now_epoch,
            stale_ttl_seconds=stale_job_ttl_seconds,
        )
    return active_tasks, active_batches, active_prep_jobs, active_delivery_jobs


def _partition_busy_scope(
    active_tasks: Sequence[Mapping[str, Any]],
    active_batches: Sequence[Mapping[str, Any]],
    active_prep_jobs: Sequence[Mapping[str, Any]],
    active_delivery_jobs: Sequence[Mapping[str, Any]],
) -> tuple[set[str], bool]:
    """Return ``(busy_entity_ids, has_global_busy)``.

    Active batches, indeterminate ``needs_original_inspection`` tasks/jobs, or
    unscoped tasks/jobs (missing ``entity_id``) trigger a global
    ``dashboard_busy`` yield; entity-scoped active runs only block their own
    ``entity_id`` so other companies and maintenance continue.
    """
    busy_entities: set[str] = set()
    has_global_busy = bool(active_batches)
    for item in (*active_tasks, *active_prep_jobs, *active_delivery_jobs):
        if item.get("process_state") == "needs_original_inspection" or item.get("state") == "needs_original_inspection":
            has_global_busy = True
            continue
        eid = item.get("entity_id")
        if isinstance(eid, str) and eid.strip():
            busy_entities.add(eid.strip())
        else:
            has_global_busy = True
    return busy_entities, has_global_busy


def read_tick_history(state_root: Path) -> list[dict[str, Any]]:
    """Read historical ticks from `iqs-background-runs.jsonl` plus `iqs-background-status.json`."""
    return _read_tick_history(state_root)


def _read_tick_history(state_root: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    seen_tick_ids: set[str] = set()
    runs_path = state_root / "iqs-background-runs.jsonl"
    if runs_path.is_file():
        try:
            for line in runs_path.read_text(encoding="utf-8", errors="replace").splitlines():
                stripped = line.strip()
                if not stripped:
                    continue
                try:
                    item = json.loads(stripped)
                except ValueError:
                    continue
                if isinstance(item, dict):
                    tid = item.get("tick_id")
                    if isinstance(tid, str) and tid:
                        if tid in seen_tick_ids:
                            continue
                        seen_tick_ids.add(tid)
                    records.append(item)
        except OSError:
            pass
    status_doc = _read_json_if_file(state_root / "iqs-background-status.json")
    if status_doc is not None:
        tid = status_doc.get("tick_id")
        if isinstance(tid, str) and tid and tid in seen_tick_ids:
            pass
        elif records and records[-1] == status_doc:
            pass
        else:
            records.append(status_doc)
    return records


def _classify_failure_cooldown(status: str, error_code: str | None = None) -> str:
    """Classify a company tick outcome into ``'none'``, ``'transient'``, or ``'permanent'``.

    - ``delivery_pending``, ``timed_out``, ``daily_budget_cap_reached``, and
      successes NEVER enter cooldown (``'none'``).
    - ``prepare_blocked`` / ``blocked`` (and permanent entity/data block error
      codes) use full ``cooldown_days`` (default 3 days).
    - Transient infra / rate-limit / timeout / config errors (``failed``,
      ``prepare_failed``, ``execution_failed``, etc.) use short exponential
      backoff (5m -> 30m -> 2h).
    """
    norm_status = str(status or "").strip()
    norm_code = str(error_code or "").strip().lower()
    if norm_status in _NON_COOLDOWN_STATUSES or norm_status in _SUCCESS_STATUSES:
        return "none"
    if norm_status not in _HARD_FAILURE_STATUSES:
        return "none"
    if norm_status in _PERMANENT_BLOCK_STATUSES:
        if norm_code and any(hint in norm_code for hint in _TRANSIENT_ERROR_HINTS):
            return "transient"
        return "permanent"
    # Transient failure status (failed / prepare_failed / execution_failed)
    if norm_code and norm_code in _PERMANENT_BLOCK_ERROR_CODES:
        return "permanent"
    return "transient"


def _dedup_tick_history(
    history_records: Sequence[Mapping[str, Any]],
) -> list[Mapping[str, Any]]:
    deduped: list[Mapping[str, Any]] = []
    seen_tick_ids: set[str] = set()
    for tick in history_records:
        if not isinstance(tick, Mapping):
            continue
        tid = tick.get("tick_id")
        if isinstance(tid, str) and tid:
            if tid in seen_tick_ids:
                continue
            seen_tick_ids.add(tid)
        deduped.append(tick)
    return deduped


def cooled_down_entities(
    state_root: Path,
    *,
    now_utc: datetime | None = None,
    cooldown_days: int = 3,
    stage: str | None = None,
    tick_history: Sequence[Mapping[str, Any]] | None = None,
    transient_backoff_seconds: Sequence[int] = _TRANSIENT_BACKOFF_SECONDS,
    demote_recent_hours: float | None = None,
) -> set[str]:
    """Return entity IDs currently in cooldown based on observability logs.

    - Permanent entity/data blocks (``prepare_blocked``, ``blocked``) cool down
      for ``cooldown_days`` (default 3 days).
    - Transient failures (``failed``, ``prepare_failed``, ``execution_failed``)
      use short exponential backoff (default 5m -> 30m -> 2h based on
      consecutive transient failures since the last success, capped by
      ``cooldown_days``).
    - ``delivery_pending`` / ``timed_out`` / ``daily_budget_cap_reached`` NEVER
      trigger cooldown.
    - When ``demote_recent_hours`` is set (used for ``cooldown_days == 0`` tail
      demotion), returns entities with any unresolved hard failure within the
      last ``demote_recent_hours`` hours.
    """
    _nonnegative_int(cooldown_days, "cooldown_days")
    if demote_recent_hours is None and cooldown_days == 0:
        return set()
    reference = now_utc or _utc_now()
    history_records = _dedup_tick_history(
        tick_history if tick_history is not None else _read_tick_history(state_root)
    )

    events_by_entity: dict[str, list[tuple[datetime, str, str]]] = {}
    for tick in history_records:
        tick_ts = _parse_utc_timestamp(tick.get("finished_at") or tick.get("started_at"))
        tick_stage = tick.get("active_stage") if isinstance(tick.get("active_stage"), str) else "basic"
        companies = tick.get("companies")
        if not isinstance(companies, list):
            continue
        for entry in companies:
            if not isinstance(entry, Mapping):
                continue
            entity_id = entry.get("entity_id")
            if not isinstance(entity_id, str) or not entity_id.strip():
                continue
            entry_stage = entry.get("stage") if isinstance(entry.get("stage"), str) else tick_stage
            if stage is not None and entry_stage != stage:
                continue
            entry_ts = _parse_utc_timestamp(entry.get("finished_at")) or tick_ts
            if entry_ts is None:
                continue
            status = str(entry.get("status") or "")
            error_code = entry.get("error_code") if isinstance(entry.get("error_code"), str) else None
            if status in _SUCCESS_STATUSES:
                events_by_entity.setdefault(entity_id, []).append((entry_ts, "success", ""))
            else:
                kind = _classify_failure_cooldown(status, error_code)
                if kind != "none":
                    events_by_entity.setdefault(entity_id, []).append((entry_ts, kind, error_code or ""))

    excluded: set[str] = set()
    perm_cutoff = reference - timedelta(days=cooldown_days)
    demote_cutoff = (
        reference - timedelta(hours=float(demote_recent_hours))
        if demote_recent_hours is not None
        else None
    )
    backoff_ladder = tuple(int(s) for s in transient_backoff_seconds if int(s) > 0) or _TRANSIENT_BACKOFF_SECONDS
    max_transient_secs = cooldown_days * 86400 if cooldown_days > 0 else max(backoff_ladder)

    for entity_id, events in events_by_entity.items():
        events.sort(key=lambda item: item[0])
        latest_success_ts: datetime | None = None
        for ts, kind, _ in events:
            if kind == "success":
                latest_success_ts = ts
        unresolved = [
            (ts, kind)
            for ts, kind, _ in events
            if kind != "success" and (latest_success_ts is None or ts >= latest_success_ts)
        ]
        if not unresolved:
            continue
        if demote_cutoff is not None:
            if unresolved[-1][0] >= demote_cutoff:
                excluded.add(entity_id)
            continue

        # Permanent blocks use full cooldown_days window
        perm_ts_list = [ts for ts, kind in unresolved if kind == "permanent"]
        if perm_ts_list and perm_ts_list[-1] >= perm_cutoff:
            excluded.add(entity_id)
            continue

        # Transient failures use short exponential backoff (5m -> 30m -> 2h)
        transient_ts_list = [ts for ts, kind in unresolved if kind == "transient"]
        if transient_ts_list:
            consec_count = len(transient_ts_list)
            idx = min(consec_count - 1, len(backoff_ladder) - 1)
            backoff_secs = min(backoff_ladder[idx], max_transient_secs)
            latest_transient_ts = transient_ts_list[-1]
            if (reference - latest_transient_ts) < timedelta(seconds=backoff_secs):
                excluded.add(entity_id)

    return excluded


def recently_cached_entities(
    state_root: Path,
    *,
    now_utc: datetime | None = None,
    cooldown_days: int = 3,
    stage: str | None = None,
    active_release_id: str | None = None,
    tick_history: Sequence[Mapping[str, Any]] | None = None,
) -> set[str]:
    """Return entity IDs recently confirmed all-cached so they do not starve later ticks."""
    _nonnegative_int(cooldown_days, "cooldown_days")
    if cooldown_days == 0:
        return set()
    reference = now_utc or _utc_now()
    cutoff = reference - timedelta(days=cooldown_days)

    latest_cached: dict[str, datetime] = {}
    history_records = tick_history if tick_history is not None else _read_tick_history(state_root)
    for tick in history_records:
        tick_ts = _parse_utc_timestamp(tick.get("finished_at") or tick.get("started_at"))
        tick_stage = tick.get("active_stage") if isinstance(tick.get("active_stage"), str) else "basic"
        tick_release = tick.get("module_release_id") if isinstance(tick.get("module_release_id"), str) else None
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
            entry_stage = entry.get("stage") if isinstance(entry.get("stage"), str) else tick_stage
            if stage is not None and entry_stage != stage:
                continue
            entry_release = entry.get("module_release_id") if isinstance(entry.get("module_release_id"), str) else tick_release
            if active_release_id and entry_release and entry_release != active_release_id:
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
    cooled_down_by_stage: Mapping[str, set[str] | frozenset[str]] | None = None,
    recently_cached_by_stage: Mapping[str, set[str] | frozenset[str]] | None = None,
    target_questions: int = DEFAULT_TARGET_QUESTIONS,
    stage: str = DEFAULT_STAGE,
    ttl_hours: int = DEFAULT_TTL_HOURS,
    facts_batch_size: int = DEFAULT_FACTS_BATCH_SIZE,
    now_utc: datetime | None = None,
    observations_by_entity: Mapping[str, Mapping[str, Mapping[str, Any]]] | None = None,
    question_catalog: Mapping[str, Any] | None = None,
    routing_profiles: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Deterministically rank universe entities across basic -> specialized -> facts stages.

    When ``observations_by_entity`` (read-only from ``scan_observations.sqlite``)
    and ``question_catalog`` (active published bank) are supplied, each question
    is fresh ONLY if its latest terminal observation is within ``ttl_hours`` (90
    days by default) AND its ``question_definition_sha256`` /
    ``question_semantic_sha256`` match the active bank. In ``stage="auto"``, the
    worker completes ``basic`` (36q) across all active entities first, then
    automatically progresses to ``specialized`` (routed industry/type/stage
    modules) and ``facts`` (structured ``FACT_*`` bank), while automatically
    re-queuing any entity whose answers expire (>90 days) or whose bank upgrades.
    """
    if stage not in VALID_STAGES:
        raise ValueError(f"stage must be one of {VALID_STAGES}")
    _positive_int(ttl_hours, "ttl_hours")
    _positive_int(facts_batch_size, "facts_batch_size")

    universe_reply = owner.universe_list(universe_id) or {}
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

    sorted_entity_ids = sorted(active_members)
    reference_utc = now_utc or _utc_now()
    cutoff_utc = reference_utc - timedelta(hours=ttl_hours)

    def _stage_cooled(stage_name: str) -> set[str] | frozenset[str]:
        if cooled_down_by_stage is not None:
            return cooled_down_by_stage.get(stage_name, frozenset())
        return cooled_down

    def _stage_cached(stage_name: str) -> set[str] | frozenset[str]:
        if recently_cached_by_stage is not None:
            return recently_cached_by_stage.get(stage_name, frozenset())
        return recently_cached

    # Legacy fallback when scan_observations.sqlite is absent (synthetic unit tests).
    if observations_by_entity is None or question_catalog is None:
        coverage_reply = owner.coverage() or {}
        per_entity = _extract_entity_coverage_map(
            owner,
            coverage_reply if isinstance(coverage_reply, Mapping) else {},
            default_target_questions=target_questions,
        )
        unscanned: list[str] = []
        incomplete_ranked: list[tuple[int, int, str]] = []
        remaining_by_entity: dict[str, int] = {}
        complete_ids: list[str] = []
        for entity_id in sorted_entity_ids:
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
                remaining_by_entity[entity_id] = target
            else:
                remaining = max(1, target - scored_count)
                incomplete_ranked.append((remaining, -scored_count, entity_id))
                remaining_by_entity[entity_id] = remaining

        incomplete_ranked.sort()
        incomplete = [eid for _, _, eid in incomplete_ranked]
        unscanned_set = set(unscanned)
        basic_cooled = _stage_cooled("basic")
        basic_cached = _stage_cached("basic")
        ordered_pending = [*incomplete, *unscanned]
        cooled_pending = [eid for eid in ordered_pending if eid in basic_cooled]
        eligible = [
            entity_id
            for entity_id in ordered_pending
            if entity_id not in basic_cooled and entity_id not in basic_cached
        ]
        eligible_plans = [
            {
                "entity_id": eid,
                "stage": "basic",
                "mode": None,
                "profile_id": None,
                "question_ids": None,
                "reason": "unscanned" if eid in unscanned_set else "incomplete",
                "missing_count": remaining_by_entity.get(eid, target_questions),
                "expired_count": 0,
                "upgraded_count": 0,
            }
            for eid in eligible
        ]
        basic_summary = {
            "applicable_entities": len(sorted_entity_ids),
            "complete_count": len(complete_ids),
            "unscanned_count": len(unscanned),
            "incomplete_count": len(incomplete),
            "stale_or_upgraded_count": 0,
            "cooled_down_count": len(cooled_pending),
            "eligible_count": len(eligible),
        }
        empty_stage = {
            "applicable_entities": 0,
            "complete_count": 0,
            "unscanned_count": 0,
            "incomplete_count": 0,
            "stale_or_upgraded_count": 0,
            "cooled_down_count": 0,
            "eligible_count": 0,
        }
        return {
            "universe_total": len(active_members),
            "scanned_complete": len(complete_ids),
            "incomplete_count": len(incomplete),
            "unscanned_count": len(unscanned),
            "stale_or_upgraded_count": 0,
            "cooled_down_count": len(cooled_pending),
            "eligible_entity_ids": eligible,
            "eligible_plans": eligible_plans,
            "active_stage": "basic" if eligible else "complete",
            "requested_stage": stage,
            "ttl_hours": ttl_hours,
            "module_package_id": None,
            "module_release_id": None,
            "stages": {
                "basic": basic_summary,
                "specialized": dict(empty_stage),
                "facts": dict(empty_stage),
            },
        }

    # --- Full observation-backed 90-day TTL + bank-upgrade + multi-stage planner ---
    basic_qids: list[str] = list(question_catalog.get("basic_question_ids") or ())
    basic_hashes: Mapping[str, tuple[str, str]] = question_catalog.get("basic_hashes") or {}
    has_fact_bank = bool(question_catalog.get("has_fact_bank"))
    general_fact_ids: list[str] = list(question_catalog.get("general_fact_ids") or ())
    general_fact_hashes: Mapping[str, tuple[str, str]] = question_catalog.get("general_fact_hashes") or {}

    profile_index = _index_entity_routing_profiles(routing_profiles)
    profile_specs: dict[str, dict[str, Any]] = {}
    for entity_id in sorted_entity_ids:
        pair = profile_index.get(entity_id)
        if pair is None:
            continue
        spec = _resolve_entity_profile_spec(entity_id, pair[0], pair[1], question_catalog)
        if spec is not None:
            profile_specs[entity_id] = spec

    def _build_stage_plan(stage_name: str) -> dict[str, Any]:
        stage_cooled = _stage_cooled(stage_name)
        stage_cached = _stage_cached(stage_name)
        unscanned_plans: list[dict[str, Any]] = []
        incomplete_plans: list[dict[str, Any]] = []
        stale_plans: list[dict[str, Any]] = []
        complete_count = 0
        applicable_count = 0

        for entity_id in sorted_entity_ids:
            entity_obs = observations_by_entity.get(entity_id)
            spec = profile_specs.get(entity_id)

            if stage_name == "basic":
                if not basic_qids:
                    continue
                applicable_count += 1
                ev = _evaluate_question_freshness(
                    basic_qids,
                    entity_obs,
                    expected_hashes=basic_hashes,
                    cutoff_utc=cutoff_utc,
                )
                if ev["bucket"] == "complete":
                    complete_count += 1
                    continue
                needed_ids = ev["needed"]
                # Pass full bank (question_ids=None) when all basic questions are needed,
                # and exact subset when only missing/expired/upgraded questions are needed.
                subset_ids: list[str] | None = (
                    None if len(needed_ids) == len(basic_qids) else list(needed_ids)
                )
                plan = {
                    "entity_id": entity_id,
                    "stage": "basic",
                    "mode": "quick",
                    "profile_id": None,
                    "question_ids": subset_ids,
                    "reason": ev["bucket"],
                    "fresh_count": len(ev["fresh"]),
                    "remaining_count": len(needed_ids),
                    "missing_count": len(ev["missing"]),
                    "expired_count": len(ev["expired"]),
                    "upgraded_count": len(ev["upgraded"]),
                }
            elif stage_name == "specialized":
                if spec is None or not spec["specialized_question_ids"]:
                    continue
                applicable_count += 1
                ev = _evaluate_question_freshness(
                    spec["specialized_question_ids"],
                    entity_obs,
                    expected_hashes=spec["specialized_hashes"],
                    cutoff_utc=cutoff_utc,
                )
                if ev["bucket"] == "complete":
                    complete_count += 1
                    continue
                plan = {
                    "entity_id": entity_id,
                    "stage": "specialized",
                    "mode": "full",
                    "profile_id": spec["profile_id"],
                    "question_ids": list(ev["needed"]),
                    "reason": ev["bucket"],
                    "fresh_count": len(ev["fresh"]),
                    "remaining_count": len(ev["needed"]),
                    "missing_count": len(ev["missing"]),
                    "expired_count": len(ev["expired"]),
                    "upgraded_count": len(ev["upgraded"]),
                }
            else:  # facts
                if not has_fact_bank:
                    continue
                if spec is not None and spec["fact_ids"]:
                    target_facts = spec["fact_ids"]
                    target_fact_hashes = spec["fact_hashes"]
                    fact_mode = "full"
                    fact_profile_id: str | None = spec["profile_id"]
                else:
                    target_facts = general_fact_ids
                    target_fact_hashes = general_fact_hashes
                    fact_mode = "full"
                    fact_profile_id = None
                if not target_facts:
                    continue
                applicable_count += 1
                ev = _evaluate_question_freshness(
                    target_facts,
                    entity_obs,
                    expected_hashes=target_fact_hashes,
                    cutoff_utc=cutoff_utc,
                )
                if ev["bucket"] == "complete":
                    complete_count += 1
                    continue
                # Preserve exact archived fact-bank order and chunk to bounded batch size.
                needed_set = set(ev["needed"])
                ordered_needed_facts = [fid for fid in target_facts if fid in needed_set]
                plan = {
                    "entity_id": entity_id,
                    "stage": "facts",
                    "mode": fact_mode,
                    "profile_id": fact_profile_id,
                    "question_ids": ordered_needed_facts[:facts_batch_size],
                    "reason": ev["bucket"],
                    "fresh_count": len(ev["fresh"]),
                    "remaining_count": len(ev["needed"]),
                    "missing_count": len(ev["missing"]),
                    "expired_count": len(ev["expired"]),
                    "upgraded_count": len(ev["upgraded"]),
                }

            if ev["bucket"] == "unscanned":
                unscanned_plans.append(plan)
            elif ev["bucket"] == "incomplete":
                incomplete_plans.append(plan)
            else:
                stale_plans.append(plan)

        # Finish incomplete companies nearest completion first (fewest remaining / highest
        # answered descending) before starting brand-new unscanned companies.
        incomplete_plans.sort(
            key=lambda p: (p["remaining_count"], -p["fresh_count"], p["entity_id"])
        )
        ordered_plans = [*incomplete_plans, *unscanned_plans, *stale_plans]
        cooled_pending = [p["entity_id"] for p in ordered_plans if p["entity_id"] in stage_cooled]
        eligible_plans = [
            p
            for p in ordered_plans
            if p["entity_id"] not in stage_cooled and p["entity_id"] not in stage_cached
        ]
        return {
            "summary": {
                "applicable_entities": applicable_count,
                "complete_count": complete_count,
                "unscanned_count": len(unscanned_plans),
                "incomplete_count": len(incomplete_plans),
                "stale_or_upgraded_count": len(stale_plans),
                "cooled_down_count": len(cooled_pending),
                "eligible_count": len(eligible_plans),
            },
            "eligible_plans": eligible_plans,
        }

    stage_results = {name: _build_stage_plan(name) for name in STAGE_ORDER}
    if stage == "auto":
        active_stage = "complete"
        chosen_plans: list[dict[str, Any]] = []
        for candidate_stage in STAGE_ORDER:
            if stage_results[candidate_stage]["eligible_plans"]:
                active_stage = candidate_stage
                chosen_plans = stage_results[candidate_stage]["eligible_plans"]
                break
        primary_summary = (
            stage_results[active_stage]["summary"]
            if active_stage in stage_results
            else stage_results["basic"]["summary"]
        )
    else:
        active_stage = stage
        chosen_plans = stage_results[stage]["eligible_plans"]
        primary_summary = stage_results[stage]["summary"]

    return {
        "universe_total": len(active_members),
        "scanned_complete": primary_summary["complete_count"],
        "incomplete_count": primary_summary["incomplete_count"],
        "unscanned_count": primary_summary["unscanned_count"],
        "stale_or_upgraded_count": primary_summary["stale_or_upgraded_count"],
        "cooled_down_count": primary_summary["cooled_down_count"],
        "eligible_entity_ids": [p["entity_id"] for p in chosen_plans],
        "eligible_plans": chosen_plans,
        "active_stage": active_stage,
        "requested_stage": stage,
        "ttl_hours": ttl_hours,
        "module_package_id": question_catalog.get("module_package_id"),
        "module_release_id": question_catalog.get("module_release_id"),
        "stages": {name: stage_results[name]["summary"] for name in STAGE_ORDER},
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
    skip_entities: frozenset[str] | set[str] = frozenset(),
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
        entity_id = bundle.get("entity_id")
        if isinstance(entity_id, str) and entity_id in skip_entities:
            continue
        if exportable_scopes is not None and not _bundle_matches_exportable_scopes(
            bundle, exportable_scopes
        ):
            continue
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


def _persist_observability(
    state_root: Path,
    payload: Mapping[str, Any],
    *,
    cooldown_days: int = 3,
) -> None:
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
    try:
        WorkbenchStore(state_root).record_tick_outcomes(
            payload,
            classify_fn=_classify_failure_cooldown,
            cooldown_days=cooldown_days,
            transient_backoff_seconds=_TRANSIENT_BACKOFF_SECONDS,
        )
    except Exception:
        _LOGGER.debug("Optional workbench.sqlite tick mirror skipped", exc_info=True)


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
    profile_id: str | None = None,
    question_ids: Sequence[str] | None = None,
) -> tuple[dict[str, Any], dict[str, Any] | None]:
    request: dict[str, Any] = {"entity_id": entity_id, "as_of": as_of, "mode": mode}
    if isinstance(profile_id, str) and profile_id.strip():
        request["profile_id"] = profile_id.strip()
    if question_ids:
        request["question_ids"] = list(question_ids)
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
    raw_state = config.get("state_root")
    if isinstance(raw_state, str) and raw_state.strip():
        state_dir = Path(raw_state.strip())
        if state_dir.is_dir():
            try:
                store = WorkbenchStore(state_dir)
                if store.exists():
                    db_bundles = store.list_bundles()
                    if db_bundles:
                        merged = dict(config.get("execution_bundles") or {})
                        merged.update(db_bundles)
                        config["execution_bundles"] = merged
            except Exception:
                _LOGGER.debug("Skipping workbench.sqlite bundle merge in worker", exc_info=True)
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
    max_concurrent_companies: int = 1,
    tick_seconds: float = 1200.0,
    min_company_remaining_seconds: float = 300.0,
    cooldown_days: int = 3,
    dry_run: bool = False,
    mode: str = "quick",
    stage: str = DEFAULT_STAGE,
    ttl_hours: int | None = None,
    facts_batch_size: int = DEFAULT_FACTS_BATCH_SIZE,
    as_of: str | None = None,
    target_questions: int = DEFAULT_TARGET_QUESTIONS,
    poll_interval_seconds: float = 2.0,
    drain_grace_seconds: float = 60.0,
    stale_job_ttl_seconds: float = DEFAULT_STALE_JOB_TTL_SECONDS,
    iqs_root: Path | str | None = None,
    work_db_path: Path | str | None = None,
    observations_db_path: Path | str | None = None,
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
    eff_max_concurrent = _positive_int(max_concurrent_companies, "max_concurrent_companies")
    eff_tick_seconds = _positive_float(tick_seconds, "tick_seconds")
    eff_min_remaining = _nonnegative_float(
        min_company_remaining_seconds, "min_company_remaining_seconds"
    )
    eff_cooldown_days = _nonnegative_int(cooldown_days, "cooldown_days")
    eff_poll_interval = _positive_float(poll_interval_seconds, "poll_interval_seconds")
    eff_drain_grace = _nonnegative_float(drain_grace_seconds, "drain_grace_seconds")
    eff_stale_job_ttl = _nonnegative_float(stale_job_ttl_seconds, "stale_job_ttl_seconds")
    eff_target_questions = _positive_int(target_questions, "target_questions")
    eff_facts_batch_size = _positive_int(facts_batch_size, "facts_batch_size")
    if mode not in {"quick", "full"}:
        raise ValueError("mode must be 'quick' or 'full'")
    if stage not in VALID_STAGES:
        raise ValueError(f"stage must be one of {VALID_STAGES}")

    root, config_path, config = _load_validated_config(dashboard_config_path, iqs_root=iqs_root)
    state_root = Path(config["state_root"])
    universe_id = str(config.get("universe_id") or "default")
    resolved_work_db = Path(work_db_path) if work_db_path is not None else resolve_work_db_path(config)
    min_reserve_micros = resolve_min_attempt_reserve_micros(config)
    resolved_obs_db = (
        Path(observations_db_path)
        if observations_db_path is not None
        else resolve_observations_db_path(config)
    )
    eff_ttl_hours = (
        read_owner_refresh_ttl_hours(config)
        if ttl_hours is None
        else _positive_int(ttl_hours, "ttl_hours")
    )
    prepare_section = config.get("prepare") if isinstance(config.get("prepare"), Mapping) else {}
    routing_profiles = (
        prepare_section.get("routing_profiles")
        if isinstance(prepare_section.get("routing_profiles"), Mapping)
        else None
    )
    configured_pkg = (
        prepare_section.get("module_package_id")
        if isinstance(prepare_section.get("module_package_id"), str)
        else None
    )
    zero_cost_models = _load_zero_cost_models(root, config)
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

    def _today_spend_breakdown() -> dict[str, int]:
        if spend_reader is not None:
            val = int(spend_reader(resolved_work_db, now_epoch=now_fn().timestamp()))
            return {
                "settled_micros": val,
                "reserved_micros": 0,
                "reserved_payg_micros": 0,
                "committed_payg_micros": val,
                "committed_micros": val,
            }
        return read_work_db_daily_utc_spend_breakdown(
            resolved_work_db,
            now_epoch=now_fn().timestamp(),
            zero_cost_models=zero_cost_models,
        )

    def _today_spend() -> int:
        # Gate daily budget strictly on settled + PAYG reservations so $0-subscription
        # models (MiniMax-M4, GLM-5.4) never trigger phantom daily_budget_cap_reached.
        return _today_spend_breakdown()["committed_payg_micros"]

    def _run_body() -> dict[str, Any]:
        owner = make_owner(owner_cfg)
        execution = make_execution(exec_cfg)
        batches = _make_batch(execution)

        # Step A.0: ALWAYS run zero-cost maintenance (reconcile stale timed-out
        # outcome_uncertain / crashed in_flight rows) even if another entity has
        # an active run so dead concurrency slots and phantom reservations clear.
        reconciled_stale_budget: list[dict[str, Any]] = []
        last_stale_reconcile_mono = monotonic_fn()
        if not dry_run:
            reconciled_stale_budget.extend(
                reconcile_stale_work_db_budget_attempts(
                    resolved_work_db,
                    stockqa_root=config.get("stockqa_root"),
                    now_epoch=now_fn().timestamp(),
                )
            )

        active_tasks: list[dict[str, Any]] = []
        active_batches: list[dict[str, Any]] = []
        active_prep_jobs: list[dict[str, Any]] = []
        active_delivery_jobs: list[dict[str, Any]] = []
        busy_entities: set[str] = set()
        has_global_busy = False
        if not dry_run:
            active_tasks, active_batches, active_prep_jobs, active_delivery_jobs = _collect_active_work(
                execution,
                batches,
                state_root=state_root,
                now_epoch=now_fn().timestamp(),
                stale_job_ttl_seconds=eff_stale_job_ttl,
            )
            busy_entities, has_global_busy = _partition_busy_scope(
                active_tasks, active_batches, active_prep_jobs, active_delivery_jobs
            )

        # Step A: ALWAYS deliver finished undelivered bundles (zero LLM cost,
        # O(1) SQLite pre-filter), skipping only entities with an active run.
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
                skip_entities=busy_entities,
            )

        if not dry_run and has_global_busy:
            spend_now = _today_spend_breakdown()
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
                "today_spent_micros": spend_now["settled_micros"],
                "today_reserved_micros": spend_now["reserved_payg_micros"],
                "daily_cap_micros": daily_cap_micros,
                "today_spent_usd": _micros_to_usd(spend_now["settled_micros"]),
                "today_reserved_usd": _micros_to_usd(spend_now["reserved_payg_micros"]),
                "daily_cap_usd": _micros_to_usd(daily_cap_micros),
                "pending_deliveries": pending_deliveries,
                "companies": [],
            }

        # Step B: Daily UTC USD budget gate (fails closed on corrupt/unreadable work.sqlite).
        initial_spend = _today_spend_breakdown()
        spent_micros = initial_spend["committed_payg_micros"]
        observations_by_entity = read_latest_entity_observations(resolved_obs_db)
        question_catalog = (
            load_active_question_bank_catalog(root, module_package_id=configured_pkg)
            if observations_by_entity is not None
            else None
        )
        active_release_id = (
            question_catalog.get("module_release_id")
            if isinstance(question_catalog, Mapping)
            else None
        )
        # Pre-load tick history ONCE per tick (eliminating 6-7x JSONL re-reads).
        tick_history = _read_tick_history(state_root)
        cooled_by_stage = {
            stage_name: cooled_down_entities(
                state_root,
                now_utc=started_utc,
                cooldown_days=eff_cooldown_days,
                stage=stage_name,
                tick_history=tick_history,
            )
            for stage_name in STAGE_ORDER
        }
        cached_by_stage = {
            stage_name: recently_cached_entities(
                state_root,
                now_utc=started_utc,
                cooldown_days=eff_cooldown_days,
                stage=stage_name,
                active_release_id=active_release_id,
                tick_history=tick_history,
            )
            for stage_name in STAGE_ORDER
        }

        # Step C: Deterministic multi-stage candidate selection (read-only, zero LLM calls).
        selection = select_background_candidates(
            owner,
            universe_id=universe_id,
            cooled_down_by_stage=cooled_by_stage,
            recently_cached_by_stage=cached_by_stage,
            target_questions=eff_target_questions,
            stage=stage,
            ttl_hours=eff_ttl_hours,
            facts_batch_size=eff_facts_batch_size,
            now_utc=started_utc,
            observations_by_entity=observations_by_entity,
            question_catalog=question_catalog,
            routing_profiles=routing_profiles,
        )
        all_eligible_plans = list(selection["eligible_plans"])
        if busy_entities:
            eligible_plans = [p for p in all_eligible_plans if p["entity_id"] not in busy_entities]
            if not dry_run and not eligible_plans and all_eligible_plans and not any(
                item.get("delivered") is True for item in pending_deliveries
            ):
                spend_now = _today_spend_breakdown()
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
                    "busy_entities": sorted(busy_entities),
                    "today_spent_micros": spend_now["settled_micros"],
                    "today_reserved_micros": spend_now["reserved_payg_micros"],
                    "daily_cap_micros": daily_cap_micros,
                    "today_spent_usd": _micros_to_usd(spend_now["settled_micros"]),
                    "today_reserved_usd": _micros_to_usd(spend_now["reserved_payg_micros"]),
                    "daily_cap_usd": _micros_to_usd(daily_cap_micros),
                    "pending_deliveries": pending_deliveries,
                    "companies": [],
                }
        else:
            eligible_plans = all_eligible_plans
        if eff_cooldown_days == 0 and eligible_plans:
            recently_failed = cooled_down_entities(
                state_root,
                now_utc=started_utc,
                cooldown_days=1,
                stage=selection["active_stage"],
                tick_history=tick_history,
                demote_recent_hours=24.0,
            )
            if recently_failed:
                eligible_plans = [
                    p for p in eligible_plans if p["entity_id"] not in recently_failed
                ] + [
                    p for p in eligible_plans if p["entity_id"] in recently_failed
                ]
        unfinished_cutoffs = (
            read_unfinished_entity_cutoffs(
                resolved_work_db, now_utc=started_utc, ttl_hours=eff_ttl_hours
            )
            if as_of is None
            else {}
        )

        if dry_run:
            selected_plans = eligible_plans[:eff_max_companies]
            selected_ids = [p["entity_id"] for p in selected_plans]
            if _daily_budget_exhausted(spent_micros, daily_cap_micros, min_reserve_micros):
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
                "active_stage": selection["active_stage"],
                "requested_stage": selection["requested_stage"],
                "ttl_hours": selection["ttl_hours"],
                "module_package_id": selection["module_package_id"],
                "module_release_id": selection["module_release_id"],
                "entity_ids": selected_ids,
                "selected_plans": [
                    {
                        "entity_id": p["entity_id"],
                        "stage": p["stage"],
                        "mode": p["mode"] or mode,
                        "profile_id": p["profile_id"],
                        "reason": p["reason"],
                        "requested_question_count": (
                            len(p["question_ids"]) if p["question_ids"] is not None else None
                        ),
                        "missing_count": p["missing_count"],
                        "expired_count": p["expired_count"],
                        "upgraded_count": p["upgraded_count"],
                    }
                    for p in selected_plans
                ],
                "universe_total": selection["universe_total"],
                "scanned_complete": selection["scanned_complete"],
                "incomplete_count": selection["incomplete_count"],
                "unscanned_count": selection["unscanned_count"],
                "stale_or_upgraded_count": selection["stale_or_upgraded_count"],
                "cooled_down_count": selection["cooled_down_count"],
                "stages": selection["stages"],
                "today_spent_micros": initial_spend["settled_micros"],
                "today_reserved_micros": initial_spend["reserved_payg_micros"],
                "daily_cap_micros": daily_cap_micros,
                "today_spent_usd": _micros_to_usd(initial_spend["settled_micros"]),
                "today_reserved_usd": _micros_to_usd(initial_spend["reserved_payg_micros"]),
                "daily_cap_usd": _micros_to_usd(daily_cap_micros),
                "pending_deliveries": [],
                "companies": [],
            }

        companies_out: list[dict[str, Any]] = []
        executed_companies = 0
        stop_reason = "max_companies_reached"

        if _daily_budget_exhausted(spent_micros, daily_cap_micros, min_reserve_micros):
            stop_reason = "daily_budget_cap_reached"
        elif not eligible_plans:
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

            def _make_receipt(
                *,
                plan: Mapping[str, Any],
                company_started_mono: float,
                bundle_ids: list[str],
                company_status: str,
                delivered_all: bool,
                error_code: str | None = None,
                gaps_out: list[str] | None = None,
            ) -> dict[str, Any]:
                plan_question_ids = plan["question_ids"]
                rec: dict[str, Any] = {
                    "entity_id": plan["entity_id"],
                    "stage": plan["stage"],
                    "mode": plan["mode"] or mode,
                    "profile_id": plan["profile_id"],
                    "reason": plan["reason"],
                    "requested_question_count": (
                        len(plan_question_ids) if plan_question_ids is not None else None
                    ),
                    "module_release_id": active_release_id,
                    "bundle_id": bundle_ids[0] if bundle_ids else None,
                    "bundle_ids": list(bundle_ids),
                    "status": company_status,
                    "delivered": delivered_all,
                    "elapsed_seconds": round(max(0.0, monotonic_fn() - company_started_mono), 3),
                    "finished_at": _utc_iso(now_fn()),
                }
                if error_code:
                    rec["error_code"] = error_code
                if gaps_out:
                    rec["gaps"] = list(gaps_out)
                return rec

            def _deliver_bundle(slot: dict[str, Any], bundle_id: str) -> None:
                delivery = deliver(
                    bundle_id,
                    execution=execution,
                    receiver=_receiver_factory,
                    workspace=config.get("workspace_root", ""),
                    diagnostic_root=state_root,
                )
                delivery_status = str((delivery or {}).get("status") or "pending")
                if delivery_status != "delivered":
                    slot["all_bundle_delivered"] = False
                    slot["error_code"] = slot["error_code"] or (
                        f"delivery_{_safe_error_code(delivery_status, 'incomplete')}"
                    )

            def _handle_terminal_run(slot: dict[str, Any]) -> bool:
                """Process a terminal child run. Returns True if the slot should advance to its next bundle."""
                run = slot["run"]
                bundle_id = slot["current_bundle_id"]
                final_state = run.get("process_state")
                exit_code = run.get("exit_code")
                if final_state == "needs_original_inspection":
                    slot["any_failed"] = True
                    slot["error_code"] = "needs_original_inspection"
                    slot["all_bundle_delivered"] = False
                    return False
                if final_state == "launch_failed":
                    slot["any_failed"] = True
                    slot["error_code"] = "launch_failed"
                    slot["all_bundle_delivered"] = False
                    return False
                if final_state not in {"process_exited", "observed_stopped"}:
                    slot["any_failed"] = True
                    slot["error_code"] = _safe_error_code(
                        str(final_state or ""), "execution_state_unknown"
                    )
                    slot["all_bundle_delivered"] = False
                    return False
                if (
                    final_state == "process_exited"
                    and isinstance(exit_code, int)
                    and exit_code != 0
                ):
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
                    if _daily_budget_exhausted(
                        _today_spend(), daily_cap_micros, min_reserve_micros
                    ):
                        slot["budget_exhausted"] = True
                        slot["error_code"] = "daily_budget_cap_reached"
                        slot["all_bundle_delivered"] = False
                        return False
                    slot["any_failed"] = True
                    slot["error_code"] = f"child_exit_{exit_code}"
                    slot["all_bundle_delivered"] = False
                    slot["bundle_index"] += 1
                    return True

                _deliver_bundle(slot, bundle_id)
                slot["bundle_index"] += 1
                return True

            def _advance_slot_bundles(slot: dict[str, Any]) -> bool:
                """Advance through bundles until one is actively running or the company finishes."""
                bundle_ids = slot["bundle_ids"]
                while slot["bundle_index"] < len(bundle_ids):
                    bundle_id = bundle_ids[slot["bundle_index"]]
                    rem = eff_tick_seconds - (monotonic_fn() - started_mono)
                    if rem <= 0:
                        slot["timed_out"] = True
                        slot["all_bundle_delivered"] = False
                        return False

                    try:
                        exec_preview = execution.preview({"bundle_id": bundle_id})
                        if not isinstance(exec_preview, Mapping):
                            slot["any_failed"] = True
                            slot["all_bundle_delivered"] = False
                            slot["error_code"] = "execution_preview_invalid"
                            return False

                        preview_items = _work_items_from_preview(exec_preview)
                        already_all_delivered = bool(preview_items) and all(
                            row.get("status") == "delivered" for row in preview_items
                        )
                        if already_all_delivered:
                            slot["bundle_index"] += 1
                            continue
                        readonly_recovery = exec_preview.get("readonly_recovery") is True
                        need_start = True

                        if not exec_preview.get("can_start"):
                            if not readonly_recovery:
                                slot["any_failed"] = True
                                slot["all_bundle_delivered"] = False
                                blocked = _safe_codes(exec_preview.get("blocked_reasons"))
                                slot["error_code"] = blocked[0] if blocked else "execution_not_ready"
                                return False
                            need_start = False

                        if need_start:
                            if isinstance(execution, ExecutionGateway):
                                started_reply = execution.start(
                                    {"bundle_id": bundle_id},
                                    _preview=dict(exec_preview),
                                )
                            else:
                                started_reply = execution.start({"bundle_id": bundle_id})
                            run = dict((started_reply or {}).get("run") or {})
                            slot["current_bundle_id"] = bundle_id
                            slot["run"] = run
                            slot["run_id"] = run.get("run_id")
                            if not _is_run_terminal(run):
                                return True
                            if not _handle_terminal_run(slot):
                                return False
                            continue

                        _deliver_bundle(slot, bundle_id)
                        slot["bundle_index"] += 1
                    except Exception as error:
                        _LOGGER.debug(
                            "Company background execution failed for %s",
                            slot["plan"]["entity_id"],
                            exc_info=True,
                        )
                        slot["any_failed"] = True
                        slot["all_bundle_delivered"] = False
                        slot["error_code"] = _safe_error_code(error, "company_execution_failed")
                        return False
                return False

            def _finalize_slot(slot: dict[str, Any]) -> str:
                if slot["timed_out"]:
                    company_status = "timed_out"
                    delivered_all = slot["all_bundle_delivered"]
                elif slot["budget_exhausted"]:
                    company_status = "daily_budget_cap_reached"
                    delivered_all = False
                elif slot["any_failed"]:
                    company_status = "failed"
                    delivered_all = False
                elif slot["all_bundle_delivered"]:
                    company_status = "completed"
                    delivered_all = True
                else:
                    company_status = "delivery_pending"
                    delivered_all = False
                    slot["error_code"] = slot["error_code"] or "delivery_incomplete"

                companies_out.append(
                    _make_receipt(
                        plan=slot["plan"],
                        company_started_mono=slot["started_mono"],
                        bundle_ids=slot["bundle_ids"],
                        company_status=company_status,
                        delivered_all=delivered_all,
                        error_code=slot["error_code"],
                    )
                )
                return company_status

            active_slots: list[dict[str, Any]] = []
            plan_index = 0
            stop_new_launches = False
            prepare_failures = 0
            max_prepare_failures = max(15, eff_max_companies * 3)

            def _fill_slots() -> None:
                nonlocal executed_companies, plan_index, stop_new_launches, stop_reason, prepare_failures
                while (
                    not stop_new_launches
                    and len(active_slots) < eff_max_concurrent
                    and plan_index < len(eligible_plans)
                ):
                    if executed_companies >= eff_max_companies:
                        stop_reason = "max_companies_reached"
                        stop_new_launches = True
                        break
                    if prepare_failures >= max_prepare_failures:
                        stop_reason = "prepare_failures_limit_reached"
                        stop_new_launches = True
                        break

                    spent_now = _today_spend()
                    if _daily_budget_exhausted(spent_now, daily_cap_micros, min_reserve_micros):
                        stop_reason = "daily_budget_cap_reached"
                        stop_new_launches = True
                        break

                    remaining_seconds = eff_tick_seconds - (monotonic_fn() - started_mono)
                    if remaining_seconds <= 0 or remaining_seconds < eff_min_remaining:
                        stop_reason = "tick_time_budget_reached"
                        stop_new_launches = True
                        break

                    plan = eligible_plans[plan_index]
                    plan_index += 1
                    entity_id = plan["entity_id"]
                    plan_mode = plan["mode"] or mode
                    plan_profile_id = plan["profile_id"]
                    plan_question_ids = plan["question_ids"]
                    entity_as_of = unfinished_cutoffs.get(entity_id) or cutoff_date
                    company_started_mono = monotonic_fn()
                    bundle_ids: list[str] = []

                    try:
                        preview, apply_result = _prepare_company(
                            preparer,
                            entity_id=entity_id,
                            as_of=entity_as_of,
                            mode=plan_mode,
                            profile_id=plan_profile_id,
                            question_ids=plan_question_ids,
                        )
                        if apply_result is None:
                            gaps_out = _safe_codes(preview.get("gaps"))
                            err = gaps_out[0] if gaps_out else "preparation_blocked"
                            companies_out.append(
                                _make_receipt(
                                    plan=plan,
                                    company_started_mono=company_started_mono,
                                    bundle_ids=[],
                                    company_status="prepare_blocked",
                                    delivered_all=False,
                                    error_code=err,
                                    gaps_out=gaps_out,
                                )
                            )
                            prepare_failures += 1
                            continue
                        if apply_result.get("status") == "cached":
                            companies_out.append(
                                _make_receipt(
                                    plan=plan,
                                    company_started_mono=company_started_mono,
                                    bundle_ids=[],
                                    company_status="cached",
                                    delivered_all=True,
                                )
                            )
                            continue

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
                            companies_out.append(
                                _make_receipt(
                                    plan=plan,
                                    company_started_mono=company_started_mono,
                                    bundle_ids=[],
                                    company_status="prepare_failed",
                                    delivered_all=False,
                                    error_code="no_prepared_bundles",
                                )
                            )
                            prepare_failures += 1
                            continue
                    except Exception as error:
                        _LOGGER.debug(
                            "Company background preparation failed for %s",
                            entity_id,
                            exc_info=True,
                        )
                        companies_out.append(
                            _make_receipt(
                                plan=plan,
                                company_started_mono=company_started_mono,
                                bundle_ids=bundle_ids,
                                company_status="failed",
                                delivered_all=False,
                                error_code=_safe_error_code(error, "company_execution_failed"),
                            )
                        )
                        prepare_failures += 1
                        continue

                    executed_companies += 1
                    slot: dict[str, Any] = {
                        "plan": plan,
                        "started_mono": company_started_mono,
                        "bundle_ids": bundle_ids,
                        "bundle_index": 0,
                        "current_bundle_id": None,
                        "run": None,
                        "run_id": None,
                        "timed_out": False,
                        "budget_exhausted": False,
                        "all_bundle_delivered": True,
                        "any_failed": False,
                        "error_code": None,
                    }
                    if _advance_slot_bundles(slot):
                        active_slots.append(slot)
                    else:
                        final_status = _finalize_slot(slot)
                        if final_status == "timed_out":
                            stop_reason = "tick_time_budget_reached"
                            stop_new_launches = True
                        elif final_status == "daily_budget_cap_reached":
                            stop_reason = "daily_budget_cap_reached"
                            stop_new_launches = True

            _fill_slots()
            while active_slots:
                rem = eff_tick_seconds - (monotonic_fn() - started_mono)
                if rem <= 0:
                    for slot in active_slots:
                        run_id = slot.get("run_id")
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
                    while any(not _is_run_terminal(slot["run"]) for slot in active_slots):
                        drain_rem = drain_deadline - monotonic_fn()
                        if drain_rem <= 0:
                            break
                        sleep_fn(min(eff_poll_interval, max(0.0, drain_rem)))
                        for slot in active_slots:
                            if not _is_run_terminal(slot["run"]):
                                slot["run"] = _poll_run(
                                    execution,
                                    run_id=slot["run_id"],
                                    bundle_id=slot["current_bundle_id"],
                                    default=slot["run"],
                                )
                    for slot in active_slots:
                        slot["timed_out"] = True
                        if slot["run"].get("process_state") in {"process_exited", "observed_stopped"}:
                            try:
                                drained_delivery = deliver(
                                    slot["current_bundle_id"],
                                    execution=execution,
                                    receiver=_receiver_factory,
                                    workspace=config.get("workspace_root", ""),
                                    diagnostic_root=state_root,
                                )
                                if str((drained_delivery or {}).get("status") or "") != "delivered":
                                    slot["all_bundle_delivered"] = False
                            except Exception:
                                slot["all_bundle_delivered"] = False
                        else:
                            slot["all_bundle_delivered"] = False
                        if slot["bundle_index"] + 1 < len(slot["bundle_ids"]):
                            slot["all_bundle_delivered"] = False
                        _finalize_slot(slot)
                    active_slots.clear()
                    stop_reason = "tick_time_budget_reached"
                    stop_new_launches = True
                    break

                sleep_fn(min(eff_poll_interval, max(0.0, rem)))
                now_poll_mono = monotonic_fn()
                if (
                    not dry_run
                    and now_poll_mono - last_stale_reconcile_mono
                    >= _STALE_BUDGET_RECONCILE_INTERVAL_SECONDS
                ):
                    last_stale_reconcile_mono = now_poll_mono
                    reconciled_stale_budget.extend(
                        reconcile_stale_work_db_budget_attempts(
                            resolved_work_db,
                            stockqa_root=config.get("stockqa_root"),
                            now_epoch=now_fn().timestamp(),
                        )
                    )
                next_active: list[dict[str, Any]] = []
                for slot in active_slots:
                    slot["run"] = _poll_run(
                        execution,
                        run_id=slot["run_id"],
                        bundle_id=slot["current_bundle_id"],
                        default=slot["run"],
                    )
                    if not _is_run_terminal(slot["run"]):
                        next_active.append(slot)
                        continue
                    try:
                        keep_going = _handle_terminal_run(slot)
                    except Exception as error:
                        _LOGGER.debug(
                            "Company background delivery failed for %s",
                            slot["plan"]["entity_id"],
                            exc_info=True,
                        )
                        slot["any_failed"] = True
                        slot["all_bundle_delivered"] = False
                        slot["error_code"] = _safe_error_code(error, "company_execution_failed")
                        keep_going = False
                    if keep_going and _advance_slot_bundles(slot):
                        next_active.append(slot)
                    else:
                        final_status = _finalize_slot(slot)
                        if final_status == "timed_out":
                            stop_reason = "tick_time_budget_reached"
                            stop_new_launches = True
                        elif final_status == "daily_budget_cap_reached":
                            stop_reason = "daily_budget_cap_reached"
                            stop_new_launches = True
                active_slots = next_active
                if not stop_new_launches:
                    _fill_slots()

            if not stop_new_launches and executed_companies < eff_max_companies and plan_index >= len(eligible_plans):
                stop_reason = "queue_empty"

        final_spend = _today_spend_breakdown()
        finished_utc = now_fn()

        any_delivered_pending = any(item.get("delivered") is True for item in pending_deliveries)
        succeeded_count = sum(1 for item in companies_out if item.get("status") in _SUCCESS_STATUSES)
        failed_count = sum(1 for item in companies_out if item.get("status") in _HARD_FAILURE_STATUSES)
        delivery_pending_count = sum(
            1 for item in companies_out if item.get("status") == "delivery_pending"
        )
        timed_out_count = sum(1 for item in companies_out if item.get("status") == "timed_out")
        budget_capped_count = sum(
            1 for item in companies_out if item.get("status") == "daily_budget_cap_reached"
        )
        if not companies_out and not any_delivered_pending and stop_reason in {
            "daily_budget_cap_reached",
            "queue_empty",
            "tick_time_budget_reached",
        }:
            tick_status = stop_reason
        elif (
            companies_out
            and budget_capped_count == len(companies_out)
            and not any_delivered_pending
        ):
            tick_status = "daily_budget_cap_reached"
        elif (
            companies_out
            and timed_out_count == len(companies_out)
            and not any_delivered_pending
        ):
            tick_status = "tick_time_budget_reached"
        elif (
            companies_out
            and succeeded_count == 0
            and not any_delivered_pending
            and (failed_count + timed_out_count) > 0
        ):
            tick_status = "failed"
        elif (
            companies_out
            and (
                delivery_pending_count > 0
                or ((succeeded_count > 0 or any_delivered_pending) and (failed_count + timed_out_count) > 0)
            )
        ):
            tick_status = "partial"
        else:
            tick_status = "completed"

        payload: dict[str, Any] = {
            "schema_version": STATUS_SCHEMA_VERSION,
            "tick_id": tick_id,
            "started_at": _utc_iso(started_utc),
            "finished_at": _utc_iso(finished_utc),
            "status": tick_status,
            "stop_reason": stop_reason,
            "active_stage": selection["active_stage"],
            "requested_stage": selection["requested_stage"],
            "ttl_hours": selection["ttl_hours"],
            "cooldown_days": eff_cooldown_days,
            "module_package_id": selection["module_package_id"],
            "module_release_id": selection["module_release_id"],
            "universe_id": universe_id,
            "universe_total": selection["universe_total"],
            "scanned_complete": selection["scanned_complete"],
            "incomplete_count": selection["incomplete_count"],
            "unscanned_count": selection["unscanned_count"],
            "stale_or_upgraded_count": selection["stale_or_upgraded_count"],
            "cooled_down_count": selection["cooled_down_count"],
            "stages": selection["stages"],
            "today_spent_micros": final_spend["settled_micros"],
            "today_reserved_micros": final_spend["reserved_payg_micros"],
            "daily_cap_micros": daily_cap_micros,
            "today_spent_usd": _micros_to_usd(final_spend["settled_micros"]),
            "today_reserved_usd": _micros_to_usd(final_spend["reserved_payg_micros"]),
            "daily_cap_usd": _micros_to_usd(daily_cap_micros),
            "pending_deliveries": pending_deliveries,
            "companies": companies_out,
        }
        _persist_observability(state_root, payload, cooldown_days=eff_cooldown_days)
        return payload

    if dry_run:
        return _run_body()

    state_root.mkdir(parents=True, exist_ok=True)
    lock_path = state_root / "iqs-background-worker.lock"
    try:
        with control_lock(lock_path):
            return _run_body()
    except ControlBusyError:
        spend_now = _today_spend_breakdown()
        finished_utc = now_fn()
        return {
            "schema_version": STATUS_SCHEMA_VERSION,
            "tick_id": tick_id,
            "started_at": _utc_iso(started_utc),
            "finished_at": _utc_iso(finished_utc),
            "status": "already_running",
            "stop_reason": "already_running",
            "today_spent_micros": spend_now["settled_micros"],
            "today_reserved_micros": spend_now["reserved_payg_micros"],
            "daily_cap_micros": daily_cap_micros,
            "today_spent_usd": _micros_to_usd(spend_now["settled_micros"]),
            "today_reserved_usd": _micros_to_usd(spend_now["reserved_payg_micros"]),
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
    stage: str = DEFAULT_STAGE,
    ttl_hours: int | None = None,
    facts_batch_size: int = DEFAULT_FACTS_BATCH_SIZE,
    stale_job_ttl_seconds: float = DEFAULT_STALE_JOB_TTL_SECONDS,
    iqs_root: Path | str | None = None,
    work_db_path: Path | str | None = None,
    observations_db_path: Path | str | None = None,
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
    eff_facts_batch_size = _positive_int(facts_batch_size, "facts_batch_size")
    eff_stale_job_ttl = _nonnegative_float(stale_job_ttl_seconds, "stale_job_ttl_seconds")
    if stage not in VALID_STAGES:
        raise ValueError(f"stage must be one of {VALID_STAGES}")
    root, _, config = _load_validated_config(dashboard_config_path, iqs_root=iqs_root)
    state_root = Path(config["state_root"])
    universe_id = str(config.get("universe_id") or "default")
    resolved_work_db = Path(work_db_path) if work_db_path is not None else resolve_work_db_path(config)
    min_reserve_micros = resolve_min_attempt_reserve_micros(config)
    resolved_obs_db = (
        Path(observations_db_path)
        if observations_db_path is not None
        else resolve_observations_db_path(config)
    )
    eff_ttl_hours = (
        read_owner_refresh_ttl_hours(config)
        if ttl_hours is None
        else _positive_int(ttl_hours, "ttl_hours")
    )
    prepare_section = config.get("prepare") if isinstance(config.get("prepare"), Mapping) else {}
    routing_profiles = (
        prepare_section.get("routing_profiles")
        if isinstance(prepare_section.get("routing_profiles"), Mapping)
        else None
    )
    configured_pkg = (
        prepare_section.get("module_package_id")
        if isinstance(prepare_section.get("module_package_id"), str)
        else None
    )
    zero_cost_models = _load_zero_cost_models(root, config)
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

    observations_by_entity = read_latest_entity_observations(resolved_obs_db)
    question_catalog = (
        load_active_question_bank_catalog(root, module_package_id=configured_pkg)
        if observations_by_entity is not None
        else None
    )
    active_release_id = (
        question_catalog.get("module_release_id")
        if isinstance(question_catalog, Mapping)
        else None
    )
    tick_history = _read_tick_history(state_root)
    cooled_by_stage = {
        stage_name: cooled_down_entities(
            state_root,
            now_utc=observed,
            cooldown_days=eff_cooldown_days,
            stage=stage_name,
            tick_history=tick_history,
        )
        for stage_name in STAGE_ORDER
    }
    cached_by_stage = {
        stage_name: recently_cached_entities(
            state_root,
            now_utc=observed,
            cooldown_days=eff_cooldown_days,
            stage=stage_name,
            active_release_id=active_release_id,
            tick_history=tick_history,
        )
        for stage_name in STAGE_ORDER
    }
    selection = select_background_candidates(
        owner,
        universe_id=universe_id,
        cooled_down_by_stage=cooled_by_stage,
        recently_cached_by_stage=cached_by_stage,
        target_questions=eff_target_questions,
        stage=stage,
        ttl_hours=eff_ttl_hours,
        facts_batch_size=eff_facts_batch_size,
        now_utc=observed,
        observations_by_entity=observations_by_entity,
        question_catalog=question_catalog,
        routing_profiles=routing_profiles,
    )
    if spend_reader is not None:
        spent_val = int(spend_reader(resolved_work_db, now_epoch=observed.timestamp()))
        spend_now = {
            "settled_micros": spent_val,
            "reserved_micros": 0,
            "reserved_payg_micros": 0,
            "committed_payg_micros": spent_val,
            "committed_micros": spent_val,
        }
    else:
        spend_now = read_work_db_daily_utc_spend_breakdown(
            resolved_work_db,
            now_epoch=observed.timestamp(),
            zero_cost_models=zero_cost_models,
        )
    active_tasks, active_batches, active_prep_jobs, active_delivery_jobs = _collect_active_work(
        execution,
        batches,
        state_root=state_root,
        now_epoch=observed.timestamp(),
        stale_job_ttl_seconds=eff_stale_job_ttl,
    )
    last_tick = _read_json_if_file(state_root / "iqs-background-status.json")

    return {
        "schema_version": REPORT_SCHEMA_VERSION,
        "observed_at": _utc_iso(observed),
        "universe_id": universe_id,
        "active_stage": selection["active_stage"],
        "requested_stage": selection["requested_stage"],
        "ttl_hours": selection["ttl_hours"],
        "cooldown_days": eff_cooldown_days,
        "module_package_id": selection["module_package_id"],
        "module_release_id": selection["module_release_id"],
        "universe_total": selection["universe_total"],
        "scanned_complete": selection["scanned_complete"],
        "incomplete_count": selection["incomplete_count"],
        "unscanned_count": selection["unscanned_count"],
        "stale_or_upgraded_count": selection["stale_or_upgraded_count"],
        "cooled_down_count": selection["cooled_down_count"],
        "stages": selection["stages"],
        "today_spent_micros": spend_now["settled_micros"],
        "today_reserved_micros": spend_now["reserved_payg_micros"],
        "daily_cap_micros": daily_cap_micros,
        "today_spent_usd": _micros_to_usd(spend_now["settled_micros"]),
        "today_reserved_usd": _micros_to_usd(spend_now["reserved_payg_micros"]),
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
    max_concurrent_companies: int | None = None,
    tick_seconds: float = 1200.0,
    min_company_remaining_seconds: float | None = None,
    cooldown_days: int | None = None,
    working_directory: Path | str | None = None,
    start_boundary: str | None = None,
    user_id: str | None = None,
) -> str:
    """Render a UTF-16 Windows Task Scheduler 1.3 XML definition."""
    _positive_int(interval_minutes, "interval_minutes")
    _usd_to_micros(daily_usd_cap)
    _positive_int(max_companies, "max_companies")
    eff_max_concurrent = (
        _positive_int(max_concurrent_companies, "max_concurrent_companies")
        if max_concurrent_companies is not None
        else None
    )
    eff_tick_seconds = _positive_float(tick_seconds, "tick_seconds")
    eff_min_remaining = (
        _nonnegative_float(min_company_remaining_seconds, "min_company_remaining_seconds")
        if min_company_remaining_seconds is not None
        else None
    )
    eff_cooldown_days = (
        _nonnegative_int(cooldown_days, "cooldown_days")
        if cooldown_days is not None
        else None
    )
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
    arg_list = [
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
    ]
    if eff_max_concurrent is not None:
        arg_list.extend(["--max-concurrent-companies", str(eff_max_concurrent)])
    if eff_min_remaining is not None:
        arg_list.extend(["--min-company-remaining-seconds", f"{eff_min_remaining:g}"])
    if eff_cooldown_days is not None:
        arg_list.extend(["--cooldown-days", str(eff_cooldown_days)])
    arguments = subprocess.list2cmdline(arg_list)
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
    max_concurrent_companies: int | None = None,
    tick_seconds: float = 1200.0,
    min_company_remaining_seconds: float | None = None,
    cooldown_days: int | None = None,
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
        max_concurrent_companies=max_concurrent_companies,
        tick_seconds=tick_seconds,
        min_company_remaining_seconds=min_company_remaining_seconds,
        cooldown_days=cooldown_days,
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
    tick.add_argument("--max-concurrent-companies", type=int, default=1)
    tick.add_argument("--tick-seconds", type=float, default=1200.0)
    tick.add_argument("--min-company-remaining-seconds", type=float, default=300.0)
    tick.add_argument("--cooldown-days", type=int, default=3)
    tick.add_argument("--target-questions", type=int, default=DEFAULT_TARGET_QUESTIONS)
    tick.add_argument("--mode", choices=("quick", "full"), default="quick")
    tick.add_argument("--stage", choices=VALID_STAGES, default=DEFAULT_STAGE)
    tick.add_argument("--ttl-hours", type=int, default=None)
    tick.add_argument("--facts-batch-size", type=int, default=DEFAULT_FACTS_BATCH_SIZE)
    tick.add_argument("--as-of", default=None)
    tick.add_argument("--dry-run", action="store_true")

    status = sub.add_parser("status", help="Read-only background scan queue & budget status")
    status.add_argument("--config", type=Path, default=Path("config/dashboard.local.json"))
    status.add_argument("--daily-usd-cap", type=float, default=2.00)
    status.add_argument("--cooldown-days", type=int, default=3)
    status.add_argument("--target-questions", type=int, default=DEFAULT_TARGET_QUESTIONS)
    status.add_argument("--stage", choices=VALID_STAGES, default=DEFAULT_STAGE)
    status.add_argument("--ttl-hours", type=int, default=None)
    status.add_argument("--facts-batch-size", type=int, default=DEFAULT_FACTS_BATCH_SIZE)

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
    install.add_argument("--max-concurrent-companies", type=int, default=None)
    install.add_argument("--tick-seconds", type=float, default=1200.0)
    install.add_argument("--min-company-remaining-seconds", type=float, default=None)
    install.add_argument("--cooldown-days", type=int, default=None)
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
            max_concurrent_companies=args.max_concurrent_companies,
            tick_seconds=args.tick_seconds,
            min_company_remaining_seconds=args.min_company_remaining_seconds,
            cooldown_days=args.cooldown_days,
            target_questions=args.target_questions,
            mode=args.mode,
            stage=args.stage,
            ttl_hours=args.ttl_hours,
            facts_batch_size=args.facts_batch_size,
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
            stage=args.stage,
            ttl_hours=args.ttl_hours,
            facts_batch_size=args.facts_batch_size,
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
                max_concurrent_companies=args.max_concurrent_companies,
                tick_seconds=args.tick_seconds,
                min_company_remaining_seconds=args.min_company_remaining_seconds,
                cooldown_days=args.cooldown_days,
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
            max_concurrent_companies=args.max_concurrent_companies,
            tick_seconds=args.tick_seconds,
            min_company_remaining_seconds=args.min_company_remaining_seconds,
            cooldown_days=args.cooldown_days,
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
