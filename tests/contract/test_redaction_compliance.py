"""Unified 32-vector redaction compliance and diagnostic summary checks (RC-06 / RC-07)."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

from iqs_scan.foundation.api import (
    exception_diagnostic,
    redact_diagnostic_text,
    redacted_output_lines,
)
from tools.anti_trick_gate_spec.compliance_redaction import (
    BENIGN_CASES,
    REDACTION_VECTORS,
    assert_redaction_compliance,
)

ROOT = Path(__file__).resolve().parents[2]


def test_redact_diagnostic_text_passes_32_vector_compliance():
    report = assert_redaction_compliance(redact_diagnostic_text)
    assert report.passed is True
    assert report.passed_vectors == 32
    assert report.passed_benign == 4


def test_redacted_output_lines_streaming_passes_32_vector_compliance():
    def _stream_redact(text: str) -> str:
        return "".join(redacted_output_lines(iter(text.splitlines(keepends=True)), ()))

    report = assert_redaction_compliance(_stream_redact)
    assert report.passed is True
    assert report.passed_vectors == 32
    assert report.passed_benign == 4


def test_exception_diagnostic_keeps_redacted_summary_and_tail_traceback():
    for vec in REDACTION_VECTORS:
        try:
            raise RuntimeError(vec.sample)
        except RuntimeError as exc:
            diag = exception_diagnostic(exc)
        encoded = json.dumps(diag, ensure_ascii=True)
        assert diag.get("summary")
        assert diag.get("traceback_tail")
        assert diag["chain"][0].get("summary")
        for secret in vec.forbidden_substrings:
            assert secret not in encoded, f"{vec.vector_id} leaked in exception_diagnostic"

    for case in BENIGN_CASES:
        try:
            raise ValueError(case.sample)
        except ValueError as exc:
            diag = exception_diagnostic(exc)
        for required in case.required_substrings:
            assert required in diag["summary"]
            assert required in diag["traceback_tail"]


def test_feedback_owner_logs_runtime_errors_and_never_prints_raw_secret_to_stdout(tmp_path):
    runs = tmp_path / "runs"
    runs.mkdir()
    db = tmp_path / "owner.sqlite"
    secret = "synth_feedback_owner_secret_776655"
    # Inject a ValueError containing an Authorization secret through the owner command.
    code = (
        "import sys; sys.path.insert(0, 'scripts'); "
        "from iqs_scan.tools import feedback_owner; "
        f"feedback_owner._payload = lambda *_a, **_k: (_ for _ in ()).throw("
        f"ValueError('Authorization: Bearer {secret}')); "
        "raise SystemExit(feedback_owner.main("
        f"['--db', {str(db)!r}, '--runs-root', {str(runs)!r}, 'triage']))"
    )
    env = {
        **os.environ,
        "IQS_FEEDBACK_RUNS_ROOT": str(runs),
        "RESEARCH_FEEDBACK_DIR": str(tmp_path / "outbox"),
    }
    env.pop("RESEARCH_FEEDBACK_OUT", None)
    proc = subprocess.run(
        [sys.executable, "-B", "-c", code],
        cwd=ROOT,
        env=env,
        input="{}",
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=20,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    assert proc.returncode == 2
    assert secret not in proc.stdout
    assert secret not in proc.stderr
    reply = json.loads(proc.stdout)
    assert reply == {"code": "invalid_request"}
    log = runs / "dashboard-runtime" / "runtime-failures.jsonl"
    assert log.is_file()
    raw_log = log.read_text(encoding="utf-8")
    assert secret not in raw_log
    records = [json.loads(line) for line in raw_log.splitlines() if line.strip()]
    assert any(rec.get("step_id") == "feedback.owner" and rec.get("summary") for rec in records)
