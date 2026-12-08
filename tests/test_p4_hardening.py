"""Phase-4 hardening tests: no sibling guesses, port 8766 & IQSSettings, atomic JSON I/O."""
from __future__ import annotations

import json
import os
import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from iqs_scan.execution import owner_job_cli, thin_compare, thin_median
from iqs_scan.experiments import batching_benchmark
from iqs_scan.foundation import json_io
from iqs_scan.foundation.api import (
    DEFAULT_SETTINGS,
    DEFAULT_WORKBENCH_PORT,
    DuplicateJsonKeyError,
    IQSSettings,
    atomic_write_bytes,
    atomic_write_json,
    atomic_write_text,
    load_settings,
    loads_strict_json,
    replace_after_readers_close,
    write_json,
)
from iqs_scan.tools import one_click, status_report
from iqs_scan.workbench import (
    dashboard_configuration,
    dashboard_prepare,
    open_dashboard,
    view_quick_scan,
)

# ---------------------------------------------------------------------------
# IQS-01: No sibling-repo path guesses
# ---------------------------------------------------------------------------

def test_dashboard_defaults_do_not_guess_sibling_repos_when_env_unset(tmp_path, monkeypatch):
    monkeypatch.delenv("IQS_STOCKWIKI_ROOT", raising=False)
    monkeypatch.delenv("IQS_STOCKQA_ROOT", raising=False)
    root = tmp_path / "iqs"
    root.mkdir()
    (tmp_path / "StockWiki").mkdir()
    decoy_qa = tmp_path / "StockQAbyLLM"
    decoy_qa.mkdir()
    (decoy_qa / "llm_apis.json").write_text("{}", encoding="utf-8")

    result = dashboard_configuration.defaults(root)
    assert result["stockwiki_root"] == ""
    assert result["stockqa_root"] == ""
    assert result["runtime_dir"] == ""
    assert result["model_policy_path"] == ""
    assert result["timeout_seconds"] == DEFAULT_SETTINGS.dashboard_timeout_seconds


def test_dashboard_defaults_honor_explicit_env_overrides(tmp_path, monkeypatch):
    root = tmp_path / "iqs"
    root.mkdir()
    wiki = tmp_path / "custom-wiki"
    qa = tmp_path / "custom-qa"
    wiki.mkdir()
    qa.mkdir()
    (qa / "llm_apis.json").write_text("{}", encoding="utf-8")
    monkeypatch.setenv("IQS_STOCKWIKI_ROOT", str(wiki))
    monkeypatch.setenv("IQS_STOCKQA_ROOT", str(qa))

    result = dashboard_configuration.defaults(root)
    assert result["stockwiki_root"] == str(wiki)
    assert result["stockqa_root"] == str(qa)
    assert result["runtime_dir"] == str(qa)
    assert result["model_policy_path"] == str(qa / "llm_apis.json")


def test_open_dashboard_does_not_guess_sibling_ui_lab_when_env_unset(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("IQS_UI_ROOT", raising=False)
    monkeypatch.setenv("IQS_FEEDBACK_RUNS_ROOT", str(tmp_path / "feedback"))
    root = tmp_path / "iqs"
    root.mkdir()
    decoy_ui = tmp_path / "iqs-question-bank-ui-lab" / "src" / "app"
    decoy_ui.mkdir(parents=True)
    (decoy_ui / "index.html").write_text("<!doctype html>", encoding="utf-8")

    code = open_dashboard.main(["--data-root", str(root), "--plan"], default_data_root=root)
    captured = capsys.readouterr()
    assert code == 2
    assert "--ui-root" in captured.err and "IQS_UI_ROOT" in captured.err


def test_open_dashboard_honors_iqs_ui_root_env(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("IQS_FEEDBACK_RUNS_ROOT", str(tmp_path / "feedback"))
    root = tmp_path / "iqs"
    root.mkdir()
    ui = tmp_path / "explicit-ui"
    (ui / "src" / "app").mkdir(parents=True)
    (ui / "src" / "app" / "index.html").write_text("<!doctype html>", encoding="utf-8")
    monkeypatch.setenv("IQS_UI_ROOT", str(ui))

    code = open_dashboard.main(["--data-root", str(root), "--plan"], default_data_root=root)
    captured = capsys.readouterr()
    assert code == 0, captured.err
    payload = json.loads(captured.out)
    assert Path(payload["ui_static_root"]) == (ui / "src" / "app").resolve()


def test_view_quick_scan_does_not_guess_sibling_viewer_lab_when_env_unset(tmp_path, monkeypatch, capsys):
    monkeypatch.delenv("IQS_VIEWER_ROOT", raising=False)
    bundle = tmp_path / "bundle.json"
    bundle.write_text("{}", encoding="utf-8")

    code = view_quick_scan.main(["--bundle", str(bundle)])
    captured = capsys.readouterr()
    assert code == 2
    assert "--viewer-root" in captured.err and "IQS_VIEWER_ROOT" in captured.err


def test_batching_benchmark_does_not_guess_sibling_stockqa_when_env_unset(tmp_path, monkeypatch):
    monkeypatch.delenv("IQS_STOCKQA_ROOT", raising=False)
    with pytest.raises(ValueError, match="stockqa_root_required"):
        batching_benchmark.resolve_stockqa_root()

    explicit_env = tmp_path / "env-qa"
    explicit_env.mkdir()
    monkeypatch.setenv("IQS_STOCKQA_ROOT", str(explicit_env))
    assert batching_benchmark.resolve_stockqa_root() == explicit_env.resolve()

    explicit_arg = tmp_path / "arg-qa"
    explicit_arg.mkdir()
    assert batching_benchmark.resolve_stockqa_root(explicit_arg) == explicit_arg.resolve()


# ---------------------------------------------------------------------------
# IQS-02: Port 8766, IQSSettings strict validation, parameterized package & dates
# ---------------------------------------------------------------------------

def test_default_workbench_port_is_8766_and_help_reflects_it(tmp_path, monkeypatch, capsys):
    assert DEFAULT_WORKBENCH_PORT == 8766
    assert DEFAULT_SETTINGS.workbench_port == 8766

    with pytest.raises(SystemExit) as help_exit:
        owner_job_cli.main(["--help"])
    assert help_exit.value.code == 0
    help_text = capsys.readouterr().out
    assert "8766" in help_text and "8765" not in help_text

    with pytest.raises(dashboard_configuration.ProductError) as invalid_origin:
        dashboard_configuration.validate_config({"dashboard_origin": "https://example.invalid"}, tmp_path)
    assert "8766" in str(invalid_origin.value)

    captured_ports: list[int] = []
    ui = tmp_path / "ui"
    (ui / "src" / "app").mkdir(parents=True)
    (ui / "src" / "app" / "index.html").write_text("<!doctype html>", encoding="utf-8")
    monkeypatch.delenv("IQS_WORKBENCH_PORT", raising=False)
    monkeypatch.setenv("IQS_FEEDBACK_RUNS_ROOT", str(tmp_path / "feedback"))

    class _StopBind(OSError):
        pass

    def fake_server(address, _handler):
        captured_ports.append(address[1])
        raise _StopBind("stop after port capture")

    monkeypatch.setattr(open_dashboard, "ThreadingHTTPServer", fake_server)
    assert open_dashboard._main(
        ["--data-root", str(tmp_path), "--ui-root", str(ui), "--no-refresh"],
        default_data_root=tmp_path,
    ) == 2
    assert captured_ports == [8766]


@pytest.mark.parametrize("kwargs", [
    {"workbench_port": True},
    {"workbench_port": False},
    {"workbench_port": -1},
    {"workbench_port": 65536},
    {"http_max_body_bytes": True},
    {"runtime_log_backup_count": False},
    {"dashboard_setup_max_bytes": True},
    {"record_lock_timeout_seconds": True},
    {"http_body_timeout_seconds": False},
    {"http_setup_upload_timeout_seconds": True},
    {"record_lock_timeout_seconds": float("nan")},
    {"execution_call_timeout_seconds": float("inf")},
    {"runtime_log_lock_timeout_seconds": float("-inf")},
    {"http_setup_upload_timeout_seconds": float("nan")},
    {"http_setup_upload_timeout_seconds": 0.0},
    {"prepare_worker_timeout_seconds": 300, "prepare_native_timeout_seconds": 600},
])
def test_iqs_settings_strict_validation_rejects_bool_nan_inf_and_invalid_ranges(kwargs):
    with pytest.raises(ValueError):
        IQSSettings(**kwargs)


def test_load_settings_reads_overrides_and_rejects_nonfinite_env():
    loaded = load_settings({
        "IQS_WORKBENCH_PORT": "8890",
        "IQS_STOCKWIKI_ROOT": "/opt/wiki",
        "IQS_STOCKQA_ROOT": "/opt/qa",
        "IQS_UI_ROOT": "/opt/ui",
        "IQS_VIEWER_ROOT": "/opt/viewer",
        "IQS_MODULE_PACKAGE_ID": "pkg_" + "a" * 64,
        "IQS_RUNTIME_LOG_BACKUP_COUNT": "4",
        "IQS_RECORD_LOCK_TIMEOUT_SECONDS": "2.5",
    })
    assert loaded.workbench_port == 8890
    assert loaded.stockwiki_root == "/opt/wiki"
    assert loaded.stockqa_root == "/opt/qa"
    assert loaded.ui_root == "/opt/ui"
    assert loaded.viewer_root == "/opt/viewer"
    assert loaded.module_package_id == "pkg_" + "a" * 64
    assert loaded.runtime_log_backup_count == 4
    assert loaded.record_lock_timeout_seconds == 2.5

    for bad_env in (
        {"IQS_WORKBENCH_PORT": "true"},
        {"IQS_RECORD_LOCK_TIMEOUT_SECONDS": "nan"},
        {"IQS_EXECUTION_CALL_TIMEOUT_SECONDS": "inf"},
        {"IQS_DASHBOARD_SETUP_UPLOAD_TIMEOUT_SECONDS": "-inf"},
    ):
        with pytest.raises(ValueError):
            load_settings(bad_env)


def test_dashboard_prepare_module_package_id_parameterized_and_fail_fast(tmp_path, monkeypatch):
    assert not hasattr(dashboard_prepare, "DEFAULT_PACKAGE")
    monkeypatch.delenv("IQS_MODULE_PACKAGE_ID", raising=False)
    empty_root = tmp_path / "empty-iqs"
    empty_root.mkdir()

    gateway = dashboard_prepare.PrepareGateway({"iqs_root": str(empty_root), "prepare": {}})
    assert gateway._resolve_module_package_id(required=False) is None
    with pytest.raises(dashboard_prepare.DashboardPrepareError) as missing:
        gateway._resolve_module_package_id(required=True)
    assert missing.value.code == "module_package_id_required"

    env_pkg = "pkg_" + "1" * 64
    monkeypatch.setenv("IQS_MODULE_PACKAGE_ID", env_pkg)
    assert gateway._resolve_module_package_id(required=True) == env_pkg

    cfg_pkg = "pkg_" + "2" * 64
    configured = dashboard_prepare.PrepareGateway({
        "iqs_root": str(empty_root),
        "prepare": {"module_package_id": cfg_pkg},
    })
    assert configured._resolve_module_package_id(required=True) == cfg_pkg


def test_thin_compare_and_thin_median_accept_arbitrary_dates_and_names(tmp_path, monkeypatch):
    monkeypatch.delenv("IQS_THIN_SCAN_DATE", raising=False)
    monkeypatch.delenv("IQS_THIN_SCAN_GLOB", raising=False)
    runs = tmp_path / "runs"
    for name, score in (
        ("thin-scan-demo-2026-12-08", 6),
        ("thin-scan-demo-retest-2026-12-08", 8),
        ("thin-scan-other-2026-11-01", 4),
    ):
        run_dir = runs / name
        run_dir.mkdir(parents=True)
        (run_dir / "answers.json").write_text(json.dumps({
            "company": "DemoCorp" if "demo" in name else "OtherCorp",
            "meta": {"cost_micros": 1000},
            "answers": [
                {"question_id": "IQS_01", "question": "Q1", "core": True, "status": "scored", "score": score},
            ],
        }), encoding="utf-8")

    names_file = tmp_path / "names.json"
    names_file.write_text(json.dumps({"thin-scan-demo-2026-12-08": "Custom Demo Name"}), encoding="utf-8")
    out = tmp_path / "compare"
    assert thin_compare.main([
        "--runs", str(runs), "--out", str(out), "--date", "2026-12-08", "--names-file", str(names_file),
    ]) == 0
    html_text = (out / "compare.html").read_text(encoding="utf-8")
    assert "Custom Demo Name" in html_text
    assert "OtherCorp" not in html_text

    md_path = tmp_path / "median.md"
    assert thin_median.main(["--runs", str(runs), "--markdown", str(md_path), "--date", "2026-12-08"]) == 0
    md_text = md_path.read_text(encoding="utf-8")
    assert "| DemoCorp | 2 | 1/1 | 7.0 |" in md_text
    assert "OtherCorp" not in md_text


def test_status_report_fails_fast_without_required_args_and_accepts_explicit_paths(tmp_path, monkeypatch):
    for var in (
        "IQS_STATUS_DASHBOARD_DIR",
        "IQS_STATUS_WORKSPACE_DIR",
        "IQS_STATUS_ACCEPTANCE_DIR",
        "IQS_STATUS_THIN_SCAN_DIR",
        "IQS_STATUS_SCORED_REVIEW",
    ):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("IQS_FEEDBACK_RUNS_ROOT", str(tmp_path / "feedback"))

    with pytest.raises(SystemExit) as missing:
        status_report.main([])
    assert missing.value.code == 2

    dash = tmp_path / "dash"
    (dash / "coverage-gaps").mkdir(parents=True)
    (dash / "financial-check").mkdir(parents=True)
    (dash / "provenance-check").mkdir(parents=True)
    (dash / "roster-status.json").write_text(json.dumps({
        "entities": 1, "verified": 1, "by_next_action": {"has_observations": 1},
    }), encoding="utf-8")
    (dash / "coverage-gaps" / "gaps.json").write_text(json.dumps({
        "waiting_owner_admission": 0, "subject_ready": 1, "by_market": {"US": 1},
    }), encoding="utf-8")
    (dash / "financial-check" / "check.json").write_text(json.dumps({
        "observations": 1, "mechanical_pass": 1, "mechanical_fail": 0,
    }), encoding="utf-8")
    (dash / "provenance-check" / "check.json").write_text(json.dumps({
        "observations": 1, "pass": 1, "fail": 0, "research_only": 0,
    }), encoding="utf-8")

    ws = tmp_path / "ws"
    db_path = ws / "data" / "quick_scan" / "scan_observations.sqlite"
    db_path.parent.mkdir(parents=True)
    with closing(sqlite3.connect(db_path)) as conn:
        conn.execute("CREATE TABLE quick_scan_observation(question_id TEXT, import_sequence INTEGER)")
        conn.execute("INSERT INTO quick_scan_observation VALUES ('IQS_01', 1)")
        conn.commit()

    out = tmp_path / "status.md"
    assert status_report.main([
        "--dashboard-dir", str(dash),
        "--workspace", str(ws),
        "--output", str(out),
    ]) == 0
    rendered = out.read_text(encoding="utf-8")
    assert "2026-10-18" not in rendered
    assert "IQS_01(#1)" in rendered


def test_one_click_missing_explicit_preflight_fails_fast(tmp_path, monkeypatch):
    monkeypatch.setenv("IQS_FEEDBACK_RUNS_ROOT", str(tmp_path / "feedback"))
    with pytest.raises(SystemExit) as refused:
        one_click.main([
            "--workspace", str(tmp_path),
            "--preflight-check", str(tmp_path / "missing-preflight.json"),
        ])
    assert refused.value.code == 2


# ---------------------------------------------------------------------------
# IQS-03: Unified atomic writes + NT-only retry + strict JSON parsing
# ---------------------------------------------------------------------------

@pytest.mark.parametrize("winerror", [5, 32, 33])
def test_replace_after_readers_close_retries_nt_transient_winerrors(tmp_path, monkeypatch, winerror):
    source = tmp_path / "source.tmp"
    target = tmp_path / "target.json"
    source.write_bytes(b'{"ok":true}\n')
    real_replace = os.replace
    attempts: list[tuple[Path | str, Path | str]] = []
    sleeps: list[float] = []

    def flaky_replace(src, dst):
        attempts.append((src, dst))
        if len(attempts) < 3:
            err = PermissionError("transient Windows sharing hold")
            err.winerror = winerror
            raise err
        return real_replace(src, dst)

    monkeypatch.setattr(json_io.os, "name", "nt")
    monkeypatch.setattr(json_io.os, "replace", flaky_replace)
    monkeypatch.setattr(json_io.time, "sleep", sleeps.append)

    replace_after_readers_close(source, target)
    assert len(attempts) == 3
    assert len(sleeps) == 2
    assert target.read_bytes() == b'{"ok":true}\n'


@pytest.mark.parametrize(("platform_name", "winerror"), [
    ("nt", None),
    ("nt", 19),
    ("posix", None),
    ("posix", 5),
])
def test_replace_after_readers_close_fails_immediately_without_sleep_on_non_transient_or_posix(
    tmp_path, monkeypatch, platform_name, winerror,
):
    source = tmp_path / "source.tmp"
    target = tmp_path / "target.json"
    source.write_bytes(b"payload")
    attempts = 0
    sleeps: list[float] = []

    def permanent_failure(_src, _dst):
        nonlocal attempts
        attempts += 1
        err = PermissionError("permanent access denied")
        if winerror is not None:
            err.winerror = winerror
        raise err

    monkeypatch.setattr(json_io.os, "name", platform_name)
    monkeypatch.setattr(json_io.os, "replace", permanent_failure)
    monkeypatch.setattr(json_io.time, "sleep", sleeps.append)

    with pytest.raises(PermissionError):
        replace_after_readers_close(source, target)
    assert attempts == 1
    assert sleeps == []


def test_atomic_writers_fsync_and_preserve_prior_file_on_failure(tmp_path, monkeypatch):
    fsync_calls: list[int] = []
    real_fsync = os.fsync

    def record_fsync(fd: int) -> None:
        fsync_calls.append(fd)
        real_fsync(fd)

    monkeypatch.setattr(json_io.os, "fsync", record_fsync)

    raw_target = tmp_path / "bytes.bin"
    atomic_write_bytes(raw_target, b"hello\n")
    assert raw_target.read_bytes() == b"hello\n"

    text_target = tmp_path / "text.txt"
    atomic_write_text(text_target, "line1\nline2\n")
    assert text_target.read_text(encoding="utf-8") == "line1\nline2\n"

    json_target = tmp_path / "compact.json"
    atomic_write_json(json_target, {"b": 1, "a": 2})
    assert json.loads(json_target.read_text(encoding="utf-8")) == {"b": 1, "a": 2}

    pretty_target = tmp_path / "pretty.json"
    write_json(pretty_target, {"k": "v"})
    assert json.loads(pretty_target.read_text(encoding="utf-8")) == {"k": "v"}
    assert len(fsync_calls) == 4

    # If atomic replace fails, prior bytes remain intact and temporary file is cleaned up.
    prior = pretty_target.read_bytes()
    monkeypatch.setattr(json_io, "replace_after_readers_close", lambda _s, _d: (_ for _ in ()).throw(OSError("disk full")))
    with pytest.raises(OSError, match="disk full"):
        write_json(pretty_target, {"k": "corrupted"})
    assert pretty_target.read_bytes() == prior
    assert not list(tmp_path.glob(".*.tmp"))


def test_loads_strict_json_rejects_duplicate_keys_and_nonfinite_numbers():
    assert loads_strict_json('{"a": 1, "b": [2.5, "ok"]}') == {"a": 1, "b": [2.5, "ok"]}
    assert loads_strict_json(b'{"bytes": true}') == {"bytes": True}

    for duplicate in ('{"a": 1, "a": 2}', '{"outer": {"k": 1, "k": 2}}'):
        with pytest.raises(DuplicateJsonKeyError):
            loads_strict_json(duplicate)

    for nonfinite in ('{"x": NaN}', '{"x": Infinity}', '{"x": -Infinity}', '{"x": 1e309}', '{"x": -1e309}'):
        with pytest.raises(ValueError, match="nonfinite_json"):
            loads_strict_json(nonfinite)
