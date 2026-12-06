"""S6: every durable store refuses a write after its transaction scope closes.

Each case proves the same three things in order:

1. the guarded write really happened (the target file exists and hashes to the
   value produced inside the scope),
2. a write after a *normal* exit and after an *exception* exit raises the named
   closed-scope error,
3. the target file's SHA-256 is byte-identical before and after the refused
   writes and no ``.tmp``/``.pending`` residue is left behind.

The last assertion is what makes this a real negative test: a refusal that
still touched a byte would be caught here.
"""

from __future__ import annotations

import hashlib
from pathlib import Path

import pytest

from iqs_scan.workbench.dashboard_batch_records import (
    BATCH_PROTOCOL,
    BatchRecords,
    batch_digest,
)
from iqs_scan.workbench.dashboard_delivery_jobs import DeliveryJobs
from iqs_scan.workbench.dashboard_job_command_journal import FileCommandJournal
from iqs_scan.workbench.dashboard_job_recovery import FileJobRecoveryJournal
from iqs_scan.workbench.dashboard_jobs import PreparationJobs

RUN_ID = "run-" + "a" * 32
PREPJOB_ID = "prepjob_" + "b" * 32
DELIVERYJOB_ID = "deliveryjob_" + "c" * 32
BATCH_ID = "batch-" + "d" * 32
COMMAND_ID = "command-" + "e" * 32


def _snapshot(root: Path) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def _residue(root: Path) -> list[str]:
    return [path.name for path in root.rglob("*") if path.name.endswith((".tmp", ".pending"))]


def _command_record(state: str = "submitting") -> dict:
    return {
        "protocol": "iqs.owner_command/1.0.0",
        "command_id": COMMAND_ID,
        "idempotency_key": "idem-guard-1",
        "kind": "run_scan",
        "owner_job_id": None,
        "owner_kind": None,
        "entity_id": "ENT_A",
        "company": {},
        "scan_scope": {},
        "as_of": None,
        "limits_ref": None,
        "limits_target": "stockqa.configured_budget",
        "return_to": None,
        "state": state,
        "created_at": "2026-12-06T00:00:00Z",
        "updated_at": "2026-12-06T00:00:00Z",
        "submission": None,
        "error": None,
    }


def _command_path(root: Path) -> Path:
    from iqs_scan.workbench.dashboard_job_records import digest

    return root / "commands" / (digest({"command_id": COMMAND_ID})[:32] + ".json")


# ------------------------------------------------------------ command journal
def test_command_journal_refuses_write_after_submission_closes(tmp_path):
    journal = FileCommandJournal(tmp_path)
    with journal.submission(COMMAND_ID, "idem-guard-1") as binding:
        binding.save(_command_record())
    target = _command_path(tmp_path)
    assert target.is_file(), "the guarded write inside the scope must produce the record"
    before = _snapshot(tmp_path)

    with pytest.raises(RuntimeError, match="^command_submission_closed$"):
        binding.save(_command_record("submitted"))
    with pytest.raises(RuntimeError, match="^command_journal_write_outside_submission$"):
        journal.save(_command_record("submitted"))

    assert _snapshot(tmp_path) == before
    assert _residue(tmp_path) == []


def test_command_journal_refuses_write_after_exception_exit(tmp_path):
    journal = FileCommandJournal(tmp_path)
    with pytest.raises(ValueError, match="synthetic"):
        with journal.submission(COMMAND_ID, "idem-guard-2") as binding:
            binding.save(_command_record())
            raise ValueError("synthetic crash inside the scope")
    target = _command_path(tmp_path)
    assert target.is_file()
    before = _snapshot(tmp_path)

    with pytest.raises(RuntimeError, match="^command_submission_closed$"):
        binding.save(_command_record("submitted"))

    assert _snapshot(tmp_path) == before
    assert _residue(tmp_path) == []


# ----------------------------------------------------------- recovery journal
def test_recovery_journal_refuses_write_after_transaction_closes(tmp_path):
    journal = FileJobRecoveryJournal(tmp_path)
    with journal.transaction(RUN_ID) as transaction:
        transaction.record_action("resume", "key-1", {"action": "resume", "outcome": "requested"})
        transaction.save_observation({"observed_at": "2026-12-06T00:00:00Z"})
    produced = [path for path in (tmp_path / "actions" / RUN_ID).glob("resume-*.json")]
    assert len(produced) == 1, "the in-scope action write must produce exactly one record"
    assert (tmp_path / "observations" / (RUN_ID + ".json")).is_file()
    before = _snapshot(tmp_path)

    with pytest.raises(RuntimeError, match="^recovery_submission_closed$"):
        transaction.record_action("resume", "key-2", {"action": "resume", "outcome": "unknown"})
    with pytest.raises(RuntimeError, match="^recovery_submission_closed$"):
        transaction.save_observation({"observed_at": "2026-12-06T00:00:01Z"})

    assert _snapshot(tmp_path) == before
    assert _residue(tmp_path) == []


def test_recovery_journal_refuses_write_after_exception_exit(tmp_path):
    journal = FileJobRecoveryJournal(tmp_path)
    with pytest.raises(ValueError, match="synthetic"):
        with journal.transaction(RUN_ID) as transaction:
            transaction.record_action("cancel", "key-1", {"action": "cancel", "outcome": "unknown"})
            raise ValueError("synthetic crash inside the scope")
    assert len(list((tmp_path / "actions" / RUN_ID).glob("cancel-*.json"))) == 1
    before = _snapshot(tmp_path)

    with pytest.raises(RuntimeError, match="^recovery_submission_closed$"):
        transaction.record_action("cancel", "key-2", {"action": "cancel", "outcome": "unknown"})

    assert _snapshot(tmp_path) == before
    assert _residue(tmp_path) == []


# -------------------------------------------------------------- batch records
def _batch_record(state: str = "running") -> dict:
    return {
        "protocol": BATCH_PROTOCOL,
        "batch_id": BATCH_ID,
        "state": state,
        "entries": [],
        "max_concurrency": 1,
        "selection_sha256": batch_digest([]),
    }


def test_batch_records_refuse_write_after_transaction_closes(tmp_path):
    records = BatchRecords(tmp_path, lambda entries: entries)
    with records.transaction() as transaction:
        transaction.write(_batch_record())
    target = tmp_path / (BATCH_ID + ".json")
    assert target.is_file()
    before = _snapshot(tmp_path)

    with pytest.raises(RuntimeError, match="^batch_records_transaction_closed$"):
        transaction.write(_batch_record("paused"))
    with pytest.raises(RuntimeError, match="^batch_records_write_outside_transaction$"):
        records.write(_batch_record("paused"))

    assert _snapshot(tmp_path) == before
    assert _residue(tmp_path) == []


def test_batch_records_refuse_write_after_exception_exit(tmp_path):
    records = BatchRecords(tmp_path, lambda entries: entries)
    with pytest.raises(ValueError, match="synthetic"):
        with records.transaction() as transaction:
            transaction.write(_batch_record())
            raise ValueError("synthetic crash inside the scope")
    assert (tmp_path / (BATCH_ID + ".json")).is_file()
    before = _snapshot(tmp_path)

    with pytest.raises(RuntimeError, match="^batch_records_transaction_closed$"):
        transaction.write(_batch_record("paused"))

    assert _snapshot(tmp_path) == before
    assert _residue(tmp_path) == []


# ----------------------------------------------------------- preparation jobs
def _preparation_record(state: str = "preparing") -> dict:
    return {"protocol": "iqs.preparation_job/1.0.0", "job_id": PREPJOB_ID, "state": state}


def test_preparation_jobs_refuse_write_after_transaction_closes(tmp_path):
    jobs = PreparationJobs(None, tmp_path, None)
    with jobs.transaction() as transaction:
        transaction.write(_preparation_record())
    target = tmp_path / (PREPJOB_ID + ".json")
    assert target.is_file()
    before = _snapshot(tmp_path)

    with pytest.raises(RuntimeError, match="^preparation_job_transaction_closed$"):
        transaction.write(_preparation_record("registered"))
    with pytest.raises(RuntimeError, match="^preparation_job_write_outside_transaction$"):
        jobs._write(jobs._path(PREPJOB_ID), _preparation_record("registered"))

    assert _snapshot(tmp_path) == before
    assert _residue(tmp_path) == []


def test_preparation_jobs_refuse_write_after_exception_exit(tmp_path):
    jobs = PreparationJobs(None, tmp_path, None)
    with pytest.raises(ValueError, match="synthetic"):
        with jobs.transaction() as transaction:
            transaction.write(_preparation_record())
            raise ValueError("synthetic crash inside the scope")
    assert (tmp_path / (PREPJOB_ID + ".json")).is_file()
    before = _snapshot(tmp_path)

    with pytest.raises(RuntimeError, match="^preparation_job_transaction_closed$"):
        transaction.write(_preparation_record("registered"))

    assert _snapshot(tmp_path) == before
    assert _residue(tmp_path) == []


# -------------------------------------------------------------- delivery jobs
def _delivery_record(state: str = "running") -> dict:
    return {
        "protocol": "iqs.delivery_job/1.0.0",
        "job_id": DELIVERYJOB_ID,
        "deployment_sha256": "e" * 64,
        "state": state,
        "entries": [],
    }


def _delivery_jobs(root: Path) -> DeliveryJobs:
    return DeliveryJobs(None, root, "e" * 64, None, None)


def test_delivery_jobs_refuse_write_after_transaction_closes(tmp_path):
    jobs = _delivery_jobs(tmp_path)
    with jobs.transaction() as transaction:
        transaction.write(_delivery_record())
    target = tmp_path / (DELIVERYJOB_ID + ".json")
    assert target.is_file()
    before = _snapshot(tmp_path)

    with pytest.raises(RuntimeError, match="^delivery_job_transaction_closed$"):
        transaction.write(_delivery_record("partial"))
    with pytest.raises(RuntimeError, match="^delivery_job_write_outside_transaction$"):
        jobs._write(jobs._path(DELIVERYJOB_ID), _delivery_record("partial"))

    assert _snapshot(tmp_path) == before
    assert _residue(tmp_path) == []


def test_delivery_jobs_refuse_write_after_exception_exit(tmp_path):
    jobs = _delivery_jobs(tmp_path)
    with pytest.raises(ValueError, match="synthetic"):
        with jobs.transaction() as transaction:
            transaction.write(_delivery_record())
            raise ValueError("synthetic crash inside the scope")
    assert (tmp_path / (DELIVERYJOB_ID + ".json")).is_file()
    before = _snapshot(tmp_path)

    with pytest.raises(RuntimeError, match="^delivery_job_transaction_closed$"):
        transaction.write(_delivery_record("partial"))

    assert _snapshot(tmp_path) == before
    assert _residue(tmp_path) == []


# ------------------------------------------------------------- static evidence
def test_owner_job_facade_never_calls_a_bare_command_journal_save():
    source = (
        Path(__file__).resolve().parents[1]
        / "scripts/iqs_scan/workbench/dashboard_job_facade.py"
    ).read_text(encoding="utf-8")
    assert "self._commands.save(" not in source
    assert "self._commands.submission(" in source


def test_recovery_journal_no_longer_exposes_a_separate_lock_action():
    source = (
        Path(__file__).resolve().parents[1]
        / "scripts/iqs_scan/workbench/dashboard_job_recovery.py"
    ).read_text(encoding="utf-8")
    assert "def lock_action" not in source
    assert "def transaction" in source
