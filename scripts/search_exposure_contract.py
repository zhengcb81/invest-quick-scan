"""Legacy IQS entry for the declared execution capability."""

from iqs_scan.execution.search_exposure_contract import (
    main,
    validate,
)

__all__ = [
    "main",
    "validate",
]


if __name__ == "__main__":
    from iqs_scan.foundation.cli_bootstrap import run_cli_entrypoint

    raise SystemExit(run_cli_entrypoint(main, stage="iqs.search_exposure_contract"))
