"""Compatibility command for the installed IQS tool."""

from iqs_scan.tools.compose_company_bank import main

__all__ = ["main"]


if __name__ == "__main__":
    raise SystemExit(main())
