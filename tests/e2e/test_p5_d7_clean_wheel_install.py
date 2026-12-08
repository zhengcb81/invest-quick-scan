"""D7 clean-install state: an empty-directory wheel really runs every entrypoint.

This dimension owns the *clean install state*, not the checkout state:

1. a real wheel is built offline from a worktree source copy
   (``--no-index --no-deps --no-build-isolation``) and installed with
   ``--no-index --no-deps`` into a brand-new venv that never sees the repo;
2. the ``workbench`` extra is mirrored into that venv offline so
   ``jsonschema``/``referencing`` import (the ``typing_extensions`` shim trap is
   real on Python < 3.13 -- see :func:`_mirror_workbench_extra`);
3. all five ``[project.scripts]`` entries are *executed* (never ``.is_file()``
   and never import-only) from an EMPTY working directory with an explicitly
   empty ``PYTHONPATH``, and each must emit the single-line JSON machine
   protocol;
4. one real two-step chain proves data flows between installed commands:
   ``iqs-thin-scan`` writes ``answers.json`` and a fresh isolated interpreter
   consumes it through the installed ``scan_summary``;
5. one workbench command is persisted by interpreter A, then replayed by a
   brand-new interpreter B with a strict zero-redispatch counter and a
   byte-identical durable state;
6. the installed runs leave no trace in ``Path.home()`` and no bytecode inside
   the worktree.

The interpreter-isolation proof is behavioural, not decorative: one child prints
its own ``sys.path``-derived facts and an intentional control child, given the
repo on ``PYTHONPATH``, must report the repo *was* importable -- otherwise the
detector would prove nothing.

All fixtures are synthetic: no index, no network, no stock data, no payments.
"""
from __future__ import annotations

import hashlib
import importlib.metadata
import json
import os
import shutil
import sys
import sysconfig
import tempfile
import tomllib
import zipfile
from pathlib import Path

import e2e_p5_support as support
import pytest

from iqs_scan.workbench.dashboard_job_records import PROTOCOL
from iqs_scan.workbench.iqs_temporal_vendor import load_observation_clock_policies

WORKTREE = Path(__file__).resolve().parents[2]
WINDOWS = os.name == "nt"

#: Only these environment keys are inherited by a clean-install child.
_PASS_ENV = (
    "PATH", "PATHEXT", "COMSPEC", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR",
    "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "TEMP", "TMP",
    "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "NUMBER_OF_PROCESSORS",
)

#: The `workbench` extra owns the JSON-schema validator stack. ``iqs-query`` and
#: the workbench commands sit behind it, so a clean venv without it cannot run
#: the five commands at all. The offline fixture must not reach an index, so the
#: exact dependency set already present in the host interpreter is mirrored in
#: (same interpreter build, so compiled ``rpds_py`` stays loadable).
#:
#: ``typing_extensions`` is a *declared* runtime dependency of ``referencing`` on
#: Python < 3.13 (``typing-extensions>=4.4.0; python_version < '3.13'``). Both
#: referencing 0.36.x and 0.37.x define ``D = TypeVar("D", default=Any)``, which
#: only works natively on 3.13; without the shim the import falls back to
#: ``typing.TypeVar(default=...)`` and raises ``TypeError`` at import time. The
#: mirror therefore copies it and then *imports* ``referencing.typing`` as the
#: acceptance check.
_EXTRA_PACKAGES = (
    "jsonschema", "referencing", "rpds-py", "attrs",
    "jsonschema-specifications", "typing_extensions",
)

#: Members the published wheel must carry to be runnable on its own.
_EXPECTED_WHEEL_MEMBERS = (
    "iqs_scan/__init__.py",
    "iqs_scan/execution/thin_scan.py",
    "iqs_scan/foundation/api.py",
    "iqs_scan/query/query_contract_cli.py",
    "iqs_scan/schema_assets/__init__.py",
    "iqs_scan/schema_assets/observation.schema.json",
    "iqs_scan/schema_assets/quick_scan/query-facts-v2.8.schema.json",
    "iqs_scan/tools/scan_summary.py",
    "iqs_scan/workbench/dashboard_job_records.py",
    "iqs_scan/workbench/iqs_temporal_vendor/cli.py",
    "iqs_scan/workbench/iqs_temporal_vendor/time-policy-catalog.json",
    "iqs_scan/workbench/open_dashboard.py",
    "iqs_scan/workbench/workbench_snapshot_cli.py",
)

THIN_COMPANY = "D7 Clean Co"
_QUESTIONS = (
    {"id": "D7_Q1", "question": "What does the company actually sell?"},
    {"id": "D7_Q2", "question": "How durable is the stated moat?"},
    {"id": "D7_Q3", "question": "Is the balance sheet survivable?"},
)

COMMAND_ID = "command-" + "d" * 32
RUN_ID = "run-" + "e" * 32
COMPANY = {
    "entity_id": "ENT_D7", "listing_id": None, "analysis_subject_id": None,
    "resolution_status": "resolved", "display_name": "D7 Cold Recovery Co",
}
SCAN_SCOPE = {
    "scope_version": "1", "scan_kind": "formal", "universe_id": None,
    "questionnaire_version": None,
}
COMMAND_REQUEST = {
    "command_id": COMMAND_ID, "idempotency_key": "idem-d7-cold-1",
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
    "submission": {
        "process_started": True, "paid_dispatch_started": None,
        "work_completion_authoritative": False, "bundle_id": "b1",
        "bundle_fingerprint": "a" * 64, "started_at": "2026-12-06T00:00:00Z",
    },
    "error": None,
}

#: Child program: report interpreter facts that decide "can this process import
#: the repo?". ``normcase`` keeps the comparison honest on Windows.
ISOLATION_PROBE = """
import json, os, sys
from pathlib import Path

def norm(value):
    return os.path.normcase(str(Path(value).resolve()))

repo = Path(sys.argv[1]).resolve()
repo_paths = {norm(repo), norm(repo / "scripts")}
resolved = [norm(entry or ".") for entry in sys.path]

import iqs_scan

module_file = Path(iqs_scan.__file__).resolve()
print(json.dumps({
    "executable": norm(sys.executable),
    "prefix": norm(sys.prefix),
    "base_prefix": norm(sys.base_prefix),
    "cwd": norm(Path.cwd()),
    "sys_path": resolved,
    "repo_on_path": any(entry in repo_paths for entry in resolved),
    "module_file": norm(module_file),
    "module_inside_repo": norm(module_file).startswith(norm(repo) + os.sep),
}))
"""

#: Child program: prove the mirrored extra is importable, not merely copied.
EXTRA_IMPORT_PROBE = """
import importlib.metadata, json, sysconfig
import iqs_scan, jsonschema, referencing, referencing.typing, typing_extensions
print(json.dumps({
    "jsonschema": importlib.metadata.version("jsonschema"),
    "referencing": importlib.metadata.version("referencing"),
    "typing_extensions": importlib.metadata.version("typing_extensions"),
    "purelib": sysconfig.get_paths()["purelib"],
    "iqs_scan_file": iqs_scan.__file__,
    "jsonschema_file": jsonschema.__file__,
    "referencing_file": referencing.__file__,
}))
"""

#: Step 2 of the installed main chain: consume the wheel-produced answers file
#: through the installed ``iqs_scan.tools.scan_summary`` module.
CONSUME_PROGRAM = """
import json, sys
from pathlib import Path

import iqs_scan
from iqs_scan.tools.scan_summary import summarise

run_dir = Path(sys.argv[1])
report = summarise(run_dir)
document = json.loads((run_dir / "answers.json").read_text(encoding="utf-8"))
print(json.dumps({
    "questions": report["questions"],
    "scored": report["scored"],
    "insufficient": report["insufficient"],
    "coverage_pct": report["coverage_pct"],
    "company": report["company"],
    "ids": [answer["question_id"] for answer in document["answers"]],
    "statuses": sorted({answer["status"] for answer in document["answers"]}),
    "module_file": iqs_scan.__file__,
    "prefix": sys.prefix,
}))
"""

#: Process A: persist one owner command through the installed package.
STAGE_A_PROGRAM = """
import json, os, sys
from pathlib import Path

import iqs_scan
from iqs_scan.workbench.dashboard_job_command_journal import FileCommandJournal

root = Path(sys.argv[1])
record = json.loads(sys.argv[2])
journal = FileCommandJournal(root)
with journal.submission(record["command_id"], record["idempotency_key"]) as binding:
    binding.save(record)
    binding.record_intent(record)
print(json.dumps({
    "bound": record["command_id"],
    "pid": os.getpid(),
    "module_file": str(Path(iqs_scan.__file__).resolve()),
}))
"""

#: Process B: a brand-new interpreter replays that command with a strict
#: zero-redispatch counter; any dispatch attempts fail the stage loudly.
STAGE_B_PROGRAM = """
import json, os, sys
from pathlib import Path

import iqs_scan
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
print(json.dumps({
    "command_id": read["command"]["command_id"],
    "owner_job_id": read["command"]["owner_job_id"],
    "redispatch_count": len(execution.start_calls),
    "state": read["command"]["state"],
    "pid": os.getpid(),
    "module_file": str(Path(iqs_scan.__file__).resolve()),
}))
"""


# ---------------------------------------------------------------------------
# Clean-install environment
# ---------------------------------------------------------------------------

def _child_env(**overrides: str) -> dict[str, str]:
    """Return a sanitised child environment whose PYTHONPATH is *explicitly* empty."""
    environment = {
        key: value for key, value in os.environ.items() if key.upper() in _PASS_ENV
    }
    environment.update(
        PYTHONPATH="",
        PYTHONUTF8="1",
        PYTHONIOENCODING="utf-8",
        PYTHONDONTWRITEBYTECODE="1",
        PYTHONNOUSERSITE="1",
        PIP_NO_INDEX="1",
        PIP_DISABLE_PIP_VERSION_CHECK="1",
    )
    environment.update({key: str(value) for key, value in overrides.items()})
    return environment


def _assert_sanitised_env(env: dict[str, str]) -> None:
    """The child environment must be free of repo routing and of IQS overrides."""
    assert env["PYTHONPATH"] == "", "the child must not inherit the repo via PYTHONPATH"
    assert env["PYTHONDONTWRITEBYTECODE"] == "1"
    assert env["PYTHONNOUSERSITE"] == "1"
    leaked = sorted(key for key in env if key.upper().startswith("IQS_"))
    assert leaked == [], f"the child inherited IQS routing keys: {leaked}"


def _run(argv, *, cwd, env, timeout: float = 300.0):
    """Cross a real process boundary; ``cwd``/``env`` are always explicit."""
    return support.run_cli([str(part) for part in argv], cwd=cwd, env=env, timeout=timeout)


def _ok(result, *, context: str):
    assert result.returncode == 0, (
        f"{context} exited {result.returncode}\n{support.stderr_text(result)[-1500:]}"
    )
    return result


def _json_stdout(result) -> dict:
    return json.loads(result.stdout.decode("utf-8"))


def _copy_wheel_source(source: Path, destination: Path) -> None:
    """Copy exactly the build inputs; the worktree itself is never written to."""
    shutil.copy2(source / "pyproject.toml", destination / "pyproject.toml")
    shutil.copytree(
        source / "schemas", destination / "schemas",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )
    shutil.copytree(
        source / "scripts/iqs_scan", destination / "scripts/iqs_scan",
        ignore=shutil.ignore_patterns("__pycache__", "*.pyc"),
    )


def _mirror_workbench_extra(venv_python: Path, scratch: Path, env: dict[str, str]) -> None:
    """Mirror the host's workbench-extra distributions into the clean venv."""
    located = _ok(
        _run([venv_python, "-I", "-B", "-c",
              "import json, sysconfig; print(json.dumps(sysconfig.get_paths()['purelib']))"],
             cwd=scratch, env=env),
        context="venv purelib probe",
    )
    venv_site = Path(_json_stdout(located))
    host_site = Path(sysconfig.get_paths()["purelib"])
    assert venv_site != host_site, "the clean venv must not share the host site-packages"
    for name in _EXTRA_PACKAGES:
        try:
            distribution = importlib.metadata.distribution(name)
        except importlib.metadata.PackageNotFoundError as error:
            raise AssertionError(f"host interpreter lacks {name}") from error
        for file in distribution.files or []:
            source = Path(distribution.locate_file(file))
            if not source.is_file() or "__pycache__" in source.parts:
                continue
            target = venv_site / source.relative_to(host_site)
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, target)
    # Importing -- not merely reading metadata -- is the point: a mirror that
    # copies `referencing` but forgets its Python<3.13 typing_extensions shim
    # installs cleanly yet explodes with `TypeVar(default=...)` on first import.
    verified = _ok(
        _run([venv_python, "-I", "-B", "-c",
              "import importlib.metadata, json, jsonschema, referencing, referencing.typing; "
              "print(json.dumps({'jsonschema': importlib.metadata.version('jsonschema'), "
              "'referencing': importlib.metadata.version('referencing'), "
              "'typing_extensions': importlib.metadata.version('typing_extensions')}))"],
             cwd=scratch, env=env),
        context="workbench extra import",
    )
    facts = _json_stdout(verified)
    assert facts["jsonschema"] and facts["referencing"], facts
    assert facts["typing_extensions"], facts


@pytest.fixture(scope="module")
def install(tmp_path_factory) -> dict:
    """Build the real wheel once and install it into a brand-new offline venv."""
    owned = tmp_path_factory.mktemp("iqs-d7")
    with tempfile.TemporaryDirectory(
        prefix="d7-", dir=owned, ignore_cleanup_errors=True,
    ) as scratch_name:
        scratch = Path(scratch_name)
        env = _child_env()
        source = scratch / "source"
        source.mkdir()
        _copy_wheel_source(WORKTREE, source)
        dist = scratch / "dist"
        dist.mkdir()
        _ok(
            _run([sys.executable, "-m", "pip", "wheel", "--no-index", "--no-deps",
                  "--no-build-isolation", "--wheel-dir", dist, source],
                 cwd=scratch, env=env),
            context="offline wheel build",
        )
        wheels = sorted(dist.glob("iqs_scan-*.whl"))
        assert len(wheels) == 1, f"expected one wheel, got {wheels}"
        venv = scratch / "venv"
        _ok(_run([sys.executable, "-m", "venv", venv], cwd=scratch, env=env),
            context="clean venv creation")
        bin_dir = venv / ("Scripts" if WINDOWS else "bin")
        venv_python = bin_dir / ("python.exe" if WINDOWS else "python")
        assert venv_python.is_file(), f"venv interpreter missing: {venv_python}"
        _ok(
            _run([venv_python, "-m", "pip", "install", "--no-index", "--no-deps",
                  "--quiet", wheels[0]], cwd=scratch, env=env),
            context="offline wheel install",
        )
        _mirror_workbench_extra(venv_python, scratch, env)
        empty_cwd = scratch / "empty-cwd"
        empty_cwd.mkdir()
        yield {
            "scratch": scratch,
            "venv": venv,
            "venv_python": venv_python,
            "bin_dir": bin_dir,
            "wheel": wheels[0],
            "empty_cwd": empty_cwd,
        }


# ---------------------------------------------------------------------------
# Small shared helpers
# ---------------------------------------------------------------------------

def _project_scripts() -> dict[str, str]:
    document = tomllib.loads((WORKTREE / "pyproject.toml").read_text(encoding="utf-8"))
    return dict(document["project"]["scripts"])


def _console(install: dict, name: str) -> Path:
    bin_dir = Path(install["bin_dir"])
    return bin_dir / ((name + ".exe") if WINDOWS else name)


def _assert_launcher_targets_venv(console: Path, venv_python: Path) -> None:
    """The generated launcher embeds its interpreter; it must be *this* venv's."""
    blob = console.read_bytes().decode("utf-8", errors="replace")
    assert str(venv_python) in blob, f"{console.name} does not embed {venv_python}"


def _probe_interpreter(install: dict, env: dict[str, str], *, isolated: bool) -> dict:
    """Run the isolation probe in the venv interpreter and return its facts."""
    argv = [install["venv_python"], "-B"]
    if isolated:
        argv.append("-I")
    argv.extend(["-c", ISOLATION_PROBE, str(WORKTREE)])
    label = "isolated" if isolated else "sanitised"
    result = _ok(
        _run(argv, cwd=install["empty_cwd"], env=env),
        context=f"{label} interpreter probe",
    )
    return _json_stdout(result)


def _observation_document() -> dict:
    """A synthetic observation bound to the packaged IQS_01 clock policy."""
    catalog, bindings = load_observation_clock_policies()
    entry, binding = catalog["IQS_01"], bindings["IQS_01"]
    return {
        "observation_id": "OBS_D7", "entity_id": "ENT_D7", "identity_revision": 1,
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


def _write_cli_fixtures(base: Path) -> dict[str, Path]:
    """Write every synthetic input the five installed commands consume."""
    data_root = base / "data"
    data_root.mkdir(parents=True, exist_ok=True)
    return {
        "data": data_root,
        "ui": support.write_ui_root(base / "ui"),
        "observation": support.write_json(base / "observation.json", _observation_document()),
        "query": support.write_json(base / "query.json", {}),
        "questions": support.write_json(base / "questions.json", {"questions": list(_QUESTIONS)}),
        "snapshot": base / "snapshot.json",
        "thin_out": base / "thin-out",
    }


def _execute_project_scripts(
    install: dict, fixtures: dict[str, Path], env: dict[str, str],
) -> dict:
    """Really run all five installed console scripts from the empty cwd."""
    empty_cwd = Path(install["empty_cwd"])
    venv_python = Path(install["venv_python"])
    commands = {
        "iqs-temporal-assess": [
            _console(install, "iqs-temporal-assess"),
            "--input", fixtures["observation"], "--now", "2026-11-01T12:00:00Z",
        ],
        "iqs-query": [
            _console(install, "iqs-query"),
            "--input", fixtures["query"], "--operation", "facts-capabilities",
        ],
        "iqs-snapshot": [
            _console(install, "iqs-snapshot"),
            "--plan", "--data-root", fixtures["data"], "--output", fixtures["snapshot"],
        ],
        "iqs-thin-scan": [
            _console(install, "iqs-thin-scan"),
            "--dry-run", "--company", THIN_COMPANY, "--out", fixtures["thin_out"],
            "--questions", fixtures["questions"],
        ],
        "iqs-workbench": [
            _console(install, "iqs-workbench"),
            "--plan", "--ui-root", fixtures["ui"], "--data-root", fixtures["data"],
        ],
    }
    results = {}
    for name, argv in commands.items():
        console = Path(argv[0])
        assert console.is_file(), f"{name} console script missing: {console}"
        _assert_launcher_targets_venv(console, venv_python)
        results[name] = _ok(
            _run(argv, cwd=empty_cwd, env=env), context=name,
        )
    return results


def _worktree_bytecode() -> set[str]:
    """Collect every bytecode artefact inside the worktree (never in .git)."""
    skipped = {".git", ".pytest_cache", "runs", ".codegraph", "node_modules"}
    found: set[str] = set()
    for base, dirnames, filenames in os.walk(WORKTREE):
        dirnames[:] = sorted(name for name in dirnames if name not in skipped)
        for name in dirnames:
            if name == "__pycache__":
                found.add((Path(base) / name).relative_to(WORKTREE).as_posix())
        for name in filenames:
            if name.endswith((".pyc", ".pyo")):
                found.add((Path(base) / name).relative_to(WORKTREE).as_posix())
    return found


def _state_snapshot(root: Path) -> dict[str, str]:
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


# ---------------------------------------------------------------------------
# Requirement 1: the wheel itself, and its offline extra
# ---------------------------------------------------------------------------

@pytest.mark.e2e_offline
def test_clean_wheel_contains_the_expected_modules_and_the_workbench_extra_imports(install):
    """A wheel missing a module or the extra cannot be a clean install."""
    with zipfile.ZipFile(install["wheel"]) as archive:
        names = set(archive.namelist())
        entry_point_names = [
            name for name in names if name.endswith(".dist-info/entry_points.txt")
        ]
        assert len(entry_point_names) == 1, entry_point_names
        entry_points = archive.read(entry_point_names[0]).decode("utf-8")

    missing = sorted(set(_EXPECTED_WHEEL_MEMBERS) - names)
    assert missing == [], f"the wheel is missing runnable modules: {missing}"
    assert not [name for name in names if name.startswith("tests/")], (
        "the published wheel must not ship the test suite")
    scripts = _project_scripts()
    assert len(scripts) == 5, scripts
    for name, specifier in sorted(scripts.items()):
        assert f"{name} = {specifier}" in entry_points, (name, entry_points)

    env = _child_env()
    probe = _ok(
        _run([install["venv_python"], "-I", "-B", "-c", EXTRA_IMPORT_PROBE],
             cwd=install["empty_cwd"], env=env),
        context="workbench extra import probe",
    )
    facts = _json_stdout(probe)
    assert facts["jsonschema"] and facts["referencing"], facts
    assert facts["typing_extensions"], "the typing_extensions shim must be present"
    purelib = Path(facts["purelib"])
    assert purelib.is_relative_to(Path(install["venv"])), purelib
    for key in ("iqs_scan_file", "jsonschema_file", "referencing_file"):
        assert Path(facts[key]).is_relative_to(purelib), (key, facts[key])


# ---------------------------------------------------------------------------
# Requirement 2a: the interpreter is really blind to the repo
# ---------------------------------------------------------------------------

@pytest.mark.e2e_offline
def test_isolated_interpreter_from_the_empty_cwd_cannot_import_the_repo(install):
    """``PYTHONPATH`` is empty and the repo is genuinely unimportable."""
    env = _child_env()
    _assert_sanitised_env(env)
    empty_cwd = Path(install["empty_cwd"])
    assert empty_cwd.is_dir() and list(empty_cwd.iterdir()) == []

    venv_python = Path(install["venv_python"]).resolve()
    for isolated in (True, False):
        facts = _probe_interpreter(install, env, isolated=isolated)
        assert Path(facts["executable"]) == venv_python, facts
        assert facts["cwd"] == os.path.normcase(str(empty_cwd.resolve())), facts
        assert facts["repo_on_path"] is False, facts["sys_path"]
        assert facts["module_inside_repo"] is False, facts["module_file"]
        assert Path(facts["module_file"]).is_relative_to(Path(facts["prefix"])), facts

    # Positive control: the very same probe must *detect* the repo when it is
    # put back on PYTHONPATH, otherwise the assertions above prove nothing.
    polluted = _child_env(PYTHONPATH=str(WORKTREE / "scripts"))
    assert polluted["PYTHONPATH"] == str(WORKTREE / "scripts")
    control = _probe_interpreter(install, polluted, isolated=False)
    assert control["repo_on_path"] is True, control["sys_path"]
    assert control["module_inside_repo"] is True, control["module_file"]


# ---------------------------------------------------------------------------
# Requirement 2b: all five console scripts really execute
# ---------------------------------------------------------------------------

@pytest.mark.e2e_offline
def test_all_five_console_scripts_run_from_an_empty_cwd(install, tmp_path):
    """No command may be accepted because of ``.is_file()``; each must exit 0."""
    scripts = _project_scripts()
    assert sorted(scripts) == [
        "iqs-query", "iqs-snapshot", "iqs-temporal-assess", "iqs-thin-scan", "iqs-workbench",
    ]
    env = _child_env()
    _assert_sanitised_env(env)
    empty_cwd = Path(install["empty_cwd"])
    assert list(empty_cwd.iterdir()) == []
    for isolated in (True, False):
        facts = _probe_interpreter(install, env, isolated=isolated)
        assert facts["repo_on_path"] is False, facts["sys_path"]

    fixtures = _write_cli_fixtures(tmp_path)
    results = _execute_project_scripts(install, fixtures, env)
    assert set(results) == set(scripts), "some [project.scripts] entry never ran"

    temporal = support.machine_stdout(results["iqs-temporal-assess"],
                                      context="iqs-temporal-assess")
    assert isinstance(temporal["decision"], str) and temporal["decision"], temporal
    assert "clock_assessments" in temporal, temporal

    query = support.machine_stdout(results["iqs-query"], context="iqs-query")
    assert isinstance(query, dict) and query, query
    assert query["operation"] == "facts-capabilities", query
    assert query["status"] == "validated", query
    assert isinstance(query["result"], dict) and query["result"], query

    snapshot = support.machine_stdout(results["iqs-snapshot"], context="iqs-snapshot")
    assert snapshot["reads_owner"] is False, snapshot
    assert snapshot["writes"] is False, snapshot

    thin = support.machine_stdout(results["iqs-thin-scan"], context="iqs-thin-scan")
    assert thin["company"] == THIN_COMPANY, thin
    assert thin["questions"] == len(_QUESTIONS), thin
    assert (fixtures["thin_out"] / "answers.json").is_file()

    workbench = support.machine_stdout(results["iqs-workbench"], context="iqs-workbench")
    assert workbench["listener"] is False, workbench
    assert workbench["writes"] is False, workbench
    assert workbench["owner_reads"] is False, workbench


# ---------------------------------------------------------------------------
# Requirement 3: the isolated main chain carries real data
# ---------------------------------------------------------------------------

@pytest.mark.e2e_offline
def test_installed_chain_feeds_thin_scan_answers_into_the_installed_scan_summary(install,
                                                                                tmp_path):
    """Step 1 writes answers.json; step 2 consumes it through the wheel."""
    env = _child_env()
    _assert_sanitised_env(env)
    empty_cwd = Path(install["empty_cwd"])
    questions_path = support.write_json(
        tmp_path / "questions.json", {"questions": list(_QUESTIONS)},
    )
    out_dir = tmp_path / "chain-run"

    thin = _ok(
        _run([_console(install, "iqs-thin-scan"), "--dry-run", "--company", THIN_COMPANY,
              "--out", out_dir, "--questions", questions_path],
             cwd=empty_cwd, env=env),
        context="iqs-thin-scan chain step",
    )
    thin_report = support.machine_stdout(thin, context="iqs-thin-scan chain step")
    assert thin_report["company"] == THIN_COMPANY, thin_report
    assert thin_report["questions"] == len(_QUESTIONS), thin_report
    answers_path = out_dir / "answers.json"
    assert answers_path.is_file(), "step 1 must persist answers.json"
    written = json.loads(answers_path.read_text(encoding="utf-8"))
    assert [answer["question_id"] for answer in written["answers"]] == [
        question["id"] for question in _QUESTIONS
    ]
    assert written["draft"] is True and written["verified"] is False

    consumed = _ok(
        _run([install["venv_python"], "-I", "-B", "-c", CONSUME_PROGRAM, out_dir],
             cwd=empty_cwd, env=env),
        context="installed scan_summary step",
    )
    report = _json_stdout(consumed)
    assert report["questions"] == len(_QUESTIONS) == thin_report["questions"], report
    assert sorted(report["ids"]) == sorted(question["id"] for question in _QUESTIONS), report
    assert report["company"] == THIN_COMPANY, report
    assert report["scored"] == 0 and report["insufficient"] == len(_QUESTIONS), report
    assert report["statuses"] == ["insufficient_evidence"], report
    assert Path(report["module_file"]).is_relative_to(Path(report["prefix"])), report


# ---------------------------------------------------------------------------
# Requirement 4: cold recovery from the installed wheel
# ---------------------------------------------------------------------------

@pytest.mark.e2e_offline
def test_installed_cold_recovery_replays_a_persisted_command_with_zero_redispatch(install,
                                                                                  tmp_path):
    """Stage A persists, ends; stage B is a brand-new interpreter, zero dispatch."""
    env = _child_env()
    _assert_sanitised_env(env)
    empty_cwd = Path(install["empty_cwd"])
    venv_python = Path(install["venv_python"])
    state_root = tmp_path / "owner-jobs-state"

    stage_a = _ok(
        _run([venv_python, "-I", "-B", "-c", STAGE_A_PROGRAM, state_root,
              json.dumps(COMMAND_RECORD)], cwd=empty_cwd, env=env),
        context="cold recovery stage A",
    )
    bound = _json_stdout(stage_a)
    assert bound["bound"] == COMMAND_ID, bound
    assert Path(bound["module_file"]).is_relative_to(Path(install["venv"])), bound
    assert (state_root / "commands").is_dir(), "stage A must persist the command"
    assert (state_root / "idempotency").is_dir(), "stage A must persist the idempotency key"
    before = _state_snapshot(state_root)
    assert before, "stage A must leave durable state behind"

    stage_b = _ok(
        _run([venv_python, "-I", "-B", "-c", STAGE_B_PROGRAM, state_root,
              json.dumps({"command_request": COMMAND_REQUEST}), RUN_ID],
             cwd=empty_cwd, env=env),
        context="cold recovery stage B",
    )
    report = _json_stdout(stage_b)
    assert report["command_id"] == COMMAND_ID, report
    assert report["owner_job_id"] == RUN_ID, report
    assert report["redispatch_count"] == 0, "cold recovery must not redispatch"
    assert report["state"] == "submitted", report
    assert report["pid"] != bound["pid"], "stage B must be a brand-new interpreter"
    assert Path(report["module_file"]).is_relative_to(Path(install["venv"])), report
    assert _state_snapshot(state_root) == before, (
        "cold recovery must replay the durable record without rewriting it")


# ---------------------------------------------------------------------------
# Requirement 5: no home writes, no worktree bytecode
# ---------------------------------------------------------------------------

@pytest.mark.e2e_offline
def test_installed_runs_write_nothing_into_the_home_directory_or_the_worktree(install,
                                                                             tmp_path):
    """The clean install must not touch the profile or pollute the checkout."""
    env = _child_env()
    _assert_sanitised_env(env)
    fixtures = _write_cli_fixtures(tmp_path)
    before_home = support.home_entry_snapshot()
    before_bytecode = _worktree_bytecode()

    results = _execute_project_scripts(install, fixtures, env)
    for name, result in sorted(results.items()):
        support.machine_stdout(result, context=name)
    assert (fixtures["thin_out"] / "answers.json").is_file()

    after_home = support.home_entry_snapshot()
    assert support.changed_home_entries(before_home, after_home) == [], (
        "the installed wheel wrote into Path.home()")
    new_bytecode = sorted(_worktree_bytecode() - before_bytecode)
    assert new_bytecode == [], (
        f"installed child runs wrote bytecode into the worktree: {new_bytecode}")
