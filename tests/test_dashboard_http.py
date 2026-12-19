"""Product HTTP boundary; ephemeral listener, no model calls or production writes."""
import hashlib
import http.client
import http.server
import json
import socketserver
import sys
import threading
import time
from contextlib import contextmanager
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from iqs_scan.workbench.dashboard_http import product_handler
from iqs_scan.workbench.dashboard_owner import DashboardOwnerError
from iqs_scan.workbench.dashboard_service import DashboardService, ProductError


class LoopbackServer(http.server.ThreadingHTTPServer):
    def server_bind(self):
        # Keep the literal loopback fixture independent of DNS and OS settings.
        socketserver.TCPServer.server_bind(self)
        self.server_name, self.server_port = self.server_address


@pytest.mark.parametrize(("status", "retain", "switch_deployment"), [
    (200, True, False), (409, True, False), (200, False, False), (409, True, True),
])
def test_real_peer_reset_during_json_delivery_preserves_original_owner_failure(
    tmp_path, monkeypatch, capsys, status, retain, switch_deployment,
):
    import os
    import select
    import socket
    import struct

    from iqs_scan.foundation.api import read_operation_failure

    native = tmp_path / "native"
    outbox = tmp_path / "outbox"
    if not retain:
        native.write_bytes(b"native sink unavailable")
        outbox.write_bytes(b"external sink unavailable")
    for key in ("RESEARCH_FEEDBACK_RUN_ID", "RESEARCH_FEEDBACK_ATTEMPT_ID", "RESEARCH_FEEDBACK_OUT"):
        monkeypatch.delenv(key, raising=False)
    monkeypatch.setenv("RESEARCH_FEEDBACK_DIR", str(outbox))

    entered, release, finished = threading.Event(), threading.Event(), threading.Event()
    dispatched, started, unhandled = [], [], []

    class FixtureOwner(Owner):
        def coverage(self):
            dispatched.append(self.config["workspace_root"])
            entered.set()
            if not release.wait(4):
                raise TimeoutError("test did not arrange the peer reset")
            if status == 409:
                raise ProductError("fixture_original_refusal", "fixture private value", 409)
            return {"data": "fixture"}

    class BaseHandler(http.server.BaseHTTPRequestHandler):
        def send_response(self, code, message=None):
            started.append(code)
            return super().send_response(code, message)

        def log_message(self, *args):
            pass

    class Server(LoopbackServer):
        accepted_socket = None

        def process_request_thread(self, request, client_address):
            self.accepted_socket = request
            try:
                super().process_request_thread(request, client_address)
            finally:
                finished.set()

        def handle_error(self, request, client_address):
            unhandled.append(sys.exc_info()[0].__name__)
            super().handle_error(request, client_address)

    config = tmp_path / "dashboard.json"
    workspace = str(tmp_path / "original-workspace")
    replacement = tmp_path / "replacement-native"
    config.write_text(json.dumps({"state_root": str(native), "workspace_root": workspace}), encoding="utf-8")
    class IdleExecution(Execution):
        def active_references(self):
            return {"items": []}

    service = DashboardService(tmp_path, config_path=config, owner_factory=FixtureOwner, execution_factory=IdleExecution)
    handler = product_handler(BaseHandler, service)
    with Server(("127.0.0.1", 0), handler) as server:
        worker = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": .03}, daemon=True)
        worker.start()
        try:
            with socket.create_connection(server.server_address, timeout=3) as peer:
                port = server.server_address[1]
                request = f"GET /api/product/coverage HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\nConnection: close\r\n\r\n"
                peer.sendall(request.encode("ascii"))
                assert entered.wait(3)
                if switch_deployment:
                    _, existing = service.dispatch("GET", "/api/product/setup")
                    setup = existing["data"]
                    switched, _ = service.dispatch("PUT", "/api/product/setup", {
                        "config": {**setup["config"], "state_root": str(replacement),
                                   "workspace_root": str(tmp_path / "replacement-workspace")},
                        "revision_sha256": setup["revision_sha256"],
                    })
                    assert switched == 200
                peer.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER,
                                struct.pack("HH" if os.name == "nt" else "ii", 1, 0))
            assert select.select([server.accepted_socket], [], [], 3)[0]
            release.set()
            assert finished.wait(3)
        finally:
            release.set()
            server.shutdown()
            worker.join(3)
        assert not worker.is_alive()

    assert dispatched == [workspace]
    if switch_deployment:
        assert not list(replacement.rglob("*.jsonl")), "the original operation was recorded in the replacement deployment"
    assert started == [status]
    stderr = capsys.readouterr().err
    if not retain:
        assert stderr.count("IQS failure tracking incomplete") == 1
        assert native.read_bytes() == b"native sink unavailable"
        assert outbox.read_bytes() == b"external sink unavailable"
    else:
        receipts = [json.loads(path.read_bytes()) for path in (native / "diagnostics").glob("*.jsonl")]
        response, = [row for row in receipts if row["observation"]["actual"] == "response_delivery_failed"]
        reference = response["observation"]["details_ref"]
        assert read_operation_failure(native, reference) == response
        chain = response["chain"]
        assert chain[0]["family"] == "OSError" and isinstance(chain[0]["errno"], int)
        assert "_reply" in [frame["function"] for frame in chain[0]["frames"]]
        assert response["observation"]["step_id"] == f"http.response/status-{status}"
        assert response["recorded"] and response["feedback_recorded"]
        assert len(list(outbox.glob("*.ready"))) == (2 if status == 409 else 1)
        if status == 409:
            refusal, = [row for row in receipts if row["observation"]["actual"] == "fixture_original_refusal"]
            for key in ("run_id", "attempt_id"):
                assert response["observation"][key] == refusal["observation"][key]
            assert refusal["observation"]["refusal_code"] == "fixture_original_refusal"
            assert refusal["observation"]["step_id"] == "http.request"
            assert refusal["chain"][0]["type"] == "ProductError"
            assert "fixture private value" not in str(refusal)
        assert "IQS failure tracking incomplete" not in stderr
    assert not unhandled and "Traceback" not in stderr


class Owner:
    def __init__(self, config): self.config = config; self.requests = {}; self.history = []
    def status(self): return {'available': True, 'network_calls': 0}
    def search(self, *args, **kwargs): return {'args': args, 'selection': kwargs, 'snapshot': {'ordered_ids':['e1','e2']}}
    def coverage(self): return {'field_catalog': []}
    def universe_apply(self, body): return {'applied': True, 'payload': body}
    def universe_preview(self, body):
        assert set(body) <= {"action", "universe_id", "entity_id", "reason", "priority", "pin"}
        return {'status': 'preview', 'can_apply': True, 'preview_token': 'preview-1',
                'member': {'version': 0}, 'entity': {'identity_revision': 2}}
    def membership_request_read(self, body):
        key = body.get('idempotency_key')
        value = self.requests.get((body.get('universe_id'), key)) if key else None
        if body.get('request_id'):
            value = next((row for row in self.requests.values()
                          if row['request']['request_id'] == body['request_id']), None)
        return value or {'status': 'not_found'}
    def membership_request_apply(self, body):
        canonical = {key: body[key] for key in ('action', 'universe_id', 'entity_id', 'reason',
                                                 'priority', 'pin', 'expected_member_version',
                                                 'expected_identity_revision')}
        key = (body['universe_id'], body['idempotency_key'])
        existing = self.requests.get(key)
        if existing:
            stored = existing['request']['receipt']
            if stored['canonical_payload'] != canonical:
                raise DashboardOwnerError('idempotency_key_conflict', 'changed request', 409)
            return {**stored, 'idempotent_replay': True}
        receipt = {'protocol': 'stockwiki.membership_request/1.0.0', 'status': 'applied',
                   'request_id': 'REQ_HTTP', 'request_scope': 'ws:default', 'workspace_scope': 'ws',
                   'universe_id': body['universe_id'], 'entity_id': body['entity_id'],
                   'action': body['action'], 'idempotency_key': body['idempotency_key'],
                   'payload_sha256': 'sha-http', 'canonical_payload': canonical,
                   'member_version': 1, 'created_at': '2026-11-12T00:00:00Z',
                   'member': {'entity_id': body['entity_id'], 'version': 1}}
        request = {**receipt, 'receipt': receipt}
        self.requests[(body['universe_id'], body['idempotency_key'])] = {
            'status': 'found', 'request': request}
        self.history = [{'version': 1, 'snapshot': receipt['member']}]
        return receipt
    def membership_history(self, body):
        return {'universe_id': body['universe_id'], 'entity_id': body['entity_id'],
                'items': self.history[:body['limit']], 'total': len(self.history),
                'limit': body['limit'], 'after_version': body['after_version'],
                'version_pin': body['version_pin'] or len(self.history), 'has_more': False,
                'next_after_version': self.history[-1]['version'] if self.history else None}


class Execution:
    def __init__(self, config): self.config = config
    def status(self): return {'available': False, 'blocked_reasons': ['not_configured']}
    def tasks(self, **kwargs): return {'tasks': [{'process_state': 'running', 'launcher_state': 'draining'}]}


@pytest.fixture
def product(tmp_path):
    service = DashboardService(tmp_path, owner_factory=Owner, execution_factory=Execution)
    class Static(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            self.send_response(200); self.end_headers(); self.wfile.write(b'static')
        def log_message(self, *args): pass
    handler = product_handler(Static, service)
    with LoopbackServer(('127.0.0.1', 0), handler) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True); thread.start()
        yield service, server.server_address[1], tmp_path
        server.shutdown(); thread.join(timeout=5)
        assert not thread.is_alive()


def call(product, method='GET', path='/api/product/status', body=None, headers=None, *, timeout=5):
    _, port, _ = product
    connection = http.client.HTTPConnection('127.0.0.1', port, timeout=timeout)
    try:
        connection.request(method, path, body=body, headers=headers or {})
        response = connection.getresponse()
        raw = response.read()
        return response.status, json.loads(raw) if raw.startswith(b'{') else raw
    finally: connection.close()


def write_headers(product):
    service, port, _ = product
    return {'Content-Type': 'application/json', 'X-IQS-CSRF': service.csrf_token, 'Origin': f'http://127.0.0.1:{port}'}


@contextmanager
def _isolated_endpoint(service, root, base_handler=None):
    class QuietHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

    with LoopbackServer(("127.0.0.1", 0),
                        base_handler or product_handler(QuietHandler, service)) as server:
        worker = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": .03}, daemon=True)
        worker.start()
        try:
            yield service, server.server_address[1], root
        finally:
            server.shutdown()
            worker.join(5)
            assert not worker.is_alive()


def test_refusal_drain_reset_stays_with_original_http_request(tmp_path, monkeypatch):
    import os
    import socket
    import struct

    from iqs_scan.foundation.api import read_run_trace

    original = tmp_path / "original-runtime"
    replacement = tmp_path / "replacement-runtime"
    config = tmp_path / "dashboard.json"
    config.write_text(json.dumps({"state_root": str(original)}), encoding="utf-8")
    monkeypatch.setenv("RESEARCH_FEEDBACK_DIR", str(tmp_path / "outbox"))
    for key in ("RESEARCH_FEEDBACK_RUN_ID", "RESEARCH_FEEDBACK_ATTEMPT_ID", "RESEARCH_FEEDBACK_OUT"):
        monkeypatch.delenv(key, raising=False)
    entered, release, finished = threading.Event(), threading.Event(), threading.Event()
    service = DashboardService(tmp_path, config_path=config, owner_factory=Owner)

    class QuietHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

    class ControlledDrain(product_handler(QuietHandler, service)):
        def _drain_rejected_body(self):
            if self.headers.get("Origin") == "https://untrusted.invalid":
                entered.set()
                assert release.wait(5)
            return super()._drain_rejected_body()

        def handle_one_request(self):
            try:
                return super().handle_one_request()
            finally:
                if getattr(self, "headers", {}).get("Origin") == "https://untrusted.invalid":
                    finished.set()

    def write(endpoint, method, path, payload):
        return call(endpoint, method, path, json.dumps(payload), write_headers(endpoint))

    def observations(root):
        return [json.loads(path.read_bytes())["observation"] for path in (root / "diagnostics").glob("*.jsonl")]

    with _isolated_endpoint(service, tmp_path, ControlledDrain) as endpoint:
        port = endpoint[1]
        try:
            with socket.create_connection(("127.0.0.1", port), timeout=3) as peer:
                peer.sendall((f"POST /api/product/universe/apply HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
                              "Origin: https://untrusted.invalid\r\nContent-Length: 2\r\n\r\n").encode("ascii"))
                assert entered.wait(3)
                status, setup = call(endpoint, path="/api/product/setup")
                assert status == 200
                status, switched = write(endpoint, "PUT", "/api/product/setup", {
                    "config": {**setup["data"]["config"], "state_root": str(replacement)},
                    "revision_sha256": setup["data"]["revision_sha256"],
                })
                assert status == 200 and switched["data"]["config"]["state_root"] == str(replacement)
                peer.setsockopt(socket.SOL_SOCKET, socket.SO_LINGER,
                                struct.pack("HH" if os.name == "nt" else "ii", 1, 0))
            release.set()
            assert finished.wait(3)
            status, fresh = call(endpoint, "POST", "/api/product/universe/apply", "{", write_headers(endpoint))
            assert status == 400 and fresh["error"]["code"] == "invalid_json"
        finally:
            release.set()

    original_diagnostics = {row["actual"]: row for row in observations(original)}
    assert set(original_diagnostics) == {"invalid_origin", "response_delivery_failed"}
    refusal = original_diagnostics["invalid_origin"]
    delivery = original_diagnostics["response_delivery_failed"]
    assert (refusal["run_id"], refusal["attempt_id"]) == (delivery["run_id"], delivery["attempt_id"])
    assert {row["details_ref"] for row in read_run_trace(original, refusal["run_id"], refusal["attempt_id"])} == {
        refusal["details_ref"], delivery["details_ref"],
    }
    [fresh_observation] = observations(replacement)
    assert fresh_observation["actual"] == "invalid_json"
    assert fresh_observation["run_id"] != refusal["run_id"]


@pytest.mark.parametrize("resume", [False, True], ids=["submit", "facade-resume"])
def test_running_delivery_uses_admitted_execution_view_after_preparation_adds_bundles(tmp_path, monkeypatch, resume):
    from iqs_scan.workbench.dashboard_execution import ExecutionGateway

    config = tmp_path / "dashboard.json"
    config.write_text(json.dumps({"execution_bundles": {"original": {"entity_id": "ENT_ORIGINAL"}}}),
                      encoding="utf-8")
    entered, release, hold_attempt = threading.Event(), threading.Event(), threading.Event()
    if not resume:
        hold_attempt.set()
    factories, validations, exports, launches, preparations = [], [], [], [], []

    class Receiver(Owner):
        def status(self):
            if hold_attempt.is_set():
                entered.set()
                assert release.wait(7)
            return {"available": True, "store_id": "original-receiver"}

    class Preparer:
        def __init__(self, config):
            self.config = config

        def validate_selection(self, selection):
            assert selection["preview_token"] == "a" * 64

        def apply(self, selection):
            preparations.append(selection["preview_id"])
            return {"status": "prepared", "question_count_total": 1, "execution_bundles": [
                {"bundle_id": "later", "execution_bundle": {"entity_id": "ENT_LATER"}},
            ]}

    def execution_factory(config):
        gateway = ExecutionGateway(config)
        factories.append(gateway)
        return gateway

    def registration(gateway, bundle_id):
        validations.append((bundle_id, tuple(gateway.bundles)))
        return {"bundle_id": bundle_id, "entity_id": "ENT_ORIGINAL", "bundle_fingerprint": "f" * 64}

    def export(gateway, payload):
        exports.append((payload, tuple(gateway.bundles), gateway.state_root))
        if not hold_attempt.is_set():
            return {"status": "partial", "items": [], "import_bundles": {}}
        return {"status": "exported", "items": [{"status": "referenced"}],
                "referenced_question_ids": ["Q_ORIGINAL"], "import_bundles": {}}

    def forbidden_launch(gateway, payload):
        launches.append(payload)
        pytest.fail("original delivery launched new execution")

    monkeypatch.setattr(ExecutionGateway, "delivery_registration", registration)
    monkeypatch.setattr(ExecutionGateway, "delivery_receivers", lambda *_: {"items": [], "consumers": []})
    monkeypatch.setattr(ExecutionGateway, "export_delivery", export)
    monkeypatch.setattr(ExecutionGateway, "start", forbidden_launch)
    service = DashboardService(tmp_path, config_path=config, owner_factory=Receiver, prepare_factory=Preparer,
                               execution_factory=execution_factory)

    def post(endpoint, path, payload):
        status, wire = call(endpoint, "POST", "/api/product/" + path, json.dumps(payload), write_headers(endpoint))
        assert status == 200, wire
        return wire["data"]

    def wait_for_terminal(endpoint, path, select, expected):
        deadline = time.monotonic() + 7
        while time.monotonic() < deadline:
            status, wire = call(endpoint, path="/api/product/" + path)
            assert status == 200, wire
            row = select(wire["data"])
            if row["state"] == expected:
                return row
            time.sleep(.02)
        pytest.fail(f"{path} did not reach {expected}: {row}")

    with _isolated_endpoint(service, tmp_path) as endpoint:
        try:
            selection = {"bundle_id": "original"}
            delivery = post(endpoint, "tasks/deliver", selection)
            job_id = delivery["job"]["job_id"]
            if resume:
                pending = wait_for_terminal(endpoint, "delivery/jobs", lambda result: result["jobs"][0], "partial")
                assert pending["job_id"] == job_id
                hold_attempt.set()
                post(endpoint, f"jobs/{job_id}/resume", {"idempotency_key": "resume-original-delivery"})
            assert entered.wait(4) and not delivery["attached"]
            prepared = post(endpoint, "prepare/apply", {"preview_id": "prepare_" + "e" * 32, "preview_token": "a" * 64})
            wait_for_terminal(endpoint, "prepare/jobs/" + prepared["job"]["job_id"], lambda result: result, "registered")
            status, setup = call(endpoint, path="/api/product/setup")
            assert status == 200 and set(setup["data"]["config"]["execution_bundles"]) == {"original", "later"}
            before_worker_validation = len(validations)
        finally:
            release.set()
        finished = wait_for_terminal(endpoint, "delivery/jobs", lambda result: result["jobs"][0], "completed")
        assert finished["job_id"] == job_id
        # A later public request sees the new registry while attaching the already completed original job.
        replay = post(endpoint, "tasks/deliver", selection)
        assert replay["attached"] and replay["job"]["job_id"] == finished["job_id"]
        assert replay["API_requests"] == finished["model_calls"] == 0

    assert len(factories) == len(preparations) == 1
    assert not launches
    exported = ({"bundle_id": "original"}, ("original",), Path(service.config["state_root"]))
    assert exports == [exported] * (2 if resume else 1)
    admitted = ("original", ("original",))
    assert validations[:before_worker_validation + 1] == [admitted] * (before_worker_validation + 1)
    latest = validations[before_worker_validation + 1:]
    assert latest and set(latest) == {("original", ("original", "later"))}


def test_status_get_is_readonly_and_returns_token(product):
    _, _, root = product
    before = list(root.rglob('*'))
    status, reply = call(product)
    assert status == 200 and reply['data']['csrf_token']
    assert reply['data']['read_has_model_calls'] is False
    assert list(root.rglob('*')) == before
    assert call(product, path='/app.js') == (200, b'static')


def test_health_get_is_fast_readonly_and_enforces_transport_guards(product):
    _, _, root = product
    before = list(root.rglob('*'))
    status, reply = call(product, path='/api/product/health')
    assert status == 200 and reply['ok'] is True
    assert reply['data'] == {'status': 'ok', 'api_only': False, 'ui_served': True}
    assert list(root.rglob('*')) == before
    bad_status, bad_reply = call(product, path='/api/product/health', headers={'Host': 'evil.example'})
    assert bad_status == 403 and bad_reply['error']['code'] == 'invalid_host'


@pytest.mark.parametrize('headers,code', [({'Host':'evil.example'},'invalid_host'),
    ({'Origin':'https://evil.example'},'invalid_origin'), ({'Origin':'null'},'invalid_origin'),
    ({'Sec-Fetch-Site':'cross-site'},'cross_site_request')])
def test_reject_cross_site_and_rebinding(product, headers, code):
    status, reply = call(product, headers=headers)
    assert status == 403 and reply['error']['code'] == code


def test_mutation_requires_token_and_original_route(product):
    status, reply = call(product, 'POST', '/api/product/universe/apply', '{}', {'Content-Type':'application/json'})
    assert status == 403 and reply['error']['code'] == 'csrf_required'
    status, reply = call(product, 'POST', '/api/product/universe/apply', '{"entity_id":"e1"}', write_headers(product))
    assert status == 200 and reply['data']['payload'] == {'entity_id':'e1'}
    assert call(product, 'POST', '/app.js', '{}', write_headers(product))[0] == 405


def test_membership_request_public_routes_replay_and_history_over_http(product):
    semantic = {'action': 'add', 'universe_id': 'default', 'entity_id': 'ENT_HTTP',
                'reason': 'http test', 'priority': 0, 'pin': False}
    request = {**semantic, 'idempotency_key': 'HTTP-1', 'expected_member_version': 0}
    status, preview = call(product, 'POST', '/api/product/universe/preview',
                           json.dumps(request), write_headers(product))
    assert status == 200 and preview['data']['status'] == 'preview'
    status, applied = call(product, 'POST', '/api/product/universe/apply',
                           json.dumps(request), write_headers(product))
    assert status == 200 and applied['data']['status'] == 'applied'
    assert applied['data']['request_protocol'] == 'iqs.dashboard.member_request/1.0.0'

    # A lost-response retry needs no still-current preview token.
    retry = {**request, 'preview_token': 'a previous advisory token'}
    status, replay = call(product, 'POST', '/api/product/universe/apply',
                          json.dumps(retry), write_headers(product))
    assert status == 200 and replay['data']['status'] == 'replayed'
    assert replay['data']['request_id'] == applied['data']['request_id']

    status, receipt = call(product, path='/api/product/universe/request?universe_id=default&idempotency_key=HTTP-1')
    assert status == 200 and receipt['data']['status'] == 'found'
    assert receipt['data']['request']['request_id'] == applied['data']['request_id']
    status, history = call(product, path='/api/product/universe/history?universe_id=default&entity_id=ENT_HTTP')
    assert status == 200 and [row['version'] for row in history['data']['items']] == [1]


@pytest.mark.parametrize('body', ['[]', '{"x":NaN}', '{"x":1,"x":2}', '{', '{"x":'+ '['*1100 + '0' + ']'*1100 + '}'])
def test_malformed_json_never_reaches_owner(product, body):
    status, reply = call(product, 'POST', '/api/product/universe/apply', body, write_headers(product))
    assert status == 400 and reply['error']['code'] == 'invalid_json'


def test_setup_revision_credential_and_active_guard(product):
    service, _, root = product
    status, setup = call(product, path='/api/product/setup')
    assert status == 200
    body = {'config': setup['data']['config'], 'revision_sha256': 'stale'}
    assert call(product, 'PUT', '/api/product/setup', json.dumps(body), write_headers(product))[0] == 409
    body['revision_sha256'] = hashlib.sha256(b'').hexdigest()
    body['config']['api_key'] = 'forbidden-test'
    assert call(product, 'PUT', '/api/product/setup', json.dumps(body), write_headers(product))[0] == 400
    del body['config']['api_key']
    service._gateway('execution')
    assert call(product, 'PUT', '/api/product/setup', json.dumps(body), write_headers(product))[1]['error']['code'] == 'execution_active'
    assert not (root/'config/dashboard.local.json').exists()


def test_saving_identical_persisted_setup_does_not_check_or_interrupt_active_work(tmp_path):
    class Busy(Execution):
        def active_references(self):
            raise AssertionError('an unchanged save must not inspect running work')
    service = DashboardService(tmp_path, owner_factory=Owner, execution_factory=Busy)
    service.config_path.parent.mkdir(parents=True, exist_ok=True)
    service.config_path.write_text(json.dumps(service.config), encoding='utf8')
    service._load()
    execution = service._gateway('execution')
    before = service.config_path.read_bytes(), service.config_path.stat().st_mtime_ns
    body = {'config': service.config, 'revision_sha256': service._config_revision}
    status, reply = service.dispatch('PUT', '/api/product/setup', body)
    assert status == 200, reply
    assert (service.config_path.read_bytes(), service.config_path.stat().st_mtime_ns) == before
    assert service._gateway('execution') is execution
    body['revision_sha256'] = 'stale'
    assert service.dispatch('PUT', '/api/product/setup', body)[1]['error']['code'] == 'stale_setup'


def test_changed_setup_checks_running_references_once_and_keeps_active_guard(tmp_path):
    calls = []
    class Tracked(Execution):
        def active_references(self):
            calls.append('check')
            return {'items': [{'process_state': 'running'}] if len(calls) > 1 else []}
    service = DashboardService(tmp_path, owner_factory=Owner, execution_factory=Tracked)
    body = {'config': {**service.config, 'workspace_label': 'changed'}, 'revision_sha256': service._config_revision}
    assert service.dispatch('PUT', '/api/product/setup', body)[0] == 200
    assert calls == ['check']
    body = {'config': {**service.config, 'workspace_label': 'another'}, 'revision_sha256': service._config_revision}
    assert service.dispatch('PUT', '/api/product/setup', body)[1]['error']['code'] == 'execution_active'
    assert service.config['workspace_label'] == 'changed'


def test_setup_returns_its_own_committed_revision_even_if_a_second_owner_saves_first(tmp_path, monkeypatch):
    from iqs_scan.foundation import file_lock

    class IdleExecution(Execution):
        def active_references(self):
            return {"items": []}

    first = DashboardService(tmp_path, owner_factory=Owner, execution_factory=IdleExecution)
    second = DashboardService(tmp_path, owner_factory=Owner, execution_factory=IdleExecution)
    _, original = first.dispatch("GET", "/api/product/setup")
    real_kernel_lock = file_lock._kernel_lock
    competing = []

    @contextmanager
    def switch_after_unlock(stream):
        with real_kernel_lock(stream):
            yield
        if Path(stream.name).name != first.config_path.name + ".lock" or competing:
            return
        competing.append(None)
        _, snapshot = second.dispatch("GET", "/api/product/setup")
        body = {
            "config": {**snapshot["data"]["config"], "workspace_label": "second revision"},
            "revision_sha256": snapshot["data"]["revision_sha256"],
        }
        competing[0] = second.dispatch("PUT", "/api/product/setup", body)

    monkeypatch.setattr(file_lock, "_kernel_lock", switch_after_unlock)
    body = {
        "config": {**original["data"]["config"], "workspace_label": "first revision"},
        "revision_sha256": original["data"]["revision_sha256"],
    }
    first_code, result = first.dispatch("PUT", "/api/product/setup", body)
    assert first_code == 200, result
    assert competing[0][0] == 200, competing
    assert result["data"]["config"]["workspace_label"] == "first revision"
    _, successor = first.dispatch("GET", "/api/product/setup")
    assert successor["data"]["config"]["workspace_label"] == "second revision"
    assert successor["data"]["revision_sha256"] == competing[0][1]["data"]["revision_sha256"]
    assert successor["data"]["revision_sha256"] != result["data"]["revision_sha256"]


def test_condition_and_query_validation(tmp_path):
    service = DashboardService(tmp_path, owner_factory=Owner, execution_factory=Execution)
    for query in ("limit=nope", "filters=%5B%5D"):
        status, reply = service.dispatch("GET", f"/api/product/results?{query}")
        assert (status, reply["error"]["code"]) == (400, "invalid_query")

    target = (
        "/api/product/results?conditions="
        "%5B%7B%22field%22%3A%22IQS_01%22%2C%22op%22%3A%22gte%22%2C%22value%22%3A8%7D%5D"
        "&condition_combine=any"
    )
    status, reply = service.dispatch("GET", target)
    assert status == 200 and reply["data"]["selection"]["conditions"][0]["value"] == 8
    assert reply["data"]["selection"]["condition_combine"] == "any"


def test_original_snapshot_is_bound_to_filters_and_config(product):
    status, reply = call(product, path='/api/product/results?view=quality')
    token = reply['data']['snapshot_token']
    assert status == 200
    status, page = call(product, path=f'/api/product/results?view=quality&offset=50&snapshot_token={token}')
    assert status == 200 and page['data']['selection']['snapshot'] == {'ordered_ids':['e1','e2']}
    assert page['data']['selection']['view'] == 'quality'
    assert page['data']['snapshot_token'] == token
    status, other = call(product, path=f'/api/product/results?view=recovery&offset=50&snapshot_token={token}')
    assert status == 200 and other['data']['selection']['snapshot'] is None
    assert other['data']['selection']['view'] == 'recovery'
    assert other['data']['args'][2] == 50
    assert other['data']['snapshot_token'] != token
    assert other['data']['snapshot_refreshed'] is True
    assert reply['data']['snapshot_refreshed'] is False
    assert page['data']['snapshot_refreshed'] is False
    status, again = call(product, path=f'/api/product/results?view=quality&offset=50&snapshot_token={token}')
    assert status == 200 and again['data']['snapshot_token'] == token

    status, unbound = call(product, path='/api/product/results?offset=50')
    assert status == 200 and unbound['data']['selection']['snapshot'] is None
    assert unbound['data']['args'][2] == 50
    assert unbound['data']['snapshot_token'] not in {token, other['data']['snapshot_token']}
    assert unbound['data']['snapshot_refreshed'] is True


def test_old_unbound_snapshot_refreshes_instead_of_crashing(tmp_path):
    service = DashboardService(tmp_path, owner_factory=Owner)
    status, reply = service.dispatch('GET', '/api/product/results')
    assert status == 200
    token = reply['data']['snapshot_token']
    service._snapshots._entries[token].pop('config_revision')
    status, reply = service.dispatch('GET', f'/api/product/results?offset=1&snapshot_token={token}')
    assert status == 200 and reply['data']['selection']['snapshot'] is None
    assert reply['data']['snapshot_token'] != token and reply['data']['snapshot_refreshed'] is True


def test_expired_snapshot_rebuilds_real_http_page_with_current_order_and_exact_selection(tmp_path, monkeypatch):
    from types import SimpleNamespace
    from urllib.parse import urlencode

    from iqs_scan.workbench import dashboard_requests

    clock = [10.0]
    monkeypatch.setattr(dashboard_requests, "time", SimpleNamespace(monotonic=lambda: clock[0]))
    executions = []
    rows = ["ENT_A", "ENT_B", "ENT_C"]
    searches = []

    class RecordingOwner(Owner):
        def search(self, query, limit, offset, **kwargs):
            searches.append((query, limit, offset, kwargs))
            assert query == "ABC"
            assert kwargs["filters"] == {"market": "HK"}
            assert kwargs["conditions"] == [{"field": "IQS_01", "op": "gte", "value": 8}]
            assert kwargs["condition_combine"] == "any" and kwargs["view"] == "pending"
            snapshot = kwargs["snapshot"]
            ordered = snapshot["ordered_ids"] if snapshot is not None else list(rows)
            return {
                "rows": [{"entity_id": entity, "ticker": "ABC", "display_name": "Same name"}
                         for entity in ordered[offset:offset + limit]],
                "scope": "query_only",
                "next_offset": offset + limit if offset + limit < len(ordered) else None,
                "snapshot": {"ordered_ids": ordered},
                "network_calls": 0,
                "llm_calls": 0,
            }

    def execution_factory(config):
        executions.append(config)
        pytest.fail("pagination entered the execution gateway")

    class Handler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

    service = DashboardService(tmp_path, owner_factory=RecordingOwner, execution_factory=execution_factory)
    params = {
        "query": "ABC", "filters": json.dumps({"market": "HK"}), "limit": 1,
        "conditions": json.dumps([{"field": "IQS_01", "op": "gte", "value": 8}]),
        "condition_combine": "any", "view": "pending",
    }
    with LoopbackServer(("127.0.0.1", 0), product_handler(Handler, service)) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        target = (service, server.server_address[1], tmp_path)

        def page(**fields):
            status, reply = call(target, path="/api/product/results?" + urlencode({**params, **fields}))
            assert status == 200, reply
            data = reply["data"]
            assert data["network_calls"] == data["llm_calls"] == 0
            return data

        try:
            first = page()
            old = first["snapshot_token"]
            assert first["rows"][0]["entity_id"] == "ENT_A"
            rows[:] = ["ENT_C", "ENT_A", "ENT_B"]
            stable = page(offset=1, snapshot_token=old)
            assert stable["rows"][0]["entity_id"] == "ENT_B"
            assert stable["snapshot_token"] == old

            clock[0] += 901
            fresh = page(offset=1, snapshot_token=old)
            renewed = fresh["snapshot_token"]
            assert renewed != old and fresh["snapshot_refreshed"] is True
            assert stable["snapshot_refreshed"] is False
            assert fresh["rows"][0]["entity_id"] == "ENT_A"
            latest = page(offset=2, snapshot_token=renewed)
            assert latest["rows"][0]["entity_id"] == "ENT_B"
            assert latest["snapshot_token"] == renewed and latest["snapshot_refreshed"] is False
        finally:
            server.shutdown()
            thread.join(timeout=5)
    assert not thread.is_alive()
    assert [request[3]["snapshot"] is None for request in searches] == [True, False, True, False]
    assert executions == []


def test_finished_process_allows_setup_and_unknown_process_blocks_even_on_first_access(tmp_path):
    class Finished(Execution):
        def tasks(self, **kwargs): return {'tasks':[{'process_state':'process_exited','launcher_state':'running'}]}
    finished = DashboardService(tmp_path, owner_factory=Owner, execution_factory=Finished)
    body = {'config': finished.config, 'revision_sha256': hashlib.sha256(b'').hexdigest()}
    assert finished.dispatch('PUT','/api/product/setup',body)[0] == 200
    gateway_creations = []

    class Unknown(Execution):
        def __init__(self, config):
            super().__init__(config)
            gateway_creations.append(self)

        def tasks(self, **kwargs): return {'tasks':[{'process_state':'needs_original_inspection'}]}
    unknown = DashboardService(tmp_path, owner_factory=Owner, execution_factory=Unknown)
    assert gateway_creations == []
    body={'config':{**unknown.config,'workspace_label':'actual-change'},'revision_sha256':unknown._config_revision}
    assert unknown.dispatch('PUT','/api/product/setup',body)[0] == 409
    assert len(gateway_creations) == 1


@pytest.mark.parametrize('mapping', [False, True])
@pytest.mark.parametrize('can_apply', [True, False])
def test_import_reconciles_exact_receipt_and_declares_missing_mapping(tmp_path, mapping, can_apply):
    events=[]
    class ImportOwner(Owner):
        def status(self): return {'available':True,'store_id':'independent-owner-store'}
        def import_preview(self, body): return {'can_apply':can_apply,'preview_token':'bound-preview'}
        def import_apply(self, body):
            events.append('import')
            return {'status':'rejected_or_conflict','receipt':{'acks':[{'status':'rejected'}]}}
    class AckExecution(Execution):
        def tasks(self, **kwargs): return {'tasks':[]}
        def bind_delivery_consumer(self, bundle, target, source):
            events.append('bind')
            assert target['store_id']=='independent-owner-store' and source.startswith('dashboard-owner-status:')
        def acknowledge_delivery(self, bundle, receipt):
            events.append('ack')
            assert receipt=={'acks':[{'status':'rejected'}]}
            return {'status':'owner_rejected','items':[{'state':'rejected'}],'API_requests':0}
    config = tmp_path / "import-config.json"
    bundles = {'B': {'work_store': str(tmp_path/'registered.sqlite'), 'work_item_ids': {'obs': 'WORK'}}} if mapping else {}
    config.write_text(json.dumps({"import_bundles": bundles}), encoding="utf-8")
    service = DashboardService(tmp_path, config_path=config, owner_factory=ImportOwner, execution_factory=AckExecution)
    status,reply=service.dispatch('POST','/api/product/import/apply',{'bundle_id':'B','preview_token':'bound-preview'})
    assert status==200
    assert events==(['bind','import','ack'] if mapping else ['import'])
    assert reply['data']['ack_reconciliation']['status']==('owner_rejected' if mapping else 'not_configured')
def test_existing_seal_control_route_forwards_only_empty_explicit_request(product,monkeypatch):
    service,_,_=product
    forwarded=[]
    execution=service._gateway('execution')
    monkeypatch.setattr(execution,'control',lambda run_id,action:forwarded.append((run_id,action)) or {'status':'started','API_requests':0},raising=False)
    status,reply=call(product,'POST','/api/product/tasks/run-original/seal','{}',write_headers(product))
    assert status==200 and reply['data']['status']=='started'
    assert forwarded==[('run-original','seal')]
    assert call(product,'POST','/api/product/tasks/run-original/seal','{"command":"forbidden"}',write_headers(product))[0]==400
    assert len(forwarded)==1


def test_slow_owner_read_does_not_block_setup_or_pause(tmp_path):
    entered, release = threading.Event(), threading.Event()
    replies = []
    class SlowOwner(Owner):
        def coverage(self):
            entered.set()
            assert release.wait(3)
            return {'workspace': self.config['workspace_root']}
    class Controls(Execution):
        def control(self, run_id, action):
            return {'run_id': run_id, 'action': action}
    service = DashboardService(tmp_path, owner_factory=SlowOwner, execution_factory=Controls)
    reader = threading.Thread(target=lambda: replies.append(service.dispatch('GET', '/api/product/coverage')))
    reader.start()
    try:
        assert entered.wait(2)
        finished = threading.Event()
        def unrelated():
            replies.append(service.dispatch('GET', '/api/product/setup'))
            replies.append(service.dispatch('POST', '/api/product/tasks/run-existing/pause'))
            finished.set()
        other = threading.Thread(target=unrelated)
        other.start()
        try:
            assert finished.wait(1), 'slow read held the entire service lock'
        finally:
            release.set()
            other.join(3)
        assert not other.is_alive()
    finally:
        release.set()
        reader.join(3)
    assert not reader.is_alive()
    assert all(status == 200 for status, _ in replies)


@pytest.mark.parametrize('action', ['preview', 'start'])
def test_slow_execution_leaves_reads_available_and_protects_mutation_target(tmp_path, action):
    entered, release, read_done = threading.Event(), threading.Event(), threading.Event()
    replies = {}

    class SlowExecution(Execution):
        def active_references(self):
            return {'items': []}

        def preview(self, body):
            entered.set()
            assert release.wait(5)
            return {'workspace': self.config['workspace_root']}

        start = preview

    service = DashboardService(tmp_path, owner_factory=Owner, execution_factory=SlowExecution)
    original = service.config['workspace_root']
    replacement = str(tmp_path / 'replacement')
    setup_body = {'config': {**service.config, 'workspace_root': replacement},
                  'revision_sha256': service._config_revision}

    def command():
        replies['command'] = service.dispatch('POST', '/api/product/tasks/' + action)

    def read_and_switch():
        replies['read'] = service.dispatch('GET', '/api/product/setup')
        replies['results'] = service.dispatch('GET', '/api/product/results')
        replies['switch'] = service.dispatch('PUT', '/api/product/setup', setup_body)
        read_done.set()

    worker = threading.Thread(target=command)
    reader = threading.Thread(target=read_and_switch)
    worker.start()
    try:
        assert entered.wait(2)
        reader.start()
        assert read_done.wait(2), 'slow execution blocked unrelated reads or configuration handling'
        assert replies['read'][0] == replies['results'][0] == 200
        assert replies['read'][1]['data']['config']['workspace_root'] == original
        if action == 'start':
            assert replies['switch'][0] == 409
            assert replies['switch'][1]['error']['code'] == 'execution_active'
        else:
            assert replies['switch'][0] == 200
    finally:
        release.set()
        worker.join(6)
        if reader.ident is not None:
            reader.join(6)
    assert not worker.is_alive() and not reader.is_alive()
    assert replies['command'][0] == 200
    assert replies['command'][1]['data']['workspace'] == original
    if action == 'start':
        assert service.dispatch('PUT', '/api/product/setup', setup_body)[0] == 200


def test_read_keeps_original_deployment_during_config_change_and_snapshot_cannot_cross(tmp_path):
    entered, release = threading.Event(), threading.Event()
    replies = []
    class SlowOwner(Owner):
        def search(self, *args, **kwargs):
            if not kwargs.get('snapshot'):
                entered.set()
                assert release.wait(3)
            return {'workspace': self.config['workspace_root'], 'applied_snapshot': kwargs.get('snapshot'),
                    'snapshot': {'ordered_ids': [Path(self.config['workspace_root']).name]}}
    class Idle(Execution):
        def active_references(self): return {'items': []}
    config = tmp_path / "original-config.json"
    config.write_text(json.dumps({"workspace_root": str(tmp_path / "original")}), encoding="utf-8")
    service = DashboardService(tmp_path, config_path=config, owner_factory=SlowOwner, execution_factory=Idle)
    reader = threading.Thread(target=lambda: replies.append(service.dispatch('GET', '/api/product/results')))
    reader.start()
    try:
        assert entered.wait(2)
        finished = threading.Event()
        config_replies = []
        def change():
            config_replies.append(service.dispatch('PUT', '/api/product/setup', {
                'config': {**service.config, 'workspace_root': str(tmp_path / 'replacement')},
                'revision_sha256': service._config_revision}))
            finished.set()
        writer = threading.Thread(target=change)
        writer.start()
        try:
            assert finished.wait(1), 'read must not hold the setup lock during owner I/O'
        finally:
            release.set()
            writer.join(3)
        assert config_replies[0][0] == 200, config_replies
    finally:
        release.set()
        reader.join(3)
    assert not reader.is_alive()
    status, result = replies[0]
    assert status == 200 and result['data']['workspace'] == str(tmp_path / 'original')
    token = result['data']['snapshot_token']
    status, result = service.dispatch('GET', f'/api/product/results?offset=50&snapshot_token={token}')
    assert status == 200, result
    assert result['data']['workspace'] == str(tmp_path / 'replacement')
    assert result['data']['applied_snapshot'] is None
    assert result['data']['snapshot']['ordered_ids'] == ['replacement']
    assert result['data']['snapshot_token'] != token and result['data']['snapshot_refreshed'] is True


@pytest.mark.parametrize('document', ['{', '[]', '{"runs":{}}', '{"runs":["bad-row"]}'])
def test_entity_reads_ignore_ui_generated_answers(tmp_path, monkeypatch, document):
    class FormalOwner(Owner):
        def entity(self, entity_id): return {'entity': {'entity_id': entity_id}, 'groups': ['formal']}
        def entity_view(self, entity_id): return {'entity': self.entity(entity_id), 'temporal_shadow': {}}
    service = DashboardService(tmp_path, owner_factory=FormalOwner)
    source = tmp_path/'ui/src/generated/answers.json'
    source.parent.mkdir(parents=True)
    source.write_text(document, encoding='utf8')
    original = Path.read_text
    def read(path, *args, **kwargs):
        if path == source:
            raise AssertionError('IQS product route read a UI-owned answer file')
        return original(path, *args, **kwargs)
    monkeypatch.setattr(Path, 'read_text', read)
    for endpoint in ('entity', 'entity-view'):
        status, reply = service.dispatch('GET', f'/api/product/{endpoint}?id=ENT_FORMAL')
        assert status == 200, reply
        formal = reply['data']['entity'] if endpoint == 'entity-view' else reply['data']
        assert formal['groups'] == ['formal']
        assert 'draft_runs' not in formal and 'draft_source_status' not in formal


def test_new_deployment_defaults_and_template_do_not_select_a_historical_experiment(tmp_path):
    from iqs_scan.workbench.dashboard_service import defaults, validate_config
    for historical in ('runs/r25-live/owner-workspace', 'runs/c16b/native-owner-alphabet-01/owner-workspace'):
        (tmp_path / historical).mkdir(parents=True)
    value = defaults(tmp_path)
    assert value['workspace_root'] == '' and value['iqs_release_root'] == ''
    template = json.loads((Path(__file__).resolve().parents[1]/'examples/dashboard.config.template.json').read_text(encoding='utf8'))
    assert template['workspace_root'] == '' and template['iqs_release_root'] == ''
    explicit = {**value, 'workspace_root': str(tmp_path/'existing'), 'iqs_release_root': str(tmp_path/'existing-release')}
    assert validate_config(explicit, tmp_path)['workspace_root'] == explicit['workspace_root']

def test_owner_and_setup_readers_cannot_change_active_configuration(tmp_path):
    class NestedConfigOwner(Owner):
        def coverage(self):
            self.config["batch"]["max_concurrency"] = 4
            return {"workspace": self.config["workspace_root"]}

    service = DashboardService(tmp_path, owner_factory=NestedConfigOwner)
    supplied_view = service.config
    supplied_view["batch"]["max_concurrency"] = 3
    status, answer = service.dispatch("GET", "/api/product/coverage")
    assert status == 200 and answer["data"]["workspace"] == ""
    status, answer = service.dispatch("GET", "/api/product/setup")
    assert status == 200 and answer["data"]["config"]["batch"]["max_concurrency"] == 1
    assert not service.config_path.exists()

@pytest.mark.parametrize("prior_selection", [
    {"entity_id": "ENT_SHARED"},
    {"entity_id": "ENT_SHARED", "bundle_id": "next"},
], ids=["prior-implicit", "prior-unregistered-name"])
def test_additive_setup_keeps_in_flight_status_and_task_selection_on_their_original_registry(
    tmp_path, monkeypatch, prior_selection,
):
    from concurrent.futures import ThreadPoolExecutor

    from iqs_scan.workbench.dashboard_execution import ExecutionGateway

    state = tmp_path / "jobs"
    state.mkdir()
    original_run = "run-" + "1" * 32
    run_path = state / (original_run + ".json")
    run_path.write_text(json.dumps({
        "protocol": "iqs.dashboard_process_reference/1.0.0",
        "run_id": original_run, "entity_id": "ENT_SHARED", "bundle_id": "original",
        "bundle_fingerprint": "a" * 64, "process_state": "process_exited", "launcher_state": "paused",
    }), encoding="utf-8")
    original_bytes = run_path.read_bytes()
    config = tmp_path / "local.json"
    config.write_text(json.dumps({
        "state_root": str(state),
        "execution_bundles": {"original": {"entity_id": "ENT_SHARED"}},
        "import_bundles": {"import-old": {"entity_id": "ENT_SHARED"}},
    }), encoding="utf-8")

    owner_entered = threading.Event()
    preview_entered = threading.Event()
    release = threading.Event()

    class BlockedOwner(Owner):
        def status(self):
            owner_entered.set()
            assert release.wait(5)
            return super().status()

    production_preview = ExecutionGateway.preview

    def blocked_preview(gateway, payload, **kwargs):
        preview_entered.set()
        assert release.wait(5)
        return production_preview(gateway, payload, **kwargs)

    monkeypatch.setattr(ExecutionGateway, "preview", blocked_preview)
    service = DashboardService(tmp_path, config_path=config, owner_factory=BlockedOwner)

    class QuietHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

    with LoopbackServer(("127.0.0.1", 0), product_handler(QuietHandler, service)) as server:
        thread = threading.Thread(target=server.serve_forever, kwargs={"poll_interval": .04}, daemon=True)
        thread.start()
        endpoint = service, server.server_address[1], tmp_path
        headers = write_headers(endpoint)
        try:
            with ThreadPoolExecutor(max_workers=2) as requests:
                pending_status = requests.submit(call, endpoint)
                pending_preview = requests.submit(call, endpoint, "POST", "/api/product/tasks/preview",
                                                  json.dumps(prior_selection), headers)
                try:
                    assert owner_entered.wait(3) and preview_entered.wait(3)
                    status, setup = call(endpoint, path="/api/product/setup")
                    assert status == 200
                    updated = setup["data"]["config"]
                    updated["execution_bundles"]["next"] = {"entity_id": "ENT_SHARED"}
                    updated["import_bundles"]["import-next"] = {"entity_id": "ENT_SHARED"}
                    changed, _ = call(endpoint, "PUT", "/api/product/setup", json.dumps({
                        "config": updated, "revision_sha256": setup["data"]["revision_sha256"],
                    }), headers)
                    assert changed == 200
                finally:
                    release.set()
                old_status, old = pending_status.result(timeout=5)
                old_preview, selected = pending_preview.result(timeout=5)

            new_status, new = call(endpoint)
            assert old_status == new_status == 200
            assert [item["bundle_id"] for item in old["data"]["owner"]["registered_import_bundles"]] == ["import-old"]
            original_projection = (
                [item["bundle_id"] for item in old["data"]["execution"]["registered_bundles"]],
                old_preview, selected.get("data", {}).get("bundle_id", selected.get("error", {}).get("code")),
            )
            expected_selection = (404, "bundle_unknown") if "bundle_id" in prior_selection else (200, "original")
            assert original_projection == (["original"], *expected_selection)
            assert [item["bundle_id"] for item in new["data"]["owner"]["registered_import_bundles"]] == [
                "import-old", "import-next",
            ]
            assert [item["bundle_id"] for item in new["data"]["execution"]["registered_bundles"]] == [
                "original", "next",
            ]

            def task(action, body):
                return call(endpoint, "POST", "/api/product/tasks/" + action, json.dumps(body), headers)

            latest_implicit, ambiguity = task("preview", {"entity_id": "ENT_SHARED"})
            assert latest_implicit == 409 and ambiguity["error"]["code"] == "bundle_selection_required"
            latest_named, target = task("preview", {"bundle_id": "next", "entity_id": "ENT_SHARED"})
            assert latest_named == 200 and target["data"]["bundle_id"] == "next"
            replay_status, replay = task("start", {"bundle_id": "original", "entity_id": "ENT_SHARED"})
            assert replay_status == 200 and replay["data"]["status"] == "attached"
            assert replay["data"]["run"]["run_id"] == original_run and not replay["data"]["process_started"]
            assert list(state.glob("run-*.json")) == [run_path] and run_path.read_bytes() == original_bytes
        finally:
            release.set()
            server.shutdown()
            thread.join(5)
        assert not thread.is_alive()


def _registered_setup(root):
    inputs = root / "registered-inputs" / "portable-execution-bundle" / "immutable-owner-artifacts"
    inputs.mkdir(parents=True)
    names = {
        "questions": "frozen-question-set.json",
        "manifest": "frozen-scope-execution-manifest.json",
        "identity_snapshot": "qualified-owner-identity.json",
        "package": "published-work-package.json",
    }
    paths = {key: str(inputs / filename) for key, filename in names.items()}
    for path in paths.values():
        Path(path).write_bytes(b"{}")
    return {"execution_bundles": {
        f"SET_{i:04d}": dict(paths, company=f"Offline settings sample {i}",
                             entity_id=f"ENT_{i:08x}-1111-4111-8111-111111111111", provider="offline")
        for i in range(2200)
    }}


def _setup_wire(config, revision):
    return json.dumps({"config": config, "revision_sha256": revision},
                      ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def test_setup_full_put_and_concurrent_revision_over_loopback(tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor

    monkeypatch.delenv("IQS_DASHBOARD_SETUP_MAX_BYTES", raising=False)
    monkeypatch.setenv("IQS_FEEDBACK_RUNS_ROOT", str(tmp_path / "feedback"))
    root = tmp_path / "data"
    config = _registered_setup(root)
    service = DashboardService(root)
    path = "/api/product/setup"
    with _isolated_endpoint(service, root) as endpoint:
        status, view = call(endpoint, path=path)
        assert status == 200
        wire = _setup_wire(config, view["data"]["revision_sha256"])
        assert len(wire) > 1024 * 1024
        status, result = call(endpoint, "PUT", path, wire, write_headers(endpoint), timeout=30)
        assert status == 200, result.get("error")
        revision = result["data"]["revision_sha256"]
        assert revision == hashlib.sha256(service.config_path.read_bytes()).hexdigest()
        assert result["data"]["config"]["execution_bundles"] == config["execution_bundles"]

        def edit(label):
            return call(endpoint, "PUT", path, _setup_wire({**config, "workspace_label": label}, revision),
                        write_headers(endpoint), timeout=30)

        with ThreadPoolExecutor(max_workers=2) as editors:
            replies = list(editors.map(edit, ["first editor", "second editor"]))
        assert sorted(status for status, _ in replies) == [200, 409]
        conflict, = [reply for status, reply in replies if status == 409]
        assert conflict["error"]["code"] == "stale_setup"
        winner, = [reply["data"] for status, reply in replies if status == 200]
        stored = service.config_path.read_bytes()
        assert json.loads(stored) == winner["config"]
        assert hashlib.sha256(stored).hexdigest() == winner["revision_sha256"]


def test_preexisting_large_setup_reopens_in_launcher_snapshot_and_http(tmp_path, monkeypatch, capsys):
    from iqs_scan.workbench.open_dashboard import installed_main
    from iqs_scan.workbench.workbench_snapshot_cli import main as snapshot_main

    monkeypatch.delenv("IQS_DASHBOARD_SETUP_MAX_BYTES", raising=False)
    monkeypatch.setenv("IQS_FEEDBACK_RUNS_ROOT", str(tmp_path / "feedback"))
    root = tmp_path / "data"
    config = _registered_setup(root)
    original = DashboardService(root)
    status, saved = original.dispatch("PUT", "/api/product/setup", {
        "config": config, "revision_sha256": hashlib.sha256(b"").hexdigest(),
    })
    assert status == 200
    prior = original.config_path.read_bytes()
    assert len(prior) > 1024 * 1024
    ui = tmp_path / "ui"
    (ui / "src/app").mkdir(parents=True)
    (ui / "src/app/index.html").write_text("IQS fixture", encoding="utf-8")
    assert installed_main(["--data-root", str(root), "--ui-root", str(ui), "--plan"]) == 0
    assert json.loads(capsys.readouterr().out)["writes"] is False
    output = tmp_path / "snapshot.json"
    assert snapshot_main(["--data-root", str(root), "--output", str(output)]) == 0
    assert json.loads(capsys.readouterr().out)["status"] == "written" and output.is_file()

    reopened = DashboardService(root)
    with _isolated_endpoint(reopened, root) as endpoint:
        status, result = call(endpoint, path="/api/product/setup")
        view = result["data"]
        assert status == 200 and view["revision_sha256"] == saved["data"]["revision_sha256"]
        assert reopened.config_path.read_bytes() == prior
        view["config"]["workspace_label"] = "reopened workspace"
        status, result = call(endpoint, "PUT", "/api/product/setup",
                              _setup_wire(view["config"], view["revision_sha256"]), write_headers(endpoint), timeout=30)
        assert status == 200
        assert result["data"]["config"]["execution_bundles"] == config["execution_bundles"]
        assert json.loads(reopened.config_path.read_bytes())["workspace_label"] == "reopened workspace"


def test_setup_configured_io_budget_and_unchanged_ordinary_route(tmp_path, monkeypatch):
    monkeypatch.delenv("IQS_DASHBOARD_SETUP_MAX_BYTES", raising=False)
    monkeypatch.setenv("IQS_FEEDBACK_RUNS_ROOT", str(tmp_path / "feedback"))
    monkeypatch.setenv("IQS_DASHBOARD_SETUP_MAX_BYTES", str(4096))
    service = DashboardService(tmp_path)
    path = "/api/product/setup"
    with _isolated_endpoint(service, tmp_path) as endpoint:
        headers = write_headers(endpoint)
        from iqs_scan.workbench import dashboard_http
        # Ask for the response before sending bytes. Setup enforces its budget, ordinary routes use MAX_BODY (128 MiB).
        framed = {**headers, "Content-Length": str(2 * 1024 * 1024)}
        refused, reply = call(endpoint, "PUT", path, headers=framed)
        assert refused == 413 and reply["error"]["code"] == "setup_request_byte_budget_exceeded"
        assert "4096" in reply["error"]["message"]
        oversized = {**headers, "Content-Length": str(dashboard_http.MAX_BODY + 1)}
        ordinary, reply = call(endpoint, "POST", "/api/product/tasks/preview", headers=oversized)
        assert ordinary == 413 and reply["error"]["code"] == "body_too_large"
        two_mib = json.dumps({"padding": "a" * (2 * 1024 * 1024)}).encode("utf-8")
        accepted_transport, reply = call(endpoint, "POST", "/api/product/tasks/preview", two_mib, headers)
        assert accepted_transport != 413 and reply.get("error", {}).get("code") != "body_too_large"
        unauthorized, reply = call(endpoint, "PUT", path, headers={**framed, "X-IQS-CSRF": "wrong"})
        assert unauthorized == 403 and reply["error"]["code"] == "csrf_required"
        assert not service.config_path.exists()

        # A compact relative-path request fits on the wire; normalized committed bytes exceed the file budget.
        entries = {f"B{i}": {"questions": "question.json"} for i in range(75)}
        revision = hashlib.sha256(b"").hexdigest()
        wire = _setup_wire({"execution_bundles": entries}, revision)
        assert len(wire) < 4096
        refused, reply = call(endpoint, "PUT", path, wire, headers)
        assert refused == 413 and reply["error"]["code"] == "setup_file_byte_budget_exceeded"
        assert "4096" in reply["error"]["message"] and not service.config_path.exists()
        status, _ = call(endpoint, "PUT", path, _setup_wire({"workspace_label": "small"}, revision), headers)
        assert status == 200

    original = service.config_path.read_bytes()
    monkeypatch.setenv("IQS_DASHBOARD_SETUP_MAX_BYTES", str(len(original)))
    reopened = DashboardService(tmp_path)
    revision = hashlib.sha256(original).hexdigest()
    # The exact admitted file bytes can be sent back with their revision.
    exact = b'{"config":' + original + b',"revision_sha256":"' + revision.encode("ascii") + b'"}'
    with _isolated_endpoint(reopened, tmp_path) as endpoint:
        status, result = call(endpoint, "PUT", path, exact, write_headers(endpoint))
        assert status == 200 and result["data"]["revision_sha256"] == revision
    monkeypatch.setenv("IQS_DASHBOARD_SETUP_MAX_BYTES", str(len(original) - 1))
    with pytest.raises(ProductError) as failure:
        DashboardService(tmp_path)
    assert failure.value.code == "setup_file_byte_budget_exceeded"
    assert service.config_path.read_bytes() == original


def test_large_setup_still_obeys_registry_validation(tmp_path, monkeypatch):
    monkeypatch.delenv("IQS_DASHBOARD_SETUP_MAX_BYTES", raising=False)
    monkeypatch.setenv("IQS_FEEDBACK_RUNS_ROOT", str(tmp_path / "feedback"))
    config = {"execution_bundles": {f"SET_{n}": {"company": "registered sample " * 13}
                                    for n in range(5001)}}
    service = DashboardService(tmp_path)
    wire = _setup_wire(config, hashlib.sha256(b"").hexdigest())
    assert len(wire) > 1024 * 1024
    with _isolated_endpoint(service, tmp_path) as endpoint:
        status, reply = call(endpoint, "PUT", "/api/product/setup", wire, write_headers(endpoint))
        assert status == 400 and reply["error"]["code"] == "invalid_bundles"
        assert "5000" in reply["error"]["message"] and not service.config_path.exists()


def test_setup_upload_deadline_and_native_document_depth(tmp_path, monkeypatch):
    import socket

    from iqs_scan.workbench import dashboard_http

    monkeypatch.delenv("IQS_DASHBOARD_SETUP_MAX_BYTES", raising=False)
    monkeypatch.setenv("IQS_FEEDBACK_RUNS_ROOT", str(tmp_path / "feedback"))
    monkeypatch.delenv("IQS_DASHBOARD_SETUP_UPLOAD_TIMEOUT_SECONDS", raising=False)
    service = DashboardService(tmp_path)
    path = "/api/product/setup"
    with _isolated_endpoint(service, tmp_path) as endpoint:
        _, port, _ = endpoint
        monkeypatch.setattr(dashboard_http, "_BODY_TIMEOUT", 0.25)
        with socket.create_connection(("127.0.0.1", port), timeout=3) as peer:
            prefix = (f"PUT {path} HTTP/1.1\r\nHost: 127.0.0.1:{port}\r\n"
                      f"Origin: http://127.0.0.1:{port}\r\nX-IQS-CSRF: {service.csrf_token}\r\n"
                      "Content-Type: application/json\r\nContent-Length: 2147483648\r\n\r\n{")
            peer.sendall(prefix.encode("ascii"))
            reply = http.client.HTTPResponse(peer)
            reply.begin()
            assert reply.status == 400 and json.loads(reply.read())["error"]["code"] == "invalid_json"
        assert not service.config_path.exists()
        bindings = {"id": "original"}
        for _ in range(70):
            bindings = {"scope": bindings}
        config = {"execution_bundles": {"registered": {"expected_scope_bindings": bindings}}}
        wire = _setup_wire(config, hashlib.sha256(b"").hexdigest())
        headers = write_headers(endpoint)
        status, result = call(endpoint, "PUT", path, wire, headers)
        assert status == 200 and result["data"]["config"]["execution_bundles"] == config["execution_bundles"]
        status, result = call(endpoint, "POST", "/api/product/tasks/preview", wire, headers)
        assert result.get("error", {}).get("code") != "invalid_json"


def test_setup_rejects_invalid_json_before_replacing_the_revision(tmp_path, monkeypatch):
    monkeypatch.delenv("IQS_DASHBOARD_SETUP_MAX_BYTES", raising=False)
    monkeypatch.setenv("IQS_FEEDBACK_RUNS_ROOT", str(tmp_path / "feedback"))
    service = DashboardService(tmp_path)
    path = "/api/product/setup"
    status, saved = service.dispatch("PUT", path, {
        "config": {"workspace_label": "original"}, "revision_sha256": hashlib.sha256(b"").hexdigest(),
    })
    assert status == 200
    revision = saved["data"]["revision_sha256"]
    prior = service.config_path.read_bytes()
    for bad_value, code in ((float("inf"), "config_invalid_json"), ({1: "numeric", "1": "string"}, "invalid_json_key")):
        status, result = service.dispatch("PUT", path, {
            "config": {"execution_bundles": {"input": {"expected_scope_bindings": bad_value}}},
            "revision_sha256": revision,
        })
        assert status == 400 and result["error"]["code"] == code
        assert service.config_path.read_bytes() == prior
    assert service.dispatch("GET", path)[1]["data"]["revision_sha256"] == revision


def test_empty_existing_setup_is_preserved_on_startup_reload_and_replace(tmp_path, monkeypatch):
    from iqs_scan.workbench.dashboard_configuration_file import (
        DashboardConfigurationFile,
    )

    monkeypatch.delenv("IQS_DASHBOARD_SETUP_MAX_BYTES", raising=False)
    monkeypatch.setenv("IQS_FEEDBACK_RUNS_ROOT", str(tmp_path / "feedback"))
    service = DashboardService(tmp_path)
    file = DashboardConfigurationFile(service.config_path)
    missing = file.read()
    service.config_path.parent.mkdir(parents=True, exist_ok=True)
    service.config_path.touch()
    with pytest.raises(ProductError) as failure:
        DashboardService(tmp_path)
    assert failure.value.code == "config_invalid_json"
    path = "/api/product/setup"
    with _isolated_endpoint(service, tmp_path) as endpoint:
        for method, body in (("GET", None), ("PUT", _setup_wire({"workspace_label": "new"}, missing.sha256))):
            status, result = call(endpoint, method, path, body, write_headers(endpoint))
            assert status == 400 and result["error"]["code"] == "config_invalid_json"
            assert service.config_path.read_bytes() == b""

    # Another process can create the empty file after the request's read but before the replace lock.
    with pytest.raises(ProductError) as conflict:
        file.commit(service.config, expected_sha256=missing.sha256)
    assert conflict.value.code == "stale_setup" and service.config_path.read_bytes() == b""
    service.config_path.unlink()
    assert service.dispatch("PUT", path, {"config": {"workspace_label": "valid"},
                                         "revision_sha256": missing.sha256})[0] == 200


@pytest.mark.parametrize("configured_seconds", [None, "10"])
def test_setup_progress_uses_only_an_explicit_total_deadline(tmp_path, monkeypatch, configured_seconds):
    from types import SimpleNamespace

    from iqs_scan.workbench import dashboard_http

    monkeypatch.delenv("IQS_DASHBOARD_SETUP_MAX_BYTES", raising=False)
    monkeypatch.delenv("IQS_DASHBOARD_SETUP_UPLOAD_TIMEOUT_SECONDS", raising=False)
    monkeypatch.setenv("IQS_FEEDBACK_RUNS_ROOT", str(tmp_path / "feedback"))
    if configured_seconds is not None:
        monkeypatch.setenv("IQS_DASHBOARD_SETUP_UPLOAD_TIMEOUT_SECONDS", configured_seconds)
    elapsed = [0.0]
    monkeypatch.setattr(dashboard_http, "time", SimpleNamespace(monotonic=lambda: elapsed[0]))

    class SteadyReader:
        def __init__(self, source):
            self.source = source

        def __getattr__(self, name):
            return getattr(self.source, name)

        def read1(self, size):
            chunk = self.source.read1(min(size, 9))
            elapsed[0] += 1.1
            return chunk

    class SteadyClient(http.server.BaseHTTPRequestHandler):
        def setup(self):
            super().setup()
            self.rfile = SteadyReader(self.rfile)

        def log_message(self, *args):
            pass

    service = DashboardService(tmp_path)
    wire = _setup_wire({"workspace_label": "steady progress across the upload"}, hashlib.sha256(b"").hexdigest())
    with _isolated_endpoint(service, tmp_path, product_handler(SteadyClient, service)) as endpoint:
        status, result = call(endpoint, "PUT", "/api/product/setup", wire, write_headers(endpoint))
    assert elapsed[0] >= 10
    if configured_seconds is None:
        assert status == 200 and result["data"]["config"]["workspace_label"] == "steady progress across the upload"
    else:
        assert status == 408 and result["error"]["code"] == "setup_upload_timeout"
        assert not service.config_path.exists()
