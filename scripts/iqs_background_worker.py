#!/usr/bin/env python3
"""Thin CLI shim for the InvestQuickScan headless finite background worker."""

from __future__ import annotations

import sys
from pathlib import Path

__all__ = ["main"]

_SCRIPTS_DIR = Path(__file__).resolve().parent
if str(_SCRIPTS_DIR) not in sys.path:
    sys.path.insert(0, str(_SCRIPTS_DIR))

from iqs_scan.workbench.background_worker import main as _worker_main  # noqa: E402


def main(argv=None) -> int:
    return _worker_main(argv, script_path=Path(__file__).resolve())


if __name__ == "__main__":
    raise SystemExit(main())
