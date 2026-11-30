"""Dashboard/real owner subprocess boundary; every writable path is temporary.

StockWiki's existing storage-boundary fixtures seed synthetic answers through
its public APIs. These are engineering tests, not financial-accuracy goldens.
"""
from __future__ import annotations

import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

from iqs_scan.workbench.dashboard_owner import DashboardOwnerError, OwnerGateway, _env
from iqs_scan.workbench.dashboard_membership_request import (
    OWNER_PROTOCOL,
    apply_keyed_membership,
    membership_history,
    membership_request_read,
)

ROOT = Path(__file__).resolve().parents[1]
STOCKWIKI = Path(os.environ.get("IQS_DASHBOARD_TEST_STOCKWIKI_ROOT", ROOT.parent / "StockWiki"))
ENTITY = "ENT_11111111-1111-4111-8111-111111111111"
SECOND = "ENT_22222222-2222-4222-8222-222222222222"


def _tree(root):
    """Fingerprint business files while diagnostic owners keep their append-only records."""
    diagnostic_roots = (Path("runs/state/logs"), Path("runs/state/observations/native"))
    snapshot = {}
    for path in root.rglob("*"):
        relative = path.relative_to(root)
        if path.is_file() and not any(relative.is_relative_to(scope) for scope in diagnostic_roots):
            snapshot[str(relative)] = hashlib.sha256(path.read_bytes()).hexdigest()
    return snapshot


@pytest.mark.parametrize("reply_protocol, reply_operation", [
    ("stockwiki.quick_scan_dashboard_reply/1.0.0", "coverage"),
    ("stockwiki.quick_scan_dashboard_reply/99.0.0", "coverage"),
    ("stockwiki.quick_scan_dashboard_reply/1.0.0", "search"),
])
def test_dashboard_can_run_with_only_stockwiki_public_command(tmp_path, reply_protocol, reply_operation):
    code = tmp_path / "code"
    package = code / "stockwiki"
    package.mkdir(parents=True)
    workspace = tmp_path / "owner"
    workspace.mkdir()
    (package / "quick_scan_dashboard_cli.py").write_text(f"""
import json, sys
assert sys.argv[1:] == ['--root', {str(workspace)!r}]
assert json.load(sys.stdin) == {{'protocol': 'stockwiki.quick_scan_dashboard_request/1.0.0',
    'operation': 'coverage', 'payload': {{}}}}
print(json.dumps({{'protocol': {reply_protocol!r}, 'operation': {reply_operation!r},
    'result': {{'total_entities': 2}}}}))
""", encoding="utf-8")
    gateway = OwnerGateway({"stockwiki_root": str(code), "workspace_root": str(workspace),
                            "stockwiki_python": sys.executable, "iqs_root": str(ROOT)})
    if reply_protocol.endswith("/1.0.0") and reply_operation == "coverage":
        assert gateway.coverage() == {"total_entities": 2}
    else:
        with pytest.raises(DashboardOwnerError) as error:
            gateway.coverage()
        assert error.value.code == "owner_response_invalid"
    assert list(workspace.iterdir()) == []


def test_owner_gateway_uses_detached_child_environment_without_private_patch(tmp_path, monkeypatch):
    code = tmp_path / "owner_code"
    package = code / "stockwiki"
    package.mkdir(parents=True)
    workspace = tmp_path / "state"
    workspace.mkdir()
    (package / "quick_scan_dashboard_cli.py").write_text(
        "import json, os, sys\n"
        "request = json.load(sys.stdin)\n"
        "print(json.dumps({'protocol': 'stockwiki.quick_scan_dashboard_reply/1.0.0', "
        "'operation': request['operation'], 'result': {"
        "'fixture_route': os.environ.get('IQS_FIXTURE_ROUTE'), "
        "'secret_forwarded': 'IQS_FIXTURE_API_KEY' in os.environ}}))\n",
        encoding="utf-8",
    )
    monkeypatch.setenv("IQS_FIXTURE_ROUTE", "host-route-must-not-replace-the-declared-port")
    variables = {**os.environ, "IQS_FIXTURE_ROUTE": "first", "IQS_FIXTURE_API_KEY": "synthetic-only"}
    config = {"stockwiki_root": str(code), "workspace_root": str(workspace), "stockwiki_python": sys.executable}
    first = OwnerGateway(config, child_environment=variables)
    variables["IQS_FIXTURE_ROUTE"] = "second"
    second = OwnerGateway(config, child_environment=variables)
    assert first.coverage() == {"fixture_route": "first", "secret_forwarded": False}
    assert second.coverage() == {"fixture_route": "second", "secret_forwarded": False}
    assert list(workspace.iterdir()) == []


def test_running_dashboard_legacy_worker_forwards_to_owner_command(tmp_path):
    code = tmp_path / "code"
    package = code / "stockwiki"
    package.mkdir(parents=True)
    workspace = tmp_path / "owner"
    workspace.mkdir()
    (package / "quick_scan_dashboard_cli.py").write_text('''
import json, sys
request = json.load(sys.stdin)
print(json.dumps({'protocol': 'stockwiki.quick_scan_dashboard_reply/1.0.0',
    'operation': request['operation'], 'result': {'total_entities': 2}}))
''', encoding="utf-8")
    request = {"config": {"stockwiki_root": str(code), "workspace_root": str(workspace),
                          "stockwiki_python": sys.executable}, "operation": "coverage", "payload": {}}
    result = subprocess.run([sys.executable, "-B", str(ROOT / "scripts/dashboard_owner.py"), "--worker"],
                            input=json.dumps(request), capture_output=True, text=True, encoding="utf-8",
                            timeout=10, env=_env())
    assert result.returncode == 0, result.stderr
    assert json.loads(result.stdout) == {"protocol": "iqs.dashboard.owner/1.0.0", "result": {"total_entities": 2}}

    request["payload"] = []
    rejected = subprocess.run([sys.executable, "-B", str(ROOT / "scripts/dashboard_owner.py"), "--worker"],
                              input=json.dumps(request), capture_output=True, text=True, encoding="utf-8",
                              timeout=10, env=_env())
    assert rejected.returncode == 2
    assert json.loads(rejected.stdout)["error"]["code"] == "invalid_payload"


def test_public_owner_response_rejects_nonfinite_exponent(tmp_path):
    package = tmp_path / "stockwiki"
    package.mkdir()
    (package / "quick_scan_dashboard_cli.py").write_text(
        'print(\'{"protocol":"stockwiki.quick_scan_dashboard_reply/1.0.0",'
        '"operation":"coverage","result":{"total_entities":1e400}}\')', encoding="utf-8")
    owner = OwnerGateway({"stockwiki_root": str(tmp_path), "workspace_root": str(tmp_path),
                          "stockwiki_python": sys.executable})
    with pytest.raises(DashboardOwnerError) as error:
        owner.coverage()
    assert error.value.code == "owner_response_invalid"


def test_entity_view_works_as_package_without_an_external_pythonpath(tmp_path):
    code = tmp_path / "code"
    package = code / "stockwiki"
    package.mkdir(parents=True)
    (package / "quick_scan_dashboard_cli.py").write_text('''
import json, sys
request = json.load(sys.stdin)
assert request['operation'] == 'entity_view_inputs'
eid = request['payload']['entity_id']
print(json.dumps({'protocol': 'stockwiki.quick_scan_dashboard_reply/1.0.0',
    'operation': request['operation'], 'result': {'entity_id': eid,
    'detail': {'entity': {'entity_id': eid}, 'groups': []}, 'observations': {}}}))
''', encoding="utf-8")
    config = {"stockwiki_root": str(code), "workspace_root": str(tmp_path), "stockwiki_python": sys.executable}
    program = """
import json, sys
from scripts.dashboard_owner import OwnerGateway
view = OwnerGateway(json.load(sys.stdin)).entity_view('ENT_TEST')
assert view['protocol'] == 'iqs.company_research_view/1.0.0'
assert view['entity']['entity']['entity_id'] == 'ENT_TEST'
"""
    result = subprocess.run([sys.executable, "-B", "-X", "utf8", "-c", program], cwd=ROOT,
                            input=json.dumps(config), capture_output=True, text=True, encoding="utf-8",
                            timeout=20, env=_env())
    assert result.returncode == 0, result.stderr


@pytest.mark.parametrize("operation,result", [
    ("entity", {"entity": {"entity_id": SECOND}, "groups": []}),
    ("entity", {"entity": {"entity_id": ENTITY}, "groups": [{"fields": [{"entity_id": SECOND}]}]}),
    ("entity_view_inputs", {"entity_id": ENTITY, "detail": {"entity": {"entity_id": SECOND}}, "observations": {}}),
    ("history", {"entity_id": ENTITY, "observations": [{"entity_id": SECOND}]}),
    ("facts", {"entity_id": SECOND, "observations": []}),
])
def test_same_operation_reply_cannot_return_another_entity(tmp_path, operation, result):
    package = tmp_path / "stockwiki"
    package.mkdir()
    (package / "quick_scan_dashboard_cli.py").write_text(f'''
import json, sys
assert json.load(sys.stdin)['operation'] == {operation!r}
print(json.dumps({{'protocol': 'stockwiki.quick_scan_dashboard_reply/1.0.0',
    'operation': {operation!r}, 'result': {result!r}}}))
''', encoding="utf-8")
    config = {"stockwiki_root": str(tmp_path), "workspace_root": str(tmp_path), "stockwiki_python": sys.executable}
    owner = OwnerGateway(config)
    method = "entity_view" if operation == "entity_view_inputs" else operation
    with pytest.raises(DashboardOwnerError) as error:
        getattr(owner, method)(ENTITY)
    assert error.value.code == "owner_response_invalid"


@pytest.fixture()
def owner(tmp_path):
    if not (STOCKWIKI / "stockwiki" / "quick_scan_store.py").is_file():
        pytest.skip("Explicit integration dependency: sibling StockWiki owner source")
    workspace = tmp_path / "owner"
    bundle = tmp_path / "registered"
    bundle.mkdir()
    script = r'''
import json, sys
from pathlib import Path
sys.path[:0]=[sys.argv[1], str(Path(sys.argv[1])/'tests')]
from test_quick_scan_profiles import _workspace, _release, E01
from test_quick_scan_observations import _observation, _package
from stockwiki.quick_scan_store import QuickScanStore
from stockwiki.quick_scan_import import import_package
from stockwiki.quick_scan_observations import QuickScanObservationStore
paths=_workspace(Path(sys.argv[2]))
identity=QuickScanStore(paths)
identity.create_universe('TEST','Isolated dashboard test universe')
package=_package([_observation('dashboard-import-score',entity_id=E01,request_id='DASHBOARD_REQ',attempt_id='DASHBOARD_ATT')])
target=Path(sys.argv[3]);(target/'package.json').write_text(json.dumps(package),encoding='utf-8')
(target/'release.json').write_text(json.dumps(_release()),encoding='utf-8')
facts=_package([_observation('dashboard-original-fact',entity_id=E01,question_id='FACT_10',field_id='facts.customers',response_kind='fact',score=None,status='answered',request_id='DASH_FACT_REQ',attempt_id='DASH_FACT_ATT',answer_extra={'items':[{'name':'Synthetic customer','value':'Stored fact only'}]})])
result=import_package(QuickScanObservationStore(paths),facts,frozen_release=_release(),identity_store=identity)
assert result['summary']=={'accepted':1},result
'''
    result = subprocess.run([sys.executable, "-B", "-c", script, str(STOCKWIKI), str(workspace), str(bundle)],
                            capture_output=True, text=True, encoding="utf-8", timeout=40, env=_env())
    assert result.returncode == 0, result.stderr
    config = {"stockwiki_root": str(STOCKWIKI), "workspace_root": str(workspace),
              "stockwiki_python": sys.executable, "iqs_root": str(ROOT), "universe_id": "TEST", "scratch_root": str(tmp_path),
              "bundles": {"TEST_BUNDLE": {"package": str(bundle / "package.json"),
                                           "release": str(bundle / "release.json")}}}
    return OwnerGateway(config), workspace, bundle


def test_missing_deployment_and_database_are_honest_and_do_not_create(tmp_path):
    result = OwnerGateway({}).status()
    assert result["available"] is False
    assert result["error"]["code"] == "owner_not_configured"
    if not STOCKWIKI.is_dir():
        return
    config = {"stockwiki_root": str(STOCKWIKI), "workspace_root": str(tmp_path),
              "stockwiki_python": sys.executable, "iqs_root": str(ROOT)}
    result = OwnerGateway(config).status()
    assert result["error"]["code"] == "owner_database_missing"
    assert not (tmp_path / "data").exists()


@pytest.mark.parametrize('timeout', [1, 180, 300, 600])
def test_saved_timeout_is_accepted_by_owner_deployment(tmp_path, timeout):
    from iqs_scan.workbench.dashboard_service import validate_config
    code = tmp_path/'code'
    (code/'stockwiki').mkdir(parents=True)
    (code/'stockwiki/quick_scan_store.py').write_text('', encoding='utf8')
    config = validate_config({'stockwiki_root': str(code), 'workspace_root': str(tmp_path),
        'stockwiki_python': sys.executable, 'timeout_seconds': timeout}, tmp_path)
    config['iqs_root'] = str(tmp_path)
    assert OwnerGateway(config)._deployment()['timeout_seconds'] == timeout


@pytest.mark.parametrize('timeout', [0, 601, True, float('nan'), float('inf')])
def test_timeout_bounds_agree_between_configuration_and_owner(tmp_path, timeout):
    from iqs_scan.workbench.dashboard_service import validate_config, ProductError
    code = tmp_path/'code'
    (code/'stockwiki').mkdir(parents=True)
    (code/'stockwiki/quick_scan_store.py').write_text('', encoding='utf8')
    config = {'stockwiki_root': str(code), 'workspace_root': str(tmp_path),
        'stockwiki_python': sys.executable, 'iqs_root': str(tmp_path), 'timeout_seconds': timeout}
    with pytest.raises(ProductError):
        validate_config({key: value for key, value in config.items() if key != 'iqs_root'}, tmp_path)
    with pytest.raises(DashboardOwnerError):
        OwnerGateway(config)._deployment()


@pytest.mark.owner_assets
def test_real_owner_reads_keep_original_model_versions_missingness_and_no_writes(owner):
    gateway, workspace, _ = owner
    before = _tree(workspace)
    assert gateway.status()["entity_count"] == 2
    result = gateway.search(limit=1)
    assert result["protocol"] == "stockwiki_w09_read_primitives"
    assert result["c06_envelope_validated"] is False
    assert result["total"] == 2 and len(result["rows"]) == 1
    assert gateway.search(limit=1, offset=1, snapshot=result["snapshot"])["rows"][0]["entity_id"] != result["rows"][0]["entity_id"]
    detail = gateway.entity(ENTITY)
    view = gateway.entity_view(ENTITY)
    assert {k: v for k, v in view["entity"].items() if k != "generated_at_utc"} == {
        k: v for k, v in detail.items() if k != "generated_at_utc"
    }
    assert view["temporal_shadow"]["records"]
    fields = [field for group in detail["groups"] for field in group["fields"]]
    stored = next(field for field in fields if field["question_id"] == "IQS_LEG")
    assert stored["model_resolved"] == "fixture-model"
    assert stored["versions"]["question_version"] == "1.0.0"
    assert stored["observed_at"] == "2026-10-01T09:01:00Z"
    assert detail["quality"]["quality_verified"] is False
    history = gateway.history(ENTITY)
    assert history["complete"] and history["count"] >= len(fields)
    assert history["observations"][0]["payload"]["execution"]["model_resolved"] == "fixture-model"
    facts = gateway.facts(ENTITY)
    assert facts["count"] == 1 and facts["relations_supported"] is False
    assert facts["observations"][0]["payload"]["answer"]["items"][0]["name"] == "Synthetic customer"
    assert gateway.universe_list()["member_count"] == 0
    assert gateway.delivery_status()["distinct_companies"] == 2
    assert _tree(workspace) == before


@pytest.mark.owner_assets
def test_unknown_entity_or_universe_is_named_not_empty(owner):
    gateway, _, _ = owner
    with pytest.raises(DashboardOwnerError) as error:
        gateway.entity("ENT_NOT_REGISTERED")
    assert error.value.code == "entity_not_found" and error.value.status == 404
    with pytest.raises(DashboardOwnerError) as error:
        gateway.universe_list("MISSING")
    assert error.value.code == "universe_not_found"


@pytest.mark.owner_assets
def test_member_list_projects_original_identity_name_and_security_without_writes(owner):
    gateway, workspace, _ = owner
    apply_keyed_membership(gateway, {
        "action": "add", "entity_id": ENTITY, "universe_id": "TEST",
        "reason": "explicit isolated member", "idempotency_key": "original-member",
    })
    original = gateway.entity(ENTITY)
    before = _tree(workspace)
    member = gateway.universe_list()["members"][0]
    assert member["canonical_name"] == original["entity"]["canonical_name"]
    assert member["identity_state"] == original["entity"]["identity_state"]
    assert member["securities"] == original["securities"]
    assert member["identity_display_available"] is True
    assert member["entity_id"] == ENTITY and member["version"] == 1
    assert _tree(workspace) == before


@pytest.mark.owner_assets
def test_real_membership_request_survives_gateway_restart_and_keeps_owner_history(owner):
    gateway, workspace, _ = owner
    command = {"action": "add", "universe_id": "TEST", "entity_id": ENTITY,
               "reason": "isolated durable request", "priority": 0, "pin": False}
    preview = gateway.universe_preview(command)
    request = {**command, "idempotency_key": "DURABLE-1", "preview_token": preview["preview_token"]}
    applied = apply_keyed_membership(gateway, request)
    assert applied["status"] == "applied"
    assert applied["request_protocol"] == "iqs.dashboard.member_request/1.0.0"
    assert applied["member_version"] == 1
    assert applied["canonical_payload"]["expected_identity_revision"] is None

    # A new adapter instance models a process restart. The durable owner,
    # rather than process memory, supplies the receipt before preview checks.
    restarted = OwnerGateway(gateway.config)
    replay = apply_keyed_membership(restarted, {**command, "idempotency_key": "DURABLE-1"})
    assert replay["status"] == "replayed"
    assert replay["idempotent_replay"] is True
    assert replay["request_id"] == applied["request_id"]
    assert replay["member_version"] == applied["member_version"]

    with pytest.raises(DashboardOwnerError) as conflict:
        apply_keyed_membership(restarted, {**command, "reason": "changed meaning",
                                            "idempotency_key": "DURABLE-1"})
    assert conflict.value.code == "idempotency_key_conflict"
    found = membership_request_read(restarted, {"request_id": applied["request_id"]})
    assert found["protocol"] == "iqs.dashboard.member_request/1.0.0"
    assert found["owner_protocol"] == OWNER_PROTOCOL
    assert found["status"] == "found"
    assert found["request"]["payload_sha256"] == applied["payload_sha256"]
    page = membership_history(restarted, {"universe_id": "TEST", "entity_id": ENTITY, "limit": 10})
    assert page["protocol"] == "iqs.dashboard.member_request/1.0.0"
    assert page["owner_protocol"] == OWNER_PROTOCOL
    assert [row["version"] for row in page["items"]] == [1]
    assert page["version_pin"] == 1


@pytest.mark.parametrize(('operation', 'payload', 'legacy_reply'), [
    ('lookup', {'universe_id': 'U', 'idempotency_key': 'K'}, {'status': 'not_found'}),
    ('history', {'universe_id': 'U', 'entity_id': 'E', 'limit': 10}, {'items': []}),
])
def test_membership_read_rejects_unversioned_owner_success(tmp_path, monkeypatch,
                                                            operation, payload, legacy_reply):
    from types import SimpleNamespace

    from iqs_scan.workbench.dashboard_owner import OwnerGateway

    code = tmp_path / 'stockwiki-code'
    workspace = tmp_path / 'stockwiki-workspace'
    code.mkdir()
    workspace.mkdir()
    (code / 'dashboard_membership_request_cli.py').write_text('# isolated owner seam\n', encoding='utf8')
    reply = dict(legacy_reply)
    monkeypatch.setattr(subprocess, 'run', lambda *_args, **_kwargs: SimpleNamespace(
        returncode=0, stdout=json.dumps(reply), stderr=''))
    gateway = OwnerGateway({'stockwiki_root': str(code), 'workspace_root': str(workspace),
                            'stockwiki_python': sys.executable})
    method = gateway.membership_request_read if operation == 'lookup' else gateway.membership_history

    with pytest.raises(DashboardOwnerError) as error:
        method(payload)
    assert error.value.code == 'owner_response_invalid'

    reply['protocol'] = OWNER_PROTOCOL
    accepted = method(payload)
    assert accepted['protocol'] == OWNER_PROTOCOL
    assert accepted['status'] == 'not_found' if operation == 'lookup' else accepted['items'] == []

    reply['protocol'] = 'stockwiki.membership_request/99.0.0'
    with pytest.raises(DashboardOwnerError) as unsupported:
        method(payload)
    assert unsupported.value.code == 'owner_response_invalid'


@pytest.mark.owner_assets
def test_candidate_lookup_projects_original_identity_and_keeps_search_dto_unchanged(owner):
    gateway, workspace, _ = owner
    before = _tree(workspace)
    original_search = gateway.search("0700")
    assert original_search["total"] == 1
    result = gateway.universe_preview({"query": "0700", "reason": "lookup only"})
    assert result["status"] == "choose_entity"
    assert result["can_apply"] is False and result["identity_changed"] is False
    assert "preview_token" not in result
    candidate = result["candidates"][0]
    original = gateway.entity(candidate["entity_id"])
    assert candidate["entity_id"] == ENTITY
    assert candidate["identity_state"] == original["entity"]["identity_state"] == "provisional"
    assert candidate["identity_revision"] == original["entity"]["identity_revision"]
    assert candidate["canonical_name"] == original["entity"]["canonical_name"]
    assert candidate["securities"] == original["securities"]
    assert candidate["identity_display_source"] == "StockWiki.get_entity"
    assert candidate["identity_display_available"] is True
    # Candidate labels come from the original ID. The ordinary W09 list DTO
    # retains its shape, pagination, qualification and stored score metadata.
    original_row = original_search["rows"][0]
    labels = {"canonical_name", "identity_state", "identity_revision", "securities",
              "identity_display_available", "identity_display_source"}
    assert {key: value for key, value in candidate.items() if key not in labels} == {
        key: value for key, value in original_row.items() if key not in labels}
    assert gateway.search("0700")["rows"] == original_search["rows"]
    assert gateway.universe_list()["member_count"] == 0
    assert _tree(workspace) == before


@pytest.mark.owner_assets
def test_same_name_candidate_lookup_preserves_each_original_id_revision_and_security(owner):
    gateway, workspace, _ = owner
    # Change one synthetic temporary identity through the original store API.
    # This makes names identical while IDs, revisions and securities differ;
    # neither name matching nor a candidate lookup may merge these entities.
    script = r'''
import sys
from pathlib import Path
sys.path[:0]=[sys.argv[1], str(Path(sys.argv[1])/'tests')]
from stockwiki.paths import WorkspacePaths
from stockwiki.quick_scan_store import QuickScanStore
from test_quick_scan_observations import _seed_entity
store=QuickScanStore(WorkspacePaths.from_root(Path(sys.argv[2])))
first=store.get_entity(sys.argv[3])
second=_seed_entity(sys.argv[4],tickers=['600519'])
bindings=second.pop('_bindings')
second.update(canonical_name=first['canonical_name'],identity_revision=2)
store.save_entity(second,source_bindings=bindings)
'''
    seeded = subprocess.run([sys.executable, "-B", "-c", script, str(STOCKWIKI), str(workspace), ENTITY, SECOND],
                            capture_output=True, text=True, encoding="utf-8", timeout=40, env=_env())
    assert seeded.returncode == 0, seeded.stderr
    name = gateway.entity(ENTITY)["entity"]["canonical_name"]
    before = _tree(workspace)
    result = gateway.universe_preview({"query": name, "reason": "same-name lookup only"})
    assert result["status"] == "ambiguous" and result["can_apply"] is False
    assert result["identity_changed"] is False and "preview_token" not in result
    candidates = {row["entity_id"]: row for row in result["candidates"]}
    assert set(candidates) == {ENTITY, SECOND}
    assert {row["canonical_name"] for row in candidates.values()} == {name}
    assert candidates[ENTITY]["identity_revision"] == 1
    assert candidates[SECOND]["identity_revision"] == 2
    for entity_id in (ENTITY, SECOND):
        original = gateway.entity(entity_id)
        assert candidates[entity_id]["identity_state"] == original["entity"]["identity_state"]
        assert candidates[entity_id]["securities"] == original["securities"]
    assert candidates[ENTITY]["securities"] != candidates[SECOND]["securities"]
    assert gateway.universe_list()["member_count"] == 0
    assert _tree(workspace) == before


@pytest.mark.owner_assets
def test_library_coverage_counts_original_records_not_completed_scans_or_financial_quality(owner):
    gateway, workspace, _ = owner
    before = _tree(workspace)
    result = gateway.coverage()
    summary = result["library_summary"]
    original = gateway.delivery_status()
    assert summary["available"] is True and summary["scope"] == "owner_library"
    assert summary["total_entities"] == result["total_entities"] == 2
    assert summary["observed_entities"] == original["distinct_companies"]
    assert summary["observation_count"] == original["observations"]
    assert summary["missing_entities"] == summary["total_entities"] - summary["observed_entities"]
    assert summary["scored_field_entries"] == sum(row["scored"] for row in result["by_field"].values())
    assert summary["financial_accuracy_proven"] is False
    assert summary["score_observations"] is None and summary["fact_observations"] is None
    assert result["network_calls"] == result["llm_calls"] == 0
    assert _tree(workspace) == before


@pytest.mark.owner_assets
def test_uninitialized_observation_store_keeps_coverage_unknown_and_does_not_create_it(owner):
    gateway, workspace, _ = owner
    database = workspace / "data/quick_scan/scan_observations.sqlite"
    assert database.is_relative_to(workspace) and database.is_file()
    database.unlink()
    before = _tree(workspace)
    result = gateway.coverage()
    summary = result["library_summary"]
    assert summary["available"] is False and summary["total_entities"] == 2
    assert all(summary[name] is None for name in ("observed_entities", "missing_entities", "observation_count", "scored_field_entries"))
    assert summary["reason"] == "owner_observation_database_missing"
    assert _tree(workspace) == before and not database.exists()


@pytest.mark.owner_assets
def test_name_preview_never_activates_and_id_required_for_apply(owner):
    gateway, workspace, _ = owner
    before = _tree(workspace)
    result = gateway.universe_preview({"query": "fixture", "reason": "test"})
    assert result["can_apply"] is False and result["identity_changed"] is False
    with pytest.raises(DashboardOwnerError):
        gateway.universe_apply({"query": "fixture", "reason": "test"})
    assert _tree(workspace) == before


@pytest.mark.owner_assets
def test_universe_original_add_remove_restore_and_stale_request(owner):
    gateway, _, _ = owner
    request = {
        "action": "add", "universe_id": "TEST", "entity_id": ENTITY,
        "reason": "User selected this existing issuer",
    }
    first = gateway.universe_preview(request)
    assert first["can_apply"] and first["member"] is None
    original = {**request, "idempotency_key": "member-add", "expected_member_version": 0}
    added = apply_keyed_membership(gateway, original)
    assert added["member_version"] == 1
    with pytest.raises(DashboardOwnerError) as error:
        apply_keyed_membership(gateway, {**original, "idempotency_key": "stale-repeat"})
    assert error.value.code == "member_version_conflict"
    replay = apply_keyed_membership(gateway, original)
    assert replay["member_version"] == 1 and replay["request_id"] == added["request_id"]
    for action, version in (("remove", 2), ("restore", 3)):
        result = apply_keyed_membership(gateway, {
            **request, "action": action, "idempotency_key": "member-" + action,
            "expected_member_version": version - 1,
        })
        assert result["member_version"] == version
    assert gateway.universe_list()["member_count"] == 1


@pytest.mark.owner_assets
def test_bundle_import_uses_original_ack_and_idempotent_replay(owner):
    gateway, workspace, _ = owner
    before = _tree(workspace)
    preview = gateway.import_preview({"bundle_id": "TEST_BUNDLE"})
    assert preview["can_apply"] and preview["item_count"] == 1
    assert _tree(workspace) == before
    result = gateway.import_apply({"bundle_id": "TEST_BUNDLE", "preview_token": preview["preview_token"]})
    receipt = result["receipt"]
    assert receipt["summary"] == {"accepted": 1}
    ack = gateway.delivery_status(receipt["package_id"])
    assert ack["count"] == 1 and ack["receipts"][0]["ack"] == receipt["acks"][0]
    snapshot = _tree(workspace)
    replay = gateway.import_apply({"bundle_id": "TEST_BUNDLE", "preview_token": preview["preview_token"]})
    assert replay["receipt"] == receipt
    assert _tree(workspace) == snapshot
    assert gateway.import_preview({"bundle_id": "TEST_BUNDLE"})["replay"] is True


@pytest.mark.owner_assets
def test_import_does_not_require_a_precreated_repository_scratch_directory(owner, tmp_path):
    gateway, _, _ = owner
    absent = tmp_path/'not-precreated-scratch'
    gateway.config['scratch_root'] = str(absent)
    preview = gateway.import_preview({'bundle_id': 'TEST_BUNDLE'})
    assert preview['can_apply'] is True
    result = gateway.import_apply({'bundle_id': 'TEST_BUNDLE', 'preview_token': preview['preview_token']})
    assert result['receipt']['summary'] == {'accepted': 1}
    assert not absent.exists()


@pytest.mark.owner_assets
def test_mixed_item_import_preserves_native_partial_ack_and_replay(owner, tmp_path):
    gateway, workspace, bundle = owner
    script = r'''
import json,sys
from pathlib import Path
sys.path[:0]=[sys.argv[1],str(Path(sys.argv[1])/'tests')]
from test_quick_scan_observations import _observation,_package
from test_quick_scan_profiles import E01
package=_package([
 _observation('mixed_good',entity_id=E01,request_id='MIX_GOOD',attempt_id='MIX_GOOD_ATT'),
 _observation('mixed_missing_entity',entity_id='ENT_33333333-3333-4333-8333-333333333333',request_id='MIX_BAD',attempt_id='MIX_BAD_ATT')])
Path(sys.argv[2]).write_text(json.dumps(package),encoding='utf8')
'''
    done = subprocess.run([sys.executable, '-B', '-c', script, str(STOCKWIKI), str(bundle/'package.json')],
                          cwd=tmp_path, capture_output=True, text=True, encoding='utf8', timeout=30, env=_env())
    assert done.returncode == 0, done.stderr
    preview = gateway.import_preview({'bundle_id': 'TEST_BUNDLE'})
    assert preview['can_apply'] is False
    assert {item['status'] for item in preview['items']} == {'accepted', 'rejected'}
    result = gateway.import_apply({'bundle_id': 'TEST_BUNDLE', 'preview_token': preview['preview_token']})
    assert result['receipt']['summary'] == {'accepted': 1, 'rejected': 1}
    assert {ack['status'] for ack in result['receipt']['acks']} == {'accepted', 'rejected'}
    before = _tree(workspace)
    replay = gateway.import_apply({'bundle_id': 'TEST_BUNDLE', 'preview_token': preview['preview_token']})
    assert replay['receipt'] == result['receipt'] and _tree(workspace) == before


@pytest.mark.owner_assets
def test_bundle_preview_token_binds_bytes_and_browser_paths_are_rejected(owner):
    gateway, workspace, bundle = owner
    initial = gateway.import_preview({"bundle_id": "TEST_BUNDLE"})
    package = bundle / "package.json"
    package.write_text(package.read_text(encoding="utf-8") + "\n", encoding="utf-8")
    before = _tree(workspace)
    with pytest.raises(DashboardOwnerError) as error:
        gateway.import_apply({"bundle_id": "TEST_BUNDLE", "preview_token": initial["preview_token"]})
    assert error.value.code == "preview_stale"
    with pytest.raises(DashboardOwnerError) as error:
        gateway.import_preview({"bundle_id": "TEST_BUNDLE", "path": str(package)})
    assert error.value.code == "unknown_field"
    with pytest.raises(DashboardOwnerError) as error:
        gateway.import_preview({"bundle_id": "UNREGISTERED"})
    assert error.value.code == "bundle_not_registered"
    assert _tree(workspace) == before


def test_input_validation_and_secret_free_child(monkeypatch):
    gateway = OwnerGateway({})
    for options in ({"limit": True}, {"limit": 101}, {"offset": -1}, {"query": []}):
        with pytest.raises(DashboardOwnerError):
            gateway.search(**options)
    monkeypatch.setenv("DEEPSEEK_API_KEY", "test-secret-never-a-real-key")
    monkeypatch.setenv("PYTHONPATH", "untrusted-extra-import-root")
    assert "DEEPSEEK_API_KEY" not in _env() and "PYTHONPATH" not in _env()
    with pytest.raises(DashboardOwnerError):
        gateway.entity("../../somewhere")


@pytest.mark.owner_assets
def test_owner_corrupt_database_is_unavailable_not_zero(owner):
    gateway, workspace, _ = owner
    database = workspace / "data" / "quick_scan" / "scan_observations.sqlite"
    database.write_bytes(b"Not a database: isolated corruption regression")
    result = gateway.status()
    assert result["available"] is False
    assert result["error"]["code"] in {"owner_store_unreadable", "observation_read_unavailable"}
    assert "entity_count" not in result


def test_transport_timeout_remains_named(monkeypatch, tmp_path):
    code = tmp_path / "stockwiki"
    code.mkdir()
    (code / "quick_scan_dashboard_cli.py").touch()
    gateway = OwnerGateway({"stockwiki_python": sys.executable, "stockwiki_root": str(tmp_path),
                            "workspace_root": str(tmp_path)})
    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired("isolated owner", 1)
    monkeypatch.setattr(subprocess, "run", timeout)
    assert gateway.status()["error"]["code"] == "owner_timeout"


@pytest.mark.owner_assets
def test_score_conditions_use_original_three_valued_owner_grammar(owner):
    gateway, workspace, _ = owner
    before = _tree(workspace)
    conditions = [{"field": "score.iqs_01", "op": ">=", "value": 8}]
    result = gateway.search(conditions=conditions, condition_combine="all")
    assert [row["entity_id"] for row in result["rows"]] == [ENTITY]
    assert result["condition_rules"]["outcome_counts"] == {"pass": 1, "fail": 0, "unknown": 1}
    coverage = gateway.coverage()
    assert coverage["by_field"]["score.iqs_01"]["entities"] == 2
    with pytest.raises(DashboardOwnerError) as error:
        gateway.search(conditions=[{"field": "score.iqs_01", "op": "~", "value": 8}])
    assert error.value.code == "condition_unknown_operator"
    with pytest.raises(DashboardOwnerError) as error:
        gateway.search(view="unrecognized_view")
    assert error.value.code == "view_invalid"
    assert _tree(workspace) == before


def test_legacy_owner_file_has_its_own_module_and_only_the_public_runtime(tmp_path):
    program = """
import importlib
import sys
sys.path.insert(0, sys.argv[1])
legacy = importlib.import_module('dashboard_owner')
canonical = importlib.import_module('iqs_scan.workbench.dashboard_owner')
assert legacy is not canonical
assert legacy.OwnerGateway is canonical.OwnerGateway
assert legacy.owner_environment is canonical.owner_environment
assert not hasattr(legacy, '_env')
"""
    result = subprocess.run(
        [sys.executable, "-B", "-I", "-c", program, str(ROOT / "scripts")],
        cwd=tmp_path, capture_output=True, text=True, encoding="utf-8", timeout=30,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    assert result.returncode == 0, result.stderr
