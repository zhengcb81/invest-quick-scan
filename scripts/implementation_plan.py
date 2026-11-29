"""Compatibility command for the installed IQS tool."""

from iqs_scan.tools.implementation_plan import main

__all__ = ["main"]


if __name__ == "__main__":
    raise SystemExit(main())
