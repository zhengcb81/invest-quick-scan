"""Compatibility command for the installed IQS tool."""

from iqs_scan.tools.route_store_handoff import main

__all__ = ["main"]


if __name__ == "__main__":
    raise SystemExit(main())
