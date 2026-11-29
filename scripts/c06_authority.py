"""Published IQS workbench compatibility entry."""

from iqs_scan.workbench.c06_authority import main

__all__ = ["main"]


if __name__ == "__main__":
    raise SystemExit(main())
