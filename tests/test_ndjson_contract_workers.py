"""Tests for persistent --serve-ndjson workers on subject_dispatch_cli and route_store_handoff."""

from __future__ import annotations

import json
import subprocess
import sys

from iqs_scan import REPO_ROOT


def test_subject_dispatch_cli_serve_ndjson_handles_multiple_requests():
    proc = subprocess.Popen(
        [
            sys.executable,
            "-B",
            "-X",
            "utf8",
            str(REPO_ROOT / "scripts" / "subject_dispatch_cli.py"),
            "--serve-ndjson",
            "--release-root",
            str(REPO_ROOT),
        ],
        cwd=str(REPO_ROOT),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert proc.stdin is not None and proc.stdout is not None
    try:
        # Send two invalid requests and verify persistent worker serves both cleanly without exiting.
        for idx in range(2):
            line = (
                json.dumps(
                    {"operation": "receipt", "value": {"bad": idx}},
                    ensure_ascii=False,
                ).encode("utf-8")
                + b"\n"
            )
            proc.stdin.write(line)
            proc.stdin.flush()
            resp = json.loads(proc.stdout.readline().decode("utf-8"))
            assert resp["returncode"] == 2
            assert resp["output"]["protocol"] == "iqs.subject_dispatch_validation/1.0.0"
            assert resp["output"]["status"] == "rejected"
            assert resp["output"]["API_requests"] == 0
            assert resp["output"]["database_writes"] == 0
            assert resp["output"]["identity_attested"] is False
        proc.stdin.close()
        assert proc.wait(timeout=10) == 0
    finally:
        if proc.poll() is None:
            proc.kill()


def test_route_store_handoff_serve_ndjson_handles_multiple_requests():
    proc = subprocess.Popen(
        [
            sys.executable,
            "-B",
            "-X",
            "utf8",
            str(REPO_ROOT / "scripts" / "route_store_handoff.py"),
            "--serve-ndjson",
            "--root",
            str(REPO_ROOT),
        ],
        cwd=str(REPO_ROOT),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert proc.stdin is not None and proc.stdout is not None
    try:
        for _ in range(2):
            line = (
                json.dumps(
                    {
                        "route_b64": "e30=",
                        "manifest_b64": "e30=",
                        "expected_decision_id": "invalid",
                    }
                ).encode("utf-8")
                + b"\n"
            )
            proc.stdin.write(line)
            proc.stdin.flush()
            resp = json.loads(proc.stdout.readline().decode("utf-8"))
            assert resp["returncode"] == 2
            assert resp["output"]["protocol"] == "iqs.route_store_validation/1.0.0"
            assert resp["output"]["status"] == "rejected"
            assert resp["output"]["error_code"] == "independent_anchor_required"
        proc.stdin.close()
        assert proc.wait(timeout=10) == 0
    finally:
        if proc.poll() is None:
            proc.kill()


def test_query_contract_cli_serve_ndjson_handles_multiple_requests():
    proc = subprocess.Popen(
        [
            sys.executable,
            "-B",
            "-X",
            "utf8",
            str(REPO_ROOT / "scripts" / "query_contract_cli.py"),
            "--serve-ndjson",
            "--release-root",
            str(REPO_ROOT),
        ],
        cwd=str(REPO_ROOT),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert proc.stdin is not None and proc.stdout is not None
    try:
        # 1. Valid operation in persistent session
        req_ok = json.dumps({"operation": "facts-capabilities", "value": {}}).encode("utf-8") + b"\n"
        proc.stdin.write(req_ok)
        proc.stdin.flush()
        resp_ok = json.loads(proc.stdout.readline().decode("utf-8"))
        assert resp_ok["returncode"] == 0
        assert resp_ok["output"]["protocol"] == "iqs.query_validation/1.0.0"
        assert resp_ok["output"]["operation"] == "facts-capabilities"
        assert resp_ok["output"]["status"] == "validated"
        assert resp_ok["output"]["API_requests"] == 0
        assert resp_ok["output"]["database_writes"] == 0
        assert resp_ok["output"]["identity_attested"] is False

        # 2. Rejected operation in the same persistent session does not crash worker
        req_bad = json.dumps({"operation": "request", "value": {"bad": 1}}).encode("utf-8") + b"\n"
        proc.stdin.write(req_bad)
        proc.stdin.flush()
        resp_bad = json.loads(proc.stdout.readline().decode("utf-8"))
        assert resp_bad["returncode"] == 2
        assert resp_bad["output"]["protocol"] == "iqs.query_validation/1.0.0"
        assert resp_bad["output"]["status"] == "rejected"
        assert resp_bad["output"]["error_code"] == "query_contract_rejected"

        # 3. Subsequent valid operation succeeds after rejection
        proc.stdin.write(req_ok)
        proc.stdin.flush()
        resp_ok2 = json.loads(proc.stdout.readline().decode("utf-8"))
        assert resp_ok2["returncode"] == 0
        assert resp_ok2["output"]["status"] == "validated"

        proc.stdin.close()
        assert proc.wait(timeout=10) == 0
    finally:
        if proc.poll() is None:
            proc.kill()


def test_background_worker_parallel_preview_overlaps_and_serializes_apply(tmp_path):
    import threading
    from datetime import datetime, timezone

    from iqs_scan.workbench import background_worker as bw
    from iqs_scan.workbench.dashboard_prepare import PrepareGateway

    state_root = tmp_path / "state"
    ws_root = tmp_path / "ws"
    rt_root = tmp_path / "rt"
    ws_root.mkdir()
    rt_root.mkdir()
    cfg_path = tmp_path / "dashboard.local.json"
    cfg_path.write_text(
        json.dumps(
            {
                "schema_version": "1.0.0",
                "workspace_root": str(ws_root),
                "workspace_kind": "isolated_research",
                "workspace_label": "parallel-test",
                "state_root": str(state_root),
                "runtime_dir": str(rt_root),
                "universe_id": "UNI_PAR",
                "execution_bundles": {},
                "import_bundles": {},
                "prepare": {},
                "batch": {"max_concurrency": 1},
                "timeout_seconds": 30,
            }
        ),
        encoding="utf-8",
    )

    barrier = threading.Barrier(2, timeout=5.0)
    apply_active = 0
    apply_overlap = False
    apply_lock = threading.Lock()
    preview_threads: set[int] = set()

    class _ParallelPrepareGateway(PrepareGateway):
        def bank_preview(self, payload):
            preview_threads.add(threading.get_ident())
            barrier.wait()
            ent = payload["entity_id"]
            return {
                "can_apply": True,
                "can_prepare": True,
                "preview_id": f"prepare_{ent}",
                "preview_token": f"tok_{ent}",
                "gaps": [],
            }

        def apply(self, payload):
            nonlocal apply_active, apply_overlap
            with apply_lock:
                apply_active += 1
                if apply_active > 1:
                    apply_overlap = True
            try:
                pid = payload["preview_id"]
                ent = pid.removeprefix("prepare_")
                return {
                    "status": "prepared",
                    "execution_bundles": [
                        {
                            "bundle_id": f"b_{ent}",
                            "execution_bundle": {
                                "entity_id": ent,
                                "company": ent,
                                "provider": "glm",
                                "questions": str(tmp_path / f"{ent}_q.json"),
                                "manifest": str(tmp_path / f"{ent}_m.json"),
                                "identity_snapshot": str(tmp_path / f"{ent}_i.json"),
                                "c06_authority": str(tmp_path / f"{ent}_a.json"),
                                "owner_config": str(tmp_path / f"{ent}_o.json"),
                                "admission_config": str(tmp_path / f"{ent}_ad.json"),
                                "inspection_request": str(tmp_path / f"{ent}_ir.json"),
                                "runtime_dir": str(rt_root),
                            },
                        }
                    ],
                }
            finally:
                with apply_lock:
                    apply_active -= 1

    class _FakeOwner:
        def universe_list(self, _u):
            return {
                "members": [
                    {"entity_id": "ENT_PAR_1", "membership_status": "active"},
                    {"entity_id": "ENT_PAR_2", "membership_status": "active"},
                ]
            }

        def coverage(self):
            return {"target_questions": 24, "by_entity": {}}

    class _FakeExecution:
        def __init__(self):
            self.bundles = {}

        def replace_registered_bundles(self, bundles):
            self.bundles = dict(bundles)

        def tasks(self, **_kwargs):
            return {"tasks": []}

        def preview(self, payload):
            return {"can_start": True, "work_items": []}

        def start(self, payload):
            bid = payload["bundle_id"]
            return {
                "run": {
                    "run_id": f"run_{bid}",
                    "bundle_id": bid,
                    "process_state": "process_exited",
                    "exit_code": 0,
                }
            }

        def task(self, run_id, **_kwargs):
            return {"run": {"run_id": run_id, "process_state": "process_exited", "exit_code": 0}}

    class _FakeBatch:
        def list(self):
            return {"batches": []}

    def _fake_deliver(bundle_id, **kwargs):
        return {"status": "delivered", "bundle_id": bundle_id}

    report = bw.run_iqs_background_tick(
        cfg_path,
        daily_usd_cap=2.0,
        max_companies=2,
        max_concurrent_companies=2,
        tick_seconds=60,
        min_company_remaining_seconds=0,
        cooldown_days=0,
        poll_interval_seconds=0.05,
        owner_factory=lambda _cfg: _FakeOwner(),
        prepare_factory=lambda _cfg: _ParallelPrepareGateway({}),
        execution_factory=lambda _cfg: _FakeExecution(),
        batch_factory=lambda _e, _d: _FakeBatch(),
        deliver_fn=_fake_deliver,
        spend_reader=lambda _db, **_k: 0,
        now_fn=lambda: datetime(2026, 12, 31, 20, 0, 0, tzinfo=timezone.utc),
        sleep_fn=lambda _s: None,
    )
    assert len(preview_threads) == 2
    assert apply_overlap is False
    assert report["status"] in {"ok", "completed"}
    assert len(report["companies"]) == 2
    assert all(c["status"] == "completed" for c in report["companies"])
