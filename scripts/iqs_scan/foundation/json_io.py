"""Small shared UTF-8 JSON file helpers for local configuration and artifacts."""
from __future__ import annotations

import errno
import json
import math
import os
import stat
import time
import uuid
from collections.abc import Sequence
from contextlib import suppress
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
    "is_transient_windows_read_sharing_error",
    "is_transient_windows_sharing_error",
    "loads_strict_json",
    "physical_path",
    "read_json",
    "replace_after_readers_close",
    "write_json",
})

_TRANSIENT_WINERRORS = frozenset({5, 32, 33})
_DEFAULT_REPLACE_MAX_ATTEMPTS = 8
_DEFAULT_REPLACE_DELAYS: tuple[float, ...] = (
    0.005,
    0.01,
    0.02,
    0.04,
    0.04,
    0.04,
    0.04,
)


class DuplicateJsonKeyError(ValueError):
    """Raised when strict JSON decoding encounters duplicate keys in an object."""


def _is_windows_runtime() -> bool:
    return os.name == "nt"


def is_transient_windows_sharing_error(error: OSError) -> bool:
    """Return True only for NT transient sharing/access errors (WinError 5, 32, 33)."""
    return _is_windows_runtime() and getattr(error, "winerror", None) in _TRANSIENT_WINERRORS


def is_transient_windows_read_sharing_error(
    error: OSError,
    path: Path | str | None = None,
) -> bool:
    """Return True for NT transient sharing errors raised by file open()/read_bytes().

    CPython's Windows ``os.replace()`` sets ``error.winerror`` via Win32 ``MoveFileExW``,
    whereas ``open()`` / ``Path.read_bytes()`` goes through MSVCRT ``_wopen()`` which maps
    transient ``ERROR_SHARING_VIOLATION`` / ``ERROR_ACCESS_DENIED`` to ``errno.EACCES`` with
    ``winerror=None``. Existing directories and non-transient WinErrors are never retried.
    """
    if not _is_windows_runtime():
        return False
    if path is not None and _is_existing_directory(path):
        return False
    winerror = getattr(error, "winerror", None)
    if winerror is not None:
        return winerror in _TRANSIENT_WINERRORS
    return error.errno == errno.EACCES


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


def _is_existing_directory(path: Path | str) -> bool:
    """Return True if path is an existing real directory without following symlinks."""
    try:
        return stat.S_ISDIR(os.lstat(path).st_mode)
    except OSError:
        return False


def _validate_replace_retry_bounds(
    max_attempts: int,
    delays: Sequence[float],
) -> tuple[int, tuple[float, ...]]:
    if isinstance(max_attempts, bool) or not isinstance(max_attempts, int) or max_attempts < 1:
        raise ValueError("max_attempts must be an integer >= 1 (bool rejected)")
    if not isinstance(delays, Sequence) or isinstance(delays, (str, bytes, bytearray)):
        raise ValueError("delays must be a sequence of finite non-negative numbers")
    validated_delays: list[float] = []
    for item in delays:
        if isinstance(item, bool) or not isinstance(item, (int, float)):
            raise ValueError("delays must contain finite non-negative numbers (bool rejected)")
        try:
            numeric = float(item)
        except OverflowError as error:
            raise ValueError("delays must contain finite non-negative numbers") from error
        if not math.isfinite(numeric) or numeric < 0.0:
            raise ValueError("delays must contain finite non-negative numbers")
        validated_delays.append(numeric)
    if max_attempts > 1 and not validated_delays:
        raise ValueError("delays must be non-empty when max_attempts > 1")
    return max_attempts, tuple(validated_delays)


def replace_after_readers_close(
    source: Path | str,
    destination: Path | str,
    *,
    max_attempts: int = _DEFAULT_REPLACE_MAX_ATTEMPTS,
    delays: Sequence[float] = _DEFAULT_REPLACE_DELAYS,
) -> None:
    """Publish a completed local file despite transient Windows reader sharing.

    Retries are strictly bounded and NT-only for WinError in {5, 32, 33}.
    Non-transient errors, WinError 5 targeting an existing directory, and POSIX
    PermissionError fail immediately without sleeping.
    """
    attempts_limit, backoff_delays = _validate_replace_retry_bounds(max_attempts, delays)
    for attempt in range(attempts_limit):
        try:
            os.replace(source, destination)
            return
        except PermissionError as error:
            winerror = getattr(error, "winerror", None)
            if (
                attempt + 1 >= attempts_limit
                or not is_transient_windows_sharing_error(error)
                or (winerror == 5 and _is_existing_directory(destination))
            ):
                raise
            delay = backoff_delays[min(attempt, len(backoff_delays) - 1)]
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
        with suppress(OSError):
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
        suffix=".tmp",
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
