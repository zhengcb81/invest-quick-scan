"""Cold read an archived paid work scope through the real IQS and StockQA ports."""

from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import sys
import time

import pytest

from iqs_scan.workbench._background_process import run_background
from iqs_scan.workbench.dashboard_execution import ExecutionGateway


def _json(path):
    return json.loads(path.read_bytes())


def _save(path, value):
    path.write_text(json.dumps(value, ensure_ascii=False), encoding="utf8")
    return str(path)


def _physical_attempts(path):
    # A restricted test witness from an isolated duplicate of the old ledger.
    with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as connection:
        return connection.execute(
            "SELECT * FROM quick_scan_budget_attempt ORDER BY budget_attempt_id"
        ).fetchall()


@pytest.mark.owner_assets
def test_archived_paid_work_attaches_and_seals_through_its_frozen_native_scope(tmp_path):
    fixture = os.environ.get("IQS_SAVED_PUBLICATION_ROOT")
    owner = os.environ.get("IQS_DASHBOARD_TEST_STOCKQA_ROOT")
    if not fixture or not owner:
        pytest.skip("requires an explicitly supplied archived physical work ledger and StockQA source")
    fixture, owner = Path(fixture), Path(owner)
    source = fixture.parent / "actual-native-catl-profile-01"
    original_deployment = _json(source / "admission-config.json")
    native_task = source / "cold-session/task-bundle.json"
    task = _json(native_task)
    expected_questions = [row["question_id"] for row in task["raw"]["question_refs"]]
    frozen = Path(_json(source / "run-config.json")["bundle"])
    inputs = tmp_path / "inputs" / frozen.name
    inputs.mkdir(parents=True)
    for name in task["raw"]["native_inputs"]:
        shutil.copyfile(frozen / name, inputs / name)
    ledger = tmp_path / "work.sqlite"
    shutil.copyfile(fixture / "fixtures/actual102-uncertain.sqlite", ledger)
    attempts = _physical_attempts(ledger)
    assert attempts
    deployment = _save(tmp_path / "deployment.json", {
        **original_deployment, "work_store": str(ledger), "execution_inputs_root": str(inputs.parent),
        "budget_policy_file": str(tmp_path / "no-current-budget.json"), "runs_dir": str(tmp_path),
    })

    # The real owner locates the archived work. The IQS test never synthesizes a
    # work ID or an old approval file.
    network_free = {key: value for key, value in os.environ.items()
                    if key.upper() in {"SYSTEMROOT", "WINDIR", "PATH", "TEMP", "TMP", "USERPROFILE",
                                       "LOCALAPPDATA", "APPDATA", "COMSPEC", "SYSTEMDRIVE", "PATHEXT"}}
    network_free["PYTHONPATH"] = str(owner)
    proof = run_background([
        sys.executable, "-B", "-X", "utf8", "-m", "src.utils.quick_scan_refresh_admission_cli",
        "--config", deployment, "--native-task-bundle", str(native_task),
    ], cwd=tmp_path, env=network_free, capture_output=True, check=True, timeout=60)
    registration = json.loads(proof.stdout)
    rows = {row["question_id"]: row for row in registration["registration"]["items"]}
    assert registration["API_requests"] == 0 and set(rows) == set(expected_questions)
    assert all(rows[qid]["work_item_id"] for qid in expected_questions)
    ids = [rows[qid]["work_item_id"] for qid in expected_questions]
    scoped = [rows[qid]["subject_ref"] for qid in expected_questions]
    entity_id = scoped[0]["entity_id"]
    assert all(ref["entity_id"] == entity_id for ref in scoped)
    choice = tmp_path / "native-selection.json"
    _save(choice, {"question_ids": expected_questions, "work_item_ids": ids})
    inspection = _save(tmp_path / "inspection.json", {
        "entity_id": entity_id, "question_ids": expected_questions,
        "scope_bindings": {qid: {key: ref[key] for key in ("scope", "scope_id")}
                           for qid, ref in zip(expected_questions, scoped, strict=True)},
    })
    entity = _json(inputs / "identity.json")
    label = entity.get("payload", entity)["canonical_name"]
    bundle = {
        "entity_id": entity_id, "company": label, "provider": task["runtime_profile"]["provider"],
        "manifest": str(inputs / "manifest.json"), "identity_snapshot": str(inputs / "identity.json"),
        "c06_authority": str(inputs / "authority.json"), "owner_config": str(inputs / "owner-config.json"),
        "questions": str(inputs / "questions.json"), "admission_config": deployment,
        "inspection_request": inspection, "runtime_dir": str(tmp_path), "native_work_selection": str(choice),
        "native_work_selection_sha256": hashlib.sha256(choice.read_bytes()).hexdigest(),
    }
    state = tmp_path / "iqs"
    config = {"bundles": {"original-paid": bundle}, "state_root": str(state),
              "stockqa_root": str(owner), "stockqa_python": sys.executable}
    gateway = ExecutionGateway(config)
    run_id = "run-" + "7" * 32
    folder = state / run_id
    folder.mkdir(parents=True)
    _save(state / (run_id + ".json"), {
        "protocol": "iqs.dashboard_process_reference/1.0.0", "run_id": run_id, "bundle_id": "original-paid",
        "entity_id": entity_id, "bundle_fingerprint": gateway.bundle_registration("original-paid")["bundle_fingerprint"],
        "process_state": "process_exited", "launcher_state": "paused", "exit_code": 1,
        "result_path": str(folder / "original-result.json"), "log_path": str(folder / "original-process.log"),
        "recovery_inputs": bundle,
    })
    restarted = ExecutionGateway(config)
    assert restarted.start({"bundle_id": "original-paid"})["run"]["run_id"] == run_id
    assert restarted.start({"bundle_id": "original-paid"})["process_started"] is False
    after_attach = restarted.delivery_registration("original-paid")["delivery_scope"]
    assert after_attach["work_item_ids"] == ids and after_attach["work_store"] == str(ledger)
    recovery = restarted.control(run_id, "seal")
    assert recovery["API_requests"] == 0 and recovery["paid_dispatch_started"] is False
    deadline = time.monotonic() + 45
    while run_id in restarted._processes and time.monotonic() < deadline:
        time.sleep(0.05)
    record = _json(state / (run_id + ".json"))
    assert record["process_state"] == "process_exited", record
    assert record["exit_code"] == 0, record
    result = _json(Path(record["result_path"]))
    assert result["API_requests"] == 0
    assert _physical_attempts(ledger) == attempts
