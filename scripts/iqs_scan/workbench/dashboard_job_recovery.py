"""Owner of durable job action idempotency and original inspection hints."""

from collections.abc import Mapping
from contextlib import AbstractContextManager, contextmanager
from pathlib import Path
from typing import Protocol

from .dashboard_errors import OwnerJobError
from .dashboard_job_records import PROTOCOL, digest, now, read_record, write_record
from .dashboard_locks import control_lock


class RecoverySubmission(Protocol):
    """The only writable handle inside one owner job's recovery lock."""

    def load_action(self, action: str, idempotency_key: str) -> dict | None: ...

    def record_action(self, action: str, idempotency_key: str, result: Mapping,
                      *, replace: bool = False) -> None: ...

    def load_observation(self) -> dict | None: ...

    def save_observation(self, observation: Mapping) -> None: ...


class JobRecoveryJournal(Protocol):
    """Storage-neutral port used by the public job recovery operations."""

    def load_action(self, owner_job_id: str, action: str, idempotency_key: str) -> dict | None: ...

    def load_observation(self, owner_job_id: str) -> dict | None: ...

    def transaction(self, owner_job_id: str) -> AbstractContextManager[RecoverySubmission]: ...


class FileJobRecoveryJournal:
    """Keep the same files, encoding and interprocess lock as existing installs.

    Every write happens through :meth:`transaction`. The handle is closed the
    moment the ``with`` block exits (normally or by exception), so a late
    ``record_action``/``save_observation`` fails before touching a byte.
    """

    def __init__(self, root: Path):
        self._root = root

    def _lock_path(self, owner_job_id):
        return self._root / "locks" / ("job-" + digest(owner_job_id)[:32] + ".lock")

    def _observation_path(self, owner_job_id):
        return self._root / "observations" / (owner_job_id + ".json")

    def load_observation(self, owner_job_id):
        # This is a derived hint. Missing, malformed or misfiled records cannot
        # prove completion, and should not block the independent native read.
        try:
            record = read_record(self._observation_path(owner_job_id))
        except (OSError, ValueError, TypeError, AttributeError):
            return None
        if record.get("protocol") != PROTOCOL or record.get("owner_job_id") != owner_job_id:
            return None
        return record

    def _action_path(self, owner_job_id, action, idempotency_key):
        # 32 hex keeps action files well under the Windows MAX_PATH budget
        # (the same 32-char digest convention as the delivery job ids).
        key = digest({"owner_job_id": owner_job_id, "action": action,
                      "idempotency_key": idempotency_key})[:32]
        return self._root / "actions" / owner_job_id / f"{action}-{key}.json"

    def load_action(self, owner_job_id, action, idempotency_key):
        path = self._action_path(owner_job_id, action, idempotency_key)
        try:
            record = read_record(path)
        except FileNotFoundError:
            return None
        except (OSError, ValueError, TypeError, AttributeError) as source_error:
            raise OwnerJobError("action_record_unavailable", "原动作记录不可读，需核对原任务。", 409) from source_error
        if record.get("protocol") != PROTOCOL or record.get("action") != action \
                or record.get("owner_job_id") != owner_job_id \
                or record.get("idempotency_key") != idempotency_key \
                or not isinstance(record.get("action_result"), dict):
            raise OwnerJobError("action_record_unavailable", "原动作记录不匹配，需核对原任务。", 409)
        return record

    @contextmanager
    def transaction(self, owner_job_id):
        """Hold the owner job's kernel lock and expose one writable handle."""
        with control_lock(self._lock_path(owner_job_id)):
            binding = _FileRecoverySubmission(self, owner_job_id)
            try:
                yield binding
            finally:
                binding.close()

    def _record_action(self, owner_job_id, action, idempotency_key, result, *, replace=False):
        path = self._action_path(owner_job_id, action, idempotency_key)
        if path.exists() and not replace:
            return  # Kernel lock held by the caller; first writer wins.
        write_record(path, {"protocol": PROTOCOL, "owner_job_id": owner_job_id,
                      "action": action, "idempotency_key": idempotency_key,
                      "action_result": result, "recorded_at": now()})

    def _save_observation(self, owner_job_id, observation):
        record = {"protocol": PROTOCOL, "owner_job_id": owner_job_id, **observation}
        write_record(self._observation_path(owner_job_id), record)


class _FileRecoverySubmission:
    """One closed-on-exit write scope for a single owner job."""

    def __init__(self, journal: FileJobRecoveryJournal, owner_job_id: str):
        self.__journal = journal
        self.__owner_job_id = owner_job_id
        self.__closed = False

    def close(self) -> None:
        self.__closed = True

    def __require_open(self) -> None:
        if self.__closed:
            raise RuntimeError("recovery_submission_closed")

    def load_action(self, action, idempotency_key):
        self.__require_open()
        return self.__journal.load_action(self.__owner_job_id, action, idempotency_key)

    def record_action(self, action, idempotency_key, result, *, replace=False):
        self.__require_open()
        self.__journal._record_action(
            self.__owner_job_id, action, idempotency_key, result, replace=replace)

    def load_observation(self):
        self.__require_open()
        return self.__journal.load_observation(self.__owner_job_id)

    def save_observation(self, observation):
        self.__require_open()
        self.__journal._save_observation(self.__owner_job_id, observation)
