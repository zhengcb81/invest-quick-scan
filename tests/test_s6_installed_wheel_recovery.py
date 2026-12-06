"""S6 B-03: the installed wheel really runs all five commands and recovers cold.

The previous installed-entry test only asserted ``.is_file()`` for four of the
five console scripts. This file drives every ``[project.scripts]`` entry in a
clean venv, from an empty working directory with ``PYTHONPATH`` stripped, and
then proves the real cold-recovery loop for one workbench command: persist it
in the installed wheel, end that process, reopen the same state root from a
brand-new isolated interpreter, and replay the exact same command with a
strict zero-redispatch counter.

All fixtures are synthetic; nothing reads stock, downloads, or pays.
"""

from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tomllib
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest

from iqs_scan.workbench.dashboard_job_records import PROTOCOL
from iqs_scan.workbench.iqs_temporal_vendor import load_observation_clock_policies

ROOT = Path(__file__).resolve().parents[1]
WINDOWS = os.name == "nt"
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
# The installed interpreter must never see the repo through the environment.
_PASS_ENV = (
    "PATH", "PATHEXT", "COMSPEC", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR",
    "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "TEMP", "TMP",
    "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA",
)

CATALOG, BINDINGS = load_observation_clock_policies()

COMMAND_ID = "command-" + "b" * 32
RUN_ID = "run-" + "c" * 32
COMPANY = {"entity_id": "ENT_B03", "listing_id": None, "analysis_subject_id": None,
           "resolution_status": "resolved", "display_name": "Cold Recovery Co"}
SCAN_SCOPE = {"scope_version": "1", "scan_kind": "formal", "universe_id": None,
              "questionnaire_version": None}
COMMAND_REQUEST = {
    "command_id": COMMAND_ID, "idempotency_key": "idem-b03-cold-1",
    "owner": "invest-quick-scan", "company": COMPANY,
    "requested_action": "run_scan", "explicit_scope": SCAN_SCOPE,
    "as_of": None, "limits_ref": None,
}
COMMAND_RECORD = {
    "protocol": PROTOCOL, "command_id": COMMAND_ID,
    "idempotency_key": COMMAND_REQUEST["idempotency_key"], "kind": "run_scan",
    "owner_job_id": RUN_ID, "owner_kind": "run", "entity_id": COMPANY["entity_id"],
    "company": COMPANY, "scan_scope": SCAN_SCOPE, "as_of": None,
    "limits_ref": None, "limits_target": "stockqa.configured_budget",
    "return_to": None, "state": "submitted",
    "created_at": "2026-12-06T00:00:00Z", "updated_at": "2026-12-06T00:00:00Z",
    "submission": {"process_started": True, "paid_dispatch_started": None,
                   "work_completion_authoritative": False, "bundle_id": "b1",
                   "bundle_fingerprint": "a" * 64,
                   "started_at": "2026-12-06T00:00:00Z"},
    "error": None,
}


def run(args, *, cwd, timeout=300, stdin_document=None):
    """Windowless subprocess over a sanitised, index-free environment."""
    environment = {key: value for key, value in os.environ.items() if key.upper() in _PASS_ENV}
    environment.update(PYTHONUTF8="1", PYTHONIOENCODING="utf-8", PYTHONDONTWRITEBYTECODE="1",
                       PIP_NO_INDEX="1", PIP_DISABLE_PIP_VERSION_CHECK="1")
    return subprocess.run(
        [str(part) for part in args], cwd=str(cwd), env=environment,
        input=stdin_document,
        stdin=subprocess.DEVNULL if stdin_document is None else None,
        capture_output=True, creationflags=CREATE_NO_WINDOW, timeout=timeout, check=False,
    )


def stderr_of(result):
    return result.stderr.decode("utf-8", errors="replace")


def copy_wheel_source(source: Path, destination: Path) -> None:
    shutil.copy2(source / "pyproject.toml", destination / "pyproject.toml")
    shutil.copytree(source / "schemas", destination / "schemas",
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))
    shutil.copytree(source / "scripts/iqs_scan", destination / "scripts/iqs_scan",
                    ignore=shutil.ignore_patterns("__pycache__", "*.pyc"))


# The `workbench` extra owns the JSON-schema validator stack and `iqs-query`
# sits behind it. The offline fixture must not reach an index, so the exact
# dependency set already present in the host interpreter is mirrored into the
# clean venv (same interpreter build, so compiled files stay compatible).
# `typing_extensions` is a *declared* runtime dependency of `referencing` on
# Python < 3.13 (`typing-extensions>=4.4.0; python_version < '3.13'`).  Both
# referencing 0.36.x and 0.37.x define `D = TypeVar("D", default=Any)`, which
# only works on 3.13 natively; without `typing_extensions` in the venv the
# import falls back to `typing.TypeVar(default=...)` and raises TypeError on
# the 3.12 CI matrix.  Mirror it or the five console scripts cannot import.
_EXTRA_PACKAGES = ("jsonschema", "referencing", "rpds-py", "attrs",
                   "jsonschema-specifications", "typing_extensions")


def _mirror_workbench_extra(venv_python: Path, scratch: Path) -> None:
    import importlib.metadata
    import sysconfig

    located = run([venv_python, "-I", "-B", "-c",
                   "import sysconfig, json; print(json.dumps(sysconfig.get_paths()['purelib']))"],
                  cwd=scratch)
    assert located.returncode == 0, stderr_of(located)[-800:]
    venv_site = Path(json.loads(located.stdout.decode("ascii").strip()))
    host_site = Path(sysconfig.get_paths()["purelib"])
    for name in _EXTRA_PACKAGES:
        distribution = importlib.metadata.distribution(name)
        assert distribution is not None, f"host interpreter lacks {name}"
        for file in distribution.files or []:
            source = Path(distribution.locate_file(file))
            if not source.is_file() or "__pycache__" in source.parts:
                continue
            target = venv_site / source.relative_to(host_site)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
    # Importing — not merely reading metadata — is the point: a mirror that
    # copies referencing but forgets its Python<3.13 typing_extensions shim
    # installs cleanly yet explodes with `TypeVar(default=...)` on first import.
    verified = run([venv_python, "-I", "-B", "-c",
                    "import importlib.metadata, json, jsonschema, referencing; "
                    "import referencing.typing; "
                    "print(json.dumps({'jsonschema': importlib.metadata.version('jsonschema'), "
                    "'referencing': importlib.metadata.version('referencing')}))"],
                   cwd=scratch)
    assert verified.returncode == 0, (
        "the installed venv must be able to import the workbench extra: "
        + stderr_of(verified)[-800:])
    assert json.loads(verified.stdout.decode("utf-8"))["jsonschema"]


@pytest.fixture(scope="module")
def install(tmp_path_factory):
    """Build the real wheel once and install it into a clean offline venv."""
    owned = tmp_path_factory.mktemp("iqs-b03")
    with TemporaryDirectory(prefix="b03-", dir=owned) as scratch_name:
        scratch = Path(scratch_name)
        source = scratch / "source"
        source.mkdir()
        copy_wheel_source(ROOT, source)
        dist = scratch / "dist"
        dist.mkdir()
        build = run([sys.executable, "-m", "pip", "wheel", "--no-index", "--no-deps",
                     "--no-build-isolation", "--wheel-dir", dist, source], cwd=scratch)
        assert build.returncode == 0, stderr_of(build)[-2000:]
        wheels = list(dist.glob("iqs_scan-*.whl"))
        assert len(wheels) == 1, f"expected one wheel, got {wheels}"
        venv = scratch / "venv"
        created = run([sys.executable, "-m", "venv", venv], cwd=scratch)
        assert created.returncode == 0, stderr_of(created)[-2000:]
        bin_dir = venv / ("Scripts" if WINDOWS else "bin")
        venv_python = bin_dir / ("python.exe" if WINDOWS else "python")
        installed = run([venv_python, "-m", "pip", "install", "--no-index", "--no-deps",
                         "--quiet", wheels[0]], cwd=scratch)
        assert installed.returncode == 0, stderr_of(installed)[-2000:]
        _mirror_workbench_extra(venv_python, scratch)
        yield {"scratch": scratch, "venv_python": venv_python, "bin_dir": bin_dir,
               "wheel": wheels[0]}


def project_scripts() -> dict[str, str]:
    document = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    return dict(document["project"]["scripts"])


ENTRY_CHECK_PROGRAM = """
import importlib, json, sys
specifier = sys.argv[1]
module_name, attribute = specifier.split(":")
target = getattr(importlib.import_module(module_name), attribute)
assert callable(target), specifier
print(json.dumps({"entry": specifier, "callable": True}))
"""


def test_all_five_project_script_entrypoints_import_from_the_wheel(install):
    scripts = project_scripts()
    assert len(scripts) == 5
    for name, specifier in sorted(scripts.items()):
        console = install["bin_dir"] / ((name + ".exe") if WINDOWS else name)
        assert console.is_file(), f"console script missing: {console}"
        result = run([install["venv_python"], "-I", "-B", "-c", ENTRY_CHECK_PROGRAM, specifier],
                     cwd=install["scratch"])
        assert result.returncode == 0, f"{name}: {stderr_of(result)[-800:]}"
        assert json.loads(result.stdout) == {"entry": specifier, "callable": True}


def _write_cli_fixtures(tmp_path: Path) -> dict[str, Path]:
    empty = tmp_path / "cwd"
    empty.mkdir()
    data_root = tmp_path / "data"
    data_root.mkdir()
    ui_root = tmp_path / "ui" / "src" / "app"
    ui_root.mkdir(parents=True)
    (ui_root / "index.html").write_text("<html><body>workbench</body></html>", encoding="utf-8")
    entry, binding = CATALOG["IQS_01"], BINDINGS["IQS_01"]
    observation = {
        "observation_id": "OBS_B03", "entity_id": "ENT_B03", "identity_revision": 1,
        "scope": "entity", "field_id": entry["field_id"], "question_id": "IQS_01",
        "question_version": "1.0.0", "question_semantic_sha256": "a" * 64,
        "question_definition_sha256": binding["definition_sha256"],
        "module_package_id": "synthetic-package",
        "module_release_id": binding["module_release_id"],
        "template_version": "1.0.0", "information_cutoff": "2026-11-01",
        "observed_at": "2026-11-01T09:00:00Z", "event_invalidated_at": None,
        "execution": {"provider": "synthetic", "model_resolved": "synthetic"},
        "answer": {"status": "scored", "information_as_of": "2026-11-01", "evidence": []},
    }
    observation_path = tmp_path / "observation.json"
    observation_path.write_text(json.dumps(observation), encoding="utf-8")
    query_path = tmp_path / "query.json"
    query_path.write_text("{}", encoding="utf-8")
    questions_path = tmp_path / "questions.json"
    questions_path.write_text(json.dumps(
        {"questions": [{"id": "IQS_01", "question": "What does the company do?", "core": True}]}),
        encoding="utf-8")
    return {"cwd": empty, "data": data_root, "observation": observation_path,
            "query": query_path, "questions": questions_path}


def test_all_five_installed_commands_actually_run_with_empty_cwd(install, tmp_path):
    """No command may be accepted because of .is_file(); each one must exit 0."""
    fixtures = _write_cli_fixtures(tmp_path)
    empty, data_root = fixtures["cwd"], fixtures["data"]
    expected = set(project_scripts())

    temporal = run([install["bin_dir"] / ("iqs-temporal-assess.exe" if WINDOWS else "iqs-temporal-assess"),
                    "--input", fixtures["observation"], "--now", "2026-11-01T12:00:00Z"],
                   cwd=empty)
    assert temporal.returncode == 0, stderr_of(temporal)[-1500:]
    temporal_report = json.loads(temporal.stdout)
    decision = temporal_report["decision"]
    assert isinstance(decision, str) and decision, temporal_report
    assert "clock_assessments" in temporal_report
    expected.discard("iqs-temporal-assess")

    query = run([install["bin_dir"] / ("iqs-query.exe" if WINDOWS else "iqs-query"),
                 "--input", fixtures["query"], "--operation", "facts-capabilities"], cwd=empty)
    assert query.returncode == 0, stderr_of(query)[-1500:]
    query_report = json.loads(query.stdout)
    assert isinstance(query_report, dict) and query_report
    expected.discard("iqs-query")

    snapshot = run([install["bin_dir"] / ("iqs-snapshot.exe" if WINDOWS else "iqs-snapshot"),
                    "--plan", "--data-root", data_root,
                    "--output", tmp_path / "snapshot.json"], cwd=empty)
    assert snapshot.returncode == 0, stderr_of(snapshot)[-1500:]
    snapshot_report = json.loads(snapshot.stdout)
    assert snapshot_report["reads_owner"] is False and snapshot_report["writes"] is False
    expected.discard("iqs-snapshot")

    thin = run([install["bin_dir"] / ("iqs-thin-scan.exe" if WINDOWS else "iqs-thin-scan"),
                "--dry-run", "--company", "B03 Co", "--out", tmp_path / "thin-out",
                "--questions", fixtures["questions"]], cwd=empty)
    assert thin.returncode == 0, stderr_of(thin)[-1500:]
    thin_report = json.loads(thin.stdout)
    assert thin_report["company"] == "B03 Co" and thin_report["questions"] == 1
    assert (tmp_path / "thin-out" / "answers.json").is_file()
    expected.discard("iqs-thin-scan")

    workbench = run([install["bin_dir"] / ("iqs-workbench.exe" if WINDOWS else "iqs-workbench"),
                     "--plan", "--ui-root", tmp_path / "ui", "--data-root", data_root],
                    cwd=empty)
    assert workbench.returncode == 0, stderr_of(workbench)[-1500:]
    workbench_report = json.loads(workbench.stdout)
    assert workbench_report["listener"] is False and workbench_report["writes"] is False
    expected.discard("iqs-workbench")

    assert expected == set(), f"some [project.scripts] entry never actually ran: {expected}"


STAGE_A_PROGRAM = """
import json, sys
from pathlib import Path
from iqs_scan.workbench.dashboard_job_command_journal import FileCommandJournal

root = Path(sys.argv[1])
record = json.loads(sys.argv[2])
journal = FileCommandJournal(root)
with journal.submission(record["command_id"], record["idempotency_key"]) as binding:
    binding.save(record)
    binding.record_intent(record)
print(json.dumps({"bound": record["command_id"]}))
"""

STAGE_B_PROGRAM = """
import json, sys
from pathlib import Path
from iqs_scan.workbench.dashboard_job_facade import OwnerJobFacade

root = Path(sys.argv[1])
body = json.loads(sys.argv[2])
expected_run = sys.argv[3]


class _Execution:
    def __init__(self):
        self.start_calls = []

    def tasks(self, *, run_ids=None, bundle_ids=None, inspect_owner=False, limit=1, offset=0):
        return {"tasks": []}

    def start(self, payload):
        self.start_calls.append(payload)
        raise AssertionError("cold recovery must not redispatch")


execution = _Execution()
facade = OwnerJobFacade(
    root, execution=lambda: execution,
    preparation_jobs=lambda: None, delivery_jobs=lambda: None, batches=lambda: None,
    universe_id="default",
)
read = facade.get_command(body["command_request"]["command_id"])
assert read["command"]["command_id"] == body["command_request"]["command_id"]
assert read["command"]["owner_job_id"] == expected_run, read["command"]
replay = facade.submit_run_scan(body)
assert replay["attached"] is True, replay
assert replay["command"]["owner_job_id"] == expected_run
assert replay["command"]["state"] == "submitted"
assert execution.start_calls == [], "same-command replay dispatched again"
print(json.dumps({"command_id": read["command"]["command_id"],
                  "owner_job_id": read["command"]["owner_job_id"],
                  "redispatch_count": len(execution.start_calls),
                  "state": read["command"]["state"]}))
"""


def _state_snapshot(root: Path) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def test_same_command_recovers_cold_in_a_fresh_interpreter_with_zero_redispatch(install, tmp_path):
    """Stage A persists one command; stage B is a brand-new cold interpreter."""
    state_root = tmp_path / "owner-jobs-state"
    empty = tmp_path / "cold-cwd"
    empty.mkdir()

    stage_a = run([install["venv_python"], "-I", "-B", "-c", STAGE_A_PROGRAM,
                   state_root, json.dumps(COMMAND_RECORD)], cwd=empty)
    assert stage_a.returncode == 0, stderr_of(stage_a)[-1500:]
    assert json.loads(stage_a.stdout) == {"bound": COMMAND_ID}
    assert (state_root / "commands").is_dir() and (state_root / "idempotency").is_dir()
    before = _state_snapshot(state_root)

    stage_b = run([install["venv_python"], "-I", "-B", "-c", STAGE_B_PROGRAM,
                   state_root, json.dumps({"command_request": COMMAND_REQUEST}), RUN_ID],
                  cwd=empty)
    assert stage_b.returncode == 0, stderr_of(stage_b)[-1500:]
    report = json.loads(stage_b.stdout)
    assert report == {"command_id": COMMAND_ID, "owner_job_id": RUN_ID,
                      "redispatch_count": 0, "state": "submitted"}

    assert _state_snapshot(state_root) == before, (
        "cold recovery must replay the durable record without rewriting it")
