"""WAL SQLite mutable state store for the InvestQuickScan workbench.

Replaces full-file atomic rewrites of a multi-megabyte ``dashboard.local.json``
on every bundle registration with an O(1) WAL SQLite database
(``<state_root>/workbench.sqlite``) storing mutable:

- ``execution_bundles``
- ``runs``
- ``jobs``
- ``background_ticks``
- ``entity_cooldowns``

Read-only queries return empty collections without creating files when
``workbench.sqlite`` does not yet exist. Transparent one-time import syncs
existing ``dashboard.local.json`` ``execution_bundles`` and ``state_root`` JSON
records without data loss and without modifying ``dashboard.local.json`` unless
explicitly requested.
"""
from __future__ import annotations

import contextlib
import json
import logging
import os
import shutil
import sqlite3
import threading
from collections.abc import Iterable, Mapping, Sequence
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from ..foundation.api import atomic_write_json

_LOGGER = logging.getLogger(__name__)

WORKBENCH_DB_FILENAME = "workbench.sqlite"
WORKBENCH_SCHEMA_VERSION = "1.0.0"

_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS workbench_meta (
    key TEXT PRIMARY KEY,
    value TEXT NOT NULL,
    updated_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS execution_bundles (
    bundle_id TEXT PRIMARY KEY,
    entity_id TEXT,
    scope TEXT,
    scope_id TEXT,
    company TEXT,
    payload_json TEXT NOT NULL,
    source TEXT NOT NULL DEFAULT 'runtime',
    created_at TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_execution_bundles_entity ON execution_bundles(entity_id);

CREATE TABLE IF NOT EXISTS runs (
    run_id TEXT PRIMARY KEY,
    bundle_id TEXT,
    entity_id TEXT,
    process_state TEXT,
    launcher_state TEXT,
    started_at TEXT,
    finished_at TEXT,
    payload_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_runs_bundle ON runs(bundle_id);
CREATE INDEX IF NOT EXISTS idx_runs_state ON runs(process_state, launcher_state);

CREATE TABLE IF NOT EXISTS jobs (
    job_id TEXT PRIMARY KEY,
    job_kind TEXT NOT NULL,
    entity_id TEXT,
    state TEXT,
    pid INTEGER,
    started_at TEXT,
    finished_at TEXT,
    payload_json TEXT NOT NULL,
    updated_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_jobs_kind_state ON jobs(job_kind, state);

CREATE TABLE IF NOT EXISTS background_ticks (
    tick_id TEXT PRIMARY KEY,
    started_at TEXT,
    finished_at TEXT,
    status TEXT,
    stop_reason TEXT,
    active_stage TEXT,
    payload_json TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_background_ticks_finished ON background_ticks(finished_at DESC);

CREATE TABLE IF NOT EXISTS entity_cooldowns (
    entity_id TEXT NOT NULL,
    stage TEXT NOT NULL DEFAULT 'basic',
    cooldown_kind TEXT NOT NULL,
    failure_count INTEGER NOT NULL DEFAULT 1,
    last_failure_at TEXT NOT NULL,
    expires_at TEXT NOT NULL,
    last_error_code TEXT,
    updated_at TEXT NOT NULL,
    PRIMARY KEY (entity_id, stage)
);
CREATE INDEX IF NOT EXISTS idx_entity_cooldowns_expires ON entity_cooldowns(expires_at);
"""

_INIT_LOCK = threading.Lock()
_INITIALIZED_DBS: set[tuple[str, int]] = set()


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _canonical_json(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def _stat_token(path: Path) -> tuple[int, int, int] | None:
    try:
        st = os.stat(path)
    except OSError:
        return None
    return (st.st_ino, st.st_mtime_ns, st.st_size)


class WorkbenchStore:
    """WAL SQLite backing store for mutable workbench state under ``state_root``."""

    def __init__(self, state_root: Path | str):
        self.state_root = Path(state_root)
        self.db_path = self.state_root / WORKBENCH_DB_FILENAME

    def exists(self) -> bool:
        return self.db_path.is_file()

    def file_fingerprint(self) -> tuple[Any, ...] | None:
        """O(1) stat fingerprint across main DB + WAL + SHM for cross-process cache invalidation."""
        main_tok = _stat_token(self.db_path)
        if main_tok is None:
            return None
        return (
            main_tok,
            _stat_token(self.db_path.with_name(self.db_path.name + "-wal")),
            _stat_token(self.db_path.with_name(self.db_path.name + "-shm")),
        )

    def _connect_readonly(self) -> sqlite3.Connection | None:
        if not self.db_path.is_file():
            return None
        resolved = self.db_path.resolve()
        conn = sqlite3.connect(f"file:{resolved.as_posix()}?mode=ro", uri=True, timeout=5.0)
        try:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA query_only = ON")
            conn.execute("PRAGMA busy_timeout = 5000")
            return conn
        except Exception:
            conn.close()
            raise

    def _connect_readwrite(self) -> sqlite3.Connection:
        self.state_root.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(self.db_path), timeout=5.0)
        try:
            conn.row_factory = sqlite3.Row
            conn.execute("PRAGMA journal_mode = WAL")
            conn.execute("PRAGMA synchronous = NORMAL")
            conn.execute("PRAGMA busy_timeout = 5000")
            conn.execute("PRAGMA foreign_keys = ON")
            self._ensure_schema(conn)
            return conn
        except Exception:
            conn.close()
            raise

    def _ensure_schema(self, conn: sqlite3.Connection) -> None:
        try:
            ino = os.stat(self.db_path).st_ino
        except OSError:
            ino = 0
        key = (str(self.db_path.resolve()), ino)
        with _INIT_LOCK:
            if key in _INITIALIZED_DBS:
                return
        conn.executescript(_SCHEMA_SQL)
        now = _utc_now_iso()
        conn.execute(
            "INSERT OR IGNORE INTO workbench_meta(key, value, updated_at) VALUES ('schema_version', ?, ?)",
            (WORKBENCH_SCHEMA_VERSION, now),
        )
        conn.commit()
        with _INIT_LOCK:
            _INITIALIZED_DBS.add(key)

    def get_meta(self, key: str) -> str | None:
        conn = self._connect_readonly()
        if conn is None:
            return None
        with contextlib.closing(conn):
            try:
                row = conn.execute("SELECT value FROM workbench_meta WHERE key = ?", (key,)).fetchone()
                return str(row["value"]) if row is not None else None
            except sqlite3.Error:
                return None

    def set_meta(self, key: str, value: str) -> None:
        conn = self._connect_readwrite()
        with contextlib.closing(conn):
            conn.execute(
                "INSERT INTO workbench_meta(key, value, updated_at) VALUES (?, ?, ?) "
                "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                (key, value, _utc_now_iso()),
            )
            conn.commit()

    # ------------------------------------------------------------------
    # execution_bundles
    # ------------------------------------------------------------------
    def list_bundles(self) -> dict[str, dict[str, Any]]:
        conn = self._connect_readonly()
        if conn is None:
            return {}
        with contextlib.closing(conn):
            try:
                rows = conn.execute(
                    "SELECT bundle_id, payload_json FROM execution_bundles ORDER BY bundle_id ASC"
                ).fetchall()
            except sqlite3.Error:
                return {}
        out: dict[str, dict[str, Any]] = {}
        for row in rows:
            try:
                doc = json.loads(row["payload_json"])
            except ValueError:
                continue
            if isinstance(doc, dict):
                out[str(row["bundle_id"])] = doc
        return out

    def get_bundle(self, bundle_id: str) -> dict[str, Any] | None:
        conn = self._connect_readonly()
        if conn is None:
            return None
        with contextlib.closing(conn):
            try:
                row = conn.execute(
                    "SELECT payload_json FROM execution_bundles WHERE bundle_id = ?",
                    (bundle_id,),
                ).fetchone()
            except sqlite3.Error:
                return None
        if row is None:
            return None
        try:
            doc = json.loads(row["payload_json"])
            return doc if isinstance(doc, dict) else None
        except ValueError:
            return None

    def count_bundles(self) -> int:
        conn = self._connect_readonly()
        if conn is None:
            return 0
        with contextlib.closing(conn):
            try:
                row = conn.execute("SELECT COUNT(*) FROM execution_bundles").fetchone()
                return int(row[0]) if row else 0
            except sqlite3.Error:
                return 0

    def put_bundles(
        self,
        bundles: Mapping[str, Mapping[str, Any]],
        *,
        source: str = "runtime",
        seed_existing: Mapping[str, Mapping[str, Any]] | None = None,
    ) -> list[str]:
        """Atomically register new execution bundles (optionally seeding existing JSON bundles first).

        Raises ``ValueError('prepared_bundle_conflict')`` if an existing bundle
        with the same ``bundle_id`` has different contents.
        """
        if not bundles:
            return []
        conn = self._connect_readwrite()
        now = _utc_now_iso()
        inserted_ids: list[str] = []
        with contextlib.closing(conn):
            conn.execute("BEGIN IMMEDIATE")
            try:
                if seed_existing:
                    for bid, bdoc in seed_existing.items():
                        if not isinstance(bid, str) or not isinstance(bdoc, Mapping):
                            continue
                        payload = _canonical_json(dict(bdoc))
                        conn.execute(
                            "INSERT OR IGNORE INTO execution_bundles "
                            "(bundle_id, entity_id, scope, scope_id, company, payload_json, source, created_at, updated_at) "
                            "VALUES (?, ?, ?, ?, ?, ?, 'config_import', ?, ?)",
                            (
                                bid,
                                bdoc.get("entity_id"),
                                bdoc.get("scope"),
                                bdoc.get("scope_id"),
                                bdoc.get("company"),
                                payload,
                                now,
                                now,
                            ),
                        )

                for bid, bdoc in bundles.items():
                    if not isinstance(bid, str) or not isinstance(bdoc, Mapping):
                        raise ValueError("invalid_bundle")
                    payload = _canonical_json(dict(bdoc))
                    existing = conn.execute(
                        "SELECT payload_json FROM execution_bundles WHERE bundle_id = ?",
                        (bid,),
                    ).fetchone()
                    if existing is not None:
                        try:
                            existing_obj = json.loads(existing["payload_json"])
                        except ValueError:
                            existing_obj = None
                        if existing_obj != dict(bdoc):
                            raise ValueError("prepared_bundle_conflict")
                        inserted_ids.append(bid)
                        continue
                    conn.execute(
                        "INSERT INTO execution_bundles "
                        "(bundle_id, entity_id, scope, scope_id, company, payload_json, source, created_at, updated_at) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            bid,
                            bdoc.get("entity_id"),
                            bdoc.get("scope"),
                            bdoc.get("scope_id"),
                            bdoc.get("company"),
                            payload,
                            source,
                            now,
                            now,
                        ),
                    )
                    inserted_ids.append(bid)
                conn.commit()
            except Exception:
                conn.rollback()
                raise
        return inserted_ids

    def replace_bundles(
        self,
        bundles: Mapping[str, Mapping[str, Any]],
        *,
        source: str = "setup",
    ) -> int:
        """Replace the full execution_bundles table atomically (used by explicit setup saves)."""
        conn = self._connect_readwrite()
        now = _utc_now_iso()
        with contextlib.closing(conn):
            conn.execute("BEGIN IMMEDIATE")
            try:
                conn.execute("DELETE FROM execution_bundles")
                count = 0
                for bid, bdoc in bundles.items():
                    if not isinstance(bid, str) or not isinstance(bdoc, Mapping):
                        continue
                    conn.execute(
                        "INSERT INTO execution_bundles "
                        "(bundle_id, entity_id, scope, scope_id, company, payload_json, source, created_at, updated_at) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                        (
                            bid,
                            bdoc.get("entity_id"),
                            bdoc.get("scope"),
                            bdoc.get("scope_id"),
                            bdoc.get("company"),
                            _canonical_json(dict(bdoc)),
                            source,
                            now,
                            now,
                        ),
                    )
                    count += 1
                conn.commit()
                return count
            except Exception:
                conn.rollback()
                raise

    def import_bundles_if_needed(
        self,
        bundles: Mapping[str, Mapping[str, Any]],
        *,
        config_sha256: str | None = None,
    ) -> int:
        """Transparently one-time import execution_bundles from dashboard.local.json."""
        if not bundles:
            return 0
        if config_sha256 and self.get_meta("last_imported_config_sha256") == config_sha256:
            return 0
        conn = self._connect_readwrite()
        now = _utc_now_iso()
        imported = 0
        with contextlib.closing(conn):
            conn.execute("BEGIN IMMEDIATE")
            try:
                for bid, bdoc in bundles.items():
                    if not isinstance(bid, str) or not isinstance(bdoc, Mapping):
                        continue
                    cur = conn.execute(
                        "INSERT OR IGNORE INTO execution_bundles "
                        "(bundle_id, entity_id, scope, scope_id, company, payload_json, source, created_at, updated_at) "
                        "VALUES (?, ?, ?, ?, ?, ?, 'config_import', ?, ?)",
                        (
                            bid,
                            bdoc.get("entity_id"),
                            bdoc.get("scope"),
                            bdoc.get("scope_id"),
                            bdoc.get("company"),
                            _canonical_json(dict(bdoc)),
                            now,
                            now,
                        ),
                    )
                    if cur.rowcount > 0:
                        imported += 1
                if config_sha256:
                    conn.execute(
                        "INSERT INTO workbench_meta(key, value, updated_at) VALUES ('last_imported_config_sha256', ?, ?) "
                        "ON CONFLICT(key) DO UPDATE SET value=excluded.value, updated_at=excluded.updated_at",
                        (config_sha256, now),
                    )
                conn.commit()
            except Exception:
                conn.rollback()
                raise
        return imported

    # ------------------------------------------------------------------
    # runs
    # ------------------------------------------------------------------
    def upsert_run(self, record: Mapping[str, Any]) -> None:
        run_id = record.get("run_id")
        if not isinstance(run_id, str) or not run_id:
            return
        conn = self._connect_readwrite()
        now = _utc_now_iso()
        with contextlib.closing(conn):
            conn.execute(
                "INSERT INTO runs "
                "(run_id, bundle_id, entity_id, process_state, launcher_state, started_at, finished_at, payload_json, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(run_id) DO UPDATE SET "
                "bundle_id=excluded.bundle_id, entity_id=excluded.entity_id, "
                "process_state=excluded.process_state, launcher_state=excluded.launcher_state, "
                "started_at=excluded.started_at, finished_at=excluded.finished_at, "
                "payload_json=excluded.payload_json, updated_at=excluded.updated_at",
                (
                    run_id,
                    record.get("bundle_id"),
                    record.get("entity_id"),
                    record.get("process_state"),
                    record.get("launcher_state"),
                    record.get("started_at"),
                    record.get("finished_at"),
                    _canonical_json(dict(record)),
                    now,
                ),
            )
            conn.commit()

    def get_run(self, run_id: str) -> dict[str, Any] | None:
        conn = self._connect_readonly()
        if conn is None:
            return None
        with contextlib.closing(conn):
            try:
                row = conn.execute("SELECT payload_json FROM runs WHERE run_id = ?", (run_id,)).fetchone()
            except sqlite3.Error:
                return None
        if row is None:
            return None
        try:
            doc = json.loads(row["payload_json"])
            return doc if isinstance(doc, dict) else None
        except ValueError:
            return None

    def list_runs(
        self,
        *,
        run_ids: Iterable[str] | None = None,
        bundle_ids: Iterable[str] | None = None,
        active_only: bool = False,
    ) -> list[dict[str, Any]]:
        conn = self._connect_readonly()
        if conn is None:
            return []
        clauses: list[str] = []
        params: list[Any] = []
        if run_ids is not None:
            id_list = [r for r in run_ids if isinstance(r, str) and r]
            if not id_list:
                return []
            clauses.append(f"run_id IN ({','.join('?' for _ in id_list)})")
            params.extend(id_list)
        if bundle_ids is not None:
            b_list = [b for b in bundle_ids if isinstance(b, str) and b]
            if not b_list:
                return []
            clauses.append(f"bundle_id IN ({','.join('?' for _ in b_list)})")
            params.extend(b_list)
        if active_only:
            clauses.append("process_state IN ('running', 'starting', 'needs_original_inspection')")
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        with contextlib.closing(conn):
            try:
                rows = conn.execute(
                    f"SELECT payload_json FROM runs{where} ORDER BY started_at DESC, run_id ASC",
                    params,
                ).fetchall()
            except sqlite3.Error:
                return []
        out: list[dict[str, Any]] = []
        for row in rows:
            try:
                doc = json.loads(row["payload_json"])
            except ValueError:
                continue
            if isinstance(doc, dict):
                out.append(doc)
        return out

    def sync_runs_from_dir(self, runs_dir: Path | None = None) -> int:
        target = Path(runs_dir) if runs_dir is not None else self.state_root
        if not target.is_dir():
            return 0
        paths = sorted(target.glob("run-*.json"))
        if not paths:
            return 0
        conn = self._connect_readwrite()
        now = _utc_now_iso()
        imported = 0
        with contextlib.closing(conn):
            conn.execute("BEGIN IMMEDIATE")
            try:
                for path in paths:
                    try:
                        doc = json.loads(path.read_text(encoding="utf-8-sig"))
                    except (OSError, ValueError):
                        continue
                    if not isinstance(doc, dict) or doc.get("run_id") != path.stem:
                        continue
                    conn.execute(
                        "INSERT INTO runs "
                        "(run_id, bundle_id, entity_id, process_state, launcher_state, started_at, finished_at, payload_json, updated_at) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
                        "ON CONFLICT(run_id) DO UPDATE SET "
                        "bundle_id=excluded.bundle_id, entity_id=excluded.entity_id, "
                        "process_state=excluded.process_state, launcher_state=excluded.launcher_state, "
                        "started_at=excluded.started_at, finished_at=excluded.finished_at, "
                        "payload_json=excluded.payload_json, updated_at=excluded.updated_at",
                        (
                            doc["run_id"],
                            doc.get("bundle_id"),
                            doc.get("entity_id"),
                            doc.get("process_state"),
                            doc.get("launcher_state"),
                            doc.get("started_at"),
                            doc.get("finished_at"),
                            _canonical_json(doc),
                            now,
                        ),
                    )
                    imported += 1
                conn.commit()
            except Exception:
                conn.rollback()
                raise
        return imported

    # ------------------------------------------------------------------
    # jobs (preparation / delivery / batch)
    # ------------------------------------------------------------------
    def upsert_job(self, job_kind: str, record: Mapping[str, Any]) -> None:
        job_id = record.get("job_id") or record.get("batch_id")
        if not isinstance(job_id, str) or not job_id:
            return
        entity_id = record.get("entity_id")
        if not entity_id and isinstance(record.get("selection"), Mapping):
            entity_id = record["selection"].get("entity_id")
        pid_raw = record.get("pid")
        pid_val = pid_raw if isinstance(pid_raw, int) and not isinstance(pid_raw, bool) else None
        conn = self._connect_readwrite()
        now = _utc_now_iso()
        with contextlib.closing(conn):
            conn.execute(
                "INSERT INTO jobs "
                "(job_id, job_kind, entity_id, state, pid, started_at, finished_at, payload_json, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(job_id) DO UPDATE SET "
                "job_kind=excluded.job_kind, entity_id=excluded.entity_id, state=excluded.state, "
                "pid=excluded.pid, started_at=excluded.started_at, finished_at=excluded.finished_at, "
                "payload_json=excluded.payload_json, updated_at=excluded.updated_at",
                (
                    job_id,
                    job_kind,
                    entity_id,
                    record.get("state"),
                    pid_val,
                    record.get("created_at") or record.get("started_at"),
                    record.get("finished_at"),
                    _canonical_json(dict(record)),
                    now,
                ),
            )
            conn.commit()

    def list_jobs(
        self,
        *,
        job_kind: str | None = None,
        active_only: bool = False,
    ) -> list[dict[str, Any]]:
        conn = self._connect_readonly()
        if conn is None:
            return []
        clauses: list[str] = []
        params: list[Any] = []
        if job_kind is not None:
            clauses.append("job_kind = ?")
            params.append(job_kind)
        if active_only:
            clauses.append("finished_at IS NULL AND state IN ('preparing', 'registration_in_progress', 'running', 'draining')")
        where = f" WHERE {' AND '.join(clauses)}" if clauses else ""
        with contextlib.closing(conn):
            try:
                rows = conn.execute(
                    f"SELECT payload_json FROM jobs{where} ORDER BY updated_at DESC, job_id ASC",
                    params,
                ).fetchall()
            except sqlite3.Error:
                return []
        out: list[dict[str, Any]] = []
        for row in rows:
            try:
                doc = json.loads(row["payload_json"])
            except ValueError:
                continue
            if isinstance(doc, dict):
                out.append(doc)
        return out

    def sync_jobs_from_dir(self, state_root: Path | None = None) -> int:
        root = Path(state_root) if state_root is not None else self.state_root
        sources = (
            ("preparation", root / "preparation-jobs", "prepjob_*.json"),
            ("delivery", root / "delivery-jobs", "deliveryjob_*.json"),
            ("batch", root / "batches", "batch_*.json"),
        )
        imported = 0
        for kind, folder, pattern in sources:
            if not folder.is_dir():
                continue
            for path in sorted(folder.glob(pattern)):
                try:
                    doc = json.loads(path.read_text(encoding="utf-8-sig"))
                except (OSError, ValueError):
                    continue
                if isinstance(doc, dict):
                    self.upsert_job(kind, doc)
                    imported += 1
        return imported

    # ------------------------------------------------------------------
    # background_ticks
    # ------------------------------------------------------------------
    def append_tick(self, payload: Mapping[str, Any]) -> None:
        tick_id = payload.get("tick_id")
        if not isinstance(tick_id, str) or not tick_id:
            return
        conn = self._connect_readwrite()
        with contextlib.closing(conn):
            conn.execute(
                "INSERT INTO background_ticks "
                "(tick_id, started_at, finished_at, status, stop_reason, active_stage, payload_json) "
                "VALUES (?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(tick_id) DO UPDATE SET "
                "started_at=excluded.started_at, finished_at=excluded.finished_at, "
                "status=excluded.status, stop_reason=excluded.stop_reason, "
                "active_stage=excluded.active_stage, payload_json=excluded.payload_json",
                (
                    tick_id,
                    payload.get("started_at"),
                    payload.get("finished_at"),
                    payload.get("status"),
                    payload.get("stop_reason"),
                    payload.get("active_stage"),
                    _canonical_json(dict(payload)),
                ),
            )
            conn.commit()

    def list_ticks(self, *, limit: int | None = None) -> list[dict[str, Any]]:
        conn = self._connect_readonly()
        if conn is None:
            return []
        sql = "SELECT payload_json FROM background_ticks ORDER BY COALESCE(finished_at, started_at) ASC, tick_id ASC"
        params: list[Any] = []
        if isinstance(limit, int) and limit > 0:
            sql = (
                "SELECT payload_json FROM ("
                "SELECT payload_json, COALESCE(finished_at, started_at) AS ts, tick_id "
                "FROM background_ticks ORDER BY ts DESC, tick_id DESC LIMIT ?"
                ") ORDER BY ts ASC, tick_id ASC"
            )
            params.append(limit)
        with contextlib.closing(conn):
            try:
                rows = conn.execute(sql, params).fetchall()
            except sqlite3.Error:
                return []
        out: list[dict[str, Any]] = []
        for row in rows:
            try:
                doc = json.loads(row["payload_json"])
            except ValueError:
                continue
            if isinstance(doc, dict):
                out.append(doc)
        return out

    def latest_tick(self) -> dict[str, Any] | None:
        ticks = self.list_ticks(limit=1)
        return ticks[-1] if ticks else None

    def sync_ticks_from_jsonl(self, state_root: Path | None = None) -> int:
        root = Path(state_root) if state_root is not None else self.state_root
        runs_path = root / "iqs-background-runs.jsonl"
        status_path = root / "iqs-background-status.json"
        records: list[dict[str, Any]] = []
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
                    if isinstance(item, dict) and isinstance(item.get("tick_id"), str):
                        records.append(item)
            except OSError:
                pass
        if status_path.is_file():
            try:
                doc = json.loads(status_path.read_text(encoding="utf-8-sig"))
                if isinstance(doc, dict) and isinstance(doc.get("tick_id"), str):
                    records.append(doc)
            except (OSError, ValueError):
                pass
        if not records:
            return 0
        conn = self._connect_readwrite()
        imported = 0
        with contextlib.closing(conn):
            conn.execute("BEGIN IMMEDIATE")
            try:
                for item in records:
                    conn.execute(
                        "INSERT OR IGNORE INTO background_ticks "
                        "(tick_id, started_at, finished_at, status, stop_reason, active_stage, payload_json) "
                        "VALUES (?, ?, ?, ?, ?, ?, ?)",
                        (
                            item["tick_id"],
                            item.get("started_at"),
                            item.get("finished_at"),
                            item.get("status"),
                            item.get("stop_reason"),
                            item.get("active_stage"),
                            _canonical_json(item),
                        ),
                    )
                    imported += 1
                conn.commit()
            except Exception:
                conn.rollback()
                raise
        return imported

    # ------------------------------------------------------------------
    # entity_cooldowns
    # ------------------------------------------------------------------
    def upsert_entity_cooldown(
        self,
        *,
        entity_id: str,
        stage: str,
        cooldown_kind: str,
        failure_count: int,
        last_failure_at: str,
        expires_at: str,
        last_error_code: str | None = None,
    ) -> None:
        conn = self._connect_readwrite()
        now = _utc_now_iso()
        with contextlib.closing(conn):
            conn.execute(
                "INSERT INTO entity_cooldowns "
                "(entity_id, stage, cooldown_kind, failure_count, last_failure_at, expires_at, last_error_code, updated_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?) "
                "ON CONFLICT(entity_id, stage) DO UPDATE SET "
                "cooldown_kind=excluded.cooldown_kind, failure_count=excluded.failure_count, "
                "last_failure_at=excluded.last_failure_at, expires_at=excluded.expires_at, "
                "last_error_code=excluded.last_error_code, updated_at=excluded.updated_at",
                (
                    entity_id,
                    stage,
                    cooldown_kind,
                    max(1, int(failure_count)),
                    last_failure_at,
                    expires_at,
                    last_error_code,
                    now,
                ),
            )
            conn.commit()

    def clear_entity_cooldown(self, entity_id: str, *, stage: str | None = None) -> None:
        if not self.exists():
            return
        conn = self._connect_readwrite()
        with contextlib.closing(conn):
            if stage is None:
                conn.execute("DELETE FROM entity_cooldowns WHERE entity_id = ?", (entity_id,))
            else:
                conn.execute(
                    "DELETE FROM entity_cooldowns WHERE entity_id = ? AND stage = ?",
                    (entity_id, stage),
                )
            conn.commit()

    def list_active_cooldowns(
        self,
        *,
        now_utc: datetime | None = None,
        stage: str | None = None,
    ) -> dict[str, dict[str, Any]]:
        conn = self._connect_readonly()
        if conn is None:
            return {}
        ref = (now_utc or datetime.now(timezone.utc)).astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        params: list[Any] = [ref]
        sql = (
            "SELECT entity_id, stage, cooldown_kind, failure_count, last_failure_at, expires_at, last_error_code "
            "FROM entity_cooldowns WHERE expires_at > ?"
        )
        if stage is not None:
            sql += " AND stage = ?"
            params.append(stage)
        with contextlib.closing(conn):
            try:
                rows = conn.execute(sql, params).fetchall()
            except sqlite3.Error:
                return {}
        return {
            str(row["entity_id"]): {
                "entity_id": str(row["entity_id"]),
                "stage": str(row["stage"]),
                "cooldown_kind": str(row["cooldown_kind"]),
                "failure_count": int(row["failure_count"]),
                "last_failure_at": str(row["last_failure_at"]),
                "expires_at": str(row["expires_at"]),
                "last_error_code": row["last_error_code"],
            }
            for row in rows
        }

    def record_tick_outcomes(
        self,
        payload: Mapping[str, Any],
        *,
        classify_fn: Any,
        cooldown_days: int = 3,
        transient_backoff_seconds: Sequence[int] = (300, 1800, 7200),
    ) -> None:
        """Persist tick receipt + update entity_cooldowns atomically."""
        self.append_tick(payload)
        companies = payload.get("companies")
        if not isinstance(companies, list) or not companies:
            return
        tick_stage = str(payload.get("active_stage") or "basic")
        tick_ts_str = str(payload.get("finished_at") or payload.get("started_at") or _utc_now_iso())
        for entry in companies:
            if not isinstance(entry, Mapping):
                continue
            eid = entry.get("entity_id")
            if not isinstance(eid, str) or not eid.strip():
                continue
            stage = str(entry.get("stage") or tick_stage)
            status = str(entry.get("status") or "")
            error_code = entry.get("error_code") if isinstance(entry.get("error_code"), str) else None
            if status in {"completed", "cached", "delivered"}:
                self.clear_entity_cooldown(eid, stage=stage)
                continue
            kind = classify_fn(status, error_code)
            if kind == "none" or cooldown_days <= 0:
                continue
            entry_ts_str = str(entry.get("finished_at") or tick_ts_str)
            try:
                entry_dt = datetime.fromisoformat(entry_ts_str.replace("Z", "+00:00"))
                if entry_dt.tzinfo is None:
                    entry_dt = entry_dt.replace(tzinfo=timezone.utc)
            except ValueError:
                entry_dt = datetime.now(timezone.utc)
            if kind == "permanent":
                expires = entry_dt + timedelta(days=cooldown_days)
                self.upsert_entity_cooldown(
                    entity_id=eid,
                    stage=stage,
                    cooldown_kind="permanent",
                    failure_count=1,
                    last_failure_at=entry_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    expires_at=expires.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    last_error_code=error_code,
                )
            else:
                prev_map = self.list_active_cooldowns(now_utc=datetime(1970, 1, 1, tzinfo=timezone.utc), stage=stage)
                prev = prev_map.get(eid)
                prev_cnt = (
                    int(prev["failure_count"])
                    if prev is not None and prev.get("cooldown_kind") == "transient"
                    else 0
                )
                next_cnt = prev_cnt + 1
                idx = min(next_cnt - 1, len(transient_backoff_seconds) - 1)
                backoff_secs = min(int(transient_backoff_seconds[idx]), cooldown_days * 86400)
                expires = entry_dt + timedelta(seconds=backoff_secs)
                self.upsert_entity_cooldown(
                    entity_id=eid,
                    stage=stage,
                    cooldown_kind="transient",
                    failure_count=next_cnt,
                    last_failure_at=entry_dt.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    expires_at=expires.strftime("%Y-%m-%dT%H:%M:%SZ"),
                    last_error_code=error_code,
                )


def migrate_workbench_state(
    config_path: Path | str,
    *,
    state_root: Path | str | None = None,
    create_backup: bool = True,
    strip_json_bundles: bool = False,
) -> dict[str, Any]:
    """Migrate dashboard.local.json + state_root JSON artifacts into WAL workbench.sqlite.

    By default ``strip_json_bundles=False`` so ``dashboard.local.json`` stays
    100% backward-compatible on disk until running daemons are restarted.
    When ``create_backup=True``, creates a timestamped backup copy of
    ``config_path`` before any mutation.
    """
    cfg_path = Path(config_path).resolve()
    raw_doc = json.loads(cfg_path.read_text(encoding="utf-8-sig"))
    if not isinstance(raw_doc, dict):
        raise ValueError("dashboard config must be a JSON object")

    resolved_state = (
        Path(state_root).resolve()
        if state_root is not None
        else Path(raw_doc.get("state_root") or (cfg_path.parent.parent / "runs" / "dashboard-runtime")).resolve()
    )
    backup_path: Path | None = None
    if create_backup:
        stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
        backup_path = cfg_path.with_name(f"{cfg_path.name}.bak-pre-workbench-sqlite-{stamp}")
        shutil.copy2(cfg_path, backup_path)

    store = WorkbenchStore(resolved_state)
    raw_bundles = raw_doc.get("execution_bundles")
    bundles: Mapping[str, Any] = raw_bundles if isinstance(raw_bundles, Mapping) else {}
    imported_bundles = store.import_bundles_if_needed(bundles)
    imported_runs = store.sync_runs_from_dir(resolved_state)
    imported_jobs = store.sync_jobs_from_dir(resolved_state)
    imported_ticks = store.sync_ticks_from_jsonl(resolved_state)

    total_bundles_in_db = store.count_bundles()
    if total_bundles_in_db < len(bundles):
        raise RuntimeError(
            f"workbench migration parity failed: db has {total_bundles_in_db} bundles vs {len(bundles)} in JSON"
        )

    if strip_json_bundles and bundles:
        slim = {**raw_doc, "execution_bundles": {}}
        atomic_write_json(cfg_path, slim, ensure_ascii=False, indent=2)

    return {
        "db_path": str(store.db_path),
        "backup_path": str(backup_path) if backup_path else None,
        "json_bundles_count": len(bundles),
        "imported_bundles": imported_bundles,
        "total_bundles_in_db": total_bundles_in_db,
        "imported_runs": imported_runs,
        "imported_jobs": imported_jobs,
        "imported_ticks": imported_ticks,
        "stripped_json_bundles": bool(strip_json_bundles and bundles),
    }
