"""Legacy IQS entry for the declared foundation search receipt operations."""

from iqs_scan.foundation.search_receipt import (
    API_PROTOCOL,
    PUBLIC_API_EXPORTS,
    canonical_sha256,
    from_response,
    main,
    utc_now,
    validate,
)

__all__ = (
    "API_PROTOCOL",
    "PUBLIC_API_EXPORTS",
    "canonical_sha256",
    "from_response",
    "main",
    "utc_now",
    "validate",
)


if __name__ == "__main__":
    raise SystemExit(main())
