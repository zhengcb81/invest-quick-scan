"""Published IQS workbench compatibility entry."""

from iqs_scan.workbench.dashboard_prepare import worker_main

__all__ = ["worker_main"]


if __name__ == "__main__":
    raise SystemExit(worker_main())
