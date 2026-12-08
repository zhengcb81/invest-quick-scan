"""Small shared UTF-8 JSON file helpers for local configuration and artifacts."""
from __future__ import annotations

import json
import math
import os
import time
import uuid
from pathlib import Path
from typing import Any

API_PROTOCOL = "iqs.json-file-api/1.0.0"
PUBLIC_API_EXPORTS = frozenset({
    "API_PROTOCOL",
    "PUBLIC_API_EXPORTS",
    "DuplicateJsonKeyError",
    "atomic_write_bytes",
    "atomic_write_json",
    "atomic_write_text",
    "is_transient_windows_sharing_error",
    "loads_strict_json",
    "physical_path",
    "read_json",
    "replace_after_readers_close",
    "write_json",
})

_TRANSIENT_WINERRORS = frozenset({5, 32, 33})
_REPLACE_BACKOFF_DELAYS: tuple[float | None, ...] = (
    0.005,
    0.01,
    0.02,
    0.04,
    0.04,
    0.04,
    0.04,
    None,
)


class DuplicateJsonKeyError(ValueError):
    """Raised when strict JSON decoding encounters duplicate keys in an object."""


def _is_windows_runtime() -> bool:
    return os.name == "nt"


def is_transient_windows_sharing_error(error: OSError) -> bool:
    """Return True only for NT transient sharing/access errors (WinError 5, 32, 33)."""
    return _is_windows_runtime() and getattr(error, "winerror", None) in _TRANSIENT_WINERRORS


def physical_path(path: Path | str) -> Path:
    """Convert only at the local I/O boundary so Windows can open long owner roots."""
    result = Path(path)
    if os.name != "nt" or os.sep != "\\":
        return result
    absolute = os.path.abspath(result)
    if absolute.startswith("\\\\?\\"):
        return Path(absolute)
    if absolute.startswith("\\\\"):
        return Path("\\\\?\\UNC\\" + absolute[2:])
    return Path("\\\\?\\" + absolute)


def replace_after_readers_close(source: Path | str, destination: Path | str) -> None:
    """Publish a completed local file despite transient Windows reader sharing.

    Retries are strictly bounded and NT-only for WinError in {5, 32, 33}.
    Non-transient or POSIX PermissionError fails immediately without sleeping.
    """
    for delay in _REPLACE_BACKOFF_DELAYS:
        try:
            os.replace(source, destination)
            return
        except PermissionError as error:
            if delay is None or not is_transient_windows_sharing_error(error):
                raise
            time.sleep(delay)


def atomic_write_bytes(path: Path | str, data: bytes, *, suffix: str = ".tmp") -> None:
    """Atomically publish complete bytes on the same volume with fsync and safe replace."""
    target = physical_path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    temporary = target.with_name("." + uuid.uuid4().hex + suffix)
    try:
        with temporary.open("xb") as stream:
            stream.write(data)
            stream.flush()
            os.fsync(stream.fileno())
        replace_after_readers_close(temporary, target)
    finally:
        temporary.unlink(missing_ok=True)


def atomic_write_text(
    path: Path | str,
    text: str,
    *,
    encoding: str = "utf-8",
    newline: str | None = "\n",
    suffix: str = ".tmp",
) -> None:
    """Atomically publish complete text on the same volume with fsync and safe replace."""
    normalized = text if newline is None or newline == "\n" else text.replace("\n", newline)
    atomic_write_bytes(path, normalized.encode(encoding), suffix=suffix)


def atomic_write_json(
    path: Path | str,
    value: object,
    *,
    ensure_ascii: bool = True,
    allow_nan: bool = False,
    indent: int | None = None,
    sort_keys: bool = False,
    separators: tuple[str, str] | None = None,
) -> None:
    """Publish a complete JSON record on the same volume."""
    target = Path(path)
    if separators is None and indent is None:
        separators = (",", ":")
    serialized = json.dumps(
        value,
        ensure_ascii=ensure_ascii,
        allow_nan=allow_nan,
        indent=indent,
        sort_keys=sort_keys,
        separators=separators,
    )
    atomic_write_bytes(
        target,
        (serialized + "\n").encode("utf-8"),
        suffix=target.suffix or ".tmp",
    )


def loads_strict_json(
    raw: str | bytes | bytearray,
    *,
    duplicate_error: str = "duplicate_json_key",
    nonfinite_error: str = "nonfinite_json",
) -> Any:
    """Decode JSON strictly, rejecting duplicate object keys and non-finite numbers."""

    def _unique_object(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
        result: dict[str, Any] = {}
        for key, val in pairs:
            if key in result:
                raise DuplicateJsonKeyError(duplicate_error)
            result[key] = val
        return result

    def _reject_constant(_token: str) -> Any:
        raise ValueError(nonfinite_error)

    def _finite_float(token: str) -> float:
        number = float(token)
        if not math.isfinite(number):
            raise ValueError(nonfinite_error)
        return number

    return json.loads(
        raw,
        object_pairs_hook=_unique_object,
        parse_constant=_reject_constant,
        parse_float=_finite_float,
    )


def read_json(path: Path | str) -> Any:
    """Read UTF-8 JSON and tolerate an optional BOM in existing inputs."""
    return json.loads(physical_path(path).read_text(encoding="utf-8-sig"))


def write_json(path: Path | str, obj: object) -> None:
    """Atomically write a readable UTF-8 JSON artifact to the caller-provided path."""
    atomic_write_json(path, obj, ensure_ascii=False, indent=2)
