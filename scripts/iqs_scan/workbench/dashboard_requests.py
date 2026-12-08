"""Route one product request through its captured configuration and owners."""

from __future__ import annotations

import logging
import secrets
import threading
import time
from copy import deepcopy

from .dashboard_assessment_views import AssessmentViews
from .dashboard_import_delivery import record_partial_failure
from .dashboard_request_routes import dispatch_request, setup_view

_LOGGER = logging.getLogger(__name__)

__all__ = ["DashboardRequest", "ResultSnapshots", "setup_view"]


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

    def __init__(self, context, ports, snapshots):
        self.context = context
        self.config = context.configuration()
        self.ports = ports
        self.snapshots = snapshots
        self.assessments = AssessmentViews(
            owner=ports.owner.entity, company_results=ports.owner.company_result,
            return_bridge=ports.diagnostics.return_verifier,
            origin=context.origin, record_failure=self.record_partial_failure,
        )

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
