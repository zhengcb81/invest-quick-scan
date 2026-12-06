"""Unified 32-vector redaction compliance and diagnostic summary checks (RC-06 / RC-07)."""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import time

from iqs_scan.foundation.api import (
    exception_diagnostic,
    redact_diagnostic_text,
    redacted_output_lines,
    run_cli_entrypoint,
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


def test_redaction_resists_quadratic_redos_chains():
    # Warm up regex compilation before timing.
    redact_diagnostic_text("warmup")
    payloads = (
        ("hyphen_2k", "a-" * 2000 + "x"),
        ("hyphen_4k", "a-" * 4000 + "x"),
        ("underscore_4k", "a_" * 4000 + "x"),
        ("whitespace_4k", " " * 4000 + "x"),
        ("quoted_chain_2k", '"a-"' * 2000 + "x"),
        ("quoted_hyphen_4k", '"' + "a-" * 4000 + '"'),
        ("unclosed_token_4k", 'token="' + "a" * 4000),
        ("unclosed_cookie_4k", 'Cookie: session="' + "a" * 4000),
        ("bearer_alpha_4k", "Bearer " + "a" * 4000),
        ("basic_alpha_4k", "Basic " + "a" * 4000),
        ("cookie_spaces_4k", "Cookie:" + " " * 4000 + "x"),
        ("set_cookie_spaces_4k", "Set-Cookie:" + " " * 4000 + "x"),
        ("cookie_spaces_fold_miss_4k", "Cookie:" + " " * 4000 + "\\n!"),
    )
    for label, payload in payloads:
        started = time.perf_counter()
        redact_diagnostic_text(payload)
        elapsed_ms = (time.perf_counter() - started) * 1000.0
        assert elapsed_ms < 100.0, f"ReDoS regression on {label}: {elapsed_ms:.2f}ms"


def test_cookie_dict_quoted_escaped_and_folded_variants_never_leak():
    cases = (
        (
            "dict_cookie",
            "{'Cookie': 'session=synth_dict_ck_01; csrftoken=synth_dict_csrf_02'}",
            ("synth_dict_ck_01", "synth_dict_csrf_02"),
            (),
        ),
        (
            "json_set_cookie",
            '{"Set-Cookie": "sid=synth_json_sc_03; HttpOnly", "status": "ok"}',
            ("synth_json_sc_03",),
            ('"status": "ok"',),
        ),
        (
            "rfc6265_quoted_cookie",
            'Cookie: session="synth_quoted_cookie_99"',
            ("synth_quoted_cookie_99",),
            (),
        ),
        (
            "rfc6265_quoted_set_cookie",
            'Set-Cookie: sid="synth_sc_99"; HttpOnly',
            ("synth_sc_99",),
            (),
        ),
        (
            "rfc6265_full_quoted_cookie",
            'Cookie: "session=synth_full_quoted_99"',
            ("synth_full_quoted_99",),
            (),
        ),
        (
            "json_escaped_cookie",
            '{"h": "Cookie: session=\\"synth_json_ck_14\\"", "ok": "keep"}',
            ("synth_json_ck_14",),
            ('"ok": "keep"',),
        ),
        (
            "folded_cookie_lf",
            "Cookie: a=1\n  b=synth_folded_cookie_06\nNext safe line\n",
            ("synth_folded_cookie_06",),
            ("Next safe line",),
        ),
        (
            "folded_set_cookie_crlf",
            "Set-Cookie: a=1\r\n\tb=synth_folded_sc_07\r\nNext safe line\r\n",
            ("synth_folded_sc_07",),
            ("Next safe line",),
        ),
        (
            "repr_folded_cookie",
            "'Cookie: a=1\\n  b=synth_repr_folded_ck'",
            ("synth_repr_folded_ck",),
            (),
        ),
    )
    for name, sample, forbidden, required in cases:
        for mode, fn in (
            ("text", redact_diagnostic_text),
            ("stream", lambda s: "".join(redacted_output_lines(iter(s.splitlines(keepends=True)), ()))),
        ):
            out = fn(sample)
            for secret in forbidden:
                assert secret not in out, f"{name} ({mode}) leaked {secret!r}: {out!r}"
            for keep in required:
                assert keep in out, f"{name} ({mode}) dropped benign text {keep!r}: {out!r}"


def test_financial_and_technical_prose_is_not_over_redacted_and_redaction_is_idempotent():
    prose_cases = (
        "Basic Understanding of finance",
        "Basic EPS_2026 increased 10%",
        "Basic non-GAAP margin expanded",
        "Basic Python tutorial",
        "Bearer shares are prohibited",
        "The bearer bond matured in 2026",
    )
    for text in prose_cases:
        assert redact_diagnostic_text(text) == text

    idempotent_samples = (
        "Bearer [REDACTED]",
        "Basic [REDACTED]",
        "Authorization: Bearer [REDACTED]",
        "Cookie: [REDACTED]",
        *(vec.sample for vec in REDACTION_VECTORS),
    )
    for sample in idempotent_samples:
        once = redact_diagnostic_text(sample)
        twice = redact_diagnostic_text(once)
        assert "[REDACTED]]" not in once, f"corrupted marker on first pass: {once!r}"
        assert "[REDACTED]]" not in twice, f"corrupted marker on second pass: {twice!r}"
        assert once == twice, f"non-idempotent redaction: {once!r} != {twice!r}"


def test_cli_bootstrap_records_unhandled_and_system_exit_while_preserving_domain_return(
    tmp_path, monkeypatch, capsys
):
    runs = tmp_path / "runs"
    runs.mkdir()
    monkeypatch.setenv("IQS_FEEDBACK_RUNS_ROOT", str(runs))
    monkeypatch.setenv("RESEARCH_FEEDBACK_DIR", str(tmp_path / "outbox"))
    monkeypatch.delenv("RESEARCH_FEEDBACK_OUT", raising=False)

    # 1. Explicit integer domain return preserves exit code without side-effect failure rows.
    assert run_cli_entrypoint(lambda: 2, stage="iqs.test.domain_return") == 2
    log = runs / "dashboard-runtime" / "runtime-failures.jsonl"
    assert not log.exists()

    # 2. Unrecorded SystemExit(3) is captured as cli_exit_nonzero.
    def _raises_exit() -> int:
        raise SystemExit(3)

    assert run_cli_entrypoint(_raises_exit, stage="iqs.test.system_exit") == 3
    assert log.is_file()
    rows = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines() if line.strip()]
    assert any(row.get("step_id") == "iqs.test.system_exit" and row.get("code") == "cli_exit_nonzero" for row in rows)

    # 3. Unhandled exception is captured with 100% redacted summary/tail and redacted stderr.
    secret = "synth_bootstrap_unhandled_991122"

    def _crashes() -> int:
        raise RuntimeError(f"Authorization: Bearer {secret}")

    assert run_cli_entrypoint(_crashes, stage="iqs.test.unhandled_crash") == 1
    captured = capsys.readouterr()
    assert secret not in captured.err
    assert secret not in captured.out
    raw_log = log.read_text(encoding="utf-8")
    assert secret not in raw_log
    rows = [json.loads(line) for line in raw_log.splitlines() if line.strip()]
    crash_rows = [row for row in rows if row.get("step_id") == "iqs.test.unhandled_crash"]
    assert crash_rows and crash_rows[-1].get("code") == "cli_unhandled_exception"
    assert crash_rows[-1].get("summary") and crash_rows[-1].get("traceback_tail")
