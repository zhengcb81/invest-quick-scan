"""Compatibility entry for iqs_scan.experiments.company_agent_contrast_launcher."""
from iqs_scan.experiments.company_agent_contrast_launcher import cli

__all__ = ["cli"]

if __name__ == '__main__':
    from iqs_scan.foundation.api import run_diagnostic_command

    raise SystemExit(run_diagnostic_command(cli))
