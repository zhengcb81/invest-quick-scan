"""Compatibility exports for the published IQS dashboard owner entry."""

from iqs_scan.workbench.dashboard_owner import (
    MEMBERSHIP_REQUEST_PROTOCOL,
    OWNER_COMMAND,
    OWNER_RESPONSE_LIMIT,
    PROTOCOL,
    REPLY_PROTOCOL,
    REQUEST_PROTOCOL,
    TIMEOUT_SECONDS_MAX,
    DashboardOwnerError,
    OwnerGateway,
    owner_environment,
    valid_timeout_seconds,
    worker_main,
)

__all__ = [
    "MEMBERSHIP_REQUEST_PROTOCOL",
    "OWNER_COMMAND",
    "OWNER_RESPONSE_LIMIT",
    "PROTOCOL",
    "REPLY_PROTOCOL",
    "REQUEST_PROTOCOL",
    "TIMEOUT_SECONDS_MAX",
    "DashboardOwnerError",
    "OwnerGateway",
    "owner_environment",
    "valid_timeout_seconds",
    "worker_main",
]


if __name__ == "__main__":
    raise SystemExit(worker_main())
