"""Route one product request through its captured configuration and owners."""

from __future__ import annotations

import logging
import os
import secrets
import threading
import time
from copy import deepcopy
from pathlib import Path

from .dashboard_assessment_views import AssessmentViews
from .dashboard_import_delivery import record_partial_failure
from .dashboard_request_routes import dispatch_request, setup_view

_LOGGER = logging.getLogger(__name__)

__all__ = ["DashboardRequest", "EntityReadCache", "ResultSnapshots", "setup_view"]


def _stat_token(path: Path) -> tuple[int, int, int] | None:
    try:
        st = os.stat(path)
    except OSError:
        return None
    return (st.st_ino, st.st_mtime_ns, st.st_size)


class EntityReadCache:
    """Short-TTL, file-fingerprint-validated cache for read-only `/api/product/entity` lookups.

    Avoids spawning a StockWiki CLI subprocess (~1.2s) on repeated reads for the
    same entity when neither `dashboard.local.json` nor the SQLite databases
    (`scan.sqlite`, `scan_observations.sqlite`, and their `-wal` files) changed.
    """

    def __init__(self, *, ttl_seconds: float = 15.0, max_entries: int = 256):
        self._ttl_seconds = float(ttl_seconds)
        self._max_entries = int(max_entries)
        self._entries: dict[tuple[str, str], dict] = {}
        self._lock = threading.Lock()

    def clear(self) -> None:
        with self._lock:
            self._entries.clear()

    @staticmethod
    def _db_fingerprint(workspace_root: str) -> tuple | None:
        if not workspace_root:
            return None
        qs_dir = Path(workspace_root) / "data" / "quick_scan"
        scan_token = _stat_token(qs_dir / "scan.sqlite")
        if scan_token is None:
            return None
        return (
            scan_token,
            _stat_token(qs_dir / "scan.sqlite-wal"),
            _stat_token(qs_dir / "scan_observations.sqlite"),
            _stat_token(qs_dir / "scan_observations.sqlite-wal"),
        )

    def get_or_load(self, *, workspace_root: str, config_revision: str, entity_id: str, loader):
        fingerprint = self._db_fingerprint(workspace_root)
        if fingerprint is None:
            return loader()
        cache_key = (config_revision, entity_id)
        now = time.monotonic()
        with self._lock:
            entry = self._entries.get(cache_key)
            if (
                entry is not None
                and entry["fingerprint"] == fingerprint
                and (now - entry["time"]) < self._ttl_seconds
            ):
                return deepcopy(entry["payload"])
        payload = loader()
        if isinstance(payload, dict):
            # Re-stat after load so we don't cache a response computed across a concurrent DB write.
            after_fp = self._db_fingerprint(workspace_root)
            if after_fp == fingerprint:
                with self._lock:
                    if len(self._entries) >= self._max_entries and cache_key not in self._entries:
                        self._entries.pop(next(iter(self._entries)))
                    self._entries[cache_key] = {
                        "fingerprint": fingerprint,
                        "payload": deepcopy(payload),
                        "time": time.monotonic(),
                    }
        return payload


class ResultSnapshots:
    """Ephemeral pagination state for one configuration revision."""

    def __init__(self):
        self._entries = {}
        self._lock = threading.Lock()

    def read(self, token, fingerprint, revision):
        with self._lock:
            now = time.monotonic()
            for key, entry in tuple(self._entries.items()):
                if now - entry["time"] >= 900:
                    self._entries.pop(key)
            entry = self._entries.get(token)
            if (entry is not None and entry["fingerprint"] == fingerprint
                    and entry.get("config_revision") == revision):
                return deepcopy(entry["snapshot"])
            return None

    def retain(self, token, snapshot, fingerprint, revision):
        with self._lock:
            if token not in self._entries:
                if len(self._entries) >= 128:
                    self._entries.pop(next(iter(self._entries)))
                token = secrets.token_urlsafe(24)
            self._entries[token] = {"snapshot": deepcopy(snapshot), "fingerprint": fingerprint,
                                    "config_revision": revision, "time": time.monotonic()}
            return token


class DashboardRequest:
    """One request's captured configuration plus its typed capability ports.

    The route surface itself lives in :mod:`dashboard_request_routes`; this
    object only owns the per-request state the handlers share.
    """

    def __init__(self, context, ports, snapshots, *, entity_cache: EntityReadCache | None = None):
        self.context = context
        self._config_cache = None
        self.ports = ports
        self.snapshots = snapshots
        self.entity_cache = entity_cache
        self.assessments = AssessmentViews(
            owner=ports.owner.entity, company_results=ports.owner.company_result,
            return_bridge=ports.diagnostics.return_verifier,
            origin=context.origin, record_failure=self.record_partial_failure,
            ui_served=context.ui_served,
        )

    @property
    def config(self):
        if self._config_cache is None:
            self._config_cache = self.context.configuration()
        return self._config_cache

    def record_partial_failure(self, error, stage):
        return record_partial_failure(error, stage, self.context.diagnostic_root)

    def safe_status(self, kind):
        try:
            port = self.ports.owner.status() if kind == "owner" else self.ports.execution.read()
            return port.status()
        except Exception as exc:
            _LOGGER.debug("Component status read failed for %s", kind, exc_info=True)
            return {"available": False, "blocked_reasons": [getattr(exc, "code", "owner_unavailable")],
                    "failure_diagnostic": self.record_partial_failure(exc, "status." + kind),
                    "message": "组件状态暂不可用。"}

    def provider_presence(self):
        try:
            return self.ports.diagnostics.credential_presence()
        except (OSError, ValueError, KeyError, TypeError) as error:
            self.record_partial_failure(error, "doctor.provider_presence")
            return {}

    def setup_view(self):
        return setup_view(self.config, self.context.revision, self.context.config_path)

    def dispatch(self, method, target, body):
        return dispatch_request(self, method, target, body)
