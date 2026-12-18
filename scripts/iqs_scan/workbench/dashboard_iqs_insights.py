"""Read-only background monitor, observation leaderboard, and company answer views.

Reads strictly from existing IQS/StockWiki/StockQA SQLite stores and JSONL receipts
in read-only URI mode (zero writes, zero LLM calls, zero secret or host-path leaks).
Observation-level averages are explicitly labeled as question-observation stats and
never impersonate owner-level formal company assessments.
"""
from __future__ import annotations

import contextlib
import json
import re
import sqlite3
import threading
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Mapping

from .dashboard_configuration import ProductError

DEFAULT_TARGET_QUESTIONS = 36

__all__ = [
    "DIMENSION_LABELS",
    "read_background_monitor",
    "read_company_answers",
    "read_leaderboard",
]

SCORE_SEMANTICS_NOTE = (
    "观测均分系各已评分题目的算术均值（0-10），仅供横向初筛参考，不代表 owner 正式公司评估总分。"
)

DIMENSION_LABELS: dict[str, str] = {
    "business": "商业模式",
    "moat": "护城河",
    "financial": "财务质量",
    "growth": "成长性",
    "governance": "公司治理",
    "resilience": "抗风险",
    "execution": "执行力",
    "valuation": "估值与回报",
}

_COMPLETED_STATUSES = frozenset({
    "scored",
    "answered",
    "insufficient_evidence",
    "not_applicable",
    "ambiguous",
})
_ENTITY_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:-]{0,127}$")
_MARKET_PRIORITY = {"CN": 0, "HK": 1, "US": 2}

_CATALOG_LOCK = threading.Lock()
_CATALOG_CACHE: dict[tuple[str, str | None], dict[str, Any]] = {}
_PROFILE_SPECS_LOCK = threading.Lock()
_PROFILE_SPECS_CACHE: dict[tuple[str, str | None], dict[str, dict[str, Any]]] = {}
_PROFILE_SPECS_WARMING: set[tuple[str, str | None]] = set()


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _open_readonly_sqlite(path: Path) -> sqlite3.Connection:
    resolved = path.resolve()
    conn = sqlite3.connect(f"file:{resolved.as_posix()}?mode=ro", uri=True, timeout=5.0)
    conn.row_factory = sqlite3.Row
    return conn


def _resolve_scan_db_path(config: Mapping[str, Any]) -> Path | None:
    raw_ws = config.get("workspace_root")
    if isinstance(raw_ws, str) and raw_ws.strip():
        return Path(raw_ws.strip()) / "data" / "quick_scan" / "scan.sqlite"
    return None


def _load_question_meta(
    iqs_root: Path,
    config: Mapping[str, Any],
) -> dict[str, Any]:
    prepare_section = config.get("prepare") if isinstance(config.get("prepare"), Mapping) else {}
    pkg_id = (
        prepare_section.get("module_package_id")
        if isinstance(prepare_section.get("module_package_id"), str)
        else None
    )
    cache_key = (str(iqs_root.resolve()), pkg_id)
    with _CATALOG_LOCK:
        cached = _CATALOG_CACHE.get(cache_key)
        if cached is not None:
            return cached

    questions: dict[str, dict[str, Any]] = {}
    basic_order: dict[str, int] = {}
    fact_order: dict[str, int] = {}
    basic_target_count = DEFAULT_TARGET_QUESTIONS

    try:
        from .background_worker import load_active_question_bank_catalog

        catalog = load_active_question_bank_catalog(iqs_root, module_package_id=pkg_id)
    except Exception:
        catalog = None

    if isinstance(catalog, Mapping):
        basic_ids = list(catalog.get("basic_question_ids") or ())
        if basic_ids:
            basic_target_count = len(basic_ids)
        for idx, qid in enumerate(basic_ids):
            basic_order[qid] = idx
        general_facts = list(catalog.get("general_fact_ids") or ())
        for idx, fid in enumerate(general_facts):
            fact_order[fid] = idx

        modules = catalog.get("modules") or {}
        if isinstance(modules, Mapping):
            for mod_id, mod in modules.items():
                if not isinstance(mod, Mapping):
                    continue
                mod_name = str(mod.get("name") or mod_id)
                for q in mod.get("questions") or ():
                    if not isinstance(q, Mapping):
                        continue
                    qid = q.get("id")
                    if not isinstance(qid, str) or not qid:
                        continue
                    stage = "basic" if qid in basic_order else "specialized"
                    dim = str(q.get("dimension") or "").strip() or "other"
                    questions[qid] = {
                        "question_id": qid,
                        "question_text": str(q.get("question") or qid),
                        "module_id": str(mod_id),
                        "module_name": mod_name,
                        "dimension": dim,
                        "dimension_label": DIMENSION_LABELS.get(dim, dim),
                        "stage": stage,
                        "scope": str(q.get("scope") or "entity"),
                        "order": basic_order.get(qid, 10_000),
                    }

        fact_bank = catalog.get("fact_bank") or {}
        if isinstance(fact_bank, Mapping):
            raw_facts = fact_bank.get("facts") or fact_bank.get("questions") or []
            if isinstance(raw_facts, list):
                for idx, fact in enumerate(raw_facts):
                    if not isinstance(fact, Mapping):
                        continue
                    fid = fact.get("id") or fact.get("fact_id")
                    if not isinstance(fid, str) or not fid:
                        continue
                    questions[fid] = {
                        "question_id": fid,
                        "question_text": str(fact.get("question") or fact.get("title") or fid),
                        "module_id": str(fact.get("module_id") or "facts"),
                        "module_name": "事实库",
                        "dimension": "facts",
                        "dimension_label": "事实核查",
                        "stage": "facts",
                        "scope": str(fact.get("scope") or "entity"),
                        "order": 20_000 + fact_order.get(fid, idx),
                    }

    result = {
        "catalog": catalog,
        "questions": questions,
        "basic_ids": set(basic_order),
        "basic_target_count": basic_target_count,
    }
    with _CATALOG_LOCK:
        _CATALOG_CACHE[cache_key] = result
    return result


def _read_entity_directory(
    scan_db: Path | None,
    *,
    universe_id: str | None = None,
) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """Read entity names, primary listings, and active universe member IDs read-only."""
    entities: dict[str, dict[str, Any]] = {}
    universe_member_ids: list[str] = []
    if scan_db is None or not scan_db.is_file():
        return entities, universe_member_ids

    try:
        conn = _open_readonly_sqlite(scan_db)
    except sqlite3.Error:
        return entities, universe_member_ids

    with contextlib.closing(conn):
        tables = {
            row[0]
            for row in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table'"
            ).fetchall()
        }
        if "quick_scan_entity" in tables:
            for row in conn.execute(
                "SELECT entity_id, canonical_name, incorporation_country, identity_state "
                "FROM quick_scan_entity"
            ).fetchall():
                eid = row["entity_id"]
                entities[eid] = {
                    "entity_id": eid,
                    "canonical_name": row["canonical_name"] or eid,
                    "incorporation_country": row["incorporation_country"],
                    "identity_state": row["identity_state"],
                    "ticker": None,
                    "market": None,
                    "exchange": None,
                    "security_id": None,
                    "listings": [],
                }

        if "quick_scan_security" in tables:
            sec_rows = conn.execute(
                "SELECT security_id, entity_id, market, exchange, ticker, currency, listing_status "
                "FROM quick_scan_security"
            ).fetchall()
            grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
            for row in sec_rows:
                grouped[row["entity_id"]].append(dict(row))
            for eid, rows in grouped.items():
                rows.sort(
                    key=lambda r: (
                        0 if r.get("listing_status") == "active" else 1,
                        _MARKET_PRIORITY.get(str(r.get("market") or "").upper(), 9),
                        str(r.get("ticker") or ""),
                    )
                )
                primary = rows[0]
                target = entities.setdefault(
                    eid,
                    {
                        "entity_id": eid,
                        "canonical_name": eid,
                        "incorporation_country": None,
                        "identity_state": None,
                        "ticker": None,
                        "market": None,
                        "exchange": None,
                        "security_id": None,
                        "listings": [],
                    },
                )
                target["ticker"] = primary.get("ticker")
                target["market"] = primary.get("market")
                target["exchange"] = primary.get("exchange")
                target["security_id"] = primary.get("security_id")
                target["listings"] = [
                    {
                        "security_id": r.get("security_id"),
                        "ticker": r.get("ticker"),
                        "market": r.get("market"),
                        "exchange": r.get("exchange"),
                        "currency": r.get("currency"),
                        "listing_status": r.get("listing_status"),
                    }
                    for r in rows
                ]

        if universe_id and "quick_scan_member" in tables:
            mem_rows = conn.execute(
                "SELECT entity_id FROM quick_scan_member "
                "WHERE universe_id = ? AND membership_status = 'active' "
                "ORDER BY priority ASC, entity_id ASC",
                (universe_id,),
            ).fetchall()
            universe_member_ids = [row["entity_id"] for row in mem_rows]

    return entities, universe_member_ids


def _read_today_model_calls(work_db: Path | None) -> list[dict[str, Any]]:
    """Aggregate today's UTC LLM & search calls from work.sqlite strictly read-only."""
    if work_db is None or not work_db.is_file():
        return []
    today_start = (
        datetime.now(timezone.utc)
        .replace(hour=0, minute=0, second=0, microsecond=0)
        .timestamp()
    )
    try:
        conn = _open_readonly_sqlite(work_db)
    except sqlite3.Error:
        return []

    with contextlib.closing(conn):
        has_table = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='quick_scan_budget_attempt'"
        ).fetchone()
        if has_table is None:
            return []
        rows = conn.execute(
            """
            SELECT
                route_id,
                provider,
                model_requested,
                SUM(CASE WHEN status = 'settled' AND http_status_code = 200 THEN 1 ELSE 0 END) AS succeeded,
                SUM(CASE WHEN http_status_code = 429 THEN 1 ELSE 0 END) AS rate_limited,
                SUM(CASE WHEN status = 'in_flight' OR in_flight = 1 THEN 1 ELSE 0 END) AS in_flight,
                SUM(
                    CASE
                        WHEN status = 'settled'
                             AND (http_status_code IS NULL OR http_status_code NOT IN (200, 429))
                        THEN 1
                        ELSE 0
                    END
                ) AS other_failed,
                COUNT(*) AS total_attempts,
                SUM(COALESCE(actual_cost_micros, 0)) AS spent_micros,
                AVG(
                    CASE
                        WHEN status = 'settled' AND http_status_code = 200
                             AND completed_at IS NOT NULL AND send_intent_at IS NOT NULL
                             AND completed_at >= send_intent_at
                        THEN completed_at - send_intent_at
                    END
                ) AS avg_duration_seconds,
                MAX(created_at) AS last_called_epoch
            FROM quick_scan_budget_attempt
            WHERE created_at >= ?
            GROUP BY route_id, provider, model_requested
            ORDER BY total_attempts DESC, route_id ASC
            """,
            (today_start,),
        ).fetchall()

    result: list[dict[str, Any]] = []
    for row in rows:
        last_epoch = row["last_called_epoch"]
        last_iso = (
            datetime.fromtimestamp(float(last_epoch), timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            if isinstance(last_epoch, (int, float))
            else None
        )
        avg_dur = row["avg_duration_seconds"]
        result.append({
            "route_id": str(row["route_id"] or ""),
            "provider": str(row["provider"] or ""),
            "model": str(row["model_requested"] or ""),
            "succeeded": int(row["succeeded"] or 0),
            "rate_limited": int(row["rate_limited"] or 0),
            "in_flight": int(row["in_flight"] or 0),
            "other_failed": int(row["other_failed"] or 0),
            "total_attempts": int(row["total_attempts"] or 0),
            "spent_usd": round(int(row["spent_micros"] or 0) / 1_000_000, 6),
            "avg_duration_seconds": round(float(avg_dur), 1) if isinstance(avg_dur, (int, float)) else None,
            "last_called_at": last_iso,
        })
    return result


def _read_recent_ticks(
    state_root: Path,
    entities: Mapping[str, Mapping[str, Any]],
    *,
    limit: int = 15,
) -> list[dict[str, Any]]:
    runs_path = state_root / "iqs-background-runs.jsonl"
    if not runs_path.is_file():
        return []
    try:
        lines = runs_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []

    ticks: list[dict[str, Any]] = []
    for raw in reversed(lines[-max(1, limit) :]):
        if not raw.strip():
            continue
        try:
            item = json.loads(raw)
        except ValueError:
            continue
        if not isinstance(item, dict):
            continue
        companies_clean: list[dict[str, Any]] = []
        for comp in item.get("companies") or ():
            if not isinstance(comp, Mapping):
                continue
            eid = str(comp.get("entity_id") or "")
            ent = entities.get(eid) or {}
            companies_clean.append({
                "entity_id": eid,
                "canonical_name": ent.get("canonical_name") or eid,
                "ticker": ent.get("ticker"),
                "stage": comp.get("stage"),
                "status": comp.get("status"),
                "delivered": bool(comp.get("delivered")),
                "elapsed_seconds": comp.get("elapsed_seconds"),
                "error_code": comp.get("error_code"),
                "finished_at": comp.get("finished_at"),
            })
        ticks.append({
            "tick_id": item.get("tick_id"),
            "started_at": item.get("started_at"),
            "finished_at": item.get("finished_at"),
            "status": item.get("status"),
            "stop_reason": item.get("stop_reason"),
            "active_stage": item.get("active_stage"),
            "scanned_complete": item.get("scanned_complete"),
            "incomplete_count": item.get("incomplete_count"),
            "unscanned_count": item.get("unscanned_count"),
            "today_spent_usd": item.get("today_spent_usd"),
            "daily_cap_usd": item.get("daily_cap_usd"),
            "companies": companies_clean,
        })
    return ticks


def _read_observation_totals(obs_db: Path | None) -> tuple[int, int, str | None]:
    if obs_db is None or not obs_db.is_file():
        return 0, 0, None
    try:
        conn = _open_readonly_sqlite(obs_db)
    except sqlite3.Error:
        return 0, 0, None
    with contextlib.closing(conn):
        has_table = conn.execute(
            "SELECT 1 FROM sqlite_master WHERE type='table' AND name='quick_scan_observation'"
        ).fetchone()
        if has_table is None:
            return 0, 0, None
        row = conn.execute(
            "SELECT COUNT(DISTINCT entity_id) AS ents, COUNT(*) AS obs, MAX(observed_at) AS latest "
            "FROM quick_scan_observation"
        ).fetchone()
        if row is None:
            return 0, 0, None
        return int(row["ents"] or 0), int(row["obs"] or 0), row["latest"]


def _read_active_runs_fast(
    state_root: Path,
    entities: Mapping[str, Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """Read actively running local run-*.json records without spawning subprocesses."""
    if not state_root.is_dir():
        return []
    import os
    active: list[dict[str, Any]] = []
    # Check newest 30 run-*.json files (active runs are always among the most recent)
    candidates = sorted(
        state_root.glob("run-*.json"),
        key=lambda p: p.stat().st_mtime,
        reverse=True,
    )[:30]
    for path in candidates:
        try:
            rec = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(rec, dict):
            continue
        pstate = rec.get("process_state")
        if pstate not in {"running", "starting"}:
            continue
        # Verify PID is actually alive if recorded so stale/crashed records don't linger
        pid = rec.get("pid")
        if isinstance(pid, int) and pid > 0 and os.name == "nt":
            try:
                import ctypes
                handle = ctypes.windll.kernel32.OpenProcess(0x1000, False, pid)
                if not handle:
                    continue
                exit_code = ctypes.c_ulong()
                ctypes.windll.kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code))
                ctypes.windll.kernel32.CloseHandle(handle)
                if exit_code.value != 259:  # STILL_ACTIVE == 259
                    continue
            except Exception:
                pass
        eid = str(rec.get("entity_id") or "")
        ent = entities.get(eid) or {}
        active.append({
            "run_id": rec.get("run_id"),
            "bundle_id": rec.get("bundle_id"),
            "entity_id": eid,
            "canonical_name": ent.get("canonical_name") or eid,
            "ticker": ent.get("ticker"),
            "market": ent.get("market"),
            "process_state": pstate,
            "launcher_state": rec.get("launcher_state"),
        })
    return active


def _get_or_warm_profile_specs(
    iqs_root: Path,
    config: Mapping[str, Any],
    question_catalog: Mapping[str, Any] | None,
    universe_members: list[str],
) -> dict[str, dict[str, Any]] | None:
    """Return cached routing-profile specs immediately; warm once in background if cold."""
    if not isinstance(question_catalog, Mapping):
        return None
    prepare_section = config.get("prepare") if isinstance(config.get("prepare"), Mapping) else {}
    routing_profiles = (
        prepare_section.get("routing_profiles")
        if isinstance(prepare_section.get("routing_profiles"), Mapping)
        else None
    )
    if not routing_profiles:
        return {}
    pkg_id = (
        prepare_section.get("module_package_id")
        if isinstance(prepare_section.get("module_package_id"), str)
        else None
    )
    cache_key = (str(iqs_root.resolve()), pkg_id)
    with _PROFILE_SPECS_LOCK:
        cached = _PROFILE_SPECS_CACHE.get(cache_key)
        if cached is not None:
            return cached
        if cache_key in _PROFILE_SPECS_WARMING:
            return None
        _PROFILE_SPECS_WARMING.add(cache_key)

    members_snapshot = list(universe_members)
    profiles_snapshot = dict(routing_profiles)

    def _warm() -> None:
        try:
            from .background_worker import (
                _index_entity_routing_profiles,
                _resolve_entity_profile_spec,
            )

            profile_index = _index_entity_routing_profiles(profiles_snapshot)
            specs: dict[str, dict[str, Any]] = {}
            for eid in members_snapshot:
                pair = profile_index.get(eid)
                if pair is None:
                    continue
                spec = _resolve_entity_profile_spec(eid, pair[0], pair[1], question_catalog)
                if spec is not None:
                    specs[eid] = spec
            with _PROFILE_SPECS_LOCK:
                _PROFILE_SPECS_CACHE[cache_key] = specs
        except Exception:
            pass
        finally:
            with _PROFILE_SPECS_LOCK:
                _PROFILE_SPECS_WARMING.discard(cache_key)

    threading.Thread(target=_warm, daemon=True, name="iqs-profile-specs-warm").start()
    return None


def _compute_stage_summaries_fast(
    *,
    universe_members: list[str],
    observations_by_entity: Mapping[str, Mapping[str, Any]] | None,
    question_catalog: Mapping[str, Any] | None,
    profile_specs: Mapping[str, Mapping[str, Any]] | None,
    cooled_by_stage: Mapping[str, set[str]],
    cached_by_stage: Mapping[str, set[str]],
    ttl_hours: int,
    observed_dt: datetime,
) -> dict[str, Any]:
    """Compute basic/specialized/facts stage progress in milliseconds without re-compiling routing."""
    from datetime import timedelta

    from .background_worker import _evaluate_question_freshness

    cutoff_utc = observed_dt - timedelta(hours=ttl_hours)
    sorted_eids = sorted(set(universe_members))
    obs_map = observations_by_entity or {}
    basic_qids: list[str] = list((question_catalog or {}).get("basic_question_ids") or ())
    basic_hashes: Mapping[str, tuple[str, str]] = (question_catalog or {}).get("basic_hashes") or {}
    has_fact_bank = bool((question_catalog or {}).get("has_fact_bank"))
    general_fact_ids: list[str] = list((question_catalog or {}).get("general_fact_ids") or ())
    general_fact_hashes: Mapping[str, tuple[str, str]] = (question_catalog or {}).get("general_fact_hashes") or {}

    def _summarize(stage_name: str) -> dict[str, int]:
        cooled = cooled_by_stage.get(stage_name) or set()
        cached = cached_by_stage.get(stage_name) or set()
        applicable = 0
        complete = 0
        unscanned = 0
        incomplete = 0
        stale = 0
        cooled_pending = 0
        eligible = 0

        for eid in sorted_eids:
            entity_obs = obs_map.get(eid)
            if stage_name == "basic":
                qids, hashes = basic_qids, basic_hashes
            elif stage_name == "specialized":
                if profile_specs is None:
                    # Warming: report total universe as pending until specs finish (~10s once)
                    applicable += 1
                    unscanned += 1
                    eligible += 1
                    continue
                spec = profile_specs.get(eid)
                if not spec or not spec.get("specialized_question_ids"):
                    continue
                qids = list(spec["specialized_question_ids"])
                hashes = spec.get("specialized_hashes") or {}
            else:  # facts
                if not has_fact_bank:
                    continue
                spec = (profile_specs or {}).get(eid)
                if spec and spec.get("fact_ids"):
                    qids = list(spec["fact_ids"])
                    hashes = spec.get("fact_hashes") or {}
                else:
                    qids, hashes = general_fact_ids, general_fact_hashes

            if not qids:
                continue
            applicable += 1
            ev = _evaluate_question_freshness(
                qids, entity_obs, expected_hashes=hashes, cutoff_utc=cutoff_utc
            )
            bucket = ev["bucket"]
            if bucket == "complete":
                complete += 1
                continue
            if bucket == "unscanned":
                unscanned += 1
            elif bucket == "incomplete":
                incomplete += 1
            else:
                stale += 1
            if eid in cooled:
                cooled_pending += 1
            elif eid not in cached:
                eligible += 1

        return {
            "applicable_entities": applicable,
            "complete_count": complete,
            "unscanned_count": unscanned,
            "incomplete_count": incomplete,
            "stale_or_upgraded_count": stale,
            "cooled_down_count": cooled_pending,
            "eligible_count": eligible,
        }

    stages = {name: _summarize(name) for name in ("basic", "specialized", "facts")}
    active_stage = "complete"
    for candidate in ("basic", "specialized", "facts"):
        if stages[candidate]["eligible_count"] > 0:
            active_stage = candidate
            break
    primary = stages[active_stage] if active_stage in stages else stages["basic"]
    return {
        "active_stage": active_stage,
        "requested_stage": "auto",
        "ttl_hours": ttl_hours,
        "universe_total": len(sorted_eids),
        "scanned_complete": primary["complete_count"],
        "incomplete_count": primary["incomplete_count"],
        "unscanned_count": primary["unscanned_count"],
        "stale_or_upgraded_count": primary["stale_or_upgraded_count"],
        "cooled_down_count": primary["cooled_down_count"],
        "stages": stages,
    }


def read_background_monitor(
    config_path: Path,
    config: Mapping[str, Any],
    *,
    iqs_root: Path,
    daily_usd_cap: float = 2.00,
) -> dict[str, Any]:
    """Return enriched, pathless, secret-free background progress monitor payload (sub-second, zero subprocesses)."""
    from .background_worker import (
        STAGE_ORDER,
        cooled_down_entities,
        read_latest_entity_observations,
        read_owner_refresh_ttl_hours,
        read_work_db_daily_utc_spend_micros,
        recently_cached_entities,
        resolve_observations_db_path,
        resolve_work_db_path,
    )

    observed_dt = datetime.now(timezone.utc)
    universe_id = str(config.get("universe_id") or "default")
    scan_db = _resolve_scan_db_path(config)
    obs_db = resolve_observations_db_path(config)
    work_db = resolve_work_db_path(config)
    state_root = Path(config["state_root"])

    entities, universe_members = _read_entity_directory(scan_db, universe_id=universe_id)
    qmeta = _load_question_meta(iqs_root, config)
    question_catalog = qmeta.get("catalog")
    active_release_id = (
        question_catalog.get("module_release_id")
        if isinstance(question_catalog, Mapping)
        else None
    )
    eff_ttl_hours = read_owner_refresh_ttl_hours(config)
    observations_by_entity = read_latest_entity_observations(obs_db)
    cooled_by_stage = {
        st: cooled_down_entities(state_root, now_utc=observed_dt, cooldown_days=3, stage=st)
        for st in STAGE_ORDER
    }
    cached_by_stage = {
        st: recently_cached_entities(
            state_root,
            now_utc=observed_dt,
            cooldown_days=3,
            stage=st,
            active_release_id=active_release_id,
        )
        for st in STAGE_ORDER
    }
    profile_specs = _get_or_warm_profile_specs(iqs_root, config, question_catalog, universe_members)
    selection = _compute_stage_summaries_fast(
        universe_members=universe_members,
        observations_by_entity=observations_by_entity,
        question_catalog=question_catalog,
        profile_specs=profile_specs,
        cooled_by_stage=cooled_by_stage,
        cached_by_stage=cached_by_stage,
        ttl_hours=eff_ttl_hours,
        observed_dt=observed_dt,
    )

    try:
        spent_micros = int(read_work_db_daily_utc_spend_micros(work_db, now_epoch=observed_dt.timestamp()))
    except Exception:
        spent_micros = 0

    observed_companies, total_observations, latest_observed_at = _read_observation_totals(obs_db)
    today_model_calls = _read_today_model_calls(work_db)
    recent_ticks = _read_recent_ticks(state_root, entities, limit=15)
    active_tasks_enriched = _read_active_runs_fast(state_root, entities)

    return {
        "schema_version": "iqs-background-monitor/1",
        "observed_at": observed_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "universe_id": universe_id,
        "active_stage": selection.get("active_stage"),
        "requested_stage": selection.get("requested_stage"),
        "ttl_hours": selection.get("ttl_hours"),
        "universe_total": int(selection.get("universe_total") or 0),
        "scanned_complete": int(selection.get("scanned_complete") or 0),
        "incomplete_count": int(selection.get("incomplete_count") or 0),
        "unscanned_count": int(selection.get("unscanned_count") or 0),
        "stale_or_upgraded_count": int(selection.get("stale_or_upgraded_count") or 0),
        "cooled_down_count": int(selection.get("cooled_down_count") or 0),
        "observed_companies_count": observed_companies,
        "total_observations_count": total_observations,
        "latest_observed_at": latest_observed_at,
        "stages": selection.get("stages") or {},
        "today_spent_usd": round(spent_micros / 1_000_000, 6),
        "daily_cap_usd": float(daily_usd_cap),
        "active_tasks": active_tasks_enriched,
        "today_model_calls": today_model_calls,
        "recent_ticks": recent_ticks,
    }


def _safe_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    if num != num:  # NaN
        return None
    return num


def _parse_answer_payload(payload_json: str | None) -> dict[str, Any]:
    if not payload_json:
        return {}
    try:
        parsed = json.loads(payload_json)
    except ValueError:
        return {}
    if not isinstance(parsed, dict):
        return {}
    answer = parsed.get("answer")
    return answer if isinstance(answer, dict) else {}


def read_leaderboard(
    config: Mapping[str, Any],
    *,
    iqs_root: Path,
    universe_id: str | None = None,
    query: str = "",
    market: str = "",
    status: str = "all",
    min_avg_score: float | None = None,
    dimension: str = "",
    min_dimension_score: float | None = None,
    question_id: str = "",
    min_question_score: float | None = None,
    sort_by: str = "avg_score",
    sort_dir: str = "desc",
    limit: int = 100,
    offset: int = 0,
) -> dict[str, Any]:
    """Build cross-company observation ranking and filter view strictly read-only."""
    if status not in {"all", "has_answers", "complete", "incomplete", "unscanned"}:
        raise ProductError("invalid_query", "status 筛选条件无效。")
    if sort_by not in {
        "avg_score",
        "answered_count",
        "latest_observed_at",
        "question_score",
        "dimension_score",
        "name",
        "ticker",
    }:
        raise ProductError("invalid_query", "sort_by 排序字段无效。")
    if sort_dir not in {"asc", "desc"}:
        raise ProductError("invalid_query", "sort_dir 排序方向无效。")
    if not 1 <= limit <= 500 or offset < 0:
        raise ProductError("invalid_query", "分页范围无效。")

    from .background_worker import resolve_observations_db_path

    eff_universe_id = universe_id or str(config.get("universe_id") or "default")
    scan_db = _resolve_scan_db_path(config)
    obs_db = resolve_observations_db_path(config)
    qmeta = _load_question_meta(iqs_root, config)
    question_info: dict[str, dict[str, Any]] = qmeta["questions"]
    basic_ids: set[str] = qmeta["basic_ids"]
    basic_target: int = qmeta["basic_target_count"]

    entities, universe_members = _read_entity_directory(scan_db, universe_id=eff_universe_id)

    # Read latest observation per (entity_id, question_id)
    latest_by_entity: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    question_company_counts: dict[str, set[str]] = defaultdict(set)

    if obs_db is not None and obs_db.is_file():
        try:
            conn = _open_readonly_sqlite(obs_db)
        except sqlite3.Error:
            conn = None
        if conn is not None:
            with contextlib.closing(conn):
                has_table = conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='quick_scan_observation'"
                ).fetchone()
                if has_table is not None:
                    rows = conn.execute(
                        """
                        SELECT entity_id, question_id, observed_at, provider, model_resolved,
                               answer_status, reported_score, import_sequence, payload_json
                        FROM quick_scan_observation
                        ORDER BY observed_at ASC, import_sequence ASC
                        """
                    ).fetchall()
                    for row in rows:
                        eid = str(row["entity_id"] or "")
                        qid = str(row["question_id"] or "")
                        if not eid or not qid:
                            continue
                        ans_status = str(row["answer_status"] or "")
                        if ans_status not in _COMPLETED_STATUSES:
                            continue
                        score = _safe_float(row["reported_score"])
                        rec = {
                            "question_id": qid,
                            "observed_at": row["observed_at"],
                            "provider": row["provider"],
                            "model_resolved": row["model_resolved"],
                            "answer_status": ans_status,
                            "reported_score": score,
                            "payload_json": row["payload_json"],
                        }
                        latest_by_entity[eid][qid] = rec
                        question_company_counts[qid].add(eid)

    if universe_members:
        member_order = list(universe_members)
        member_set = set(member_order)
        # Also include any entity with observations that might not be in the universe yet?
        # Keep strictly to universe members when a universe exists; fall back if empty.
        target_eids = member_order
    else:
        target_eids = sorted(set(entities) | set(latest_by_entity))
        member_set = set(target_eids)

    markets_seen: set[str] = set()
    dimensions_seen: set[str] = set()
    companies_with_answers = 0
    rows_built: list[dict[str, Any]] = []

    q_lower = query.strip().lower()
    market_filter = market.strip().upper()
    selected_qid = question_id.strip()
    selected_dim = dimension.strip().lower()

    for eid in target_eids:
        ent = entities.get(eid) or {
            "entity_id": eid,
            "canonical_name": eid,
            "ticker": None,
            "market": None,
            "exchange": None,
            "security_id": None,
        }
        ent_market = str(ent.get("market") or "").upper() or None
        if ent_market:
            markets_seen.add(ent_market)

        obs_map = latest_by_entity.get(eid) or {}
        answered_count = len(obs_map)
        if answered_count > 0:
            companies_with_answers += 1

        basic_answered = (
            sum(1 for qid in obs_map if qid in basic_ids)
            if basic_ids
            else min(answered_count, basic_target)
        )
        if basic_target > 0 and basic_answered >= basic_target:
            comp_status = "complete"
        elif answered_count > 0:
            comp_status = "incomplete"
        else:
            comp_status = "unscanned"

        scores: list[float] = []
        dim_buckets: dict[str, list[float]] = defaultdict(list)
        models_seen: set[str] = set()
        latest_ts: str | None = None

        for qid, rec in obs_map.items():
            ts = rec.get("observed_at")
            if isinstance(ts, str) and (latest_ts is None or ts > latest_ts):
                latest_ts = ts
            model_name = rec.get("model_resolved")
            if isinstance(model_name, str) and model_name:
                models_seen.add(model_name)
            sc = rec.get("reported_score")
            if sc is not None:
                scores.append(sc)
                meta = question_info.get(qid)
                dim_key = meta["dimension"] if meta else "other"
                dim_buckets[dim_key].append(sc)
                dimensions_seen.add(dim_key)

        avg_score = round(sum(scores) / len(scores), 2) if scores else None
        min_score = round(min(scores), 2) if scores else None
        max_score = round(max(scores), 2) if scores else None
        high_score_count = sum(1 for s in scores if s >= 7.0)
        low_score_count = sum(1 for s in scores if s <= 4.0)
        dimension_scores = {
            dim_key: round(sum(vals) / len(vals), 2)
            for dim_key, vals in sorted(dim_buckets.items())
            if vals
        }

        selected_q_obj: dict[str, Any] | None = None
        if selected_qid and selected_qid in obs_map:
            rec = obs_map[selected_qid]
            ans = _parse_answer_payload(rec.get("payload_json"))
            summary_raw = str(ans.get("summary") or "").strip()
            meta = question_info.get(selected_qid) or {}
            selected_q_obj = {
                "question_id": selected_qid,
                "question_text": meta.get("question_text") or selected_qid,
                "reported_score": rec.get("reported_score"),
                "answer_status": rec.get("answer_status"),
                "confidence": ans.get("confidence"),
                "summary_excerpt": (summary_raw[:180] + "…") if len(summary_raw) > 180 else summary_raw,
                "model_resolved": rec.get("model_resolved"),
                "observed_at": rec.get("observed_at"),
            }

        # Apply filters
        if market_filter and (ent_market or "") != market_filter:
            continue
        if status == "has_answers" and answered_count == 0:
            continue
        if status in {"complete", "incomplete", "unscanned"} and comp_status != status:
            continue
        if q_lower:
            haystack = " ".join(
                str(x or "").lower()
                for x in (eid, ent.get("canonical_name"), ent.get("ticker"), ent.get("exchange"))
            )
            if q_lower not in haystack:
                continue
        if min_avg_score is not None:
            if avg_score is None or avg_score < min_avg_score:
                continue
        if selected_dim and min_dimension_score is not None:
            dim_val = dimension_scores.get(selected_dim)
            if dim_val is None or dim_val < min_dimension_score:
                continue
        if selected_qid and min_question_score is not None:
            q_val = selected_q_obj.get("reported_score") if selected_q_obj else None
            if q_val is None or q_val < min_question_score:
                continue

        rows_built.append({
            "entity_id": eid,
            "canonical_name": ent.get("canonical_name") or eid,
            "ticker": ent.get("ticker"),
            "market": ent_market,
            "exchange": ent.get("exchange"),
            "security_id": ent.get("security_id"),
            "answered_count": answered_count,
            "basic_answered_count": basic_answered,
            "basic_target_count": basic_target,
            "scored_count": len(scores),
            "completion_status": comp_status,
            "avg_reported_score": avg_score,
            "min_reported_score": min_score,
            "max_reported_score": max_score,
            "high_score_count": high_score_count,
            "low_score_count": low_score_count,
            "latest_observed_at": latest_ts,
            "models_used": sorted(models_seen),
            "dimension_scores": dimension_scores,
            "selected_question": selected_q_obj,
        })

    reverse = sort_dir == "desc"

    def _sort_value(item: Mapping[str, Any]) -> Any:
        if sort_by == "avg_score":
            return item["avg_reported_score"]
        if sort_by == "answered_count":
            return item["answered_count"]
        if sort_by == "latest_observed_at":
            return item["latest_observed_at"]
        if sort_by == "question_score":
            sq = item.get("selected_question")
            return sq.get("reported_score") if isinstance(sq, Mapping) else None
        if sort_by == "dimension_score":
            return item["dimension_scores"].get(selected_dim) if selected_dim else None
        if sort_by == "ticker":
            return (item.get("ticker") or "").upper() or None
        return item.get("canonical_name") or item["entity_id"]

    present = [row for row in rows_built if _sort_value(row) is not None]
    missing = [row for row in rows_built if _sort_value(row) is None]
    present.sort(key=lambda r: (_sort_value(r), r["answered_count"], r["canonical_name"]), reverse=reverse)
    missing.sort(key=lambda r: (-r["answered_count"], r["canonical_name"]))
    ordered = present + missing

    total_matched = len(ordered)
    page_items = ordered[offset : offset + limit]

    # Build available question list (questions with at least 1 answer in target set, or basic bank)
    answered_in_universe: dict[str, int] = {}
    for qid, eids in question_company_counts.items():
        cnt = len(eids & member_set) if member_set else len(eids)
        if cnt > 0:
            answered_in_universe[qid] = cnt

    q_candidates = set(answered_in_universe) | set(basic_ids)
    available_questions: list[dict[str, Any]] = []
    for qid in q_candidates:
        meta = question_info.get(qid) or {
            "question_id": qid,
            "question_text": qid,
            "module_id": "unknown",
            "module_name": "其他",
            "dimension": "other",
            "dimension_label": "其他",
            "stage": "basic" if qid in basic_ids else "specialized",
            "order": 99_999,
        }
        available_questions.append({
            "question_id": qid,
            "question_text": meta["question_text"],
            "module_id": meta["module_id"],
            "module_name": meta["module_name"],
            "dimension": meta["dimension"],
            "dimension_label": meta["dimension_label"],
            "stage": meta["stage"],
            "answered_companies_count": answered_in_universe.get(qid, 0),
            "_order": meta.get("order", 99_999),
        })
    available_questions.sort(key=lambda q: (q["_order"], q["question_id"]))
    for q in available_questions:
        q.pop("_order", None)

    available_dimensions = [
        {"dimension": dim, "label": DIMENSION_LABELS.get(dim, dim)}
        for dim in sorted(
            dimensions_seen or set(DIMENSION_LABELS),
            key=lambda d: (list(DIMENSION_LABELS).index(d) if d in DIMENSION_LABELS else 99, d),
        )
    ]

    return {
        "schema_version": "iqs-leaderboard/1",
        "universe_id": eff_universe_id,
        "observed_at": _utc_now_iso(),
        "score_semantics_note": SCORE_SEMANTICS_NOTE,
        "total_universe": len(target_eids),
        "companies_with_answers": companies_with_answers,
        "total_matched": total_matched,
        "limit": limit,
        "offset": offset,
        "available_markets": sorted(markets_seen, key=lambda m: (_MARKET_PRIORITY.get(m, 9), m)),
        "available_dimensions": available_dimensions,
        "available_questions": available_questions,
        "items": page_items,
    }


def read_company_answers(
    config: Mapping[str, Any],
    entity_id: str,
    *,
    iqs_root: Path,
    include_history: bool = False,
) -> dict[str, Any]:
    """Return enriched, question-level completed answers for one company strictly read-only."""
    if not isinstance(entity_id, str) or not _ENTITY_ID_RE.fullmatch(entity_id):
        raise ProductError("invalid_entity_id", "公司标识无效。")

    from .background_worker import resolve_observations_db_path

    scan_db = _resolve_scan_db_path(config)
    obs_db = resolve_observations_db_path(config)
    qmeta = _load_question_meta(iqs_root, config)
    question_info: dict[str, dict[str, Any]] = qmeta["questions"]
    basic_ids: set[str] = qmeta["basic_ids"]
    basic_target: int = qmeta["basic_target_count"]

    entities, _ = _read_entity_directory(scan_db)
    ent = entities.get(entity_id) or {
        "entity_id": entity_id,
        "canonical_name": entity_id,
        "ticker": None,
        "market": None,
        "exchange": None,
        "security_id": None,
    }

    raw_rows: list[sqlite3.Row] = []
    if obs_db is not None and obs_db.is_file():
        try:
            conn = _open_readonly_sqlite(obs_db)
        except sqlite3.Error:
            conn = None
        if conn is not None:
            with contextlib.closing(conn):
                has_table = conn.execute(
                    "SELECT 1 FROM sqlite_master WHERE type='table' AND name='quick_scan_observation'"
                ).fetchone()
                if has_table is not None:
                    raw_rows = conn.execute(
                        """
                        SELECT observation_id, entity_id, security_id, question_id, scope,
                               observed_at, information_cutoff, provider, model_resolved,
                               answer_status, reported_score, qualification_status,
                               publication_status, import_sequence, payload_json
                        FROM quick_scan_observation
                        WHERE entity_id = ?
                        ORDER BY observed_at ASC, import_sequence ASC
                        """,
                        (entity_id,),
                    ).fetchall()

    formatted: list[dict[str, Any]] = []
    latest_by_qid: dict[str, dict[str, Any]] = {}

    for row in raw_rows:
        qid = str(row["question_id"] or "")
        meta = question_info.get(qid) or {}
        ans = _parse_answer_payload(row["payload_json"])
        coverage = ans.get("coverage") if isinstance(ans.get("coverage"), Mapping) else {}
        evidence_clean: list[dict[str, Any]] = []
        for ev in ans.get("evidence") or ():
            if not isinstance(ev, Mapping):
                continue
            url = ev.get("url")
            safe_url = (
                url
                if isinstance(url, str) and (url.startswith("https://") or url.startswith("http://"))
                else None
            )
            evidence_clean.append({
                "id": str(ev.get("id") or ""),
                "title": str(ev.get("title") or ""),
                "url": safe_url,
                "published_at": str(ev.get("published_at") or "") or None,
                "claim": str(ev.get("claim") or ""),
            })
        missing_fields = [str(x) for x in (ans.get("missing_fields") or ()) if isinstance(x, str) and x.strip()]
        watch_triggers = [str(x) for x in (ans.get("watch_triggers") or ()) if isinstance(x, str) and x.strip()]
        dim = str(meta.get("dimension") or "other")
        entry = {
            "observation_id": row["observation_id"],
            "question_id": qid,
            "question_text": meta.get("question_text") or qid,
            "module_id": meta.get("module_id") or "other",
            "module_name": meta.get("module_name") or "其他",
            "dimension": dim,
            "dimension_label": DIMENSION_LABELS.get(dim, dim),
            "stage": meta.get("stage") or ("basic" if qid in basic_ids else "specialized"),
            "scope": row["scope"] or meta.get("scope") or "entity",
            "answer_status": row["answer_status"],
            "reported_score": _safe_float(row["reported_score"]),
            "confidence": ans.get("confidence"),
            "trend": ans.get("trend"),
            "basis": ans.get("basis"),
            "information_as_of": ans.get("information_as_of") or row["information_cutoff"],
            "period_start": ans.get("period_start"),
            "period_end": ans.get("period_end"),
            "summary": str(ans.get("summary") or "").strip(),
            "counterevidence": str(ans.get("counterevidence") or "").strip() or None,
            "coverage_status": coverage.get("status"),
            "coverage_reason": coverage.get("reason"),
            "evidence": evidence_clean,
            "missing_fields": missing_fields,
            "watch_triggers": watch_triggers,
            "provider": row["provider"],
            "model_resolved": row["model_resolved"],
            "observed_at": row["observed_at"],
            "publication_status": row["publication_status"],
            "_order": meta.get("order", 99_999),
        }
        formatted.append(entry)
        latest_by_qid[qid] = entry

    selected = formatted if include_history else list(latest_by_qid.values())
    selected.sort(key=lambda item: (item["_order"], item["question_id"], item.get("observed_at") or ""))
    for item in selected:
        item.pop("_order", None)

    latest_values = list(latest_by_qid.values())
    scores = [item["reported_score"] for item in latest_values if item["reported_score"] is not None]
    dim_buckets: dict[str, list[float]] = defaultdict(list)
    models_seen: set[str] = set()
    latest_ts: str | None = None
    for item in latest_values:
        if item["reported_score"] is not None:
            dim_buckets[item["dimension"]].append(item["reported_score"])
        if isinstance(item.get("model_resolved"), str) and item["model_resolved"]:
            models_seen.add(item["model_resolved"])
        ts = item.get("observed_at")
        if isinstance(ts, str) and (latest_ts is None or ts > latest_ts):
            latest_ts = ts

    return {
        "schema_version": "iqs-company-answers/1",
        "observed_at": _utc_now_iso(),
        "score_semantics_note": SCORE_SEMANTICS_NOTE,
        "entity_id": entity_id,
        "canonical_name": ent.get("canonical_name") or entity_id,
        "ticker": ent.get("ticker"),
        "market": ent.get("market"),
        "exchange": ent.get("exchange"),
        "answered_count": len(latest_values),
        "basic_answered_count": (
            sum(1 for qid in latest_by_qid if qid in basic_ids)
            if basic_ids
            else min(len(latest_values), basic_target)
        ),
        "basic_target_count": basic_target,
        "scored_count": len(scores),
        "avg_reported_score": round(sum(scores) / len(scores), 2) if scores else None,
        "dimension_scores": {
            dim_key: round(sum(vals) / len(vals), 2)
            for dim_key, vals in sorted(dim_buckets.items())
            if vals
        },
        "models_used": sorted(models_seen),
        "latest_observed_at": latest_ts,
        "total_observations": len(raw_rows),
        "answers": selected,
    }
