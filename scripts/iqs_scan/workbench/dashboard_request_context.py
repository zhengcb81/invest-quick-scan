"""Immutable request inputs and the diagnostic binding for HTTP delivery."""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .dashboard_configuration import DASHBOARD_ORIGIN_KEY
from .dashboard_request_ports import RequestPorts

__all__ = ["ObservedResponse", "RequestContext", "RequestPorts"]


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
class ObservedResponse:
    """The transport result and the diagnostic root of the request that produced it."""

    status: int
    payload: dict[str, Any]
    diagnostic_root: str
