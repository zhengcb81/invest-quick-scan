"""Immutable request inputs and the diagnostic binding for HTTP delivery."""

from __future__ import annotations

import json
from collections.abc import Mapping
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
    ui_served: bool = True
    workspace_root: str = ""
    __readonly_config: Mapping[str, Any] | None = None

    @classmethod
    def capture(
        cls,
        config: dict[str, Any],
        revision: str,
        config_path: Path,
        csrf_token: str,
        runtime_origin: str | None,
        *,
        serialized_config: str | None = None,
        ui_served: bool = True,
    ) -> RequestContext:
        serialized = (
            serialized_config
            if serialized_config is not None
            else json.dumps(config, ensure_ascii=False)
        )
        effective_origin = (
            (config.get(DASHBOARD_ORIGIN_KEY) or runtime_origin)
            if ui_served
            else None
        )
        return cls(
            serialized,
            revision,
            config_path,
            csrf_token,
            effective_origin,
            config["state_root"],
            bool(ui_served),
            str(config.get("workspace_root") or ""),
            config,
        )

    def configuration(self) -> dict[str, Any]:
        return json.loads(self.__configuration)

    def readonly_config(self) -> Mapping[str, Any]:
        """Return an immutable-by-convention view of the captured config without re-parsing JSON."""
        if self.__readonly_config is not None:
            return self.__readonly_config
        return self.configuration()


@dataclass(frozen=True, slots=True)
class ObservedResponse:
    """The transport result and the diagnostic root of the request that produced it."""

    status: int
    payload: dict[str, Any]
    diagnostic_root: str
