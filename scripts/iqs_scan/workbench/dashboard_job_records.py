"""Encoding for existing IQS owner-job ledgers and their frozen files."""

import hashlib
import json
import re
from datetime import datetime, timezone
from pathlib import Path

from ..foundation.api import DEFAULT_SETTINGS, atomic_write_bytes, loads_strict_json

PROTOCOL = "iqs.owner_command/1.0.0"
_COMMAND_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
_MAX_RECORD_BYTES = DEFAULT_SETTINGS.max_record_bytes


def command_id_is_valid(value):
    return isinstance(value, str) and _COMMAND_ID.fullmatch(value) is not None


def now():
    return datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
        allow_nan=False, separators=(",", ":")).encode("utf-8")).hexdigest()


def read_record(path):
    raw = Path(path).read_bytes()
    if len(raw) > _MAX_RECORD_BYTES:
        raise ValueError("record_too_large")
    record = loads_strict_json(raw.decode("utf-8"))
    if not isinstance(record, dict):
        raise ValueError("record_not_object")
    return record


def write_record(path, value):
    raw = (json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode("utf-8")
    if len(raw) > _MAX_RECORD_BYTES:
        raise ValueError("record_too_large")
    atomic_write_bytes(path, raw, suffix=".pending")
