"""Published IQS workbench compatibility entry."""

from iqs_scan.workbench.dashboard_service import (
    DashboardService,
    ProductError,
    ROOT,
    defaults,
    redact,
    validate_config,
)

__all__ = ["DashboardService", "ProductError", "ROOT", "defaults", "redact", "validate_config"]
