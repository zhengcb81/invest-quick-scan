"""Product execution boundary tests; every child is a temporary fake owner CLI."""
import json
from pathlib import Path
import sys
import time
from concurrent.futures import ThreadPoolExecutor

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT/'scripts'))
from iqs_scan.workbench import dashboard_execution as gateway_module
ExecutionGateway = gateway_module.ExecutionGateway
DashboardExecutionError = gateway_module.DashboardExecutionError


def put(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(value), encoding="utf-8")
    return str(path)


def work_rows(bundle, rows):
    """Mutable ledger port in the typed fake owner, separate from frozen input."""
    admission = json.loads(Path(bundle['admission_config']).read_text())
    put(Path(admission['work_store']), {'work_items': rows})


@pytest.fixture
def deployment(tmp_path):
    source, runtime, bundle_dir = (tmp_path / name for name in ("source", "runtime", "bundle"))
    for folder in (source, runtime, bundle_dir):
        folder.mkdir()
    for folder in (source / "src", source / "src/utils", source / "src/config"):
        folder.mkdir(exist_ok=True)
        (folder / "__init__.py").write_text("")
    (source / "src/utils/quick_scan_refresh_inspect_cli.py").write_text('''
import json, pathlib, sys
request = json.loads(pathlib.Path(sys.argv[sys.argv.index("--request") + 1]).read_text())
assert not any("KEY" in name for name in __import__("os").environ)
print(json.dumps({"protocol":"stockqa.refresh_inspection/1.0.0", "API_requests":0, "reservation_created":False,
 "quote":{"budget_available":request.get("available", True), "max_http_requests":2}, "work_items":request.get("work_items", [])}))
''', encoding="utf-8")
    (source / "main_with_llm.py").write_text('''
import argparse, json, os, pathlib, sys, time
pathlib.Path("calls.txt").open("a").write("1\\n")
print("key=" + os.environ.get("MODEL_API_KEY", "none"), flush=True)
print("Bearer abcdefghijklmnopqrstuvwxyz", flush=True)
time.sleep(0.08)
result = {"argv": sys.argv[1:], "model_api_key_present": "MODEL_API_KEY" in os.environ}
pathlib.Path(sys.argv[sys.argv.index("--output")+1]).write_text(json.dumps(result))
''', encoding="utf-8")
    (source / "src/utils/quick_scan_model_policy_cli.py").write_text('''
import hashlib,json,pathlib,sys
assert len(sys.argv)==3 and sys.argv[1]=='--config'
assert pathlib.Path.cwd()==pathlib.Path(__file__).resolve().parents[2]
path=pathlib.Path(sys.argv[2]); raw=path.read_bytes(); document=json.loads(raw)
request=json.load(sys.stdin); operation=request['operation']
assert request['protocol']=='stockqa.model_policy_request/1.0.0'
if operation=='save':
 assert set(request)=={'protocol','operation','revision_sha256','policy'}
 if request['revision_sha256']!=hashlib.sha256(raw).hexdigest():
  print(json.dumps({'error_code':'settings_changed','API_requests':0,'network_calls':0}))
  raise SystemExit(2)
 document['quick_scan_model_policy']=request['policy']
 path.write_text(json.dumps(document),encoding='utf-8')
else:
 assert operation=='read' and set(request)=={'protocol','operation'}
providers=document.get('providers')
choices=[{'provider_config_ref':name,'model':entry.get('model','') if isinstance(entry.get('model'),str) else '',
          'enabled':entry.get('enabled') is True}
         for name,entry in sorted(providers.items()) if isinstance(entry,dict)] if isinstance(providers,dict) else []
print(json.dumps({'protocol':'stockqa.model_policy_response/1.0.0','operation':operation,
  'policy':document.get('quick_scan_model_policy'),'revision_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),
  'provider_config_refs':[row['provider_config_ref'] for row in choices], 'provider_choices':choices,
  'provider_metadata_available':isinstance(providers,dict),'effective':'next_run','API_requests':0,'network_calls':0}))
''', encoding="utf-8")
    (source / "src/utils/quick_scan_refresh_admission.py").write_text('''
import json, pathlib
class RefreshAdmissionService:
 def __init__(self, path, *, recovery_only=False): self.path=pathlib.Path(path)
 def read_registered(self, confirmation_id, *, recovery_only=False):
  data=json.loads(self.path.read_text())
  if data.get("permission_error"):
   error=ValueError("synthetic native permission refusal")
   error.reason=data["permission_error"]
   raise error
  if not recovery_only and data.get("current_permission_error"):
   error=ValueError("synthetic current send permission refusal")
   error.reason=data["current_permission_error"]
   raise error
  assert confirmation_id == "rc2_" + "a"*64
  return {"confirmation":{"confirmation_id":confirmation_id}}, {}, {}
''', encoding="utf-8")
    (source / 'src/utils/quick_scan_registered_permissions_cli.py').write_text('''
import json,pathlib,sys
assert len(sys.argv)==3 and sys.argv[1]=='--config'
assert pathlib.Path.cwd()==pathlib.Path(__file__).resolve().parents[2]
request=json.load(sys.stdin); mode=request['mode']; recovery=mode=='paid_response_recovery'
assert set(request)=={'protocol','mode','confirmation_id'}
assert request['protocol']=='stockqa.registered_permissions_request/1.0.0'
assert mode in ('current_permissions','paid_response_recovery')
confirmation=request['confirmation_id']
try:
 from .quick_scan_refresh_admission import RefreshAdmissionService
 service=RefreshAdmissionService(sys.argv[2],recovery_only=recovery)
 proof,_,_=service.read_registered(confirmation,recovery_only=recovery)
 assert proof['confirmation']['confirmation_id']==confirmation
except Exception as error:
 print(json.dumps({'error_code':getattr(error,'reason','owner_confirmation_permissions_rejected'),
                   'API_requests':0,'network_calls':0}))
 raise SystemExit(2)
print(json.dumps({'protocol':'stockqa.registered_permissions_response/1.0.0','status':'passed','mode':mode,
 'confirmation_id':confirmation,'permission_authenticated':True,'received_response_scope_verified':recovery,
 'API_requests':0,'network_calls':0}))
''', encoding='utf-8')
    (source / "src/utils/quick_scan_delivery_scope_cli.py").write_text('''
import json,pathlib
import sys
def delivery_scope_projection(path, request):
    assert request['entity_id'] == 'ENT_TEST'
    assert request.get('confirmation_id') in (None, 'rc2_' + 'a'*64)
    frozen = json.loads((path.parent/'bundle/inspection_request.json').read_text())
    rows = json.loads(path.read_text()).get('work_items', frozen.get('work_items', []))
    if isinstance(rows, dict):
        rows = [dict(row, question_id=qid) for qid, row in rows.items()]
    qids = request['question_ids']
    indexed = {}
    for i, row in enumerate(rows):
        qid = row['question_id'] if 'question_id' in row else qids[i]
        indexed[qid] = {'question_id': qid, 'work_item_id': row.get('work_item_id', str(i)),
                        'status': row['status'], 'generation': row.get('generation', 1)}
    if request.get('confirmation_id') and set(indexed) - set(qids):
        raise ValueError('original_registered_scope_mismatch')
    return {'work_items': [indexed.get(qid, {'question_id': qid, 'work_item_id': None,
                                           'status': 'missing'}) for qid in qids],
            'items': [], 'consumers': []}

try:
    assert len(sys.argv) == 3 and sys.argv[1] == '--ledger'
    request = json.load(sys.stdin)
    assert request['protocol'] == 'stockqa.delivery_scope_request/1.0.0'
    assert request['operation'] == 'inspect'
    result = delivery_scope_projection(pathlib.Path(sys.argv[2]), request['scope'])
except Exception:
    print(json.dumps({'error_code':'original_delivery_export_rejected','API_requests':0}))
    raise SystemExit(2)
print(json.dumps({'protocol':'stockqa.delivery_scope_response/1.0.0','operation':'inspect','status':'ok',
    'result':result,'API_requests':0,'network_calls':0}))
''', encoding='utf8')
    llm = put(runtime / "llm_apis.json", {"providers": {"test": {"api_key": "never-return-this"}}, "quick_scan_model_policy": {"models": ["first", "second"]}})
    ledger, policy = put(tmp_path / "ledger.sqlite", {}), put(tmp_path / "policy.json", {})
    bundle = {"entity_id": "ENT_TEST", "company": "Test Corporation", "provider": "test", "confirmation_id": "rc2_" + "a"*64}
    for key in ("questions", "manifest", "identity_snapshot", "c06_authority", "owner_config", "spend_authorization", "inspection_request"):
        bundle[key] = put(bundle_dir / (key + ".json"), {"entity_id": "ENT_TEST"} if key in {"identity_snapshot", "inspection_request"} else {})
    put(Path(bundle['inspection_request']), {'entity_id': 'ENT_TEST', 'question_ids': ['Q1'],
        'work_items': [{'question_id': 'Q1', 'work_item_id': 'original-work', 'status': 'pending'}]})
    bundle["admission_config"] = put(bundle_dir / "admission.json", {"work_store": ledger, "budget_policy_file": policy})
    config = {"stockqa_root": str(source), "stockqa_python": sys.executable, "runtime_dir": str(runtime),
              "state_root": str(tmp_path / "state"), "model_policy_path": llm, "bundles": {"test": bundle}}
    return config, runtime, bundle


def test_batch_work_classification_does_not_repeat_dispatch_permissions(deployment, monkeypatch):
    config, _, bundle = deployment
    gateway = ExecutionGateway(config)
    calls = []
    original = gateway._registered_permissions
    def permissions(*args, **kwargs):
        calls.append('permissions')
        return original(*args, **kwargs)
    monkeypatch.setattr(gateway, '_registered_permissions', permissions)
    classified = gateway.preview({'bundle_id': 'test'}, check_permissions=False)
    assert classified['can_start'] is True
    assert classified['permissions_check']['status'] == 'not_checked'
    assert classified['API_requests'] == 0 and calls == []
    # Actual launch validation remains authoritative and rejects revoked rights.
    path = Path(bundle['admission_config'])
    value = json.loads(path.read_text())
    value['permission_error'] = 'delegation_revoked'
    path.write_text(json.dumps(value))
    with pytest.raises(DashboardExecutionError):
        gateway.start({'bundle_id': 'test'})
    assert calls == ['permissions']


def wait_done(gateway, run_id):
    deadline = time.monotonic() + 8
    while run_id in gateway._processes and time.monotonic() < deadline:
        time.sleep(0.01)
    assert run_id not in gateway._processes


def start(gateway):
    preview = gateway.preview({"bundle_id": "test"})
    return gateway.start({"bundle_id": "test", "preview_id": preview["preview_id"]})


def test_dashboard_job_bundle_selection_proves_all_requested_coordinates(deployment):
    config, _, bundle = deployment
    put(Path(bundle["identity_snapshot"]), {"payload": {"entity_id": "ENT_TEST",
        "listings": [{"listing_id": "LST_A", "security_id": "SEC_A", "ticker": "TEST", "exchange_raw": "NASDAQ"},
                     {"listing_id": "LST_B", "security_id": "SEC_A", "ticker": "TEST", "exchange_raw": "NYSE"}]}})
    put(Path(bundle["manifest"]), {"profile": {"entity_id": "ENT_TEST",
        "security_id": "SEC_A", "as_of": "2026-10-31", "ticker": "TEST", "exchange": "NASDAQ"}})
    put(Path(bundle["owner_config"]), {"subject_key": "ASJ_A@3"})
    gateway = ExecutionGateway({**config, "bundles": {"test": bundle, "second": bundle}})
    requested = {"bundle_id": "test", "entity_id": "ENT_TEST", "listing_id": "LST_A",
                 "analysis_subject_id": "ASJ_A", "as_of": "2026-10-31"}
    registration = gateway.resolve_job_bundle(**requested)
    assert registration["bundle_id"] == "test"
    assert registration["bundle_fingerprint"] == gateway.bundle_registration("test")["bundle_fingerprint"]
    for key, value, error in (
        ("bundle_id", None, "bundle_selection_required"),
        ("entity_id", "ENT_OTHER", "entity_mismatch"),
        ("listing_id", "LST_B", "bundle_listing_mismatch"),
        ("analysis_subject_id", "ASJ_B", "bundle_subject_mismatch"),
        ("as_of", "2026-11-01", "bundle_as_of_mismatch"),
    ):
        with pytest.raises(DashboardExecutionError) as caught:
            gateway.resolve_job_bundle(**{**requested, key: value})
        assert caught.value.code == error
    assert gateway.tasks(inspect_owner=False)["tasks"] == []


def test_stalled_owner_preview_does_not_block_another_registered_start(deployment, monkeypatch):
    import threading

    config, _, bundle = deployment
    gateway = ExecutionGateway({**config, "bundles": {
        "test": bundle, "second": {**bundle, "entity_id": "ENT_OTHER"}}})
    entered, release = threading.Event(), threading.Event()

    def preview(selection, **kwargs):
        bundle_id = selection["bundle_id"]
        if bundle_id == "test":
            entered.set()
            assert release.wait(10)
        return {**gateway.bundle_registration(bundle_id), "can_start": True, "readonly_recovery": False}

    monkeypatch.setattr(gateway, "preview", preview)
    with ThreadPoolExecutor(2) as pool:
        first = pool.submit(gateway.start, {"bundle_id": "test"})
        assert entered.wait(3)
        second = pool.submit(gateway.start, {"bundle_id": "second"})
        try:
            result = second.result(timeout=5)
            assert result["process_started"] is True
        finally:
            release.set()
        other = first.result(timeout=5)
    for launch in (result, other):
        wait_done(gateway, launch["run"]["run_id"])


def test_job_fingerprint_mismatch_refuses_before_owner_preview(deployment, monkeypatch):
    config, _, _ = deployment
    gateway = ExecutionGateway(config)
    monkeypatch.setattr(gateway, "preview", lambda *_: pytest.fail("unbound registration read owner"))
    with pytest.raises(DashboardExecutionError) as caught:
        gateway.start({"bundle_id": "test", "entity_id": "ENT_TEST", "bundle_fingerprint": "0" * 64})
    assert caught.value.code == "bundle_changed"
    assert caught.value.prelaunch_not_started is True


def forbid_model_launch(monkeypatch):
    """Allow real read-only native CLI fixtures, forbid only the model child."""
    original = gateway_module.subprocess.Popen
    def guarded(argv, *args, **kwargs):
        if any(str(value).endswith('main_with_llm.py') for value in argv):
            pytest.fail('current refusal launched the model child')
        return original(argv, *args, **kwargs)
    monkeypatch.setattr(gateway_module.subprocess, 'Popen', guarded)


def test_start_without_optional_preview_checks_current_owner_and_launches_once(deployment):
    config, runtime, _ = deployment
    gateway = ExecutionGateway(config)
    result = gateway.start({'bundle_id': 'test'})
    assert result['status'] == 'started' and result['process_started'] is True
    repeated = gateway.start({'bundle_id': 'test', 'preview_id': 'discarded-preview'})
    assert repeated['status'] == 'attached' and repeated['process_started'] is False
    assert repeated['run']['run_id'] == result['run']['run_id']
    wait_done(gateway, result['run']['run_id'])
    assert (runtime / 'calls.txt').read_text().splitlines() == ['1']


def test_read_only_inspection_needs_no_new_dispatch_permission_or_model_config(deployment, monkeypatch):
    config, runtime, bundle = deployment
    gateway = ExecutionGateway(config)
    put(Path(bundle['inspection_request']), {'entity_id': 'ENT_TEST', 'available': False, 'question_ids': ['Q1'],
        'work_items': [{'status': 'pending', 'work_item_id': 'original-work'}]})
    admission = json.loads(Path(bundle['admission_config']).read_text())
    admission['permission_error'] = 'delegation_revoked'
    put(Path(bundle['admission_config']), admission)
    original = gateway._registered_permissions
    calls = []
    def permission_read(*args, **kwargs):
        calls.append('permission')
        return original(*args, **kwargs)
    monkeypatch.setattr(gateway, '_registered_permissions', permission_read)
    forbid_model_launch(monkeypatch)
    view = gateway.preview({'bundle_id': 'test'}, read_only=True)
    assert view['status'] == 'inspected' and view['inspection']['work_items'][0]['status'] == 'pending'
    assert view['permissions_check']['status'] == 'not_checked' and view['can_start'] is False
    assert view['preview_id'] is None and calls == []
    assert gateway.preview({'bundle_id': 'test'})['can_start'] is False and calls == ['permission']
    Path(bundle['spend_authorization']).unlink()
    (runtime/'llm_apis.json').unlink()
    assert gateway.preview({'bundle_id': 'test'}, read_only=True)['status'] == 'inspected'
    assert calls == ['permission'] and not (runtime/'calls.txt').exists()


def test_shared_company_config_is_bound_and_forwarded_only_for_execution(deployment):
    config, runtime, bundle = deployment
    gateway = ExecutionGateway(config)
    output = runtime/'output.json'
    assert '--shared-company-config' not in gateway._command(bundle, Path(config['stockqa_root']), output)
    shared = runtime/'shared-company.json'
    put(shared, {'schema_version':'1.0.0','evidence_boards':[]})
    bundle['shared_company_config'] = str(shared)
    before = gateway._fingerprint(bundle)
    command = gateway._command(bundle, Path(config['stockqa_root']), output)
    assert command[command.index('--shared-company-config')+1] == str(shared)
    recovery = gateway._command(bundle, Path(config['stockqa_root']), output, recovery=True)
    assert recovery[recovery.index('--shared-company-config') + 1] == str(shared)
    assert '--recover-checkpoints' in recovery and '--seal-deliveries' in recovery
    assert '--spend-authorization' not in recovery
    put(shared, {'schema_version':'1.0.0','evidence_boards':[{'changed':True}]})
    assert gateway._fingerprint(bundle) != before
    shared.unlink()
    assert 'shared_company_config' in gateway._deployment(bundle)[-1]


@pytest.mark.parametrize('request_entity', ['ENT_TEST', 'ENT_OTHER'])
def test_read_only_work_inspection_does_not_require_new_scan_inputs(deployment, monkeypatch, request_entity):
    config, runtime, bundle = deployment
    for field in ('questions', 'manifest', 'identity_snapshot', 'c06_authority',
                  'owner_config', 'spend_authorization'):
        Path(bundle[field]).unlink()
    for field in ('provider', 'company', 'confirmation_id'):
        bundle.pop(field)
    (runtime/'llm_apis.json').unlink()
    put(Path(bundle['inspection_request']), {'entity_id': request_entity, 'question_ids': ['IQS_11'],
        'work_items': [{'question_id': 'IQS_11', 'status': 'delivered'}]})
    gateway = ExecutionGateway(config)
    monkeypatch.setattr(gateway, '_registered_permissions',
        lambda *args: pytest.fail('viewing work must not request new dispatch permission'))
    forbid_model_launch(monkeypatch)
    view = gateway.preview({'bundle_id': 'test'}, read_only=True)
    if request_entity == 'ENT_TEST':
        assert view['status'] == 'inspected'
        assert view['inspection']['work_items'][0]['status'] == 'delivered'
        assert view['can_start'] is False and view['permissions_check']['status'] == 'not_checked'
    else:
        assert view['status'] == 'blocked' and 'inspection_entity_mismatch' in view['missing']
    assert gateway.preview({'bundle_id': 'test'})['status'] == 'blocked'
    assert not (runtime/'calls.txt').exists()


def test_start_after_service_restart_does_not_require_old_memory_preview(deployment):
    config, runtime, _ = deployment
    old_gateway = ExecutionGateway(config)
    old_preview = old_gateway.preview({'bundle_id': 'test'})
    restarted = ExecutionGateway(config)
    assert old_preview['preview_id'] is None
    result = restarted.start({'bundle_id': 'test', 'preview_id': old_preview['preview_id']})
    wait_done(restarted, result['run']['run_id'])
    assert result['process_started'] is True
    assert (runtime / 'calls.txt').read_text().splitlines() == ['1']


def test_start_uses_latest_allowed_work_instead_of_requiring_old_snapshot_equality(deployment):
    config, runtime, bundle = deployment
    gateway = ExecutionGateway(config)
    old = gateway.preview({'bundle_id': 'test'})
    put(Path(bundle['inspection_request']), {'entity_id': 'ENT_TEST', 'question_ids':['Q1'],
        'work_items': [{'status': 'delivered', 'work_item_id': 'already-completed'}]})
    latest = gateway.preview({'bundle_id': 'test'})
    assert latest['can_start'] is True and latest['readonly_recovery'] is True
    assert latest['inspection_sha256'] != old['inspection_sha256']
    result = gateway.start({'bundle_id': 'test', 'preview_id': old['preview_id']})
    wait_done(gateway, result['run']['run_id'])
    assert (runtime / 'calls.txt').read_text().splitlines() == ['1']


@pytest.mark.parametrize('current_block', ['budget', 'unknown_work', 'permission'])
def test_optional_preview_cannot_bypass_current_native_refusal(deployment, monkeypatch, current_block):
    config, runtime, bundle = deployment
    gateway = ExecutionGateway(config)
    if current_block == 'budget':
        put(Path(bundle['inspection_request']), {'entity_id': 'ENT_TEST', 'available': False, 'question_ids':['Q1']})
    elif current_block == 'unknown_work':
        put(Path(bundle['inspection_request']), {'entity_id': 'ENT_TEST', 'question_ids':['Q1'],
            'work_items': [{'status': 'uncertain', 'work_item_id': 'unknown-response'}]})
    else:
        admission = json.loads(Path(bundle['admission_config']).read_text())
        admission['permission_error'] = 'delegation_revoked'
        put(Path(bundle['admission_config']), admission)
    forbid_model_launch(monkeypatch)
    with pytest.raises(DashboardExecutionError) as caught:
        gateway.start({'bundle_id': 'test'})
    assert caught.value.code == 'execution_not_ready'
    assert caught.value.prelaunch_not_started is True
    assert not list(gateway.state_root.glob('run-*')) and not (runtime / 'calls.txt').exists()


def test_explicit_work_lease_reaches_only_new_native_process_without_rewriting_legacy(deployment):
    config, runtime, bundle = deployment
    gateway = ExecutionGateway(config)
    legacy = gateway._command(bundle, Path(config['stockqa_root']), runtime/'legacy-output.json')
    assert '--work-lease-seconds' not in legacy
    old_fingerprint = gateway.bundle_registration('test')['bundle_fingerprint']
    old_execution = gateway._fingerprint(bundle, execution=True)
    bundle['work_lease_seconds'] = 3600
    gateway = ExecutionGateway(config)
    assert gateway.bundle_registration('test')['bundle_fingerprint'] == old_fingerprint
    assert gateway._fingerprint(bundle, execution=True) != old_execution
    run = start(gateway)['run']
    wait_done(gateway, run['run_id'])
    argv = json.loads(Path(run['result_path']).read_text(encoding='utf-8'))['argv']
    assert argv[argv.index('--work-lease-seconds') + 1] == '3600'
    assert '--work-lease-seconds' not in legacy
    assert (runtime/'calls.txt').read_text().splitlines() == ['1']


@pytest.mark.parametrize('bad', [True, False, 0, -1, 86401, 600.0, '3600', None, float('inf'), float('nan')])
def test_invalid_work_lease_never_reaches_native_launch(deployment, monkeypatch, bad):
    config, runtime, bundle = deployment
    bundle['work_lease_seconds'] = bad
    gateway = ExecutionGateway(config)
    forbid_model_launch(monkeypatch)
    with pytest.raises(DashboardExecutionError):
        start(gateway)
    assert not (runtime/'calls.txt').exists()


def test_original_prewrite_refusal_has_positive_proof_and_never_creates_run(deployment,monkeypatch):
    code='execution_not_ready'
    config,runtime,bundle=deployment
    gateway=ExecutionGateway(config);registration=gateway.bundle_registration('test')
    preview={**registration,'can_start':code!='execution_not_ready','inspection_sha256':'b'*64,
        'blocked_reasons':['owner_budget_or_original_work_blocked'] if code=='execution_not_ready' else [],
        'API_requests':0,'database_writes':0}
    monkeypatch.setattr(gateway,'preview',lambda _, **kwargs:preview)
    monkeypatch.setattr(gateway_module.subprocess,'Popen',lambda *a,**k:pytest.fail('preflight cannot launch'))
    with pytest.raises(DashboardExecutionError) as caught:
        gateway.start({'bundle_id':'test','preview_id':'frozen'})
    assert caught.value.code==code
    proof=gateway.prelaunch_refusal(caught.value,registration)
    assert proof['phase']=='before_process_reference' and proof['new_process_started'] is False
    assert proof['API_requests']==proof['database_writes']==0
    assert not list(gateway.state_root.glob('run-*')) and not (runtime/'calls.txt').exists()
    generic=DashboardExecutionError(code,'same code is not positive proof',409,preview)
    assert gateway.prelaunch_refusal(generic,registration) is None


@pytest.mark.parametrize('fault',[None,'prior_ref','unknown_work','permission','changed_scope','bad_time','generic_reason','new_intent','boolean_counter'])
def test_explicit_legacy_prelaunch_uses_original_namespace_scope_and_current_native_guard(deployment,monkeypatch,fault):
    config,runtime,bundle=deployment
    gateway=ExecutionGateway(config);registration=gateway.bundle_registration('test')
    entry={**registration,'launch_uncertain':True,'run_id':None,
        'launch_requested_at':'2026-10-27T00:00:00Z','blocked_reasons':['execution_not_ready']}
    preview={**registration,'can_start':True,'API_requests':0,'database_writes':0,
        'permissions_check':{'status':'passed'},'inspection':{'work_items':[]}}
    if fault=='prior_ref':monkeypatch.setattr(gateway,'_records',lambda:[{'bundle_id':'test'}])
    if fault=='unknown_work':preview['inspection']['work_items']=[{'status':'leased'}]
    if fault=='permission':preview['permissions_check']['status']='rejected'
    if fault=='changed_scope':entry['scope_id']='unrelated-scope'
    if fault=='bad_time':entry['launch_requested_at']='not-a-time'
    if fault=='generic_reason':entry['blocked_reasons']=['launch_reference_unknown']
    if fault=='new_intent':entry['launch_intent_profile']='iqs.dashboard_launch_intent/1.1.0'
    if fault=='boolean_counter':preview['API_requests']=False
    monkeypatch.setattr(gateway,'preview',lambda _:preview)
    monkeypatch.setattr(gateway_module.subprocess,'Popen',lambda *a,**k:pytest.fail('classification cannot launch'))
    proof=gateway.inspect_legacy_prelaunch(entry)
    if fault is None:
        assert proof['status']=='local_refusal_reconciled' and proof['original_references_absent'] is True
        assert proof['past_HTTP_history_attested'] is False and proof['API_requests']==0
    else:assert proof is None
    assert not list(gateway.state_root.glob('run-*')) and not (runtime/'calls.txt').exists()


def test_unconfigured_status_and_read_do_not_create_state(tmp_path):
    gateway = ExecutionGateway({"state_root": str(tmp_path / "state")})
    assert gateway.status()["configured"] is False
    assert gateway.tasks()["tasks"] == []
    assert gateway.settings()["configured"] is False
    assert not (tmp_path / "state").exists()


def test_deployment_availability_is_distinct_from_registration(deployment):
    config, _, _ = deployment
    assert ExecutionGateway(config).status()['available'] is True
    config['runtime_dir'] = ''
    assert ExecutionGateway(config).status()['available'] is False


def test_first_policy_setup_is_editable_template_without_saving_or_enabling(deployment):
    config, runtime, _ = deployment
    path=runtime/'llm_apis.json'
    put(path,{'providers':{'test':{'api_key':'sentinel-do-not-return'}}})
    before=path.read_bytes()
    result=ExecutionGateway(config).settings()
    assert result['configured'] is False and result['editable'] is True
    assert result['needs_initial_policy'] is True and result['policy']['configured'] is False
    assert 'sentinel-do-not-return' not in json.dumps(result)
    assert path.read_bytes()==before


def test_settings_lists_only_original_provider_names_models_and_enabled_flags(deployment):
    config, runtime, _ = deployment
    path = runtime / 'llm_apis.json'
    put(path, {'providers': {
        'route_a': {'model': 'actual-model-a', 'enabled': True, 'api_key': 'provider-secret-sentinel', 'base_url': 'https://not-returned.invalid/'},
        'route_b': {'enabled': False, 'api_key_env': 'PRIVATE_ENV_REFERENCE'},
    }, 'quick_scan_model_policy': {'models': ['existing-choice']}})
    before = path.read_bytes()
    result = ExecutionGateway(config).settings()
    assert result['provider_config_refs'] == ['route_a', 'route_b']
    assert result['provider_choices'] == [
        {'provider_config_ref': 'route_a', 'model': 'actual-model-a', 'enabled': True},
        {'provider_config_ref': 'route_b', 'model': '', 'enabled': False},
    ]
    encoded = json.dumps(result)
    assert all(value not in encoded for value in ('provider-secret-sentinel', 'not-returned.invalid', 'PRIVATE_ENV_REFERENCE'))
    assert result['policy'] == {'models': ['existing-choice']} and result['API_requests'] == 0
    assert path.read_bytes() == before and not (runtime / 'calls.txt').exists()


def test_list_2000_task_references_does_not_run_2000_inspection_processes(tmp_path, monkeypatch):
    gateway=ExecutionGateway({'state_root':str(tmp_path/'state')})
    rows = [
        {"run_id": f"run-{index:032x}", "bundle_id": f"b{index}", "process_state": "process_exited",
         "launcher_state": "running", "started_at": f"{index:04}"}
        for index in range(2000)
    ]

    def records(run_ids=None):
        return [dict(row) for row in rows if run_ids is None or row["run_id"] in run_ids]

    monkeypatch.setattr(gateway, "_records", records)

    def no_inspect(*args,**kwargs):raise AssertionError('Readonly reference listing must not launch owner inspectors')
    monkeypatch.setattr(gateway,'preview',no_inspect)
    page=gateway.tasks(inspect_owner=False)
    assert page['total']==2000 and len(page['tasks'])==50 and page['next_offset']==50
    selected=gateway.tasks(run_ids=['run-'+f'{0:032x}'],inspect_owner=False)
    assert len(selected['tasks'])==1 and selected['tasks'][0]['bundle_id']=='b0'
    assert gateway.active_references()['tasks']==[]


def test_stale_control_file_is_not_a_permanent_lock(deployment):
    config, runtime, _ = deployment
    state=Path(config['state_root']);state.mkdir()
    (state/'start.lock').write_text('stale from previous process')
    gateway=ExecutionGateway(config)
    result=start(gateway)
    wait_done(gateway,result['run']['run_id'])
    assert (runtime/'calls.txt').read_text().splitlines()==['1']


def test_unknown_persisted_process_cannot_resume_by_direct_post(deployment, monkeypatch):
    config, runtime, _ = deployment
    gateway = ExecutionGateway(config)
    run_id = start(gateway)['run']['run_id']
    wait_done(gateway, run_id)
    record_path = Path(config['state_root']) / (run_id + '.json')
    record = json.loads(record_path.read_text(encoding='utf8'))
    record.update(process_state='needs_original_inspection', launcher_state='paused')
    put(record_path, record)
    monkeypatch.setattr(gateway_module, '_probe_process', lambda pid: 'unknown')
    restarted = ExecutionGateway(config)
    assert 'resume' not in restarted.tasks()['tasks'][0]['allowed_actions']
    with pytest.raises(DashboardExecutionError) as raised:
        restarted.control(run_id, 'resume')
    assert raised.value.code == 'original_process_unknown'
    assert (runtime/'calls.txt').read_text().splitlines() == ['1']


def orphaned_pending_run(deployment, *, pid=67890):
    """A local reference after gateway loss; never a real runtime or paid CLI."""
    config, runtime, bundle = deployment
    inspector = Path(config['stockqa_root']) / 'src/utils/quick_scan_refresh_inspect_cli.py'
    inspector.write_text(inspector.read_text(encoding='utf8').replace(
        'request.get("work_items", [])', '[{"status":"pending"}]'), encoding='utf8')
    gateway = ExecutionGateway(config)
    run_id = 'run-' + 'f' * 32
    folder = gateway.state_root / run_id
    folder.mkdir(parents=True)
    record = {'protocol': 'iqs.dashboard_process_reference/1.0.0', 'run_id': run_id,
        'bundle_id': 'test', 'entity_id': bundle['entity_id'],
        'bundle_fingerprint': gateway._fingerprint(bundle), 'process_state': 'running',
        'launcher_state': 'paused', 'launch_attempt': 1, 'pid': pid,
        'started_at': '2026-10-25T00:00:00Z', 'result_path': str(folder / 'result.json'),
        'log_path': str(folder / 'process.log')}
    path = gateway.state_root / (run_id + '.json')
    put(path, record)
    return gateway, run_id, path


def retirement_pending_run(deployment):
    """Exact registered fake scope; no original owner, work DB or model call."""
    config, runtime, bundle = deployment
    gateway, run_id, path = orphaned_pending_run(deployment)
    inspector = Path(config['stockqa_root']) / 'src/utils/quick_scan_refresh_inspect_cli.py'
    inspector.write_text(inspector.read_text().replace('[{"status":"pending"}]',
        '[{"question_id":"Q1","status":"pending"}]'))
    request = json.loads(Path(bundle['inspection_request']).read_text())
    request['question_ids'] = ['Q1']
    put(Path(bundle['inspection_request']), request)
    record = json.loads(path.read_text())
    record['bundle_fingerprint'] = gateway._fingerprint(bundle)
    put(path, record)
    return gateway, run_id, path


def native_progress_run(deployment, work_items):
    config,runtime,bundle=deployment
    gateway,run_id,path=orphaned_pending_run(deployment)
    inspector=Path(config['stockqa_root'])/'src/utils/quick_scan_refresh_inspect_cli.py'
    inspector.write_text(inspector.read_text().replace('[{"status":"pending"}]','request.get("work_items", [])'))
    request=json.loads(Path(bundle['inspection_request']).read_text())
    request['work_items']=work_items
    request['question_ids'] = (list(work_items) if isinstance(work_items, dict) else
        [row.get('question_id', f'Q{i}') for i, row in enumerate(work_items, 1)])
    put(Path(bundle['inspection_request']),request)
    record=json.loads(path.read_text());record['bundle_fingerprint']=gateway._fingerprint(bundle);put(path,record)
    return gateway,run_id,path


def test_native_keyed_work_progress_is_visible_while_lease_blocks_dispatch(deployment):
    _,runtime,bundle=deployment
    rows={f'Q{i}':{'status':'result_ready' if i<8 else 'leased' if i<12 else 'pending',
                   'work_item_id':f'WORK_{i}','generation':1} for i in range(33)}
    gateway,run_id,path=native_progress_run(deployment,rows)
    before=path.read_bytes();ledger=Path(json.loads(Path(bundle['admission_config']).read_text())['work_store'])
    ledger_before=ledger.read_bytes()
    task=gateway.tasks(run_ids=[run_id])['tasks'][0]
    assert task['owner_preview']['can_start'] is False
    assert task['status_counts']=={'result_ready':8,'leased':4,'pending':21}
    assert task['counts']==task['status_counts']
    assert task['status_counts_source']=='stockqa.read_only_work_projection/1.0.0'
    assert task['status_counts_is_cached_projection'] is False
    assert task['inspection_observed_at']==task['status_counts_observed_at']
    assert '原scope' in task['progress_label'] and '已保存8' in task['progress_label'] and '在途4' in task['progress_label']
    assert path.read_bytes()==before and ledger.read_bytes()==ledger_before and not(runtime/'calls.txt').exists()


def test_progress_cache_keeps_its_original_time_and_never_launches_new_inspection_on_poll(deployment,monkeypatch):
    rows={'Q1':{'status':'result_ready'},'Q2':{'status':'pending'}}
    gateway,run_id,path=native_progress_run(deployment,rows)
    gateway.control(run_id,'inspect')
    observed=gateway._owner_snapshots[run_id]['observed_at']
    def forbidden(*args,**kwargs):raise AssertionError('Cached progress cannot issue a new owner process')
    monkeypatch.setattr(gateway,'_inspect_work',forbidden)
    with monkeypatch.context() as display:
        def no_preflight(*args,**kwargs):raise AssertionError('Display polling cannot recheck execution')
        for method in ('_fingerprint','_seal_preflight','_retirement_work_summary'):
            display.setattr(gateway,method,no_preflight)
        task=gateway.tasks(run_ids=[run_id],inspect_owner=False)['tasks'][0]
    assert task['status_counts']=={'result_ready':1,'pending':1}
    assert task['status_counts_is_cached_projection'] is True
    assert task['status_counts_observed_at']==observed
    assert '缓存' in task['progress_label'] and observed in task['progress_label']


def test_uninspected_running_reference_is_explicit_unknown_progress_not_empty_counts(deployment,monkeypatch):
    gateway,run_id,_=native_progress_run(deployment,{'Q1':{'status':'pending'}})
    def forbidden(*args,**kwargs):raise AssertionError('Reference listing cannot inspect owner')
    monkeypatch.setattr(gateway,'preview',forbidden)
    task=gateway.tasks(run_ids=[run_id],inspect_owner=False)['tasks'][0]
    assert task['status_counts'] is None and task['counts'] is None
    assert '未读取' in task['progress_label']
    assert task['work_completion_authoritative'] is False


@pytest.mark.parametrize('cached',[False,True])
def test_recovery_actions_need_no_cached_inspection_but_recheck_when_clicked(deployment,monkeypatch,cached):
    gateway,run_id,path=native_progress_run(deployment,{'Q1':{'status':'pending'}})
    before=path.read_bytes()
    calls=[]
    def blocked(_, **kwargs):
        calls.append('fresh')
        raise DashboardExecutionError('owner_transport_unavailable','Original owner unavailable',503)
    monkeypatch.setattr(gateway,'preview',blocked)
    if cached:
        gateway._owner_snapshots[run_id]={'preview':{'can_start':False,'inspection':{}},'observed_at':'2026-10-25T00:00:00Z'}
    task=gateway.tasks(run_ids=[run_id],inspect_owner=False)['tasks'][0]
    assert {'resume','seal','retire'} <= set(task['allowed_actions'])
    assert calls==[] and task['counts'] is None and path.read_bytes()==before
    with pytest.raises(DashboardExecutionError,match='Original owner unavailable'):
        gateway.control(run_id,'resume')
    assert calls==['fresh'] and path.read_bytes()==before


@pytest.mark.parametrize('rows',[{'Q1':{}},{'Q1':{'status':'future-unrecognized'}},[]])
def test_missing_or_unrecognized_progress_does_not_invent_zero_completion(deployment,rows):
    gateway,run_id,_=native_progress_run(deployment,rows)
    task=gateway.tasks(run_ids=[run_id])['tasks'][0]
    assert task['status_counts'] is None and task['counts'] is None
    assert '无法核实' in task['progress_label']
    assert task['work_completion_authoritative'] is False


def test_legacy_list_work_progress_projects_exact_native_counts(deployment):
    gateway,run_id,_=native_progress_run(deployment,[{'status':'failed'},{'status':'delivered'},{'status':'uncertain'}])
    task=gateway.tasks(run_ids=[run_id])['tasks'][0]
    assert task['status_counts']=={'failed':1,'delivered':1,'uncertain':1}
    assert '失败1' in task['progress_label'] and '待核实1' in task['progress_label'] and '已交付1' in task['progress_label']


def test_failed_fresh_inspection_never_presents_earlier_cached_counts_as_fresh(deployment,monkeypatch):
    gateway,run_id,_=native_progress_run(deployment,{'Q1':{'status':'result_ready'}})
    gateway.control(run_id,'inspect')
    def unavailable(*args,**kwargs):raise DashboardExecutionError('owner_transport_unavailable','offline fixture',503)
    monkeypatch.setattr(gateway,'preview',unavailable)
    task=gateway.tasks(run_ids=[run_id])['tasks'][0]
    assert task['inspection_status']=='unavailable'
    assert task['status_counts'] is None and task['counts'] is None
    assert '无法核实' in task['progress_label']


def test_retire_stopped_reference_with_expired_grant_preserves_owner_and_is_terminal(deployment, monkeypatch):
    _, runtime, bundle = deployment
    admission = Path(bundle['admission_config'])
    data = json.loads(admission.read_text())
    data['permission_error'] = 'delegation_expired_or_future'
    put(admission, data)
    gateway, run_id, path = retirement_pending_run(deployment)
    monkeypatch.setattr(gateway_module, '_probe_process', lambda _: 'absent')
    ledger = Path(data['work_store']); before = ledger.read_bytes()
    assert gateway.preview({'bundle_id':'test'})['can_start'] is False
    assert len(gateway.active_references()['tasks']) == 1
    raw = path.read_bytes()
    assert 'retire' in gateway.tasks()['tasks'][0]['allowed_actions']
    assert path.read_bytes() == raw
    retired = gateway.control(run_id, 'retire')
    assert retired['process_started'] is False and retired['API_requests'] == 0
    assert retired['run']['process_state'] == 'observed_stopped'
    assert retired['run']['launcher_state'] == 'retired'
    assert retired['run']['retirement']['process_evidence'] == 'absent'
    assert retired['run']['retirement']['work_status_counts'] == {'pending':1}
    assert gateway.active_references()['tasks'] == []
    assert gateway.tasks()['tasks'][0]['allowed_actions'] == ['inspect']
    after = path.read_bytes()
    assert gateway.control(run_id,'retire')['status'] == 'already_retired'
    assert path.read_bytes() == after
    for action in ['resume','pause']:
        with pytest.raises(DashboardExecutionError) as error: gateway.control(run_id,action)
        assert error.value.code == 'run_retired'
    with pytest.raises(DashboardExecutionError) as error: gateway.start({'bundle_id':'test'})
    assert error.value.code == 'run_retired'
    assert ledger.read_bytes() == before and not (runtime/'calls.txt').exists()


@pytest.mark.parametrize('state', ['leased','uncertain','missing','unrecognized'])
def test_retire_refuses_unknown_original_work_even_if_pid_absent(deployment, monkeypatch, state):
    config, runtime, _ = deployment
    gateway, run_id, path = retirement_pending_run(deployment)
    inspector = Path(config['stockqa_root'])/'src/utils/quick_scan_refresh_inspect_cli.py'
    inspector.write_text(inspector.read_text().replace('"status":"pending"',f'"status":"{state}"'))
    scope = Path(deployment[2]['inspection_request'])
    put(scope, {**json.loads(scope.read_text()), 'work_items': [{'question_id': 'Q1', 'status': state}]})
    monkeypatch.setattr(gateway_module,'_probe_process',lambda _:'absent')
    before=path.read_bytes()
    assert 'retire' not in gateway.tasks()['tasks'][0]['allowed_actions']
    with pytest.raises(DashboardExecutionError) as error: gateway.control(run_id,'retire')
    assert error.value.code == 'retirement_work_unknown'
    assert path.read_bytes()==before and not (runtime/'calls.txt').exists()


@pytest.mark.parametrize('state', ['present','present_exited','unknown'])
def test_retire_never_uses_readonly_checkpoint_shortcut_to_bypass_os_unknown(deployment,monkeypatch,state):
    config,runtime,_=deployment
    gateway,run_id,path=retirement_pending_run(deployment)
    inspector=Path(config['stockqa_root'])/'src/utils/quick_scan_refresh_inspect_cli.py'
    inspector.write_text(inspector.read_text().replace('"status":"pending"','"status":"result_ready"'))
    observed=[]
    def probe(record,readonly): observed.append(readonly); return state
    monkeypatch.setattr(gateway_module,'_process_recovery_evidence',probe)
    before=path.read_bytes()
    assert 'retire' not in gateway.tasks()['tasks'][0]['allowed_actions']
    observed.clear()  # Existing readonly resume projection is a separate action.
    with pytest.raises(DashboardExecutionError) as error:gateway.control(run_id,'retire')
    assert error.value.code=='original_process_unknown'
    assert observed == [False]
    assert path.read_bytes()==before and not (runtime/'calls.txt').exists()


@pytest.mark.parametrize('fault',['owned_child','incomplete_scope'])
def test_retire_never_overrides_original_process_inputs_or_scope(deployment,monkeypatch,fault):
    config,runtime,bundle=deployment
    gateway,run_id,path=retirement_pending_run(deployment)
    if fault=='owned_child':gateway._processes[run_id]=object()
    else:
        inspector=Path(config['stockqa_root'])/'src/utils/quick_scan_refresh_inspect_cli.py'
        inspector.write_text(inspector.read_text().replace('"question_id":"Q1"','"question_id":"OTHER"'))
        scope = Path(bundle['inspection_request'])
        put(scope, {**json.loads(scope.read_text()), 'work_items': [{'question_id': 'OTHER', 'status': 'pending'}]})
    monkeypatch.setattr(gateway_module,'_probe_process',lambda _:'absent')
    before=path.read_bytes()
    with pytest.raises(DashboardExecutionError) as error:gateway.control(run_id,'retire')
    assert error.value.code=={'owned_child':'company_still_draining','incomplete_scope':'original_delivery_export_rejected'}[fault]
    assert path.read_bytes()==before and not (runtime/'calls.txt').exists()


def test_retire_rechecks_process_after_ui_offer_without_writing_on_change(deployment,monkeypatch):
    _,runtime,_=deployment
    gateway,run_id,path=retirement_pending_run(deployment)
    values=iter(['absent','present'])
    monkeypatch.setattr(gateway_module,'_process_recovery_evidence',lambda record,readonly:next(values))
    assert 'retire' in gateway.tasks()['tasks'][0]['allowed_actions']
    before=path.read_bytes()
    with pytest.raises(DashboardExecutionError) as error:gateway.control(run_id,'retire')
    assert error.value.code=='original_process_unknown'
    assert path.read_bytes()==before and not(runtime/'calls.txt').exists()


def test_retire_rechecks_original_work_after_cached_offer(deployment,monkeypatch):
    config,runtime,_=deployment
    gateway,run_id,path=retirement_pending_run(deployment)
    monkeypatch.setattr(gateway_module,'_probe_process',lambda _:'absent')
    assert 'retire' in gateway.tasks()['tasks'][0]['allowed_actions']
    inspector=Path(config['stockqa_root'])/'src/utils/quick_scan_refresh_inspect_cli.py'
    inspector.write_text(inspector.read_text().replace('"status":"pending"','"status":"leased"'))
    scope = Path(deployment[2]['inspection_request'])
    put(scope, {**json.loads(scope.read_text()), 'work_items': [{'question_id': 'Q1', 'status': 'leased'}]})
    before=path.read_bytes()
    with pytest.raises(DashboardExecutionError) as error:gateway.control(run_id,'retire')
    assert error.value.code=='retirement_work_unknown'
    assert path.read_bytes()==before and not(runtime/'calls.txt').exists()


def test_local_retire_ignores_new_scan_content_after_native_inspection(deployment,monkeypatch):
    _,runtime,bundle=deployment
    gateway,run_id,path=retirement_pending_run(deployment)
    def stopped(record,readonly):
        Path(bundle['questions']).write_text('changed while reading original state')
        return 'absent'
    monkeypatch.setattr(gateway_module,'_process_recovery_evidence',stopped)
    result = gateway.control(run_id, 'retire')
    assert result['run']['launcher_state'] == 'retired'
    assert not (runtime/'calls.txt').exists()


def test_work_display_and_local_retire_ignore_current_send_policy(deployment, monkeypatch):
    gateway, run_id, path = retirement_pending_run(deployment)
    _, runtime, bundle = deployment
    bundle.update(work_lease_seconds=-1, pack_size=-1, search_policy=str(runtime/'missing-search.json'))
    admission = json.loads(Path(bundle['admission_config']).read_text())
    ledger = Path(admission['work_store'])
    before = ledger.read_bytes()
    Path(admission['budget_policy_file']).unlink()
    (runtime/'llm_apis.json').unlink()
    monkeypatch.setattr(gateway_module, '_probe_process', lambda _: 'absent')
    task = gateway.tasks(run_ids=[run_id])['tasks'][0]
    assert task['status_counts'] == {'pending': 1}
    assert task['owner_preview']['permissions_check']['status'] == 'not_checked'
    result = gateway.control(run_id, 'retire')
    assert result['run']['launcher_state'] == 'retired'
    assert ledger.read_bytes() == before and not (runtime/'calls.txt').exists()


def test_retire_cached_task_projection_does_not_spawn_another_inspector(deployment,monkeypatch):
    gateway,run_id,_=retirement_pending_run(deployment)
    monkeypatch.setattr(gateway_module,'_probe_process',lambda _:'absent')
    gateway.control(run_id,'inspect')
    def no_inspect(*args,**kwargs):raise AssertionError('cached projection must not spawn another owner process')
    monkeypatch.setattr(gateway,'_inspect_work',no_inspect)
    assert 'retire' in gateway.tasks(inspect_owner=False)['tasks'][0]['allowed_actions']


def test_retired_reference_rejects_corrupt_local_proof_and_late_finish_cannot_unretire(deployment,monkeypatch):
    gateway,run_id,path=retirement_pending_run(deployment)
    monkeypatch.setattr(gateway_module,'_probe_process',lambda _:'absent')
    stale=json.loads(path.read_text())
    gateway.control(run_id,'retire')
    before=path.read_bytes()
    class LateProcess:
        stdout=[]
        def wait(self):return 0
    gateway._finish(LateProcess(),path,stale)
    assert path.read_bytes()==before
    record=json.loads(before);record['retirement']['process_evidence']='unknown';put(path,record)
    view = gateway.active_references()
    assert view['tasks'][0]['reference_error'] == 'process_reference_corrupt'
    assert view['tasks'][0]['process_state'] == 'needs_original_inspection'


def test_retire_product_api_unlocks_settings_only_after_explicit_safe_retirement(deployment,tmp_path,monkeypatch):
    from iqs_scan.workbench.dashboard_service import DashboardService
    _,runtime,_=deployment
    gateway,run_id,path=retirement_pending_run(deployment)
    monkeypatch.setattr(gateway_module,'_probe_process',lambda _:'absent')
    config = dict(gateway.config)
    config["execution_bundles"] = config.pop("bundles")
    product_root = tmp_path / "product"
    config_path = product_root / "config.json"
    put(config_path, config)
    service = DashboardService(product_root, config_path=config_path, execution_factory=lambda _: gateway)
    code,response=service.dispatch('GET','/api/product/setup')
    assert code==200
    setup={'config':response['data']['config'],'revision_sha256':response['data']['revision_sha256']}
    setup['config']['workspace_label']='Temporary isolated setup'
    code,response=service.dispatch('PUT','/api/product/setup',setup)
    assert code==409 and response['error']['code']=='execution_active'
    before=path.read_bytes()
    code,response=service.dispatch('POST',f'/api/product/tasks/{run_id}/retire',{'force':True})
    assert code==400 and path.read_bytes()==before
    code,response=service.dispatch('POST',f'/api/product/tasks/{run_id}/retire',{})
    assert code==200 and response['data']['run']['launcher_state']=='retired'
    code,response=service.dispatch('PUT','/api/product/setup',setup)
    assert code==200 and response['data']['config']['workspace_label']=='Temporary isolated setup'
    assert not(runtime/'calls.txt').exists()


def test_orphaned_absent_pid_explicit_resume_reuses_original_run_and_inspector(deployment, monkeypatch):
    config, runtime, bundle = deployment
    gateway, run_id, path = orphaned_pending_run(deployment)
    calls = []
    monkeypatch.setattr(gateway_module, '_probe_process', lambda pid: calls.append(pid) or 'absent')
    ledger = Path(json.loads(Path(bundle['admission_config']).read_text())['work_store'])
    before = ledger.read_bytes()
    row = gateway.tasks()['tasks'][0]
    assert row['process_state'] == 'needs_original_inspection' and 'resume' in row['allowed_actions']
    assert not (runtime / 'calls.txt').exists() and ledger.read_bytes() == before
    launched = gateway.control(run_id, 'resume')
    assert launched['run']['run_id'] == run_id and launched['run']['launch_attempt'] == 2
    assert launched['process_started'] is True and len(calls) == 2
    wait_done(gateway, run_id)
    assert (runtime / 'calls.txt').read_text().splitlines() == ['1']
    assert ledger.read_bytes() == before and len(list(gateway.state_root.glob('run-*.json'))) == 1


@pytest.mark.parametrize('probe', ['present', 'present_exited', 'unknown'])
def test_orphaned_nonabsent_pid_never_offers_or_starts_nonreadonly_resume(deployment, monkeypatch, probe):
    _, runtime, _ = deployment
    gateway, run_id, path = orphaned_pending_run(deployment)
    monkeypatch.setattr(gateway_module, '_probe_process', lambda pid: probe)
    before = path.read_bytes()
    assert 'resume' not in gateway.tasks()['tasks'][0]['allowed_actions']
    with pytest.raises(DashboardExecutionError) as raised:
        gateway.control(run_id, 'resume')
    assert raised.value.code == 'original_process_unknown'
    assert path.read_bytes() == before and not (runtime / 'calls.txt').exists()


def test_orphaned_resume_reprobes_pid_after_offering_recovery(deployment, monkeypatch):
    _, runtime, _ = deployment
    gateway, run_id, path = orphaned_pending_run(deployment)
    outcomes = iter(['absent', 'present'])
    monkeypatch.setattr(gateway_module, '_probe_process', lambda pid: next(outcomes))
    assert 'resume' in gateway.tasks()['tasks'][0]['allowed_actions']
    before = path.read_bytes()
    with pytest.raises(DashboardExecutionError) as raised:
        gateway.control(run_id, 'resume')
    assert raised.value.code == 'original_process_unknown'
    assert path.read_bytes() == before and not (runtime / 'calls.txt').exists()


def test_orphaned_missing_pid_stays_unknown_even_when_original_pending_work_is_ready(deployment):
    _, runtime, _ = deployment
    gateway, run_id, path = orphaned_pending_run(deployment, pid=None)
    before = path.read_bytes()
    assert 'resume' not in gateway.tasks()['tasks'][0]['allowed_actions']
    with pytest.raises(DashboardExecutionError) as raised:
        gateway.control(run_id, 'resume')
    assert raised.value.code == 'original_process_unknown'
    assert path.read_bytes() == before and not (runtime / 'calls.txt').exists()


@pytest.mark.parametrize('change', ['bundle', 'uncertain', 'leased', 'budget'])
def test_orphaned_absent_pid_does_not_override_changed_bundle_or_original_owner(deployment, monkeypatch, change):
    config, runtime, bundle = deployment
    gateway, run_id, path = orphaned_pending_run(deployment)
    monkeypatch.setattr(gateway_module, '_probe_process', lambda pid: 'absent')
    inspector = Path(config['stockqa_root']) / 'src/utils/quick_scan_refresh_inspect_cli.py'
    if change == 'bundle':
        Path(bundle['questions']).write_text('{"changed":true}')
        admission = Path(bundle['admission_config'])
        put(admission, {**json.loads(admission.read_text()),
                        'permission_error':'refresh_admission_execution_input_changed'})
    elif change == 'budget':
        inspector.write_text(inspector.read_text().replace('request.get("available", True)', 'False'))
    else:
        inspector.write_text(inspector.read_text().replace('"status":"pending"', f'"status":"{change}"'))
        work_rows(bundle, [{'question_id': 'Q1', 'status': change}])
    before = path.read_bytes()
    assert ('resume' in gateway.tasks()['tasks'][0]['allowed_actions']) is (change in {'bundle','budget'})
    with pytest.raises(DashboardExecutionError) as raised:
        gateway.control(run_id, 'resume')
    assert raised.value.code == 'resume_blocked'
    assert path.read_bytes() == before and not (runtime / 'calls.txt').exists()


def test_orphaned_readonly_recovery_remains_compatible_with_unknown_pid(deployment, monkeypatch):
    config, runtime, bundle = deployment
    gateway, run_id, _ = orphaned_pending_run(deployment, pid=None)
    monkeypatch.setattr(gateway_module, '_probe_process', lambda pid: 'unknown')
    inspector = Path(config['stockqa_root']) / 'src/utils/quick_scan_refresh_inspect_cli.py'
    inspector.write_text(inspector.read_text().replace('"status":"pending"', '"status":"result_ready"')
        .replace('request.get("available", True)', 'False'))
    work_rows(bundle, [{'question_id': 'Q1', 'status': 'result_ready'}])
    assert 'resume' in gateway.tasks()['tasks'][0]['allowed_actions']
    assert gateway.control(run_id, 'resume')['process_started'] is True
    wait_done(gateway, run_id)


@pytest.mark.parametrize('pid', [None, True, False, 0, -1, '1234', 2**32])
def test_process_probe_rejects_invalid_or_missing_pid_without_os_calls(pid):
    assert gateway_module._probe_process(pid) == 'unknown'


@pytest.mark.windows_only
def test_process_probe_current_pid_is_readonly_and_present(monkeypatch):
    import os
    if sys.platform != 'win32':
        pytest.skip('Win32 read-only process probe')
    monkeypatch.setattr(os, 'kill', lambda *args: (_ for _ in ()).throw(AssertionError('never signal a process')))
    assert gateway_module._probe_process(os.getpid()) == 'present'


@pytest.mark.windows_only
@pytest.mark.parametrize('error,expected', [(87, 'absent'), (5, 'unknown'), (0, 'unknown'), (6, 'unknown')])
def test_process_probe_only_explicit_win32_pid_absence_is_permission(error, expected, monkeypatch):
    import ctypes
    from unittest.mock import Mock
    if sys.platform != 'win32':
        pytest.skip('Win32 read-only process probe')
    kernel = Mock()
    kernel.OpenProcess.return_value = 0
    monkeypatch.setattr(ctypes, 'WinDLL', lambda *args, **kwargs: kernel)
    monkeypatch.setattr(ctypes, 'get_last_error', lambda: error)
    assert gateway_module._probe_process(1234) == expected
    kernel.OpenProcess.assert_called_once_with(0x1000, False, 1234)
    kernel.CloseHandle.assert_not_called()


@pytest.mark.windows_only
@pytest.mark.parametrize('exit_code,readable,close_ok,expected', [
    (259, True, True, 'present'),
    (0, True, True, 'present_exited'),
    (259, False, True, 'unknown'),
    (259, True, False, 'unknown'),
])
def test_process_probe_never_authorizes_an_existing_or_unreadable_handle(exit_code, readable, close_ok, expected, monkeypatch):
    import ctypes
    from ctypes import wintypes
    from unittest.mock import Mock
    if sys.platform != 'win32':
        pytest.skip('Win32 read-only process probe')
    kernel = Mock()
    kernel.OpenProcess.return_value = 123
    kernel.CloseHandle.return_value = close_ok
    def exit_status(handle, pointer):
        assert handle == 123
        ctypes.cast(pointer, ctypes.POINTER(wintypes.DWORD)).contents.value = exit_code
        return readable
    kernel.GetExitCodeProcess.side_effect = exit_status
    monkeypatch.setattr(ctypes, 'WinDLL', lambda *args, **kwargs: kernel)
    assert gateway_module._probe_process(1234) == expected
    kernel.OpenProcess.assert_called_once_with(0x1000, False, 1234)
    kernel.CloseHandle.assert_called_once_with(123)


def test_preview_calls_only_original_inspector_and_keeps_ledger_bytes(deployment, monkeypatch):
    config, runtime, bundle = deployment
    monkeypatch.setenv("MODEL_API_KEY", "a-secret-key-value")
    ledger = Path(json.loads(Path(bundle["admission_config"]).read_text())["work_store"])
    before = ledger.read_bytes()
    result = ExecutionGateway(config).preview({"bundle_id": "test"})
    assert result["can_start"] and result["API_requests"] == 0
    assert ledger.read_bytes() == before
    assert not (runtime / "calls.txt").exists()
    assert not Path(config["state_root"]).exists()


@pytest.mark.parametrize('reason,action', [
    ('delegation_expired_or_future','fresh_same_scope_owner_preparation'),
    ('delegation_revoked','fresh_same_scope_owner_preparation'),
    ('refresh_consent_native_rejected','inspect_original_owner_permissions'),
    ('refresh_execution_registered_action_required','inspect_original_owner_permissions'),
    ('refresh_admission_ledger_busy','inspect_original_owner_permissions'),
    ('refresh_admission_idempotency_conflict','inspect_original_owner_permissions'),
    ('refresh_admission_explicit_setup_required','inspect_original_owner_permissions'),
    ('refresh_admission_ledger_invalid','inspect_original_owner_permissions')])
def test_original_permissions_refusal_blocks_budget_ready_preview_without_dispatch(deployment, reason, action):
    config, runtime, bundle = deployment
    admission = Path(bundle['admission_config'])
    data = json.loads(admission.read_text())
    data['permission_error'] = reason
    put(admission, data)
    ledger = Path(data['work_store'])
    before = ledger.read_bytes()
    gateway = ExecutionGateway(config)
    preview = gateway.preview({'bundle_id':'test'})
    assert preview['can_start'] is False and preview['status'] == 'blocked'
    assert reason in preview['blocked_reasons']
    assert preview['permissions_check']['status'] == 'blocked'
    assert preview['required_action'] == action
    assert preview['API_requests'] == 0 and preview['database_writes'] == 0
    assert ledger.read_bytes() == before and not (runtime/'calls.txt').exists()
    with pytest.raises(DashboardExecutionError):
        gateway.start({'bundle_id':'test','preview_id':preview['preview_id']})
    assert not (runtime/'calls.txt').exists()


def test_permissions_are_rechecked_after_valid_preview_before_original_start(deployment):
    config, runtime, bundle = deployment
    gateway = ExecutionGateway(config)
    preview = gateway.preview({'bundle_id':'test'})
    assert preview['permissions_check']['status'] == 'passed'
    native = Path(config['stockqa_root'])/'src/utils/quick_scan_refresh_admission.py'
    original = native.read_text(encoding='utf-8')
    native.write_text(original.replace('if data.get("permission_error"):', 'if True:')
        .replace('error.reason=data["permission_error"]', 'error.reason="delegation_expired_or_future"'), encoding='utf-8')
    with pytest.raises(DashboardExecutionError) as raised:
        gateway.start({'bundle_id':'test','preview_id':preview['preview_id']})
    assert raised.value.code == 'execution_not_ready'
    assert not (runtime/'calls.txt').exists()


def test_permissions_are_rechecked_on_same_run_resume_without_relaunch(deployment):
    config, runtime, bundle = deployment
    gateway = ExecutionGateway(config)
    run_id = start(gateway)['run']['run_id']
    wait_done(gateway,run_id)
    gateway.control(run_id,'pause')
    native = Path(config['stockqa_root'])/'src/utils/quick_scan_refresh_admission.py'
    original = native.read_text(encoding='utf-8')
    native.write_text(original.replace('if data.get("permission_error"):', 'if True:')
        .replace('error.reason=data["permission_error"]', 'error.reason="delegation_expired_or_future"'), encoding='utf-8')
    before = (runtime/'calls.txt').read_bytes()
    with pytest.raises(DashboardExecutionError):
        gateway.control(run_id,'resume')
    assert (runtime/'calls.txt').read_bytes() == before


@pytest.mark.parametrize('shape', ['wrong_id', 'not_authenticated', 'missing', 'true_counter'])
def test_permissions_helper_contract_is_fail_closed(deployment,monkeypatch,shape):
    config, runtime, bundle = deployment
    gateway = ExecutionGateway(config)
    actual = gateway._call
    def response(command,*args,**kwargs):
        if 'src.utils.quick_scan_registered_permissions_cli' not in command:
            return actual(command,*args,**kwargs)
        value={'protocol':'stockqa.registered_permissions_response/1.0.0', 'status':'passed',
            'confirmation_id':bundle['confirmation_id'],'API_requests':0,
            'network_calls':0,'mode':'current_permissions','received_response_scope_verified':False,
            'permission_authenticated':True}
        if shape=='wrong_id': value['confirmation_id']='rc2_'+'b'*64
        elif shape=='not_authenticated': value['permission_authenticated']=False
        elif shape=='true_counter': value['API_requests']=False
        else: value.pop('permission_authenticated')
        return value
    monkeypatch.setattr(gateway,'_call',response)
    preview=gateway.preview({'bundle_id':'test'})
    assert preview['can_start'] is False
    assert 'owner_permissions_contract_invalid' in preview['blocked_reasons']
    assert not (runtime/'calls.txt').exists()


def test_permissions_helper_unavailable_blocks_without_inventing_authority(deployment):
    config, runtime, _ = deployment
    (Path(config['stockqa_root'])/'src/utils/quick_scan_refresh_admission.py').unlink()
    preview = ExecutionGateway(config).preview({'bundle_id':'test'})
    assert preview['can_start'] is False
    assert 'owner_confirmation_permissions_rejected' in preview['blocked_reasons']
    assert preview['required_action'] == 'inspect_original_owner_permissions'
    assert not (runtime/'calls.txt').exists()


def test_permissions_transport_timeout_is_not_a_model_retry_or_new_preparation(deployment,monkeypatch):
    config, runtime, _ = deployment
    actual = gateway_module.subprocess.run
    def timeout(command,*args,**kwargs):
        if 'src.utils.quick_scan_registered_permissions_cli' in command:
            raise gateway_module.subprocess.TimeoutExpired(command,130)
        return actual(command,*args,**kwargs)
    monkeypatch.setattr(gateway_module.subprocess,'run',timeout)
    preview = ExecutionGateway(config).preview({'bundle_id':'test'})
    assert preview['can_start'] is False
    assert preview['blocked_reasons'] == ['owner_transport_unavailable']
    assert preview['required_action'] == 'inspect_original_owner_permissions'
    assert not (runtime/'calls.txt').exists()


@pytest.mark.parametrize('work_status',['result_ready','delivered'])
@pytest.mark.parametrize('refusal', ['current_permission_error', 'permission_error'])
def test_readonly_recovery_preserves_original_binding_without_new_send_permission(
    deployment, work_status, refusal
):
    config, runtime, bundle = deployment
    put(Path(bundle['inspection_request']), {'entity_id':'ENT_TEST','available':False,'question_ids':['IQS_05'],
        'work_items':[{'question_id':'IQS_05','status':work_status}]})
    data=json.loads(Path(bundle['admission_config']).read_text())
    reason = ('delegation_expired_or_future' if refusal == 'current_permission_error'
              else 'refresh_admission_execution_input_changed')
    data[refusal] = reason
    put(Path(bundle['admission_config']),data)
    gateway = ExecutionGateway(config)
    preview=gateway.preview({'bundle_id':'test'})
    assert preview['readonly_recovery'] is True
    assert preview['can_start'] is (refusal == 'current_permission_error')
    assert preview['blocked_reasons'] == ([] if refusal == 'current_permission_error' else [reason])
    if refusal == 'current_permission_error':
        assert preview['permissions_check']['inspection_mode'] == 'paid_response_recovery'
    else:
        with pytest.raises(DashboardExecutionError):
            gateway.start({'bundle_id':'test'})
    assert not (runtime/'calls.txt').exists()


@pytest.mark.parametrize("payload", [{"bundle_id": "test", "command": "anything"}, {"bundle_id": "../test"}, {"bundle_id": "test", "entity_id": "ENT_OTHER"}])
def test_browser_cannot_supply_commands_paths_or_other_entity(deployment, payload):
    config, runtime, _ = deployment
    with pytest.raises(DashboardExecutionError):
        ExecutionGateway(config).start(payload)
    assert not (runtime / "calls.txt").exists()


def test_missing_or_wrong_identity_and_config_block_before_launch(deployment):
    config, runtime, bundle = deployment
    put(Path(bundle["identity_snapshot"]), {"entity_id": "ENT_OTHER"})
    gateway = ExecutionGateway(config)
    assert "identity_entity_mismatch" in gateway.preview({"bundle_id": "test"})["missing"]
    with pytest.raises(DashboardExecutionError) as raised:
        start(gateway)
    assert raised.value.code == "execution_not_ready"
    assert not (runtime / "calls.txt").exists()


def test_budget_block_is_not_zero_success(deployment):
    config, runtime, bundle = deployment
    put(Path(bundle["inspection_request"]), {"entity_id": "ENT_TEST", "available": False, 'question_ids':['Q1']})
    result = ExecutionGateway(config).preview({"bundle_id": "test"})
    assert result["status"] == "blocked" and result["can_start"] is False
    assert not (runtime / "calls.txt").exists()


def test_start_is_fixed_argv_idempotent_and_logs_redact_secrets(deployment, monkeypatch):
    config, runtime, _ = deployment
    monkeypatch.setenv("MODEL_API_KEY", "a-secret-key-value")
    gateway = ExecutionGateway(config)
    preview = gateway.preview({"bundle_id": "test"})
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: gateway.start({"bundle_id": "test", "preview_id": preview["preview_id"]}), range(2)))
    assert sorted(result["status"] for result in results) == ["attached", "started"]
    run_id = results[0]["run"]["run_id"]
    wait_done(gateway, run_id)
    assert (runtime / "calls.txt").read_text().splitlines() == ["1"]
    row = gateway.tasks()["tasks"][0]
    assert row["process_state"] == "process_exited"
    assert row["work_completion_authoritative"] is False
    log = Path(row["log_path"]).read_text()
    assert "a-secret-key-value" not in log and "abcdefghijklmnopqrstuvwxyz" not in log
    argv = json.loads(Path(row["result_path"]).read_text())["argv"]
    assert "--require-search" in argv and argv[argv.index("--thinking-enabled")+1] == "true"
    assert gateway.start({"bundle_id": "test"})["process_started"] is False


def test_restart_never_reposts_unknown_process_and_controls_do_not_kill(deployment):
    config, runtime, _ = deployment
    child = Path(config['stockqa_root'])/'main_with_llm.py'
    source = child.read_text(encoding='utf8')
    child.write_text(source.replace('time.sleep(0.08)',
        'deadline=time.monotonic()+10\nwhile not pathlib.Path("release-child").exists() and time.monotonic()<deadline: time.sleep(0.01)'), encoding='utf8')
    gateway = ExecutionGateway(config)
    result = start(gateway)
    run_id = result["run"]["run_id"]
    restarted = ExecutionGateway(config)
    assert restarted.tasks()["tasks"][0]["process_state"] == "needs_original_inspection"
    assert restarted.start({"bundle_id": "test"})["status"] == "attached"
    assert restarted.control(run_id, "pause")["state"] == "draining"
    with pytest.raises(DashboardExecutionError) as raised:
        restarted.control(run_id, "resume")
    assert raised.value.code == "original_process_unknown"
    assert restarted.control(run_id, "inspect")["preview"]["API_requests"] == 0
    (runtime/'release-child').write_text('release')
    wait_done(gateway, run_id)
    assert (runtime / "calls.txt").read_text().splitlines() == ["1"]


def test_pause_drains_company_then_resume_rechecks_original(deployment):
    config, runtime, bundle = deployment
    child = Path(config["stockqa_root"]) / "main_with_llm.py"
    original_child = child.read_text(encoding="utf-8")
    child.write_text(
        original_child.replace(
            "time.sleep(0.08)",
            "deadline = time.monotonic() + 30\n"
            "while not pathlib.Path('release-draining-child').exists():\n"
            "    if time.monotonic() >= deadline: raise TimeoutError('test release not sent')\n"
            "    time.sleep(0.01)",
        ),
        encoding="utf-8",
    )
    gateway = ExecutionGateway(config)
    result = start(gateway)
    run_id = result["run"]["run_id"]
    try:
        assert gateway.control(run_id, "pause")["state"] == "draining"
        with pytest.raises(DashboardExecutionError) as raised:
            gateway.control(run_id, "resume")
        assert raised.value.code == "company_still_draining"
    finally:
        (runtime / "release-draining-child").touch()
        wait_done(gateway, run_id)
    assert gateway.tasks()["tasks"][0]["launcher_state"] == "paused"
    # Real ledger state changes, not the immutable registered request file.
    source = Path(config["stockqa_root"]) / "src/utils/quick_scan_refresh_inspect_cli.py"
    original = source.read_text()
    source.write_text(original.replace('request.get("work_items", [])', '[{"status":"uncertain"}]'))
    work_rows(bundle, [{'question_id': 'Q1', 'status': 'uncertain'}])
    assert "resume" not in gateway.tasks()["tasks"][0]["allowed_actions"]
    with pytest.raises(DashboardExecutionError) as raised:
        gateway.control(run_id, "resume")
    assert raised.value.code == "resume_blocked"
    assert len((runtime / "calls.txt").read_text().splitlines()) == 1
    source.write_text(original.replace('request.get("available", True)', 'False').replace('request.get("work_items", [])', '[{"status":"result_ready"}]'))
    work_rows(bundle, [{'question_id': 'Q1', 'status': 'result_ready'}])
    assert "resume" in gateway.tasks()["tasks"][0]["allowed_actions"]
    assert gateway.control(run_id, "resume")["state"] == "running"
    wait_done(gateway, run_id)
    assert gateway.tasks()["tasks"][0]["launch_attempt"] == 2


def test_known_failed_process_pauses_without_resend_and_resume_requires_original_safety(deployment):
    config, runtime, bundle = deployment
    child = Path(config['stockqa_root']) / 'main_with_llm.py'
    child.write_text(child.read_text(encoding='utf8') + '\nsys.exit(1)\n', encoding='utf8')
    gateway = ExecutionGateway(config)
    run_id = start(gateway)['run']['run_id']
    wait_done(gateway, run_id)
    state_path = Path(config['state_root']) / (run_id + '.json')
    record = json.loads(state_path.read_text(encoding='utf8'))
    assert record['process_state'] == 'process_exited' and record['exit_code'] == 1
    assert record['launcher_state'] == 'paused'
    assert (runtime / 'calls.txt').read_text().splitlines() == ['1']
    assert 'resume' in gateway.tasks()['tasks'][0]['allowed_actions']
    assert (runtime / 'calls.txt').read_text().splitlines() == ['1'], 'Offering recovery must not dispatch'

    inspector = Path(config['stockqa_root']) / 'src/utils/quick_scan_refresh_inspect_cli.py'
    original = inspector.read_text(encoding='utf8')
    for blocked_source in (
        original.replace('request.get("available", True)', 'False'),
        original.replace('request.get("work_items", [])', '[{"status":"uncertain"}]'),
    ):
        inspector.write_text(blocked_source, encoding='utf8')
        status = 'uncertain' if '[{"status":"uncertain"}]' in blocked_source else 'pending'
        work_rows(bundle, [{'question_id': 'Q1', 'status': status}])
        before = state_path.read_bytes()
        # This read-only button offers a fresh check; it is not a spending permit.
        assert ('resume' in gateway.tasks()['tasks'][0]['allowed_actions']) is (status == 'pending')
        with pytest.raises(DashboardExecutionError) as raised:
            gateway.control(run_id, 'resume')
        assert raised.value.code == 'resume_blocked'
        assert state_path.read_bytes() == before
        assert (runtime / 'calls.txt').read_text().splitlines() == ['1']

    inspector.write_text(original, encoding='utf8')
    work_rows(bundle, [{'question_id': 'Q1', 'status': 'pending'}])
    assert gateway.control(run_id, 'resume')['process_started'] is True
    wait_done(gateway, run_id)
    assert (runtime / 'calls.txt').read_text().splitlines() == ['1', '1']
    assert gateway.tasks()['tasks'][0]['launch_attempt'] == 2


@pytest.mark.parametrize('exit_code,persisted_launcher,wait_unknown,expected_launcher', [
    (0, 'running', False, 'running'),
    (0, 'draining', False, 'paused'),
    (1, 'running', False, 'paused'),
    (1, 'draining', False, 'paused'),
    (2, 'paused', False, 'paused'),
    (None, 'running', False, 'running'),
    (1, 'running', True, 'running'),
    (1, 'draining', True, 'paused'),
])
def test_finish_merges_known_failure_with_original_drain_without_authorizing_unknown(
    tmp_path, exit_code, persisted_launcher, wait_unknown, expected_launcher
):
    gateway = ExecutionGateway({'state_root': str(tmp_path / 'state')})
    run_id = 'run-' + 'c' * 32
    path = gateway.state_root / (run_id + '.json')
    record = {'run_id': run_id, 'process_state': 'running', 'launcher_state': 'running',
              'exit_code': 17, 'log_path': str(tmp_path / 'child.log')}
    put(path, {**record, 'launcher_state': persisted_launcher})

    class ExitedChild:
        stdout = []

        def wait(self):
            if wait_unknown:
                raise OSError('isolated_unknown_wait')
            return exit_code

    child = ExitedChild()
    gateway._processes[run_id] = child
    gateway._finish(child, path, record)
    result = json.loads(path.read_text(encoding='utf8'))
    assert result['process_state'] == ('needs_original_inspection' if wait_unknown else 'process_exited')
    assert result['launcher_state'] == expected_launcher
    assert run_id not in gateway._processes
    assert not (tmp_path / 'calls.txt').exists()


def test_start_refuses_input_change_during_current_owner_read_without_requiring_old_preview(deployment,monkeypatch):
    config, runtime, bundle = deployment
    gateway = ExecutionGateway(config)
    original = gateway._registered_permissions
    def changed_inputs(*args, **kwargs):
        result = original(*args, **kwargs)
        Path(bundle['questions']).write_text('changed during this current native check')
        return result
    monkeypatch.setattr(gateway,'_registered_permissions',changed_inputs)
    forbid_model_launch(monkeypatch)
    with pytest.raises(DashboardExecutionError) as raised:
        gateway.start({"bundle_id": "test"})
    assert raised.value.code == "bundle_changed"
    assert raised.value.prelaunch_not_started is True
    assert not list(gateway.state_root.glob('run-*')) and not (runtime / "calls.txt").exists()


def test_owner_policy_read_write_preserves_provider_secret_and_uses_revision(deployment):
    config, runtime, _ = deployment
    gateway = ExecutionGateway(config)
    settings = gateway.settings()
    assert settings["policy"] == {"models": ["first", "second"]}
    assert "never-return-this" not in json.dumps(settings)
    changed = gateway.save_settings({"policy": {"models": ["second", "first"]}, "revision_sha256": settings["revision_sha256"]})
    assert changed["policy"]["models"] == ["second", "first"]
    assert json.loads((runtime / "llm_apis.json").read_text())["providers"]["test"]["api_key"] == "never-return-this"
    with pytest.raises(DashboardExecutionError) as raised:
        gateway.save_settings({"policy": {"models": ["first"]}, "revision_sha256": settings["revision_sha256"]})
    assert raised.value.code == "settings_changed"
    assert not (runtime / "calls.txt").exists()


def test_settings_rejects_secret_fields_before_child(deployment):
    config, runtime, _ = deployment
    gateway = ExecutionGateway(config)
    original = (runtime / "llm_apis.json").read_bytes()
    with pytest.raises(DashboardExecutionError) as raised:
        gateway.save_settings({"policy": {"api_key": "not-allowed"}, "revision_sha256": "a"*64})
    assert raised.value.code == "settings_secret_forbidden"
    assert original == (runtime / "llm_apis.json").read_bytes()


def test_bad_original_inspection_is_an_error_not_fabricated_empty_success(deployment):
    config, _, _ = deployment
    source = Path(config["stockqa_root"])
    (source / "src/utils/quick_scan_refresh_inspect_cli.py").write_text('print("not-json")')
    with pytest.raises(DashboardExecutionError) as raised:
        ExecutionGateway(config).preview({"bundle_id": "test"})
    assert raised.value.code == "owner_transport_unavailable"


def test_native_keyed_work_items_and_g2b_envelope_do_not_require_fixture_flat_shape(deployment,monkeypatch,tmp_path):
    config,_,bundle=deployment
    identity=Path(bundle['identity_snapshot'])
    assert identity.is_relative_to(tmp_path)
    put(identity,{'schema_version':'2.0.0','payload':{'entity_id':'ENT_TEST'}})
    put(Path(bundle['inspection_request']), {'entity_id':'ENT_TEST', 'question_ids':['IQS_05'],
        'work_items':[{'question_id':'IQS_05', 'work_item_id':'WORK_original', 'status':'pending'}]})
    gateway=ExecutionGateway(config)
    native={'protocol':'stockqa.refresh_inspection/1.0.0','reservation_created':False,'API_requests':0,
        'quote':{'budget_available':False},'work_items':{'IQS_05':{'work_item_id':'WORK_original','status':'result_ready'}}}
    actual = gateway._call
    monkeypatch.setattr(gateway,'_call',lambda command,*args,**kwargs:
        native if 'src.utils.quick_scan_refresh_inspect_cli' in command else actual(command,*args,**kwargs))
    preview=gateway.preview({'bundle_id':'test'})
    assert preview['readonly_recovery'] is True and preview['inspection'] is native
    assert preview['inspection']['work_items']=={'IQS_05':{'work_item_id':'WORK_original','status':'result_ready'}}
    put(identity,{'entity_id':'ENT_FOREIGN','payload':{'entity_id':'ENT_TEST'}})
    assert 'identity_entity_mismatch' in gateway.preview({'bundle_id':'test'})['missing']
    with pytest.raises(DashboardExecutionError):
        ExecutionGateway.inspection_work_items({'work_items':{'IQS_05':{'question_id':'IQS_foreign'}}})


def test_corrupt_launch_reference_cannot_turn_into_new_start(deployment):
    config, runtime, _ = deployment
    state = Path(config["state_root"])
    state.mkdir()
    (state / ("run-" + "a"*32 + ".json")).write_text(json.dumps({'bundle_id': 'test', 'broken': True}))
    gateway = ExecutionGateway(config)
    with pytest.raises(DashboardExecutionError) as raised:
        start(gateway)
    assert raised.value.code == "process_reference_corrupt"
    assert not (runtime / "calls.txt").exists()


def test_unrelated_unreadable_reference_is_local_warning_not_global_outage(deployment):
    config, runtime, _ = deployment
    state = Path(config['state_root'])
    state.mkdir()
    corrupt = state / ('run-' + 'a'*32 + '.json')
    corrupt.write_text('{broken', encoding='utf8')
    gateway = ExecutionGateway(config)
    before = corrupt.read_bytes()
    view = gateway.tasks(inspect_owner=False)
    assert view['tasks'][0]['reference_error'] == 'process_reference_corrupt'
    assert view['tasks'][0]['work_completion_authoritative'] is False
    with pytest.raises(DashboardExecutionError) as caught:
        gateway.control(corrupt.stem, 'resume')
    assert caught.value.code == 'process_reference_corrupt'
    # This is a fresh original owner preview/claim, not permission from skipping
    # the damaged local reference. The native ledger still owns send fencing.
    result = gateway.start({'bundle_id': 'test'})
    wait_done(gateway, result['run']['run_id'])
    assert corrupt.read_bytes() == before
    assert len(gateway.tasks(inspect_owner=False)['tasks']) == 2


def test_paid_seal_uses_original_locator_after_switching_future_config(deployment):
    config, runtime, bundle = deployment
    original = put(runtime/'original-shared.json', {'original_state': 'only locator'})
    bundle['shared_company_config'] = original
    gateway = ExecutionGateway(config)
    started = gateway.start({'bundle_id': 'test'})
    run_id = started['run']['run_id']
    wait_done(gateway, run_id)
    bundle.update(shared_company_config=str(runtime/'different-future-shared.json'),
                  pack_size=-1, max_output_tokens=-1, thinking='invalid-new-setting')
    bundle['admission_config'] = str(runtime/'different-future-admission.json')
    bundle['inspection_request'] = str(runtime/'different-future-request.json')
    result = gateway.control(run_id, 'seal')
    assert result['paid_dispatch_started'] is False
    wait_done(gateway, run_id)
    record = json.loads((gateway.state_root/(run_id+'.json')).read_text(encoding='utf8'))
    command = json.loads(Path(record['result_path']).read_text(encoding='utf8'))['argv']
    assert command[command.index('--shared-company-config')+1] == original
    assert command[command.index('--refresh-admission-config')+1] == started['run']['recovery_inputs']['admission_config']
    assert '--question-pack-size' not in command and '--max-output-tokens' not in command
    assert '--thinking-enabled' not in command


@pytest.mark.parametrize('legacy_entry', [False, True])
def test_pending_native_delivery_ignores_future_scan_controls_but_keeps_original_scope(deployment, legacy_entry):
    from iqs_scan.workbench.dashboard_delivery_jobs import DeliveryJobs, STABLE_DEPLOYMENT_PROFILE
    config, runtime, bundle = deployment
    gateway = ExecutionGateway(config)
    original_full = gateway.bundle_registration('test')
    calls = []
    jobs = DeliveryJobs(gateway, runtime/'deliveries', 'a'*64,
        lambda selected: calls.append(selected) or {'status': 'partial'}, lambda _: None,
        fingerprint_profile=STABLE_DEPLOYMENT_PROFILE)
    job_id = jobs.submit({'bundle_id': 'test'})['job']['job_id']
    deadline = time.monotonic() + 5
    while jobs._threads and time.monotonic() < deadline: time.sleep(.01)
    assert jobs.get(job_id)['state'] == 'partial'
    if legacy_entry:
        value = json.loads(jobs._path(job_id).read_text(encoding='utf8'))
        value['entries'][0].pop('delivery_scope', None)
        value['entries'][0]['bundle_fingerprint'] = original_full['bundle_fingerprint']
        jobs._write(jobs._path(job_id), value)
    bundle.update(work_lease_seconds=-1, pack_size=-1, shared_company_config='future-shared.json')
    admission = json.loads(Path(bundle['admission_config']).read_text())
    Path(admission['budget_policy_file']).unlink()
    jobs.control(job_id, 'resume')
    deadline = time.monotonic() + 5
    while jobs._threads and time.monotonic() < deadline: time.sleep(.01)
    assert jobs.get(job_id)['state'] == 'partial' and calls == ['test', 'test']
    if not legacy_entry:
        changed = runtime/'different-ledger.sqlite'
        changed.write_bytes(b'different temporary source')
        put(Path(bundle['admission_config']), {**admission, 'work_store': str(changed)})
        jobs.control(job_id, 'resume')
        deadline = time.monotonic() + 5
        while jobs._threads and time.monotonic() < deadline: time.sleep(.01)
        blocked = jobs.get(job_id)
        assert blocked['state'] == 'partial'
        assert blocked['entries'][0]['error_code'] == 'delivery_bundle_changed'
        assert calls == ['test', 'test']


def test_process_log_is_redacted_and_visible_while_child_is_still_running(tmp_path, monkeypatch):
    """Short lines must be visible before EOF; long output must retain the original tail."""
    import threading

    secret = 'midstream-secret-material'
    monkeypatch.setenv('MIDSTREAM_API_KEY', secret)
    gateway = ExecutionGateway({'state_root': str(tmp_path / 'state')})
    run_id = 'run-' + 'd' * 32
    log_path = tmp_path / 'child.log'
    path = gateway.state_root / (run_id + '.json')
    record = {'run_id': run_id, 'process_state': 'running', 'launcher_state': 'running',
              'log_path': str(log_path)}
    put(path, record)
    line_processed = threading.Event()
    allow_finish = threading.Event()
    wait_entered = threading.Event()

    class MidstreamChild:
        def __init__(self):
            self.stdout = self.lines()

        def lines(self):
            yield 'phase=owner_checked key=' + secret + ' Bearer abcdefghijklmnopqrstuvwxyz\n'
            line_processed.set()
            if not allow_finish.wait(10):
                raise RuntimeError('isolated_test_release_timeout')
            yield 'x' * (2 * 1024 * 1024) + '\n'
            yield 'last-owner-failure-context\n'

        def wait(self):
            wait_entered.set()
            return 0

    child = MidstreamChild()
    gateway._processes[run_id] = child
    worker = threading.Thread(target=gateway._finish, args=(child, path, record), daemon=True)
    worker.start()
    try:
        assert line_processed.wait(5), 'The logger did not consume the first child line'
        assert worker.is_alive() and not wait_entered.is_set()
        assert run_id in gateway._processes
        assert json.loads(path.read_text(encoding='utf8'))['process_state'] == 'running'
        visible = log_path.read_text(encoding='utf8')
        assert 'phase=owner_checked' in visible, 'Progress remained buffered until process exit'
        assert secret not in visible and 'abcdefghijklmnopqrstuvwxyz' not in visible
        assert '[REDACTED]' in visible
    finally:
        allow_finish.set()
        worker.join(10)
    assert not worker.is_alive()
    final = log_path.read_text(encoding='utf8')
    assert len(final) > 2 * 1024 * 1024
    assert secret not in final and final.endswith('last-owner-failure-context\n')
    assert run_id not in gateway._processes
    assert json.loads(path.read_text(encoding='utf8'))['process_state'] == 'process_exited'


@pytest.mark.parametrize('created_after,expected', [(True, 'original_pid_reused'), (False, 'present'), (None, 'present')])
def test_pid_reuse_requires_creation_strictly_after_same_launch_observation(monkeypatch, created_after, expected):
    from iqs_scan.workbench import dashboard_execution as mod
    monkeypatch.setattr(mod, '_probe_process', lambda pid: 'present')
    monkeypatch.setattr(mod, '_process_created_after', lambda pid, cutoff: created_after)
    value = {'pid': 25008, 'process_state': 'needs_original_inspection', 'started_at': '2026-10-25T22:06:09Z', 'pause_requested_at': '2026-10-25T22:16:09Z'}
    assert mod._process_recovery_evidence(value, False) == expected
    assert mod._process_recovery_evidence({**value, 'resumed_at': '2026-10-26T08:05:00Z'}, False) == 'present'
    for bad in [None, '', '2026-10-25', 'not-a-timeZ']:
        assert mod._process_recovery_evidence({**value, 'pause_requested_at': bad}, False) == 'present'


@pytest.mark.windows_only
@pytest.mark.skipif(__import__('sys').platform != 'win32', reason='actual Windows readonly API')
def test_actual_windows_process_time_probe_does_not_signal_current_process():
    import os
    from iqs_scan.workbench import dashboard_execution as mod
    assert mod._process_created_after(os.getpid(), '2000-01-01T00:00:00Z') is True
    assert mod._process_created_after(os.getpid(), '2100-01-01T00:00:00Z') is False
    assert mod._process_created_after(os.getpid(), 'invalidZ') is None
    assert mod._process_created_after(True, '2000-01-01T00:00:00Z') is None

def sealable_reference(deployment, *, statuses=('failed', 'result_ready')):
    config, runtime, bundle = deployment
    rows={f'Q{i}':{'status':status} for i,status in enumerate(statuses,1)}
    gateway,run_id,path=native_progress_run(deployment,rows)
    request=json.loads(Path(bundle['inspection_request']).read_text())
    request.update(available=False,question_ids=list(rows))
    put(Path(bundle['inspection_request']),request)
    # These settings are irrelevant to already-paid response recovery.
    bundle.update(pack_size='not-an-integer',max_output_tokens=-1,thinking='not-a-bool',work_lease_seconds=-1)
    bundle['spend_authorization']=str(runtime/'no-new-spend.json')
    (runtime/'llm_apis.json').unlink()
    record=json.loads(path.read_text())
    record.update(process_state='process_exited',launcher_state='paused',exit_code=2,
        bundle_fingerprint=gateway._fingerprint(bundle))
    put(path,record)
    return gateway,run_id,path


def test_seal_uses_background_original_cli_without_credentials_new_spend_or_budget(deployment,monkeypatch):
    gateway,run_id,path=sealable_reference(deployment)
    _,runtime,bundle=deployment
    monkeypatch.setenv('MODEL_API_KEY','synthetic-secret-never-propagated')
    original=gateway_module.subprocess.Popen
    launches=[]
    def capture(command,*args,**kwargs):
        if str(Path(deployment[0]['stockqa_root'])/'main_with_llm.py') in command:
            launches.append((command,kwargs['env']))
        return original(command,*args,**kwargs)
    monkeypatch.setattr(gateway_module.subprocess,'Popen',capture)
    projected=gateway.tasks(run_ids=[run_id])['tasks'][0]
    assert projected.get('owner_preview',{}).get('can_start') is not True
    assert 'seal' in projected['allowed_actions']
    prior=json.loads(path.read_text())['result_path']
    first=gateway.control(run_id,'seal')
    repeated=gateway.control(run_id,'seal')
    assert first['process_started'] is True and first['paid_dispatch_started'] is False
    assert repeated['status']=='attached' and repeated['process_started'] is False
    wait_done(gateway,run_id)
    assert len(launches)==1
    command,env=launches[0]
    assert '--seal-deliveries' in command and '--recover-checkpoints' in command
    assert '--spend-authorization' not in command and '--question-pack-size' not in command
    assert '--max-output-tokens' not in command and '--work-lease-seconds' not in command
    assert '--thinking-enabled' not in command and '--search-policy' not in command
    assert not any('KEY' in key or 'TOKEN' in key or 'SECRET' in key for key in env)
    final=json.loads(path.read_text(encoding='utf-8'))
    assert final['result_path']!=prior and final['original_result_path']==prior
    assert final['process_state']=='process_exited'
    child_result = json.loads(Path(final['result_path']).read_text(encoding='utf-8'))
    assert child_result['argv'].count('--seal-deliveries') == 1
    assert child_result['model_api_key_present'] is False
    assert 'key=[REDACTED]' in Path(final['log_path']).read_text(encoding='utf-8')
    assert not Path(bundle['spend_authorization']).exists()


def test_shared_seal_keeps_original_scope_and_passes_frozen_replay_inputs(deployment):
    gateway, run_id, path = sealable_reference(deployment, statuses=('leased',))
    config, runtime, bundle = deployment
    bundle.update(shared_company_config=put(runtime/'shared.json', {'synthetic': True}),
                  pack_size=1, max_output_tokens=16384, thinking=True)
    value = json.loads(path.read_text())
    value['bundle_fingerprint'] = gateway._fingerprint(bundle)
    put(path, value)
    gateway._seal_preflight(value, bundle)
    command = gateway._command(bundle, Path(config['stockqa_root']), runtime/'out.json', recovery=True)
    assert command[command.index('--shared-company-config')+1] == bundle['shared_company_config']
    assert '--seal-deliveries' in command and '--recover-checkpoints' in command
    assert '--spend-authorization' not in command
    assert '--max-output-tokens' not in command and '--thinking-enabled' not in command


def test_paid_seal_ignores_later_new_send_settings_and_missing_budget(deployment):
    gateway, run_id, path = sealable_reference(deployment)
    _, runtime, bundle = deployment
    # The original run/fingerprint stays unchanged; only future-send settings change.
    original_record = json.loads(path.read_text())
    bundle.update(pack_size=19, max_output_tokens=32000, thinking=True,
                  work_lease_seconds=7200, shared_company_config=str(runtime/'future-shared.json'),
                  search_policy=str(runtime/'future-search.json'))
    put(Path(bundle['spend_authorization']), {'future_grant': True})
    admission = json.loads(Path(bundle['admission_config']).read_text())
    Path(admission['budget_policy_file']).unlink()
    result = gateway.control(run_id, 'seal')
    assert result['paid_dispatch_started'] is False
    wait_done(gateway, run_id)
    command = json.loads(Path(json.loads(path.read_text(encoding='utf-8'))['result_path']).read_text(encoding='utf-8'))['argv']
    assert '--seal-deliveries' in command and '--spend-authorization' not in command
    assert json.loads(path.read_text(encoding='utf-8'))['bundle_fingerprint'] == original_record['bundle_fingerprint']


def test_successful_partial_paid_recovery_keeps_original_scan_resumable(deployment):
    gateway, run_id, path = sealable_reference(deployment, statuses=('result_ready', 'pending'))
    record = json.loads(path.read_text())
    record.update(operation='seal', process_state='running', launcher_state='running')
    put(path, record)
    result = Path(record['result_path'])
    put(result.with_suffix(result.suffix+'.scope.json'), {
        'recovery_mode': 'received_original_response', 'status': 'partial',
        'saved_question_ids': ['Q1'], 'remaining_question_ids': ['Q2'],
        'original_question_count': 2, 'restored_question_count': 1, 'API_requests': 0,
        'dispatch_started': False})
    class Finished:
        stdout = []
        def wait(self): return 0
    gateway._finish(Finished(), path, record)
    stored = json.loads(path.read_text(encoding='utf8'))
    assert stored['process_state'] == 'process_exited' and stored['exit_code'] == 0
    assert stored['launcher_state'] == 'paused' and stored['work_completion_authoritative'] is False
    assert '恢复完成但扫描部分未完成' in stored['completion_notice']
    assert '1 / 2' in stored['completion_notice'] and '待问1' in stored['completion_notice']
    task = gateway.tasks(run_ids=[run_id])['tasks'][0]
    assert task['status_counts'] == {'result_ready': 1, 'pending': 1}
    assert 'resume' in task['allowed_actions'] and not (deployment[1]/'calls.txt').exists()


@pytest.mark.parametrize('status',['uncertain','inflight','pending','unknown'])
def test_seal_never_dispatches_for_active_or_unknown_original_work(deployment,monkeypatch,status):
    gateway,run_id,path=sealable_reference(deployment,statuses=(status,))
    admission = json.loads(Path(deployment[2]['admission_config']).read_text())
    admission['permission_error'] = 'paid_recovery_original_response_required'
    put(Path(deployment[2]['admission_config']), admission)
    monkeypatch.setattr(gateway_module.subprocess,'Popen',
        (lambda original:lambda command,*a,**kw:pytest.fail('recovery must not launch') if str(Path(deployment[0]['stockqa_root'])/'main_with_llm.py') in command else original(command,*a,**kw))(gateway_module.subprocess.Popen))
    before=path.read_bytes()
    assert 'seal' not in gateway.tasks(run_ids=[run_id])['tasks'][0]['allowed_actions']
    with pytest.raises(DashboardExecutionError) as caught:gateway.control(run_id,'seal')
    assert caught.value.code=='seal_permissions_blocked'
    assert path.read_bytes()==before


@pytest.mark.parametrize('fault',['unknown_process','active_process','changed_input','permission'])
def test_seal_rechecks_stopped_process_registered_permission_and_exact_input(deployment,monkeypatch,fault):
    gateway,run_id,path=sealable_reference(deployment)
    record=json.loads(path.read_text())
    if fault=='unknown_process':
        record['process_state']='needs_original_inspection'
        put(path,record)
        monkeypatch.setattr(gateway_module,'_probe_process',lambda pid:'unknown')
    elif fault=='active_process':gateway._processes[run_id]=object()
    elif fault=='changed_input':
        Path(deployment[2]['manifest']).write_text('{"changed":true}')
        # The native registered-input validator owns this refusal, not a hash
        # over unrelated future-send UI settings.
        native = Path(deployment[2]['admission_config'])
        put(native, {**json.loads(native.read_text()), 'permission_error': 'refresh_admission_execution_input_changed'})
    else:
        config=json.loads(Path(deployment[2]['admission_config']).read_text())
        config['permission_error']='delegation_revoked'
        put(Path(deployment[2]['admission_config']),config)
        record['bundle_fingerprint']=gateway._fingerprint(deployment[2])
        put(path,record)
    before=path.read_bytes()
    with pytest.raises(DashboardExecutionError) as caught:gateway.control(run_id,'seal')
    assert caught.value.code=={'unknown_process':'original_process_unknown','active_process':'company_still_draining',
        'changed_input':'seal_permissions_blocked','permission':'seal_permissions_blocked'}[fault]
    assert path.read_bytes()==before


def test_restarted_gateway_attaches_existing_seal_without_reusing_old_pause_as_stop_proof(deployment,monkeypatch):
    gateway,run_id,path=sealable_reference(deployment)
    record=json.loads(path.read_text())
    record.update(operation='seal',process_state='running',pid=67890,
        resumed_at='2026-11-01T02:00:00Z',pause_requested_at='2026-11-01T01:00:00Z')
    put(path,record)
    monkeypatch.setattr(gateway_module,'_probe_process',lambda pid:'present')
    monkeypatch.setattr(gateway_module,'_process_created_after',lambda *a:pytest.fail('old pause cannot prove new launch stopped'))
    monkeypatch.setattr(gateway_module.subprocess,'Popen',lambda *a,**kw:pytest.fail('restart attach cannot launch'))
    restarted=ExecutionGateway(deployment[0])
    before=path.read_bytes()
    result=restarted.control(run_id,'seal')
    assert result['status']=='attached' and result['process_started'] is False
    assert path.read_bytes()==before


def test_paid_response_permission_helper_uses_recovery_not_send_mode(deployment, monkeypatch):
    config, runtime, bundle = deployment
    gateway = ExecutionGateway(config)
    calls = []
    def original_owner(command, root, cwd, *, input_value):
        assert root == cwd == Path(config['stockqa_root'])
        calls.append((command, input_value))
        return {'protocol': 'stockqa.registered_permissions_response/1.0.0',
                'status': 'passed', 'confirmation_id': bundle['confirmation_id'],
                'permission_authenticated': True, 'API_requests': 0, 'network_calls': 0,
                'mode':'paid_response_recovery','received_response_scope_verified': True}
    monkeypatch.setattr(gateway, '_call', original_owner)
    result = gateway._registered_permissions(bundle, Path(config['stockqa_root']), runtime, recovery_only=True)
    assert result['status'] == 'passed'
    assert calls == [([sys.executable, '-B', '-X', 'utf8', '-m',
                       'src.utils.quick_scan_registered_permissions_cli', '--config', bundle['admission_config']],
                      {'protocol':'stockqa.registered_permissions_request/1.0.0',
                       'confirmation_id':bundle['confirmation_id'],'mode':'paid_response_recovery'})]
    assert not (runtime/'calls.txt').exists()


def test_normal_seal_accepts_only_native_verified_original_leased_response_scope(deployment):
    gateway, run_id, path = sealable_reference(deployment, statuses=('leased',))
    config, runtime, bundle = deployment
    gateway._seal_preflight(json.loads(path.read_text()), bundle)
    command = gateway._command(bundle, Path(config['stockqa_root']), runtime/'recovered.json', recovery=True)
    assert '--recover-checkpoints' in command and '--seal-deliveries' in command
    assert '--spend-authorization' not in command and '--shared-company-config' not in command


def test_unverified_leased_scope_cannot_enter_paid_capture_recovery(deployment, monkeypatch):
    gateway, _, path = sealable_reference(deployment, statuses=('leased',))
    bundle = deployment[2]
    monkeypatch.setattr(gateway, '_registered_permissions', lambda *a, **kw: {
        'status': 'passed', 'received_response_scope_verified': False})
    with pytest.raises(DashboardExecutionError, match='原登记范围'):
        gateway._seal_preflight(json.loads(path.read_text()), bundle)


@pytest.mark.parametrize("route", ["settings", "prepare", "prepare-stdout", "registered-launch"])
@pytest.mark.parametrize("scoped", [False, True])
def test_real_child_and_iqs_failure_share_scope_without_global_mutation(deployment, tmp_path, monkeypatch, route, scoped):
    import os

    from iqs_scan.workbench import dashboard_prepare
    from iqs_scan.workbench.dashboard_errors import DashboardExecutionError

    config, runtime, _ = deployment
    owner = Path(config["stockqa_root"])
    inbox = tmp_path / "observations"
    native = tmp_path / "actual-child.json"
    run_key = "RESEARCH_FEEDBACK_RUN_ID"
    attempt_key = "RESEARCH_FEEDBACK_ATTEMPT_ID"
    monkeypatch.setenv("RESEARCH_FEEDBACK_DIR", str(inbox))
    monkeypatch.delenv("RESEARCH_FEEDBACK_OUT", raising=False)
    for key, value in ((run_key, "outer-operation"), (attempt_key, "original-attempt")):
        if scoped:
            monkeypatch.setenv(key, value)
        else:
            monkeypatch.delenv(key, raising=False)
    child = (
        "import json,os,sys\nfrom pathlib import Path\n"
        f"Path({str(native)!r}).write_text(json.dumps([os.getenv({run_key!r}),os.getenv({attempt_key!r})]))\n"
        "print('{\"error_code\":\"provider_unavailable\"}',file=sys.stderr)\nraise SystemExit(43)\n"
    )
    gateway = ExecutionGateway(config)
    if route == "settings":
        (owner / "src/utils/quick_scan_model_policy_cli.py").write_text(child, encoding="utf8")
        with pytest.raises(DashboardExecutionError):
            gateway.settings()
    elif route.startswith("prepare"):
        if route == "prepare-stdout":
            child = child.replace(",file=sys.stderr", "")
        (owner / "src/utils/test_preparation_owner.py").write_text(child, encoding="utf8")
        with pytest.raises(dashboard_prepare.DashboardPrepareError):
            dashboard_prepare._native_cli(config, "qa", "src.utils.test_preparation_owner", [])
    else:
        (owner / "main_with_llm.py").write_text(child, encoding="utf8")
        response = gateway.start({"bundle_id": "test"})
        assert response["status"] == "started"

    import time
    deadline = time.monotonic() + 12
    while time.monotonic() < deadline and not list(inbox.glob("feedback-*.ready")):
        time.sleep(.04)
    marker, = inbox.glob("feedback-*.ready")
    receipt = json.loads(marker.with_suffix(".jsonl").read_bytes())
    assert native.is_file()
    child_ids = json.loads(native.read_bytes())
    assert all(child_ids)
    assert child_ids == [receipt["run_id"], receipt["attempt_id"]]
    if scoped:
        assert child_ids == ["outer-operation", "original-attempt"]
    else:
        assert run_key not in os.environ and attempt_key not in os.environ


@pytest.mark.parametrize('action', ['preview', 'start', 'resume', 'existing_start'])
def test_paid_only_normal_entry_uses_original_recovery_without_new_send_inputs(
    deployment, monkeypatch, action
):
    config, runtime, bundle = deployment
    put(Path(bundle['manifest']), {'profile': {'entity_id':'ENT_TEST', 'security_id':'SEC_A',
        'as_of':'2026-10-31', 'ticker':'TEST', 'exchange':'NASDAQ'}})
    put(Path(bundle['owner_config']), {'subject_key':'ASJ_A@3'})
    put(Path(bundle['identity_snapshot']), {'entity_id':'ENT_TEST', 'listings':[
        {'listing_id':'LST_A', 'security_id':'SEC_A', 'ticker':'TEST', 'exchange_raw':'NASDAQ'}]})
    rows = {'Q1': {'status': 'result_ready'}, 'Q2': {'status': 'delivered'}}
    gateway, run_id, record_path = native_progress_run(deployment, rows)
    original = {field: (str(runtime) if field == 'runtime_dir' else bundle.get(field))
                for field in gateway_module._RECOVERY_FIELDS}
    if action in {'resume', 'existing_start'}:
        record = json.loads(record_path.read_text(encoding='utf-8'))
        record.update(process_state='process_exited', launcher_state='paused', exit_code=1,
                      recovery_inputs=original)
        put(record_path, record)
    else:
        record_path.unlink()  # No previous launch is needed to restore native paid work.
    admission_path = Path(bundle['admission_config'])
    admission = json.loads(admission_path.read_text(encoding='utf-8'))
    admission['current_permission_error'] = 'delegation_revoked'
    put(admission_path, admission)
    ledger = Path(admission['work_store'])
    before = ledger.read_bytes()
    Path(admission['budget_policy_file']).unlink()
    Path(bundle['spend_authorization']).unlink()
    (runtime/'llm_apis.json').unlink()
    bundle.update(pack_size=-1, max_output_tokens=-1, thinking='invalid', work_lease_seconds=-1)
    if action in {'resume', 'existing_start'}:
        bundle.update(confirmation_id='rc2_'+'b'*64,
            admission_config=put(runtime/'future-admission.json', {'permission_error':'foreign_registration'}),
            questions=put(runtime/'future-questions.json', {'future':True}),
            manifest=put(runtime/'future-manifest.json', {'profile':{'entity_id':'ENT_OTHER'}}),
            owner_config=put(runtime/'future-owner.json', {'subject_key':'ASJ_OTHER@1'}),
            identity_snapshot=put(runtime/'future-identity.json', {'entity_id':'ENT_OTHER'}))
    monkeypatch.setenv('MODEL_API_KEY', 'synthetic-secret-never-used')
    monkeypatch.setattr(gateway, '_inspect_work', lambda *a, **kw: pytest.fail('paid work cannot request a new budget quote'))
    if action == 'preview':
        result = gateway.preview({'bundle_id':'test'})
        assert result['can_start'] is True and result['readonly_recovery'] is True
        assert result['permissions_check']['inspection_mode'] == 'paid_response_recovery'
        assert not (runtime/'calls.txt').exists()
    elif action == 'existing_start':
        from iqs_scan.workbench.dashboard_job_facade import OwnerJobFacade

        before_record = record_path.read_bytes()
        monkeypatch.setattr(gateway, 'preview', lambda *a, **kw: pytest.fail('pure attachment cannot inspect owner permissions'))
        registration = gateway.resolve_job_bundle(bundle_id='test', entity_id='ENT_TEST',
            listing_id='LST_A', analysis_subject_id='ASJ_A', as_of='2026-10-31')
        for changed in ({'listing_id':'LST_OTHER'}, {'analysis_subject_id':'ASJ_OTHER'}, {'as_of':'2026-11-01'}):
            request = dict(bundle_id='test', entity_id='ENT_TEST', listing_id='LST_A',
                           analysis_subject_id='ASJ_A', as_of='2026-10-31')
            with pytest.raises(DashboardExecutionError):
                gateway.resolve_job_bundle(**{**request, **changed})
        assert gateway.bundle_registration('test')['bundle_fingerprint'] == registration['bundle_fingerprint']
        result = gateway.start(registration)
        assert result['status'] == 'attached' and result['process_started'] is False
        assert result['run']['run_id'] == run_id
        assert OwnerJobFacade._matches_start_reference({'registration':registration}, result['run'])
        assert result['run']['recovery_inputs'] == original
        assert record_path.read_bytes() == before_record and not (runtime/'calls.txt').exists()
    else:
        result = gateway.start({'bundle_id':'test'}) if action == 'start' else gateway.control(run_id, 'resume')
        assert result['process_started'] is True and result['paid_dispatch_started'] is False
        launched_id = result['run']['run_id']
        wait_done(gateway, launched_id)
        record = json.loads((gateway.state_root/(launched_id+'.json')).read_text(encoding='utf-8'))
        child_result = json.loads(Path(record['result_path']).read_text(encoding='utf-8'))
        argv = child_result['argv']
        assert '--seal-deliveries' in argv and '--recover-checkpoints' in argv
        assert '--spend-authorization' not in argv and '--question-pack-size' not in argv
        assert argv[argv.index('--refresh-admission-config')+1] == original['admission_config']
        assert argv[argv.index('--refresh-confirmation-id')+1] == original['confirmation_id']
        assert argv[argv.index('--config')+1] == original['questions']
        assert child_result['model_api_key_present'] is False
        assert (runtime/'calls.txt').read_text(encoding='utf-8').splitlines() == ['1']
    assert ledger.read_bytes() == before


def test_mixed_pending_normal_resume_keeps_current_send_admission(deployment):
    config, runtime, bundle = deployment
    gateway, run_id, record_path = native_progress_run(deployment, {
        'Q1': {'status':'result_ready'}, 'Q2': {'status':'pending'}})
    record = json.loads(record_path.read_text())
    record.update(process_state='process_exited', launcher_state='paused')
    admission_path = Path(bundle['admission_config'])
    admission = json.loads(admission_path.read_text())
    admission['current_permission_error'] = 'delegation_revoked'
    put(admission_path, admission)
    record['bundle_fingerprint'] = gateway._fingerprint(bundle)
    put(record_path, record)
    before = record_path.read_bytes()
    with pytest.raises(DashboardExecutionError) as error:
        gateway.control(run_id, 'resume')
    assert error.value.code == 'resume_blocked'
    assert error.value.details['readonly_recovery'] is False
    assert 'delegation_revoked' in error.value.details['blocked_reasons']
    assert record_path.read_bytes() == before and not (runtime/'calls.txt').exists()


@pytest.mark.parametrize('fault', ['original_binding', 'entity', 'security_scope', 'original_pending'])
def test_existing_start_keeps_original_local_reference_without_owner_approval(deployment, monkeypatch, fault):
    config, runtime, bundle = deployment
    status = 'pending' if fault == 'original_pending' else 'result_ready'
    gateway, run_id, record_path = native_progress_run(deployment, {'Q1': {'status': status}})
    record = json.loads(record_path.read_text())
    record.update(process_state='process_exited', launcher_state='paused', recovery_inputs={
        field: (str(runtime) if field == 'runtime_dir' else bundle.get(field))
        for field in gateway_module._RECOVERY_FIELDS})
    put(record_path, record)
    if fault == 'original_binding':
        admission = Path(bundle['admission_config'])
        put(admission, {**json.loads(admission.read_text()),
                        'permission_error': 'refresh_admission_execution_input_changed'})
    elif fault == 'entity':
        bundle['entity_id'] = 'ENT_OTHER'
    elif fault == 'security_scope':
        bundle['security_scope_id'] = 'SEC_OTHER'
    else:
        original = json.loads(Path(bundle['admission_config']).read_text())
        future_ledger = put(runtime/'future-ledger.sqlite', {'work_items': [{'question_id':'Q1', 'status':'delivered'}]})
        bundle['admission_config'] = put(runtime/'future-admission.json', {**original, 'work_store':future_ledger})
    # Registry inputs are copied at admission; publish the changed fixture explicitly.
    gateway.replace_registered_bundles(config['bundles'])
    before = record_path.read_bytes()
    monkeypatch.setattr(gateway, '_call', lambda *a, **kw: pytest.fail('attachment cannot call an owner'))
    monkeypatch.setattr(gateway, 'preview', lambda *a, **kw: pytest.fail('attachment cannot preflight execution'))
    if fault in {'entity', 'security_scope'}:
        with pytest.raises(DashboardExecutionError):
            gateway.start({'bundle_id':'test'})
    else:
        result = gateway.start({'bundle_id':'test'})
        assert result['status'] == 'attached' and result['process_started'] is False
        assert result['run']['run_id'] == run_id
        assert result['run']['bundle_fingerprint'] == record['bundle_fingerprint']
    assert record_path.read_bytes() == before and not (runtime/'calls.txt').exists()


def test_normal_paid_preview_uses_existing_original_registration_context(deployment):
    _, runtime, bundle = deployment
    gateway, run_id, record_path = native_progress_run(deployment, {
        'Q1': {'status':'result_ready'}, 'Q2': {'status':'delivered'}})
    record = json.loads(record_path.read_text())
    record.update(process_state='process_exited', launcher_state='paused', recovery_inputs={
        field: (str(runtime) if field == 'runtime_dir' else bundle.get(field))
        for field in gateway_module._RECOVERY_FIELDS})
    put(record_path, record)
    original = json.loads(Path(bundle['admission_config']).read_text())
    original_ledger = Path(original['work_store'])
    future_ledger = original_ledger.with_name('future-ledger.sqlite')
    put(future_ledger, {'work_items': [
        {'question_id':'Q1', 'status':'pending'}, {'question_id':'Q2', 'status':'pending'}]})
    bundle['admission_config'] = put(Path(bundle['admission_config']).with_name('future-admission.json'),
                                   {**original, 'work_store':str(future_ledger),
                                    'current_permission_error':'delegation_revoked'})
    before = (record_path.read_bytes(), original_ledger.read_bytes(), future_ledger.read_bytes())
    explicit = gateway.preview({'bundle_id':'test'}, _record=record)
    preview = gateway.preview({'bundle_id':'test'})
    assert explicit['readonly_recovery'] is True
    assert preview['readonly_recovery'] is True and preview['can_start'] is True
    assert preview['bundle_fingerprint'] == record['bundle_fingerprint']
    assert preview['bundle_fingerprint'] == gateway.bundle_registration('test')['bundle_fingerprint']
    assert preview['permissions_check']['inspection_mode'] == 'paid_response_recovery'
    assert [row['status'] for row in preview['inspection']['work_items']] == ['result_ready','delivered']
    assert (record_path.read_bytes(), original_ledger.read_bytes(), future_ledger.read_bytes()) == before
    assert not (runtime/'calls.txt').exists()


@pytest.mark.parametrize('action', ['preview', 'start'])
@pytest.mark.parametrize('unused_control', [float('inf'), float('nan')])
def test_paid_operation_never_serializes_unrelated_send_controls(deployment, action, unused_control):
    config, runtime, bundle = deployment
    put(Path(bundle['inspection_request']), {'entity_id':'ENT_TEST', 'question_ids':['Q1'],
        'work_items':[{'question_id':'Q1', 'status':'result_ready'}]})
    bundle['work_lease_seconds'] = unused_control
    gateway = ExecutionGateway(config)
    registration = gateway.resolve_job_bundle(bundle_id='test', entity_id='ENT_TEST',
        listing_id=None, analysis_subject_id=None, as_of=None)
    assert registration['bundle_fingerprint'] == gateway.bundle_registration('test')['bundle_fingerprint']
    if action == 'preview':
        preview = gateway.preview({'bundle_id':'test'})
        assert preview['can_start'] is True and preview['readonly_recovery'] is True
        assert preview['bundle_fingerprint'] == registration['bundle_fingerprint']
        assert not (runtime/'calls.txt').exists()
    else:
        result = gateway.start(registration)
        wait_done(gateway, result['run']['run_id'])
        assert result['paid_dispatch_started'] is False
        assert result['run']['bundle_fingerprint'] == registration['bundle_fingerprint']
        argv = json.loads(Path(result['run']['result_path']).read_text())['argv']
        assert '--seal-deliveries' in argv and '--work-lease-seconds' not in argv

def test_frozen_registry_views_keep_the_original_live_process_and_attach_without_resubmit(deployment):
    config, runtime, bundle = deployment
    script = Path(config["stockqa_root"]) / "main_with_llm.py"
    source = script.read_text(encoding="utf-8")
    assert "time.sleep(0.08)" in source
    script.write_text(source.replace("time.sleep(0.08)", """
deadline = time.monotonic() + 12
while not pathlib.Path("fixture-release").exists() and time.monotonic() < deadline:
    time.sleep(0.02)
assert pathlib.Path("fixture-release").exists()
"""), encoding="utf-8")
    owner = ExecutionGateway(config)
    initial = owner.bind_registered_bundles(config["bundles"])
    first = start(initial)
    assert first["process_started"]
    original_run = first["run"]["run_id"]
    release = runtime / "fixture-release"
    try:
        available = {**config["bundles"], "new": {**bundle, "company": "Another scope"}}
        owner.replace_registered_bundles(available)
        current = owner.bind_registered_bundles(available)
        available["new"]["company"] = "Detached caller-mutation"
        assert list(initial.bundles) == ["test"]
        assert {item["bundle_id"]: item["company"] for item in current.status()["bundles"]} == {
            "test": "Test Corporation", "new": "Another scope",
        }
        assert current.process_stop_evidence(first["run"]) == "present"
        attached = current.start({"bundle_id": "test"})
        assert attached["status"] == "attached" and not attached["process_started"]
        assert attached["run"]["run_id"] == original_run and attached["run"]["process_state"] == "running"
    finally:
        release.touch()
        wait_done(initial, original_run)
    assert (runtime / "calls.txt").read_text().splitlines() == ["1"]
    assert list(owner.state_root.glob("run-*.json")) == [owner.state_root / (original_run + ".json")]
