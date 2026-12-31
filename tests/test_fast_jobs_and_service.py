"""End-to-end tests for the slimmed DashboardService, FastJobManager, and HTTP layer."""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

from iqs_scan.workbench.dashboard_service import DashboardService  # noqa: E402
from iqs_scan.workbench.fast_jobs import FastJobManager  # noqa: E402


def _make_config(tmp_path: Path) -> Path:
    ws = tmp_path / "ws"
    (ws / "data" / "quick_scan").mkdir(parents=True)
    state = tmp_path / "state"
    state.mkdir()
    cfg = tmp_path / "dashboard.local.json"
    cfg.write_text(
        json.dumps(
            {
                "schema_version": "1.0.0",
                "workspace_root": str(ws),
                "workspace_kind": "isolated_research",
                "workspace_label": "slim-test",
                "state_root": str(state),
                "universe_id": "UNI_TEST",
                "execution_bundles": {},
                "import_bundles": {},
                "prepare": {},
                "batch": {"max_concurrency": 1},
                "timeout_seconds": 30,
            }
        ),
        encoding="utf-8",
    )
    return cfg


def test_fast_job_manager_submit_idempotency_list_and_reconcile(tmp_path: Path):
    cfg = _make_config(tmp_path)
    calls: list[dict] = []

    def _fake_runner(config_path, **kwargs):
        calls.append({"config_path": str(config_path), **kwargs})
        return {"status": "ok", "today_spent_usd": 0.0014}

    mgr = FastJobManager(tmp_path / "state", config_path=cfg, iqs_root=ROOT, runner=_fake_runner)
    cmd = {
        "command_id": "cmd-001",
        "idempotency_key": "idem-001",
        "owner": "invest-quick-scan",
        "company": {"entity_id": "ENT_TEST_1"},
        "requested_action": "run_scan",
        "explicit_scope": {"stage": "basic"},
        "as_of": "2026-12-31",
        "limits_ref": None,
    }
    res1 = mgr.submit_run_scan({"command_request": cmd})
    job_id = res1["job_view"]["owner_job_id"]
    assert job_id.startswith("run-")
    assert res1["job_view"]["command_id"] == "cmd-001"

    # Idempotent replay returns exact same job_id
    res2 = mgr.submit_run_scan({"command_request": cmd})
    assert res2["job_view"]["owner_job_id"] == job_id

    # Wait briefly for background thread to settle
    for _ in range(50):
        st = mgr.get_status(job_id)
        if st["job_view"]["status"] == "succeeded":
            break
        time.sleep(0.05)
    assert mgr.get_status(job_id)["job_view"]["status"] == "succeeded"
    assert mgr.get_command("cmd-001")["job_view"]["owner_job_id"] == job_id
    assert calls and calls[0]["entity_ids"] == ["ENT_TEST_1"]

    listed = mgr.list_jobs(limit=10)
    assert listed["page"]["total"] == 1
    assert listed["items"][0]["owner_job_id"] == job_id


def test_dashboard_service_health_status_and_jobs_routes(tmp_path: Path):
    cfg = _make_config(tmp_path)

    class _FakeOwner:
        def status(self):
            return {"available": True}

        def universe_list(self, uid):
            return {"protocol": "iqs.dashboard.owner/1.0.0", "universe": {"universe_id": uid, "name": uid}, "members": [], "member_count": 0}

    mgr = FastJobManager(
        tmp_path / "state",
        config_path=cfg,
        iqs_root=ROOT,
        runner=lambda *_a, **_kw: {"status": "ok", "today_spent_usd": 0.0},
    )
    svc = DashboardService(root=ROOT, config_path=cfg, owner_factory=lambda _c: _FakeOwner(), job_manager=mgr)

    r_health = svc.respond("GET", "/api/product/health")
    assert r_health.status == 200 and r_health.payload["data"]["status"] == "ok"

    r_status = svc.respond("GET", "/api/product/status")
    assert r_status.status == 200
    assert r_status.payload["data"]["api_version"] == "1.0.0"
    assert r_status.payload["data"]["execution"]["engine"] == "fast_direct"
    assert r_status.payload["data"]["owner_job_facade"]["wire_protocol"] == "iqs-job/1"

    r_uni = svc.respond("GET", "/api/product/universe")
    assert r_uni.status == 200 and r_uni.payload["data"]["member_count"] == 0

    r_jobs = svc.respond("GET", "/api/product/jobs")
    assert r_jobs.status == 200 and r_jobs.payload["data"]["items"] == []
