"""D2: startup and bad-configuration fail-fast through real workbench subprocesses.

Every case here starts the real windowless ``scripts/open_dashboard.py`` CLI (never
an in-process call) and proves what the process actually did with its bytes and its
side effects:

* a refusal exits before the loopback listener exists, so the port the
  configuration would have used can still be bound exclusively afterwards,
* ``stdout`` carries no machine payload,
* nothing is written under ``Path.home()``,
* the refusal reaches the rotating diagnostic journal under
  ``IQS_FEEDBACK_RUNS_ROOT/dashboard-runtime``.

The observable refusal codes used below are the documented product codes:
``invalid_arguments`` (``cli.arguments``), ``dashboard_config_invalid``
(``dashboard.config``), ``invalid_setup_upload_timeout`` (``dashboard.config``)
and ``ui_static_app_missing`` (``dashboard.startup``).
"""
from __future__ import annotations

import json
import socket
import subprocess
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, NamedTuple

import e2e_p5_support as support
import pytest

#: The documented default workbench port a port-less run would try to bind.
DEFAULT_WORKBENCH_PORT = 8766

#: The fourteen ``IQS_*`` variables ``IQSSettings.from_env`` resolves dynamically.
DYNAMIC_ENV_VARS = (
    "IQS_WORKBENCH_PORT",
    "IQS_STOCKWIKI_ROOT",
    "IQS_STOCKQA_ROOT",
    "IQS_UI_ROOT",
    "IQS_VIEWER_ROOT",
    "IQS_MODULE_PACKAGE_ID",
    "IQS_EXECUTION_CALL_TIMEOUT_SECONDS",
    "IQS_RECORD_LOCK_TIMEOUT_SECONDS",
    "IQS_DASHBOARD_MAX_BODY_BYTES",
    "IQS_DASHBOARD_SETUP_UPLOAD_TIMEOUT_SECONDS",
    "IQS_DASHBOARD_SETUP_MAX_BYTES",
    "IQS_RUNTIME_LOG_MAX_BYTES",
    "IQS_RUNTIME_LOG_BACKUP_COUNT",
    "IQS_RUNTIME_LOG_LOCK_TIMEOUT_SECONDS",
)

#: Tokens that a real environment can carry but a strict int parser must reject.
PORT_TOKENS = {
    "true": "true",
    "nan": "nan",
    "inf": "inf",
    "negative-inf": "-inf",
    "underscore-1000": "1_000",
    "underscore-8766": "8_766",
    "arabic-indic-digits": "\u0662\u0668\u0667\u0666",
    "fullwidth-digits": "\uff18\uff17\uff16\uff16",
    "python-power-literal": "10**400",
    "huge-int-literal": "1" + "0" * 400,
}

#: The same strict-int token classes against the optional int configuration budget.
#: A 400-digit literal is deliberately absent: the optional budget has only a lower
#: bound, so that literal is a *valid* ASCII integer and is accepted (measured).
SETUP_BYTES_TOKENS = {
    "true": "true",
    "underscore-1000": "1_000",
    "underscore-8766": "8_766",
    "arabic-indic-digits": "\u0662\u0668\u0667\u0666",
    "fullwidth-digits": "\uff18\uff17\uff16\uff16",
    "python-power-literal": "10**400",
}

#: Non-finite and non-ASCII numeric tokens for the optional float transport budget.
UPLOAD_TIMEOUT_TOKENS = {
    "nan": "nan",
    "inf": "inf",
    "negative-inf": "-inf",
    "underscore-decimal": "1_0.5",
    "zero-not-positive": "0",
    "underscore-8766": "8_766",
}

#: Invalid values for settings the startup path reads lazily, at their point of use.
RUNTIME_LOG_REFUSALS = {
    "lock-timeout-below-minimum": {"IQS_RUNTIME_LOG_LOCK_TIMEOUT_SECONDS": "1.5"},
    "lock-timeout-nan": {"IQS_RUNTIME_LOG_LOCK_TIMEOUT_SECONDS": "nan"},
    "backup-count-underscore": {"IQS_RUNTIME_LOG_BACKUP_COUNT": "8_766"},
    "max-bytes-power-literal": {"IQS_RUNTIME_LOG_MAX_BYTES": "10**400"},
}

CONFIG_PROBLEM = "Dashboard configuration is invalid"

_INLINE_CREDENTIAL = "sk-live-NESTEDzzz123456"


class _Case(NamedTuple):
    """One real sandbox: data root, static UI tree, feedback root and state root."""

    base: Path
    data_root: Path
    ui_root: Path
    runs_root: Path
    state_root: Path

    @property
    def journal(self) -> Path:
        return _journal_path(self.runs_root)


def _journal_path(runs_root: Path) -> Path:
    return runs_root / "dashboard-runtime" / "runtime-failures.jsonl"


def _write_config_document(data_root: Path, state_root: Path) -> Path:
    """Write the smallest configuration document the workbench accepts."""
    return support.write_json(data_root / "config" / "dashboard.local.json", {
        "schema_version": "1.0.0",
        "state_root": str(state_root),
        "workspace_root": str(state_root / "workspace"),
        "prepare": {},
        "batch": {},
        "execution_bundles": {},
        "import_bundles": {},
    })


def _sandbox(tmp_path: Path, *, name: str = "case", config: bytes | None = None) -> _Case:
    """Create one real sandbox; ``config`` replaces the valid document with raw bytes."""
    base = tmp_path / name
    data_root = base / "data"
    state_root = base / "state"
    ui_root = support.write_ui_root(base / "ui")
    (data_root / "config").mkdir(parents=True, exist_ok=True)
    if config is None:
        _write_config_document(data_root, state_root)
    else:
        (data_root / "config" / "dashboard.local.json").write_bytes(config)
    return _Case(
        base=base,
        data_root=data_root,
        ui_root=ui_root,
        runs_root=base / "feedback",
        state_root=state_root,
    )


def _run_cli(case: _Case, *, args: Sequence[object] | None = None,
             env: Mapping[str, str] | None = None) -> subprocess.CompletedProcess[bytes]:
    """Run the real CLI once, proving a refusal never writes into ``Path.home()``.

    Every refused startup in this file goes through here, so the zero-home-write
    guarantee is asserted around all of them rather than in one separate test.
    """
    environment = support.clean_env(IQS_FEEDBACK_RUNS_ROOT=str(case.runs_root))
    environment.update(env or {})
    arguments = list(args) if args is not None else [
        "--data-root", case.data_root, "--ui-root", case.ui_root,
    ]
    before = support.home_entry_snapshot()
    result = support.run_cli("open_dashboard.py", args=arguments, env=environment, timeout=120.0)
    after = support.home_entry_snapshot()
    assert support.changed_home_entries(before, after) == [], (
        "a refused startup wrote into Path.home(): "
        f"{support.changed_home_entries(before, after)}"
    )
    return result


def _assert_refused(result: subprocess.CompletedProcess[bytes], *, names: Sequence[str] = ()) -> tuple[str, str]:
    """Assert one refusal shape: exit 2, no machine payload on stdout, named diagnostic."""
    out, err = support.stdout_text(result), support.stderr_text(result)
    assert result.returncode == 2, f"expected exit 2, got {result.returncode}: {err[-600:]!r}"
    assert out == "", f"a refused startup must not emit a machine payload, got {out[:200]!r}"
    for name in names:
        assert name in err, f"stderr must name {name}: {err[-600:]!r}"
    return out, err


def _assert_port_unbound(port: int) -> None:
    """Prove nothing listens on ``port``: an exclusive bind is the observable proof.

    ``ThreadingHTTPServer`` sets ``allow_reuse_address``, so the probe mirrors
    that flag. Without it, POSIX refuses the bind while earlier accepted
    connections on the same port are still draining through TIME_WAIT, which is
    a property of the previous test rather than of the refused startup.
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        probe.bind(("127.0.0.1", port))


def _assert_no_snapshot(case: _Case) -> None:
    assert [path for path in case.base.rglob("snapshot.json")] == [], "refusal wrote a snapshot"


def _journal_rows(path: Path) -> list[dict[str, Any]]:
    """Decode the durable journal; any torn or non-object line fails the test."""
    if not path.is_file():
        return []
    return support.json_lines(path.read_text(encoding="utf-8"))


def _durable_text(root: Path) -> str:
    """Concatenate every durable file under one diagnostic root."""
    return "\n".join(
        path.read_text(encoding="utf-8", errors="replace") for path in support.iter_files(root)
    )


def _assert_journalled(case: _Case, *, step_id: str, code: str) -> list[dict[str, Any]]:
    """Assert the refused startup reached the rotating journal with the documented code."""
    rows = _journal_rows(case.journal)
    assert rows, f"no diagnostic record at {case.journal}"
    assert any(row.get("step_id") == step_id and row.get("code") == code for row in rows), rows[-1]
    return rows


def _start_listener_without_ui_root_argument(case: _Case) -> tuple[subprocess.Popen[bytes], dict[str, Any]]:
    """Start the real CLI with only ``IQS_UI_ROOT`` (no ``--ui-root``) and read its readiness line."""
    command = [
        sys.executable, "-B", "-X", "utf8",
        str(support.SCRIPTS / "open_dashboard.py"),
        "--data-root", str(case.data_root),
        "--port", str(support.free_loopback_port()),
    ]
    environment = support.clean_env(
        IQS_UI_ROOT=str(case.ui_root),
        IQS_FEEDBACK_RUNS_ROOT=str(case.runs_root),
    )
    process = subprocess.Popen(
        command,
        cwd=str(support.ROOT),
        env=environment,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        creationflags=support.CREATE_NO_WINDOW,
    )
    assert process.stdout is not None
    line = process.stdout.readline().decode("utf-8", errors="replace")
    assert line.strip(), "the workbench never announced readiness"
    ready = json.loads(line)
    assert ready.get("status") == "ready", ready
    return process, ready


def _stop_listener(process: subprocess.Popen[bytes]) -> None:
    """Kill the real listener and its descendants, proving nothing survives."""
    survivors = support.kill_process_tree(process.pid)
    process.wait(timeout=30)
    for stream in (process.stdout, process.stderr):
        if stream is not None:
            stream.close()
    assert survivors == set(), f"listener descendants survived: {survivors}"


# ---------------------------------------------------------------------------
# 1. Invalid IQS_* environment values are refused at startup
# ---------------------------------------------------------------------------

@pytest.mark.e2e_offline
@pytest.mark.parametrize("token", list(PORT_TOKENS.values()), ids=list(PORT_TOKENS))
def test_invalid_iqs_workbench_port_is_refused_before_any_listener(tmp_path, token):
    """A rejected ``IQS_WORKBENCH_PORT`` token is an argparse refusal, never a listener."""
    case = _sandbox(tmp_path)
    result = _run_cli(case, env={"IQS_WORKBENCH_PORT": token})
    _out, err = _assert_refused(result, names=("IQS_WORKBENCH_PORT", "error:"))
    _assert_port_unbound(DEFAULT_WORKBENCH_PORT)
    _assert_no_snapshot(case)
    assert "must be" in err, err[-300:]
    _assert_journalled(case, step_id="cli.arguments", code="invalid_arguments")


@pytest.mark.e2e_offline
@pytest.mark.parametrize("token", list(SETUP_BYTES_TOKENS.values()), ids=list(SETUP_BYTES_TOKENS))
def test_invalid_iqs_dashboard_setup_max_bytes_is_refused_at_config_stage(tmp_path, token):
    """A rejected optional int is refused while loading configuration, before any bind."""
    case = _sandbox(tmp_path)
    port = support.free_loopback_port()
    result = _run_cli(case, args=["--data-root", case.data_root, "--ui-root", case.ui_root,
                                 "--port", port], env={"IQS_DASHBOARD_SETUP_MAX_BYTES": token})
    _out, err = _assert_refused(result, names=("IQS_DASHBOARD_SETUP_MAX_BYTES", CONFIG_PROBLEM))
    marker = err.find(CONFIG_PROBLEM)
    assert marker >= 0 and "IQS_DASHBOARD_SETUP_MAX_BYTES" in err[marker:], err[-300:]
    _assert_port_unbound(port)
    _assert_no_snapshot(case)
    _assert_journalled(case, step_id="dashboard.config", code="dashboard_config_invalid")


@pytest.mark.e2e_offline
@pytest.mark.parametrize("token", list(UPLOAD_TIMEOUT_TOKENS.values()), ids=list(UPLOAD_TIMEOUT_TOKENS))
def test_invalid_iqs_setup_upload_timeout_is_refused_before_any_listener(tmp_path, token):
    """A rejected optional float is refused while the transport is built, before any bind."""
    case = _sandbox(tmp_path)
    port = support.free_loopback_port()
    result = _run_cli(
        case,
        args=["--data-root", case.data_root, "--ui-root", case.ui_root,
              "--port", port, "--no-refresh"],
        env={"IQS_DASHBOARD_SETUP_UPLOAD_TIMEOUT_SECONDS": token},
    )
    _assert_refused(result, names=("IQS_DASHBOARD_SETUP_UPLOAD_TIMEOUT_SECONDS",))
    _assert_port_unbound(port)
    _assert_no_snapshot(case)
    rows = _journal_rows(case.state_root / "runtime-failures.jsonl")
    assert any(row.get("step_id") == "dashboard.config"
               and row.get("code") == "invalid_setup_upload_timeout" for row in rows), rows[-1:]


@pytest.mark.e2e_offline
@pytest.mark.parametrize("case_id", list(RUNTIME_LOG_REFUSALS), ids=list(RUNTIME_LOG_REFUSALS))
def test_invalid_iqs_runtime_log_env_refuses_the_diagnostic_journal(tmp_path, case_id):
    """Lazily read log settings are refused at their point of use, not while listening.

    This is the measured product boundary: ``IQS_RUNTIME_LOG_*`` is read when the
    rotating journal is constructed, so an invalid value cannot reach the journal
    either. The observable refusal is the journal being skipped (fail-safe) with an
    explicit ``IQS failure tracking incomplete`` diagnostic, while the startup
    refusal that follows still exits 2 without a listener or a machine payload.
    """
    case = _sandbox(tmp_path, name="logs", config=b'{"schema_version": "1.0.0", \n')
    port = support.free_loopback_port()
    result = _run_cli(
        case,
        args=["--data-root", case.data_root, "--ui-root", case.ui_root, "--port", port],
        env=RUNTIME_LOG_REFUSALS[case_id],
    )
    _out, err = _assert_refused(result, names=(CONFIG_PROBLEM,))
    assert "IQS failure tracking incomplete" in err, err[-600:]
    assert not _journal_path(case.runs_root).is_file(), "journal was written with an invalid log setting"
    _assert_port_unbound(port)
    _assert_no_snapshot(case)


@pytest.mark.e2e_offline
def test_record_lock_timeout_env_is_not_consulted_on_the_startup_path(tmp_path):
    """``IQS_RECORD_LOCK_TIMEOUT_SECONDS`` is read per preparation job, not at startup.

    This records the real behaviour instead of inventing a refusal: a NaN value is
    accepted by the startup path (the process announces readiness and serves a real
    loopback request) and is only refused later when a job store is constructed.
    D2's fail-fast guarantee therefore does not cover this variable today.
    """
    case = _sandbox(tmp_path, name="record-lock")
    with support.WorkbenchServer(
        data_root=case.data_root,
        ui_root=case.ui_root,
        env=support.clean_env(
            IQS_RECORD_LOCK_TIMEOUT_SECONDS="nan",
            IQS_FEEDBACK_RUNS_ROOT=str(case.runs_root),
        ),
        stderr_path=tmp_path / "record-lock-stderr.log",
    ) as server:
        assert server.ready is not None and server.ready.get("status") == "ready"
        status, _headers, body = support.http_get(server.url)
        assert status == 200 and body, "the process must have served a real loopback request"
        assert server.bound_port > 0
        stderr = server.stderr_text()
    assert "incomplete" not in stderr, stderr[-600:]
    assert "IQS_RECORD_LOCK_TIMEOUT_SECONDS" not in stderr, stderr[-600:]
    assert not _journal_path(case.runs_root).is_file()


# ---------------------------------------------------------------------------
# 2. A corrupt configuration file fails fast
# ---------------------------------------------------------------------------

_CORRUPT_CONFIG_CASES = (
    "invalid-json-bytes",
    "unknown-key",
    "inline-credential",
    "duplicate-keys",
)


def _corrupt_config_bytes(case_id: str, state_root: Path) -> bytes:
    if case_id == "invalid-json-bytes":
        return b'{"schema_version": "1.0.0", "state_root": \n'
    if case_id == "unknown-key":
        return (json.dumps({
            "schema_version": "1.0.0",
            "state_root": str(state_root),
            "undeclared_setting": {"nested": True},
        }, indent=2) + "\n").encode("utf-8")
    if case_id == "inline-credential":
        return (json.dumps({
            "schema_version": "1.0.0",
            "state_root": str(state_root),
            "prepare": {"api_key": _INLINE_CREDENTIAL},
        }, indent=2) + "\n").encode("utf-8")
    if case_id == "duplicate-keys":
        text = ('{"schema_version": "1.0.0", "schema_version": "1.0.0", "state_root": '
                + json.dumps(str(state_root)) + "}\n")
        return text.encode("utf-8")
    raise AssertionError(f"unknown corrupt configuration case {case_id!r}")


@pytest.mark.e2e_offline
@pytest.mark.parametrize("case_id", _CORRUPT_CONFIG_CASES)
def test_corrupt_configuration_file_is_refused_at_startup(tmp_path, case_id):
    """Bad JSON, unknown keys, inline credentials and duplicate keys all exit 2 before binding."""
    case = _sandbox(tmp_path, name="config", config=b"{}")
    config_path = case.data_root / "config" / "dashboard.local.json"
    config_path.write_bytes(_corrupt_config_bytes(case_id, case.state_root))
    port = support.free_loopback_port()
    result = _run_cli(case, args=["--data-root", case.data_root, "--ui-root", case.ui_root,
                                 "--port", port])
    out, err = _assert_refused(result, names=(CONFIG_PROBLEM,))
    _assert_port_unbound(port)
    _assert_no_snapshot(case)
    _assert_journalled(case, step_id="dashboard.config", code="dashboard_config_invalid")
    if case_id == "duplicate-keys":
        assert "duplicate_json_key" in err, err[-300:]
    if case_id == "inline-credential":
        assert _INLINE_CREDENTIAL not in out and _INLINE_CREDENTIAL not in err
        assert _INLINE_CREDENTIAL not in _durable_text(case.runs_root)


# ---------------------------------------------------------------------------
# 3. An empty / missing explicit --ui-root fails fast, and IQS_UI_ROOT works
# ---------------------------------------------------------------------------

_UI_ROOT_CASES = (
    "missing-ui-root-argument",
    "empty-ui-root-argument",
    "ui-root-without-static-app",
)


@pytest.mark.e2e_offline
@pytest.mark.parametrize("case_id", _UI_ROOT_CASES)
def test_missing_or_empty_ui_root_is_refused_at_startup(tmp_path, case_id):
    """Every unusable explicit UI root exits 2 naming ``--ui-root`` and ``IQS_UI_ROOT``."""
    case = _sandbox(tmp_path, name="ui")
    if case_id == "missing-ui-root-argument":
        arguments: list[object] = ["--data-root", case.data_root]
    elif case_id == "empty-ui-root-argument":
        arguments = ["--data-root", case.data_root, "--ui-root", ""]
    else:
        empty = case.base / "ui-without-static-app"
        empty.mkdir()
        arguments = ["--data-root", case.data_root, "--ui-root", empty]
    result = _run_cli(case, args=arguments)
    _out, err = _assert_refused(result, names=("--ui-root", "IQS_UI_ROOT"))
    assert "src/app/index.html" in err, err[-300:]
    _assert_port_unbound(DEFAULT_WORKBENCH_PORT)
    _assert_no_snapshot(case)
    _assert_journalled(case, step_id="dashboard.startup", code="ui_static_app_missing")


@pytest.mark.e2e_offline
def test_iqs_ui_root_env_variable_serves_the_static_tree(tmp_path):
    """With no ``--ui-root`` argument the real CLI serves ``src/app`` from ``IQS_UI_ROOT``."""
    case = _sandbox(tmp_path, name="ui-env")
    process: subprocess.Popen[bytes] | None = None
    try:
        process, ready = _start_listener_without_ui_root_argument(case)
        assert ready["url"].startswith("http://127.0.0.1:"), ready
        assert isinstance(ready["port"], int) and ready["port"] > 0, ready
        status, _headers, body = support.http_get(ready["url"])
        assert status == 200, status
        assert b"iqs-p5" in body, body[:200]
    finally:
        if process is not None:
            _stop_listener(process)


# ---------------------------------------------------------------------------
# 4. Fail-fast is journalled in the rotating diagnostic log
# ---------------------------------------------------------------------------

@pytest.mark.e2e_offline
def test_refused_startup_is_journalled_in_a_rotating_log(tmp_path):
    """Repeated refusals land in the rotating journal, keeping one valid newest primary."""
    case = _sandbox(tmp_path, name="rotation", config=b'{"schema_version": "1.0.0", \n')
    environment = {"IQS_RUNTIME_LOG_MAX_BYTES": "512", "IQS_RUNTIME_LOG_BACKUP_COUNT": "2"}
    refusals = 4
    for _ in range(refusals):
        port = support.free_loopback_port()
        result = _run_cli(case, args=["--data-root", case.data_root, "--ui-root", case.ui_root,
                                     "--port", port], env=environment)
        _assert_refused(result, names=(CONFIG_PROBLEM,))
        _assert_port_unbound(port)

    assert case.journal.is_file(), f"no journal at {case.journal}"
    rows = _journal_rows(case.journal)
    assert rows, "the newest primary is not valid JSONL"
    assert any(row.get("step_id") == "dashboard.config"
               and row.get("code") == "dashboard_config_invalid" for row in rows), rows[-1]

    backup = case.journal.with_name(case.journal.name + ".1")
    assert backup.is_file(), "rotation never produced a .1 generation"
    backup_rows = _journal_rows(backup)
    assert backup_rows, "the rotated generation is not valid JSONL"
    assert all(row.get("step_id") == "dashboard.config" for row in backup_rows), backup_rows
    assert not case.journal.with_name(case.journal.name + ".3").exists()

    observations = sorted((case.runs_root / "dashboard-runtime" / "observations").glob("feedback-*.jsonl"))
    codes = {
        row["refusal_code"]
        for path in observations
        for row in support.json_lines(path.read_text(encoding="utf-8"))
        if isinstance(row.get("refusal_code"), str)
    }
    assert "dashboard_config_invalid" in codes, codes


# ---------------------------------------------------------------------------
# 6. Redaction of credentials carried by a refused startup
# ---------------------------------------------------------------------------

_REDACTION_CASES = (
    "api-key-assignment-path",
    "authorization-bearer-path",
    "private-key-argument",
)


def _redaction_refusal(case: _Case, case_id: str) -> tuple[str, subprocess.CompletedProcess[bytes]]:
    """Run one refusal whose own text embeds a credential, returning the secret marker."""
    if case_id == "api-key-assignment-path":
        secret = "sk-live-QQ7zzz999SECRET"
        target = case.base / f"api_key={secret}"
        target.mkdir()
        port = support.free_loopback_port()
        return secret, _run_cli(
            case,
            args=["--data-root", case.data_root, "--ui-root", case.ui_root,
                  "--port", port, "--dashboard-config", target],
        )
    if case_id == "authorization-bearer-path":
        secret = "sk-live-BEARERzzz42"
        target = case.base / f"Authorization Bearer {secret}"
        target.mkdir()
        port = support.free_loopback_port()
        return secret, _run_cli(
            case,
            args=["--data-root", case.data_root, "--ui-root", case.ui_root,
                  "--port", port, "--dashboard-config", target],
        )
    if case_id == "private-key-argument":
        secret = "MIIEvQIBADANBgkqhkiG9w0BAQEFAASC"
        key_block = f"-----BEGIN PRIVATE KEY-----\n{secret}\n-----END PRIVATE KEY-----"
        return secret, _run_cli(
            case,
            args=["--data-root", case.data_root, "--ui-root", case.ui_root, "--port", key_block],
        )
    raise AssertionError(f"unknown redaction case {case_id!r}")


@pytest.mark.e2e_offline
@pytest.mark.parametrize("case_id", _REDACTION_CASES)
def test_refused_startup_redacts_credentials_everywhere(tmp_path, case_id):
    """A credential in the refused startup's own text reaches no destination verbatim."""
    case = _sandbox(tmp_path, name="redaction")
    secret, result = _redaction_refusal(case, case_id)
    out, err = _assert_refused(result)
    assert secret not in out, "the secret leaked to stdout"
    assert secret not in err, f"the secret leaked to stderr: {err[-400:]!r}"
    assert "[REDACTED]" in err, f"stderr carries no redaction marker: {err[-400:]!r}"
    assert secret not in _durable_text(case.runs_root), "the secret leaked to the durable journal"
    assert secret not in _durable_text(case.state_root), "the secret leaked to the state root"


_NON_STRING_ENV_PROGRAM = """
import json, sys
from iqs_scan.foundation.api import IQSSettings

non_string = json.loads(sys.argv[1])
accepted, refused = [], {}
for key, value in non_string.items():
    try:
        IQSSettings.from_env({key: value})
        accepted.append(key)
    except ValueError as error:
        refused[key] = str(error)
control = IQSSettings.from_env({"IQS_WORKBENCH_PORT": "8891"}).workbench_port
print(json.dumps({"accepted": accepted, "refused": refused, "control_port": control}))
"""

#: Non-``str`` values that no real OS environment can carry, so they are handed
#: to the documented ``IQSSettings.from_env(mapping)`` API inside a real process.
_NON_STRING_ENV_VALUES = {
    "IQS_WORKBENCH_PORT": 8766,
    "IQS_STOCKWIKI_ROOT": 123,
    "IQS_STOCKQA_ROOT": 1.5,
    "IQS_UI_ROOT": ["root"],
    "IQS_VIEWER_ROOT": {"root": "x"},
    "IQS_MODULE_PACKAGE_ID": True,
    "IQS_EXECUTION_CALL_TIMEOUT_SECONDS": 12.5,
    "IQS_RECORD_LOCK_TIMEOUT_SECONDS": 2.5,
    "IQS_DASHBOARD_MAX_BODY_BYTES": 4096,
    "IQS_DASHBOARD_SETUP_UPLOAD_TIMEOUT_SECONDS": 3.5,
    "IQS_DASHBOARD_SETUP_MAX_BYTES": 2048,
    "IQS_RUNTIME_LOG_MAX_BYTES": 1024,
    "IQS_RUNTIME_LOG_BACKUP_COUNT": 3,
    "IQS_RUNTIME_LOG_LOCK_TIMEOUT_SECONDS": 6.5,
}


@pytest.mark.e2e_offline
def test_non_string_env_values_cannot_cross_the_settings_boundary(tmp_path):
    """No ``IQS_*`` variable may accept a non-``str`` value from the environment mapping.

    An OS environment only ever holds strings, so the non-``str`` class cannot be
    delivered as a real env var. It is instead driven through the published
    ``IQSSettings.from_env(mapping)`` contract in a real interpreter, which is
    the same boundary the process uses when ``env`` is ``None``.
    """
    assert set(_NON_STRING_ENV_VALUES) == set(DYNAMIC_ENV_VARS), (
        "the non-str sweep must cover every dynamically resolved IQS_* variable"
    )
    program = support.write_text(tmp_path / "non_string_env.py", _NON_STRING_ENV_PROGRAM)
    result = support.run_cli(
        [sys.executable, "-B", "-X", "utf8", str(program),
         json.dumps(_NON_STRING_ENV_VALUES)],
        env=support.clean_env(),
    )
    assert result.returncode == 0, support.stderr_text(result)[-1500:]
    report = support.machine_stdout(result, context="non-string env")
    assert report["accepted"] == [], f"non-string values were accepted: {report['accepted']}"
    assert set(report["refused"]) == set(_NON_STRING_ENV_VALUES)
    for key, message in report["refused"].items():
        assert message == f"{key} must be a string", (key, message)
    # Positive control: the same keys as strings are genuinely accepted.
    assert report["control_port"] == 8891
