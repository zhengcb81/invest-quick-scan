"""Historical file entry for the IQS workbench snapshot."""
from iqs_scan import REPO_ROOT
from iqs_scan.workbench.workbench_snapshot_cli import main as _export_main

__all__ = ["main"]


def main(argv=None):
    return _export_main(argv, default_data_root=REPO_ROOT)


if __name__ == "__main__":
    from iqs_scan.foundation.cli_bootstrap import run_cli_entrypoint

    raise SystemExit(run_cli_entrypoint(main, stage="iqs.workbench_snapshot_cli"))
