"""B-02: every product route is driven by typed, pure in-memory port doubles.

The workbench request layer used to receive one untyped bag of eight callables,
and no test ever proved that a request could be served by anything other than
the real deployment. These doubles inherit nothing from production code: each
one implements exactly the methods of one ``Protocol`` port and records the
calls it receives. The whole route surface is then dispatched with no disk, no
SQLite connection and no child process available.
"""

from __future__ import annotations

import sqlite3
import subprocess
from pathlib import Path
from typing import Any

import pytest

from iqs_scan.workbench import dashboard_company_projection as projection
from iqs_scan.workbench.dashboard_configuration import ProductError
from iqs_scan.workbench.dashboard_request_context import RequestContext
from iqs_scan.workbench.dashboard_request_ports import (
    DiagnosticPorts,
    ExecutionPorts,
    OwnerPorts,
    RequestPorts,
    WorkPorts,
)
from iqs_scan.workbench.dashboard_requests import DashboardRequest, ResultSnapshots

ENTITY = "ENT_A"
PREPJOB = "prepjob_" + "a" * 32
DELIVERYJOB = "deliveryjob_" + "b" * 32
BATCH = "batch-" + "c" * 32
RUN = "run-" + "d" * 32
CSRF = "csrf-token"
ORIGIN = "http://127.0.0.1:8765"


# --------------------------------------------------------------- port doubles
class _OwnerStatus:
    def __init__(self, calls):
        self._calls = calls

    def status(self) -> dict[str, Any]:
        self._calls.append("owner.status")
        return {"available": True, "network_calls": 0}


class _OwnerSearch:
    def __init__(self, calls):
        self._calls = calls

    def search(self, query="", limit=50, offset=0, filters=None, *, conditions=None,
               condition_combine="all", snapshot=None, view="all_relevant"):
        self._calls.append("owner.search")
        return {"rows": [], "total": 0, "snapshot": {"ordered_ids": []}}

    def coverage(self):
        self._calls.append("owner.coverage")
        return {"available": True, "items": []}


class _OwnerEntity:
    def __init__(self, calls):
        self._calls = calls

    def entity(self, entity_id):
        self._calls.append("owner.entity")
        return {"entity": {"entity_id": entity_id}, "entity_id": entity_id, "groups": []}

    def entity_view(self, entity_id):
        self._calls.append("owner.entity_view")
        return {"entity_id": entity_id, "detail": {}, "observations": {}}

    def history(self, entity_id):
        self._calls.append("owner.history")
        return {"entity_id": entity_id, "observations": [], "available": True}

    def facts(self, entity_id):
        self._calls.append("owner.facts")
        return {"entity_id": entity_id, "observations": []}


class _OwnerUniverse:
    def __init__(self, calls):
        self._calls = calls

    def universe_list(self, universe_id="default"):
        self._calls.append("owner.universe_list")
        return {"items": [], "universe_id": universe_id}

    def delivery_status(self, package_id=None):
        self._calls.append("owner.delivery_status")
        return {"available": True, "package_id": package_id}

    def universe_preview(self, payload):
        self._calls.append("owner.universe_preview")
        return {"preview_token": "a" * 64}

    def universe_apply(self, payload):
        self._calls.append("owner.universe_apply")
        return {"status": "applied"}


class _OwnerMembership:
    def __init__(self, calls):
        self._calls = calls

    def universe_preview(self, payload):
        self._calls.append("owner.membership_preview")
        return {"preview_token": "a" * 64}

    def membership_request_read(self, payload):
        self._calls.append("owner.membership_read")
        return {"status": "not_found"}

    def membership_request_apply(self, payload):
        self._calls.append("owner.membership_apply")
        return {"request_id": "req-1", "canonical_payload": {}}

    def membership_history(self, payload):
        self._calls.append("owner.membership_history")
        return {"items": []}


class _OwnerCompanyResult:
    def __init__(self, calls):
        self._calls = calls

    def company_result(self, entity_id, result_id=None):
        self._calls.append("owner.company_result")
        return {
            "protocol": projection.PROJECTION_PROTOCOL,
            "projection_version": projection.PROJECTION_VERSION,
            "entity_id": entity_id,
            "read": "result",
            "owner_payload": {
                "protocol": "stockwiki.company_assessment/1",
                "schema_version": "1.0.0",
                "result": None,
                "reason_code": "observation_store_missing",
                "network_calls": 0,
                "llm_calls": 0,
            },
            "network_calls": 0,
            "llm_calls": 0,
        }

    def company_history(self, entity_id, limit=20, offset=0):
        self._calls.append("owner.company_history")
        return {
            "protocol": projection.PROJECTION_PROTOCOL,
            "projection_version": projection.PROJECTION_VERSION,
            "entity_id": entity_id,
            "read": "history",
            "owner_payload": {
                "protocol": "stockwiki.company_assessment/1",
                "schema_version": "1.0.0",
                "registry_state": "available",
                "items": [],
                "page": {"limit": limit, "offset": offset, "total": 0},
                "network_calls": 0,
                "llm_calls": 0,
            },
            "network_calls": 0,
            "llm_calls": 0,
        }


class _OwnerImport:
    def __init__(self, calls):
        self._calls = calls

    def status(self):
        self._calls.append("owner.import.status")
        return {"available": True, "store_id": "store-1"}

    def import_preview(self, payload):
        self._calls.append("owner.import_preview")
        return {"preview_token": "b" * 64}

    def import_apply(self, payload):
        self._calls.append("owner.import_apply")
        return {"status": "imported"}


class _ExecutionRead:
    def __init__(self, calls):
        self._calls = calls

    def status(self):
        self._calls.append("execution.status")
        return {"available": True}

    def settings(self):
        self._calls.append("execution.settings")
        return {"settings": {}}

    def tasks(self, *, inspect_owner=False, limit=50, offset=0):
        self._calls.append("execution.tasks")
        return {"tasks": [], "total": 0}


class _ExecutionWrite:
    def __init__(self, calls):
        self._calls = calls

    def save_settings(self, body):
        self._calls.append("execution.save_settings")
        return {"saved": True}

    def export_delivery(self, body):
        self._calls.append("execution.export_delivery")
        return {"exported": True}

    def preview(self, body):
        self._calls.append("execution.preview")
        return {"can_start": True}

    def start(self, body):
        self._calls.append("execution.start")
        return {"started": True}

    def control(self, task_id, action):
        self._calls.append("execution.control")
        return {"task_id": task_id, "action": action}


class _Preparer:
    def __init__(self, calls):
        self._calls = calls

    def status(self):
        self._calls.append("preparer.status")
        return {"available": True}

    def bank_preview(self, payload):
        self._calls.append("preparer.bank_preview")
        return {"preview_id": "prepare_" + "e" * 32}


class _PreparationJobs:
    def __init__(self, calls):
        self._calls = calls

    def list(self):
        self._calls.append("preparation_jobs.list")
        return {"jobs": [], "total": 0}

    def get(self, job_id):
        self._calls.append("preparation_jobs.get")
        return {"job_id": job_id}

    def submit(self, payload):
        self._calls.append("preparation_jobs.submit")
        return {"attached": False}

    def reconcile(self, job_id):
        self._calls.append("preparation_jobs.reconcile")
        return {"job_id": job_id}

    def abandon(self, job_id):
        self._calls.append("preparation_jobs.abandon")
        return {"job_id": job_id}


class _DeliveryJobs:
    def __init__(self, calls):
        self._calls = calls

    def list(self):
        self._calls.append("delivery_jobs.list")
        return {"jobs": [], "total": 0}

    def get(self, job_id):
        self._calls.append("delivery_jobs.get")
        return {"job_id": job_id}

    def submit(self, payload):
        self._calls.append("delivery_jobs.submit")
        return {"attached": False}

    def control(self, job_id, action):
        self._calls.append("delivery_jobs.control")
        return {"job_id": job_id, "action": action}


class _Batches:
    def __init__(self, calls):
        self._calls = calls

    def list(self, *, limit=50, offset=0):
        self._calls.append("batches.list")
        return []

    def registration_preview(self, payload, *, execution=None):
        self._calls.append("batches.registration_preview")
        return {"can_start": True}

    def start(self, payload, *, execution=None):
        self._calls.append("batches.start")
        return {"batch_id": BATCH}

    def control(self, batch_id, action):
        self._calls.append("batches.control")
        return {"batch_id": batch_id, "action": action}


class _JobFacade:
    def __init__(self, calls):
        self._calls = calls

    def list_jobs(self, *, cursor=None, limit=50):
        self._calls.append("job_facade.list_jobs")
        return {"jobs": [], "next_cursor": None}

    def get_status(self, owner_job_id):
        self._calls.append("job_facade.get_status")
        return {"job_view": {"owner_job_id": owner_job_id}}

    def get_command(self, command_id):
        self._calls.append("job_facade.get_command")
        return {"command": {"command_id": command_id}}

    def submit_run_scan(self, body):
        self._calls.append("job_facade.submit_run_scan")
        return {"attached": False}

    def act(self, owner_job_id, body):
        self._calls.append("job_facade.act")
        return {"replayed": False, "action_result": body["action"]}


class _ReturnVerifier:
    def __init__(self, calls):
        self._calls = calls

    def verify(self, entity_id, return_to):
        self._calls.append("return_verifier.verify")
        return {"confirmed": False}


class _Setup:
    def __init__(self, calls):
        self._calls = calls

    def write(self, body):
        self._calls.append("setup.write")
        return {"config": {}, "revision_sha256": "a" * 64, "editable": True}


DOUBLES = (
    _OwnerStatus, _OwnerSearch, _OwnerEntity, _OwnerUniverse, _OwnerMembership,
    _OwnerCompanyResult, _OwnerImport, _ExecutionRead, _ExecutionWrite, _Preparer,
    _PreparationJobs, _DeliveryJobs, _Batches, _JobFacade, _ReturnVerifier, _Setup,
)


def _request(tmp_path: Path, calls: list[str]) -> DashboardRequest:
    config = {
        "state_root": str(tmp_path / "state"),
        "workspace_kind": "unconfigured",
        "workspace_label": "test",
        "workspace_root": str(tmp_path / "workspace"),
        "universe_id": "default",
        "import_bundles": {},
        "execution_bundles": {},
    }
    context = RequestContext.capture(
        config, "a" * 64, tmp_path / "config.json", CSRF, ORIGIN)
    ports = RequestPorts(
        owner=OwnerPorts(
            status=lambda: _OwnerStatus(calls),
            search=lambda: _OwnerSearch(calls),
            entity=lambda: _OwnerEntity(calls),
            universe=lambda: _OwnerUniverse(calls),
            membership=lambda: _OwnerMembership(calls),
            company_result=lambda: _OwnerCompanyResult(calls),
            import_apply=lambda: _OwnerImport(calls),
        ),
        execution=ExecutionPorts(
            read=lambda: _ExecutionRead(calls),
            write=lambda: _ExecutionWrite(calls),
        ),
        work=WorkPorts(
            preparer=lambda: _Preparer(calls),
            preparation_jobs=lambda: _PreparationJobs(calls),
            delivery_jobs=lambda: _DeliveryJobs(calls),
            batches=lambda: _Batches(calls),
            job_facade=lambda: _JobFacade(calls),
        ),
        diagnostics=DiagnosticPorts(
            return_verifier=lambda: _ReturnVerifier(calls),
            credential_presence=lambda: {"OPENAI_API_KEY": True},
            setup=lambda: _Setup(calls),
        ),
    )
    return DashboardRequest(context, ports, ResultSnapshots())


KEYED_MEMBERSHIP = {
    "action": "add", "universe_id": "default", "entity_id": ENTITY,
    "reason": "requested", "idempotency_key": "key-1",
}

READ_CASES = [
    ("delivery/jobs", "delivery_jobs.list"),
    ("jobs", "job_facade.list_jobs"),
    (f"jobs/{RUN}", "job_facade.get_status"),
    ("jobs/commands/cmd-1", "job_facade.get_command"),
    ("prepare/status", "preparer.status"),
    ("prepare/jobs", "preparation_jobs.list"),
    (f"prepare/jobs/{PREPJOB}", "preparation_jobs.get"),
    ("batches", "batches.list"),
    ("settings", "execution.settings"),
    ("tasks", "execution.tasks"),
    ("coverage", "owner.coverage"),
    (f"entity?id={ENTITY}", "owner.entity"),
    (f"entity-view?id={ENTITY}", "owner.entity_view"),
    (f"history?id={ENTITY}", "owner.history"),
    (f"facts?id={ENTITY}", "owner.facts"),
    (f"link?id={ENTITY}", "owner.history"),
    (f"company/result?id={ENTITY}", "owner.company_result"),
    (f"company/history?id={ENTITY}&limit=5&offset=0", "owner.company_history"),
    ("universe", "owner.universe_list"),
    ("universe/request?request_id=req-1", "owner.membership_read"),
    (f"universe/history?universe_id=default&entity_id={ENTITY}&limit=5", "owner.membership_history"),
    ("delivery?package_id=pkg-1", "owner.delivery_status"),
    ("results?limit=10&offset=0", "owner.search"),
]


@pytest.mark.parametrize(("target", "expected_call"), READ_CASES)
def test_read_routes_use_only_typed_memory_ports(tmp_path, target, expected_call):
    calls: list[str] = []
    request = _request(tmp_path, calls)
    request.dispatch("GET", f"/api/product/{target}", {})
    assert expected_call in calls
    assert not (tmp_path / "state").exists()


def test_status_and_doctor_reads_compose_without_touching_owner(tmp_path):
    calls: list[str] = []
    request = _request(tmp_path, calls)
    status = request.dispatch("GET", "/api/product/status", {})
    assert status["api_version"] == "1.0.0"
    assert status["csrf_token"] == CSRF
    assert status["owner"]["available"] is True
    assert status["execution"]["available"] is True
    assert status["owner_job_facade"]["wire_protocol"] == "iqs-job/1"

    doctor = request.dispatch("GET", "/api/product/doctor", {})
    assert doctor["ready"] is False
    assert "model_policy" in doctor["blocked_reasons"]
    assert doctor["environment_presence"] == {"OPENAI_API_KEY": True}
    assert not (tmp_path / "state").exists()


def test_setup_read_uses_the_captured_configuration(tmp_path):
    calls: list[str] = []
    request = _request(tmp_path, calls)
    view = request.dispatch("GET", "/api/product/setup", {})
    assert view["config"]["workspace_kind"] == "unconfigured"
    assert view["revision_sha256"] == "a" * 64
    assert view["credential_values_returned"] is False
    assert calls == []


PUT_CASES = [
    ("settings", {"model_policy": {}}, "execution.save_settings"),
    ("setup", {"config": {}, "revision_sha256": "a" * 64}, "setup.write"),
]


@pytest.mark.parametrize(("target", "body", "expected_call"), PUT_CASES)
def test_put_routes_use_only_typed_memory_ports(tmp_path, target, body, expected_call):
    calls: list[str] = []
    request = _request(tmp_path, calls)
    request.dispatch("PUT", f"/api/product/{target}", body)
    assert expected_call in calls
    assert not (tmp_path / "state").exists()


POST_CASES = [
    ("tasks/deliver", {"bundle_id": "b1"}, "delivery_jobs.submit"),
    (f"batches/{BATCH}/deliver", {}, "delivery_jobs.submit"),
    (f"delivery/jobs/{DELIVERYJOB}/resume", {}, "delivery_jobs.control"),
    (f"delivery/jobs/{DELIVERYJOB}/abandon", {}, "delivery_jobs.control"),
    ("tasks/export-delivery", {"bundle_id": "b1"}, "execution.export_delivery"),
    ("prepare/preview", {"preview_id": "prepare_" + "e" * 32}, "preparer.bank_preview"),
    ("prepare/apply", {"preview_id": "prepare_" + "e" * 32}, "preparation_jobs.submit"),
    (f"prepare/jobs/{PREPJOB}/reconcile", {}, "preparation_jobs.reconcile"),
    (f"prepare/jobs/{PREPJOB}/abandon", {}, "preparation_jobs.abandon"),
    ("batches/preview", {"bundle_ids": ["b1"]}, "batches.registration_preview"),
    ("batches/start", {"bundle_ids": ["b1"]}, "batches.start"),
    (f"batches/{BATCH}/pause", {}, "batches.control"),
    ("universe/preview", {"action": "add", "entity_id": ENTITY}, "owner.universe_preview"),
    ("universe/apply", {"action": "add", "entity_id": ENTITY}, "owner.universe_apply"),
    ("universe/preview", KEYED_MEMBERSHIP, "owner.membership_preview"),
    ("universe/apply", KEYED_MEMBERSHIP, "owner.membership_apply"),
    ("import/preview", {"bundle_id": "b1"}, "owner.import_preview"),
    ("import/apply", {"bundle_id": "b1"}, "owner.import_apply"),
    ("jobs/submit", {"command_request": {}}, "job_facade.submit_run_scan"),
    (f"jobs/{RUN}/cancel", {"idempotency_key": "key-1"}, "job_facade.act"),
    (f"jobs/{RUN}/resume", {"idempotency_key": "key-1"}, "job_facade.act"),
    (f"jobs/{RUN}/retry", {"idempotency_key": "key-1"}, "job_facade.act"),
    (f"jobs/{RUN}/reconcile", {"idempotency_key": "key-1"}, "job_facade.act"),
    ("tasks/preview", {"bundle_id": "b1"}, "execution.preview"),
    ("tasks/start", {"bundle_id": "b1"}, "execution.start"),
    (f"tasks/{RUN}/inspect", {}, "execution.control"),
    (f"tasks/{RUN}/pause", {}, "execution.control"),
    (f"tasks/{RUN}/resume", {}, "execution.control"),
    (f"tasks/{RUN}/retire", {}, "execution.control"),
    (f"tasks/{RUN}/seal", {}, "execution.control"),
]


@pytest.mark.parametrize(("target", "body", "expected_call"), POST_CASES)
def test_post_routes_use_only_typed_memory_ports(tmp_path, target, body, expected_call):
    calls: list[str] = []
    request = _request(tmp_path, calls)
    request.dispatch("POST", f"/api/product/{target}", body)
    assert expected_call in calls
    assert not (tmp_path / "state").exists()


@pytest.mark.parametrize(("method", "target"), [
    ("GET", "/api/product/not-a-route"),
    ("PUT", "/api/product/not-a-route"),
    ("POST", "/api/product/not-a-route"),
    ("DELETE", "/api/product/results"),
    ("PATCH", "/api/product/settings"),
])
def test_unknown_method_or_route_is_refused_with_405(tmp_path, method, target):
    calls: list[str] = []
    request = _request(tmp_path, calls)
    with pytest.raises(ProductError) as caught:
        request.dispatch(method, target, {})
    assert caught.value.code == "method_or_route_not_allowed"
    assert caught.value.status == 405
    assert calls == []


def test_non_product_path_is_not_found(tmp_path):
    calls: list[str] = []
    request = _request(tmp_path, calls)
    with pytest.raises(ProductError) as caught:
        request.dispatch("GET", "/api/other", {})
    assert caught.value.code == "not_found"
    assert caught.value.status == 404


def test_non_object_body_is_refused_before_routing(tmp_path):
    calls: list[str] = []
    request = _request(tmp_path, calls)
    with pytest.raises(ProductError) as caught:
        request.dispatch("POST", "/api/product/tasks/start", ["not", "an", "object"])
    assert caught.value.code == "invalid_body"
    assert calls == []


def test_credentials_are_refused_on_settings_put(tmp_path):
    calls: list[str] = []
    request = _request(tmp_path, calls)
    with pytest.raises(ProductError) as caught:
        request.dispatch("PUT", "/api/product/settings",
                         {"providers": {"openai": {"api_key": "sk-secret"}}})
    assert caught.value.status == 400
    assert "execution.save_settings" not in calls


def test_dispatch_cannot_open_disk_sqlite_or_subprocess(tmp_path, monkeypatch):
    """The full route surface must run with the real I/O entry points disabled."""

    def _blocked(*_args, **_kwargs):
        raise AssertionError("request dispatch must not perform real I/O")

    monkeypatch.setattr(subprocess, "Popen", _blocked)
    monkeypatch.setattr(subprocess, "run", _blocked)
    monkeypatch.setattr(sqlite3, "connect", _blocked)
    calls: list[str] = []
    request = _request(tmp_path, calls)
    for target, _ in READ_CASES:
        request.dispatch("GET", f"/api/product/{target}", {})
    for target, body, _ in POST_CASES:
        request.dispatch("POST", f"/api/product/{target}", body)
    for target, body, _ in PUT_CASES:
        request.dispatch("PUT", f"/api/product/{target}", body)
    assert not (tmp_path / "state").exists()
    assert not (tmp_path / "workspace").exists()


def test_every_port_double_inherits_nothing_from_production_code():
    """A double must be a pure object: no production class in its MRO."""
    for double in DOUBLES:
        assert double.__mro__[1:] == (object,), double.__name__
