"""Unified physical rollover durability R01..R05 and B-04 subprocess checks (RC-06 / RC-08)."""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from iqs_scan.foundation.api import RotatingJsonlWriter
from tests.support.compliance_rollover import assert_rollover_durability
from tests.support.fixtures import (
    assert_no_new_console_windows,
    run_dual_readonly_fault,
)

ROOT = Path(__file__).resolve().parents[2]


def _writer_factory(log_path: Path, max_bytes: int):
    writer = RotatingJsonlWriter(
        log_path,
        max_bytes=max_bytes,
        backup_count=64,
        lock_timeout_seconds=10.0,
    )
    return writer.append_record


def _worker_cmd_factory(worker_idx: int, log_dir: Path, events_per_worker: int):
    worker_script = (
        "import os, sys; from pathlib import Path; "
        "from iqs_scan.foundation.runtime_log import RotatingJsonlWriter; "
        "w = RotatingJsonlWriter(Path(sys.argv[1]), max_bytes=2048, backup_count=64, lock_timeout_seconds=10.0); "
        "pid = os.getpid(); wid = int(sys.argv[2]); count = int(sys.argv[3]); "
        "ok = all(w.append_record({'pid': pid, 'seq': i, 'worker': wid, 'pad': 'r' * 120}) for i in range(count)); "
        "raise SystemExit(0 if ok else 1)"
    )
    env = {**os.environ, "PYTHONPATH": str(ROOT / "scripts")}
    cmd = [
        sys.executable,
        "-B",
        "-c",
        worker_script,
        str(log_dir / "race.jsonl"),
        str(worker_idx),
        str(events_per_worker),
    ]
    return cmd, env


def test_rollover_durability_r01_through_r05(tmp_path):
    base_env = {
        **os.environ,
        "PYTHONPATH": str(ROOT / "scripts"),
        "PYTHONPYCACHEPREFIX": str(tmp_path / "pycache"),
    }
    base_env.pop("RESEARCH_FEEDBACK_OUT", None)

    r05_success_cmd = [
        sys.executable,
        "-X",
        "utf8",
        str(ROOT / "scripts" / "open_dashboard.py"),
        "--data-root",
        str(ROOT),
        "--plan",
    ]
    r05_failure_cmd = [
        sys.executable,
        "-X",
        "utf8",
        str(ROOT / "scripts" / "query_contract_cli.py"),
        "--unknown-rollover-probe",
    ]

    result = assert_rollover_durability(
        writer_factory=_writer_factory,
        worker_cmd_factory=_worker_cmd_factory,
        r05_success_cmd=r05_success_cmd,
        r05_failure_cmd=r05_failure_cmd,
        r05_primary_env_var="IQS_FEEDBACK_RUNS_ROOT",
        r05_fallback_env_var="RESEARCH_FEEDBACK_DIR",
        r05_base_env=base_env,
        r05_cwd=ROOT,
        r05_stderr_mode="human",
        work_dir=tmp_path / "durability",
        max_bytes=2048,
        workers=2,
        events_per_worker=200,
        min_rotations=5,
    )
    assert result["passed"] is True
    assert set(result["scenarios"].keys()) == {"R01", "R02", "R03", "R04", "R05"}


def test_dual_readonly_owner_job_cli_preserves_protocol_and_no_console_windows(tmp_path):
    base_env = {**os.environ, "PYTHONPATH": str(ROOT / "scripts")}
    base_env.pop("RESEARCH_FEEDBACK_OUT", None)
    blocked_runs = tmp_path / "blocked_runs"
    cmd = [
        sys.executable,
        "-B",
        "-X",
        "utf8",
        str(ROOT / "scripts" / "owner_job_cli.py"),
        "--origin",
        "http://example.invalid:8766",
        "--operation",
        "list-jobs",
    ]

    def _run_probe():
        return run_dual_readonly_fault(
            cmd,
            env=base_env,
            cwd=ROOT,
            readonly_paths=[blocked_runs],
            primary_env_var="IQS_FEEDBACK_RUNS_ROOT",
            fallback_env_var="RESEARCH_FEEDBACK_DIR",
        )

    monitor = assert_no_new_console_windows(_run_probe)
    assert monitor["new_visible_windows"] == 0
    outcome = monitor["result"]
    assert outcome.returncode == 2
    reply = json.loads(outcome.stdout)
    assert reply["ok"] is False and reply["error"]["code"] == "origin_invalid"
    assert "tracking incomplete" in outcome.stderr or "runtime log write failed" in outcome.stderr
