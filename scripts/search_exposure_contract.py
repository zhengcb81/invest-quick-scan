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
    raise SystemExit(main())
