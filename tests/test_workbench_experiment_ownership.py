"""The Workbench reads configured presence and experiment commands keep their owner."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest
from test_owner_job_cli import call
from test_owner_job_cli import product as _product_fixture

product = _product_fixture


ROOT = Path(__file__).resolve().parents[1]
CHECK_MODULE = """
from importlib import import_module
import sys

scripts, name, operation = sys.argv[1:]
sys.path.insert(0, scripts)
entry = import_module(name)
owner = import_module("iqs_scan.experiments." + name)
assert entry is not owner and entry.__name__ == name, "legacy module was replaced: " + name
assert getattr(entry, operation) is getattr(owner, operation)
"""


@pytest.mark.parametrize(("name", "operation"), [
    ("accuracy_report", "main"),
    ("applic_pipeline_check", "main"),
    ("batching_benchmark_report", "main"),
    ("mimo_json_mode_probe", "cli"),
    ("pipeline_review_pack", "main"),
])
def test_existing_experiment_file_keeps_the_declared_owner(tmp_path, name, operation):
    result = subprocess.run(
        [sys.executable, "-I", "-B", "-X", "utf8", "-c", CHECK_MODULE, str(ROOT / "scripts"), name, operation],
        cwd=tmp_path, text=True, capture_output=True, timeout=20,
        env={**os.environ, "IQS_FEEDBACK_RUNS_ROOT": str(tmp_path / "runs")},
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=False,
    )
    assert result.returncode == 0, result.stderr


def test_doctor_uses_this_deployments_configured_provider_presence(product, monkeypatch):
    service, _, workspace = product
    path = workspace / "config/models.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        "models": [{"id": "provider-a", "api_key_env": "IQS_FIXTURE_MODEL"}],
        "search": [{"id": "search-a", "api_key_env": "IQS_FIXTURE_SEARCH"}],
    }), encoding="utf-8")
    monkeypatch.setenv("IQS_FIXTURE_MODEL", "synthetic-unused")
    monkeypatch.delenv("IQS_FIXTURE_SEARCH", raising=False)

    status, body = call(product, path="/api/product/doctor")
    assert status == 200 and body["ok"]
    doctor = body["data"]
    assert doctor["environment_presence"] == {"IQS_FIXTURE_MODEL": True, "IQS_FIXTURE_SEARCH": False}
    assert doctor["API_requests"] == doctor["network_calls"] == 0
    assert "synthetic-unused" not in json.dumps(body)


@pytest.mark.parametrize(("document", "cause_type"), [
    ("{invalid", "JSONDecodeError"),
    ("[]", "ValueError"),
])
def test_doctor_logs_invalid_provider_configuration_as_optional_diagnostic(product, monkeypatch, document, cause_type):
    service, _, workspace = product
    path = workspace / "config/models.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(document, encoding="utf-8")
    outbox = workspace / "fixture-f4.jsonl"
    monkeypatch.setenv("RESEARCH_FEEDBACK_OUT", str(outbox))

    status, body = call(product, path="/api/product/doctor")
    assert status == 200 and body["ok"]
    report = body["data"]
    assert report["environment_presence"] == {} and report["API_requests"] == 0
    evidence = [json.loads(line) for line in outbox.read_text(encoding="utf-8").splitlines()]
    matches = [event for event in evidence if event["step_id"] == "doctor.provider_presence"]
    diagnostic, = matches
    state = Path(service.config["state_root"])
    from iqs_scan.foundation.api import read_operation_failure
    original = read_operation_failure(state, diagnostic["details_ref"])
    assert original["chain"][0]["type"] == cause_type


def test_experiment_input_failure_can_be_cold_read_without_restarting_it(tmp_path):
    outbox = tmp_path / "f4.jsonl"
    runs = tmp_path / "runs"
    env = {**os.environ, "RESEARCH_FEEDBACK_OUT": str(outbox), "IQS_FEEDBACK_RUNS_ROOT": str(runs)}

    def run(*args):
        return subprocess.run(
            [sys.executable, "-B", "-X", "utf8", *map(str, args)], cwd=tmp_path,
            env=env, capture_output=True, timeout=15,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=False,
        )

    result = run(ROOT / "scripts/applic_pipeline_check.py", "--manifest", tmp_path / "missing.json",
                 "--snapshot", tmp_path / "no-snapshot.json")
    assert result.returncode == 3 and not result.stdout
    original, = [json.loads(line) for line in outbox.read_text(encoding="utf-8").splitlines()]
    assert original["step_id"] == "applicability.input"
    recovered = run(ROOT / "scripts/iqs_feedback_owner.py", "get-diagnostic",
                    original["details_ref"], "--state-root", runs / "dashboard-runtime")
    assert recovered.returncode == 0, recovered.stderr
    diagnostic = json.loads(recovered.stdout)["diagnostic"]
    assert any(cause["type"] == "FileNotFoundError" for cause in diagnostic["chain"])
    assert len(outbox.read_text(encoding="utf-8").splitlines()) == 1
