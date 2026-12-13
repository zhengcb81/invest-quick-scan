"""Original owner preparation in owned disposable namespaces; no paid calls.

Identity evidence is deliberately synthetic example.invalid data. These cases
prove interface composition and isolation, never financial or real-company gold.
"""
from __future__ import annotations

import copy
import hashlib
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import pytest

from iqs_scan.workbench.dashboard_prepare import (
    DashboardPrepareError,
    PrepareGateway,
    _apply_guard,
    _control_path,
    _env,
    _native_cli,
    _new,
    _sha,
    _snapshot_sha,
    _timeouts,
)


def test_work_binding_transport_uses_only_public_projection(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from iqs_scan.workbench import dashboard_prepare
    binding = dict(entity_id='ENT_EXAMPLE', subject_key='ASJ_EXAMPLE', perimeter_sha256='a'*64,
        identity_revision=1, information_cutoff='2026-11-01', scope='entity', scope_id='ENT_EXAMPLE',
        manifest_raw_sha256='b'*64)
    calls = []
    def project(command, **options):
        calls.append((command, options['cwd'], json.loads(options['input'])))
        response = {'protocol': 'iqs.original_work_bank_bindings/1.0.0',
                'rows': [{'work_item_id': 'WORK_EXAMPLE', 'generation': 1, 'question_id': 'Q1',
                          'manifest_raw_sha256': 'b'*64, 'binding_sha256': _sha(binding)}],
                'database_writes': 0, 'API_requests': 0}
        return SimpleNamespace(returncode=0, stdout=json.dumps(response).encode())
    monkeypatch.setattr(dashboard_prepare, 'run_background', project)
    request = {key: binding[key] for key in ('entity_id', 'subject_key', 'perimeter_sha256',
        'identity_revision', 'information_cutoff')}
    request.update(scope_bindings={'Q1': {'scope': 'entity', 'scope_id': 'ENT_EXAMPLE'}})
    root = str(tmp_path/'owner')
    ledger = tmp_path/'not-opened.sqlite'
    rows = dashboard_prepare._read_continuation_bank({'stockqa_root': root}, request, ledger=ledger)
    assert calls == [([sys.executable, '-B', '-X', 'utf8', '-m',
                       'src.utils.quick_scan_continuation_bank_cli', '--ledger', str(ledger)],
                      root, {'protocol': 'stockqa.continuation_bank_request/1.0.0', 'binding': request})]
    assert rows[0]['work_item_id'] == 'WORK_EXAMPLE'


def test_work_binding_transport_refuses_duplicate_projection_keys(monkeypatch, tmp_path):
    from types import SimpleNamespace

    from iqs_scan.workbench.dashboard_prepare import _read_continuation_bank

    response = (b'{"protocol":"iqs.original_work_bank_bindings/1.0.0",'
                b'"rows":[{"work_item_id":"foreign"}],"rows":[],"API_requests":0,"database_writes":0}')
    monkeypatch.setattr(subprocess, 'run', lambda *args, **kwargs: SimpleNamespace(returncode=0, stdout=response))
    with pytest.raises(ValueError, match='duplicate_json_key'):
        _read_continuation_bank({'stockqa_root': str(tmp_path)}, {}, ledger=tmp_path/'not-opened.sqlite')


@pytest.mark.parametrize('arguments', [[], ['--apply']])
def test_legacy_subject_apply_is_retired_before_any_workspace_access(tmp_path, arguments):
    from iqs_scan.execution.owner_admission_subject import main
    with pytest.raises(SystemExit, match='Legacy subject generation is retired'):
        main(['--ticker', 'AMBIGUOUS', '--workspace', str(tmp_path / 'absent'), *arguments])
    assert not list(tmp_path.iterdir())


def test_frozen_bank_equivalence_keeps_subject_question_ids_cutoff_and_allows_wording_additive():
    from iqs_scan.workbench.dashboard_prepare import _equivalent_frozen_bank
    binding={'entity_id':ENTITY,'identity_revision':3,'perimeter_sha256':'a'*64}
    old_route={'decision_id':'old','decided_at':'2026-10-25T01:00:00Z','as_of':'2026-10-25',
        'identity_ref':'same-original-binding','profile_context':{'verified_facts':[]},'module_decisions':['common']}
    old_manifest={'questions':[{'id':'A','text':'exact','semantic_sha256':'b'*64}],
        'question_count':1,'module_locks':['original-lock'],'route_decision':old_route,
        'route_decision_id':'old','routing_execution':{'checked_at':'old','expected_decision_id':'old','allowed':True}}
    fresh_route={**old_route,'decision_id':'new','decided_at':'2026-10-26T01:00:00Z'}
    fresh={**old_manifest,'route_decision':fresh_route,'route_decision_id':'new',
        'routing_execution':{'checked_at':'new','expected_decision_id':'new','allowed':True}}
    raw=json.dumps(old_manifest).encode();route_raw=json.dumps(old_route).encode()
    snapshot={'decision_id':'old','manifest_raw':raw,'route_raw':route_raw,
        'manifest_raw_sha256':hashlib.sha256(raw).hexdigest(),'route_raw_sha256':hashlib.sha256(route_raw).hexdigest(),
        'metadata':{'binding':binding}}
    _equivalent_frozen_bank(fresh,fresh_route,snapshot,binding,snapshot['manifest_raw_sha256'])
    # Wording tweaks, module locks, and additive metadata proceed cleanly without 409.
    for relaxed in ['semantic', 'module', 'facts', 'unknown_metadata']:
        manifest=copy.deepcopy(fresh)
        route=manifest['route_decision']
        if relaxed=='semantic':manifest['questions'][0]['text']='wording tweaked'
        elif relaxed=='module':manifest['module_locks']=['new-lock']
        elif relaxed=='facts':route['profile_context']['verified_facts']=['different']
        else:manifest['new_contract_field']='additive metadata'
        _equivalent_frozen_bank(manifest,route,snapshot,binding,snapshot['manifest_raw_sha256'])
    # Issuer/subject binding, question IDs, cutoff, and expected hash remain enforced.
    for kind in ['extra_question','identity','perimeter','as_of','expected_hash']:
        manifest=copy.deepcopy(fresh)
        route=manifest['route_decision']
        snap,current=copy.deepcopy(snapshot),copy.deepcopy(binding)
        expected=snapshot['manifest_raw_sha256']
        if kind=='extra_question':manifest['questions'].append({'id':'B','text':'new'});manifest['question_count']=2
        elif kind=='identity':current['identity_revision']=4
        elif kind=='perimeter':current['perimeter_sha256']='c'*64
        elif kind=='as_of':route['as_of']='2026-10-26'
        else:expected='f'*64
        with pytest.raises(DashboardPrepareError):
            _equivalent_frozen_bank(manifest,route,snap,current,expected)


@pytest.mark.parametrize('fault',['conflicting_hashes','invalid_hash','missing_snapshot','duplicate_snapshot','reader_unavailable','no_active_work'])
def test_reuse_falls_back_to_current_bank_when_frozen_snapshot_unavailable_or_conflicting(tmp_path,monkeypatch,fault):
    from types import SimpleNamespace

    from iqs_scan.workbench import dashboard_prepare as api
    binding={'entity_id':ENTITY,'subject_key':'ASJ_test@1','identity_revision':3,'perimeter_sha256':'a'*64}
    payload={'native':{'binding':binding,'selected_listing':{'security_id':'SEC_test'}},
        'manifest':{'questions':[{'id':'Q','scope':'entity'}]},'route':{'as_of':'2026-10-25'}}
    hashes=['b'*64]
    if fault=='conflicting_hashes':hashes.append('c'*64)
    elif fault=='invalid_hash':hashes=['not-a-sha']
    elif fault=='no_active_work':hashes=[]
    rows=[{'manifest_raw_sha256':h} for h in hashes]
    response={'protocol':'iqs.original_work_bank_bindings/1.0.0','rows':rows,'API_requests':0,'database_writes':0}
    monkeypatch.setattr(api.subprocess,'run',lambda *args,**kwargs:SimpleNamespace(returncode=2 if fault=='reader_unavailable' else 0,stdout=json.dumps(response).encode()))
    def snapshot(config, operation, payload):
        assert operation == 'frozen_bank' and payload['binding'] == binding and payload['manifest_sha256'] == 'b'*64
        assert fault in {'missing_snapshot','duplicate_snapshot'}
        raise DashboardPrepareError('existing_work_snapshot_required','Original owner has no unique matching snapshot',409)
    monkeypatch.setattr(api,'_owner_prepare',snapshot)
    config={'stockqa_root':str(QA),'workspace_root':str(tmp_path),'iqs_root':str(ROOT),
        'prepare':{'admission_config':str(tmp_path/'admission.json'),'state_root':str(tmp_path/'state')}}
    assert api._reusable_bank(config,payload) is None

ROOT = Path(__file__).resolve().parents[1]
WIKI = Path(os.environ.get("IQS_DASHBOARD_TEST_STOCKWIKI_ROOT", ROOT.parent / "StockWiki"))
QA = Path(os.environ.get("IQS_DASHBOARD_TEST_STOCKQA_ROOT", ROOT.parent / "StockQAbyLLM"))
ENTITY = "ENT_1b2a4d3e-0000-4a1b-8c2d-000000000001"


def test_only_exact_original_all_reuse_scope_bypasses_paid_preparation():
    from iqs_scan.workbench.dashboard_prepare import _cached_scope_result
    ref={'entity_id':ENTITY,'scope':'entity','scope_id':ENTITY}
    questions=[{'id':'Q1'},{'id':'Q2'}]
    state={'quote':{'max_cost_micros':0,'max_http_requests':0},'items':[
        {'question_id':q['id'],'subject_ref':ref,'decision':'reuse','reuse_observation_id':'OBS_'+q['id']}
        for q in questions]}
    result=_cached_scope_result(state,questions,ref)
    assert result['question_count']==2
    assert result['items']==[{'question_id':'Q1','observation_id':'OBS_Q1'},
        {'question_id':'Q2','observation_id':'OBS_Q2'}]
    for mutation in ['pending','result_ready','missing_id','duplicate','wrong_scope','wrong_question','nonzero_quote','empty']:
        bad=copy.deepcopy(state)
        if mutation=='pending':bad['items'][0]['decision']='dispatch_new_work'
        elif mutation=='result_ready':bad['items'][0].update(decision='resume_existing_work',existing_work_status='result_ready')
        elif mutation=='missing_id':bad['items'][0]['reuse_observation_id']=None
        elif mutation=='duplicate':bad['items'][1]=copy.deepcopy(bad['items'][0])
        elif mutation=='wrong_scope':bad['items'][0]['subject_ref']={**ref,'entity_id':'ENT_OTHER'}
        elif mutation=='wrong_question':bad['items'][0]['question_id']='OTHER'
        elif mutation=='nonzero_quote':bad['quote']['max_http_requests']=1
        else:bad['items']=[]
        assert _cached_scope_result(bad,questions,ref) is None,mutation


@pytest.mark.parametrize('subset',[[],['IQS_01','IQS_01'],'IQS_01',[None]])
def test_question_subset_shape_rejected_before_owner_reads(tmp_path,monkeypatch,subset):
    gateway=PrepareGateway({})
    monkeypatch.setattr(gateway,'_deployment',lambda:tmp_path)
    monkeypatch.setattr(gateway,'_worker',lambda *args:(_ for _ in ()).throw(AssertionError('No owner read for invalid subset')))
    with pytest.raises(DashboardPrepareError) as error:
        gateway.bank_preview({'entity_id':ENTITY,'as_of':'2026-10-25','question_ids':subset})
    assert error.value.code=='question_subset_invalid'


@pytest.mark.owner_assets
def test_cache_completion_obeys_real_owner_freshness_cutoff_and_scope_decisions(monkeypatch):
    from iqs_scan.workbench.dashboard_prepare import _cached_scope_result
    monkeypatch.syspath_prepend(str(WIKI))
    from stockwiki.quick_scan_freshness import build_gap_plan
    ref={'entity_id':ENTITY,'scope':'entity','scope_id':ENTITY}
    expected={'entity_id':ENTITY,'question_id':'IQS_01','scope':'entity','scope_id':ENTITY,
        'model':'mimo-v2.6-pro','question_fingerprint':'meaning','routing_fingerprint':'routing',
        'information_cutoff':'2026-10-31','meaning_version':'1','minimum_check_level':'unverified_model_output'}
    observation={**expected,'observation_id':'OBS_original','response_status':'scored',
        'check_level':'unverified_model_output','information_as_of':'2026-10-31','valid_until':'2026-11-01T00:00:00Z'}
    for mutation in ['fresh','expired','missing_date','wrong_scope','wrong_cutoff']:
        original=copy.deepcopy(observation);now='2026-10-31T23:30:00Z'
        if mutation=='expired':now='2026-11-01T00:00:00Z'
        elif mutation=='missing_date':original['information_as_of']=None
        elif mutation=='wrong_scope':original['scope_id']='ENT_OTHER'
        elif mutation=='wrong_cutoff':original['information_cutoff']='2026-10-30'
        plan=build_gap_plan(now=now,fields={'IQS_01':{'expected':expected,'observation':original,'work_item':None}})
        state={'quote':{'max_cost_micros':0,'max_http_requests':0},'items':[
            {**row,'question_id':row['field_id'],'subject_ref':ref} for row in plan['fields']]}
        assert (_cached_scope_result(state,[{'id':'IQS_01'}],ref) is not None)==(mutation=='fresh'),mutation


@pytest.mark.owner_assets
def test_explicit_subset_preserves_full_bank_and_registers_only_selected_native_question(original):
    gateway,base,_=original
    preview=gateway.bank_preview({'entity_id':ENTITY,'as_of':'2026-10-25','question_ids':['IQS_01']})
    assert preview['question_count']==36 and preview['execution_question_ids']==['IQS_01']
    assert preview['execution_question_count']==1 and preview['recovery_subset'] is None
    invalid={'entity_id':ENTITY,'as_of':'2026-10-25','question_ids':['NOT_IN_BANK']}
    with pytest.raises(DashboardPrepareError) as error:gateway.bank_preview(invalid)
    assert error.value.code=='question_subset_invalid'
    result = gateway.apply({k: preview[k] for k in ('preview_id', 'preview_token')})
    assert result['status']=='prepared' and result['question_count_total']==1 and result['full_bank_question_count']==36
    assert len(result['execution_bundles'])==1
    scope=result['execution_bundles'][0]
    assert scope['question_count']==1 and len(scope['admission']['registration']['items'])==1
    original = scope['admission']['registration']['items'][0]
    assert original['question_id']=='IQS_01'
    from iqs_scan.workbench.dashboard_execution import ExecutionGateway
    executor = ExecutionGateway({"stockqa_root": str(QA), "stockqa_python": sys.executable,
        "state_root": str(base / "execution"), "bundles": {scope["bundle_id"]: scope["execution_bundle"]}})
    before = (base / "work.sqlite").read_bytes()
    view = executor.preview({"bundle_id": scope["bundle_id"]}, read_only=True)
    assert view["API_requests"] == view["database_writes"] == 0
    rows = executor.inspection_work_items(view["inspection"])
    assert [(row["question_id"], row["work_item_id"]) for row in rows] == [("IQS_01", original["work_item_id"])]
    candidate = Path(scope["execution_bundle"]["native_work_selection"]).parent
    assert {path.name for path in candidate.iterdir()}.isdisjoint({"grant.json", "confirmation.json", "owner-preview.json"})
    assert (base / "work.sqlite").read_bytes() == before


def tree(root):
    return {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest() for p in root.rglob("*") if p.is_file()}


@pytest.fixture()
def original(request):
    setup_started = time.perf_counter()
    if not (WIKI / "stockwiki/identity_g2b.py").is_file() or not (QA / "src/utils/quick_scan_refresh_admission.py").is_file():
        pytest.skip("Explicit integration dependencies: original sibling StockWiki and StockQA")
    # State belongs to IQS; every owner/ledger/runtime is still disposable.
    with tempfile.TemporaryDirectory(prefix="p-", dir=ROOT / "runs") as own:
        base = Path(own)
        source = r'''
import json,sys
from pathlib import Path
from datetime import datetime,timedelta,timezone
sys.path[:0]=[sys.argv[1],str(Path(sys.argv[1])/'tests')]
from test_identity_g2b_export import _entity,_binding,_fixture_csv,_provisional_receipt
from stockwiki.paths import WorkspacePaths
from stockwiki.quick_scan_store import QuickScanStore
from stockwiki.identity_import import import_entity
from stockwiki.identity_receipts import IdentityReceiptStore
from stockwiki.market_registry import MarketRegistryStore
from stockwiki.quick_scan_analysis import AnalysisSubjectStore,perimeter_sha256
from stockwiki.quick_scan_subject_dispatch import SubjectBoundObservationStore
from stockwiki.quick_scan_membership_request import apply_membership_request
from stockwiki.quick_scan_refresh_principal import current_principal
base=Path(sys.argv[2]);paths=WorkspacePaths.from_root(base/'owner')
identity=QuickScanStore(paths);identity.migrate();receipts=IdentityReceiptStore(paths);receipts.migrate()
recorded_at=(datetime.now(timezone.utc)-timedelta(seconds=1)).isoformat().replace('+00:00','Z') if sys.argv[3]=='fresh_today' else '2026-09-29T00:00:00Z'
entity=_entity('verified');bindings=[_binding()]
if sys.argv[3]=='revision_2':
    entity['identity_revision']=2
if sys.argv[3] in {'compact', 'null_country'}:
    # Real owner lexical dialect, synthetic issuer/evidence only. The compact
    # spelling is intentionally not a UUIDv4; source-master hashes also occur.
    ref='BIND_bdcbad655ea67df3f9ded4c9b1bf836a'
    entity['securities'][0]['source_binding_ref']=ref
    bindings[0]['binding_ref']=ref
if sys.argv[3]=='null_country':
    entity['incorporation_country']=None
if sys.argv[3]=='multi':
    secondary=dict(entity['securities'][0],security_id='SEC_2c3b5e4f-0000-4b2c-9d3e-000000000002',ticker='ACMB',source_binding_ref='BND_fixture_acme_2')
    entity['securities'].append(secondary)
    bindings.append(dict(bindings[0],security_id=secondary['security_id'],ticker=secondary['ticker'],binding_ref=secondary['source_binding_ref'],source_record_id='urn:company-wiki:source:fixture-acme-class-b'))
partial={'kind':'verified_issuer','receipt_id':entity['verified_issuer_receipt_id'],
'entity_id':entity['entity_id'],'identity_revision':entity['identity_revision'],'recorded_at':recorded_at,
'same_legal_issuer':True,'evidence_ref':'https://example.invalid/issuer-only-synthetic'}
result=import_entity(identity,receipts,{'entity':entity,'source_bindings':bindings,'issuer_receipt':partial},at=recorded_at)
assert result['receipt_recorded'],result
(base/'issuer-receipt.json').write_text(json.dumps(partial),encoding='utf-8')
MarketRegistryStore(paths).import_official_csv(_fixture_csv(),source_url='https://example.invalid/mic-fixture',fetched_at='2026-09-29T00:00:00Z')
identity.create_universe('TEST','Synthetic engineering universe')
apply_membership_request(identity, {'action': 'add', 'universe_id': 'TEST', 'entity_id': entity['entity_id'],
    'idempotency_key': 'dashboard-prepare-original-fixture', 'reason': 'Synthetic test only'})
subjects=AnalysisSubjectStore(paths);subjects.migrate()
subject={'analysis_subject_schema_version':'1.0.0','analysis_subject_id':'ASJ_33333333-3333-4333-8333-333333333333',
'analysis_subject_revision':1,'display_name':'Synthetic legal issuer only','primary_issuer_id':entity['entity_id'],
'anchor_listing_id':None,'scope_kind':'standalone_issuer','scope_as_of':'2026-09-29T00:00:00Z','perimeter_coverage':'not_applicable',
'memberships':[{'entity_id':entity['entity_id'],'role':'primary_issuer','valid_from':None,'valid_to':None,'evidence_ref':partial['evidence_ref']}]}
receipt={'receipt_id':'PRC_SYNTHETIC_ONLY','status':'verified','analysis_subject_id':subject['analysis_subject_id'],
'analysis_subject_revision':1,'primary_issuer_id':entity['entity_id'],'evidence_ref':partial['evidence_ref'],
'perimeter_sha256':perimeter_sha256(subject),'decision_ref':'isolated-test-issuer-scope','recorded_at':'2026-09-29T00:00:00Z'}
subjects.import_subject(identity,{'analysis_subject':subject,'perimeter_receipt':receipt})
SubjectBoundObservationStore(paths,contract=None).migrate()
(base/'principal.json').write_text(json.dumps({'principal':current_principal()}),encoding='utf-8')
'''
        done = subprocess.run([sys.executable, "-B", "-X", "utf8", "-c", source, str(WIKI), str(base),
                               "multi" if getattr(request, "param", False) is True else
                               getattr(request, "param", None) if getattr(request, "param", None) in
                               {"fresh_today", "compact", "null_country", "revision_2"} else "single"],
                              cwd=base, env=_env(), capture_output=True, timeout=60)
        assert done.returncode == 0, done.stderr.decode("utf-8", "replace")
        policy = {"configured": True, "policy_id": "isolated-dashboard-new-scope", "policy_version": "1.0.0",
            "budget": {"currency": "USD", "max_cost": 10, "max_cost_per_attempt": .1, "max_in_flight_total": 1, "max_requests": 100},
            "cost_policy": {"pricing_basis": "user_cap", "pricing_ref": None, "reserve_before_dispatch": True, "unknown_actual_cost_action": "retain_reservation_and_pause"},
            "dispatch": {"max_in_flight_total": 1}, "quota_groups": [{"id": "test", "max_in_flight": 1}],
            "routes": [{"eligible": True, "id": "test-route", "max_in_flight": 1, "model": "mimo-v2.6-pro", "provider_config_ref": "mimo", "quota_group": "test", "unavailable_reason": None}]}
        (base / "runtime").mkdir()
        for name in ("inputs", "admission-runs"):
            (base / name).mkdir()
        _new(base / "budget.json", policy)
        _new(base / "spend.json", {"status": "synthetic-no-paid-dispatch"})
        _new(base / "runtime/llm_apis.json", {"providers": {
            "mimo": {"enabled": True, "base_url": "https://api.xiaomimimo.com/v1", "model": "mimo-v2.6-pro"}
        }})
        qa_setup = r'''
import sys,json
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from src.utils.quick_scan_work_store import QuickScanWorkStore
base=Path(sys.argv[2]);store=QuickScanWorkStore(base/'work.sqlite')
store.configure_quick_scan_budget(json.loads((base/'budget.json').read_text(encoding='utf-8')))
'''
        done = subprocess.run([sys.executable, "-B", "-X", "utf8", "-c", qa_setup, str(QA), str(base)],
                              cwd=base / "runtime", env=_env(), capture_output=True, timeout=60)
        assert done.returncode == 0, done.stderr.decode("utf-8", "replace")
        admission = {"protocol": "stockqa.refresh_admission_config/1.0.0", "consumer_id": "invest-quick-scan",
            "stockwiki_code_root": str(WIKI), "stockwiki_workspace_root": str(base / "owner"), "iqs_code_root": str(ROOT),
            "iqs_release_root": str(ROOT), "execution_inputs_root": str(base / "inputs"), "work_store": str(base / "work.sqlite"),
            "budget_policy_file": str(base / "budget.json"), "runs_dir": str(base / "admission-runs")}
        _new(base / "admission.json", admission)
        owner_policy = {"protocol": "stockwiki.refresh_owner_policy/1.1.0", "policy_id": "synthetic-dashboard-owner", "policy_version": 1,
            "owner_principal": json.loads((base / "principal.json").read_text(encoding="utf-8"))["principal"], "allowed_consumer_ids": ["invest-quick-scan"],
            "universe_id": "TEST", "field_ids": [], "routes": [], "route_resolution": "current_owner_members", "field_permission": "current_manifest",
            "provider": "mimo", "model": "mimo-v2.6-pro", "ttl_hours": 24,
            "qa": {"code_root": str(QA), "work_store": str(base / "work.sqlite"), "budget_policy_file": str(base / "budget.json"),
                   "policy_id": policy["policy_id"], "route_id": "test-route", "provider_config_ref": "mimo", "quote_schema_version": "1.1.0"}}
        _new(base / "owner/config/quick_scan_refresh.json", owner_policy)
        config = {"iqs_root": str(ROOT), "iqs_release_root": str(ROOT), "stockwiki_root": str(WIKI), "stockwiki_python": sys.executable,
            "stockqa_root": str(QA), "stockqa_python": sys.executable, "workspace_root": str(base / "owner"),
            "prepare": {"state_root": str(base / "preparation"), "admission_config": str(base / "admission.json"),
                "runtime_dir": str(base / "runtime"), "spend_authorization": str(base / "spend.json"),
                "authorization_reference": "synthetic-test-user-authorization-not-real-company-golden",
                "agent": {"profile_id": "isolated-fixture", "profile_sha256": "a" * 64, "harness_ref": "pytest-engineering-only"},
                "producer": {"component_version": "dashboard-preparation-test", "build_id": "synthetic-offline-only"}}}
        try:
            gateway = PrepareGateway(config)
            gateway.fixture_setup_seconds = time.perf_counter() - setup_started
            yield gateway, base, config
        finally:
            # Unique owner workspace means this lock belongs only to this
            # disposable fixture. Never unlink a production/shared lock.
            lock = _control_path(config)
            lock.unlink(missing_ok=True)
            try:
                lock.parent.rmdir()
            except OSError:
                pass


@pytest.mark.owner_assets
def test_preview_all_36_uses_original_serializer_and_keeps_original_databases_unchanged(original):
    gateway, base, _ = original
    before = tree(base / "owner")
    result = gateway.bank_preview({"entity_id": ENTITY, "as_of": "2026-10-25", "mode": "quick"})
    assert result["question_count"] == 36 and len(result["questions"]) == 36
    assert result["bank"]["modules"] == ["common", "dupont", "porter"]
    assert result["can_apply"] and result["owner_database_writes"] == result["API_requests"] == 0
    assert result["selected_subject"]["scope_kind"] == "standalone_issuer"
    assert tree(base / "owner") == before
    assert gateway.preparation(result["preview_id"])["status"] == "not_applied"


@pytest.mark.owner_assets
@pytest.mark.parametrize("original", ["compact"], indirect=True)
def test_snapshot_accepts_native_compact_g2b_without_rewriting_identity_or_historical_contracts(original):
    from iqs_scan.foundation import contract_validation as cv
    gateway, base, _ = original
    historical_files = [ROOT / "schemas/quick_scan/identity.schema.json",
                        ROOT / "schemas/quick_scan/identity-wire-profile.schema.json"]
    historical = {str(path): path.read_bytes() for path in historical_files}
    legacy_schema = copy.deepcopy(cv.IDENTITY_SCHEMA)
    before = tree(base / "owner")
    native = gateway._worker("snapshot", {"entity_id": ENTITY, "owner_snapshot_as_of": "2026-10-25T00:00:00Z",
        "scope_as_of": None, "scope_selector": "existing"})
    request, context = native["identity"], native["identity"]["trusted_context"]
    cv.validate_entity(request["payload"], trusted_identity_receipts=context["identity_receipts"],
        trusted_source_bindings=context["source_bindings"], trusted_market_registry=context["market_registry"],
        wire_profile="stockwiki-g2b/1.1.0")
    ref = "BIND_bdcbad655ea67df3f9ded4c9b1bf836a"
    assert native["selected_listing"]["source_binding_ref"] == ref
    assert list(context["source_bindings"]) == [ref]
    assert set(native) == {"identity", "subjects", "binding", "anchor", "subject_gap", "bootstrap",
        "owner_snapshot_as_of", "scope_as_of", "selected_listing", "listing_binding"}
    # New read-profile support must not mutate frozen schemas or relax the
    # legacy/default and 1.0 validation of this same native compact payload.
    for profile in (None, "stockwiki-g2b/1.0.0"):
        with pytest.raises((ValueError, cv.JsonSchemaValidationError)):
            cv.validate_entity(request["payload"], trusted_identity_receipts=context["identity_receipts"],
                trusted_source_bindings=context["source_bindings"], trusted_market_registry=context["market_registry"],
                wire_profile=profile)
    assert cv.IDENTITY_SCHEMA == legacy_schema
    assert {str(path): path.read_bytes() for path in historical_files} == historical
    assert tree(base / "owner") == before


@pytest.mark.owner_assets
@pytest.mark.parametrize("original", ["null_country"], indirect=True)
def test_native_verified_missing_country_stays_unknown_and_preview_is_readonly(original):
    gateway, base, _ = original
    before = tree(base / "owner")
    ledger = (base / "work.sqlite").read_bytes()
    preview=gateway.bank_preview({'entity_id':ENTITY,'as_of':'2026-10-25'})
    assert preview['can_apply'] and preview['bank']['entity_id']==ENTITY and preview['question_count']==36
    directory=Path(gateway.options['state_root'])/'candidates'/preview['preview_id']
    native=json.loads((directory/'identity.json').read_bytes())
    assert native['payload']['incorporation_country'] is None
    assert tree(base / "owner") == before and (base / "work.sqlite").read_bytes() == ledger


@pytest.mark.owner_assets
@pytest.mark.parametrize("original", ["compact"], indirect=True)
def test_snapshot_maps_native_contract_shape_and_semantic_failures_to_stable_repair_action(original, monkeypatch):
    from iqs_scan.workbench import dashboard_prepare
    gateway, base, config = original
    selection = {"entity_id": ENTITY, "owner_snapshot_as_of": "2026-10-25T00:00:00Z",
                 "scope_as_of": None, "scope_selector": "existing"}
    # Start with a genuine owner-serialized DTO. Only corrupted transport
    # copies below are injected; no store, receipt or authority is repaired.
    native = gateway._worker("snapshot", selection)["identity"]
    malformed = copy.deepcopy(native)
    malformed["trusted_context"].pop("source_bindings")
    mismatched = copy.deepcopy(native)
    receipt = next(iter(mismatched["trusted_context"]["identity_receipts"].values()))
    receipt["identity_revision"] += 1
    unregistered_mic = copy.deepcopy(native)
    unregistered_mic["trusted_context"]["market_registry"] = {"US": ["XHKG"]}
    before = tree(base / "owner")
    for invalid in (malformed, mismatched, unregistered_mic):
        frozen = copy.deepcopy(invalid)
        monkeypatch.setattr(dashboard_prepare, '_owner_prepare', lambda *args, **kwargs: {
            'identity':invalid, 'selection_error':{'code':'security_not_registered','message':'Unexpected scope',
                'status':409,'details':{}}})
        with pytest.raises(DashboardPrepareError) as error:
            dashboard_prepare._snapshot(config, selection)
        assert error.value.code == "owner_identity_contract_invalid" and error.value.status == 409
        assert error.value.details == {"required_action": "repair_original_identity_and_create_new_preview"}
        assert invalid == frozen and tree(base / "owner") == before


@pytest.mark.owner_assets
@pytest.mark.parametrize("original", ["revision_2"], indirect=True)
def test_original_identity_revision_refresh_keeps_subject_and_history_and_uses_original_cas(original):
    gateway, base, config = original
    subject_key = "ASJ_33333333-3333-4333-8333-333333333333@1"
    source = r'''
import json,sys,hashlib
from pathlib import Path
from datetime import datetime,timezone
sys.path[:0]=[sys.argv[1],str(Path(sys.argv[1])/'tests')]
from stockwiki.paths import WorkspacePaths
from stockwiki.quick_scan_store import QuickScanStore
from stockwiki.identity_import import import_entity
from stockwiki.identity_receipts import IdentityReceiptStore
from stockwiki.quick_scan_routes import QuickScanRouteStore
from stockwiki.quick_scan_route_validation import IqsRouteValidator,RouteStoreError
from test_identity_g2b_export import _binding
request=json.loads(sys.stdin.buffer.read())
paths=WorkspacePaths.from_root(Path(request['workspace']))
identity=QuickScanStore(paths)
routes=QuickScanRouteStore(identity,validator=IqsRouteValidator(Path(sys.argv[2]),runs_dir=Path(request['runs']),release_root=Path(sys.argv[2])))
now=datetime.now(timezone.utc).isoformat().replace('+00:00','Z')
before=hashlib.sha256(identity.database_path.read_bytes()).hexdigest()
if request['operation']=='upgrade':
    entity=identity.get_entity(request['entity_id'])
    assert entity['identity_revision']==2
    entity['identity_revision']=3;entity['verified_issuer_receipt_id']='IVR_fixture_revision_3'
    receipt={'kind':'verified_issuer','receipt_id':entity['verified_issuer_receipt_id'],'entity_id':entity['entity_id'],
        'identity_revision':3,'recorded_at':now,'same_legal_issuer':True,'evidence_ref':'https://example.invalid/reviewed-revision-3'}
    imported=import_entity(identity,IdentityReceiptStore(paths),{'entity':entity,'source_bindings':[_binding()],'issuer_receipt':receipt},at=now)
    assert imported['receipt_recorded'],imported
    try:
        routes.get_for_execution(subject_key=request['subject_key'],scope='entity',scope_id=entity['entity_id'],now_utc=now)
    except RouteStoreError as exc:
        result={'old_execution_refused':exc.code}
    else:
        raise AssertionError('Stale identity route became executable')
else:
    directory=Path(request['directory']);route=json.loads((directory/'route.json').read_text(encoding='utf-8'))
    routes.record_snapshot((directory/'route.json').read_bytes(),(directory/'manifest.json').read_bytes(),
        subject_key=request['subject_key'],expected_decision_id=route['decision_id'])
    try:
        result=routes.set_current(route['decision_id'],subject_key=request['subject_key'],
            expected_current_decision_id=request['expected_current'],now_utc=now)
    except RouteStoreError as exc:
        result={'error_code':exc.code,'identity_database_unchanged':hashlib.sha256(identity.database_path.read_bytes()).hexdigest()==before}
binding=routes.identity_binding(request['subject_key'])
result.update(binding={k:binding[k] for k in ('subject_key','identity_revision','perimeter_sha256','route_identity_ref')},
    snapshots={row['decision_id']:{k:row[k] for k in ('route_raw_sha256','manifest_raw_sha256','metadata_sha256')}
        for row in routes.snapshots_for_subject(request['subject_key'])})
print(json.dumps(result))
'''
    def original_route(operation, directory=None, expected_current=None):
        request = {"operation": operation, "workspace": config["workspace_root"], "entity_id": ENTITY,
            "subject_key": subject_key, "runs": str(base / "route-validation"),
            "directory": str(directory) if directory else None, "expected_current": expected_current}
        done = subprocess.run([sys.executable, "-B", "-X", "utf8", "-c", source, str(WIKI), str(ROOT)],
            cwd=base, env=_env(), input=json.dumps(request).encode("utf-8"), capture_output=True, timeout=90)
        assert done.returncode == 0, done.stderr.decode("utf-8", "replace")
        return json.loads(done.stdout)
    first = gateway.bank_preview({"entity_id": ENTITY, "as_of": "2026-10-25"})
    first_dir = Path(gateway.options["state_root"]) / "candidates" / first["preview_id"]
    old = original_route("activate", first_dir)
    assert old["status"] == "activated" and old["binding"]["identity_revision"] == 2
    upgrade = original_route("upgrade")
    assert upgrade["old_execution_refused"] == "route_identity_changed"
    before = tree(base / "owner")
    refreshed = gateway.bank_preview({"entity_id": ENTITY, "as_of": "2026-10-25"})
    assert refreshed["can_apply"] and tree(base / "owner") == before
    new_dir = Path(gateway.options["state_root"]) / "candidates" / refreshed["preview_id"]
    native = json.loads((new_dir / "native.json").read_text(encoding="utf-8"))
    assert native["binding"]["identity_revision"] == 3
    assert native["binding"]["subject_key"] == old["binding"]["subject_key"] == subject_key
    assert native["binding"]["perimeter_sha256"] == old["binding"]["perimeter_sha256"]
    assert native["anchor"] == {"decision_id": old["decision_id"], "anchor_version": 1}
    current = original_route("activate", new_dir, old["decision_id"])
    assert current["status"] == "activated" and current["version"] == 2
    assert current["binding"] == upgrade["binding"]
    assert current["snapshots"][old["decision_id"]] == old["snapshots"][old["decision_id"]]
    # A competing session already changed current. Even the same fresh
    # candidate cannot bypass the original expected-current CAS comparison.
    conflict = original_route("activate", new_dir, old["decision_id"])
    assert conflict["error_code"] == "route_current_conflict" and conflict["identity_database_unchanged"]
    assert conflict["snapshots"] == current["snapshots"]


@pytest.mark.owner_assets
def test_native_fresh_prepare_registers_36_original_work_items_without_http_and_replays_exact_result(original):
    gateway, base, _ = original
    gateway.options['work_lease_seconds'] = 3600
    preview_started = time.perf_counter()
    preview = gateway.bank_preview({"entity_id": ENTITY, "as_of": "2026-10-25"})
    preview_seconds = time.perf_counter() - preview_started
    apply_started = time.perf_counter()
    try:
        result = gateway.apply({key: preview[key] for key in ("preview_id", "preview_token")})
    except DashboardPrepareError as error:
        pytest.fail(f"Original prepare refused: {error.code}; {error.details}")
    apply_seconds = time.perf_counter() - apply_started
    assert result["status"] == "prepared" and result["API_requests"] == 0
    assert result["dispatch_started"] is False and result["financial_accuracy_proven"] is False
    assert sum(len(item["admission"]["registration"]["items"]) for item in result["execution_bundles"]) == 36
    assert [item["question_count"] for item in result["execution_bundles"]] == [33, 3]
    assert [item["execution_bundle"]["scope"] for item in result["execution_bundles"]] == ["entity", "security"]
    assert all(item["execution_bundle"]["company_preparation_id"] == preview["preview_id"] for item in result["execution_bundles"])
    assert result["execution_bundle"] == result["bundle"]
    from iqs_scan.workbench.dashboard_execution import ExecutionGateway
    for item in result["execution_bundles"]:
        bundle = item["execution_bundle"]
        command = ExecutionGateway({"stockqa_python": sys.executable})._command(bundle, QA, base / "not-dispatched-output")
        assert bundle['work_lease_seconds'] == 3600
        assert command[command.index('--work-lease-seconds') + 1] == '3600'
        if bundle["scope"] == "security":
            assert command[command.index("--security-scope-id") + 1] == bundle["security_id"]
        else:
            assert "--security-scope-id" not in command
        assert bundle["expected_scope_bindings"] == result["execution_bundles"][0]["execution_bundle"]["expected_scope_bindings"]
        assert json.loads(Path(bundle["manifest"]).read_text(encoding="utf-8"))["question_count"] == 36
    snapshot = tree(base)
    replay = gateway.apply({key: preview[key] for key in ("preview_id", "preview_token")})
    assert replay == {**result, "replayed": True}
    assert gateway.preparation(preview["preview_id"])["result"] == result
    assert tree(base) == snapshot
    assert not (base / "owner/config/quick_scan_delegation_install.json").exists()
    # Product preview must consume the actual native keyed work-items DTO,
    # not only an illustrative list response from a transport fixture.
    executor = ExecutionGateway({"stockqa_root": str(QA), "stockqa_python": sys.executable,
        "state_root": str(base / "execution"), "bundles": {item["bundle_id"]: item["execution_bundle"]
        for item in result["execution_bundles"]}})
    original_ledger_sha = hashlib.sha256((base / "work.sqlite").read_bytes()).hexdigest()
    inspected = []
    for item in result["execution_bundles"]:
        started = time.perf_counter()
        current = executor.preview({"bundle_id": item["bundle_id"], "entity_id": ENTITY})
        assert current["can_start"] is True and current["readonly_recovery"] is False
        assert current["API_requests"] == current["database_writes"] == 0
        rows = ExecutionGateway.inspection_work_items(current["inspection"])
        assert len(rows) == item["question_count"]
        assert all(row["status"] == "pending" for row in rows)
        inspected.append({"scope": item["subject_ref"]["scope"], "question_count": len(rows),
            "can_start": current["can_start"], "readonly_recovery": current["readonly_recovery"],
            "preview_seconds": time.perf_counter() - started})
    assert hashlib.sha256((base / "work.sqlite").read_bytes()).hexdigest() == original_ledger_sha
    report = {"status": "passed", "synthetic_engineering_only": True, "financial_accuracy_proven": False,
        "fixture_setup_seconds": gateway.fixture_setup_seconds, "bank_preview_seconds": preview_seconds,
        "apply_seconds": apply_seconds, "execution_previews": inspected, "API_requests": 0,
        "work_ledger_unchanged_by_execution_preview": True,
        "source_sha256": {str(path.relative_to(ROOT)): hashlib.sha256(path.read_bytes()).hexdigest()
                          for path in (ROOT / "scripts/iqs_scan/workbench/dashboard_prepare.py", Path(__file__))}}
    (base / "native-stage-report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


@pytest.mark.owner_assets
def test_fresh_preparation_reuses_exact_original_work_bank_after_current_route_churn(original):
    gateway, base, config = original
    selection={'entity_id':ENTITY,'as_of':'2026-10-25','mode':'quick'}
    first=gateway.bank_preview(selection)
    try:
        initial=gateway.apply({k:first[k] for k in ('preview_id','preview_token')})
    except DashboardPrepareError as error:
        pytest.fail(f'Initial original apply refused {error.code}: {error.details}')
    first_dir=Path(gateway.options['state_root'])/'candidates'/first['preview_id']
    original_manifest=(first_dir/'manifest.json').read_bytes()
    original_route=json.loads((first_dir/'route.json').read_text())
    repeated=gateway.bank_preview(selection)
    assert repeated['bank_reuse']['decision_id']==original_route['decision_id']
    assert repeated['bank_reuse']['work_count']==36
    # Simulate the earlier product bug using only ORIGINAL route record/CAS.
    # This preserves a real newer current snapshot/history, not hand-written SQL.
    proposed=Path(gateway.options['state_root'])/'candidates'/repeated['preview_id']/'proposed-bank'
    source=r'''
import json,sys
from pathlib import Path
from datetime import datetime,timezone
sys.path.insert(0,sys.argv[1])
from stockwiki.paths import WorkspacePaths
from stockwiki.quick_scan_store import QuickScanStore
from stockwiki.quick_scan_routes import QuickScanRouteStore
from stockwiki.quick_scan_route_validation import IqsRouteValidator
r=json.load(sys.stdin);paths=WorkspacePaths.from_root(Path(r['workspace']))
routes=QuickScanRouteStore(QuickScanStore(paths),validator=IqsRouteValidator(Path(sys.argv[2]),runs_dir=Path(r['runs']),release_root=Path(sys.argv[2])))
subject=r['subject_key'];now=datetime.now(timezone.utc).isoformat().replace('+00:00','Z')
if r['operation']=='activate':
 d=Path(r['directory']);route=json.loads((d/'route.json').read_text())
 routes.record_snapshot((d/'route.json').read_bytes(),(d/'manifest.json').read_bytes(),subject_key=subject,expected_decision_id=route['decision_id'])
 result=routes.set_current(route['decision_id'],subject_key=subject,expected_current_decision_id=r['expected'],now_utc=now)
else:
 current=routes.get_for_execution(subject_key=subject,scope='entity',scope_id=r['entity_id'],now_utc=now)
 result={'decision_id':current['expected_decision_id'],'history':[x['decision_id'] for x in routes.current_history(subject_key=subject,scope='entity',scope_id=r['entity_id'])]}
print(json.dumps(result))
'''
    def owner(operation,**extra):
        request={'operation':operation,'workspace':config['workspace_root'],
            'subject_key':first['selected_subject']['key'],'entity_id':ENTITY,'runs':str(base/'reuse-native-validation'),**extra}
        done=subprocess.run([sys.executable,'-B','-X','utf8','-c',source,str(WIKI),str(ROOT)],
            input=json.dumps(request).encode(),cwd=base,env=_env(),capture_output=True,timeout=90)
        assert done.returncode==0,done.stderr.decode('utf-8','replace')
        return json.loads(done.stdout)
    churn=owner('activate',directory=str(proposed),expected=original_route['decision_id'])
    assert churn['decision_id']!=original_route['decision_id']
    fresh=gateway.bank_preview(selection)
    fresh_dir=Path(gateway.options['state_root'])/'candidates'/fresh['preview_id']
    assert fresh['bank_reuse']['decision_id']==original_route['decision_id']
    assert (fresh_dir/'manifest.json').read_bytes()==original_manifest
    final=gateway.apply({k:fresh[k] for k in ('preview_id','preview_token')})
    def ids(result):
        return sorted(x['work_item_id'] for group in result['execution_bundles'] for x in group['admission']['registration']['items'])
    assert ids(final)==ids(initial) and len(ids(final))==36
    current=owner('read')
    assert current['history']==[original_route['decision_id'],churn['decision_id'],original_route['decision_id']]
    assert current['decision_id']==original_route['decision_id']
    check=r'''
import contextlib,json,sys,hashlib
from pathlib import Path
sys.path.insert(0,sys.argv[1]);bundles=json.load(sys.stdin)
with contextlib.redirect_stdout(sys.stderr):
 from src.utils.quick_scan_refresh_execution import prepare_execution
 results=[]
 for b in bundles:
  paths={k:b[v] for k,v in {'manifest.json':'manifest','identity.json':'identity_snapshot','authority.json':'c06_authority','owner-config.json':'owner_config','questions.json':'questions'}.items()}
  selection=json.loads(Path(b['native_work_selection']).read_bytes())
  session=prepare_execution(b['admission_config'],input_paths=paths,selection=selection)
  results.append({'scope':b['scope'],'count':len(session.entries),'all_original_pending':all(w['status']=='pending' for w in session.work.values()),'API_requests':0})
print(json.dumps(results))
'''
    before=(base/'work.sqlite').read_bytes()
    checked=subprocess.run([sys.executable,'-B','-X','utf8','-c',check,str(QA)],
        input=json.dumps([x['execution_bundle'] for x in final['execution_bundles']]).encode(),
        cwd=base/'runtime',env=_env(),capture_output=True,timeout=180)
    assert checked.returncode==0,checked.stderr.decode('utf-8','replace')
    scopes=json.loads(checked.stdout)
    assert [(x['scope'],x['count']) for x in scopes]==[('entity',33),('security',3)]
    assert all(x['all_original_pending'] and x['API_requests']==0 for x in scopes)
    assert (base/'work.sqlite').read_bytes()==before


@pytest.mark.owner_assets
def test_configuration_binding_is_composable_but_binds_target_scope_policy_and_selected_profile(original):
    gateway, _, config = original
    selection = {"entity_id": ENTITY, "as_of": "2026-10-25"}
    initial = gateway._configuration_binding(selection)
    appended = copy.deepcopy(config)
    appended.update(execution_bundles={"another": {"entity_id": "ENT_ANOTHER"}}, import_bundles={"another": {}}, workspace_label="Display only")
    appended["prepare"]["routing_profiles"] = {"other": {"entity_id": "ENT_ANOTHER", "verified_facts": []}}
    assert PrepareGateway(appended)._configuration_binding(selection) == initial
    for key, value in (("workspace_root", str(ROOT)), ("iqs_release_root", str(ROOT / "runs"))):
        changed = copy.deepcopy(config); changed[key] = value
        assert PrepareGateway(changed)._configuration_binding(selection) != initial
    changed = copy.deepcopy(config); changed["prepare"]["thinking"] = False
    assert PrepareGateway(changed)._configuration_binding(selection) != initial
    changed = copy.deepcopy(appended)
    changed["prepare"]["routing_profiles"]["other"]["entity_id"] = ENTITY
    selected = {**selection, "profile_id": "other"}
    selected_hash = PrepareGateway(changed)._configuration_binding(selected)
    assert selected_hash != initial
    changed["prepare"]["routing_profiles"]["other"]["label"] = "Changed display only"
    assert PrepareGateway(changed)._configuration_binding(selected) == selected_hash
    changed["prepare"]["routing_profiles"]["other"]["verified_facts"] = [{"fact": "changed source-bound profile fact"}]
    assert PrepareGateway(changed)._configuration_binding(selected) != selected_hash


@pytest.mark.owner_assets
@pytest.mark.parametrize("original", [True], indirect=True)
def test_multiple_original_share_classes_require_an_exact_original_security_selection(original):
    gateway, base, _ = original
    before = tree(base / "owner")
    preview = gateway.bank_preview({"entity_id": ENTITY, "as_of": "2026-10-25"})
    assert preview["question_count"] == 36 and len(preview["available_listings"]) == 2
    assert not preview["can_apply"] and "security_selection_required" in preview["blocked_reasons"]
    secondary = "SEC_2c3b5e4f-0000-4b2c-9d3e-000000000002"
    selected = gateway.bank_preview({"entity_id": ENTITY, "as_of": "2026-10-25", "security_id": secondary})
    assert selected["can_apply"] and selected["selected_security"]["security_id"] == secondary
    candidate = Path(gateway.options["state_root"]) / "candidates" / selected["preview_id"]
    native = json.loads((candidate / "native.json").read_text(encoding="utf-8"))
    assert native["listing_binding"]["security"]["security_id"] == secondary
    with pytest.raises(DashboardPrepareError) as error:
        gateway.bank_preview({"entity_id": ENTITY, "as_of": "2026-10-25", "security_id": "SEC_FOREIGN"})
    assert error.value.code == "security_not_registered"
    assert tree(base / "owner") == before


@pytest.mark.owner_assets
def test_unknown_identity_unregistered_profile_browser_paths_and_future_cutoff_are_rejected(original):
    gateway, base, _ = original
    before = tree(base / "owner")
    for request in ({"entity_id": ENTITY, "as_of": "2026-10-25", "path": "untrusted"},
                    {"entity_id": ENTITY, "as_of": "2026-10-25", "scope_as_of": "2020-01-01T00:00:00Z"},
                    {"entity_id": ENTITY, "as_of": "2026-10-25", "owner_snapshot_as_of": "2020-01-01T00:00:00Z"},
                    {"entity_id": "Company name", "as_of": "2026-10-25"},
                    {"entity_id": ENTITY, "as_of": "2999-01-01"},
                    {"entity_id": ENTITY, "as_of": "2026-10-25", "profile_id": "browser-made-up"}):
        with pytest.raises(DashboardPrepareError):
            gateway.bank_preview(request)
    assert tree(base / "owner") == before


@pytest.mark.owner_assets
def test_inline_secrets_are_not_inherited_and_unapplied_or_partial_queries_never_write(original, monkeypatch):
    gateway, base, _ = original
    monkeypatch.setenv("MIMO_API_KEY", "synthetic-must-not-inherit")
    assert "MIMO_API_KEY" not in _env()
    preview = gateway.bank_preview({"entity_id": ENTITY, "as_of": "2026-10-25"})
    directory = Path(gateway.options["state_root"]) / "candidates" / preview["preview_id"]
    _new(directory / "apply-started.json", {"synthetic": "interrupted-before-native-confirmation"})
    before = tree(base)
    assert gateway.preparation(preview["preview_id"])["status"] == "partial"
    with pytest.raises(DashboardPrepareError) as error:
        gateway.apply({key: preview[key] for key in ("preview_id", "preview_token")})
    assert error.value.code == "preparation_partial"
    assert tree(base) == before


@pytest.mark.owner_assets
def test_exact_token_is_checked_before_async_submit_and_other_bundles_do_not_stale_it(original):
    gateway, base, config = original
    preview = gateway.bank_preview({"entity_id": ENTITY, "as_of": "2026-10-25"})
    changed = copy.deepcopy(config)
    changed.update(execution_bundles={"another-company": {"entity_id": "ENT_ANOTHER"}})
    updated = PrepareGateway(changed)
    request = {key: preview[key] for key in ("preview_id", "preview_token")}
    before = tree(base)
    assert updated.validate_selection(request)["valid"] is True
    with pytest.raises(DashboardPrepareError) as error:
        updated.validate_selection({**request, "preview_token": "wrong"})
    assert error.value.code == "preview_stale"
    with pytest.raises(DashboardPrepareError) as error:
        updated.validate_selection({"preview_id": "prepare_" + "0" * 32, "preview_token": "unknown"})
    assert error.value.code == "preview_unknown" and error.value.status == 404
    assert tree(base) == before


@pytest.mark.owner_assets
def test_verified_without_subject_and_provisional_still_get_36_without_promoting_authority(original):
    gateway, base, config = original
    # Only a disposable source fixture is removed; this is never a production
    # subject deletion or a strategy for repairing missing original authority.
    subjects = base / "owner/data/quick_scan/analysis_subjects.sqlite"
    assert subjects.is_relative_to(base)
    subjects.unlink()
    before = tree(base / "owner")
    result = gateway.bank_preview({"entity_id": ENTITY, "as_of": "2026-10-25"})
    assert result["question_count"] == 36 and "subject_authority_missing" in result["blocked_reasons"]
    assert not result["can_apply"] and tree(base / "owner") == before
    source = "import sys;from pathlib import Path;sys.path[:0]=[sys.argv[1],str(Path(sys.argv[1])/'tests')];from test_identity_g2b_export import _setup;_setup(Path(sys.argv[2]))"
    provisional = base / "provisional-owner"
    done = subprocess.run([sys.executable, "-B", "-c", source, str(WIKI), str(provisional)], env=_env(), capture_output=True, timeout=30)
    assert done.returncode == 0, done.stderr.decode("utf-8", "replace")
    changed = copy.deepcopy(config); changed["workspace_root"] = str(provisional)
    before = tree(provisional)
    result = PrepareGateway(changed).bank_preview({"entity_id": ENTITY, "as_of": "2026-10-25"})
    assert result["question_count"] == 36 and result["bank"]["identity_state"] == "provisional"
    assert not result["can_apply"] and "route_identity_unverified" in result["blocked_reasons"]
    assert tree(provisional) == before


@pytest.mark.owner_assets
def test_explicit_original_issuer_bootstrap_is_readonly_until_apply_and_keeps_draft_immutable(original):
    gateway, base, _ = original
    if not (WIKI / "stockwiki/quick_scan_issuer_bootstrap.py").is_file():
        pytest.skip("Original owner issuer bootstrap is not published")
    from datetime import datetime, timezone
    cutoff = datetime.now(timezone.utc).date().isoformat()
    before = tree(base / "owner")
    preview = gateway.bank_preview({"entity_id": ENTITY, "as_of": cutoff, "scope_selector": "issuer_only"})
    assert preview["question_count"] == 36 and preview["can_apply"]
    assert tree(base / "owner") == before
    directory = Path(gateway.options["state_root"]) / "candidates" / preview["preview_id"]
    draft = {name: (directory / name).read_bytes() for name in ("preview.json", "manifest.json", "route.json", "identity.json")}
    started = time.perf_counter()
    try:
        result = gateway.apply({key: preview[key] for key in ("preview_id", "preview_token")})
    except DashboardPrepareError as error:
        fields = {"native_module", "native_selectors", "native_returncode", "native_error_code",
                  "exception_type", "timeout_seconds", "completed_phases", "native_reason", "outcome_unknown"}
        thin = {"status": "failed", "code": error.code,
            "details": {key: value for key, value in error.details.items() if key in fields},
            "completed_phases": gateway.preparation(preview["preview_id"])["completed_phases"],
            "elapsed_apply_seconds": time.perf_counter() - started, "API_requests": 0,
            "prepare_source_sha256": hashlib.sha256((ROOT / "scripts/iqs_scan/workbench/dashboard_prepare.py").read_bytes()).hexdigest()}
        (base / "bootstrap-stage-report.json").write_text(json.dumps(thin, indent=2), encoding="utf-8")
        pytest.fail(f"Original bootstrap chain refused: {error.code}; {thin['details']}; phases={thin['completed_phases']}")
    assert result["status"] == "prepared" and result["question_count_total"] == 36
    assert result["API_requests"] == 0 and result["dispatch_started"] is False
    assert (directory / "final/preparation-lineage.json").is_file()
    assert json.loads((directory / "bootstrap.json").read_text(encoding="utf-8"))["scope_semantics"]["consolidated_scope_verified"] is False
    assert all((directory / name).read_bytes() == raw for name, raw in draft.items())
    report = {"status": "passed", "synthetic_engineering_only": True, "financial_accuracy_proven": False,
        "apply_seconds": time.perf_counter() - started,
        "scope_question_counts": [item["question_count"] for item in result["execution_bundles"]],
        "completed_phases": gateway.preparation(preview["preview_id"])["result"]["status"],
        "API_requests": 0, "prepare_source_sha256": hashlib.sha256((ROOT / "scripts/iqs_scan/workbench/dashboard_prepare.py").read_bytes()).hexdigest()}
    (base / "bootstrap-stage-report.json").write_text(json.dumps(report, indent=2), encoding="utf-8")


@pytest.mark.owner_assets
def test_existing_original_issuer_only_scope_retains_its_real_route_anchor(original, monkeypatch):
    gateway, base, config = original
    from datetime import datetime, timezone
    scope_as_of = datetime.now(timezone.utc).isoformat().replace("+00:00", "Z")
    cutoff = scope_as_of[:10]
    seed = r'''
import json,sys
from pathlib import Path
sys.path.insert(0,sys.argv[1])
from stockwiki.paths import WorkspacePaths
from stockwiki.quick_scan_issuer_bootstrap import IssuerScopeBootstrap
service=IssuerScopeBootstrap(WorkspacePaths.from_root(Path(sys.argv[2])))
selection=dict(entity_id=sys.argv[3],scope_as_of=sys.argv[4],authorization_ref=sys.argv[5])
preview=service.preview(**selection)
print(json.dumps(service.apply(**selection,expected_preview_sha256=preview['preview_sha256'])))
'''
    done = subprocess.run([sys.executable, "-B", "-X", "utf8", "-c", seed, str(WIKI),
        config["workspace_root"], ENTITY, scope_as_of, config["prepare"]["authorization_reference"]],
        cwd=base, env=_env(), capture_output=True, timeout=60)
    assert done.returncode == 0, done.stderr.decode("utf-8", "replace")
    subject_key = json.loads(done.stdout)["subject_key"]
    candidate = gateway.bank_preview({"entity_id": ENTITY, "as_of": cutoff, "subject_key": subject_key})
    directory = Path(gateway.options["state_root"]) / "candidates" / candidate["preview_id"]
    activate = r'''
import json,sys
from pathlib import Path
from datetime import datetime,timezone
sys.path.insert(0,sys.argv[1])
from stockwiki.paths import WorkspacePaths
from stockwiki.quick_scan_store import QuickScanStore
from stockwiki.quick_scan_routes import QuickScanRouteStore
from stockwiki.quick_scan_route_validation import IqsRouteValidator
directory=Path(sys.argv[4]);paths=WorkspacePaths.from_root(Path(sys.argv[2]))
routes=QuickScanRouteStore(QuickScanStore(paths),validator=IqsRouteValidator(Path(sys.argv[3]),runs_dir=directory/'validation',release_root=Path(sys.argv[3])))
route=json.loads((directory/'route.json').read_text(encoding='utf-8'))
routes.record_snapshot((directory/'route.json').read_bytes(),(directory/'manifest.json').read_bytes(),subject_key=sys.argv[5],expected_decision_id=route['decision_id'])
routes.set_current(route['decision_id'],subject_key=sys.argv[5],expected_current_decision_id=None,now_utc=datetime.now(timezone.utc).isoformat().replace('+00:00','Z'))
'''
    done = subprocess.run([sys.executable, "-B", "-X", "utf8", "-c", activate, str(WIKI),
        config["workspace_root"], str(ROOT), str(directory), subject_key], cwd=base, env=_env(), capture_output=True, timeout=60)
    assert done.returncode == 0, done.stderr.decode("utf-8", "replace")
    before = tree(base / "owner")
    # The same trusted server instant resolves an already persisted scope;
    # the browser never supplies or rewrites an authority timestamp.
    monkeypatch.setattr("iqs_scan.workbench.dashboard_prepare._now", lambda: scope_as_of)
    selected = gateway.bank_preview({"entity_id": ENTITY, "as_of": cutoff, "scope_selector": "issuer_only"})
    native = json.loads((Path(gateway.options["state_root"]) / "candidates" / selected["preview_id"] / "native.json").read_text(encoding="utf-8"))
    assert selected["can_apply"] and native["binding"]["subject_key"] == subject_key
    assert native["anchor"]["decision_id"] == json.loads((directory / "route.json").read_text(encoding="utf-8"))["decision_id"]
    assert tree(base / "owner") == before


@pytest.mark.owner_assets
@pytest.mark.parametrize("original", ["fresh_today"], indirect=True)
def test_current_owner_time_is_frozen_for_fresh_receipt_and_historical_answer_cutoff(original, monkeypatch):
    gateway, base, config = original
    from datetime import datetime, timezone
    before = tree(base / "owner")
    historical_cutoff = "2020-01-01"
    preview = gateway.bank_preview({"entity_id": ENTITY, "as_of": historical_cutoff, "scope_selector": "issuer_only"})
    assert preview["can_apply"] and preview["bank"]["information_cutoff"] == historical_cutoff
    directory = Path(gateway.options["state_root"]) / "candidates" / preview["preview_id"]
    native = json.loads((directory / "native.json").read_text(encoding="utf-8"))
    stamp = preview["scope_as_of"]
    assert stamp == preview["owner_snapshot_as_of"] == native["scope_as_of"]
    assert stamp == native["bootstrap"]["analysis_subject"]["scope_as_of"]
    assert stamp[:10] == datetime.now(timezone.utc).date().isoformat() and stamp[:10] != historical_cutoff
    assert stamp[11:] != "00:00:00Z"
    receipt = json.loads((base / "issuer-receipt.json").read_text(encoding="utf-8"))
    assert receipt["recorded_at"][:10] == stamp[:10] and receipt["recorded_at"] <= stamp
    assert tree(base / "owner") == before
    real_worker = gateway._worker
    seen = []
    def apply_until_first_route_write(operation, payload):
        if operation == "snapshot":
            seen.append(payload)
            return real_worker(operation, payload)
        # Invoke the actual adapter and original owner bootstrap, then stop
        # before route activation/capture/consent/admission. Never fake ready.
        source = r'''
import json,sys
from pathlib import Path
request=json.load(sys.stdin);config=request['config']
sys.path.insert(0,str(Path(config['iqs_root'])/'scripts'))
import dashboard_prepare as adapter
class StopBeforeRoute(Exception):pass
def stop(config,action,*args,**kwargs):
 assert action=='record'
 raise StopBeforeRoute()
def offline(event,args):
    if event in {'socket.connect','socket.getaddrinfo','socket.sendto'}:raise RuntimeError('test_network_forbidden')
sys.addaudithook(offline)
adapter._route_command=stop
try:adapter._apply(config,request['payload'])
except StopBeforeRoute:print(json.dumps({'stopped_before_route':True}))
else:raise RuntimeError('test_expected_route_boundary_stop')
'''
        done = subprocess.run([sys.executable, "-B", "-X", "utf8", "-c", source],
            input=json.dumps({"config": config, "payload": payload}).encode("utf-8"),
            cwd=base, env=_env(), capture_output=True, timeout=90)
        assert done.returncode == 0, done.stderr.decode("utf-8", "replace")
        assert json.loads(done.stdout)["stopped_before_route"] is True
        raise DashboardPrepareError("test_stopped_before_route", "Synthetic engineering boundary stop", 409)
    monkeypatch.setattr(gateway, "_worker", apply_until_first_route_write)
    with pytest.raises(DashboardPrepareError) as error:
        gateway.apply({key: preview[key] for key in ("preview_id", "preview_token")})
    assert error.value.code == "test_stopped_before_route" and len(seen) == 1
    assert seen[0]["scope_as_of"] == seen[0]["owner_snapshot_as_of"] == stamp
    actual = json.loads((directory / "bootstrap.json").read_text(encoding="utf-8"))
    assert actual["analysis_subject"]["scope_as_of"] == stamp
    assert actual["identity_request_sha256"] == native["bootstrap"]["identity_request_sha256"]
    assert actual["network_calls"] == actual["llm_calls"] == 0
    assert gateway.preparation(preview["preview_id"])["status"] == "partial"
    assert not (directory / "scope-1-entity").exists() and not (directory / "applied.json").exists()


@pytest.mark.owner_assets
def test_kernel_preparation_lock_releases_after_crash_and_stale_file_is_not_authority(original):
    _, _, config = original
    path = _control_path(config)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"0")
    code = "import sys,os;from pathlib import Path;sys.path.insert(0,sys.argv[1]);from dashboard_locks import control_lock\nwith control_lock(Path(sys.argv[2])):os._exit(71)"
    result = subprocess.run([sys.executable, "-B", "-c", code, str(ROOT / "scripts"), str(path)],
                            env=_env(), capture_output=True, timeout=15)
    assert result.returncode == 71 and path.exists()
    with _apply_guard(config, "prepare_" + "a" * 32):
        with pytest.raises(DashboardPrepareError) as error:
            with _apply_guard(config, "prepare_" + "b" * 32):
                pass
        assert error.value.code == "owner_preparation_busy"
    with _apply_guard(config, "prepare_" + "c" * 32):
        pass


def test_native_failure_diagnostics_and_timeout_bounds_do_not_expose_transport_contents(monkeypatch):
    from types import SimpleNamespace
    config = {"stockqa_root": str(QA), "prepare": {"runtime_dir": str(ROOT)}}
    assert _timeouts(config) == (900, 300)
    for worker, native in ((59, 30), (3601, 30), (900, 29), (900, 901), (60, 90), (True, 30)):
        with pytest.raises(DashboardPrepareError, match="timeout"):
            _timeouts({"prepare": {"worker_timeout_seconds": worker, "native_timeout_seconds": native}})
    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired("SECRET_SENTINEL", kwargs["timeout"])
    monkeypatch.setattr(subprocess, "run", timeout)
    with pytest.raises(DashboardPrepareError) as error:
        _native_cli(config, "qa", "src.utils.quick_scan_refresh_admission_cli", ["--native-work-selection", "synthetic"])
    assert error.value.code == "native_preparation_timeout_unknown"
    assert error.value.details["exception_type"] == "TimeoutExpired"
    assert error.value.details["native_selectors"] == ["--native-work-selection"]
    assert error.value.details["timeout_seconds"] == 300 and error.value.details["automatic_retry_allowed"] is False
    assert "SECRET_SENTINEL" not in str(error.value.details)
    monkeypatch.setattr(subprocess, "run", lambda *args, **kwargs: SimpleNamespace(returncode=2,
        stdout=b'{"error_code":"original_guard_rejected","untrusted":"SECRET_SENTINEL"}'))
    with pytest.raises(DashboardPrepareError) as error:
        _native_cli(config, "qa", "src.utils.quick_scan_refresh_admission_cli", ["--native-work-selection", "synthetic"])
    assert error.value.code == "original_guard_rejected" and error.value.details["native_returncode"] == 2
    assert error.value.details["native_error_code"] == "original_guard_rejected"
    assert "SECRET_SENTINEL" not in str(error.value.details)


@pytest.mark.owner_assets
def test_apply_timeout_persists_partial_journal_for_readonly_diagnosis_without_retry(original, monkeypatch):
    gateway, base, _ = original
    preview = gateway.bank_preview({"entity_id": ENTITY, "as_of": "2026-10-25"})
    original_worker = gateway._worker
    calls = []
    def timed(operation, payload):
        if operation != "apply":
            return original_worker(operation, payload)
        calls.append(operation)
        raise DashboardPrepareError("native_preparation_timeout_unknown", "Original native stage timed out", 504,
            {"native_module": "synthetic-stage", "exception_type": "TimeoutExpired", "timeout_seconds": 300,
             "outcome_unknown": True, "automatic_retry_allowed": False})
    monkeypatch.setattr(gateway, "_worker", timed)
    selection = {key: preview[key] for key in ("preview_id", "preview_token")}
    with pytest.raises(DashboardPrepareError) as error:
        gateway.apply(selection)
    assert error.value.code == "native_preparation_timeout_unknown"
    status = gateway.preparation(preview["preview_id"])
    assert status["status"] == "partial" and status["last_error"]["details"]["native_module"] == "synthetic-stage"
    before = tree(base)
    with pytest.raises(DashboardPrepareError) as error:
        gateway.apply(selection)
    assert error.value.code == "preparation_partial" and calls == ["apply"]
    assert tree(base) == before


@pytest.mark.owner_assets
def test_advanced_original_owner_dialect_is_a_preapply_gap_without_touching_original_work(original):
    gateway, base, _ = original
    policy_file = base / "owner/config/quick_scan_refresh.json"
    policy = json.loads(policy_file.read_text(encoding="utf-8"))
    assert not gateway._execution_gaps()
    data = tree(base / "owner/data")
    ledger = hashlib.sha256((base / "work.sqlite").read_bytes()).hexdigest()
    for dialect in ("1.2.0", "1.3.0", "1.4.0", "1.5.0"):
        policy["protocol"] = "stockwiki.refresh_owner_policy/" + dialect
        policy_file.write_text(json.dumps(policy), encoding="utf-8")
        expected = "recovery_policy_refs_required" if dialect in {"1.2.0", "1.3.0"} else "native_prepare_owner_dialect_not_supported"
        assert expected in gateway._execution_gaps()
    assert tree(base / "owner/data") == data
    assert hashlib.sha256((base / "work.sqlite").read_bytes()).hexdigest() == ledger


@pytest.mark.owner_assets
def test_unapplied_legacy_local_candidate_requires_new_preview_without_rebuilding_authority(original):
    gateway, base, _ = original
    preview = gateway.bank_preview({"entity_id": ENTITY, "as_of": "2026-10-25"})
    directory = Path(gateway.options["state_root"]) / "candidates" / preview["preview_id"]
    # Reconstruct only the older LOCAL UI candidate representation. This is
    # not a StockWiki receipt, confirmation, golden or admitted work record.
    native_file = directory / "native.json"
    native = json.loads(native_file.read_text(encoding="utf-8"))
    native.pop("owner_snapshot_as_of"); native.pop("scope_as_of")
    native_file.write_text(json.dumps(native), encoding="utf-8")
    record = json.loads((directory / "preview.json").read_text(encoding="utf-8"))
    record.pop("owner_snapshot_as_of"); record.pop("scope_as_of")
    record["files"]["native.json"] = hashlib.sha256(native_file.read_bytes()).hexdigest()
    record["snapshot_sha256"] = _snapshot_sha(native)
    record["preview_token"] = _sha({key: value for key, value in record.items() if key != "preview_token"})
    (directory / "preview.json").write_text(json.dumps(record), encoding="utf-8")
    before = tree(base / "owner")
    # Non-bootstrap legacy candidate without owner_snapshot_as_of stays selectable.
    validated = gateway.validate_selection({key: record[key] for key in ("preview_id", "preview_token")})
    assert validated["valid"] is True and tree(base / "owner") == before
    # Issuer-only bootstrap candidate missing scope_as_of is rejected before apply starts.
    record["selection"] = {**record["selection"], "scope_selector": "issuer_only"}
    record["preview_token"] = _sha({key: value for key, value in record.items() if key != "preview_token"})
    (directory / "preview.json").write_text(json.dumps(record), encoding="utf-8")
    with pytest.raises(DashboardPrepareError) as error:
        gateway.validate_selection({key: record[key] for key in ("preview_id", "preview_token")})
    assert error.value.code == "preview_stale"
    with pytest.raises(DashboardPrepareError) as error:
        gateway.apply({key: record[key] for key in ("preview_id", "preview_token")})
    assert error.value.code == "preview_stale"
    assert not (directory / "apply-started.json").exists() and tree(base / "owner") == before


@pytest.mark.parametrize('change', [None, 'volatile_anchor', 'missing_owner_time', 'identity', 'input', 'token', 'config', 'partial'])
def test_old_local_preview_uses_current_inputs_and_owner_not_an_arbitrary_hour(tmp_path, monkeypatch, change):
    from iqs_scan.workbench import dashboard_prepare
    config = {'iqs_root': str(tmp_path), 'stockwiki_root': str(tmp_path), 'workspace_root': str(tmp_path)}
    gateway = PrepareGateway(config)
    monkeypatch.setattr(dashboard_prepare, '_owner_prepare', lambda *args, **kwargs: {
        'path':str(tmp_path/'config/quick_scan_refresh.json'),'sha256':None,'policy':None})
    preview_id = 'prepare_' + 'a' * 32
    directory = gateway._deployment() / 'candidates' / preview_id
    directory.mkdir(parents=True)
    native = {
        'owner_snapshot_as_of': '2026-10-01T00:00:00Z',
        'identity': {'payload': {'entity_id': 'ENT_TEST', 'identity_revision': 1}},
        'binding': {'entity_id': 'ENT_TEST', 'subject_key': 'ASJ@1', 'perimeter_sha256': 'a' * 64, 'identity_revision': 1},
        'selected_listing': {'security_id': 'SEC_TEST'},
        'anchor': {'decision_id': 'route_old'},
    }
    if change == 'missing_owner_time':
        native.pop('owner_snapshot_as_of')
    _new(directory / 'native.json', native)
    record = {'preview_id': preview_id, 'selection': {}, 'can_prepare': True, 'gaps': [],
              'expires_at': '2026-10-01T01:00:00Z', 'bank': {'entity_id': 'ENT_TEST', 'information_cutoff': '2026-10-01'},
              'snapshot_sha256': _snapshot_sha(native), 'config_sha256': gateway._configuration_binding({}),
              'files': {'native.json': hashlib.sha256((directory / 'native.json').read_bytes()).hexdigest()}}
    record['preview_token'] = _sha(record)
    _new(directory / 'preview.json', record)
    calls = []
    def worker(operation, payload):
        calls.append(operation)
        if operation == 'snapshot':
            if change == 'identity':
                changed = copy.deepcopy(native)
                changed['binding']['identity_revision'] = 2
                return changed
            if change == 'volatile_anchor':
                return {**native, 'anchor': {'decision_id': 'route_newer'}, 'extra_meta': True}
            return native
        assert operation == 'apply'
        return {'status': 'prepared', 'API_requests': 0}
    monkeypatch.setattr(gateway, '_worker', worker)  # Original owner process boundary only.
    payload = {'preview_id': preview_id, 'preview_token': record['preview_token']}
    if change == 'input':
        (directory / 'native.json').write_text('{}', encoding='utf8')
    elif change == 'token':
        payload['preview_token'] = 'wrong'
    elif change == 'config':
        gateway.config['stockwiki_python'] = 'changed-python'
    elif change == 'partial':
        _new(directory / 'apply-started.json', {'started_at': '2026-10-01T00:01:00Z'})
    if change in (None, 'volatile_anchor', 'missing_owner_time'):
        result = gateway.apply(payload)
        assert result['status'] == 'prepared' and calls == ['snapshot', 'apply']
        assert gateway.apply(payload)['replayed'] is True and calls == ['snapshot', 'apply']
    else:
        with pytest.raises(DashboardPrepareError) as error:
            gateway.apply(payload)
        assert error.value.code == ('preparation_partial' if change == 'partial' else 'preview_stale')
        assert calls == (['snapshot'] if change == 'identity' else [])
        if change != 'partial':
            assert not (directory / 'apply-started.json').exists()


@pytest.mark.parametrize('clock',['information_as_of','successful_scan'])
def test_cached_scope_retains_owner_scan_clock_without_inventing_fact_dates(clock):
    from iqs_scan.workbench.dashboard_prepare import _cached_scope_result
    ref={'entity_id':ENTITY,'scope':'entity','scope_id':ENTITY}
    state={'quote':{'max_cost_micros':0,'max_http_requests':0},'items':[
        {'question_id':'DUPONT_02','subject_ref':ref,'decision':'reuse','reuse_observation_id':'obs_original'}]}
    before=copy.deepcopy(state)
    result=_cached_scope_result(state,[{'id':'DUPONT_02'}],ref,cache_clock=clock)
    assert result.get('cache_clock','information_as_of')==clock and state==before
    if clock=='information_as_of':assert 'cache_clock' not in result
    assert result['items']==[{'question_id':'DUPONT_02','observation_id':'obs_original'}]
    assert 'information_as_of' not in result['items'][0]


@pytest.mark.owner_assets
def test_cache_preview_exposes_existing_results_without_an_apply_or_job(original,monkeypatch):
    gateway,base,_=original
    cached={'status':'cached','cached_question_count':1,'cached_scopes':[{
        'subject_ref':{'entity_id':ENTITY,'scope':'entity','scope_id':ENTITY},
        'question_count':1,'items':[{'question_id':'DUPONT_02','observation_id':'obs_existing'}]}],
        'execution_bundles':[],'API_requests':0,'owner_state_changed':False}
    worker=gateway._worker
    def read(operation,payload):
        if operation=='cache_preview':return copy.deepcopy(cached)
        assert operation!='apply'
        return worker(operation,payload)
    monkeypatch.setattr(gateway,'_worker',read)
    owner_before=tree(base/'owner/data')
    preview=gateway.bank_preview({'entity_id':ENTITY,'as_of':'2026-10-25','question_ids':['DUPONT_02']})
    assert preview['cache_only_available'] is True
    assert preview.get('cached_result')==cached
    assert preview['API_requests']==0 and tree(base/'owner/data')==owner_before
    directory=Path(gateway.options['state_root'])/'candidates'/preview['preview_id']
    assert not (directory/'apply-started.json').exists()


@pytest.mark.owner_assets
def test_i4_fresh_reuse_expiry_refresh_and_readonly_history_do_not_extend_cache(original, monkeypatch):
    """Drive one isolated owner question through warm reuse and expiry.

    The test uses the existing synthetic runner completion helper: the native
    ledger, sealing, acknowledgement, and StockWiki observation import are
    real, while no model/network request is made. External CLI processes run
    from this test's temporary directory so their relative logs never touch
    the sibling source checkout.
    """
    from datetime import datetime, timedelta, timezone

    from src.utils.quick_scan_work_store import QuickScanWorkStore
    from stockwiki.paths import WorkspacePaths
    from stockwiki.quick_scan_observations import QuickScanObservationStore
    from test_dashboard_unusable_recovery import _deliver, _synthetic_response

    from iqs_scan.workbench import dashboard_prepare as prepare

    gateway, base, config = original
    start = datetime.now(timezone.utc).replace(microsecond=0)
    clock = [start]
    monkeypatch.setattr(prepare, "_now", lambda: clock[0].isoformat().replace("+00:00", "Z"))

    # The owner and executor are separate real CLI processes. Give only those
    # isolated children the same controllable clock as IQS, so an exact TTL
    # boundary is tested without future-request refusals or time-inconsistent
    # synthetic receipts. The shim and every child cwd live under this fixture.
    clock_shim = base / "clock-shim"
    clock_shim.mkdir()
    (clock_shim / "sitecustomize.py").write_text(
        "import datetime as _datetime, os, subprocess\n"
        "_real_datetime = _datetime.datetime\n"
        "class _FrozenDateTime(_real_datetime):\n"
        "    @classmethod\n"
        "    def now(cls, tz=None):\n"
        "        raw = os.environ.get('IQS_TEST_CLOCK')\n"
        "        if not raw:\n"
        "            return super().now(tz)\n"
        "        value = _real_datetime.fromisoformat(raw.replace('Z', '+00:00'))\n"
        "        return value.astimezone(tz) if tz is not None else value.replace(tzinfo=None)\n"
        "_datetime.datetime = _FrozenDateTime\n"
        "_real_run = subprocess.run\n"
        "def _clocked_run(*args, **kwargs):\n"
        "    env = dict(kwargs.get('env') or os.environ)\n"
        "    existing = env.get('PYTHONPATH', '')\n"
        "    shim = os.path.dirname(__file__)\n"
        "    env['PYTHONPATH'] = os.pathsep.join(x for x in (shim, existing) if x)\n"
        "    env['IQS_TEST_CLOCK'] = os.environ.get('IQS_TEST_CLOCK', '')\n"
        "    kwargs['env'] = env\n"
        "    return _real_run(*args, **kwargs)\n"
        "subprocess.run = _clocked_run\n",
        encoding="utf-8",
    )

    from stockwiki import quick_scan_observations as owner_observations
    from stockwiki import quick_scan_subject_dispatch as owner_dispatch

    class FrozenOwnerDateTime(datetime):
        @classmethod
        def now(cls, tz=None):
            return clock[0].astimezone(tz) if tz is not None else clock[0].replace(tzinfo=None)

    monkeypatch.setattr(owner_observations, "datetime", FrozenOwnerDateTime)
    monkeypatch.setattr(owner_dispatch, "datetime", FrozenOwnerDateTime)
    monkeypatch.setattr(prepare, "datetime", FrozenOwnerDateTime)

    # All writable owner/runtime state is inside the existing temporary fixture.
    owner_policy_path = base / "owner" / "config" / "quick_scan_refresh.json"
    owner_policy = json.loads(owner_policy_path.read_bytes())
    owner_policy["cache_clock"] = "successful_scan"
    owner_policy_path.write_text(json.dumps(owner_policy), encoding="utf-8")

    real_run = subprocess.run
    cli_cwds = {}

    def run_from_owned_cwd(command, *args, **kwargs):
        raw_cwd = kwargs.get("cwd")
        if raw_cwd is not None:
            external_root = Path(raw_cwd).resolve()
            env = dict(kwargs.get("env") or os.environ)
            existing = env.get("PYTHONPATH")
            if external_root in {WIKI.resolve(), QA.resolve()}:
                name = "stockwiki" if external_root == WIKI.resolve() else "stockqa"
                safe_cwd = base / "cli-cwd" / name
                safe_cwd.mkdir(parents=True, exist_ok=True)
                env["PYTHONPATH"] = os.pathsep.join(
                    value for value in (str(clock_shim), str(external_root), existing) if value
                )
                kwargs["cwd"] = safe_cwd
                cli_cwds[name] = safe_cwd
            elif external_root == base or base in external_root.parents:
                env["PYTHONPATH"] = os.pathsep.join(
                    value for value in (str(clock_shim), existing) if value
                )
            else:
                return real_run(command, *args, **kwargs)
            env["IQS_TEST_CLOCK"] = clock[0].isoformat().replace("+00:00", "Z")
            kwargs["env"] = env
        return real_run(command, *args, **kwargs)

    monkeypatch.setattr(subprocess, "run", run_from_owned_cwd)

    # Keep the public gateway methods and real owner CLIs, but execute the
    # small IQS worker operation in-process so the test can relocate only the
    # child CLI working directories away from the external source checkouts.
    def worker(operation, payload):
        if operation == "snapshot":
            return prepare._snapshot(config, payload)
        if operation == "cache_preview":
            return prepare._cache_preview(config, payload)
        if operation == "bank_reuse":
            return prepare._reusable_bank(config, payload)
        if operation == "apply":
            return prepare._apply(config, payload)
        raise AssertionError(f"unexpected IQS worker operation: {operation}")

    monkeypatch.setattr(gateway, "_worker", worker)
    selection = {"entity_id": ENTITY, "as_of": start.date().isoformat(), "question_ids": ["IQS_01"]}

    first = gateway.bank_preview(selection)
    assert first["can_apply"] is True
    initial = gateway.apply({key: first[key] for key in ("preview_id", "preview_token")})
    initial_bundle = next(
        row["execution_bundle"]
        for row in initial["execution_bundles"]
        if row["execution_bundle"]["scope"] == "entity"
    )
    Path(base / "frozen-manifest.json").write_bytes(Path(initial_bundle["manifest"]).read_bytes())
    work_store = QuickScanWorkStore(base / "work.sqlite", clock=lambda: clock[0].timestamp())
    work_id, authority, routes, paths = _synthetic_response(work_store, initial_bundle, "IQS_01")
    _deliver(work_store, work_id, authority, routes, paths, base)

    observations = QuickScanObservationStore(WorkspacePaths.from_root(base / "owner"))
    original_rows = observations.observations_for_entity(ENTITY)
    assert len(original_rows) == 1
    old_observation_id = original_rows[0]["observation_id"]
    source_db = observations.database_path
    before_fresh = source_db.read_bytes()

    warm = gateway.bank_preview(selection)
    assert warm["cache_only_available"] is True
    assert warm["cached_result"]["status"] == "cached"
    assert warm["API_requests"] == 0 and warm["dispatch_started"] is False
    assert source_db.read_bytes() == before_fresh

    # The UI's explicit apply action must also take the cached branch. A
    # preview hit alone does not prove the user-facing apply path avoids a
    # second admission or execution.
    before_warm_apply_work = (base / "work.sqlite").read_bytes()
    before_warm_apply_admission = tree(base / "admission-runs")
    before_warm_apply_inputs = tree(base / "inputs")
    warm_apply = gateway.apply({key: warm[key] for key in ("preview_id", "preview_token")})
    assert warm_apply["status"] == "cached"
    assert warm_apply["execution_bundles"] == []
    assert warm_apply["API_requests"] == 0 and warm_apply["dispatch_started"] is False
    assert warm_apply["owner_state_changed"] is False
    reused = [
        item["observation_id"]
        for scope in warm_apply["cached_scopes"]
        for item in scope["items"]
        if item["question_id"] == "IQS_01"
    ]
    assert reused == [old_observation_id]
    assert source_db.read_bytes() == before_fresh
    assert (base / "work.sqlite").read_bytes() == before_warm_apply_work
    assert tree(base / "admission-runs") == before_warm_apply_admission
    assert tree(base / "inputs") == before_warm_apply_inputs

    # At the exact successful-scan TTL boundary the old result is stale and a
    # normal, user-selected refresh may register one successor work item.
    clock[0] = start + timedelta(hours=24)
    expired = gateway.bank_preview(selection)
    assert expired["cache_only_available"] is False
    refreshed = gateway.apply({key: expired[key] for key in ("preview_id", "preview_token")})
    refreshed_row = next(
        row for row in refreshed["execution_bundles"]
        if row["execution_bundle"]["scope"] == "entity"
    )
    refreshed_bundle = refreshed_row["execution_bundle"]
    registrations = refreshed_row["admission"]["registration"]["items"]
    assert len(registrations) == 1 and registrations[0]["question_id"] == "IQS_01"
    new_id, authority, routes, paths = _synthetic_response(work_store, refreshed_bundle, "IQS_01")
    _deliver(work_store, new_id, authority, routes, paths, base)

    # Public owner history is the exported observation view. Reads must leave
    # the source observation database byte-identical and return both versions.
    request = {"protocol": "stockwiki.quick_scan_dashboard_request/1.0.0",
               "operation": "history", "payload": {"entity_id": ENTITY}}
    command = [sys.executable, "-B", "-X", "utf8", "-m", "stockwiki.quick_scan_dashboard_cli",
               "--root", str(base / "owner"), "--universe-id", "TEST",
               "--workspace-kind", "isolated_test"]
    env = dict(_env(), PYTHONPATH=os.pathsep.join((str(clock_shim), str(WIKI))))
    env["IQS_TEST_CLOCK"] = clock[0].isoformat().replace("+00:00", "Z")
    before_history = source_db.read_bytes()
    history_process = real_run(command, input=json.dumps(request).encode("utf-8"),
                               capture_output=True, cwd=cli_cwds["stockwiki"], env=env, timeout=60)
    assert history_process.returncode == 0, history_process.stderr.decode("utf-8", "replace")
    history = json.loads(history_process.stdout)["result"]
    assert history["count"] == 2
    assert {row["observation_id"] for row in history["observations"]} == {
        old_observation_id, observations.observations_for_entity(ENTITY)[-1]["observation_id"]
    }
    after_history = source_db.read_bytes()
    assert after_history == before_history

    # A read/export at the next exact boundary cannot renew the refreshed row.
    clock[0] = start + timedelta(hours=48)
    stale_again = gateway.bank_preview(selection)
    assert stale_again["cache_only_available"] is False
    assert source_db.read_bytes() == after_history


@pytest.mark.parametrize('clock',[None,'successful_scan'])
def test_readonly_cache_preview_preserves_native_dates_and_binds_selected_scope(tmp_path, monkeypatch, clock):
    from iqs_scan.workbench import dashboard_prepare as prepare
    ref = {'entity_id':ENTITY,'primary_issuer_id':ENTITY,'scope':'entity','scope_id':ENTITY,'perimeter_sha256':'a'*64,
           'analysis_subject_id':'ASJ_TEST','analysis_subject_revision':1}
    field = {'field_id':'DUPONT_02','decision':'reuse','reuse_observation_id':'obs_original',
        'information_as_of':'2025-12-31','cache_started_at':'2026-11-01T12:00:00Z',
        'cache_valid_until':'2026-11-02T12:00:00Z'}
    ledger = str(tmp_path/'never-opened.sqlite')
    snapshot = {'manifest_raw_sha256':'a'*64,'manifest_raw':'{}','route_raw':'{}'}
    binding = {'entity_id':ENTITY,'subject_key':'subject@1','perimeter_sha256':'a'*64,'identity_revision':1,
               'analysis_subject_id':'ASJ_TEST','analysis_subject_revision':1}
    questions = [{'id':'DUPONT_02','scope':'entity'}]
    def owner(config, operation, payload):
        assert operation == 'cache_plan' and payload['binding'] == binding and payload['questions'] == questions
        return {'snapshot':snapshot, 'work_store':ledger,'cache_clock':clock,
            'rows':[{'question_id':'DUPONT_02','subject_ref':ref,'field':field}]}
    def qa(config, request, **kwargs):
        assert kwargs == {'ledger':ledger} and request['scope_bindings'] == {'DUPONT_02':{'scope':'entity','scope_id':ENTITY}}
        return []
    monkeypatch.setattr(prepare, '_owner_prepare', owner)
    monkeypatch.setattr(prepare, '_equivalent_frozen_bank', lambda *a:None)
    monkeypatch.setattr(prepare, '_read_continuation_bank', qa)
    config = {'workspace_root':str(tmp_path),'iqs_root':str(ROOT),'stockqa_root':str(QA)}
    payload = {'native':{'binding':binding,'selected_listing':{'security_id':'SEC_original'}},
        'manifest':{'questions':questions},'route':{'as_of':'2026-11-01'},'question_ids':['DUPONT_02']}
    result = prepare._cache_preview(config,payload)
    assert result.get('cache_clock','information_as_of') == (clock or 'information_as_of')
    item = result['cached_scopes'][0]['items'][0]
    if clock=='successful_scan':
        assert item['information_as_of']=='2025-12-31'
        assert item['cache_started_at']=='2026-11-01T12:00:00Z'
        assert item['cache_valid_until']=='2026-11-02T12:00:00Z'
    else:
        assert 'cache_clock' not in result and set(item)=={'question_id','observation_id'}
    assert result['execution_bundles']==[] and result['API_requests']==0
    assert not (tmp_path/'never-opened.sqlite').exists()
    ref['entity_id'] = 'ENT_FOREIGN'
    with pytest.raises(DashboardPrepareError, match='different question or scope'):
        prepare._cache_preview(config,payload)


def test_g13_delisted_entity_unregistered_profile_and_cache_update_reconcile(tmp_path, monkeypatch):
    import shutil

    from iqs_scan.workbench import dashboard_prepare as prepare

    iqs_copy = tmp_path / 'iqs'
    shutil.copytree(ROOT / 'questions', iqs_copy / 'questions')
    shutil.copytree(ROOT / 'schemas', iqs_copy / 'schemas')
    config = {
        'iqs_root': str(iqs_copy),
        'stockwiki_root': str(tmp_path),
        'stockqa_root': str(tmp_path),
        'workspace_root': str(tmp_path),
        'prepare': {
            'state_root': str(iqs_copy / 'prepare-state'),
            'admission_config': str(tmp_path / 'admission.json'),
            'runtime_dir': str(tmp_path / 'runtime'),
            'producer': {'component_version': '1.0.0', 'build_id': 'test'},
        },
    }
    (tmp_path / 'main_with_llm.py').write_text('# stub\n', encoding='utf-8')
    (tmp_path / 'admission.json').write_text('{}', encoding='utf-8')
    (tmp_path / 'runtime').mkdir()
    (tmp_path / 'runtime' / 'llm_apis.json').write_text('{}', encoding='utf-8')

    gateway = PrepareGateway(config)
    monkeypatch.setattr(prepare, '_owner_prepare', lambda *args, **kwargs: {
        'path': str(tmp_path / 'config/quick_scan_refresh.json'),
        'sha256': None,
        'policy': None,
    })

    binding = {
        'entity_id': ENTITY,
        'subject_key': 'ASJ_PRIVATE@1',
        'perimeter_sha256': 'a' * 64,
        'identity_revision': 1,
        'route_identity_ref': 'stockwiki.identity-export-g2b:' + 'b' * 64,
        'subject': {'scope_kind': 'standalone_issuer'},
    }
    delisted_native = {
        'identity': {
            'payload': {
                'entity_id': ENTITY,
                'canonical_name': 'Private Delisted Corp',
                'identity_state': 'verified',
                'identity_revision': 1,
                'listings': [],
            }
        },
        'subjects': [],
        'binding': binding,
        'anchor': None,
        'subject_gap': None,
        'bootstrap': None,
        'owner_snapshot_as_of': '2026-10-25T00:00:00Z',
        'scope_as_of': None,
        'selected_listing': None,
        'listing_binding': None,
    }

    worker_calls = []

    def fake_worker(operation, payload):
        worker_calls.append(operation)
        if operation == 'snapshot':
            snap = copy.deepcopy(delisted_native)
            snap['owner_snapshot_as_of'] = payload['owner_snapshot_as_of']
            if worker_calls.count('snapshot') > 1:
                # Simulate a single-question cache update between preview and apply.
                snap['observation_sequence'] = 42
                snap['cached_observations'] = [{'question_id': 'IQS_01', 'observation_id': 'obs_' + '1' * 64}]
            return snap
        if operation == 'cache_preview':
            return None
        if operation == 'bank_reuse':
            return None
        if operation == 'apply':
            return {'status': 'prepared', 'API_requests': 0}
        raise AssertionError(f'unexpected operation: {operation}')

    monkeypatch.setattr(gateway, '_worker', fake_worker)

    # Preview succeeds for a delisted/private company with no active listing and unregistered profile_id.
    preview = gateway.bank_preview({
        'entity_id': ENTITY,
        'as_of': '2026-10-25',
        'profile_id': 'unregistered_custom_profile',
    })
    warning_codes = {w['code'] for w in preview['warnings']}
    assert 'routing_profile_fallback_common' in warning_codes
    assert 'no_active_listing_entity_scope_only' in warning_codes
    assert preview['selected_security'] is None
    assert preview['execution_question_count'] > 0
    # Security-scoped questions are explicitly marked not_applicable and excluded from execution.
    na_ids = {item['question_id'] for item in preview['not_applicable_questions']}
    assert not (na_ids & set(preview['execution_question_ids']))

    # Apply succeeds cleanly even after a single-question cache update (no preview_stale!).
    # Mark preview as can_prepare=True (bypassing external stockwiki owner policy fixture) to exercise apply().
    preview_file = Path(config['prepare']['state_root']) / 'candidates' / preview['preview_id'] / 'preview.json'
    saved = json.loads(preview_file.read_text(encoding='utf-8'))
    saved['gaps'] = []
    saved['blocked_reasons'] = []
    saved['can_prepare'] = True
    saved['can_apply'] = True
    saved['preview_token'] = _sha({k: v for k, v in saved.items() if k != 'preview_token'})
    preview_file.write_text(json.dumps(saved), encoding='utf-8')

    applied = gateway.apply({'preview_id': saved['preview_id'], 'preview_token': saved['preview_token']})
    assert applied['status'] == 'prepared'


def test_apply_records_current_bank_when_reused_frozen_snapshot_is_missing(tmp_path, monkeypatch):
    from iqs_scan.workbench import dashboard_prepare as prepare

    work_store = tmp_path / 'work.sqlite'
    budget_policy = tmp_path / 'budget.json'
    work_store.write_bytes(b'')
    budget_policy.write_text('{}', encoding='utf-8')
    admission = {
        'stockwiki_code_root': str(tmp_path),
        'stockwiki_workspace_root': str(tmp_path),
        'iqs_code_root': str(tmp_path),
        'iqs_release_root': str(tmp_path),
        'work_store': str(work_store),
        'budget_policy_file': str(budget_policy),
    }
    admission_path = tmp_path / 'admission.json'
    admission_path.write_text(json.dumps(admission), encoding='utf-8')
    cand = tmp_path / 'candidate'
    cand.mkdir()
    binding = {
        'entity_id': ENTITY,
        'subject_key': 'ASJ_TEST@1',
        'perimeter_sha256': 'a' * 64,
        'identity_revision': 1,
    }
    route = {'decision_id': 'route_' + '1' * 64, 'as_of': '2026-10-25'}
    manifest = {
        'template_version': '3.1.0',
        'questions': [{'id': 'IQS_01', 'scope': 'entity'}],
    }
    native = {'binding': binding, 'anchor': None, 'selected_listing': None, 'listing_binding': None}
    record = {
        'preview_id': 'prepare_' + 'b' * 32,
        'execution_question_ids': ['IQS_01'],
        'execution_question_count': 1,
        'bank': {'entity_id': ENTITY, 'company': 'Test Corp', 'question_count': 1},
        'bank_reuse': {'decision_id': route['decision_id'], 'manifest_raw_sha256': '2' * 64},
        'recovery_subset': None,
    }
    _new(cand / 'preview.json', record)
    _new(cand / 'native.json', native)
    _new(cand / 'manifest.json', manifest)
    _new(cand / 'route.json', route)
    _new(cand / 'identity.json', {'payload': {'entity_id': ENTITY}})

    recorded_actions = []

    class _StopAfterRecord(Exception):
        pass

    def fake_owner_prepare(cfg, op, payload, **kwargs):
        if op == 'policy':
            return {
                'policy': {
                    'protocol': 'stockwiki.refresh_owner_policy/1.0.0',
                    'ttl_hours': 24,
                    'provider': 'synthetic',
                    'qa': {
                        'work_store': str(work_store),
                        'budget_policy_file': str(budget_policy),
                    },
                }
            }
        if op == 'frozen_snapshot':
            # Snapshot missing on owner -> must NOT raise 409 existing_work_snapshot_required;
            # must fall through and call _route_command('record', ...).
            return None
        raise AssertionError(f'unexpected owner op: {op}')

    def fake_route_command(cfg, action, subject_key, arguments, *, release_root):
        recorded_actions.append((action, subject_key))
        if action == 'activate':
            raise _StopAfterRecord()
        return {}

    monkeypatch.setattr(prepare, '_cache_preview', lambda *a, **kw: None)
    monkeypatch.setattr(prepare, '_owner_prepare', fake_owner_prepare)
    monkeypatch.setattr(prepare, '_route_command', fake_route_command)

    config = {
        'stockwiki_root': str(tmp_path),
        'workspace_root': str(tmp_path),
        'iqs_root': str(tmp_path),
        'iqs_release_root': str(tmp_path),
        'prepare': {
            'admission_config': str(admission_path),
            'producer': {'component_version': '1.0.0', 'build_id': 'test'},
        },
    }
    with pytest.raises(_StopAfterRecord):
        prepare._apply(config, {'directory': str(cand)})
    assert recorded_actions == [('record', 'ASJ_TEST@1'), ('activate', 'ASJ_TEST@1')]


def test_validated_selection_rejects_tampered_preview_json_and_path_traversal(tmp_path, monkeypatch):
    from iqs_scan.workbench import dashboard_prepare as prepare

    config = {'iqs_root': str(tmp_path), 'stockwiki_root': str(tmp_path), 'workspace_root': str(tmp_path)}
    gateway = PrepareGateway(config)
    monkeypatch.setattr(prepare, '_owner_prepare', lambda *a, **kw: {
        'path': str(tmp_path / 'config/quick_scan_refresh.json'), 'sha256': None, 'policy': None})
    preview_id = 'prepare_' + 'c' * 32
    directory = gateway._deployment() / 'candidates' / preview_id
    directory.mkdir(parents=True)
    native = {
        'owner_snapshot_as_of': '2026-10-01T00:00:00Z',
        'identity': {'payload': {'entity_id': ENTITY, 'identity_revision': 1, 'identity_state': 'active'}},
        'binding': {'entity_id': ENTITY, 'subject_key': 'ASJ@1', 'perimeter_sha256': 'a' * 64, 'identity_revision': 1},
    }
    _new(directory / 'native.json', native)
    base_record = {
        'preview_id': preview_id,
        'selection': {},
        'can_prepare': False,
        'gaps': ['missing_prereq'],
        'bank': {'entity_id': ENTITY, 'information_cutoff': '2026-10-01'},
        'config_sha256': gateway._configuration_binding({}),
        'files': {'native.json': hashlib.sha256((directory / 'native.json').read_bytes()).hexdigest()},
    }
    base_record['preview_token'] = _sha(base_record)
    # Tamper preview.json (flip can_prepare=True without changing preview_token) -> must fail 409 preview_stale.
    tampered = {**base_record, 'can_prepare': True}
    (directory / 'preview.json').write_text(json.dumps(tampered), encoding='utf-8')
    with pytest.raises(DashboardPrepareError) as err:
        gateway.validate_selection({'preview_id': preview_id, 'preview_token': base_record['preview_token']})
    assert err.value.code == 'preview_stale'

    # Path traversal in record["files"] even with matching preview_token and sha256 -> must fail 409 preview_stale.
    outside = directory.parent / 'outside.txt'
    outside.write_text('escape', encoding='utf-8')
    traversal_record = {
        **base_record,
        'can_prepare': True,
        'files': {
            'native.json': hashlib.sha256((directory / 'native.json').read_bytes()).hexdigest(),
            '../outside.txt': hashlib.sha256(outside.read_bytes()).hexdigest(),
        },
    }
    traversal_record.pop('preview_token')
    traversal_record['preview_token'] = _sha(traversal_record)
    (directory / 'preview.json').write_text(json.dumps(traversal_record), encoding='utf-8')
    with pytest.raises(DashboardPrepareError) as err:
        gateway.validate_selection({'preview_id': preview_id, 'preview_token': traversal_record['preview_token']})
    assert err.value.code == 'preview_stale'


def test_subject_binding_matches_enforces_all_identity_listing_and_bootstrap_fields():
    base = {
        'identity': {'payload': {'entity_id': ENTITY, 'identity_revision': 1, 'identity_state': 'active'}},
        'binding': {
            'entity_id': ENTITY, 'subject_key': 'ASJ@1', 'analysis_subject_id': 'ASJ_1',
            'analysis_subject_revision': 1, 'perimeter_sha256': 'a' * 64,
            'identity_revision': 1, 'route_identity_ref': 'ref_1',
        },
        'selected_listing': {'security_id': 'SEC_1', 'listing_id': 'LST_1', 'listing_status': 'active'},
        'listing_binding': {'entity_id': ENTITY, 'identity_revision': 1, 'listing_id': 'LST_1', 'security_id': 'SEC_1'},
        'bootstrap': {'subject_key': 'ASJ@1', 'preview_sha256': 'b' * 64},
        'anchor': {'decision_id': 'route_old'},
    }
    assert PrepareGateway._subject_binding_matches(base, {**base, 'anchor': {'decision_id': 'route_new'}})
    assert not PrepareGateway._subject_binding_matches(base, 'not-a-dict')
    assert not PrepareGateway._subject_binding_matches(base, {**base, 'identity': {'payload': 'bad'}})
    assert not PrepareGateway._subject_binding_matches(
        base, {**base, 'identity': {'payload': {'entity_id': '  ', 'identity_revision': 1, 'identity_state': 'active'}}}
    )
    mutations = [
        lambda d: d['identity']['payload'].__setitem__('identity_state', 'delisted'),
        lambda d: d['binding'].__setitem__('analysis_subject_id', 'ASJ_2'),
        lambda d: d['binding'].__setitem__('analysis_subject_revision', 2),
        lambda d: d['binding'].__setitem__('route_identity_ref', 'ref_2'),
        lambda d: d['selected_listing'].__setitem__('listing_id', 'LST_2'),
        lambda d: d['selected_listing'].__setitem__('listing_status', 'suspended'),
        lambda d: d['listing_binding'].__setitem__('listing_id', 'LST_2'),
        lambda d: d['bootstrap'].__setitem__('preview_sha256', 'c' * 64),
    ]
    for mutate in mutations:
        altered = copy.deepcopy(base)
        mutate(altered)
        assert not PrepareGateway._subject_binding_matches(base, altered)


def test_apply_passes_live_moved_anchor_into_real_apply_activate(tmp_path, monkeypatch):
    from iqs_scan.workbench import dashboard_prepare as prepare

    work_store = tmp_path / 'work.sqlite'
    budget_policy = tmp_path / 'budget.json'
    work_store.write_bytes(b'')
    budget_policy.write_text('{}', encoding='utf-8')
    admission = {
        'stockwiki_code_root': str(tmp_path),
        'stockwiki_workspace_root': str(tmp_path),
        'iqs_code_root': str(tmp_path),
        'iqs_release_root': str(tmp_path),
        'work_store': str(work_store),
        'budget_policy_file': str(budget_policy),
    }
    admission_path = tmp_path / 'admission.json'
    admission_path.write_text(json.dumps(admission), encoding='utf-8')
    config = {
        'stockwiki_root': str(tmp_path),
        'workspace_root': str(tmp_path),
        'iqs_root': str(tmp_path),
        'iqs_release_root': str(tmp_path),
        'prepare': {
            'admission_config': str(admission_path),
            'producer': {'component_version': '1.0.0', 'build_id': 'test'},
        },
    }
    gateway = PrepareGateway(config)
    monkeypatch.setattr(prepare, '_cache_preview', lambda *a, **kw: None)
    policy_reply = {
        'path': str(tmp_path / 'config/quick_scan_refresh.json'),
        'sha256': None,
        'policy': {
            'protocol': 'stockwiki.refresh_owner_policy/1.0.0',
            'ttl_hours': 24,
            'provider': 'synthetic',
            'qa': {'work_store': str(work_store), 'budget_policy_file': str(budget_policy)},
        },
    }
    monkeypatch.setattr(prepare, '_owner_prepare', lambda cfg, op, pl, **kw: policy_reply if op == 'policy' else None)

    preview_id = 'prepare_' + 'd' * 32
    cand = gateway._deployment() / 'candidates' / preview_id
    cand.mkdir(parents=True)
    binding = {'entity_id': ENTITY, 'subject_key': 'ASJ@1', 'perimeter_sha256': 'a' * 64, 'identity_revision': 1}
    frozen_native = {
        'owner_snapshot_as_of': '2026-10-01T00:00:00Z',
        'identity': {'payload': {'entity_id': ENTITY, 'identity_revision': 1, 'identity_state': 'active'}},
        'binding': binding,
        'selected_listing': None,
        'listing_binding': None,
        'anchor': {'decision_id': 'route_' + '1' * 64},
    }
    route = {'decision_id': 'route_' + '3' * 64, 'as_of': '2026-10-25'}
    manifest = {'template_version': '3.1.0', 'questions': [{'id': 'IQS_01', 'scope': 'entity'}]}
    _new(cand / 'native.json', frozen_native)
    _new(cand / 'route.json', route)
    _new(cand / 'manifest.json', manifest)
    _new(cand / 'identity.json', frozen_native['identity'])
    record = {
        'preview_id': preview_id,
        'selection': {},
        'can_prepare': True,
        'gaps': [],
        'execution_question_ids': ['IQS_01'],
        'execution_question_count': 1,
        'bank': {'entity_id': ENTITY, 'company': 'Test Corp', 'information_cutoff': '2026-10-25', 'question_count': 1},
        'config_sha256': gateway._configuration_binding({}),
        'files': {'native.json': hashlib.sha256((cand / 'native.json').read_bytes()).hexdigest()},
        'recovery_subset': None,
    }
    record['preview_token'] = _sha(record)
    _new(cand / 'preview.json', record)

    activate_args = []

    class _StopAfterActivate(Exception):
        pass

    def fake_route_command(cfg, action, subject_key, arguments, *, release_root):
        if action == 'activate':
            activate_args.extend(arguments)
            raise _StopAfterActivate()
        return {}

    monkeypatch.setattr(prepare, '_route_command', fake_route_command)

    def real_apply_worker(operation, pl):
        if operation == 'snapshot':
            return {**frozen_native, 'anchor': {'decision_id': 'route_' + '2' * 64}}
        assert operation == 'apply'
        return prepare._apply(config, pl)

    monkeypatch.setattr(gateway, '_worker', real_apply_worker)
    with pytest.raises(_StopAfterActivate):
        gateway.apply({'preview_id': preview_id, 'preview_token': record['preview_token']})
    assert '--expected-current-decision-id' in activate_args
    idx = activate_args.index('--expected-current-decision-id')
    assert activate_args[idx + 1] == 'route_' + '2' * 64


def test_legacy_issuer_only_candidate_missing_scope_as_of_rejected_without_keyerror(tmp_path, monkeypatch):
    from iqs_scan.workbench import dashboard_prepare as prepare

    work_store = tmp_path / 'work.sqlite'
    budget_policy = tmp_path / 'budget.json'
    work_store.write_bytes(b'')
    budget_policy.write_text('{}', encoding='utf-8')
    admission = {
        'stockwiki_code_root': str(tmp_path),
        'stockwiki_workspace_root': str(tmp_path),
        'iqs_code_root': str(tmp_path),
        'iqs_release_root': str(tmp_path),
        'work_store': str(work_store),
        'budget_policy_file': str(budget_policy),
    }
    admission_path = tmp_path / 'admission.json'
    admission_path.write_text(json.dumps(admission), encoding='utf-8')
    config = {
        'stockwiki_root': str(tmp_path),
        'workspace_root': str(tmp_path),
        'iqs_root': str(tmp_path),
        'iqs_release_root': str(tmp_path),
        'prepare': {'admission_config': str(admission_path)},
    }
    gateway = PrepareGateway(config)
    policy_reply = {
        'path': str(tmp_path / 'config/quick_scan_refresh.json'),
        'sha256': None,
        'policy': {
            'protocol': 'stockwiki.refresh_owner_policy/1.0.0',
            'ttl_hours': 24,
            'provider': 'synthetic',
            'qa': {'work_store': str(work_store), 'budget_policy_file': str(budget_policy)},
        },
    }
    monkeypatch.setattr(prepare, '_owner_prepare', lambda cfg, op, pl, **kw: policy_reply if op == 'policy' else None)
    monkeypatch.setattr(prepare, '_cache_preview', lambda *a, **kw: None)

    preview_id = 'prepare_' + 'e' * 32
    cand = gateway._deployment() / 'candidates' / preview_id
    cand.mkdir(parents=True)
    native = {
        'identity': {'payload': {'entity_id': ENTITY, 'identity_revision': 1}},
        'binding': None,
        'bootstrap': {'subject_key': 'ASJ@1', 'preview_sha256': 'a' * 64},
    }
    _new(cand / 'native.json', native)
    _new(cand / 'manifest.json', {'template_version': '3.1.0', 'questions': [{'id': 'IQS_01', 'scope': 'entity'}]})
    _new(cand / 'route.json', {'decision_id': 'route_' + '1' * 64, 'as_of': '2026-10-25'})
    record = {
        'preview_id': preview_id,
        'selection': {'scope_selector': 'issuer_only'},
        'can_prepare': True,
        'gaps': [],
        'execution_question_ids': ['IQS_01'],
        'bank': {'entity_id': ENTITY, 'information_cutoff': '2026-10-25', 'question_count': 1},
        'config_sha256': gateway._configuration_binding({'scope_selector': 'issuer_only'}),
        'files': {'native.json': hashlib.sha256((cand / 'native.json').read_bytes()).hexdigest()},
        'recovery_subset': None,
    }
    record['preview_token'] = _sha(record)
    _new(cand / 'preview.json', record)

    with pytest.raises(DashboardPrepareError) as err:
        gateway.validate_selection({'preview_id': preview_id, 'preview_token': record['preview_token']})
    assert err.value.code == 'preview_stale'
    with pytest.raises(DashboardPrepareError) as err:
        gateway.apply({'preview_id': preview_id, 'preview_token': record['preview_token']})
    assert err.value.code == 'preview_stale'
    assert not (cand / 'apply-started.json').exists()

    # Direct _apply call must also raise preview_stale, never KeyError('scope_as_of').
    with pytest.raises(DashboardPrepareError) as err:
        prepare._apply(config, {'directory': str(cand)})
    assert err.value.code == 'preview_stale'


def test_equivalent_frozen_bank_and_apply_verify_raw_hash_subject_key_scope_and_kind(tmp_path, monkeypatch):
    from iqs_scan.workbench import dashboard_prepare as prepare

    binding = {'entity_id': ENTITY, 'subject_key': 'ASJ@1', 'perimeter_sha256': 'a' * 64, 'identity_revision': 1}
    manifest = {'questions': [{'id': 'IQS_01', 'scope': 'entity', 'response_kind': 'score'}]}
    route = {'decision_id': 'route_' + '1' * 64, 'as_of': '2026-10-25'}
    raw = json.dumps(manifest).encode('utf-8')
    route_raw = json.dumps(route).encode('utf-8')
    expected_hash = hashlib.sha256(raw).hexdigest()
    good_snapshot = {
        'decision_id': route['decision_id'],
        'manifest_raw': raw,
        'route_raw': route_raw,
        'manifest_raw_sha256': expected_hash,
        'metadata': {'binding': dict(binding)},
    }
    prepare._equivalent_frozen_bank(manifest, route, good_snapshot, binding, expected_hash)

    # 1. Raw bytes hash mismatch even when manifest_raw_sha256 matches expected_hash.
    tampered_bytes = {**good_snapshot, 'manifest_raw': b'{"questions":[{"id":"IQS_01","scope":"entity"}]}'}
    with pytest.raises(DashboardPrepareError) as err:
        prepare._equivalent_frozen_bank(manifest, route, tampered_bytes, binding, expected_hash)
    assert err.value.code == 'existing_work_bank_changed'

    # 2. Asymmetric missing subject_key.
    no_subject_key = {**good_snapshot, 'metadata': {'binding': {k: v for k, v in binding.items() if k != 'subject_key'}}}
    with pytest.raises(DashboardPrepareError):
        prepare._equivalent_frozen_bank(manifest, route, no_subject_key, binding, expected_hash)

    # 3. Empty entity_id or empty as_of.
    with pytest.raises(DashboardPrepareError):
        prepare._equivalent_frozen_bank(manifest, {**route, 'as_of': ''}, good_snapshot, binding, expected_hash)

    # 4. Scope flip (entity -> security) or response_kind flip (score -> fact).
    for flipped in (
        {'questions': [{'id': 'IQS_01', 'scope': 'security', 'response_kind': 'score'}]},
        {'questions': [{'id': 'IQS_01', 'scope': 'entity', 'response_kind': 'fact'}]},
    ):
        with pytest.raises(DashboardPrepareError):
            prepare._equivalent_frozen_bank(flipped, route, good_snapshot, binding, expected_hash)

    # 5. In _apply, a frozen_snapshot with matching decision_id but mismatched scope/as_of must NOT skip record.
    work_store = tmp_path / 'work.sqlite'
    budget_policy = tmp_path / 'budget.json'
    work_store.write_bytes(b'')
    budget_policy.write_text('{}', encoding='utf-8')
    admission = {
        'stockwiki_code_root': str(tmp_path), 'stockwiki_workspace_root': str(tmp_path),
        'iqs_code_root': str(tmp_path), 'iqs_release_root': str(tmp_path),
        'work_store': str(work_store), 'budget_policy_file': str(budget_policy),
    }
    admission_path = tmp_path / 'admission.json'
    admission_path.write_text(json.dumps(admission), encoding='utf-8')
    cand = tmp_path / 'cand'
    cand.mkdir()
    _new(cand / 'manifest.json', {**manifest, 'template_version': '3.1.0'})
    _new(cand / 'route.json', route)
    _new(cand / 'native.json', {'binding': binding, 'anchor': None, 'selected_listing': None, 'listing_binding': None})
    _new(cand / 'identity.json', {'payload': {'entity_id': ENTITY}})
    _new(cand / 'preview.json', {
        'preview_id': 'prepare_' + 'f' * 32, 'execution_question_ids': ['IQS_01'],
        'bank': {'entity_id': ENTITY, 'company': 'Test Corp', 'question_count': 1},
        'bank_reuse': {'decision_id': route['decision_id'], 'manifest_raw_sha256': expected_hash},
        'recovery_subset': None,
    })

    mismatched_manifest = json.dumps({'questions': [{'id': 'IQS_01', 'scope': 'security', 'response_kind': 'score'}]})
    mismatched_snapshot = {
        'decision_id': route['decision_id'],
        'manifest_raw': mismatched_manifest,
        'route_raw': json.dumps(route),
        'manifest_raw_sha256': hashlib.sha256(mismatched_manifest.encode('utf-8')).hexdigest(),
        'metadata': {'binding': dict(binding)},
    }
    actions = []

    class _StopAfterActivate(Exception):
        pass

    def fake_owner(cfg, op, pl, **kw):
        if op == 'policy':
            return {'policy': {'protocol': 'stockwiki.refresh_owner_policy/1.0.0', 'ttl_hours': 24,
                               'provider': 'synthetic', 'qa': {'work_store': str(work_store), 'budget_policy_file': str(budget_policy)}}}
        if op == 'frozen_snapshot':
            return mismatched_snapshot
        raise AssertionError(op)

    def fake_route(cfg, action, subject_key, arguments, *, release_root):
        actions.append(action)
        if action == 'activate':
            raise _StopAfterActivate()
        return {}

    monkeypatch.setattr(prepare, '_cache_preview', lambda *a, **kw: None)
    monkeypatch.setattr(prepare, '_owner_prepare', fake_owner)
    monkeypatch.setattr(prepare, '_route_command', fake_route)
    cfg = {
        'stockwiki_root': str(tmp_path), 'workspace_root': str(tmp_path),
        'iqs_root': str(tmp_path), 'iqs_release_root': str(tmp_path),
        'prepare': {'admission_config': str(admission_path), 'producer': {'component_version': '1.0.0', 'build_id': 't'}},
    }
    with pytest.raises(_StopAfterActivate):
        prepare._apply(cfg, {'directory': str(cand)})
    assert actions == ['record', 'activate']
