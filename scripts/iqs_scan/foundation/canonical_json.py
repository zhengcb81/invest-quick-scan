"""Canonical JSON bytes and digests for pure contract consumers."""

import hashlib
import json


def canonical_bytes(value: object) -> bytes:
    return json.dumps(value, ensure_ascii=False, sort_keys=True,
                      separators=(",", ":"), allow_nan=False).encode("utf-8")


def digest(value: object) -> str:
    return hashlib.sha256(canonical_bytes(value)).hexdigest()


def unique_json_object(pairs: list[tuple[str, object]]) -> dict:
    """Decode JSON object pairs without silently dropping duplicate keys."""
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"duplicate JSON key in module archive: {key}")
        result[key] = value
    return result
