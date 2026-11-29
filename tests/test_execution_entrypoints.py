"""Native IQS execution ports preserve legacy calls and owner failure evidence."""

import json
import os
from pathlib import Path
import socket
import subprocess
import sys
from threading import Thread

import pytest


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
ENTRY_CHECK = """
from importlib import import_module
import sys

scripts, name, operation = sys.argv[1:]
sys.path.insert(0, scripts)
entry = import_module(name)
owner = import_module("iqs_scan.execution." + name)
assert entry is not owner and entry.__name__ == name, "legacy module was replaced: " + name
assert getattr(entry, operation) is getattr(owner, operation)
"""

CAPABILITY_CHECK = """
import sys

sys.path.insert(0, sys.argv[1])

class LiveScanBlock:
    def find_spec(self, fullname, path=None, target=None):
        if fullname in {"iqs_scan.execution.thin_scan", "jsonschema"}:
            raise ImportError("capability discovery entered an optional execution runtime: " + fullname)

sys.meta_path.insert(0, LiveScanBlock())
from iqs_scan.execution import api
assert api.capabilities()["protocol"] == "iqs.shared-company-engine/1.1.0"
"""

SUBJECT_HELP_CHECK = """
from pathlib import Path
import runpy
import sys

sys.path.insert(0, sys.argv[1])
class ValidationBlock:
    def find_spec(self, fullname, path=None, target=None):
        if fullname in {"iqs_scan.query.api", "jsonschema"}:
            raise ImportError("argument parsing loaded subject validation early: " + fullname)

sys.meta_path.insert(0, ValidationBlock())
command = str(Path(sys.argv[1]) / "subject_dispatch_cli.py")
sys.argv = [command, "--help"]
runpy.run_path(command, run_name="__main__")
"""


def invoke(tmp_path, *args):
    environment = {
        **os.environ,
        "IQS_FEEDBACK_RUNS_ROOT": str(tmp_path / "runs"),
        "RESEARCH_FEEDBACK_OUT": str(tmp_path / "f4.jsonl"),
        "RESEARCH_FEEDBACK_RUN_ID": "execution-port-proof",
        "RESEARCH_FEEDBACK_ATTEMPT_ID": "first-attempt",
        "PYTHONDONTWRITEBYTECODE": "1",
    }
    return subprocess.run(
        [sys.executable, "-B", "-X", "utf8", *map(str, args)], cwd=tmp_path,
        env=environment, capture_output=True, text=True, encoding="utf-8", timeout=16,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=False,
    )


@pytest.mark.parametrize(("name", "operation"), [
    ("owner_job_cli", "main"),
    ("search_exposure_contract", "main"),
    ("shared_company_engine", "execute_shared_engine"),
    ("shared_company_task", "create_company_scan_task"),
    ("subject_dispatch_cli", "main"),
    ("thin_scan", "main"),
])
def test_published_execution_entry_binds_the_declared_owner(tmp_path, name, operation):
    completed = invoke(tmp_path, "-I", "-c", ENTRY_CHECK, SCRIPTS, name, operation)
    assert completed.returncode == 0, completed.stderr


def test_execution_capability_discovery_leaves_the_live_scan_unloaded(tmp_path):
    completed = invoke(tmp_path, "-I", "-c", CAPABILITY_CHECK, SCRIPTS)
    assert completed.returncode == 0, completed.stderr


def test_existing_draft_scan_file_still_owns_command_line(tmp_path):
    completed = invoke(tmp_path, SCRIPTS / "thin_scan.py", "--help")
    assert completed.returncode == 0, completed.stderr
    assert "usage:" in completed.stdout
    assert not (tmp_path / "f4.jsonl").exists()


def test_subject_help_does_not_load_validation_or_optional_dependencies(tmp_path):
    completed = invoke(tmp_path, "-I", "-c", SUBJECT_HELP_CHECK, SCRIPTS)
    assert completed.returncode == 0, completed.stderr
    assert "usage:" in completed.stdout


def test_owner_job_transport_failure_keeps_public_wire_and_cold_replays_original_error(tmp_path):
    requests = []

    def end_the_response(server):
        peer, _ = server.accept()
        with peer, peer.makefile("rb") as stream:
            request = stream.readline()
            while stream.readline() not in (b"\r\n", b""):
                pass
            requests.append(request)
            peer.shutdown(socket.SHUT_WR)

    with socket.socket() as server:
        server.bind(("127.0.0.1", 0))
        server.listen(1)
        server.settimeout(5)
        thread = Thread(target=end_the_response, args=(server,), daemon=True)
        thread.start()
        failed = invoke(tmp_path, SCRIPTS / "owner_job_cli.py", "--origin",
                        f"http://127.0.0.1:{server.getsockname()[1]}", "--operation", "list-jobs",
                        "--timeout-seconds", "4")
        thread.join(timeout=6)
    assert not thread.is_alive()
    assert len(requests) == 1 and requests[0].startswith(b"GET /api/product/jobs?")
    assert failed.returncode == 1, failed.stderr
    envelope = json.loads(failed.stdout)
    assert envelope["protocol"] == "iqs-job/1" and envelope["error"]["code"] == "transport_error"

    outbox = tmp_path / "f4.jsonl"
    original, = [json.loads(line) for line in outbox.read_text(encoding="utf-8").splitlines()]
    assert original["run_id"] == "execution-port-proof" and original["attempt_id"] == "first-attempt"
    assert original["step_id"] == "job.cli.transport" and original["actual"] == "transport_error"
    saved = invoke(tmp_path, SCRIPTS / "iqs_feedback_owner.py", "get-diagnostic",
                   original["details_ref"], "--state-root", tmp_path / "runs/dashboard-runtime")
    assert saved.returncode == 0, saved.stderr
    cause = json.loads(saved.stdout)["diagnostic"]["chain"][0]
    assert cause["type"] == "RemoteDisconnected"
    assert len(outbox.read_text(encoding="utf-8").splitlines()) == 1
