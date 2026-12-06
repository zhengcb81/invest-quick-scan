"""Semantic-validation helpers shared by more than one contract family.

The identity and analysis-subject families validate different definitions of
the same frozen schema file, so they must not import each other. The common
Draft7 entry, effective-period parsing and schema-library error type live here
once, and every family module reuses this single implementation.
"""
from __future__ import annotations

from datetime import datetime, timezone

from jsonschema import Draft7Validator, FormatChecker
from jsonschema import ValidationError as JsonSchemaValidationError

__all__ = [
    "JsonSchemaValidationError",
    "_listing_datetime",
    "_validate_draft7",
    "_validate_effective_interval",
]


def _validate_draft7(schema: dict, value: object) -> None:
    Draft7Validator(schema, format_checker=FormatChecker()).validate(value)


def _listing_datetime(value: str | None) -> datetime | None:
    if value is None:
        return None
    parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    return parsed.astimezone(timezone.utc)


def _validate_effective_interval(start_value: str | None, end_value: str | None) -> None:
    start = _listing_datetime(start_value)
    end = _listing_datetime(end_value)
    if start is not None and end is not None and start >= end:
        raise ValueError("validity must use an ordered half-open interval")
