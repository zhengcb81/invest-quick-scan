"""P5-06 D3: hard kill, record-lock timeout and cold recovery across real processes.

Every assertion crosses a genuine OS-process, kernel-lock or loopback boundary:

* A. a real driver subprocess launches a hung child through the product's only
  native spawn boundary, which in turn spawns a real grandchild process, and
  the whole 3-level tree (driver -> child -> grandchild) is hard-killed with
  zero residue;
* B. a new job starts on disk in ``preparing`` while a second real OS process
  holds ``jobs.lock`` across the worker's ``apply()`` -> ``_register()`` /
  ``_run_original()`` lock acquisition so ``record_lock_timeout_seconds``
  genuinely times out; a fresh process reading ``jobs.get(job_id)`` observes
  ``needs_original_inspection`` with a durable failure diagnostic, and once
  the lock is released a fresh process settles it to a terminal state;
* C. a real process persists one preparation record whose execution target is a
  real ``127.0.0.1`` stub, the process ends, and a brand-new isolated
  interpreter (``-I -B``) replays the same submit, attaches to the same job,
  and provably makes no new upstream request while the durable state tree stays
  byte-identical;
* D. a slow/delayed worker from an earlier session wakes up AFTER a newer OS
  process has already reconciled and settled the job record, and proves it
  cannot overwrite or reopen the terminal record.

Nothing here imports the product into the pytest process, patches the code
under test, skips, or conditions on the platform: the only ``support.WINDOWS``
branch is the OS liveness probe, where the two kernels genuinely differ
(``GetExitCodeProcess`` versus ``/proc`` state, which also distinguishes a
reaped-pending zombie from a live descendant).
"""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
import subprocess
import sys
import time
from pathlib import Path

import e2e_p5_support as support
import pytest

from tools.anti_trick_gate_spec.fixtures import LocalLoopbackStub, check_recovery

#: Interpreter that runs every helper; the pytest interpreter, i.e. the venv.
PYTHON = sys.executable
#: Generous ceiling for one CLI/helper run on a loaded Windows runner.
PROCESS_TIMEOUT_SECONDS = 120.0
#: Tighter ceiling for the short local handshakes these helpers perform.
HELPER_TIMEOUT_SECONDS = 30.0
#: One synthetic preview and its exact confirmation fingerprint.
PREVIEW_ID = "prepare_" + "a" * 32
PREVIEW_TOKEN = "b" * 64
#: A stale fingerprint for the same preview, i.e. an inconsistent confirmation.
STALE_TOKEN = "c" * 64
#: The job id the product derives from the preview id.
JOB_ID = "prepjob_" + PREVIEW_ID.removeprefix("prepare_")
#: The product's terminal preparation states; a timed-out submit must reach one.
TERMINAL_STATES = {
    "registered", "registration_pending", "abandoned", "needs_original_inspection",
}
#: States that mean the record is still owned by a live worker.
ACTIVE_STATES = {"preparing", "registration_in_progress"}

PAYLOAD = json.dumps({"preview_id": PREVIEW_ID, "preview_token": PREVIEW_TOKEN})
STALE_PAYLOAD = json.dumps({"preview_id": PREVIEW_ID, "preview_token": STALE_TOKEN})


# ---------------------------------------------------------------------------
# Real helper scripts written into tmp_path and run by fresh OS processes
# ---------------------------------------------------------------------------

_HUNG_GRANDCHILD = r'''\
"""Stay alive as a real third-level descendant until hard-killed."""
import json
import os
import sys
import time
from pathlib import Path

ready = Path(sys.argv[1])
ready.write_text(
    json.dumps({"grandchild_pid": os.getpid(), "parent_pid": os.getppid()}) + "\n",
    encoding="utf-8", newline="\n",
)
while True:
    time.sleep(0.5)
'''

_HUNG_CHILD = r'''\
"""Spawn a real grandchild and block forever on a loopback connection."""
import socket
import subprocess
import sys
import time
from pathlib import Path

port = int(sys.argv[1])
ready = Path(sys.argv[2])
grandchild = Path(sys.argv[3])
grandchild_ready = Path(sys.argv[4])

subprocess.Popen(
    [sys.executable, "-B", "-X", "utf8", str(grandchild), str(grandchild_ready)],
    stdin=subprocess.DEVNULL,
    stdout=subprocess.DEVNULL,
    stderr=subprocess.DEVNULL,
)

sock = socket.create_connection(("127.0.0.1", port), timeout=10.0)
# One complete request line and one header, but never the terminating blank
# line: the real BaseHTTPRequestHandler keeps waiting for headers while this
# process keeps waiting for a response. Both sides block for real, forever.
sock.sendall(b"GET /p5-d3-hang HTTP/1.1\r\nHost: 127.0.0.1\r\n")
sock.settimeout(None)
ready.write_text("connected\n", encoding="utf-8", newline="\n")
while True:
    if not sock.recv(4096):
        # The listener dropped the socket; stay hung rather than exiting.
        time.sleep(0.05)
'''

_DRIVER = r'''\
"""Launch the hung child through the product's only native spawn boundary."""
import json
import os
import subprocess
import sys
from pathlib import Path

from iqs_scan.workbench._background_process import start_background

work = Path(sys.argv[1])
port = sys.argv[2]
child = work / "hung_child.py"
child_ready = work / "child.ready"
grandchild = work / "hung_grandchild.py"
grandchild_ready = work / "grandchild.json"
driver_ready = work / "driver.json"
log_path = work / "child.log"

with log_path.open("wb") as log:
    process = start_background(
        [
            sys.executable, "-B", "-X", "utf8", str(child), port,
            str(child_ready), str(grandchild), str(grandchild_ready),
        ],
        stdin=subprocess.DEVNULL,
        stdout=log,
        stderr=subprocess.STDOUT,
    )
driver_ready.write_text(json.dumps({
    "driver_pid": os.getpid(),
    "child_pid": process.pid,
    "spawn_boundary": "iqs_scan.workbench._background_process.start_background",
}) + "\n", encoding="utf-8", newline="\n")
# Stay alive as the tree root for as long as the child stays blocked.
process.wait()
'''

_LOCK_HOLDER = r'''\
"""Hold the product's real kernel record lock until the test releases it."""
import json
import os
import sys
import time
from pathlib import Path

from iqs_scan.foundation.file_lock import control_lock

state_root = Path(sys.argv[1])
ready = Path(sys.argv[2])
release = Path(sys.argv[3])

with control_lock(state_root / "jobs.lock", timeout_seconds=30.0):
    ready.write_text(json.dumps({"pid": os.getpid(), "held": True}) + "\n",
                     encoding="utf-8", newline="\n")
    deadline = time.monotonic() + 90.0
    while time.monotonic() < deadline and not release.is_file():
        time.sleep(0.02)
print(json.dumps({"released": True}))
'''

_SUBMIT_WORKER = r'''\
"""Drive the real PreparationJobs submit path from its own OS process."""
import json
import sys
import time
import urllib.request
from pathlib import Path

from iqs_scan.workbench.dashboard_jobs import DashboardJobError, PreparationJobs

state_root = Path(sys.argv[1])
payload = json.loads(sys.argv[2])
mode = sys.argv[3]
target = sys.argv[4]
terminal_timeout = float(sys.argv[5])

TERMINAL = {"registered", "registration_pending", "abandoned", "needs_original_inspection"}
calls = {"validated": 0, "applied": 0, "fetches": 0}


def fetch(url):
    with urllib.request.urlopen(url, timeout=10) as response:  # loopback fixture only
        return int(response.status)


class RecordingPreparer:
    """The real collaborator contract: validate, apply against the stub, report cost."""

    def validate_selection(self, payload):
        calls["validated"] += 1

    def apply(self, payload):
        calls["applied"] += 1
        if target:
            calls["fetches"] += 1
        status = fetch(target) if target else 0
        return {"preview_id": payload["preview_id"], "target": target,
                "upstream_status": status, "confirmed_cost_micros": 0,
                "cost_state": "unknown"}


class RefusingPreparer:
    """Any replay that re-dispatches fails this run instead of pretending to attach."""

    def validate_selection(self, payload):
        raise AssertionError("a replayed submit must not re-validate the selection")

    def apply(self, payload):
        raise AssertionError("a replayed submit must not re-apply the selection")


def registration(result):
    return {"registered_target": result["target"], "registered_by": "p5-d3"}


preparer = RecordingPreparer() if mode == "seed" else RefusingPreparer()
jobs = PreparationJobs(preparer, state_root, registration, record_lock_timeout_seconds=0.05)
started = time.monotonic()
try:
    outcome = jobs.submit(payload)
except DashboardJobError as error:
    print(json.dumps({"ok": False, "type": type(error).__name__, "code": error.code,
                      "status": error.status, "calls": calls,
                      "elapsed_seconds": round(time.monotonic() - started, 4)}))
    raise SystemExit(3)

record_path = state_root / (outcome["job"]["job_id"] + ".json")
state = outcome["job"]["state"]
deadline = time.monotonic() + terminal_timeout
while state not in TERMINAL and time.monotonic() < deadline:
    time.sleep(0.02)
    try:
        state = json.loads(record_path.read_text(encoding="utf-8"))["state"]
    except (OSError, ValueError, KeyError):
        state = "unreadable"
if mode == "seed" and state not in TERMINAL:
    print(json.dumps({"ok": False, "code": "job_never_settled", "state": state}))
    raise SystemExit(4)
if mode == "seed":
    # The registration write is durable; give its trailing checkpoint a moment
    # so the process exits with a settled state tree rather than mid-write.
    time.sleep(0.2)
record = json.loads(record_path.read_text(encoding="utf-8"))
result = record.get("result") or {}
print(json.dumps({"ok": True, "mode": mode, "attached": outcome["attached"],
                  "API_requests": outcome["API_requests"], "job_id": record["job_id"],
                  "state": record["state"], "target": result.get("target"),
                  "confirmed_cost_micros": result.get("confirmed_cost_micros"),
                  "cost_state": result.get("cost_state"), "calls": calls}))
'''

_DELAYED_PREPARE_WORKER = r'''\
"""Submit a new job whose apply() pauses on a marker before _register()."""
import json
import os
import sys
import threading
import time
from pathlib import Path

from iqs_scan.workbench.dashboard_jobs import PreparationJobs

state_root = Path(sys.argv[1])
payload = json.loads(sys.argv[2])
entered_path = Path(sys.argv[3])
proceed_path = Path(sys.argv[4])
lock_timeout = float(sys.argv[5])
owner_tag = sys.argv[6]

calls = {"validated": 0, "applied": 0, "registered": 0}
timing = {"resumed_at": 0.0}
job_ref = {}


class DelayedPreparer:
    def validate_selection(self, incoming):
        calls["validated"] += 1

    def apply(self, incoming):
        calls["applied"] += 1
        job_id = "prepjob_" + incoming["preview_id"].removeprefix("prepare_")
        entered_path.write_text(
            json.dumps({
                "pid": os.getpid(),
                "session": job_ref["jobs"].session,
                "job_id": job_id,
            }) + "\n",
            encoding="utf-8", newline="\n",
        )
        deadline = time.monotonic() + 60.0
        while time.monotonic() < deadline and not proceed_path.is_file():
            time.sleep(0.02)
        timing["resumed_at"] = time.monotonic()
        return {
            "preview_id": incoming["preview_id"],
            "owner": owner_tag,
            "confirmed_cost_micros": 0,
            "cost_state": "unknown",
        }


def registration(result):
    calls["registered"] += 1
    return {"registered_by": owner_tag, "owner": result["owner"]}


jobs = PreparationJobs(
    DelayedPreparer(), state_root, registration,
    record_lock_timeout_seconds=lock_timeout,
)
job_ref["jobs"] = jobs
outcome = jobs.submit(payload)
job_id = outcome["job"]["job_id"]

for thread in list(threading.enumerate()):
    if thread is not threading.current_thread():
        thread.join(timeout=30.0)

elapsed_after_resume = (
    round(time.monotonic() - timing["resumed_at"], 4) if timing["resumed_at"] else 0.0
)
final_view = jobs.get(job_id)
print(json.dumps({
    "ok": True,
    "pid": os.getpid(),
    "session": jobs.session,
    "job_id": job_id,
    "submit_state": outcome["job"]["state"],
    "attached": outcome["attached"],
    "final_state": final_view["state"],
    "has_diagnostic": bool(final_view.get("failure_diagnostic")),
    "elapsed_after_resume": elapsed_after_resume,
    "calls": calls,
}))
'''

_JOB_ACTION = r'''\
"""Run get/abandon/reconcile on PreparationJobs from a fresh OS process."""
import json
import os
import sys
from pathlib import Path

from iqs_scan.workbench.dashboard_jobs import DashboardJobError, PreparationJobs

state_root = Path(sys.argv[1])
job_id = sys.argv[2]
action = sys.argv[3]
owner_tag = sys.argv[4] if len(sys.argv) > 4 else "fresh-process"


class ActionPreparer:
    def validate_selection(self, incoming):
        raise AssertionError("action process must not validate a new submission")

    def apply(self, incoming):
        raise AssertionError("action process must not re-apply")

    def preparation(self, preview_id):
        if action == "reconcile":
            return {
                "status": "prepared",
                "result": {
                    "preview_id": preview_id,
                    "owner": owner_tag,
                    "confirmed_cost_micros": 0,
                    "cost_state": "unknown",
                },
            }
        return {"status": "unknown"}


def registration(result):
    return {"registered_by": owner_tag, "owner": result["owner"]}


jobs = PreparationJobs(
    ActionPreparer(), state_root, registration, record_lock_timeout_seconds=0.05,
)
try:
    if action == "get":
        record = jobs.get(job_id)
    elif action == "abandon":
        record = jobs.abandon(job_id)
    elif action == "reconcile":
        record = jobs.reconcile(job_id)
    else:
        raise ValueError(f"unsupported action: {action}")
except DashboardJobError as error:
    print(json.dumps({
        "ok": False,
        "type": type(error).__name__,
        "code": error.code,
        "status": error.status,
    }))
    raise SystemExit(3)

print(json.dumps({
    "ok": True,
    "pid": os.getpid(),
    "session": jobs.session,
    "action": action,
    "record": record,
}))
'''

_STAGE_B = r'''\
"""Replay the same submit from a brand-new isolated interpreter."""
import json
import sys

# The checkout scripts root is named explicitly: -I ignores PYTHONPATH and
# never prepends the cwd, which is exactly the isolation being proven.
sys.path.insert(0, sys.argv[3])

from iqs_scan.workbench.dashboard_jobs import DashboardJobError, PreparationJobs

state_root = sys.argv[1]
payload = json.loads(sys.argv[2])


class RefusingPreparer:
    def validate_selection(self, payload):
        raise AssertionError("cold replay must not re-validate the selection")

    def apply(self, payload):
        raise AssertionError("cold replay must not re-apply the selection")


jobs = PreparationJobs(RefusingPreparer(), state_root, lambda result: {},
                       record_lock_timeout_seconds=0.05)
try:
    outcome = jobs.submit(payload)
except DashboardJobError as error:
    print(json.dumps({"ok": False, "code": error.code}))
    raise SystemExit(3)
job = outcome["job"]
result = job.get("result") or {}
print(json.dumps({"ok": True, "isolated": int(sys.flags.isolated),
                  "attached": outcome["attached"], "API_requests": outcome["API_requests"],
                  "job_id": job["job_id"], "state": job["state"],
                  "target": result.get("target"),
                  "confirmed_cost_micros": result.get("confirmed_cost_micros"),
                  "cost_state": result.get("cost_state")}))
'''


# ---------------------------------------------------------------------------
# Local probes and assertions
# ---------------------------------------------------------------------------

def _write_helper(directory: Path, name: str, source: str) -> Path:
    """Write one real helper script with LF endings into the test's temp tree."""
    path = directory / name
    path.write_text(source, encoding="utf-8", newline="\n")
    return path


def _text(path: Path) -> str:
    try:
        return path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return ""


def _process_alive(pid: int) -> bool:
    """Report real OS liveness of one PID; the two kernels need different probes."""
    if support.WINDOWS:
        from ctypes import wintypes

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.GetExitCodeProcess.argtypes = [
            wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD),
        ]
        kernel32.GetExitCodeProcess.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL
        handle = kernel32.OpenProcess(0x1000, False, int(pid))  # QUERY_LIMITED_INFORMATION
        if not handle:
            return False
        try:
            code = wintypes.DWORD(0)
            if not kernel32.GetExitCodeProcess(handle, ctypes.byref(code)):
                return False
            return int(code.value) == 259  # STILL_ACTIVE
        finally:
            kernel32.CloseHandle(handle)
    # POSIX: a killed child stays visible as a zombie until its parent reaps it,
    # and kill(pid, 0) still succeeds for it. The shared probe treats a
    # reaped-pending zombie as dead, which is what "no residue" means here.
    return support._pid_alive(int(pid))


def _strict_json(text: str) -> dict:
    """Parse strict JSON, rejecting duplicate keys and non-finite numbers."""

    def _unique_object(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise AssertionError(f"duplicate JSON key: {key}")
            result[key] = value
        return result

    def _reject_constant(token):
        raise AssertionError(f"non-finite JSON token: {token}")

    document = json.loads(text, object_pairs_hook=_unique_object,
                          parse_constant=_reject_constant)
    assert isinstance(document, dict), f"record must be a JSON object, got {type(document).__name__}"
    return document


def _state_tree_digest(root: Path) -> dict[str, str]:
    """Hash every durable file under the state root by its relative POSIX name."""
    return {
        path.relative_to(root).as_posix(): hashlib.sha256(path.read_bytes()).hexdigest()
        for path in sorted(root.rglob("*"))
        if path.is_file()
    }


def _submit_args(worker: Path, state_root: Path, payload: str, mode: str,
                 target: str = "", terminal_timeout: str = "60") -> list[str]:
    return [
        PYTHON, "-B", "-X", "utf8", str(worker), str(state_root), payload,
        mode, target, terminal_timeout,
    ]


def _run_submit(worker: Path, state_root: Path, payload: str, mode: str, *,
                cwd: Path, target: str = "") -> tuple[subprocess.CompletedProcess[bytes], float]:
    started = time.monotonic()
    completed = support.run_cli(
        _submit_args(worker, state_root, payload, mode, target),
        cwd=cwd, timeout=PROCESS_TIMEOUT_SECONDS,
    )
    return completed, time.monotonic() - started


# ---------------------------------------------------------------------------
# A. HARD KILL of a hung background job leaves no descendant alive
# ---------------------------------------------------------------------------

@pytest.mark.e2e_offline
def test_hard_kill_of_a_hung_background_job_leaves_zero_residue(tmp_path):
    """A real 3-level process tree (driver -> child -> grandchild) dies with zero residue."""
    work = tmp_path / "kill"
    work.mkdir()
    driver = _write_helper(work, "driver.py", _DRIVER)
    _write_helper(work, "hung_child.py", _HUNG_CHILD)
    _write_helper(work, "hung_grandchild.py", _HUNG_GRANDCHILD)
    driver_ready = work / "driver.json"
    child_ready = work / "child.ready"
    grandchild_ready = work / "grandchild.json"
    driver_log = work / "driver.log"

    with LocalLoopbackStub() as stub:
        with driver_log.open("wb") as stream:
            process = subprocess.Popen(
                [PYTHON, "-B", "-X", "utf8", str(driver), str(work), str(stub.port)],
                cwd=str(work), env=support.clean_env(),
                stdin=subprocess.DEVNULL, stdout=stream, stderr=subprocess.STDOUT,
                creationflags=support.CREATE_NO_WINDOW,
            )
        try:
            try:
                support.wait_until(
                    lambda: driver_ready.is_file(), timeout=HELPER_TIMEOUT_SECONDS,
                    interval=0.02, message="driver announced its real process tree",
                )
            except AssertionError as error:
                raise AssertionError(
                    f"{error}; driver log: {_text(driver_log)[-1500:]!r}"
                ) from error
            spawn = json.loads(driver_ready.read_text(encoding="utf-8"))
            assert spawn["spawn_boundary"].endswith("_background_process.start_background")
            real_driver_pid = int(spawn["driver_pid"])
            assert real_driver_pid != os.getpid()
            # This interpreter distribution ships ``python.exe`` as a launcher,
            # so the process that Popen created may have re-executed the real
            # interpreter as its own child. Both shapes are real process trees.
            assert real_driver_pid == process.pid or real_driver_pid in (
                support.descendant_pids(process.pid)
            ), (real_driver_pid, support.descendant_pids(process.pid))
            child_pid = int(spawn["child_pid"])
            assert child_pid != real_driver_pid

            try:
                support.wait_until(
                    lambda: child_ready.is_file(), timeout=HELPER_TIMEOUT_SECONDS,
                    interval=0.02, message="hung child reached the loopback stub",
                )
            except AssertionError as error:
                raise AssertionError(
                    f"{error}; child log: {_text(work / 'child.log')[-1500:]!r}"
                ) from error
            assert _text(child_ready).strip() == "connected"

            support.wait_until(
                lambda: grandchild_ready.is_file(), timeout=HELPER_TIMEOUT_SECONDS,
                interval=0.02, message="hung grandchild announced its real PID",
            )
            grandchild_info = json.loads(grandchild_ready.read_text(encoding="utf-8"))
            grandchild_pid = int(grandchild_info["grandchild_pid"])
            assert len({os.getpid(), real_driver_pid, child_pid, grandchild_pid}) == 4

            def _child_tree():
                pids = support.descendant_pids(child_pid)
                return pids if grandchild_pid in pids else None

            support.wait_until(
                _child_tree, timeout=HELPER_TIMEOUT_SECONDS, interval=0.02,
                message="grandchild is a live descendant of the hung child",
            )

            def _driver_tree():
                pids = support.descendant_pids(real_driver_pid)
                return pids if {child_pid, grandchild_pid} <= pids else None

            driver_tree = support.wait_until(
                _driver_tree, timeout=HELPER_TIMEOUT_SECONDS, interval=0.02,
                message="the product's spawned child and grandchild are live descendants of the driver",
            )
            assert driver_tree >= {child_pid, grandchild_pid}, driver_tree

            def _observed_tree():
                pids = support.descendant_pids(process.pid)
                return pids if {child_pid, grandchild_pid} <= pids else None

            observed = support.wait_until(
                _observed_tree, timeout=HELPER_TIMEOUT_SECONDS, interval=0.02,
                message="Toolhelp32//proc enumeration sees the whole 3-level tree",
            )
            assert observed >= {child_pid, grandchild_pid}, observed
            assert process.poll() is None, "the driver must still be alive as the tree root"
            assert _process_alive(real_driver_pid), "the driver interpreter must still be alive"
            assert _process_alive(child_pid), "the hung child must still be alive"
            assert _process_alive(grandchild_pid), "the hung grandchild must still be alive"

            survivors = support.kill_process_tree(process.pid)
            # Reap the root: on POSIX a killed child is only gone once its parent
            # collects it, and a zombie must not be reported as surviving residue.
            try:
                process.wait(timeout=HELPER_TIMEOUT_SECONDS)
            except subprocess.TimeoutExpired:
                pass
            support.wait_until(
                lambda: not any(
                    _process_alive(pid)
                    for pid in (
                        observed | driver_tree
                        | {process.pid, real_driver_pid, child_pid, grandchild_pid}
                    )
                ),
                timeout=HELPER_TIMEOUT_SECONDS, interval=0.02,
                message="every observed descendant (including grandchild) is dead",
            )
            assert survivors == set(), survivors
            assert support.descendant_pids(process.pid) == set()
            assert not _process_alive(real_driver_pid)
            assert not _process_alive(child_pid)
            assert not _process_alive(grandchild_pid)
        finally:
            if process.poll() is None:
                support.kill_process_tree(process.pid)
            process.wait(timeout=PROCESS_TIMEOUT_SECONDS)

        assert process.poll() is not None
        # The child was hung on the loopback boundary: the kernel transport may
        # already have delivered the probe request line before the hard kill
        # (POSIX does, Windows does not), but nothing else may have reached the
        # handler and no second request may exist.
        probe_paths = [request["path"] for request in stub.requests]
        assert probe_paths in ([], ["/p5-d3-hang"]), probe_paths


# ---------------------------------------------------------------------------
# B. A record-lock timeout settles out of `preparing` with a durable diagnostic
# ---------------------------------------------------------------------------

@pytest.mark.e2e_offline
def test_record_lock_timeout_settles_a_terminal_never_preparing_record(tmp_path):
    """A new preparing job whose worker hits record_lock_timeout_seconds leaves preparing."""
    state_root = tmp_path / "state"
    state_root.mkdir()
    work = tmp_path / "work"
    work.mkdir()
    delayed_worker = _write_helper(work, "delayed_worker.py", _DELAYED_PREPARE_WORKER)
    holder = _write_helper(work, "lock_holder.py", _LOCK_HOLDER)
    job_action = _write_helper(work, "job_action.py", _JOB_ACTION)
    record_path = state_root / f"{JOB_ID}.json"

    entered = work / "worker.entered"
    proceed = work / "worker.proceed"
    worker_log = work / "worker.log"
    ready = work / "holder.ready"
    release = work / "holder.release"
    holder_log = work / "holder.log"
    lock_timeout = 0.15

    # 1. Start a real OS process that submits a brand-new job (starts in `preparing`)
    #    and pauses inside apply() after submit() has released jobs.lock.
    with worker_log.open("wb") as w_stream:
        worker_proc = subprocess.Popen(
            [
                PYTHON, "-B", "-X", "utf8", str(delayed_worker), str(state_root),
                PAYLOAD, str(entered), str(proceed), str(lock_timeout), "contended-worker",
            ],
            cwd=str(work), env=support.clean_env(),
            stdin=subprocess.DEVNULL, stdout=w_stream, stderr=subprocess.STDOUT,
            creationflags=support.CREATE_NO_WINDOW,
        )

    lock_holder: subprocess.Popen[bytes] | None = None
    try:
        try:
            support.wait_until(
                lambda: entered.is_file(), timeout=HELPER_TIMEOUT_SECONDS, interval=0.02,
                message="new job worker entered apply() with record in preparing",
            )
        except AssertionError as error:
            raise AssertionError(
                f"{error}; worker log: {_text(worker_log)[-1500:]!r}"
            ) from error

        worker_info = json.loads(entered.read_text(encoding="utf-8"))
        assert worker_info["job_id"] == JOB_ID
        assert worker_info["pid"] != os.getpid()

        # Verify the on-disk record really started in `preparing` (never pre-seeded).
        initial_record = _strict_json(record_path.read_text(encoding="utf-8"))
        assert initial_record["protocol"] == "iqs.preparation_job/1.0.0"
        assert initial_record["job_id"] == JOB_ID
        assert initial_record["state"] == "preparing"
        assert initial_record["session"] == worker_info["session"]

        # 2. A second real OS process acquires jobs.lock while the worker is in apply().
        with holder_log.open("wb") as h_stream:
            lock_holder = subprocess.Popen(
                [
                    PYTHON, "-B", "-X", "utf8", str(holder), str(state_root),
                    str(ready), str(release),
                ],
                cwd=str(work), env=support.clean_env(),
                stdin=subprocess.DEVNULL, stdout=h_stream, stderr=subprocess.STDOUT,
                creationflags=support.CREATE_NO_WINDOW,
            )
        try:
            support.wait_until(
                lambda: ready.is_file(), timeout=HELPER_TIMEOUT_SECONDS, interval=0.02,
                message="a second real process holds the kernel record lock",
            )
        except AssertionError as error:
            raise AssertionError(f"{error}; holder log: {_text(holder_log)[-1500:]!r}") from error
        held = json.loads(ready.read_text(encoding="utf-8"))
        assert held["held"] is True
        holder_root_pids = {lock_holder.pid} | support.descendant_pids(lock_holder.pid)
        assert held["pid"] in holder_root_pids, (held["pid"], holder_root_pids)
        assert held["pid"] != os.getpid()
        assert lock_holder.poll() is None, "the lock holder must be alive while it holds"

        # 3. Unblock apply() so _register() and _run_original() genuinely time out
        #    against record_lock_timeout_seconds while jobs.lock is held.
        proceed.write_text("go\n", encoding="utf-8", newline="\n")
        worker_proc.wait(timeout=PROCESS_TIMEOUT_SECONDS)
        assert worker_proc.returncode == 0, _text(worker_log)[-2000:]
        worker_report = json.loads(_text(worker_log).strip().splitlines()[-1])
        assert worker_report["ok"] is True, worker_report
        assert worker_report["attached"] is False
        assert worker_report["submit_state"] == "preparing"
        assert worker_report["calls"] == {"validated": 1, "applied": 1, "registered": 0}
        assert worker_report["elapsed_after_resume"] >= lock_timeout, worker_report
        assert worker_report["final_state"] == "needs_original_inspection", worker_report
        assert worker_report["has_diagnostic"] is True

        # 4. While jobs.lock is STILL held, a fresh OS process calling jobs.get(job_id)
        #    observes the job transitioned OUT of `preparing` with a durable diagnostic.
        inspected = support.run_cli(
            [PYTHON, "-B", "-X", "utf8", str(job_action), str(state_root), JOB_ID, "get"],
            cwd=work, timeout=PROCESS_TIMEOUT_SECONDS,
        )
        assert inspected.returncode == 0, support.stderr_text(inspected)[-2000:]
        inspected_report = support.machine_stdout(inspected, context="fresh-get-under-lock")
        assert inspected_report["ok"] is True, inspected_report
        view = inspected_report["record"]
        assert view["job_id"] == JOB_ID
        assert view["state"] == "needs_original_inspection", view
        assert view["state"] not in ACTIVE_STATES
        assert view["state"] in TERMINAL_STATES
        assert view["allowed_actions"] == ["reconcile", "abandon"]
        diagnostic = view.get("failure_diagnostic")
        assert isinstance(diagnostic, dict) and diagnostic.get("recorded") is True, view
        assert diagnostic["observation"]["step_id"] == "prepare.apply"
        assert diagnostic["observation"]["run_id"] == JOB_ID
        assert diagnostic["observation"]["attempt_id"] == worker_info["session"]

        # While the lock is still held, mutating via abandon() is refused cleanly (409).
        blocked_abandon = support.run_cli(
            [PYTHON, "-B", "-X", "utf8", str(job_action), str(state_root), JOB_ID, "abandon"],
            cwd=work, timeout=PROCESS_TIMEOUT_SECONDS,
        )
        assert blocked_abandon.returncode == 3, support.stderr_text(blocked_abandon)[-2000:]
        refused = support.machine_stdout(blocked_abandon, context="contended-abandon")
        assert refused["ok"] is False
        assert refused["type"] == "DashboardJobError"
        assert refused["code"] == "preparation_control_busy"
        assert refused["status"] == 409
    finally:
        proceed.write_text("go\n", encoding="utf-8", newline="\n")
        release.write_text("release\n", encoding="utf-8", newline="\n")
        if worker_proc.poll() is None:
            support.kill_process_tree(worker_proc.pid)
            worker_proc.wait(timeout=PROCESS_TIMEOUT_SECONDS)
        if lock_holder is not None and lock_holder.poll() is None:
            try:
                lock_holder.wait(timeout=PROCESS_TIMEOUT_SECONDS)
            except subprocess.TimeoutExpired:
                support.kill_process_tree(lock_holder.pid)
                lock_holder.wait(timeout=PROCESS_TIMEOUT_SECONDS)
    assert lock_holder is not None and lock_holder.returncode == 0, _text(holder_log)[-1500:]

    # 5. Once the lock is released, a fresh process can settle/abandon the record cleanly.
    abandoned = support.run_cli(
        [PYTHON, "-B", "-X", "utf8", str(job_action), str(state_root), JOB_ID, "abandon"],
        cwd=work, timeout=PROCESS_TIMEOUT_SECONDS,
    )
    assert abandoned.returncode == 0, support.stderr_text(abandoned)[-2000:]
    abandoned_report = support.machine_stdout(abandoned, context="post-release-abandon")
    assert abandoned_report["ok"] is True, abandoned_report
    assert abandoned_report["record"]["job_id"] == JOB_ID
    assert abandoned_report["record"]["state"] == "abandoned"
    assert abandoned_report["record"]["allowed_actions"] == []

    on_disk = _strict_json(record_path.read_text(encoding="utf-8"))
    assert on_disk["job_id"] == JOB_ID
    assert on_disk["state"] == "abandoned"
    assert on_disk["state"] not in ACTIVE_STATES


# ---------------------------------------------------------------------------
# C. Cold recovery attaches with zero external-request increment
# ---------------------------------------------------------------------------

@pytest.mark.e2e_offline
def test_cold_recovery_attaches_with_zero_external_requests(tmp_path):
    """Stage A persists one job; stage B is a brand-new isolated interpreter."""
    state_root = tmp_path / "state"
    state_root.mkdir()
    work = tmp_path / "work"
    work.mkdir()
    cold_cwd = tmp_path / "cold-cwd"
    cold_cwd.mkdir()
    worker = _write_helper(work, "submit_worker.py", _SUBMIT_WORKER)
    record_path = state_root / f"{JOB_ID}.json"

    with LocalLoopbackStub() as stub:
        target = f"{stub.base_url}/p5-d3/execute"
        stage_a, _ = _run_submit(
            worker, state_root, PAYLOAD, "seed", cwd=work, target=target,
        )
        assert stage_a.returncode == 0, support.stderr_text(stage_a)[-2000:]
        recorded = support.machine_stdout(stage_a, context="stage-a-persist")
        assert recorded["ok"] is True, recorded
        assert recorded["job_id"] == JOB_ID
        assert recorded["state"] == "registered", recorded
        assert recorded["state"] not in ACTIVE_STATES
        assert recorded["target"] == target
        assert recorded["confirmed_cost_micros"] == 0
        assert recorded["cost_state"] == "unknown"
        assert recorded["calls"] == {"validated": 1, "applied": 1, "fetches": 1}

        # The real cross-process loopback request really happened.
        requests_after_stage_a = stub.request_count
        assert requests_after_stage_a >= 1
        assert [row["path"] for row in stub.requests] == ["/p5-d3/execute"]

        authoritative = record_path.read_bytes()
        durable_before = _strict_json(authoritative.decode("utf-8"))
        assert durable_before["job_id"] == JOB_ID
        assert durable_before["state"] == "registered"
        assert durable_before["result"]["target"] == target
        assert durable_before["result"]["confirmed_cost_micros"] == 0
        assert durable_before["result"]["cost_state"] == "unknown"
        tree_before = _state_tree_digest(state_root)
        assert tree_before, "the durable state tree must contain the job record"
        before = {
            "job_id": recorded["job_id"],
            "requests": requests_after_stage_a,
            "confirmed_cost_micros": recorded["confirmed_cost_micros"],
            "cost_state": recorded["cost_state"],
        }

        # Stage B: a brand-new isolated interpreter replays the same submit.
        stage_b = support.run_cli(
            [PYTHON, "-I", "-B", "-c", _STAGE_B, str(state_root), PAYLOAD,
             str(support.SCRIPTS)],
            cwd=cold_cwd, timeout=PROCESS_TIMEOUT_SECONDS,
        )
        assert stage_b.returncode == 0, support.stderr_text(stage_b)[-2000:]
        recovered = support.machine_stdout(stage_b, context="stage-b-cold-replay")
        assert recovered["ok"] is True, recovered
        assert recovered["isolated"] == 1
        assert recovered["attached"] is True
        assert recovered["API_requests"] == 0
        assert recovered["job_id"] == before["job_id"]
        assert recovered["state"] == "registered"
        assert recovered["target"] == target

        # Zero external-request increment across the whole cold replay.
        after_requests = stub.request_count
        assert after_requests == requests_after_stage_a
        assert after_requests - before["requests"] == 0
        after = {
            "job_id": recovered["job_id"],
            "requests": after_requests,
            "confirmed_cost_micros": recovered["confirmed_cost_micros"],
            "cost_state": recovered["cost_state"],
        }
        check_recovery(before, after)

        # The durable tree is byte-identical: the replay rewrote nothing.
        assert _state_tree_digest(state_root) == tree_before
        assert record_path.read_bytes() == authoritative

        # A third real process with a stale fingerprint cannot corrupt the record.
        stale, _ = _run_submit(worker, state_root, STALE_PAYLOAD, "stale", cwd=work)
        assert stale.returncode == 3, support.stderr_text(stale)[-2000:]
        refused = support.machine_stdout(stale, context="stale-submit")
        assert refused["ok"] is False, refused
        assert refused["type"] == "DashboardJobError"
        assert refused["code"] == "preview_mismatch"
        assert refused["status"] == 409
        assert refused["calls"] == {"validated": 0, "applied": 0, "fetches": 0}
        assert record_path.read_bytes() == authoritative
        assert _state_tree_digest(state_root) == tree_before
        authoritative_after = _strict_json(record_path.read_bytes().decode("utf-8"))
        assert authoritative_after["job_id"] == JOB_ID
        assert authoritative_after["preview_token"] == PREVIEW_TOKEN
        assert authoritative_after["state"] == "registered"
        assert stub.request_count == requests_after_stage_a


# ---------------------------------------------------------------------------
# D. Cross-process late child/worker isolation after newer process settles
# ---------------------------------------------------------------------------

@pytest.mark.e2e_offline
def test_late_worker_cannot_overwrite_or_reopen_settled_record(tmp_path):
    """A delayed worker from an earlier session cannot overwrite a settled terminal record."""
    state_root = tmp_path / "state"
    state_root.mkdir()
    work = tmp_path / "work"
    work.mkdir()
    delayed_worker = _write_helper(work, "delayed_worker.py", _DELAYED_PREPARE_WORKER)
    job_action = _write_helper(work, "job_action.py", _JOB_ACTION)
    record_path = state_root / f"{JOB_ID}.json"

    entered = work / "late.entered"
    proceed = work / "late.proceed"
    worker_log = work / "late.log"

    # 1. Earlier session submits a new job and its worker stalls inside apply().
    with worker_log.open("wb") as stream:
        late_proc = subprocess.Popen(
            [
                PYTHON, "-B", "-X", "utf8", str(delayed_worker), str(state_root),
                PAYLOAD, str(entered), str(proceed), "2.0", "late-worker",
            ],
            cwd=str(work), env=support.clean_env(),
            stdin=subprocess.DEVNULL, stdout=stream, stderr=subprocess.STDOUT,
            creationflags=support.CREATE_NO_WINDOW,
        )

    try:
        try:
            support.wait_until(
                lambda: entered.is_file(), timeout=HELPER_TIMEOUT_SECONDS, interval=0.02,
                message="earlier session worker entered apply()",
            )
        except AssertionError as error:
            raise AssertionError(
                f"{error}; late worker log: {_text(worker_log)[-1500:]!r}"
            ) from error
        late_info = json.loads(entered.read_text(encoding="utf-8"))
        earlier_session = late_info["session"]
        assert late_info["job_id"] == JOB_ID
        assert late_info["pid"] != os.getpid()

        initial = _strict_json(record_path.read_text(encoding="utf-8"))
        assert initial["state"] == "preparing"
        assert initial["session"] == earlier_session

        # 2. A newer OS process reconciles and settles the job to `registered`
        #    before the earlier session's slow worker wakes up.
        reconciled = support.run_cli(
            [
                PYTHON, "-B", "-X", "utf8", str(job_action), str(state_root),
                JOB_ID, "reconcile", "newer-reconciler",
            ],
            cwd=work, timeout=PROCESS_TIMEOUT_SECONDS,
        )
        assert reconciled.returncode == 0, support.stderr_text(reconciled)[-2000:]
        reconcile_report = support.machine_stdout(reconciled, context="newer-reconcile")
        assert reconcile_report["ok"] is True, reconcile_report
        newer_session = reconcile_report["session"]
        assert newer_session != earlier_session
        settled = reconcile_report["record"]
        assert settled["job_id"] == JOB_ID
        assert settled["state"] == "registered"
        assert settled["session"] == newer_session
        assert settled["result"]["owner"] == "newer-reconciler"
        assert settled["registration"]["registered_by"] == "newer-reconciler"

        authoritative = record_path.read_bytes()

        # 3. Wake up the earlier session's slow worker; it attempts _register()
        #    with its own stale result and must neither invoke on_prepared nor
        #    overwrite/reopen the settled terminal record.
        proceed.write_text("wake\n", encoding="utf-8", newline="\n")
        late_proc.wait(timeout=PROCESS_TIMEOUT_SECONDS)
        assert late_proc.returncode == 0, _text(worker_log)[-2000:]
        late_report = json.loads(_text(worker_log).strip().splitlines()[-1])
        assert late_report["ok"] is True, late_report
        assert late_report["session"] == earlier_session
        assert late_report["calls"] == {"validated": 1, "applied": 1, "registered": 0}
        assert late_report["final_state"] == "registered"

        # 4. The durable terminal record stays byte-identical and intact.
        assert record_path.read_bytes() == authoritative
        after = _strict_json(record_path.read_text(encoding="utf-8"))
        assert after["job_id"] == JOB_ID
        assert after["state"] == "registered"
        assert after["session"] == newer_session
        assert after["result"]["owner"] == "newer-reconciler"
        assert after["registration"]["registered_by"] == "newer-reconciler"

        verified = support.run_cli(
            [PYTHON, "-B", "-X", "utf8", str(job_action), str(state_root), JOB_ID, "get"],
            cwd=work, timeout=PROCESS_TIMEOUT_SECONDS,
        )
        assert verified.returncode == 0, support.stderr_text(verified)[-2000:]
        verified_report = support.machine_stdout(verified, context="post-late-worker-get")
        assert verified_report["record"]["state"] == "registered"
        assert verified_report["record"]["session"] == newer_session
        assert verified_report["record"]["result"]["owner"] == "newer-reconciler"
        assert verified_report["record"]["allowed_actions"] == []
    finally:
        proceed.write_text("wake\n", encoding="utf-8", newline="\n")
        if late_proc.poll() is None:
            support.kill_process_tree(late_proc.pid)
            late_proc.wait(timeout=PROCESS_TIMEOUT_SECONDS)
