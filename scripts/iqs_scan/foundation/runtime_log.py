"""Rotating owner-local IQS trace, independent of F4 delivery."""

from __future__ import annotations

import errno
import json
import os
import sys
import threading
import time
from datetime import datetime, timezone
from itertools import count
from pathlib import Path

from .file_lock import ControlBusyError, control_lock
from .json_io import physical_path
from .process_logs import redact_diagnostic_text
from .settings import (
    DEFAULT_SETTINGS,
    MIN_RUNTIME_LOG_LOCK_TIMEOUT_SECONDS,
    IQSSettings,
)

DEFAULT_MAX_BYTES = DEFAULT_SETTINGS.runtime_log_max_bytes
DEFAULT_BACKUP_COUNT = DEFAULT_SETTINGS.runtime_log_backup_count
DEFAULT_LOCK_TIMEOUT_SECONDS = DEFAULT_SETTINGS.runtime_log_lock_timeout_seconds
_TRANSIENT_WINERRORS = frozenset({5, 32, 33})
_TRANSIENT_ERRNOS = frozenset({errno.EAGAIN, errno.EACCES, errno.EBUSY})
_PERMANENT_ERROR_DEDUP_SECONDS = 60.0

_event_sequence = count()
_error_dedup_lock = threading.Lock()
_reported_permanent_errors: dict[tuple[str, str, int | None, int | None], float] = {}


def _is_transient_lock_error(error: OSError) -> bool:
    winerror = getattr(error, "winerror", None)
    if winerror in _TRANSIENT_WINERRORS:
        return True
    return error.errno in _TRANSIENT_ERRNOS


def _emit_permanent_error_once(log_path: Path, error: OSError) -> None:
    key = (
        str(log_path),
        type(error).__name__,
        error.errno,
        getattr(error, "winerror", None),
    )
    now = time.monotonic()
    with _error_dedup_lock:
        previous = _reported_permanent_errors.get(key)
        if previous is not None and (now - previous) < _PERMANENT_ERROR_DEDUP_SECONDS:
            return
        _reported_permanent_errors[key] = now
    detail = error.strerror or str(error)
    message = redact_diagnostic_text(
        f"IQS runtime log write failed ({type(error).__name__}, errno={error.errno}): {detail}"
    )
    if sys.stderr is not None:
        try:
            sys.stderr.write(message + "\n")
            sys.stderr.flush()
        except (OSError, ValueError):
            return


def _replace_with_backoff(src: Path, dst: Path, *, attempts: int = 3, delay_s: float = 0.005) -> bool:
    for attempt in range(attempts):
        try:
            os.replace(src, dst)
            return True
        except OSError as error:
            if not _is_transient_lock_error(error):
                raise
            if attempt + 1 < attempts:
                time.sleep(delay_s * (attempt + 1))
    return False


def _advance_rotation(path: Path, *, begin: bool = False, backup_count: int = DEFAULT_BACKUP_COUNT) -> bool:
    staged = path.with_name(path.name + ".rotating")
    if not staged.exists():
        if not begin or not path.exists():
            return True
        if not _replace_with_backoff(path, staged):
            return False
    if backup_count <= 0:
        try:
            staged.unlink(missing_ok=True)
        except OSError as error:
            if _is_transient_lock_error(error):
                return False
            raise
        return True
    for index in range(backup_count - 1, 0, -1):
        source = path.with_name(f"{path.name}.{index}")
        target = path.with_name(f"{path.name}.{index + 1}")
        if source.exists() and not _replace_with_backoff(source, target):
            return False
    newest = path.with_name(path.name + ".1")
    return _replace_with_backoff(staged, newest)


class RotatingJsonlWriter:
    """Cross-process locked, fsync'd, deferred-rollover JSONL log writer."""

    def __init__(
        self,
        log_path: Path | str,
        *,
        max_bytes: int | None = None,
        backup_count: int | None = None,
        lock_timeout_seconds: float | None = None,
    ) -> None:
        self.log_path = physical_path(Path(log_path))
        resolved_max_bytes = (
            IQSSettings.read_env_int("IQS_RUNTIME_LOG_MAX_BYTES", DEFAULT_MAX_BYTES, min_value=0)
            if max_bytes is None
            else int(max_bytes)
        )
        resolved_backup_count = (
            IQSSettings.read_env_int("IQS_RUNTIME_LOG_BACKUP_COUNT", DEFAULT_BACKUP_COUNT, min_value=0)
            if backup_count is None
            else int(backup_count)
        )
        resolved_lock_timeout = (
            IQSSettings.read_env_float(
                "IQS_RUNTIME_LOG_LOCK_TIMEOUT_SECONDS",
                DEFAULT_LOCK_TIMEOUT_SECONDS,
                min_value=MIN_RUNTIME_LOG_LOCK_TIMEOUT_SECONDS,
            )
            if lock_timeout_seconds is None
            else float(lock_timeout_seconds)
        )
        self.max_bytes = max(0, resolved_max_bytes)
        self.backup_count = max(0, resolved_backup_count)
        self.lock_timeout_seconds = max(MIN_RUNTIME_LOG_LOCK_TIMEOUT_SECONDS, resolved_lock_timeout)

    def append_record(self, payload: dict[str, object]) -> bool:
        line = json.dumps(payload, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
        encoded = (line + "\n").encode("utf-8")
        lock_path = self.log_path.with_name(self.log_path.name + ".lock")
        staged = self.log_path.with_name(self.log_path.name + ".rotating")
        try:
            with control_lock(lock_path, timeout_seconds=self.lock_timeout_seconds):
                _advance_rotation(self.log_path, begin=False, backup_count=self.backup_count)
                if self.max_bytes > 0 and not staged.exists() and self.log_path.exists():
                    current_size = self.log_path.stat().st_size
                    if current_size > 0 and current_size + len(encoded) > self.max_bytes:
                        _advance_rotation(self.log_path, begin=True, backup_count=self.backup_count)
                with self.log_path.open("a+b") as stream:
                    if stream.seek(0, os.SEEK_END):
                        stream.seek(-1, os.SEEK_END)
                        if stream.read(1) != b"\n":
                            stream.write(b"\n")
                    stream.write(encoded)
                    stream.flush()
                    os.fsync(stream.fileno())
            return True
        except (OSError, ControlBusyError) as error:
            _emit_permanent_error_once(self.log_path, error)
            return False


def _append(
    directory: Path,
    filename: str,
    payload: dict[str, object],
    *,
    max_bytes: int | None = None,
    backup_count: int | None = None,
    lock_timeout_seconds: float | None = None,
) -> bool:
    log_path = physical_path(Path(directory) / filename)
    now = datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")
    # Python 3.12 on Windows uses a coarse tick for monotonic_ns. The
    # performance clock is shared across processes; the local sequence also
    # orders events from the same process if that counter ties.
    order = [time.perf_counter_ns(), os.getpid(), next(_event_sequence)]
    envelope = {
        "schema_version": "iqs-runtime-log/1",
        "timestamp_utc": now,
        "_event_order": order,
        **payload,
    }
    writer = RotatingJsonlWriter(
        log_path,
        max_bytes=max_bytes,
        backup_count=backup_count,
        lock_timeout_seconds=lock_timeout_seconds,
    )
    return writer.append_record(envelope)


def append_operation_failure(
    directory: Path,
    observation: dict,
    chain: list,
    owned: tuple | None,
    *,
    summary: str | None = None,
    traceback_tail: str | None = None,
) -> bool:
    """Write redacted structured diagnostic facts to the rotating local journal."""
    payload: dict[str, object] = {key: observation[key] for key in ("owner", "run_id", "attempt_id", "step_id")}
    payload.update(state="failed", code=observation["actual"], chain=chain)
    payload["version"] = observation["version"]
    if summary:
        payload["summary"] = redact_diagnostic_text(summary)
    if traceback_tail:
        payload["traceback_tail"] = redact_diagnostic_text(traceback_tail)
    if owned:
        payload.update(native_run_id=owned[0], native_attempt_id=owned[1])
    if observation.get("details_ref"):
        payload["details_ref"] = observation["details_ref"]
    return _append(directory, "runtime-failures.jsonl", payload)


def append_operation_checkpoint(directory: Path, payload: dict[str, object]) -> bool:
    return _append(directory, "runtime-events.jsonl", payload)


def read_operation_trace(directory: Path, owner: str, run: str, attempt: str) -> list[dict]:
    """Read the retained owner trace without locks, retries or feedback writes."""
    return _read_records(directory, owner, run, attempt, ("runtime-events.jsonl", "runtime-failures.jsonl"))


def read_operation_failures(directory: Path, owner: str, run: str, attempt: str) -> list[dict]:
    """Read only original causes, separately from the public lifecycle checkpoints."""
    return _read_records(directory, owner, run, attempt, ("runtime-failures.jsonl",))


def _stored_order(row: dict) -> tuple[int, ...]:
    order = row.pop("_event_order", None)
    legacy_tick = row.pop("_monotonic_ns", None)
    if isinstance(order, list) and len(order) == 3 and all(type(value) is int and value >= 0 for value in order):
        return (2, *order)
    if type(legacy_tick) is int and legacy_tick >= 0:
        return (1, legacy_tick)
    return (0,)  # Older files retain stable file order within a tied UTC stamp.


def _candidate_paths(directory: Path, filename: str) -> list[Path]:
    root = physical_path(Path(directory))
    numbered: list[tuple[int, Path]] = []
    prefix = filename + "."
    try:
        for entry in root.iterdir():
            name = entry.name
            if name.startswith(prefix):
                suffix = name[len(prefix):]
                if suffix.isdigit():
                    numbered.append((int(suffix), entry))
    except OSError:
        numbered = [(2, root / (filename + ".2")), (1, root / (filename + ".1"))]
    numbered.sort(key=lambda item: item[0], reverse=True)
    return [item[1] for item in numbered] + [root / (filename + ".rotating"), root / filename]


def _read_records(directory: Path, owner: str, run: str, attempt: str, filenames: tuple[str, ...]) -> list[dict]:
    events = []
    for filename in filenames:
        for path in _candidate_paths(directory, filename):
            try:
                with path.open("rb") as stream:
                    for line in stream:
                        try:
                            row = json.loads(line)
                        except (ValueError, RecursionError):
                            continue  # A killed writer may leave a torn final row.
                        if (
                            isinstance(row, dict)
                            and isinstance(row.get("timestamp_utc"), str)
                            and row.get("owner") == owner
                            and (run, attempt) in (
                                (row.get("run_id"), row.get("attempt_id")),
                                (row.get("native_run_id"), row.get("native_attempt_id")),
                            )
                        ):
                            try:
                                instant = datetime.fromisoformat(row["timestamp_utc"])
                            except ValueError:
                                continue
                            if instant.tzinfo is None:
                                continue
                            row.setdefault("state", "failed")
                            events.append((instant, _stored_order(row), row))
            except OSError:
                # Rotation or an unavailable file cannot hide the readable generations.
                continue
    return [row for _, _, row in sorted(events, key=lambda entry: entry[:2])]
