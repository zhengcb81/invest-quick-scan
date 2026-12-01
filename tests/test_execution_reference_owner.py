"""Use native run references to verify deterministic cold lookup and feedback."""

import json
from pathlib import Path

from iqs_scan.foundation.runtime_feedback import read_operation_failure
from iqs_scan.workbench.dashboard_execution import ExecutionGateway


def _original_reference(root: Path, number: int) -> str:
    run_id = f"run-{number:032x}"
    path = root / f"{run_id}.json"
    path.write_text(
        json.dumps(
            {
                "protocol": "iqs.dashboard_process_reference/1.0.0",
                "run_id": run_id,
                "bundle_id": "original-bundle",
                "bundle_fingerprint": "a" * 64,
                "process_state": "process_exited",
                "launcher_state": "running",
                "started_at": f"2026-11-{number:02d}T12:00:00Z",
            }
        ),
        encoding="utf-8",
    )
    return run_id


def test_filtered_reference_does_not_open_other_durable_runs(tmp_path, monkeypatch):
    root = tmp_path / "states"
    root.mkdir()
    other = _original_reference(root, 1)
    original = _original_reference(root, 2)
    read = Path.read_bytes
    opened = []

    def observe(path):
        if path.parent == root:
            opened.append(path.stem)
        return read(path)

    monkeypatch.setattr(Path, "read_bytes", observe)
    gateway = ExecutionGateway({"state_root": str(root)})
    response = gateway.tasks(run_ids=[original, original], inspect_owner=False)
    assert [row["run_id"] for row in response["tasks"]] == [original]
    assert opened == [original]
    assert other not in opened


def test_original_reference_decode_failure_creates_cold_readable_evidence(tmp_path):
    root = tmp_path / "states"
    root.mkdir()
    run_id = _original_reference(root, 1)
    path = root / f"{run_id}.json"
    original = b'{"run_id":'
    path.write_bytes(original)

    gateway = ExecutionGateway({"state_root": str(root)})
    first = gateway.tasks(run_ids=[run_id], inspect_owner=False)
    task = first["tasks"][0]
    assert task["reference_error"] == "process_reference_corrupt"
    assert task["allowed_actions"] == []
    reference = task["failure_details_ref"]
    evidence = read_operation_failure(root, reference)
    assert evidence["native_run_id"] == run_id
    assert evidence["observation"]["actual"] == "process_reference_corrupt"
    assert any(cause["type"] == "JSONDecodeError" for cause in evidence["chain"])

    cold = ExecutionGateway({"state_root": str(root)})
    assert cold.tasks(run_ids=[run_id], inspect_owner=False)["tasks"][0]["failure_details_ref"] == reference
    assert path.read_bytes() == original


def test_two_corrupt_native_references_keep_distinct_diagnostics_under_one_supervisor(tmp_path, monkeypatch):
    root = tmp_path / "states"
    root.mkdir()
    run_ids = [_original_reference(root, number) for number in (1, 2)]
    for run_id in run_ids:
        (root / f"{run_id}.json").write_bytes(b'{"run_id":')
    monkeypatch.setenv("RESEARCH_FEEDBACK_RUN_ID", "supervisor-original")
    monkeypatch.setenv("RESEARCH_FEEDBACK_ATTEMPT_ID", "supervisor-attempt")

    gateway = ExecutionGateway({"state_root": str(root)})
    tasks = gateway.tasks(run_ids=run_ids, inspect_owner=False)["tasks"]
    by_run_id = {row["run_id"]: row["failure_details_ref"] for row in tasks}
    assert len(set(by_run_id.values())) == 2
    assert set(by_run_id) == set(run_ids)
    for run_id, reference in by_run_id.items():
        evidence = read_operation_failure(root, reference)
        assert evidence["native_run_id"] == run_id
        assert evidence["observation"]["run_id"] == "supervisor-original"
