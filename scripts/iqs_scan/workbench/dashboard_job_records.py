"""Encoding for existing IQS owner-job ledgers and their frozen files."""

import hashlib
import json
import os
import re
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

PROTOCOL = "iqs.owner_command/1.0.0"
_COMMAND_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
_MAX_RECORD_BYTES = 16 * 1024 * 1024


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
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError("duplicate_json_key")
            result[key] = value
        return result
    record = json.loads(raw.decode("utf-8"), object_pairs_hook=pairs,
        parse_constant=lambda value: (_ for _ in ()).throw(ValueError("nonfinite_json")))
    if not isinstance(record, dict):
        raise ValueError("record_not_object")
    return record


def write_record(path, value):
    raw = (json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode("utf-8")
    if len(raw) > _MAX_RECORD_BYTES:
        raise ValueError("record_too_large")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    pending = path.with_name(uuid.uuid4().hex + ".pending")
    try:
        with pending.open("xb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        for attempt in range(8):
            try:
                os.replace(pending, path)
                break
            except PermissionError:
                if attempt == 7:
                    raise
                time.sleep(min(0.005 * 2 ** attempt, 0.04))
    finally:
        pending.unlink(missing_ok=True)
