"""Original IQS query and refresh entrypoints are thin, fixed composition ports."""

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
CHECK_ENTRY = """
from importlib import import_module
import sys

scripts, name, operation = sys.argv[1:]
sys.path.insert(0, scripts)
entry = import_module(name)
owner = import_module("iqs_scan.query." + name)
assert entry is not owner and entry.__name__ == name, "compatibility module replaced: " + name
assert getattr(entry, operation) is getattr(owner, operation)
"""
RUN_WITHOUT_CONTRACTS = """
from pathlib import Path
import runpy
import sys

scripts, name, *arguments = sys.argv[1:]
sys.path.insert(0, scripts)

class ContractBlock:
    def find_spec(self, fullname, path=None, target=None):
        if fullname in {
            "iqs_scan.query.query_contract", "iqs_scan.query.refresh_contract", "jsonschema", "referencing",
        }:
            raise ImportError("loaded a validation owner before parsing command line: " + fullname)

sys.meta_path.insert(0, ContractBlock())
command = str(Path(scripts) / (name + ".py"))
sys.argv = [command, *arguments]
runpy.run_path(command, run_name="__main__")
"""


def invoke(tmp_path, program, *args):
    environment = dict(os.environ, IQS_FEEDBACK_RUNS_ROOT=str(tmp_path / "diagnostics"))
    return subprocess.run(
        [sys.executable, "-B", "-X", "utf8", "-I", "-c", program, str(SCRIPTS), *args],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        check=False,
    )


@pytest.mark.parametrize(("name", "operation"), [
    ("query_contract_cli", "main"),
    ("refresh_contract_cli", "main"),
    ("query_contract", "validate_request"),
    ("query_vendor_contract", "validate_response"),
    ("subject_dispatch_contract", "query_request"),
])
def test_retains_explicit_query_refresh_compatibility_operations(tmp_path, name, operation):
    completed = invoke(tmp_path, CHECK_ENTRY, name, operation)
    assert completed.returncode == 0, completed.stderr


@pytest.mark.parametrize("name", ["query_contract_cli", "refresh_contract_cli"])
def test_public_help_is_independent_of_validator_resources(tmp_path, name):
    completed = invoke(tmp_path, RUN_WITHOUT_CONTRACTS, name, "--help")
    assert completed.returncode == 0, completed.stderr
    assert "usage:" in completed.stdout
    assert not (tmp_path / "diagnostics").exists()


@pytest.mark.parametrize("name", ["query_contract_cli", "refresh_contract_cli"])
def test_public_parser_refusals_are_cold_and_recorded(tmp_path, name):
    completed = invoke(tmp_path, RUN_WITHOUT_CONTRACTS, name, "--operation", "request")
    assert completed.returncode == 2, completed.stderr
    assert "--input" in completed.stderr
    assert completed.stdout == ""
    outbox, = (tmp_path / "diagnostics").rglob("feedback-*.jsonl")
    event, = [json.loads(line) for line in outbox.read_text(encoding="utf-8").splitlines()]
    assert event["step_id"] == "cli.arguments"
    assert event["refusal_code"] == "invalid_arguments"

    recovered = invoke(tmp_path, RUN_WITHOUT_CONTRACTS, "iqs_feedback_owner", "get-diagnostic",
                       event["details_ref"], "--state-root", str(outbox.parent.parent))
    assert recovered.returncode == 0, recovered.stderr
    diagnostic = json.loads(recovered.stdout)["diagnostic"]
    assert diagnostic["observation"] == event
    assert diagnostic["chain"][0]["type"] == "SystemExit"
