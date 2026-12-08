"""Own the existing command, idempotency and submission-lock files."""
from __future__ import annotations

import threading
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol

from .dashboard_errors import OwnerJobError
from .dashboard_job_records import (
    PROTOCOL,
    command_id_is_valid,
    digest,
    now,
    read_record,
    write_record,
)
from .dashboard_locks import control_lock


@dataclass(frozen=True)
class CommandCatalog:
    records: tuple[dict, ...]
    degraded: bool


class CommandSubmission(Protocol):
    """The only writable handle for one command's locked submission scope."""

    def read(self) -> dict | None: ...

    def record_intent(self, record: dict, *, adopt_existing: bool = False) -> None: ...

    def save(self, record: dict) -> None: ...


class CommandJournal(Protocol):
    """Storage-neutral port: reads are public, writes need a live submission."""

    def load(self, command_id: str, *, missing_ok: bool = False) -> dict | None: ...

    def catalog(self) -> CommandCatalog: ...

    def submission(self, command_id: str, idempotency_key: str) -> AbstractContextManager[CommandSubmission]: ...


def _record_matches(record: dict, command_id: str) -> bool:
    return (
        record.get("protocol") == PROTOCOL
        and record.get("command_id") == command_id
        and isinstance(record.get("idempotency_key"), str)
        and isinstance(record.get("state"), str)
        and all(record.get(key) is None or isinstance(record[key], str)
                for key in ("owner_job_id", "updated_at"))
    )


class FileCommandJournal:
    """Read and write the original durable paths without moving prior jobs.

    ``save`` is kept for the legacy call sites but only succeeds while the
    calling thread holds an open :meth:`submission` handle. A closed handle, or
    a write after the ``with`` block, is refused before any byte is produced.
    """

    def __init__(self, state_root):
        self.__root = Path(state_root)
        self.__active = threading.local()

    def __command_path(self, command_id: str) -> Path:
        if not command_id_is_valid(command_id):
            raise OwnerJobError("command_id_invalid", "command_id格式无效。")
        return self.__root / "commands" / (digest({"command_id": command_id})[:32] + ".json")

    def load(self, command_id: str, *, missing_ok: bool = False) -> dict | None:
        path = self.__command_path(command_id)
        try:
            record = read_record(path)
        except FileNotFoundError as source_error:
            if missing_ok:
                return None
            raise OwnerJobError("command_unknown", "没有该命令记录。", 404) from source_error
        except (OSError, ValueError, TypeError, AttributeError) as source_error:
            raise OwnerJobError("command_corrupt",
                "命令记录损坏；原文件保留，不按空记录重发。", 409) from source_error
        if not _record_matches(record, command_id):
            raise OwnerJobError("command_corrupt", "命令记录协议不匹配。", 409)
        return record

    def save(self, record: dict) -> None:
        """Write through the open submission; refuse an unguarded write."""
        binding = self.__binding()
        if binding is None:
            raise RuntimeError("command_journal_write_outside_submission")
        binding.save(record)

    def catalog(self) -> CommandCatalog:
        records = []
        degraded = False
        try:
            paths = sorted((self.__root / "commands").glob("*.json"))
        except OSError:
            return CommandCatalog((), True)
        for path in paths:
            try:
                record = read_record(path)
                command_id = record.get("command_id")
                if (not command_id_is_valid(command_id) or not _record_matches(record, command_id)
                        or path.name != self.__command_path(command_id).name):
                    raise ValueError("command_catalog_identity_invalid")
            except (OSError, ValueError, TypeError, AttributeError):
                degraded = True
                continue
            records.append(record)
        return CommandCatalog(tuple(records), degraded)

    @contextmanager
    def submission(self, command_id: str, idempotency_key: str):
        locks = self.__root / "locks"
        key_lock = locks / ("key-" + digest(idempotency_key)[:32] + ".lock")
        command_lock = locks / ("command-" + digest(command_id)[:32] + ".lock")
        with control_lock(key_lock), control_lock(command_lock):
            binding = _FileCommandSubmission(self, self.__root / "idempotency", command_id, idempotency_key)
            previous = self.__active.binding if hasattr(self.__active, "binding") else None
            self.__active.binding = binding
            try:
                yield binding
            finally:
                self.__active.binding = previous
                binding.close()

    def __binding(self):
        return getattr(self.__active, "binding", None)

    def _persist(self, record: dict) -> None:
        """The single byte-producing write; only a submission may reach it."""
        record["updated_at"] = now()
        write_record(self.__command_path(record["command_id"]), record)


class _FileCommandSubmission:
    def __init__(self, journal: FileCommandJournal, index_root: Path, command_id: str, idempotency_key: str):
        self.__journal = journal
        self.__command_id = command_id
        self.__idempotency_key = idempotency_key
        self.__digest = digest({"idempotency_key": idempotency_key})
        self.__path = index_root / (self.__digest + ".json")
        self.__closed = False

    def close(self) -> None:
        self.__closed = True

    def __require_open(self) -> None:
        if self.__closed:
            raise RuntimeError("command_submission_closed")

    def read(self) -> dict | None:
        self.__require_open()
        try:
            index = read_record(self.__path)
            if (index.get("protocol") != PROTOCOL or index.get("idempotency_key_digest") != self.__digest
                    or not isinstance(index.get("command_id"), str)):
                raise ValueError("idempotency_index_invalid")
        except FileNotFoundError:
            return None
        except (OSError, ValueError, TypeError, AttributeError) as source_error:
            raise OwnerJobError("idempotency_index_corrupt",
                "幂等索引损坏；提交被拒绝，不冒新命令。", 409) from source_error
        try:
            record = self.__journal.load(index["command_id"])
        except OwnerJobError as error:
            # An existing binding always points to a previously saved intent.
            raise OwnerJobError("idempotency_index_dangling",
                "幂等索引指向的命令记录缺失；提交被拒绝，请核对owner-jobs目录。", 409,
                details={"command_id": index["command_id"], "index_error": error.code}) from error
        if record is None or record.get("idempotency_key") != self.__idempotency_key:
            raise OwnerJobError("idempotency_index_corrupt", "幂等索引与原命令不匹配。", 409)
        return record

    def save(self, record: dict) -> None:
        self.__require_open()
        if record.get("command_id") != self.__command_id:
            raise ValueError("command_submission_scope_mismatch")
        self.__journal._persist(record)

    def record_intent(self, record: dict, *, adopt_existing: bool = False) -> None:
        self.__require_open()
        if (record.get("command_id") != self.__command_id
                or record.get("idempotency_key") != self.__idempotency_key):
            raise ValueError("command_intent_scope_mismatch")
        if not adopt_existing:
            self.save(record)
        write_record(self.__path, {"protocol": PROTOCOL, "idempotency_key_digest": self.__digest,
                                  "command_id": self.__command_id, "bound_at": now()})
