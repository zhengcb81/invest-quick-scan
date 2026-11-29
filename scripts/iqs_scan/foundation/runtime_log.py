"""Rotating owner-local IQS trace, independent of F4 delivery."""

from datetime import datetime, timezone
from itertools import count
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import sys
import time

from .file_lock import ControlBusyError, control_lock
from .json_io import physical_path


_event_sequence = count()


def _advance_rotation(path, *, begin=False):
    staged = path.with_name(path.name + ".rotating")
    try:
        if not staged.exists():
            if not begin:
                return
            path.replace(staged)
        newest = path.with_name(path.name + ".1")
        if newest.exists():
            newest.replace(path.with_name(path.name + ".2"))
        staged.replace(newest)
    except PermissionError:
        # An open Windows handle can postpone completion. A moved log stays
        # readable at its staging name until the next writer can finish.
        return


class _LocalHandler(RotatingFileHandler):
    def handleError(self, record):
        error = sys.exc_info()[1]
        if error is not None:
            raise error

    def doRollover(self):
        if self.stream is not None:
            self.stream.close()
            self.stream = None
        _advance_rotation(Path(self.baseFilename), begin=True)


def _append(directory, filename, payload):
    log_path = physical_path(directory / filename)
    now = datetime.now(timezone.utc).isoformat(timespec="microseconds").replace("+00:00", "Z")
    # Python 3.12 on Windows uses a coarse tick for monotonic_ns. The
    # performance clock is shared across processes; the local sequence also
    # orders events from the same process if that counter ties.
    order = [time.perf_counter_ns(), os.getpid(), next(_event_sequence)]
    payload = {"schema_version": "iqs-runtime-log/1", "timestamp_utc": now,
               "_event_order": order, **payload}
    line = json.dumps(payload, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
    deadline = time.monotonic() + 0.4
    while True:
        try:
            with control_lock(log_path.with_suffix(".lock")):
                _advance_rotation(log_path)
                # A terminated writer may have left a partial final line.
                with log_path.open("a+b") as stream:
                    if stream.seek(0, os.SEEK_END):
                        stream.seek(-1, os.SEEK_END)
                        if stream.read(1) != b"\n":
                            stream.write(b"\n")
                handler = _LocalHandler(log_path, maxBytes=2 * 1024 * 1024, backupCount=2,
                                        encoding="utf-8", delay=True)
                try:
                    handler.handle(logging.LogRecord(__name__, logging.ERROR, "", 0, line, (), None))
                finally:
                    handler.close()
            return
        except ControlBusyError:
            if time.monotonic() >= deadline:
                raise
            time.sleep(0.01)


def append_operation_failure(directory, observation, chain, owned):
    """Write only already-projected identifiers and structural error facts."""
    payload = {key: observation[key] for key in ("owner", "run_id", "attempt_id", "step_id")}
    payload.update(state="failed", code=observation["actual"], chain=chain)
    payload["version"] = observation["version"]
    if owned:
        payload.update(native_run_id=owned[0], native_attempt_id=owned[1])
    if observation.get("details_ref"):
        payload["details_ref"] = observation["details_ref"]
    _append(directory, "runtime-failures.jsonl", payload)


def append_operation_checkpoint(directory, payload):
    _append(directory, "runtime-events.jsonl", payload)


def read_operation_trace(directory, owner, run, attempt):
    """Read the retained owner trace without locks, retries or feedback writes."""
    return _read_records(directory, owner, run, attempt, ("runtime-events.jsonl", "runtime-failures.jsonl"))


def read_operation_failures(directory, owner, run, attempt):
    """Read only original causes, separately from the public lifecycle checkpoints."""
    return _read_records(directory, owner, run, attempt, ("runtime-failures.jsonl",))


def _stored_order(row):
    order = row.pop("_event_order", None)
    legacy_tick = row.pop("_monotonic_ns", None)
    if isinstance(order, list) and len(order) == 3 and all(type(value) is int and value >= 0 for value in order):
        return (2, *order)
    if type(legacy_tick) is int and legacy_tick >= 0:
        return (1, legacy_tick)
    return (0,)  # Older files retain stable file order within a tied UTC stamp.


def _read_records(directory, owner, run, attempt, filenames):
    events = []
    for filename in filenames:
        for suffix in (".2", ".1", ".rotating", ""):
            path = physical_path(directory / (filename + suffix))
            try:
                with path.open("rb") as stream:
                    for line in stream:
                        try:
                            row = json.loads(line)
                        except (ValueError, RecursionError):
                            continue  # A killed writer may leave a torn final row.
                        if (isinstance(row, dict) and isinstance(row.get("timestamp_utc"), str)
                                and row.get("owner") == owner and (run, attempt) in (
                                    (row.get("run_id"), row.get("attempt_id")),
                                    (row.get("native_run_id"), row.get("native_attempt_id")),
                                )):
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
