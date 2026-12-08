"""P5-06 D6: native Windows path, console, sharing and atomic-replace semantics.

Every assertion here crosses a real process, file-system or loopback boundary:

* the official CLI entrypoints run as their own windowless OS processes;
* the console-window monitor watches the real Toolhelp32 process tree;
* the rotation race runs two independent ``RotatingJsonlWriter`` processes;
* the sharing/atomic-replace probes import the product modules in a fresh
  interpreter, and the open handles belong to the pytest process or to a real
  worker process, never to a patched in-process double.

Both supported platforms must pass. The tests branch on ``support.WINDOWS`` only
where the operating system genuinely differs (error numbers, sharing violations,
console ownership); the POSIX branch asserts the real POSIX behaviour instead of
being a no-op. No test is skipped, conditionally deselected or restricted to one
platform by a marker.
"""
from __future__ import annotations

import ctypes
import errno
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import e2e_p5_support as support
import pytest

from tools.anti_trick_gate_spec.fixtures import (
    assert_no_new_console_windows,
    run_multiprocess_rotation_race,
)

#: Interpreter that runs the helper probes; the pytest interpreter, i.e. the venv.
PYTHON = sys.executable
#: Generous ceiling for one CLI/helper start-up on a loaded Windows runner.
PROCESS_TIMEOUT_SECONDS = 120.0
#: Long-path stress target for the leaf file, chosen so ``< 260`` still holds and
#: the SQLite/config siblings of the work root stay valid on legacy Win32 paths.
STRESSED_LEAF_TARGET = 235
#: A payload whose replace destination is one real directory.
ORIGINAL_PAYLOAD = b'{"state":"original"}\n'
NEW_PAYLOAD = b'{"state":"new"}\n'
#: Real reader handles are held for this long so the bounded retry loop is entered.
READER_HOLD_SECONDS = 0.15
RETRY_MAX_ATTEMPTS = 80
RETRY_DELAY_SECONDS = 0.02
#: Win32 access bits used to hold a real read handle without FILE_SHARE_DELETE.
GENERIC_READ = 0x80000000
FILE_SHARE_READ = 0x00000001
OPEN_EXISTING = 3
FILE_FLAG_BACKUP_SEMANTICS = 0x02000000


# ---------------------------------------------------------------------------
# Real helper scripts (written to tmp_path and executed by a fresh interpreter)
# ---------------------------------------------------------------------------

_DIRECTORY_REFUSAL_HELPER = '''\
"""Refuse a directory publish once, then prove a symlink to it is not followed."""
import json
import stat
import sys
import time
from pathlib import Path

import iqs_scan.foundation.json_io as json_io
from iqs_scan.foundation.json_io import physical_path, replace_after_readers_close

work = Path(sys.argv[1])
directory = Path(sys.argv[2])
link = None if sys.argv[3] == "-" else Path(sys.argv[3])
original = (directory / "payload.json").read_bytes()
real_os = json_io.os
attempts = {"count": 0}


class _CountingOs:
    """Count the real os.replace calls the publisher issues, then delegate."""

    def __getattr__(self, name):
        return getattr(real_os, name)

    def replace(self, source, destination):
        attempts["count"] += 1
        return real_os.replace(source, destination)


json_io.os = _CountingOs()
staging = work / "staging.json.tmp"
staging.write_bytes(b"refused\\n")
started = time.monotonic()
refusal = {"raised": False}
try:
    replace_after_readers_close(staging, directory)
except OSError as error:
    refusal = {
        "raised": True,
        "type": type(error).__name__,
        "errno": error.errno,
        "winerror": getattr(error, "winerror", None),
        "filename": getattr(error, "filename", None),
        "filename2": getattr(error, "filename2", None),
        "message": str(error),
    }
elapsed_ms = round((time.monotonic() - started) * 1000.0, 1)
# The directory refusal is measured on its own: the optional symlink probe
# below issues a second publish and must not inflate this count.
directory_attempts = attempts["count"]
link_payload = {"supported": link is not None}
if link is not None:
    link_payload["is_link"] = stat.S_ISLNK(real_os.lstat(link).st_mode)
    link_payload["code_sees_directory"] = json_io._is_existing_directory(link)
    staging_link = work / "staging-link.json.tmp"
    staging_link.write_bytes(b"through-link\\n")
    try:
        replace_after_readers_close(staging_link, link)
        link_payload["replaced"] = True
    except OSError as error:
        link_payload["replaced"] = False
        link_payload["errno"] = error.errno
        link_payload["winerror"] = getattr(error, "winerror", None)
    link_payload["directory_payload_unchanged"] = (directory / "payload.json").read_bytes() == original
    link_payload["still_a_link"] = stat.S_ISLNK(real_os.lstat(link).st_mode) if link.exists() else False
    link_payload["bytes"] = None if link_payload["still_a_link"] else link.read_bytes().decode("utf-8")
json_io.os = real_os
link_attempts = attempts["count"] - directory_attempts
print(json.dumps({
    "refusal": refusal,
    "attempts": directory_attempts,
    "link_attempts": link_attempts,
    "elapsed_ms": elapsed_ms,
    "physical": str(physical_path(directory)),
    "lstat_is_directory": stat.S_ISDIR(real_os.lstat(directory).st_mode),
    "lstat_is_link": stat.S_ISLNK(real_os.lstat(directory).st_mode),
    "code_sees_directory": json_io._is_existing_directory(directory),
    "staging_left": staging.exists(),
    "link": link_payload,
}))
'''

_REPLACE_UNDER_READER_HELPER = '''\
"""Publish onto a path that a different process holds open, and report each attempt."""
import json
import sys
from pathlib import Path

import iqs_scan.foundation.json_io as json_io
from iqs_scan.foundation.json_io import replace_after_readers_close

staging = Path(sys.argv[1])
target = Path(sys.argv[2])
marker = Path(sys.argv[3])
max_attempts = int(sys.argv[4])
delay = float(sys.argv[5])
real_os = json_io.os
attempts = {"count": 0}
failures = []


class _CountingOs:
    """Record every failed os.replace attempt, then delegate to the real call."""

    def __getattr__(self, name):
        return getattr(real_os, name)

    def replace(self, source, destination):
        attempts["count"] += 1
        try:
            return real_os.replace(source, destination)
        except OSError as error:
            failures.append({"errno": error.errno, "winerror": getattr(error, "winerror", None)})
            raise


json_io.os = _CountingOs()
# Tell the test the retry loop is about to start, so the reader can stay open
# for at least one real sharing conflict.
marker.write_bytes(b"ready\\n")
outcome = {"raised": False}
try:
    replace_after_readers_close(staging, target, max_attempts=max_attempts, delays=(delay,))
except OSError as error:
    outcome = {
        "raised": True,
        "type": type(error).__name__,
        "errno": error.errno,
        "winerror": getattr(error, "winerror", None),
    }
json_io.os = real_os
print(json.dumps({
    "outcome": outcome,
    "attempts": attempts["count"],
    "failures": failures,
    "target_bytes": target.read_bytes().decode("utf-8"),
    "leftover_temp_files": sorted(p.name for p in target.parent.iterdir() if p.name.endswith(".tmp")),
}))
'''

_MASKED_CLEANUP_HELPER = '''\
"""Fail the publish and the staging cleanup, then report which error escaped."""
import json
import os
import stat
import sys
from contextlib import suppress
from pathlib import Path

from iqs_scan.foundation.json_io import atomic_write_bytes, replace_after_readers_close

work = Path(sys.argv[1])
category = sys.argv[2]
staging = work / "publish.json.tmp"
directory = work / "target-dir"
original = (directory / "payload.json").read_bytes()
control_staging = work / "control.json.tmp"
control_target = work / "control.json"


def describe(error):
    return {
        "raised": True,
        "type": type(error).__name__,
        "errno": error.errno,
        "winerror": getattr(error, "winerror", None),
        "filename": getattr(error, "filename", None),
        "filename2": getattr(error, "filename2", None),
        "message": str(error),
    }


def restore_permissions():
    with suppress(OSError):
        os.chmod(work, 0o700)
    for leftover in list(work.glob("*.tmp")) + [staging]:
        with suppress(OSError):
            os.chmod(leftover, stat.S_IWRITE | stat.S_IREAD)


try:
    if category == "windows":
        # The staging file becomes undeletable, so the suppressed cleanup raises.
        os.chmod(staging, stat.S_IREAD)
    else:
        # The directory loses write permission, so the rename and the unlink fail.
        os.chmod(work, 0o500)
    primary = {"raised": False}
    try:
        try:
            replace_after_readers_close(staging, directory)
        finally:
            with suppress(OSError):
                staging.unlink(missing_ok=True)
    except OSError as error:
        primary = describe(error)
    suppressed_left_staging = staging.exists()
    cleanup = {"raised": False}
    try:
        staging.unlink()
    except OSError as error:
        cleanup = describe(error)
finally:
    restore_permissions()

# Control: the same read-only staging file renamed onto a regular file succeeds,
# so the WinError 5 refusal cannot be blamed on the staging file's attributes.
control_staging.write_bytes(b"control-new\\n")
control_target.write_bytes(b"control-old\\n")
if category == "windows":
    os.chmod(control_staging, stat.S_IREAD)
control = {"raised": False}
try:
    replace_after_readers_close(control_staging, control_target)
except OSError as error:
    control = describe(error)
restore_permissions()

# The product's own atomic publish must surface the primary error as well.
product = {"raised": False}
try:
    atomic_write_bytes(directory, b"published\\n")
except OSError as error:
    product = describe(error)
print(json.dumps({
    "primary": primary,
    "cleanup": cleanup,
    "control": {"raised": control.get("raised", False), "bytes": control_target.read_bytes().decode("utf-8")},
    "product": product,
    "suppressed_left_staging": suppressed_left_staging,
    "directory_is_directory": directory.is_dir(),
    "original_preserved": (directory / "payload.json").read_bytes() == original,
    "staging_exists": staging.exists(),
    "temp_files": sorted(p.name for p in work.iterdir() if p.name.endswith(".tmp")),
}))
'''


def _write_helper(directory: Path, name: str, source: str) -> Path:
    """Write one real helper script with LF endings into the test's temp tree."""
    path = directory / name
    path.write_text(source, encoding="utf-8", newline="\n")
    return path


def _run_helper(script: Path, args: list[str], *, cwd: Path) -> dict[str, object]:
    """Run a helper in a fresh interpreter and parse its single JSON line."""
    completed = support.run_cli(
        [PYTHON, "-B", "-X", "utf8", str(script), *args],
        cwd=cwd,
        timeout=PROCESS_TIMEOUT_SECONDS,
    )
    assert completed.returncode == 0, support.stderr_text(completed)[-2000:]
    return support.machine_stdout(completed, context=script.name)


def _stressed_work_root(base: Path) -> Path:
    """Create a real work root whose leaf file path exceeds 180 chars but stays < 260.

    The two padding segments are sized from the real ``tmp_path`` length so the
    leaf file is near :data:`STRESSED_LEAF_TARGET` on both platforms; the names
    contain ``#``, a literal ``%TEMP%`` and spaces, which must all stay literal.
    """
    fixed = base / "wt #1" / "100% coverage"
    tail = "data/out/answers.json"
    reserved = len(str(fixed)) + 3 + len(tail)
    budget = max(24, STRESSED_LEAF_TARGET - reserved)
    first = max(8, budget // 2)
    second = max(8, budget - first)
    suffix = "b" * max(0, second - len("%TEMP%")) + "%TEMP%"
    root = fixed / ("a" * first) / suffix
    root.mkdir(parents=True)
    return root


def _open_reader(path: Path, *, as_directory: bool = False):
    """Hold one real read handle (no FILE_SHARE_DELETE) on a file or directory."""
    if support.WINDOWS:
        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.CreateFileW.argtypes = [
            ctypes.c_wchar_p, ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p,
            ctypes.c_uint32, ctypes.c_uint32, ctypes.c_void_p,
        ]
        kernel32.CreateFileW.restype = ctypes.c_void_p
        kernel32.CloseHandle.argtypes = [ctypes.c_void_p]
        kernel32.CloseHandle.restype = ctypes.c_int
        flags = FILE_FLAG_BACKUP_SEMANTICS if as_directory else 0
        handle = kernel32.CreateFileW(
            str(path), GENERIC_READ, FILE_SHARE_READ, None, OPEN_EXISTING, flags, None,
        )
        invalid = ctypes.c_void_p(-1).value
        assert handle and handle != invalid, (
            f"cannot hold a real read handle on {path}: winerror={ctypes.get_last_error()}"
        )
        return ("win32", kernel32, handle)
    return ("posix", None, os.open(str(path), os.O_RDONLY))


def _close_reader(token) -> None:
    kind, kernel32, handle = token
    if kind == "win32":
        assert kernel32 is not None
        kernel32.CloseHandle(handle)
    else:
        os.close(handle)


def _questions_catalog(directory: Path) -> Path:
    """Write one synthetic question so the dry-run scan needs no external input."""
    return support.write_json(directory / "questions.json", {
        "schema_version": "1.0.0",
        "identity": {"package_id": "p5-d6-synthetic", "as_of": "2026-12-01"},
        "questions": [{"id": "q1", "question": "Revenue trend?", "module_id": "p5"}],
    })


# ---------------------------------------------------------------------------
# 1. Zero new visible console windows across a real product subprocess batch
# ---------------------------------------------------------------------------

@pytest.mark.e2e_offline
def test_zero_new_visible_console_windows_for_real_product_subprocesses(tmp_path):
    """The ``iqs-snapshot`` and ``iqs-thin-scan`` console targets plus a real listener stay windowless."""
    data_root = tmp_path / "data"
    data_root.mkdir()
    ui_root = support.write_ui_root(tmp_path / "ui")
    support.write_config(data_root, state_root=tmp_path / "state")
    questions = _questions_catalog(tmp_path)
    scan_out = tmp_path / "scan-out"
    plan_out = tmp_path / "plan.json"
    specifiers = support.entrypoint_specifiers()
    assert {"iqs-snapshot", "iqs-thin-scan"} <= set(specifiers)

    def _run_batch() -> dict[str, object]:
        # The exact ``[project.scripts]`` callables behind the console wrappers:
        # ``iqs-snapshot`` and ``iqs-thin-scan`` (installed_main for the latter).
        snapshot = support.run_entrypoint(
            specifiers["iqs-snapshot"],
            args=["--data-root", support.ROOT, "--output", str(plan_out), "--plan"],
            timeout=PROCESS_TIMEOUT_SECONDS,
        )
        scan = support.run_entrypoint(
            specifiers["iqs-thin-scan"],
            args=[
                "--company", "P5 Console Co",
                "--questions", str(questions),
                "--data-root", str(data_root),
                "--out", str(scan_out),
                "--dry-run",
            ],
            timeout=PROCESS_TIMEOUT_SECONDS,
        )
        with support.WorkbenchServer(
            data_root=data_root,
            ui_root=ui_root,
            port=0,
            stderr_path=tmp_path / "workbench.err",
        ) as server:
            server_pid = server.process.pid
            root_status, _root_headers, root_body = support.http_get(server.url)
            snapshot_status, _snapshot_headers, snapshot_body = support.http_get(
                server.url + "generated/snapshot.json",
            )
            return {
                "snapshot": snapshot,
                "scan": scan,
                "server_pid": server_pid,
                "root_status": root_status,
                "root_body": root_body,
                "snapshot_status": snapshot_status,
                "snapshot_body": snapshot_body,
            }

    monitor = assert_no_new_console_windows(_run_batch)
    assert monitor["new_visible_windows"] == 0
    if support.WINDOWS:
        assert monitor["checked"] is True
        assert monitor["platform"] == "win32"
        assert monitor["polls"] >= 1
    else:
        assert monitor["checked"] is False
        assert monitor["platform"] != "win32"

    batch = monitor["result"]
    assert isinstance(batch, dict)

    snapshot = batch["snapshot"]
    assert snapshot.returncode == 0, support.stderr_text(snapshot)[-2000:]
    plan = support.machine_stdout(snapshot, context="workbench-snapshot-plan")
    assert plan["output"] == str(plan_out)
    assert plan["writes"] is False
    assert plan["model_calls"] is False
    assert not plan_out.exists()

    scan = batch["scan"]
    assert scan.returncode == 0, support.stderr_text(scan)[-2000:]
    summary = support.machine_stdout(scan, context="thin-scan-dry-run")
    assert summary["company"] == "P5 Console Co"
    assert summary["questions"] == 1
    assert summary["searches"] == 0
    assert summary["calls"] == 0
    assert summary["out"] == str(scan_out)
    assert (scan_out / "answers.json").is_file()
    assert (scan_out / "index.html").is_file()

    assert batch["server_pid"] != os.getpid()
    assert batch["root_status"] == 200
    assert b"iqs-p5" in batch["root_body"]
    assert batch["snapshot_status"] == 200
    document = json.loads(batch["snapshot_body"].decode("utf-8"))
    assert document["protocol"].startswith("iqs.workbench-snapshot/")


# ---------------------------------------------------------------------------
# 2. '#' '%' and long path components stay literal for real CLI runs
# ---------------------------------------------------------------------------

@pytest.mark.e2e_offline
def test_hash_percent_and_long_paths_stay_literal_for_a_real_cli(tmp_path):
    """A real work root with '#', a literal '%TEMP%' and ~235-char leaves works."""
    root = _stressed_work_root(tmp_path)
    data_root = root / "data"
    ui_root = support.write_ui_root(root / "ui")
    support.write_config(data_root, state_root=root / "state")
    out_dir = data_root / "out"
    leaf = out_dir / "answers.json"
    questions = _questions_catalog(root)

    # The whole point of this test: a genuinely long, genuinely decorated path.
    assert 180 < len(str(leaf)) < 260
    assert "#" in str(root)
    assert "%TEMP%" in str(root)
    assert root.is_dir()
    assert (ui_root / "src" / "app" / "index.html").is_file()
    assert (data_root / "config" / "dashboard.local.json").is_file()

    plan_run = support.run_cli(
        "open_dashboard.py",
        args=["--plan", "--data-root", str(data_root), "--ui-root", str(ui_root)],
        cwd=root,
        timeout=PROCESS_TIMEOUT_SECONDS,
    )
    assert plan_run.returncode == 0, support.stderr_text(plan_run)[-2000:]
    plan = support.machine_stdout(plan_run, context="dashboard-plan-under-stressed-cwd")
    assert plan["data_root"] == str(data_root)
    assert plan["ui_static_root"] == str(ui_root / "src" / "app")
    assert plan["snapshot_path"] == str(root / "state" / "workbench" / "snapshot.json")
    assert plan["listener"] is False
    assert plan["writes"] is False
    # Exact equality is the no-expansion proof: a '%VAR%' rewrite or a '#'
    # URL-fragment truncation would change the reported path string.
    assert plan["data_root"].count("%TEMP%") == 1
    assert plan["data_root"].count("#") == 1
    assert plan["data_root"] == os.path.join(str(root), "data")
    assert plan["ui_static_root"] == os.path.join(str(root), "ui", "src", "app")

    # Absolute --out on the long leaf proves the product itself can publish there.
    long_run = support.run_cli(
        "thin_scan.py",
        args=[
            "--company", "ACME #1 100% coverage",
            "--questions", str(questions),
            "--data-root", str(data_root),
            "--out", str(out_dir),
            "--dry-run",
        ],
        cwd=root,
        timeout=PROCESS_TIMEOUT_SECONDS,
    )
    assert long_run.returncode == 0, support.stderr_text(long_run)[-2000:]
    long_summary = support.machine_stdout(long_run, context="thin-scan-absolute-long-out")
    assert long_summary["out"] == str(out_dir)
    assert leaf.is_file()
    assert (out_dir / "index.html").is_file()
    answers = json.loads(leaf.read_text(encoding="utf-8"))
    assert answers["company"] == "ACME #1 100% coverage"
    assert answers["draft"] is True
    assert len(answers["answers"]) == 1
    assert answers["answers"][0]["question_id"] == "q1"

    # A relative --out plus a real cwd proves the child process changed directory.
    relative_run = support.run_cli(
        "thin_scan.py",
        args=[
            "--company", "ACME #1 100% coverage",
            "--questions", str(questions),
            "--data-root", str(data_root),
            "--out", "out rel #1",
            "--dry-run",
        ],
        cwd=root,
        timeout=PROCESS_TIMEOUT_SECONDS,
    )
    assert relative_run.returncode == 0, support.stderr_text(relative_run)[-2000:]
    relative_summary = support.machine_stdout(relative_run, context="thin-scan-relative-out")
    assert relative_summary["out"] == "out rel #1"
    produced = root / "out rel #1"
    assert produced.is_dir()
    assert (produced / "answers.json").is_file()
    assert (produced / "index.html").is_file()
    assert not (support.ROOT / "out rel #1").exists()


# ---------------------------------------------------------------------------
# 3. Two real OS processes rotate the same fsync'd JSONL log
# ---------------------------------------------------------------------------

def _rotation_worker_command(worker_index: int, log_dir: Path, events_per_worker: int):
    """Build the worker command vector and environment for the real race."""
    worker_script = (
        "import os, sys; from pathlib import Path; "
        "from iqs_scan.foundation.runtime_log import RotatingJsonlWriter; "
        "w = RotatingJsonlWriter(Path(sys.argv[1]), max_bytes=2048, backup_count=64, "
        "lock_timeout_seconds=10.0); "
        "pid = os.getpid(); wid = int(sys.argv[2]); count = int(sys.argv[3]); "
        "ok = all(w.append_record({'pid': pid, 'seq': i, 'worker': wid, 'pad': 'r' * 120}) "
        "for i in range(count)); "
        "raise SystemExit(0 if ok else 1)"
    )
    environment = support.clean_env()
    environment["PYTHONPATH"] = str(support.SCRIPTS)
    command = [
        PYTHON,
        "-B",
        "-X",
        "utf8",
        "-c",
        worker_script,
        str(log_dir / "race.jsonl"),
        str(worker_index),
        str(events_per_worker),
    ]
    return command, environment


@pytest.mark.e2e_offline
def test_two_os_process_rotation_race_keeps_every_fsync_record(tmp_path):
    """Two independent writers rotate one log without tearing, loss or orphans."""
    log_dir = tmp_path / "logs"
    workers = 2
    events_per_worker = 200

    result = run_multiprocess_rotation_race(
        _rotation_worker_command,
        log_dir,
        workers=workers,
        events_per_worker=events_per_worker,
        timeout_s=PROCESS_TIMEOUT_SECONDS,
    )

    assert result.corrupt_lines == ()
    assert result.orphan_pids == ()
    assert len(result.worker_pids) == workers
    assert len(set(result.worker_pids)) == workers
    assert all(pid != os.getpid() for pid in result.worker_pids)

    # Real rotation happened: one live primary plus at least one archive.
    assert result.primary_files == ("race.jsonl",)
    assert len(result.archive_files) >= 1
    assert len(result.primary_files) + len(result.archive_files) > 1

    records = list(result)
    pairs = [(record["worker"], record["seq"]) for record in records]
    assert len(pairs) == workers * events_per_worker
    assert len(set(pairs)) == len(pairs)
    assert set(pairs) == {
        (worker, seq) for worker in range(workers) for seq in range(events_per_worker)
    }
    # The records really come from the two worker OS processes: each worker index
    # reports exactly one PID, the two PIDs differ, and neither is this process.
    pids_by_worker: dict[object, set] = {}
    for record in records:
        pids_by_worker.setdefault(record["worker"], set()).add(record["pid"])
    assert len(pids_by_worker) == workers
    assert all(len(pids) == 1 for pids in pids_by_worker.values())
    worker_record_pids = {pid for pids in pids_by_worker.values() for pid in pids}
    assert len(worker_record_pids) == workers
    assert os.getpid() not in worker_record_pids
    assert all(isinstance(pid, int) and pid > 0 for pid in worker_record_pids)

    # fsync evidence: the live primary file is complete JSONL ending in a newline.
    primary = log_dir / "race.jsonl"
    assert primary.is_file()
    raw = primary.read_bytes()
    assert raw
    assert raw.endswith(b"\n")
    primary_rows = [json.loads(line) for line in raw.decode("utf-8").splitlines() if line.strip()]
    assert primary_rows
    assert all(isinstance(row["seq"], int) for row in primary_rows)
    assert all(row["pid"] in worker_record_pids for row in primary_rows)


# ---------------------------------------------------------------------------
# 4. An existing directory destination is refused once, and symlinks are not followed
# ---------------------------------------------------------------------------

@pytest.mark.e2e_offline
def test_directory_replace_is_refused_once_and_never_follows_a_symlink(tmp_path):
    """WinError 5 / EISDIR is raised after exactly one bounded os.replace attempt."""
    work = tmp_path / "work"
    work.mkdir()
    directory = work / "target-dir"
    directory.mkdir()
    (directory / "payload.json").write_bytes(ORIGINAL_PAYLOAD)
    staging = work / "staging.json.tmp"
    link = work / "link-to-directory"
    link_supported = True
    try:
        os.symlink(str(directory), str(link), target_is_directory=True)
    except (OSError, NotImplementedError):
        link_supported = False

    helper = _write_helper(tmp_path, "directory_refusal_probe.py", _DIRECTORY_REFUSAL_HELPER)
    payload = _run_helper(
        helper,
        [str(work), str(directory), str(link) if link_supported else "-"],
        cwd=tmp_path,
    )

    refusal = payload["refusal"]
    assert refusal["raised"] is True
    # Exactly one attempt: a refused directory destination is never retried.
    assert payload["attempts"] == 1
    assert payload["elapsed_ms"] < 500.0
    assert refusal["filename"] == str(staging)
    assert refusal["filename2"] == str(directory)
    assert "->" in refusal["message"]
    assert payload["staging_left"] is True
    assert payload["lstat_is_directory"] is True
    assert payload["lstat_is_link"] is False
    assert payload["code_sees_directory"] is True
    if support.WINDOWS:
        assert refusal["type"] == "PermissionError"
        assert refusal["winerror"] == 5
        assert payload["physical"].startswith("\\\\?\\")
        assert payload["physical"].endswith("target-dir")
    else:
        assert refusal["type"] in {"OSError", "IsADirectoryError", "NotADirectoryError"}
        assert refusal["winerror"] is None
        assert refusal["errno"] in (errno.EISDIR, errno.ENOTDIR)
        assert payload["physical"] == str(directory)

    if link_supported:
        link_payload = payload["link"]
        assert link_payload["supported"] is True
        assert link_payload["is_link"] is True
        # lstat, not stat: the symlink is not mistaken for the directory it names.
        assert link_payload["code_sees_directory"] is False
        assert link_payload["directory_payload_unchanged"] is True
        # The separate symlink publish stays bounded by the product's documented
        # retry ceiling: it may retry a transient sharing denial, but never
        # unboundedly.
        assert 1 <= payload["link_attempts"] <= 8
        if link_payload["replaced"]:
            assert link_payload["bytes"] == "through-link\n"
            assert link_payload["still_a_link"] is False
        else:
            assert link_payload["still_a_link"] is True
        # Either way the directory behind the link kept its original bytes.
        assert (directory / "payload.json").read_bytes() == ORIGINAL_PAYLOAD
        assert directory.is_dir()
    else:
        # Creating a symlink needs SeCreateSymbolicLinkPrivilege on Windows; the
        # fallback still asserts the real lstat-based, non-following refusal above.
        assert payload["link"]["supported"] is False
        assert link.is_symlink() is False
        assert link.exists() is False
        assert payload["lstat_is_directory"] is True


# ---------------------------------------------------------------------------
# 5. Atomic replace retries under real open handles (WinError 5 and WinError 32)
# ---------------------------------------------------------------------------

@pytest.mark.e2e_offline
def test_atomic_replace_retries_while_a_real_reader_holds_the_target(tmp_path):
    """A held file handle (5) and a held directory handle (32) are retried, then win."""
    work = tmp_path / "work"
    work.mkdir()
    helper = _write_helper(tmp_path, "replace_under_reader_probe.py", _REPLACE_UNDER_READER_HELPER)
    observed: dict[str, object] = {}

    for phase in ("file", "directory"):
        staging = work / f"staging-{phase}.json.tmp"
        target = work / f"target-{phase}.json"
        marker = work / f"reader-{phase}.ready"
        staging.write_bytes(NEW_PAYLOAD)
        target.write_bytes(ORIGINAL_PAYLOAD)
        marker.unlink(missing_ok=True)

        reader = _open_reader(target if phase == "file" else work, as_directory=phase == "directory")
        process = subprocess.Popen(
            [
                PYTHON, "-B", "-X", "utf8", str(helper),
                str(staging), str(target), str(marker),
                str(RETRY_MAX_ATTEMPTS), str(RETRY_DELAY_SECONDS),
            ],
            cwd=str(work),
            env=support.clean_env(),
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            creationflags=support.CREATE_NO_WINDOW,
        )
        try:
            try:
                support.wait_until(
                    lambda: marker.is_file(),
                    timeout=PROCESS_TIMEOUT_SECONDS,
                    interval=0.005,
                    message=f"{phase} replacer became ready",
                )
                time.sleep(READER_HOLD_SECONDS)
            finally:
                _close_reader(reader)
            try:
                stdout, stderr = process.communicate(timeout=PROCESS_TIMEOUT_SECONDS)
            except subprocess.TimeoutExpired:
                process.kill()
                process.communicate()
                raise
        finally:
            if process.poll() is None:
                process.kill()
                process.wait(timeout=PROCESS_TIMEOUT_SECONDS)
        assert process.returncode == 0, stderr.decode("utf-8", errors="replace")[-2000:]
        payload = json.loads(stdout.decode("utf-8"))
        assert payload["outcome"]["raised"] is False
        assert payload["target_bytes"] == NEW_PAYLOAD.decode("utf-8")
        assert payload["leftover_temp_files"] == []
        assert target.read_bytes() == NEW_PAYLOAD
        assert not staging.exists()
        if support.WINDOWS:
            # The retry path must have been entered at least once before the
            # reader closed; ERROR_ACCESS_DENIED (5) for an open file handle and
            # ERROR_SHARING_VIOLATION (32) for a non-shared folder handle are the
            # two transient codes json_io.is_transient_windows_sharing_error keeps.
            assert payload["attempts"] >= 2
            assert payload["failures"]
            assert {item["errno"] for item in payload["failures"]} == {errno.EACCES}
            assert {item["winerror"] for item in payload["failures"]} <= {5, 32}
            observed[phase] = payload["failures"][0]["winerror"]
        else:
            # POSIX has no sharing-violation concept: the rename publishes while
            # the reader holds the file, on the very first attempt, with no sleep.
            assert payload["attempts"] == 1
            assert payload["failures"] == []

    if support.WINDOWS:
        assert set(observed.values()) <= {5, 32}
        assert len(observed) == 2


# ---------------------------------------------------------------------------
# 6. A suppressed cleanup error must never mask the primary publish error
# ---------------------------------------------------------------------------

@pytest.mark.e2e_offline
def test_suppressed_cleanup_error_does_not_mask_the_primary_publish_error(tmp_path):
    """The replace error escapes even though the staging unlink also fails."""
    work = tmp_path / "work"
    work.mkdir()
    directory = work / "target-dir"
    directory.mkdir()
    (directory / "payload.json").write_bytes(ORIGINAL_PAYLOAD)
    staging = work / "publish.json.tmp"
    staging.write_bytes(NEW_PAYLOAD)

    helper = _write_helper(tmp_path, "masked_cleanup_probe.py", _MASKED_CLEANUP_HELPER)
    payload = _run_helper(
        helper,
        [str(work), "windows" if support.WINDOWS else "posix"],
        cwd=tmp_path,
    )

    primary = payload["primary"]
    cleanup = payload["cleanup"]
    assert primary["raised"] is True
    assert cleanup["raised"] is True
    # The finally-suppressed unlink really did fail: the staging file survived.
    assert payload["suppressed_left_staging"] is True
    assert payload["staging_exists"] is True
    assert payload["temp_files"] == ["publish.json.tmp"]

    # The error that escaped is the replace, not the suppressed unlink: the
    # replace names both paths, the unlink names only the staging file.
    assert primary["filename2"] == str(directory)
    assert cleanup["filename2"] is None
    assert cleanup["filename"] == str(staging)
    assert primary["filename"] == str(staging)
    assert "->" in primary["message"]
    assert "->" not in cleanup["message"]
    assert primary["message"] != cleanup["message"]
    if support.WINDOWS:
        assert primary["type"] == "PermissionError"
        assert primary["winerror"] == 5
        assert cleanup["type"] == "PermissionError"
        assert cleanup["winerror"] == 5
    else:
        assert primary["type"] == "PermissionError"
        assert primary["errno"] == errno.EACCES
        assert cleanup["type"] == "PermissionError"
        assert cleanup["errno"] == errno.EACCES

    # The original target bytes are untouched and the destination stayed a directory.
    assert payload["directory_is_directory"] is True
    assert payload["original_preserved"] is True
    assert (directory / "payload.json").read_bytes() == ORIGINAL_PAYLOAD
    assert directory.is_dir()

    # The read-only staging attribute is not the cause: the same file publishes
    # fine onto a regular file, so the refusal is genuinely the directory target.
    assert payload["control"]["raised"] is False
    assert payload["control"]["bytes"] == "control-new\n"

    # The product's own atomic publish surfaces the primary error, not cleanup noise.
    product = payload["product"]
    assert product["raised"] is True
    assert Path(product["filename2"]).name == "target-dir"
    if support.WINDOWS:
        assert product["type"] == "PermissionError"
        assert product["winerror"] == 5
    else:
        assert product["errno"] == errno.EISDIR
    assert (directory / "payload.json").read_bytes() == ORIGINAL_PAYLOAD
