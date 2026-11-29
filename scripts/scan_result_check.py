"""Compatibility command for the installed IQS tool."""

from iqs_scan.tools.scan_result_check import main

__all__ = ["main"]


if __name__ == "__main__":
    raise SystemExit(main())
