"""Existing operations commands bind the one source/installed owner statically."""

import json
import os
from pathlib import Path
import subprocess
import sys

import pytest


ROOT = Path(__file__).resolve().parents[1]

CHECK_ENTRY = """
from importlib import import_module
import sys

scripts, name = sys.argv[1:]
sys.path.insert(0, scripts)
entry = import_module(name)
owner = import_module("iqs_scan.tools." + name)
assert entry is not owner and entry.__name__ == name, "legacy file replaced its module: " + name
assert entry.main is owner.main
"""


def invoke(tmp_path, *args):
    environment = dict(os.environ, IQS_FEEDBACK_RUNS_ROOT=str(tmp_path / "diagnostics"))
    return subprocess.run(
        [sys.executable, "-B", "-X", "utf8", *map(str, args)],
        cwd=tmp_path,
        env=environment,
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        check=False,
    )


@pytest.mark.parametrize("name", [
    "bank_manifest_preflight",
    "facts_context_build",
    "identity_contract_cli",
    "route_store_handoff",
    "run_tests",
    "scan_result_check",
])
def test_operations_files_bind_the_owner_without_replacing_the_loaded_module(tmp_path, name):
    result = invoke(tmp_path, "-I", "-c", CHECK_ENTRY, ROOT / "scripts", name)
    assert result.returncode == 0, result.stderr


def test_documented_identity_and_test_plan_commands_are_offline(tmp_path):
    identity = invoke(tmp_path, ROOT / "scripts/identity_contract_cli.py", "--version")
    assert identity.returncode == 0, identity.stderr
    assert "2.2.0" in identity.stdout

    plan = invoke(tmp_path, ROOT / "scripts/run_tests.py", "fast", "--plan")
    assert plan.returncode == 0, plan.stderr
    details = json.loads(plan.stdout)
    assert details["profile"] == "fast"
    assert 0 < details["file_count"] <= details["all_file_count"]
    assert not (tmp_path / "diagnostics").exists()



def test_identity_validator_distinguishes_bad_input_from_missing_installation(tmp_path):
    request = tmp_path / "identity.json"
    request.write_text(json.dumps({"schema_version": "2.2.0", "object_type": "unknown"}), encoding="utf-8")
    program = """
import sys
from pathlib import Path

scripts, working_directory, request = sys.argv[1:]
sys.path.insert(0, scripts)
import iqs_scan
iqs_scan.REPO_ROOT = Path(working_directory)
from iqs_scan.tools.identity_contract_cli import main
raise SystemExit(main(["--input", request, "--schema-version", "2.2.0"]))
"""
    result = invoke(tmp_path, "-I", "-c", program, ROOT / "scripts", tmp_path, request)
    assert result.returncode == 2, result.stderr
    assert json.loads(result.stdout)["errors"] == [
        {"code": "unsupported_object_type", "pointer": "/object_type"},
    ]
