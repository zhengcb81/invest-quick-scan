"""Legacy IQS entry for the versioned query capability."""

from iqs_scan.query.query_vendor_contract import (
    API_PROTOCOL,
    PUBLIC_API_EXPORTS,
    ProfileQueryDialect,
    original_observation,
    profile_query_schema,
    query_sha256,
    seal_response,
    validate_request,
    validate_response,
)

__all__ = [
    "API_PROTOCOL",
    "PUBLIC_API_EXPORTS",
    "ProfileQueryDialect",
    "profile_query_schema",
    "query_sha256",
    "original_observation",
    "seal_response",
    "validate_request",
    "validate_response",
]
