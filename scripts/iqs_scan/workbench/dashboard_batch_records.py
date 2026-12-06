"""Typed file ownership for durable company-batch records."""

from __future__ import annotations

import hashlib
import json
import os
from contextlib import contextmanager
from pathlib import Path
import re
import threading
import time
import uuid
from collections.abc import Callable
from typing import Protocol


from .dashboard_job_catalog import read_job_catalog
BATCH_PROTOCOL = "iqs.dashboard_batch_reference/1.0.0"
BATCH_STATES = frozenset({
    "running", "draining", "paused", "blocked", "owner_ready",
    "needs_original_inspection", "abandoned",
})
_BATCH_ID = re.compile(r"batch-[a-f0-9]{32}")


# One byte bound for both sides of the atomic record protocol. Synthetic
# 5,000-scope engineering DTOs, including completed launch references, are
# exercised below this limit; raw owner work/answer payloads never belong here.
MAX_RECORD_BYTES = 16 * 1024 * 1024


class DashboardBatchError(ValueError):
    def __init__(self, code, message, status=400, details=None):
        super().__init__(message)
        self.code, self.message, self.status = code, message, status
        self.details = details or {}


def batch_digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True,
        allow_nan=False, separators=(",", ":")).encode("utf-8")).hexdigest()


def read_batch_file(path):
    def pairs(items):
        value = {}
        for key, item in items:
            if key in value:
                raise ValueError("duplicate_json_key")
            value[key] = item
        return value
    for attempt in range(8):
        try:
            raw = path.read_bytes()
            break
        except PermissionError:
            if attempt == 7:
                raise
            time.sleep(min(0.005 * 2 ** attempt, 0.04))
    if len(raw) > MAX_RECORD_BYTES:
        raise ValueError("batch_record_too_large")
    return json.loads(raw.decode("utf-8"), object_pairs_hook=pairs,
        parse_constant=lambda value: (_ for _ in ()).throw(ValueError("nonfinite_json")))


def write_batch_file(path, value):
    raw = (json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode("utf-8")
    if len(raw) > MAX_RECORD_BYTES:
        # Reject before touching any persisted bytes. A record the reader cannot
        # restore must never replace the previous complete crash-recovery state.
        raise ValueError("batch_record_too_large")
    pending = path.with_name(path.name + "." + uuid.uuid4().hex + ".pending")
    try:
        with pending.open("xb") as stream:
            stream.write(raw)
            stream.flush()
            os.fsync(stream.fileno())
        # Windows indexers/AV can briefly hold a reader without FILE_SHARE_DELETE.
        # Retry only the same atomic rename; never repeat an execution call.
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


class BatchRecordsTransaction(Protocol):
    """One closed-on-exit write scope for durable batch records."""

    def write(self, record: dict) -> None: ...


class BatchRecords:
    """Persist and validate one original batch or explicitly enumerate all batches."""

    def __init__(self, root: Path, order_entries: Callable[[list[dict]], list[dict]]):
        self.__root = root
        self.__order_entries = order_entries
        self.__active = threading.local()

    @staticmethod
    def has_records(root):
        return next(Path(root).glob("batch-*.json"), None) is not None

    def path(self, batch_id: str) -> Path:
        if not isinstance(batch_id, str) or _BATCH_ID.fullmatch(batch_id) is None:
            raise DashboardBatchError("batch_unknown", "没有该公司批", 404)
        return self.__root / (batch_id + ".json")

    def __validated(self, path: Path, record: dict) -> dict:
        entries = record.get("entries")
        if (record.get("protocol") != BATCH_PROTOCOL
            or _BATCH_ID.fullmatch(str(record.get("batch_id", ""))) is None
            or path.stem != record["batch_id"] or record.get("state") not in BATCH_STATES
            or not isinstance(entries, list) or not entries or len(entries) > 5000
            or type(record.get("max_concurrency")) is not int
            or record["max_concurrency"] < 1
            or any(not isinstance(entry, dict) or not self._valid_reference(entry) for entry in entries)):
            raise ValueError("batch_record_invalid")
        if [row["bundle_id"] for row in self.__order_entries(entries)] != [row["bundle_id"] for row in entries]:
            raise ValueError("batch_scope_order_changed")
        expected = batch_digest([[row["bundle_id"], row["entity_id"], row["bundle_fingerprint"]] for row in entries])
        if record.get("selection_sha256") != expected:
            raise ValueError("batch_selection_changed")
        return record

    def __load(self, path: Path, *, requested: bool = False) -> dict:
        try:
            return self.__validated(path, read_batch_file(path))
        except FileNotFoundError as error:
            if requested:
                raise DashboardBatchError("batch_unknown", "没有该公司批", 404) from error
            raise DashboardBatchError("batch_record_corrupt", "公司批记录在读取时消失；请按原记录核查", 409) from error
        except (OSError, ValueError, TypeError, KeyError, AttributeError) as error:
            raise DashboardBatchError("batch_record_corrupt", "公司批记录损坏；先核原owner，不能按空批重新派发", 409) from error

    def read(self, batch_id: str) -> dict:
        return self.__load(self.path(batch_id), requested=True)

    def catalog(self):
        return read_job_catalog(self.__root, "batch-*.json", self.__load)

    def list(self) -> list[dict]:
        return [self.__load(path) for path in sorted(self.__root.glob("batch-*.json"))]

    def write(self, record: dict) -> None:
        """Write through an open transaction; refuse an unguarded write."""
        transaction = getattr(self.__active, "binding", None)
        if transaction is None:
            raise RuntimeError("batch_records_write_outside_transaction")
        transaction.write(record)

    @contextmanager
    def transaction(self):
        """Open the only writable scope; it is closed when the block exits."""
        binding = _BatchRecordsTransaction(self)
        previous = getattr(self.__active, "binding", None)
        self.__active.binding = binding
        try:
            yield binding
        finally:
            self.__active.binding = previous
            binding.close()

    def _persist(self, record: dict) -> None:
        write_batch_file(self.path(record["batch_id"]), record)

    @staticmethod
    def _valid_reference(entry):
        return (isinstance(entry.get("bundle_id"), str)
            and re.fullmatch(r"[A-Za-z0-9_.-]{1,100}", entry["bundle_id"]) is not None
            and isinstance(entry.get("entity_id"), str) and bool(entry["entity_id"].strip())
            and re.fullmatch(r"[a-f0-9]{64}", str(entry.get("bundle_fingerprint", ""))) is not None
            and entry.get("state") in {"selected", "launching", "running", "attached", "owner_ready", "blocked", "failed"}
            and (entry.get("run_id") is None or re.fullmatch(r"run-[a-f0-9]{32}", str(entry["run_id"])) is not None))


class _BatchRecordsTransaction:
    """One closed-on-exit write scope; a late write touches no byte."""

    def __init__(self, records: BatchRecords):
        self.__records = records
        self.__closed = False

    def close(self) -> None:
        self.__closed = True

    def write(self, record: dict) -> None:
        if self.__closed:
            raise RuntimeError("batch_records_transaction_closed")
        self.__records._persist(record)
