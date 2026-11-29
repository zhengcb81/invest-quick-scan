"""Preparation timeouts and registration recovery never repeat original apply."""
import json
from pathlib import Path
import threading
import time

import pytest

from iqs_scan.workbench.dashboard_jobs import PreparationJobs, DashboardJobError

SELECTION={'preview_id':'prepare_'+'1'*32,'preview_token':'a'*64}


class Preparer:
    def __init__(self):
        self.entered,self.release=threading.Event(),threading.Event()
        self.apply_count=0;self.result=None
    def validate_selection(self,payload):
        if payload!=SELECTION:raise DashboardJobError('preview_stale','Wrong original preview',409)
    def apply(self,payload):
        self.apply_count+=1;self.entered.set()
        assert self.release.wait(5)
        self.result={'execution_bundles':[{'bundle_id':'original','execution_bundle':{'entity_id':'ENT_TEST'}}]}
        return self.result
    def preparation(self,preview_id):
        assert preview_id==SELECTION['preview_id']
        return {'status':'prepared','result':self.result} if self.result else {'status':'partial'}


@pytest.fixture
def setup(tmp_path):
    preparer=Preparer();registered=[]
    jobs=PreparationJobs(preparer,tmp_path/'jobs',lambda result: registered.append(result) or {'registered':True})
    yield jobs,preparer,registered
    preparer.release.set()
    for thread in list(jobs._threads.values()):thread.join(timeout=5)
    assert not any(thread.is_alive() for thread in jobs._threads.values())


def finish(jobs,job_id):
    deadline=time.monotonic()+5
    while job_id in jobs._threads and time.monotonic()<deadline:time.sleep(.01)
    assert job_id not in jobs._threads
    return jobs.get(job_id)


def test_async_duplicate_click_only_applies_once(setup):
    jobs,preparer,registered=setup
    first=jobs.submit(SELECTION);job_id=first['job']['job_id']
    assert preparer.entered.wait(2) and first['job']['state']=='preparing'
    assert jobs.submit(SELECTION)['attached'] is True
    assert preparer.apply_count==1 and registered==[]
    preparer.release.set()
    assert finish(jobs,job_id)['state']=='registered'
    assert len(registered)==1


def test_existing_job_attach_does_not_revalidate_a_new_preparation(setup, monkeypatch):
    jobs,preparer,registered=setup
    job_id=jobs.submit(SELECTION)['job']['job_id']
    preparer.release.set();finish(jobs,job_id)
    def stale(_):raise DashboardJobError('preview_stale','Current settings changed',409)
    monkeypatch.setattr(preparer,'validate_selection',stale)
    assert jobs.submit(SELECTION)['attached'] is True
    assert preparer.apply_count==1 and len(registered)==1
    with pytest.raises(DashboardJobError,match='指纹不一致'):
        jobs.submit({**SELECTION,'preview_token':'b'*64})
    assert preparer.apply_count==1 and len(registered)==1


def test_read_after_restart_never_reapplies_unknown_preparation(setup):
    jobs,preparer,registered=setup
    job_id=jobs.submit(SELECTION)['job']['job_id'];assert preparer.entered.wait(2)
    restarted=PreparationJobs(preparer,jobs.state_root,lambda result: registered.append(result))
    assert restarted.get(job_id)['state']=='needs_original_inspection'
    assert restarted.reconcile(job_id)['original_preparation']['status']=='partial'
    assert preparer.apply_count==1


@pytest.mark.parametrize(("retain", "outbox"), [(True, True), (True, False), (False, False)])
def test_prepare_thread_start_failure_is_cold_read_by_the_original_job(tmp_path, monkeypatch, retain, outbox):
    preparer, registrations = Preparer(), []
    diagnostics = tmp_path / "diagnostics"
    external = tmp_path / "external"
    if not retain:
        diagnostics.write_bytes(b"native sink unavailable")
    if not outbox:
        external.write_bytes(b"external sink unavailable")
    monkeypatch.delenv("RESEARCH_FEEDBACK_OUT", raising=False)
    monkeypatch.setenv("RESEARCH_FEEDBACK_DIR", str(external))
    callback = registrations.append
    jobs = PreparationJobs(preparer, tmp_path / "jobs", callback, diagnostic_root=diagnostics)

    def unavailable(self):
        raise RuntimeError("can't start new thread")

    with monkeypatch.context() as fault:
        fault.setattr(threading.Thread, "start", unavailable)
        with pytest.raises(RuntimeError, match="can't start new thread") as failure:
            jobs.submit(SELECTION)

    original_path, = jobs.state_root.glob("prepjob_*.json")
    original = original_path.read_bytes()
    cold = PreparationJobs(preparer, jobs.state_root, callback, diagnostic_root=diagnostics)
    job_id = original_path.stem
    result = cold.get(job_id)
    assert result["state"] == "needs_original_inspection"
    assert not jobs._threads
    if retain:
        assert result["error_code"] == "preparation_worker_start_failed"
        diagnostic = result["failure_diagnostic"]
        assert (diagnostic["native_run_id"], diagnostic["native_attempt_id"]) == (job_id, jobs.session)
        assert diagnostic["observation"]["step_id"].startswith("prepare.worker")
        assert diagnostic["chain"][0]["type"] == "RuntimeError"
        assert diagnostic["chain"][0]["frames"][-1]["function"] == "unavailable"
        assert "can't start new thread" not in str(diagnostic)
        assert diagnostic["feedback_recorded"] is outbox
        assert failure.value.details["failure_diagnostic"] == diagnostic
    else:
        assert result["error_code"] == "worker_state_unknown"
        assert "failure_diagnostic" not in result
    attached = cold.submit(SELECTION)
    assert attached["attached"] and attached["job"] == result
    assert original_path.read_bytes() == original
    assert preparer.apply_count == 0 and not registrations


def test_active_reads_persisted_state_without_asking_the_owner(setup, monkeypatch):
    jobs, preparer, _ = setup
    job_id = jobs.submit(SELECTION)['job']['job_id']
    assert preparer.entered.wait(2)
    calls = []
    monkeypatch.setattr(preparer, 'preparation', lambda preview_id: calls.append(preview_id))
    restarted = PreparationJobs(preparer, jobs.state_root, jobs.on_prepared)
    assert restarted.has_records(jobs.state_root)
    assert restarted.active()
    assert calls == []
    preparer.release.set()
    assert finish(jobs, job_id)['state'] == 'registered'
    assert not restarted.active()


def test_registration_failure_reconciles_without_original_apply_again(setup):
    jobs,preparer,_=setup
    def fail(result):raise DashboardJobError('config_changed','Original configuration changed',409)
    jobs.on_prepared=fail
    job_id=jobs.submit(SELECTION)['job']['job_id'];preparer.release.set()
    assert finish(jobs,job_id)['state']=='registration_pending'
    jobs.on_prepared=lambda result:{'registered':True}
    assert jobs.reconcile(job_id)['state']=='registered'
    assert preparer.apply_count==1


def test_wrong_token_does_not_consume_legal_job_id(setup):
    jobs,preparer,_=setup
    with pytest.raises(DashboardJobError):jobs.submit({**SELECTION,'preview_token':'b'*64})
    assert not jobs.state_root.exists() and preparer.apply_count==0
    jobs.submit(SELECTION)


def test_corrupt_reference_is_not_empty_success_or_new_apply(setup):
    jobs,preparer,_=setup;jobs.state_root.mkdir()
    path=jobs._path('prepjob_'+'1'*32);path.write_text('{',encoding='utf8')
    with pytest.raises(DashboardJobError,match='损坏'):jobs.submit(SELECTION)
    assert preparer.apply_count==0


def test_explicit_abandon_preserves_partial_owner_records_and_does_not_register(setup):
    from iqs_scan.workbench.dashboard_locks import control_lock

    jobs, preparer, registered = setup
    job_id = jobs.submit(SELECTION)["job"]["job_id"]
    assert preparer.entered.wait(2)
    with pytest.raises(DashboardJobError):
        jobs.abandon(job_id)
    # A different session stops waiting while preserving the original owner call.
    restarted = PreparationJobs(preparer, jobs.state_root, registered.append)
    abandoned = restarted.abandon(job_id)
    with control_lock(jobs.state_root / "jobs.lock"):
        assert restarted.reconcile(job_id) == abandoned
    assert "result" not in abandoned and abandoned["allowed_actions"] == []

    preparer.release.set()
    finish(jobs, job_id)
    late = restarted.reconcile(job_id)
    assert late["state"] == "abandoned" and late["allowed_actions"] == []
    assert late["result"] == preparer.result and late["registration_performed"] is False
    assert preparer.apply_count == 1 and registered == [] and not restarted.active()


def test_foreign_abandon_cannot_race_a_live_registration_callback(setup):
    jobs,preparer,registered=setup
    entered,release=threading.Event(),threading.Event()
    def register(result):
        entered.set()
        assert release.wait(5)
        registered.append(result)
        return {'registered':True}
    jobs.on_prepared=register
    job_id=jobs.submit(SELECTION)['job']['job_id'];preparer.release.set()
    assert entered.wait(2)
    restarted=PreparationJobs(preparer,jobs.state_root,lambda result: None)
    try:
        with pytest.raises(DashboardJobError) as error: restarted.abandon(job_id)
        assert error.value.code=='preparation_control_busy'
        with pytest.raises(DashboardJobError): restarted.reconcile(job_id)
    finally:
        release.set()
    assert finish(jobs,job_id)['state']=='registered'
    assert len(registered)==1 and preparer.apply_count==1


def test_same_session_orphan_is_reconcilable_without_reapplying(setup):
    jobs,preparer,registered=setup
    jobs.state_root.mkdir()
    job_id='prepjob_'+'1'*32
    preparer.result={'execution_bundles':[]}
    jobs._write(jobs._path(job_id),{'protocol':'iqs.preparation_job/1.0.0','job_id':job_id,
        **SELECTION,'state':'preparing','session':jobs.session})
    assert jobs.get(job_id)['state']=='needs_original_inspection'
    assert 'reconcile' in jobs.get(job_id)['allowed_actions']
    assert jobs.reconcile(job_id)['state']=='registered'
    assert preparer.apply_count==0 and len(registered)==1


def test_failed_preparation_waits_out_short_contention_and_persists_original_failure(setup):
    from iqs_scan.workbench.dashboard_locks import control_lock

    jobs, preparer, registered = setup

    def fail(payload):
        preparer.apply_count += 1
        preparer.entered.set()
        assert preparer.release.wait(5)
        raise DashboardJobError("fixture_original_failure", "synthetic")

    preparer.apply = fail
    job_id = jobs.submit(SELECTION)["job"]["job_id"]
    assert preparer.entered.wait(2)
    thread = jobs._threads[job_id]
    with control_lock(jobs.state_root / "jobs.lock"):
        preparer.release.set()
        thread.join(timeout=0.25)
        assert thread.is_alive(), "worker stopped before the transient lock released"

    assert finish(jobs, job_id)["state"] == "needs_original_inspection"
    persisted = json.loads(jobs._path(job_id).read_text(encoding="utf8"))
    assert (persisted["state"], persisted["error_code"]) == (
        "needs_original_inspection", "fixture_original_failure",
    )
    cold = PreparationJobs(preparer, jobs.state_root, jobs.on_prepared)
    assert cold.get(job_id)["failure_diagnostic"]["observation"]["actual"] == "fixture_original_failure"
    assert preparer.apply_count == 1 and registered == []


def test_lock_deadline_preserves_original_failure_for_cold_read(tmp_path):
    from iqs_scan.workbench.dashboard_locks import control_lock

    preparer = Preparer()
    jobs = PreparationJobs(
        preparer, tmp_path / "jobs", lambda result: pytest.fail("unexpected registration"),
        record_lock_timeout_seconds=0.03,
    )

    def fail(payload):
        preparer.apply_count += 1
        preparer.entered.set()
        assert preparer.release.wait(5)
        raise DashboardJobError("fixture_original_failure", "synthetic")

    preparer.apply = fail
    job_id = jobs.submit(SELECTION)["job"]["job_id"]
    assert preparer.entered.wait(2)
    thread = jobs._threads[job_id]
    with control_lock(jobs.state_root / "jobs.lock"):
        original = jobs._path(job_id).read_bytes()
        preparer.release.set()
        thread.join(timeout=2)
        assert not thread.is_alive()
        assert jobs._path(job_id).read_bytes() == original

    cold = PreparationJobs(preparer, jobs.state_root, jobs.on_prepared)
    read = cold.get(job_id)
    assert (read["state"], read["error_code"]) == (
        "needs_original_inspection", "fixture_original_failure",
    )
    assert cold.submit(SELECTION)["attached"] is True
    assert preparer.apply_count == 1


def test_failed_worker_cannot_overwrite_registration_that_recovered_original(setup, monkeypatch):
    jobs, preparer, registered = setup
    diagnosed = threading.Event()
    resume = threading.Event()
    original_diagnose = jobs._diagnose

    def pause_after_failure(*args):
        result = original_diagnose(*args)
        diagnosed.set()
        assert resume.wait(5)
        return result

    def fail_after_owner_persisted(payload):
        preparer.apply_count += 1
        preparer.result = {"execution_bundles": []}
        raise DashboardJobError("fixture_lost_result", "synthetic")

    monkeypatch.setattr(jobs, "_diagnose", pause_after_failure)
    preparer.apply = fail_after_owner_persisted
    job_id = jobs.submit(SELECTION)["job"]["job_id"]
    cold = PreparationJobs(preparer, jobs.state_root, jobs.on_prepared)
    try:
        assert diagnosed.wait(2)
        assert cold.reconcile(job_id)["state"] == "registered"
    finally:
        resume.set()
    assert finish(jobs, job_id)["state"] == "registered"
    assert preparer.apply_count == 1 and registered == [preparer.result]
