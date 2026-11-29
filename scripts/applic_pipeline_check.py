"""Compatibility entry for iqs_scan.experiments.applic_pipeline_check."""
from iqs_scan.experiments.applic_pipeline_check import main

__all__ = ["main"]

if __name__ == '__main__':
    from iqs_scan.foundation.api import run_diagnostic_command

    raise SystemExit(run_diagnostic_command(main))
