"""Compatibility entry for iqs_scan.workbench.dashboard_owner."""
import sys

from iqs_scan.workbench import dashboard_owner as _implementation

if __name__ == "__main__":
    from iqs_scan.foundation.cli_bootstrap import run_cli_entrypoint

    raise SystemExit(run_cli_entrypoint(_implementation.worker_main, stage="iqs.dashboard_owner"))
else:
    sys.modules[__name__] = _implementation
