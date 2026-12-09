"""D5: log / side-channel / disk double-failure resilience, proven with real subprocesses.

Every case here crosses a real OS process boundary. Nothing in this module patches
the code under test, and no case substitutes an in-process fake for a physical
fault:

* The dual-destination cases use the spec v2.0.0 fixture
  :func:`tools.anti_trick_gate_spec.fixtures.run_dual_readonly_fault`, which places a
  real read-only *regular file* where a log directory is expected, so the primary
  and the fallback destination both fail at the OS level (on Windows a directory
  ``os.chmod`` does not deny writes; the fixture's file blocker does).
* The credential sweep drives real windowless CLI processes whose failure path
  carries an adversarial credential, then reads back every durable byte the
  product wrote under the runs root.
* The rotation case alternates real successful appends with a real read-only
  primary log file, so writes genuinely fail part of the time.
* The output case makes a real business output path unwritable and inspects the
  output directory for atomic-staging residue.
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import textwrap
from pathlib import Path

import e2e_p5_support as support
import pytest

from tools.anti_trick_gate_spec.compliance_redaction import REDACTION_VECTORS
from tools.anti_trick_gate_spec.fixtures import (
    DualReadonlyFaultResult,
    create_readonly_dir_blocker,
    remove_readonly_dir_blocker,
    run_dual_readonly_fault,
)

ROOT = support.ROOT
SCRIPTS = support.SCRIPTS
PYTHON_FLAGS = ("-B", "-X", "utf8")

#: A CLI whose business run succeeds without touching the network or a credential.
SUCCESS_ENTRY = "implementation_plan.py"
#: A CLI whose business run fails on its own terms and still speaks the machine protocol.
FAILURE_ENTRY = "scan_result_check.py"
#: The owner CLI that journals every refusal into the rotating local diagnostic log.
CREDENTIAL_ENTRY = "iqs_feedback_owner.py"
#: A CLI that atomically publishes one explicit business output file.
SNAPSHOT_ENTRY = "workbench_snapshot_cli.py"

#: The log-generation record written by ``RotatingJsonlWriter``.
RUNTIME_LOG_NAME = "runtime-events.jsonl"
#: The failure journal the owner appends redacted diagnostics to.
FAILURE_LOG_NAME = "runtime-failures.jsonl"
#: What the fixture writes into a blocker so a mistaken write is detectable.
BLOCKER_SENTINEL = b"s6-readonly-dir-blocker\n"

#: ``REDACTION_VECTORS`` ships 32 classes; the private-key block is a 33rd physical
#: class the runtime handles through its own PEM projection, so sweep it too.
PEM_VECTOR_ID = "PEM01"
PEM_VECTOR_SAMPLE = (
    "-----BEGIN RSA PRIVATE KEY-----\n"
    "MIIEowIBAAKCAQEA7synth_private_key_material_30313233\n"
    "-----END RSA PRIVATE KEY-----"
)
PEM_VECTOR_FORBIDDEN = ("synth_private_key_material_30313233",)

#: Credential classes the D5 dimension is required to cover at minimum.
REQUIRED_CLASSES = {
    "V01": "Authorization: Bearer",
    "V03": "Authorization: Basic",
    "V04": "Authorization: Token",
    "V15": "Cookie header",
    "V18": "URL userinfo scheme://user:pass@host",
    "V24": "query api_key= / access_token / token",
    "V25": "JSON password= / client_secret",
    "V27": "sk- style key",
    "V29": "ghp_ style token",
    "PEM01": "PEM private key block",
}

#: Real windowless child that funnels the credential through the product's own
#: CLI bootstrap, so the exception text reaches the journal and the stderr stream.
CREDENTIAL_EXCEPTION_DRIVER = textwrap.dedent(
    """
    import sys

    from iqs_scan.foundation.cli_bootstrap import run_cli_entrypoint

    def _explode():
        raise RuntimeError(sys.argv[1])

    raise SystemExit(run_cli_entrypoint(_explode, stage="iqs.d5.credential_probe"))
    """
).strip()

#: Real windowless child that asks the product itself for the 32-vector report.
COMPLIANCE_REPORT_DRIVER = textwrap.dedent(
    """
    import json

    from iqs_scan.foundation.api import redact_diagnostic_text
    from tools.anti_trick_gate_spec.compliance_redaction import assert_redaction_compliance

    report = assert_redaction_compliance(redact_diagnostic_text)
    print(json.dumps({
        "passed": report.passed,
        "passed_vectors": report.passed_vectors,
        "total_vectors": report.total_vectors,
        "passed_benign": report.passed_benign,
        "total_benign": report.total_benign,
    }, sort_keys=True))
    """
).strip()


# ---------------------------------------------------------------------------
# helpers
# ---------------------------------------------------------------------------

def _cli_command(entry: str, *args: object) -> list[str]:
    """Build the official ``scripts/<entry>.py`` argv exactly like the harness does."""
    return [sys.executable, *PYTHON_FLAGS, str(SCRIPTS / entry), *(str(item) for item in args)]


def _log_env(runs_root: Path, outbox: Path, **extra: str) -> dict[str, str]:
    """Return a clean child environment whose log destinations are explicit."""
    return support.clean_env(
        IQS_FEEDBACK_RUNS_ROOT=str(runs_root),
        RESEARCH_FEEDBACK_DIR=str(outbox),
        **extra,
    )


def _protocol_text(raw: str | bytes) -> str:
    """Normalise newline translation so two real processes compare on equal terms.

    ``support.run_cli`` captures raw bytes (``\\r\\n`` on Windows) while the spec
    fixture decodes in text mode (universal newlines). Both are the same wire
    bytes; only the transport representation differs.
    """
    text = raw.decode("utf-8", errors="replace") if isinstance(raw, bytes) else raw
    return text.replace("\r\n", "\n")


def _as_completed(outcome: DualReadonlyFaultResult, label: str) -> subprocess.CompletedProcess[bytes]:
    """Re-shape the fixture's captured text so the shared protocol parser can read it."""
    return subprocess.CompletedProcess(
        args=[label],
        returncode=outcome.returncode,
        stdout=_protocol_text(outcome.stdout).encode("utf-8"),
        stderr=_protocol_text(outcome.stderr).encode("utf-8"),
    )


def _swept_vectors() -> list[tuple[str, str, tuple[str, ...]]]:
    """The 32 spec vectors plus the physical PEM private-key block class."""
    vectors = [(item.vector_id, item.sample, item.forbidden_substrings) for item in REDACTION_VECTORS]
    vectors.append((PEM_VECTOR_ID, PEM_VECTOR_SAMPLE, PEM_VECTOR_FORBIDDEN))
    return vectors


def _tree_snapshot(root: Path) -> dict[str, int]:
    """Map every file below ``root`` to its size, so residue is provable."""
    return {
        path.relative_to(root).as_posix(): path.stat().st_size
        for path in sorted(Path(root).rglob("*"))
        if path.is_file()
    }


def _durable_text(*roots: Path) -> str:
    """Read every durable byte the product left below the given roots."""
    chunks: list[str] = []
    for root in roots:
        base = Path(root)
        if not base.exists():
            continue
        for path in sorted(base.rglob("*")):
            if not path.is_file() or path.suffix == ".lock":
                continue
            chunks.append(f"== {path.relative_to(base).as_posix()}")
            chunks.append(path.read_text(encoding="utf-8", errors="replace"))
    return "\n".join(chunks)


def _log_generations(directory: Path, prefix: str) -> tuple[list[dict], list[str], list[Path]]:
    """Decode every primary/backup generation and report torn or malformed records."""
    rows: list[dict] = []
    problems: list[str] = []
    files: list[Path] = []
    if not directory.is_dir():
        return rows, [f"{directory} is missing"], files
    for path in sorted(directory.iterdir()):
        if not path.is_file() or not path.name.startswith(prefix) or path.suffix == ".lock":
            continue
        files.append(path)
        raw = path.read_text(encoding="utf-8", errors="replace")
        if raw and not raw.endswith("\n"):
            problems.append(f"{path.name}: last record is not newline-terminated")
        for number, line in enumerate(raw.splitlines(), 1):
            if not line.strip():
                continue
            try:
                row = json.loads(line)
            except json.JSONDecodeError:
                problems.append(f"{path.name}:{number}: record is not JSON")
                continue
            if not isinstance(row, dict):
                problems.append(f"{path.name}:{number}: record is not a JSON object")
                continue
            rows.append(row)
    return rows, problems, files


def _assert_clean_stderr(stderr: str, *, label: str) -> None:
    """A degradation warning is allowed; a crash report is not."""
    assert "Traceback (most recent call last)" not in stderr, f"{label}: traceback leaked to stderr: {stderr!r}"
    assert "cli_unhandled_exception" not in stderr, f"{label}: bootstrap crash code leaked: {stderr!r}"
    assert "cli_import_failed" not in stderr, f"{label}: import failure leaked: {stderr!r}"


def _assert_degradation_warning(stderr: str, *, label: str) -> None:
    """The side channel must say out loud that tracking is degraded."""
    assert (
        "tracking incomplete" in stderr or "runtime log write failed" in stderr
    ), f"{label}: expected an explicit degradation warning, got {stderr!r}"
    assert "IQS" in stderr, f"{label}: warning must come from IQS, got {stderr!r}"


def _write_dashboard_config(path: Path, *, state_root: Path, workspace_root: Path) -> Path:
    """Write a synthetic owner configuration whose every writable path is internal."""
    document = {
        "schema_version": "1.0.0",
        "state_root": str(state_root),
        "workspace_root": str(workspace_root),
        "prepare": {},
        "batch": {},
        "execution_bundles": {},
        "import_bundles": {},
    }
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(
        json.dumps(document, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
        newline="\n",
    )
    return path


# ---------------------------------------------------------------------------
# 1. double read-only log destinations must not disturb a successful business run
# ---------------------------------------------------------------------------

@pytest.mark.e2e_offline
def test_dual_readonly_log_destinations_preserve_success_exit_code_and_machine_stdout(tmp_path):
    """Both log destinations unwritable: exit code and machine stdout stay identical."""
    writable = tmp_path / "writable"
    baseline = support.run_cli(
        SUCCESS_ENTRY,
        args=("validate",),
        env=_log_env(writable / "runs", writable / "outbox"),
        timeout=120,
    )
    assert baseline.returncode == 0, f"baseline must succeed: {support.stderr_text(baseline)!r}"
    assert support.stderr_text(baseline) == "", "writable control must not warn"
    baseline_payload = support.machine_stdout(baseline, context="writable control")
    assert baseline_payload["planning_valid"] is True

    # The writable control really did write a rotating runtime log.
    control_log = writable / "runs" / "dashboard-runtime" / RUNTIME_LOG_NAME
    assert control_log.is_file(), "control run must produce a real runtime log"
    control_rows, control_problems, _ = _log_generations(control_log.parent, RUNTIME_LOG_NAME)
    assert control_rows, "control run must journal at least one record"
    assert control_problems == [], f"control log is not clean JSONL: {control_problems}"

    blocked_run_dir = tmp_path / "blocked-run-root"
    before = _tree_snapshot(tmp_path)
    fault = run_dual_readonly_fault(
        _cli_command(SUCCESS_ENTRY, "validate"),
        env=support.clean_env(),
        cwd=ROOT,
        readonly_paths=[blocked_run_dir],
        primary_env_var="IQS_FEEDBACK_RUNS_ROOT",
        fallback_env_var="RESEARCH_FEEDBACK_DIR",
        timeout_s=120,
    )
    after = _tree_snapshot(tmp_path)

    # The business result is unchanged: same exit code, byte-identical protocol line.
    assert fault.returncode == baseline.returncode, (
        f"exit code moved from {baseline.returncode} to {fault.returncode}: {fault.stderr!r}"
    )
    assert _protocol_text(fault.stdout) == _protocol_text(baseline.stdout), "stdout changed when logging degraded"
    fault_payload = support.machine_stdout(_as_completed(fault, "dual readonly"), context="dual readonly")
    assert fault_payload == baseline_payload, "machine payload changed when logging degraded"

    # The side channel reports the degradation accurately and does not crash.
    _assert_degradation_warning(fault.stderr, label="dual readonly success")
    _assert_clean_stderr(fault.stderr, label="dual readonly success")

    # No partial or corrupt log file was created anywhere in the business tree.
    assert after == before, f"fault run left residue: {sorted(set(after) - set(before))}"


# ---------------------------------------------------------------------------
# 2. double read-only log destinations must not mask a business failure
# ---------------------------------------------------------------------------

@pytest.mark.e2e_offline
def test_dual_readonly_log_destinations_preserve_business_failure_exit_and_stdout(tmp_path):
    """A genuine business refusal keeps its exit code and its structured stdout."""
    absent_run = tmp_path / "absent-run"
    writable = tmp_path / "writable"
    baseline = support.run_cli(
        FAILURE_ENTRY,
        args=("--run", absent_run),
        env=_log_env(writable / "runs", writable / "outbox"),
        timeout=120,
    )
    assert baseline.returncode == 2, f"baseline refusal must exit 2: {support.stderr_text(baseline)!r}"
    baseline_payload = support.machine_stdout(baseline, context="writable refusal")
    assert baseline_payload == {"ok": False, "problems": ["run directory not found"]}

    blocked_run_dir = tmp_path / "blocked-run-root"
    fault = run_dual_readonly_fault(
        _cli_command(FAILURE_ENTRY, "--run", absent_run),
        env=support.clean_env(),
        cwd=ROOT,
        readonly_paths=[blocked_run_dir],
        primary_env_var="IQS_FEEDBACK_RUNS_ROOT",
        fallback_env_var="RESEARCH_FEEDBACK_DIR",
        timeout_s=120,
    )

    assert fault.returncode == baseline.returncode == 2, (
        f"logging degraded the business refusal: exit={fault.returncode} stderr={fault.stderr!r}"
    )
    assert _protocol_text(fault.stdout) == _protocol_text(baseline.stdout), (
        "logging failure rewrote the business stdout"
    )
    fault_payload = support.machine_stdout(_as_completed(fault, "dual readonly refusal"), context="refusal")
    assert fault_payload == baseline_payload, "the original structured refusal was replaced"

    _assert_degradation_warning(fault.stderr, label="dual readonly refusal")
    _assert_clean_stderr(fault.stderr, label="dual readonly refusal")


# ---------------------------------------------------------------------------
# 3. every credential class stays redacted on a real failure path
# ---------------------------------------------------------------------------

@pytest.mark.e2e_offline
def test_credential_classes_never_leak_through_real_cli_refusal(tmp_path):
    """32 spec vectors plus a PEM block, each driven as a real CLI argument."""
    swept = _swept_vectors()
    assert len(swept) == 33, f"expected the full 32-vector suite plus PEM, got {len(swept)}"
    known = {vector_id for vector_id, _, _ in swept}
    assert set(REQUIRED_CLASSES) <= known, f"missing required classes: {set(REQUIRED_CLASSES) - known}"

    failures: list[str] = []
    for vector_id, sample, forbidden in swept:
        case = tmp_path / "credentials" / vector_id
        runs = case / "runs"
        outbox = case / "outbox"
        outcome = support.run_cli(
            CREDENTIAL_ENTRY,
            args=("--db", case / "owner.sqlite", "--runs-root", runs, sample),
            env=_log_env(runs, outbox),
            timeout=120,
        )
        stdout = support.stdout_text(outcome)
        stderr = support.stderr_text(outcome)
        durable = _durable_text(runs, outbox)

        if outcome.returncode != 2:
            failures.append(f"{vector_id}: exit {outcome.returncode} instead of a refusal")
        if stdout != "":
            failures.append(f"{vector_id}: stdout must stay empty on a refusal, got {stdout[:120]!r}")
        leaked = [secret for secret in forbidden if secret in stdout or secret in stderr or secret in durable]
        if leaked:
            failures.append(f"{vector_id}: leaked {leaked!r}")
        if "[REDACTED]" not in stderr:
            failures.append(f"{vector_id}: no [REDACTED] marker replaced the credential")
        if not (runs / "dashboard-runtime" / FAILURE_LOG_NAME).is_file():
            failures.append(f"{vector_id}: refusal was not journaled to {FAILURE_LOG_NAME}")

    assert not failures, "credential classes leaked or went unmarked:\n" + "\n".join(failures)


# ---------------------------------------------------------------------------
# 4. the same classes inside exception text, through the durable journal
# ---------------------------------------------------------------------------

@pytest.mark.e2e_offline
def test_credential_exception_text_is_redacted_in_durable_journal(tmp_path):
    """The journal and stderr both carry [REDACTED] where the credential would be."""
    swept = _swept_vectors()
    failures: list[str] = []
    for vector_id, sample, forbidden in swept:
        case = tmp_path / "exceptions" / vector_id
        runs = case / "runs"
        outbox = case / "outbox"
        outcome = support.run_cli(
            (sys.executable, *PYTHON_FLAGS, "-c", CREDENTIAL_EXCEPTION_DRIVER, sample),
            env=_log_env(runs, outbox),
            timeout=120,
        )
        stdout = support.stdout_text(outcome)
        stderr = support.stderr_text(outcome)
        journal_path = runs / "dashboard-runtime" / FAILURE_LOG_NAME
        journal = journal_path.read_text(encoding="utf-8", errors="replace") if journal_path.is_file() else ""
        durable = _durable_text(runs, outbox)

        if outcome.returncode != 1:
            failures.append(f"{vector_id}: unhandled failure must exit 1, got {outcome.returncode}")
        if stdout != "":
            failures.append(f"{vector_id}: stdout must stay empty, got {stdout[:120]!r}")
        leaked = [secret for secret in forbidden if secret in stdout or secret in stderr or secret in durable]
        if leaked:
            failures.append(f"{vector_id}: leaked {leaked!r}")
        if "[REDACTED]" not in stderr:
            failures.append(f"{vector_id}: stderr kept no [REDACTED] marker")
        if "[REDACTED]" not in journal:
            failures.append(f"{vector_id}: durable journal kept no [REDACTED] marker")
        else:
            rows, problems, _ = _log_generations(journal_path.parent, FAILURE_LOG_NAME)
            if problems:
                failures.append(f"{vector_id}: journal is not clean JSONL: {problems}")
            if not any(
                row.get("step_id") == "iqs.d5.credential_probe" and row.get("state") == "failed" for row in rows
            ):
                failures.append(f"{vector_id}: no redacted failure row was journaled")

    assert not failures, "credential exception text leaked or went unmarked:\n" + "\n".join(failures)


# ---------------------------------------------------------------------------
# 5. the full 32-vector compliance report still passes, computed out of process
# ---------------------------------------------------------------------------

@pytest.mark.e2e_offline
def test_full_32_vector_redaction_compliance_report_in_real_subprocess():
    """The product's own redactor scores 32/32 vectors and 4/4 benign controls."""
    env = support.clean_env(
        PYTHONPATH=os.pathsep.join((str(ROOT), str(SCRIPTS))),
    )
    outcome = support.run_cli(
        (sys.executable, *PYTHON_FLAGS, "-c", COMPLIANCE_REPORT_DRIVER), env=env, cwd=ROOT, timeout=120
    )
    stderr = support.stderr_text(outcome)
    assert outcome.returncode == 0, f"compliance report process failed: {stderr!r}"
    assert stderr == "", f"compliance report must stay silent on stderr: {stderr!r}"
    report = support.machine_stdout(outcome, context="redaction compliance report")
    assert report["passed"] is True, f"compliance failed: {report!r}"
    assert report["total_vectors"] == 32
    assert report["passed_vectors"] == 32, f"only {report['passed_vectors']}/32 vectors passed"
    assert report["passed_benign"] == 4, f"benign controls were over-redacted: {report!r}"


# ---------------------------------------------------------------------------
# 6. rotation keeps every generation valid while writes fail part of the time
# ---------------------------------------------------------------------------

@pytest.mark.e2e_offline
def test_runtime_log_rotation_during_write_failures_keeps_every_generation_valid(tmp_path):
    """Small generations, real read-only primary in the middle, still clean JSONL."""
    state = tmp_path / "state"
    runs = state / "runs"
    outbox = state / "outbox"
    runtime = runs / "dashboard-runtime"
    primary = runtime / RUNTIME_LOG_NAME
    # One record envelope is ~380-470 bytes, so a 600-byte generation forces a
    # rotation between two records. The blocker is only 24 bytes, which keeps
    # ``current_size + record <= max_bytes`` while the fault is installed: the
    # writer therefore opens the read-only primary and fails instead of rotating
    # the blocked file out of the way first.
    env = _log_env(
        runs,
        outbox,
        IQS_RUNTIME_LOG_MAX_BYTES="600",
        IQS_RUNTIME_LOG_BACKUP_COUNT="3",
    )
    absent_run = tmp_path / "absent-run"

    def run_case() -> subprocess.CompletedProcess[bytes]:
        return support.run_cli(FAILURE_ENTRY, args=("--run", absent_run), env=env, timeout=120)

    for attempt in range(2):
        healthy = run_case()
        assert healthy.returncode == 2, f"healthy run {attempt} changed the business exit code"
        assert support.stderr_text(healthy) == "", f"healthy run {attempt} warned: {support.stderr_text(healthy)!r}"

    assert (runtime / (RUNTIME_LOG_NAME + ".1")).is_file(), "healthy writes must rotate the log"
    assert (runtime / (RUNTIME_LOG_NAME + ".2")).is_file(), "healthy writes must keep several generations"

    saved = primary.read_bytes()
    assert saved and saved.endswith(b"\n"), "the primary generation must end on a whole record"

    blocker = create_readonly_dir_blocker(primary)
    try:
        blocked = run_case()
        # A logging refusal never becomes the business answer.
        assert blocked.returncode == 2, (
            f"degraded logging changed the business exit code: {support.stderr_text(blocked)!r}"
        )
        _assert_degradation_warning(support.stderr_text(blocked), label="blocked rotation phase")
        _assert_clean_stderr(support.stderr_text(blocked), label="blocked rotation phase")
        # The write really was refused by the OS rather than redirected elsewhere.
        assert primary.read_bytes() == BLOCKER_SENTINEL, "the blocked generation was silently overwritten"
    finally:
        remove_readonly_dir_blocker(blocker)
        primary.write_bytes(saved)

    for attempt in range(2):
        recovered = run_case()
        assert recovered.returncode == 2, f"recovered run {attempt} changed the business exit code"
        assert support.stderr_text(recovered) == "", (
            f"recovered run {attempt} still warns: {support.stderr_text(recovered)!r}"
        )

    rows, problems, files = _log_generations(runtime, RUNTIME_LOG_NAME)
    assert problems == [], f"a torn or malformed record survived rotation: {problems}"
    assert len(files) >= 3, f"rotation must leave several generations, got {[path.name for path in files]}"
    assert rows, "no record survived the rotation cycle"
    states = {row.get("state") for row in rows}
    assert {"started", "failed"} <= states, f"journal lost lifecycle states: {states}"
    for path in files:
        assert BLOCKER_SENTINEL.strip() not in path.read_bytes(), (
            f"{path.name}: the fault artifact was rotated into a log generation"
        )
    assert primary.read_bytes().endswith(b"\n"), "the restored primary generation was torn"


# ---------------------------------------------------------------------------
# 7. an unwritable business output path fails cleanly and leaves no staging residue
# ---------------------------------------------------------------------------

@pytest.mark.e2e_offline
def test_readonly_output_destination_reports_typed_failure_without_temp_residue(tmp_path):
    """Atomic staging publishes all or nothing, and the refusal is typed."""
    state = tmp_path / "state"
    config = _write_dashboard_config(
        tmp_path / "config" / "dashboard.json",
        state_root=state / "runtime",
        workspace_root=state / "workspace",
    )
    env = _log_env(state / "runs", state / "outbox")
    outdir = tmp_path / "outdir"
    outdir.mkdir()

    def snapshot_to(output: Path) -> subprocess.CompletedProcess[bytes]:
        return support.run_cli(
            SNAPSHOT_ENTRY,
            args=(
                "--data-root", ROOT,
                "--dashboard-config", config,
                "--output", output,
            ),
            env=env,
            timeout=180,
        )

    published = outdir / "snapshot.json"
    control = snapshot_to(published)
    assert control.returncode == 0, f"writable control must publish: {support.stderr_text(control)!r}"
    control_payload = support.machine_stdout(control, context="snapshot control")
    assert control_payload["status"] == "written"
    assert published.is_file()
    json.loads(published.read_text(encoding="utf-8"))
    assert [path.name for path in outdir.iterdir()] == ["snapshot.json"], "control left staging residue"

    # (a) the destination file itself is a real read-only regular file.
    blocked_destination = create_readonly_dir_blocker(outdir / "blocked-snapshot.json")
    try:
        refused = snapshot_to(blocked_destination)
        stderr = support.stderr_text(refused)
        if support.WINDOWS:
            assert refused.returncode == 2, f"unwritable output must be refused: {stderr!r}"
            assert stderr.strip().startswith("Snapshot export failed:"), (
                f"refusal is not typed: {stderr!r}")
            _assert_clean_stderr(stderr, label="read-only destination")
            assert support.stdout_text(refused) == "", (
                "a refused export must not claim success on stdout")
            assert blocked_destination.read_bytes() == BLOCKER_SENTINEL, (
                "the unwritable target was modified")
            expected = ["blocked-snapshot.json", "snapshot.json"]
        else:
            # POSIX rename(2) only needs write permission on the directory, so an
            # atomic publish legitimately replaces a read-only file. The export
            # must then be a complete, parseable document -- never a partial one.
            assert refused.returncode == 0, f"POSIX atomic publish must succeed: {stderr!r}"
            published_payload = support.machine_stdout(refused, context="read-only destination")
            assert published_payload["status"] == "written"
            assert blocked_destination.read_bytes() != BLOCKER_SENTINEL, (
                "POSIX rename should have replaced the read-only file")
            json.loads(blocked_destination.read_text(encoding="utf-8"))
            expected = ["blocked-snapshot.json", "snapshot.json"]
        residue = sorted(path.name for path in outdir.iterdir() if path.name.endswith(".tmp"))
        assert residue == [], f"atomic staging left temp files behind: {residue}"
        assert sorted(path.name for path in outdir.iterdir()) == expected, (
            "the publish created an unexpected file")
    finally:
        remove_readonly_dir_blocker(blocked_destination)

    if not support.WINDOWS:
        # The POSIX-equivalent genuine refusal: the containing directory denies
        # writes, so the atomic staging file itself cannot be created.
        posix_blocked_dir = outdir / "posix-denied-dir"
        posix_blocked_dir.mkdir()
        os.chmod(posix_blocked_dir, 0o500)
        try:
            denied = snapshot_to(posix_blocked_dir / "snapshot.json")
            denied_stderr = support.stderr_text(denied)
            assert denied.returncode == 2, (
                f"an unwritable output directory must be refused: {denied_stderr!r}")
            assert denied_stderr.strip().startswith("Snapshot export failed:"), (
                f"refusal is not typed: {denied_stderr!r}")
            _assert_clean_stderr(denied_stderr, label="posix denied directory")
            assert support.stdout_text(denied) == ""
            assert list(posix_blocked_dir.iterdir()) == [], (
                "a refused export wrote into the denied directory")
        finally:
            os.chmod(posix_blocked_dir, 0o700)

    # (b) the output *directory* itself is a real read-only regular file.
    blocked_directory = create_readonly_dir_blocker(tmp_path / "blocked-output-dir")
    try:
        refused_dir = snapshot_to(blocked_directory / "nested" / "snapshot.json")
        stderr = support.stderr_text(refused_dir)
        assert refused_dir.returncode == 2, f"unwritable output directory must be refused: {stderr!r}"
        assert stderr.strip().startswith("Snapshot export failed:"), f"refusal is not typed: {stderr!r}"
        _assert_clean_stderr(stderr, label="read-only output directory")
        assert blocked_directory.read_bytes() == BLOCKER_SENTINEL, "the unwritable directory was modified"
        assert not (blocked_directory / "nested").exists(), "a file was used as a directory"
    finally:
        remove_readonly_dir_blocker(blocked_directory)
