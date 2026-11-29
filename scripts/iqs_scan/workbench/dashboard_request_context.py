"""Immutable request inputs and the diagnostic binding for HTTP delivery."""

from __future__ import annotations

from collections.abc import Callable
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
import json
from pathlib import Path
from typing import Any

from .dashboard_configuration import DASHBOARD_ORIGIN_KEY


@dataclass(frozen=True, slots=True)
class RequestContext:
    """The request's exact config values, detached from live service state."""

    __configuration: str
    revision: str
    config_path: Path
    csrf_token: str
    origin: str | None
    diagnostic_root: str

    @classmethod
    def capture(cls, config: dict[str, Any], revision: str, config_path: Path,
                csrf_token: str, runtime_origin: str | None) -> RequestContext:
        return cls(json.dumps(config, ensure_ascii=False), revision, config_path, csrf_token,
                   config.get(DASHBOARD_ORIGIN_KEY) or runtime_origin, config["state_root"])

    def configuration(self) -> dict[str, Any]:
        return json.loads(self.__configuration)


@dataclass(frozen=True, slots=True)
class RequestPorts:
    """Per-deployment use cases without the service's reconfiguration methods."""

    gateway: Callable[[str], Any]
    preparer: Callable[[], Any]
    preparation_jobs: Callable[[], Any]
    delivery_jobs: Callable[[], Any]
    batches: Callable[[], Any]
    job_facade: Callable[[], Any]
    return_verifier: Callable[[], Any]


_OUTSIDE_HTTP = object()
_response_diagnostics = ContextVar("iqs_dashboard_response_diagnostics", default=_OUTSIDE_HTTP)


@contextmanager
def http_response_diagnostics():
    """Include a broken response stream in the operation that produced it."""
    token = _response_diagnostics.set(None)
    try:
        yield
    finally:
        _response_diagnostics.reset(token)


def bind_response_diagnostics(root: str) -> None:
    if _response_diagnostics.get() is None:
        _response_diagnostics.set(root)


def response_diagnostic_root(fallback: str) -> str:
    bound = _response_diagnostics.get()
    return bound if isinstance(bound, str) else fallback
