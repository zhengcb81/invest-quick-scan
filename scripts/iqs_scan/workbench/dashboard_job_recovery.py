"""Owner of durable job action idempotency and original inspection hints."""

from collections.abc import Mapping
from contextlib import AbstractContextManager
from pathlib import Path
from typing import Protocol

from .dashboard_errors import OwnerJobError
from .dashboard_job_records import PROTOCOL, digest, now, read_record, write_record
from .dashboard_locks import control_lock


class JobRecoveryJournal(Protocol):
    """Storage-neutral port used by the public job recovery operations."""

    def lock_action(self, owner_job_id: str) -> AbstractContextManager: ...

    def load_action(self, owner_job_id: str, action: str, idempotency_key: str) -> dict | None: ...

    def record_action(self, owner_job_id: str, action: str, idempotency_key: str,
                      result: Mapping, *, replace: bool = False) -> None: ...

    def load_observation(self, owner_job_id: str) -> dict | None: ...

    def save_observation(self, owner_job_id: str, observation: Mapping) -> None: ...


class FileJobRecoveryJournal:
    """Keep the same files, encoding and interprocess lock as existing installs."""

    def __init__(self, root: Path):
        self._root = root

    def lock_action(self, owner_job_id):
        path = self._root / "locks" / ("job-" + digest(owner_job_id)[:32] + ".lock")
        return control_lock(path)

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

    def record_action(self, owner_job_id, action, idempotency_key, result, *, replace=False):
        path = self._action_path(owner_job_id, action, idempotency_key)
        if path.exists() and not replace:
            return  # Kernel lock held by the caller; first writer wins.
        write_record(path, {"protocol": PROTOCOL, "owner_job_id": owner_job_id,
                      "action": action, "idempotency_key": idempotency_key,
                      "action_result": result, "recorded_at": now()})

    def save_observation(self, owner_job_id, observation):
        record = {"protocol": PROTOCOL, "owner_job_id": owner_job_id, **observation}
        write_record(self._observation_path(owner_job_id), record)
