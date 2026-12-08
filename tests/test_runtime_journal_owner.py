"""Recover an IQS owner failure without its optional per-cause record."""

import json
import subprocess
import sys
from pathlib import Path

import pytest

from scripts.iqs_scan.foundation.api import (
    operation_scope,
    read_owned_operation_failure,
    record_operation_failure,
)

ROOT = Path(__file__).resolve().parents[1]
RUN = "deliveryjob_fixture"
ATTEMPT = "native-child"
STEP = "delivery.worker"


def record_native_fault(state):
    with operation_scope(RUN, ATTEMPT, recoverable=True):
        try:
            raise OSError("synthetic closed receiver pipe")
        except OSError as error:
            return record_operation_failure(error, STEP, directory=state, code="delivery_worker_unconfirmed")


@pytest.mark.parametrize("damage", ["missing", "torn", "missing_chain", "blocked_active_journal"])
def test_original_native_owner_failure_survives_unreadable_diagnostic(tmp_path, monkeypatch, damage):
    outbox = tmp_path / "f4.jsonl"
    state = tmp_path / "runtime"
    monkeypatch.setenv("RESEARCH_FEEDBACK_RUN_ID", "supervisor-run")
    monkeypatch.setenv("RESEARCH_FEEDBACK_ATTEMPT_ID", "supervisor-attempt")
    monkeypatch.setenv("RESEARCH_FEEDBACK_OUT", str(outbox))
    original = record_native_fault(state)
    assert original["recorded"] is True and original["feedback_recorded"] is True
    assert original["observation"]["step_id"].startswith(STEP + "/")
    record, = (state / "diagnostics").iterdir()
    assert read_owned_operation_failure(state, RUN, ATTEMPT, STEP) == original
    if damage == "missing_chain":
        stripped = {key: value for key, value in original.items() if key != "chain"}
        record.write_text(json.dumps(stripped), encoding="utf-8")
    elif damage == "torn":
        record.write_bytes(b'{"observation":')
    else:
        record.unlink()

    log = state / "runtime-failures.jsonl"
    if damage == "blocked_active_journal":
        log.rename(log.with_suffix(".jsonl.1"))
        log.mkdir()
    frozen = {path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()}

    restored = read_owned_operation_failure(state, RUN, ATTEMPT, STEP)
    assert restored is not None
    assert restored["recorded"] is True
    assert (restored["native_run_id"], restored["native_attempt_id"]) == (RUN, ATTEMPT)
    assert restored["observation"]["step_id"] == original["observation"]["step_id"]
    assert restored["observation"]["actual"] == original["observation"]["actual"]
    assert restored["chain"] == original["chain"]
    assert restored["chain"][0]["frames"][-1]["function"] == "record_native_fault"
    assert restored.get("details_ref") is None and restored.get("feedback_recorded") is None
    assert "details_ref" not in restored["observation"]
    assert read_owned_operation_failure(state, RUN, ATTEMPT, "delivery.receiver") is None
    assert read_owned_operation_failure(state, "supervisor-run", "supervisor-attempt", STEP) is None

    cold = subprocess.run(
        [sys.executable, "-B", str(ROOT / "scripts" / "iqs_feedback_owner.py"),
         "get-run-trace", RUN, ATTEMPT, "--state-root", str(state)],
        stdin=subprocess.DEVNULL, capture_output=True, timeout=12,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    assert cold.returncode == 0 and not cold.stderr
    replay, = json.loads(cold.stdout)["events"]
    assert replay["chain"] == restored["chain"]
    assert replay["code"] == restored["observation"]["actual"]
    assert {path: path.read_bytes() for path in tmp_path.rglob("*") if path.is_file()} == frozen


def test_per_cause_creation_failure_leaves_recoverable_nonpublic_journal(tmp_path, monkeypatch):
    state = tmp_path / "runtime"
    state.mkdir()
    (state / "diagnostics").write_bytes(b"occupied by fixture")
    monkeypatch.setenv("RESEARCH_FEEDBACK_OUT", str(tmp_path / "f4.jsonl"))
    original = record_native_fault(state)
    assert original["recorded"] is False and original["feedback_recorded"] is True
    published, = (tmp_path / "f4.jsonl").read_bytes().splitlines()
    assert "details_ref" not in json.loads(published)

    restored = read_owned_operation_failure(state, RUN, ATTEMPT, STEP)
    assert restored is not None
    assert restored["recorded"] is True
    assert restored["chain"][0]["type"] == "OSError"
    assert "details_ref" not in restored and "feedback_recorded" not in restored
    assert (state / "diagnostics").read_bytes() == b"occupied by fixture"
