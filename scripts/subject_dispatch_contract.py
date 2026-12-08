"""Legacy IQS entry for the versioned query capability."""

from iqs_scan.query.subject_dispatch_contract import (
    API_PROTOCOL,
    PROTOCOL,
    PUBLIC_API_EXPORTS,
    bind_original,
    digest,
    query_request,
    validate_dispatch_request,
    validate_receipt,
)

__all__ = [
    "API_PROTOCOL",
    "PUBLIC_API_EXPORTS",
    "PROTOCOL",
    "digest",
    "validate_dispatch_request",
    "validate_receipt",
    "bind_original",
    "query_request",
]
