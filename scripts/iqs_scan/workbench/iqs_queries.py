"""Shared mtime/WAL-cached read-only SQLite queries for ``scan_observations.sqlite``.

Replaces full-table Python ``json.loads`` scans and redundant double DB opens
across ``background_worker`` and ``dashboard_iqs_insights`` with SQLite
``ROW_NUMBER()`` window queries and ``json_extract()``, automatically
invalidating caches whenever the SQLite file or its ``-wal``/``-shm`` sidecars
change on disk.
"""
from __future__ import annotations

import contextlib
import math
import os
import sqlite3
import threading
from collections import defaultdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

COMPLETED_OBSERVATION_STATUSES = frozenset({
    "scored",
    "answered",
    "insufficient_evidence",
    "not_applicable",
    "ambiguous",
})

_CACHE_LOCK = threading.Lock()
_MAX_CACHE_ENTRIES = 64
_LATEST_ENTITY_CACHE: dict[tuple[Any, ...], dict[str, dict[str, dict[str, Any]]] | None] = {}
_MONITOR_BUNDLE_CACHE: dict[
    tuple[Any, ...],
    tuple[dict[str, dict[str, dict[str, Any]]] | None, tuple[int, int, int, str | None]],
] = {}
_LEADERBOARD_CACHE: dict[
    tuple[Any, ...],
    tuple[dict[str, dict[str, dict[str, Any]]], dict[str, frozenset[str]]],
] = {}


def clear_query_caches() -> None:
    """Clear all in-memory read-only SQLite query caches (primarily for tests)."""
    with _CACHE_LOCK:
        _LATEST_ENTITY_CACHE.clear()
        _MONITOR_BUNDLE_CACHE.clear()
        _LEADERBOARD_CACHE.clear()


def _stat_token(path: Path) -> tuple[int, int, int] | None:
    try:
        st = os.stat(path)
    except OSError:
        return None
    return (st.st_ino, st.st_mtime_ns, st.st_size)


def db_file_fingerprint(obs_db_path: Path | str | None) -> tuple[Any, ...] | None:
    """Return an O(1) filesystem fingerprint across DB + WAL + SHM, or None if absent."""
    if not obs_db_path:
        return None
    path = Path(obs_db_path)
    try:
        resolved = path.resolve()
    except OSError:
        return None
    main_tok = _stat_token(resolved)
    if main_tok is None:
        return None
    return (
        str(resolved),
        main_tok,
        _stat_token(resolved.with_name(resolved.name + "-wal")),
        _stat_token(resolved.with_name(resolved.name + "-shm")),
    )


def _open_readonly_sqlite(path: Path) -> sqlite3.Connection:
    uri = f"{path.resolve().as_uri()}?mode=ro"
    conn = sqlite3.connect(uri, uri=True, timeout=5.0)
    try:
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA query_only = ON")
        conn.execute("PRAGMA busy_timeout = 5000")
        return conn
    except Exception:
        conn.close()
        raise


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


def _safe_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    try:
        num = float(value)
    except (TypeError, ValueError):
        return None
    return num if math.isfinite(num) else None


def _table_columns(conn: sqlite3.Connection, table_name: str) -> set[str] | None:
    has_table = conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?",
        (table_name,),
    ).fetchone()
    if has_table is None:
        return None
    return {
        str(row[1])
        for row in conn.execute(f"PRAGMA table_info({table_name})").fetchall()
    }


def _cache_put(store: dict, key: Any, value: Any) -> None:
    with _CACHE_LOCK:
        if len(store) >= _MAX_CACHE_ENTRIES and key not in store:
            store.pop(next(iter(store)))
        store[key] = value


def _query_latest_entity_observations(
    conn: sqlite3.Connection,
    columns: set[str],
) -> dict[str, dict[str, dict[str, Any]]]:
    placeholders = ",".join("?" for _ in COMPLETED_OBSERVATION_STATUSES)
    order_tie = "import_sequence DESC, rowid DESC" if "import_sequence" in columns else "rowid DESC"
    has_payload = "payload_json" in columns
    score_select = "reported_score" if "reported_score" in columns else "NULL AS reported_score"
    if has_payload:
        json_select = (
            "CASE WHEN json_valid(payload_json) THEN json_extract(payload_json, '$.question_definition_sha256') END AS def_sha, "
            "CASE WHEN json_valid(payload_json) THEN json_extract(payload_json, '$.question_semantic_sha256') END AS sem_sha, "
            "CASE WHEN json_valid(payload_json) THEN json_extract(payload_json, '$.module_package_id') END AS pkg_id, "
            "CASE WHEN json_valid(payload_json) THEN json_extract(payload_json, '$.module_release_id') END AS rel_id"
        )
    else:
        json_select = "NULL AS def_sha, NULL AS sem_sha, NULL AS pkg_id, NULL AS rel_id"

    sql = f"""
    WITH ranked AS (
        SELECT
            entity_id,
            question_id,
            observed_at,
            answer_status,
            {score_select},
            {json_select},
            ROW_NUMBER() OVER (
                PARTITION BY entity_id, question_id
                ORDER BY observed_at DESC, {order_tie}
            ) AS rn
        FROM quick_scan_observation
        WHERE answer_status IN ({placeholders})
          AND entity_id IS NOT NULL AND entity_id != ''
          AND question_id IS NOT NULL AND question_id != ''
    )
    SELECT entity_id, question_id, observed_at, answer_status, reported_score, def_sha, sem_sha, pkg_id, rel_id
    FROM ranked
    WHERE rn = 1
    """
    rows = conn.execute(sql, sorted(COMPLETED_OBSERVATION_STATUSES)).fetchall()

    latest: dict[str, dict[str, dict[str, Any]]] = {}
    for row in rows:
        entity_id = row["entity_id"]
        question_id = row["question_id"]
        if not isinstance(entity_id, str) or not entity_id or not isinstance(question_id, str) or not question_id:
            continue
        obs_dt = _parse_utc_timestamp(row["observed_at"])
        if obs_dt is None:
            continue
        raw_def = row["def_sha"]
        raw_sem = row["sem_sha"]
        raw_pkg = row["pkg_id"]
        raw_rel = row["rel_id"]
        latest.setdefault(entity_id, {})[question_id] = {
            "observed_at": obs_dt,
            "answer_status": str(row["answer_status"]),
            "reported_score": _safe_float(row["reported_score"]),
            "definition_sha256": raw_def if isinstance(raw_def, str) and raw_def else None,
            "semantic_sha256": raw_sem if isinstance(raw_sem, str) and raw_sem else None,
            "module_package_id": raw_pkg if isinstance(raw_pkg, str) and raw_pkg else None,
            "module_release_id": raw_rel if isinstance(raw_rel, str) and raw_rel else None,
        }
    return latest


def _query_observation_totals(conn: sqlite3.Connection) -> tuple[int, int, int, str | None]:
    placeholders = ",".join("?" for _ in COMPLETED_OBSERVATION_STATUSES)
    row = conn.execute(
        f"""
        SELECT
            COUNT(DISTINCT entity_id) AS ents,
            COUNT(*) AS obs,
            COUNT(
                DISTINCT CASE
                    WHEN answer_status IN ({placeholders})
                    THEN entity_id || char(31) || question_id
                END
            ) AS unique_obs,
            MAX(observed_at) AS latest
        FROM quick_scan_observation
        """,
        sorted(COMPLETED_OBSERVATION_STATUSES),
    ).fetchone()
    if row is None:
        return 0, 0, 0, None
    return (
        int(row["ents"] or 0),
        int(row["obs"] or 0),
        int(row["unique_obs"] or 0),
        row["latest"],
    )


def read_latest_entity_observations_cached(
    obs_db_path: Path | str | None,
) -> dict[str, dict[str, dict[str, Any]]] | None:
    """Read latest terminal observation per ``(entity_id, question_id)`` via SQL ``ROW_NUMBER()``."""
    fp = db_file_fingerprint(obs_db_path)
    if fp is None:
        return None
    with _CACHE_LOCK:
        if fp in _LATEST_ENTITY_CACHE:
            return _LATEST_ENTITY_CACHE[fp]

    path = Path(obs_db_path)  # type: ignore[arg-type]
    conn = _open_readonly_sqlite(path)
    with contextlib.closing(conn):
        cols = _table_columns(conn, "quick_scan_observation")
        if cols is None:
            result = None
        else:
            result = _query_latest_entity_observations(conn, cols)

    if db_file_fingerprint(obs_db_path) == fp:
        _cache_put(_LATEST_ENTITY_CACHE, fp, result)
    return result


def read_observations_summary_and_latest_cached(
    obs_db_path: Path | str | None,
) -> tuple[dict[str, dict[str, dict[str, Any]]] | None, tuple[int, int, int, str | None]]:
    """Single-open cached read returning ``(latest_by_entity, (companies, total, unique, latest_ts))``."""
    fp = db_file_fingerprint(obs_db_path)
    if fp is None:
        return None, (0, 0, 0, None)
    with _CACHE_LOCK:
        if fp in _MONITOR_BUNDLE_CACHE:
            return _MONITOR_BUNDLE_CACHE[fp]

    path = Path(obs_db_path)  # type: ignore[arg-type]
    conn = _open_readonly_sqlite(path)
    with contextlib.closing(conn):
        cols = _table_columns(conn, "quick_scan_observation")
        totals: tuple[int, int, int, str | None]
        if cols is None:
            latest = None
            totals = (0, 0, 0, None)
        else:
            totals = _query_observation_totals(conn)
            latest = _query_latest_entity_observations(conn, cols)

    bundle = (latest, totals)
    if db_file_fingerprint(obs_db_path) == fp:
        _cache_put(_MONITOR_BUNDLE_CACHE, fp, bundle)
        _cache_put(_LATEST_ENTITY_CACHE, fp, latest)
    return bundle


def read_leaderboard_observations_cached(
    obs_db_path: Path | str | None,
    *,
    selected_qid: str = "",
) -> tuple[dict[str, dict[str, dict[str, Any]]], dict[str, frozenset[str]]]:
    """Read latest completed observation per ``(entity_id, question_id)`` for leaderboard via SQL ``ROW_NUMBER()``."""
    fp = db_file_fingerprint(obs_db_path)
    if fp is None:
        return {}, {}
    cache_key = (fp, selected_qid)
    with _CACHE_LOCK:
        cached = _LEADERBOARD_CACHE.get(cache_key)
    if cached is not None:
        return cached

    path = Path(obs_db_path)  # type: ignore[arg-type]
    latest_by_entity: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    question_company_counts_mut: dict[str, set[str]] = defaultdict(set)

    try:
        conn = _open_readonly_sqlite(path)
    except sqlite3.Error:
        return {}, {}

    with contextlib.closing(conn):
        try:
            cols = _table_columns(conn, "quick_scan_observation")
            if cols is None:
                return {}, {}
            placeholders = ",".join("?" for _ in COMPLETED_OBSERVATION_STATUSES)
            order_tie = "import_sequence DESC, rowid DESC" if "import_sequence" in cols else "rowid DESC"
            params: list[Any] = []
            if "payload_json" in cols:
                confidence_select = (
                    "CASE WHEN payload_json IS NOT NULL AND json_valid(payload_json) "
                    "THEN COALESCE(json_extract(payload_json, '$.answer.confidence'), "
                    "json_extract(payload_json, '$.confidence')) ELSE NULL END AS confidence"
                )
                trend_select = (
                    "CASE WHEN payload_json IS NOT NULL AND json_valid(payload_json) "
                    "THEN COALESCE(json_extract(payload_json, '$.answer.trend'), "
                    "json_extract(payload_json, '$.trend')) ELSE NULL END AS trend"
                )
                if selected_qid:
                    payload_select = "CASE WHEN question_id = ? THEN payload_json ELSE NULL END AS payload_json"
                    params.append(selected_qid)
                else:
                    payload_select = "NULL AS payload_json"
            else:
                confidence_select = "NULL AS confidence"
                trend_select = "NULL AS trend"
                payload_select = "NULL AS payload_json"
            params.extend(sorted(COMPLETED_OBSERVATION_STATUSES))

            sql = f"""
            WITH ranked AS (
                SELECT
                    entity_id,
                    question_id,
                    observed_at,
                    provider,
                    model_resolved,
                    answer_status,
                    reported_score,
                    {confidence_select},
                    {trend_select},
                    {payload_select},
                    ROW_NUMBER() OVER (
                        PARTITION BY entity_id, question_id
                        ORDER BY observed_at DESC, {order_tie}
                    ) AS rn
                FROM quick_scan_observation
                WHERE answer_status IN ({placeholders})
                  AND entity_id IS NOT NULL AND entity_id != ''
                  AND question_id IS NOT NULL AND question_id != ''
            )
            SELECT entity_id, question_id, observed_at, provider, model_resolved,
                   answer_status, reported_score, confidence, trend, payload_json
            FROM ranked
            WHERE rn = 1
            """
            rows = conn.execute(sql, params).fetchall()
            for row in rows:
                eid = str(row["entity_id"] or "")
                qid = str(row["question_id"] or "")
                if not eid or not qid:
                    continue
                conf_val = row["confidence"]
                trend_val = row["trend"]
                rec: dict[str, Any] = {
                    "question_id": qid,
                    "observed_at": row["observed_at"],
                    "provider": row["provider"],
                    "model_resolved": row["model_resolved"],
                    "answer_status": str(row["answer_status"] or ""),
                    "reported_score": _safe_float(row["reported_score"]),
                    "confidence": conf_val if isinstance(conf_val, str) and conf_val else None,
                    "trend": trend_val if isinstance(trend_val, str) and trend_val else None,
                }
                if selected_qid and qid == selected_qid:
                    rec["payload_json"] = row["payload_json"]
                latest_by_entity[eid][qid] = rec
                question_company_counts_mut[qid].add(eid)
        except sqlite3.Error:
            return {}, {}

    frozen_counts = {qid: frozenset(eids) for qid, eids in question_company_counts_mut.items()}
    result = (dict(latest_by_entity), frozen_counts)
    if db_file_fingerprint(obs_db_path) == fp:
        _cache_put(_LEADERBOARD_CACHE, cache_key, result)
    return result
