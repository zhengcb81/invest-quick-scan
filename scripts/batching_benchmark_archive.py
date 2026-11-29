"""Compatibility entry for iqs_scan.experiments.batching_benchmark_archive."""
from iqs_scan.experiments.batching_benchmark_archive import main

__all__ = ["main"]

if __name__ == '__main__':
    from iqs_scan.foundation.api import run_diagnostic_command

    raise SystemExit(run_diagnostic_command(main))
