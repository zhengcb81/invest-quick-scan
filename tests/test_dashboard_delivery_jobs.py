"""Slow original delivery never holds the UI lock or repeats paid work."""
import copy
import hashlib
import json
import threading
import time
from pathlib import Path

import pytest

from iqs_scan.workbench.dashboard_delivery_jobs import DeliveryJobError, DeliveryJobs


class Execution:
    def __init__(self): self.revision='original'
    def bundle_registration(self,bundle_id):
        return {'bundle_id':bundle_id,'entity_id':'ENT_'+bundle_id,
            'bundle_fingerprint':hashlib.sha256((bundle_id+self.revision).encode()).hexdigest()}


def settled(jobs,job_id):
    deadline=time.monotonic()+5
    while jobs._threads and time.monotonic()<deadline: time.sleep(.01)
    assert not jobs._threads
    return jobs.get(job_id)


def test_duplicate_delivery_attaches_and_reads_remain_available_during_native_io(tmp_path):
    entered,release=threading.Event(),threading.Event();calls=[]
    def deliver(bundle):
        calls.append(bundle);entered.set();assert release.wait(5);return {'status':'delivered'}
    jobs=DeliveryJobs(Execution(),tmp_path,'a'*64,deliver,lambda _:None)
    first=jobs.submit({'bundle_id':'A'});job_id=first['job']['job_id']
    assert entered.wait(2)
    try:
        assert jobs.list()['jobs'][0]['state']=='running'
        assert jobs.submit({'bundle_id':'A'})['attached'] is True
        with pytest.raises(DeliveryJobError):jobs.control(job_id,'resume')
        with pytest.raises(DeliveryJobError):jobs.control(job_id,'abandon')
    finally:release.set()
    result=settled(jobs,job_id)
    assert result['state']=='completed' and calls==['A']
    assert result['counts']=={'scopes':1,'delivered_scopes':1}
    assert result['financial_accuracy_proven'] is False


@pytest.mark.parametrize(("retain", "outbox"), [(True, True), (True, False), (False, False)])
def test_delivery_thread_start_failure_is_cold_read_by_the_original_job(tmp_path, monkeypatch, retain, outbox):
    calls = []
    diagnostics = tmp_path / "diagnostics"
    external = tmp_path / "external"
    if not retain:
        diagnostics.write_bytes(b"native sink unavailable")
    if not outbox:
        external.write_bytes(b"external sink unavailable")
    monkeypatch.delenv("RESEARCH_FEEDBACK_OUT", raising=False)
    monkeypatch.setenv("RESEARCH_FEEDBACK_DIR", str(external))
    arguments = (Execution(), tmp_path / "jobs", "a" * 64, calls.append, lambda _: None)
    jobs = DeliveryJobs(*arguments, diagnostic_root=diagnostics)

    def unavailable(self):
        raise RuntimeError("can't start new thread")

    with monkeypatch.context() as fault:
        fault.setattr(threading.Thread, "start", unavailable)
        with pytest.raises(RuntimeError, match="can't start new thread") as failure:
            jobs.submit({"bundle_id": "A"})

    original_path, = jobs.state_root.glob("deliveryjob_*.json")
    original = original_path.read_bytes()
    cold = DeliveryJobs(*arguments, diagnostic_root=diagnostics)
    job_id = original_path.stem
    result = cold.get(job_id)
    assert result["state"] == "needs_original_inspection"
    assert not jobs._threads
    diagnostic = result["failure_diagnostic"]
    if retain:
        assert diagnostic["observation"]["actual"] == "delivery_worker_start_failed"
        assert (diagnostic["native_run_id"], diagnostic["native_attempt_id"]) == (job_id, result["worker_attempt_id"])
        assert diagnostic["observation"]["step_id"].startswith("delivery.worker")
        assert diagnostic["chain"][0]["type"] == "RuntimeError"
        assert diagnostic["chain"][0]["frames"][-1]["function"] == "unavailable"
        assert "can't start new thread" not in str(diagnostic)
        assert diagnostic["feedback_recorded"] is outbox
        assert failure.value.details["failure_diagnostic"] == diagnostic
    else:
        assert not diagnostic["recorded"]
        assert "details_ref" not in diagnostic
    attached = cold.submit({"bundle_id": "A"})
    assert attached["attached"] and attached["job"] == result
    assert original_path.read_bytes() == original and not calls


def test_same_host_retry_keeps_each_worker_failure(tmp_path, monkeypatch):
    from scripts.iqs_scan.foundation.api import read_owned_operation_failure

    calls = []
    arguments = (Execution(), tmp_path / "jobs", "a" * 64, calls.append, lambda _: None)
    diagnostics = tmp_path / "diagnostics"
    jobs = DeliveryJobs(*arguments, diagnostic_root=diagnostics)
    monkeypatch.delenv("RESEARCH_FEEDBACK_OUT", raising=False)
    monkeypatch.setenv("RESEARCH_FEEDBACK_DIR", str(tmp_path / "feedback"))

    class RetryStartError(RuntimeError):
        pass

    def fail_first(self):
        raise RuntimeError("first synthetic worker launch failure")

    def fail_retry(self):
        raise RetryStartError("different synthetic worker launch failure")

    with monkeypatch.context() as fault:
        fault.setattr(threading.Thread, "start", fail_first)
        with pytest.raises(RuntimeError):
            jobs.submit({"bundle_id": "A"})

    path, = jobs.state_root.glob("deliveryjob_*.json")
    job_id = path.stem
    first = DeliveryJobs(*arguments, diagnostic_root=diagnostics).get(job_id)["failure_diagnostic"]

    with monkeypatch.context() as fault:
        fault.setattr(threading.Thread, "start", fail_retry)
        with pytest.raises(RetryStartError):
            jobs.control(job_id, "resume")

    result = DeliveryJobs(*arguments, diagnostic_root=diagnostics).get(job_id)
    second = result["failure_diagnostic"]
    assert not calls and not jobs._threads
    assert result["state"] == "needs_original_inspection"
    assert first["native_run_id"] == second["native_run_id"] == job_id
    assert second["chain"][0]["type"] == "RetryStartError"
    assert second["chain"][0]["frames"][-1]["function"] == "fail_retry"
    assert first["native_attempt_id"] != second["native_attempt_id"]
    assert first["details_ref"] != second["details_ref"]
    assert read_owned_operation_failure(
        diagnostics, job_id, first["native_attempt_id"], "delivery.worker",
    ) == first

@pytest.mark.parametrize("stage", ["receiver", "scope"])
def test_supervised_retry_keeps_each_delivery_stage_cause(tmp_path, monkeypatch, stage):
    monkeypatch.setenv("RESEARCH_FEEDBACK_RUN_ID", "original-supervisor-run")
    monkeypatch.setenv("RESEARCH_FEEDBACK_ATTEMPT_ID", "original-supervisor-attempt")
    monkeypatch.delenv("RESEARCH_FEEDBACK_OUT", raising=False)
    monkeypatch.setenv("RESEARCH_FEEDBACK_DIR", str(tmp_path / "feedback"))
    failures = iter((TimeoutError("first owner failure"), PermissionError("later owner failure")))

    def fail(*args):
        raise next(failures)

    def delivered(bundle):
        return {"status": "delivered"}

    def receiver():
        return {"available": True, "store_id": "original-store"}

    jobs = DeliveryJobs(
        Execution(), tmp_path / "jobs", "a" * 64, fail if stage == "scope" else delivered,
        lambda _: None, receiver_status=fail if stage == "receiver" else receiver,
        diagnostic_root=tmp_path / "diagnostics",
    )
    job = jobs.submit({"bundle_id": "A"})["job"]["job_id"]

    def inspect():
        record = settled(jobs, job)
        assert record["state"] == "partial"
        failing = record if stage == "receiver" else record["entries"][0]
        return failing["failure_diagnostic"]

    first = inspect()
    jobs.control(job, "resume")
    second = inspect()

    assert first["chain"][0]["type"] == "TimeoutError"
    assert second["chain"][0]["type"] == "PermissionError"
    assert first["details_ref"] != second["details_ref"]
    assert first["native_run_id"] == second["native_run_id"] == job
    assert first["native_attempt_id"] != second["native_attempt_id"]
    assert second["observation"]["run_id"] == "original-supervisor-run"

def test_partial_batch_resume_only_retries_pending_exact_original_packages(tmp_path):
    execution=Execution();calls=[];retry=False
    def deliver(bundle):
        calls.append(bundle)
        return {'status':'delivered' if bundle=='A' or retry else 'partial'}
    def batch(_):return {'entries':[{**execution.bundle_registration(key),'state':state} for key,state in [('A','owner_ready'),('B','owner_ready'),('C','selected')]]}
    jobs=DeliveryJobs(execution,tmp_path,'b'*64,deliver,batch)
    job_id=jobs.submit({'batch_id':'batch-original'})['job']['job_id']
    first=settled(jobs,job_id)
    assert first['state']=='partial' and first['partial_batch_selection'] is True
    assert first['counts']['delivered_scopes']==1
    retry=True;jobs.control(job_id,'resume')
    assert settled(jobs,job_id)['state']=='completed' and calls==['A','B','B']


@pytest.mark.parametrize('fault', ['delivered_missing', 'pending_missing', 'pending_changed'])
def test_resume_isolates_unavailable_bundle_and_continues_other_pending_scopes(tmp_path, fault):
    from iqs_scan.workbench.dashboard_errors import DashboardExecutionError
    class MutableExecution(Execution):
        broken = None
        def bundle_registration(self, bundle_id):
            if self.broken == bundle_id:
                if fault.endswith('missing'):
                    raise DashboardExecutionError('bundle_unknown', 'Synthetic original registration unavailable', 404)
                return {**super().bundle_registration(bundle_id), 'bundle_fingerprint':'0'*64}
            return super().bundle_registration(bundle_id)
    execution = MutableExecution()
    calls, retry = [], {'enabled':False}
    def deliver(bundle):
        calls.append(bundle)
        return {'status':'delivered' if bundle == 'A' or retry['enabled'] else 'partial'}
    def batch(_):
        return {'entries':[{**execution.bundle_registration(key),'state':'owner_ready'} for key in ('A','B','C')]}
    jobs = DeliveryJobs(execution, tmp_path, '7'*64, deliver, batch)
    jid = jobs.submit({'batch_id':'synthetic-original-batch'})['job']['job_id']
    assert settled(jobs, jid)['state'] == 'partial'
    execution.broken = 'A' if fault.startswith('delivered') else 'B'
    retry['enabled'] = True
    jobs.control(jid, 'resume')
    last = settled(jobs, jid)
    assert calls.count('A') == 1 and calls.count('C') == 2
    if fault.startswith('pending'):
        assert last['state'] == 'partial' and last['counts']['delivered_scopes'] == 2
        failed = next(row for row in last['entries'] if row['bundle_id'] == 'B')
        assert failed['state'] == 'pending' and failed['error_code'] in {'bundle_unknown','delivery_bundle_changed'}
        assert calls.count('B') == 1
        jobs.control(jid, 'resume')
        assert settled(jobs, jid)['state'] == 'partial' and calls.count('C') == 2
    else:
        # Old delivered registration can become historical read-only, but its
        # immutable accepted outcome is not re-imported or erased.
        assert last.get('persisted_state', last['state']) == 'completed'
        assert last['counts']['delivered_scopes'] == 3


def test_restart_never_automatically_resends_and_original_fingerprint_drift_blocks(tmp_path):
    execution=Execution();calls=[]
    jobs=DeliveryJobs(execution,tmp_path,'c'*64,lambda bundle:calls.append(bundle) or {'status':'partial'},lambda _:None)
    job_id=jobs.submit({'bundle_id':'A'})['job']['job_id'];settled(jobs,job_id)
    restarted=DeliveryJobs(execution,tmp_path,'c'*64,lambda _:None,lambda _:None)
    assert restarted.list()['jobs'][0]['state']=='partial' and calls==['A']
    execution.revision='changed'
    restarted.control(job_id,'resume')
    blocked = settled(restarted, job_id)
    assert blocked['state'] == 'partial' and blocked['entries'][0]['error_code'] == 'delivery_bundle_changed'
    assert calls==['A']
    assert restarted.control(job_id,'abandon')['state']=='abandoned' and not restarted.active()


def test_unready_batch_and_unknown_selection_do_not_create_a_job(tmp_path):
    jobs=DeliveryJobs(Execution(),tmp_path,'d'*64,lambda _:None,lambda _:{'entries':[]})
    with pytest.raises(DeliveryJobError):jobs.submit({'batch_id':'not-ready'})
    with pytest.raises(DeliveryJobError):jobs.submit({'command':'no'})
    assert jobs.list()['jobs']==[]


def test_same_session_orphan_has_explicit_recovery_without_a_new_model_call(tmp_path):
    execution=Execution();jobs=DeliveryJobs(execution,tmp_path,'e'*64,lambda _:{'status':'delivered'},lambda _:None)
    job_id='deliveryjob_'+'1'*32
    jobs._persist(jobs._path(job_id),{'protocol':'iqs.delivery_job/1.0.0','job_id':job_id,
        'deployment_sha256':'e'*64,'state':'running','session':jobs.session,
        'entries':[{**execution.bundle_registration('A'),'state':'importing'}]})
    assert jobs.get(job_id)['state']=='needs_original_inspection'
    jobs.control(job_id,'resume')
    assert settled(jobs,job_id)['state']=='completed'


def test_deferred_worker_does_not_restart_abandoned_job(tmp_path, monkeypatch):
    calls, queued = [], []
    jobs = DeliveryJobs(Execution(), tmp_path, '6'*64,
        lambda key: calls.append(key) or {'status':'delivered'}, lambda _: None)
    monkeypatch.setattr(jobs, '_launch', lambda *worker_args: queued.append(worker_args))
    submitted = jobs.submit({'bundle_id':'A'})['job']
    jid = submitted['job_id']
    [worker_args] = queued
    assert worker_args[:2] == (jid, submitted['worker_attempt_id'])
    assert jobs.control(jid, 'abandon')['state'] == 'abandoned'
    before = jobs._path(jid).read_bytes()
    # A previously queued worker only reaches its durable lock after abandon.
    jobs._run(*worker_args)
    assert calls == []
    assert jobs.get(jid)['state'] == 'abandoned'
    assert jobs._path(jid).read_bytes() == before


def test_stale_worker_preserves_completed_job_without_new_receiver_io(tmp_path, monkeypatch):
    calls, queued = [], []
    jobs = DeliveryJobs(Execution(), tmp_path, '7'*64,
        lambda key: calls.append(key) or {'status':'delivered'}, lambda _: None)
    launch = jobs._launch

    def capture_launch(*worker_args):
        queued.append(worker_args)
        launch(*worker_args)

    monkeypatch.setattr(jobs, '_launch', capture_launch)
    jid = jobs.submit({'bundle_id':'A'})['job']['job_id']
    assert settled(jobs,jid)['state'] == 'completed'
    before = jobs._path(jid).read_bytes()
    jobs.receiver_status = lambda: pytest.fail('Completed worker must not inspect a new receiver')
    [worker_args] = queued
    jobs._run(*worker_args)
    assert jobs._path(jid).read_bytes() == before
    assert calls == ['A']


def test_restart_finishes_durable_delivered_entries_after_final_marker_crash(tmp_path, monkeypatch):
    calls = []
    original = DeliveryJobs(Execution(), tmp_path, '8'*64,
        lambda key: calls.append(key) or {'status':'delivered', 'items':[
            {'ack_reconciliation':{'status':'delivered'}}]}, lambda _: None,
        receiver_status=lambda: {'available':True, 'store_id':'original-owner'})
    persist = original._persist
    def crash_final_marker(path, value):
        if value['state'] == 'completed':
            raise OSError('Synthetic process death after durable ACK outcome')
        persist(path, value)
    monkeypatch.setattr(original, '_persist', crash_final_marker)
    jid = original.submit({'bundle_id':'A'})['job']['job_id']
    interrupted = settled(original, jid)
    assert interrupted["state"] == "needs_original_inspection"
    failure = interrupted["failure_diagnostic"]
    assert failure["observation"]["actual"] == "delivery_worker_unconfirmed"
    assert (failure["native_run_id"], failure["native_attempt_id"]) == (jid, interrupted["worker_attempt_id"])
    assert failure["chain"][0]["type"] == "OSError"
    assert failure["chain"][0]["frames"][-1]["function"] == "crash_final_marker"
    raw = json.loads(original._path(jid).read_bytes())
    assert raw['state'] == 'running' and raw['entries'][0]['state'] == 'delivered'
    receiver_calls = []
    def unavailable_receiver():
        receiver_calls.append('read')
        raise DeliveryJobError('receiver_unavailable', 'Synthetic receiver offline')
    restarted = DeliveryJobs(Execution(), tmp_path, '8'*64,
        lambda _: pytest.fail('Durable accepted outcomes must not be imported again'), lambda _: None,
        receiver_status=unavailable_receiver)
    restarted.control(jid, 'resume')
    result = settled(restarted, jid)
    assert result['state'] == 'completed'
    assert result['entries'] == raw['entries']
    assert result['receiver'] == raw['receiver']
    assert result['receiver_observed_at'] == raw['receiver_observed_at']
    assert calls == ['A'] and receiver_calls == []
    before = restarted._path(jid).read_bytes()
    assert restarted.control(jid, 'resume')['state'] == 'completed'
    assert restarted._path(jid).read_bytes() == before


def test_restart_does_not_close_pending_entries_with_receiver_unavailable(tmp_path):
    jobs = DeliveryJobs(Execution(), tmp_path, '8'*64, lambda _: {'status':'partial'}, lambda _:None)
    jid = jobs.submit({'bundle_id':'A'})['job']['job_id']
    assert settled(jobs, jid)['state'] == 'partial'
    restarted = DeliveryJobs(Execution(), tmp_path, '8'*64,
        lambda _: pytest.fail('Unavailable receiver must not import'), lambda _:None,
        receiver_status=lambda: {'available':False})
    restarted.control(jid, 'resume')
    result = settled(restarted, jid)
    assert result['state'] == 'partial' and result['entries'][0]['state'] == 'pending'


def test_delivery_stores_only_counts_not_all_original_ack_details(tmp_path):
    outcome={'status':'delivered','items':[{'bundle_id':f'package-{index}',
        'ack_reconciliation':{'status':'delivered','items':[{'observation_id':'not-copied'}]}} for index in range(36)]}
    jobs=DeliveryJobs(Execution(),tmp_path,'f'*64,lambda _:outcome,lambda _:None)
    job_id=jobs.submit({'bundle_id':'A'})['job']['job_id']
    record=settled(jobs,job_id)
    summary=record['entries'][0]['outcome']
    assert summary['package_count']==summary['delivered_packages']==36
    assert 'items' not in summary
    assert 'not-copied' not in jobs._path(job_id).read_text(encoding='utf8')


def test_maximum_reference_count_is_readable_and_oversized_write_preserves_old_record(tmp_path):
    jobs=DeliveryJobs(Execution(),tmp_path,'1'*64,lambda _:None,lambda _:None)
    job_id='deliveryjob_'+'2'*32
    entries=[{'bundle_id':f'B{index}','entity_id':'ENT_'+str(index//2),'scope':'entity' if index%2==0 else 'security',
        'scope_id':('ENT_' if index%2==0 else 'SEC_')+str(index//2),
        'bundle_fingerprint':'a'*64,'state':'delivered','company_preparation_id':'prepare_'+'a'*32,
        'expected_scope_bindings':[{'scope':'entity','scope_id':'ENT_'+str(index//2)},{'scope':'security','scope_id':'SEC_'+str(index//2)}],
        'outcome':{'status':'delivered','package_count':33,'delivered_packages':33,'error_codes':[]}} for index in range(5000)]
    record={'protocol':'iqs.delivery_job/1.0.0','job_id':job_id,'deployment_sha256':'1'*64,
        'state':'completed','session':jobs.session,'entries':entries}
    path=jobs._path(job_id);jobs._persist(path,record)
    before=path.read_bytes()
    assert len(before)<16*1024*1024 and jobs.get(job_id)['counts']['delivered_scopes']==5000
    with pytest.raises(DeliveryJobError):jobs._persist(path,{**record,'invalid_blob':'x'*(16*1024*1024)})
    assert path.read_bytes()==before


def test_new_scan_settings_do_not_change_the_sealed_delivery_destination():
    from iqs_scan.workbench.dashboard_delivery_jobs import (
        delivery_deployment_fingerprint,
    )
    config={'workspace_root':'owner-A','stockwiki_root':'wiki-A','stockqa_root':'qa-A',
        'model_policy_path':'model-A','prepare':{'pack_size':2,'recovery_work_decision_refs':[{'work_item_id':'WORK_A','decision_id':'decision-A'}]},
        'execution_bundles':{'one':{}},'import_bundles':{}}
    before=copy.deepcopy(config)
    first=delivery_deployment_fingerprint(config)
    del config['prepare']['recovery_work_decision_refs']
    assert delivery_deployment_fingerprint(config)==first
    assert before['prepare']['recovery_work_decision_refs']
    for key in ('workspace_root',):
        changed=copy.deepcopy(config);changed[key]+='-different'
        assert delivery_deployment_fingerprint(changed)!=first
    changed=copy.deepcopy(config)
    changed.update(model_policy_path='model-B',runtime_dir='runtime-B',workspace_label='renamed',
                   stockwiki_root='different-wiki-code',stockqa_root='different-qa-code',
                   stockwiki_python='different-wiki-python',stockqa_python='different-qa-python',iqs_release_root='different-code',
                   batch={'max_concurrency':3},timeout_seconds=120)
    changed['prepare'].update(pack_size=4,thinking=True,shared_company_config='shared-B')
    assert delivery_deployment_fingerprint(changed)==first


@pytest.mark.parametrize('actual_store,has_original_binding,expected', [
    ('owner-A', True, 'completed'), ('owner-B', True, 'delivery_receiver_changed'),
    ('owner-A', False, 'delivery_original_target_unavailable')])
def test_opaque_stable_job_uses_original_native_receiver_data_not_interpreter_hash(
        tmp_path, actual_store, has_original_binding, expected):
    """Native reader ports are explicit unit doubles, never owner qualifications."""
    from iqs_scan.workbench.dashboard_delivery_jobs import (
        STABLE_DEPLOYMENT_PROFILE,
        delivery_deployment_fingerprint,
    )
    original_receiver = {'component':'StockWiki','namespace':'quick_scan','store_id':'owner-A'}
    class Native(Execution):
        def delivery_receivers(self, bundle_id):
            return {'consumers': [{'work_item_id':'WORK_ORIGINAL','consumer':original_receiver if has_original_binding else None}]}
    execution = Native()
    old = DeliveryJobs(execution, tmp_path, 'a'*64, lambda _:{'status':'partial'}, lambda _:None,
                       fingerprint_profile=STABLE_DEPLOYMENT_PROFILE)
    job_id = old.submit({'bundle_id':'A'})['job']['job_id']
    settled(old,job_id)
    calls=[]
    current = DeliveryJobs(execution, tmp_path,
        delivery_deployment_fingerprint({'workspace_root':'same-data','stockwiki_python':'new-interpreter'}),
        lambda selected:calls.append(selected) or {'status':'delivered'}, lambda _:None,
        fingerprint_profile=STABLE_DEPLOYMENT_PROFILE,
        receiver_status=lambda:{'available':True,'store_id':actual_store})
    current.control(job_id,'resume')
    result=settled(current,job_id)
    if expected == 'completed':
        assert result['state']=='completed' and calls==['A']
        assert result['receiver']==original_receiver
    else:
        assert result['state']=='partial' and calls==[]
        assert result['entries'][0]['error_code']==expected


def test_receiver_status_is_read_in_worker_and_replaced_database_cannot_receive(tmp_path):
    from iqs_scan.workbench.dashboard_delivery_jobs import STABLE_DEPLOYMENT_PROFILE
    entered, release = threading.Event(), threading.Event()
    calls=[]
    def receiver():
        entered.set();assert release.wait(5)
        return {'available':True,'store_id':'owner-A'}
    jobs=DeliveryJobs(Execution(),tmp_path,'b'*64,lambda selected:calls.append(selected) or {'status':'partial'},
        lambda _:None,fingerprint_profile=STABLE_DEPLOYMENT_PROFILE,receiver_status=receiver)
    result=jobs.submit({'bundle_id':'A'})
    try:
        assert entered.wait(2) and calls==[]
        assert jobs.get(result['job']['job_id'])['state']=='running'
    finally:release.set()
    first=settled(jobs,result['job']['job_id'])
    assert first['receiver']['store_id']=='owner-A'
    replacement=DeliveryJobs(jobs.execution,tmp_path,'b'*64,lambda _:pytest.fail('foreign receiver import'),lambda _:None,
        fingerprint_profile=STABLE_DEPLOYMENT_PROFILE,
        receiver_status=lambda:{'available':True,'store_id':'owner-B'})
    replacement.control(first['job_id'],'resume')
    last=settled(replacement,first['job_id'])
    assert last['state']=='partial' and last['entries'][0]['error_code']=='delivery_receiver_changed'


def test_pending_delivery_survives_new_model_settings_but_not_a_new_receiver(tmp_path):
    from iqs_scan.workbench.dashboard_delivery_jobs import (
        STABLE_DEPLOYMENT_PROFILE,
        delivery_deployment_fingerprint,
    )
    config={'workspace_root':'owner-A','stockwiki_root':'wiki-A','stockqa_root':'qa-A',
            'prepare':{'pack_size':2},'model_policy_path':'model-A'}
    execution=Execution();calls=[]
    original=DeliveryJobs(execution,tmp_path,delivery_deployment_fingerprint(config),
        lambda bundle:calls.append(bundle) or {'status':'partial'},lambda _:None,
        fingerprint_profile=STABLE_DEPLOYMENT_PROFILE)
    jid=original.submit({'bundle_id':'A'})['job']['job_id'];settled(original,jid)
    changed=copy.deepcopy(config);changed['prepare']['pack_size']=1;changed['model_policy_path']='model-B'
    current=DeliveryJobs(execution,tmp_path,delivery_deployment_fingerprint(changed),
        lambda bundle:calls.append(bundle) or {'status':'delivered'},lambda _:None,
        fingerprint_profile=STABLE_DEPLOYMENT_PROFILE)
    assert current.get(jid)['state']=='partial'
    foreign=DeliveryJobs(execution,tmp_path,delivery_deployment_fingerprint({**changed,'workspace_root':'owner-B'}),
        lambda _:pytest.fail('wrong receiver must not import'),lambda _:None,
        fingerprint_profile=STABLE_DEPLOYMENT_PROFILE)
    with pytest.raises(DeliveryJobError):foreign.control(jid,'resume')
    current.control(jid,'resume')
    assert settled(current,jid)['state']=='completed' and calls==['A','A']


@pytest.mark.parametrize('profile',['iqs.delivery-deployment/1.0.0','iqs.delivery-deployment/1.1.0'])
def test_old_delivery_digest_remains_usable_only_with_its_actual_matching_configuration(tmp_path,profile):
    from iqs_scan.workbench.dashboard_delivery_jobs import (
        STABLE_DEPLOYMENT_PROFILE,
        delivery_deployment_fingerprint,
    )
    config={'workspace_root':'owner-A','prepare':{'pack_size':2},'execution_bundles':{},'import_bundles':{}}
    old_digest=delivery_deployment_fingerprint(config,profile=profile)
    execution=Execution()
    old=DeliveryJobs(execution,tmp_path,old_digest,lambda _:{'status':'partial'},lambda _:None,
                     fingerprint_profile=profile)
    jid=old.submit({'bundle_id':'A'})['job']['job_id'];settled(old,jid)
    before=old._path(jid).read_bytes()
    current=DeliveryJobs(execution,tmp_path,delivery_deployment_fingerprint(config),lambda _:None,lambda _:None,
        fingerprint_profile=STABLE_DEPLOYMENT_PROFILE,deployment_fingerprints={profile:old_digest})
    assert current.get(jid)['state']=='partial' and old._path(jid).read_bytes()==before
    changed={**config,'prepare':{'pack_size':1}}
    incompatible=DeliveryJobs(execution,tmp_path,delivery_deployment_fingerprint(changed),
        lambda _:pytest.fail('opaque legacy digest cannot attest the changed configuration'),lambda _:None,
        fingerprint_profile=STABLE_DEPLOYMENT_PROFILE,
        deployment_fingerprints={profile:delivery_deployment_fingerprint(changed,profile=profile)})
    history = incompatible.get(jid)
    assert history['state'] == 'historical_read_only' and history['persisted_state'] == 'partial'
    assert history['allowed_actions'] == [] and history['current_target_verified'] is False
    with pytest.raises(DeliveryJobError) as caught:
        incompatible.control(jid, 'resume')
    assert caught.value.code == 'delivery_original_target_unavailable'
    assert old._path(jid).read_bytes()==before


def test_missing_target_digest_does_not_match_a_missing_legacy_compatibility_entry(tmp_path):
    from iqs_scan.workbench.dashboard_delivery_jobs import STABLE_DEPLOYMENT_PROFILE
    jobs=DeliveryJobs(Execution(),tmp_path,'a'*64,lambda _:{'status':'partial'},lambda _:None,
        fingerprint_profile=STABLE_DEPLOYMENT_PROFILE)
    jid=jobs.submit({'bundle_id':'A'})['job']['job_id'];settled(jobs,jid)
    path=jobs._path(jid);value=json.loads(path.read_bytes());value.pop('deployment_sha256')
    value['deployment_fingerprint_profile']='iqs.delivery-deployment/1.1.0';jobs._persist(path,value)
    with pytest.raises(DeliveryJobError):jobs.get(jid)


def test_completed_legacy_deployment_change_is_readonly_history_not_replay_authority(tmp_path):
    execution=Execution();calls=[]
    original=DeliveryJobs(execution,tmp_path,'a'*64,lambda bundle:calls.append(bundle) or {'status':'delivered'},lambda _:None)
    jid=original.submit({'bundle_id':'A'})['job']['job_id'];settled(original,jid)
    path=original._path(jid);before=path.read_bytes()
    current=DeliveryJobs(execution,tmp_path,'b'*64,lambda bundle:calls.append(bundle),lambda _:None)
    history=current.get(jid)
    assert history['state']=='historical_read_only' and history['persisted_state']=='completed'
    assert history['read_only_history'] is True and history['current_target_verified'] is False
    assert history['allowed_actions']==[] and history['counts']['delivered_scopes']==1
    assert current.list()['jobs'][0]['job_id']==jid and current.active() is False
    for action in ('resume','abandon'):
        with pytest.raises(DeliveryJobError):current.control(jid,action)
    assert path.read_bytes()==before and calls==['A']


def test_history_cannot_attest_changed_bundle_and_does_not_modify_old_record(tmp_path):
    execution=Execution()
    old=DeliveryJobs(execution,tmp_path,'c'*64,lambda _:{'status':'delivered'},lambda _:None)
    jid=old.submit({'bundle_id':'A'})['job']['job_id'];settled(old,jid)
    before=old._path(jid).read_bytes();execution.revision='changed'
    current=DeliveryJobs(execution,tmp_path,'d'*64,lambda _:pytest.fail('no import'),lambda _:None)
    history=current.get(jid)
    assert history['history_bundle_references_verified'] is False
    assert history['current_target_verified'] is False and history['allowed_actions']==[]
    assert current._path(jid).read_bytes()==before


def test_unfinished_foreign_deployment_is_blocked_and_bad_record_does_not_hide_good_history(tmp_path):
    execution=Execution()
    old=DeliveryJobs(execution,tmp_path,'e'*64,lambda _:{'status':'partial'},lambda _:None)
    jid=old.submit({'bundle_id':'A'})['job']['job_id'];settled(old,jid)
    current=DeliveryJobs(execution,tmp_path,'f'*64,lambda _:pytest.fail('no import'),lambda _:None)
    history = current.get(jid)
    assert history['state'] == 'historical_read_only' and history['persisted_state'] == 'partial'
    assert current.active() is True
    with pytest.raises(DeliveryJobError):current.control(jid,'resume')
    good=DeliveryJobs(execution,tmp_path,'f'*64,lambda _:{'status':'delivered'},lambda _:None)
    good_id=good.submit({'bundle_id':'B'})['job']['job_id'];settled(good,good_id)
    bad=tmp_path/('deliveryjob_'+'9'*32+'.json');bad.write_text('{broken',encoding='utf8')
    page=current.list()
    assert next(row for row in page['jobs'] if row['job_id']==good_id)['state']=='completed'
    errors=[row for row in page['jobs'] if row.get('reference_error')]
    assert len(errors)==1 and all(row['allowed_actions']==[] for row in errors)
    assert next(row for row in page['jobs'] if row['job_id'] == jid)['state'] == 'historical_read_only'
    assert current.active() is True


def test_unknown_deployment_profile_and_false_completed_summary_fail_closed(tmp_path):
    execution=Execution()
    jobs=DeliveryJobs(execution,tmp_path,'1'*64,lambda _:{'status':'delivered'},lambda _:None)
    jid=jobs.submit({'bundle_id':'A'})['job']['job_id'];settled(jobs,jid)
    path=jobs._path(jid);value=json.loads(path.read_text(encoding='utf8'))
    value['deployment_fingerprint_profile']='unknown-profile';jobs._persist(path,value)
    with pytest.raises(DeliveryJobError):jobs.get(jid)
    value.pop('deployment_fingerprint_profile');value['entries'][0]['state']='pending';jobs._persist(path,value)
    changed=DeliveryJobs(execution,tmp_path,'2'*64,lambda _:pytest.fail('no import'),lambda _:None)
    with pytest.raises(DeliveryJobError):changed.get(jid)


@pytest.mark.parametrize('fault',['pending_entry','invalid_summary'])
def test_same_target_corrupt_completed_record_cannot_clear_active_guard(tmp_path,fault):
    jobs=DeliveryJobs(Execution(),tmp_path,'3'*64,lambda _:{'status':'delivered'},lambda _:None)
    jid=jobs.submit({'bundle_id':'A'})['job']['job_id'];settled(jobs,jid)
    path=jobs._path(jid);value=json.loads(path.read_text(encoding='utf8'))
    if fault=='pending_entry':value['entries'][0]['state']='pending'
    else:value['entries'][0]['outcome'].update(package_count=2,delivered_packages=1)
    jobs._persist(path,value);before=path.read_bytes()
    with pytest.raises(DeliveryJobError):jobs.get(jid)
    assert jobs.active() is True
    assert jobs.list()['jobs'][0]['reference_error']=='delivery_reference_invalid'
    assert path.read_bytes()==before


def test_reference_metadata_disappearing_does_not_hide_other_rows(tmp_path,monkeypatch):
    jobs=DeliveryJobs(Execution(),tmp_path,'4'*64,lambda _:{'status':'delivered'},lambda _:None)
    jid=jobs.submit({'bundle_id':'A'})['job']['job_id'];settled(jobs,jid)
    bad=tmp_path/('deliveryjob_'+'8'*32+'.json');bad.write_text('{bad',encoding='utf8')
    original=Path.stat
    def stat(path,*args,**kwargs):
        if path==bad:raise FileNotFoundError('reference disappeared after glob')
        return original(path,*args,**kwargs)
    with monkeypatch.context() as patch:
        patch.setattr(Path,'stat',stat)
        page=jobs.list()
    assert page['total']==2 and len(page['jobs'])==2
    assert next(row for row in page['jobs'] if row['job_id']==jid)['state']=='completed'
    assert next(row for row in page['jobs'] if row['job_id']==bad.stem)['allowed_actions']==[]


def test_same_deployment_changed_bundle_is_history_and_cannot_be_replayed(tmp_path):
    execution=Execution();calls=[]
    jobs=DeliveryJobs(execution,tmp_path,'5'*64,lambda bundle:calls.append(bundle) or {'status':'delivered'},lambda _:None)
    jid=jobs.submit({'bundle_id':'A'})['job']['job_id'];settled(jobs,jid)
    before=jobs._path(jid).read_bytes();execution.revision='changed'
    history=jobs.get(jid)
    assert history['state']=='historical_read_only' and history['history_bundle_references_verified'] is False
    assert history['current_target_verified'] is False and history['allowed_actions']==[]
    with pytest.raises(DeliveryJobError):jobs.control(jid,'resume')
    assert calls==['A'] and jobs._path(jid).read_bytes()==before
