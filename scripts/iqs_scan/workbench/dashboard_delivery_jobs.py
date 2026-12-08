"""Async delivery references over immutable original outbox packages, no LLM queue."""
from __future__ import annotations

import copy
import hashlib
import json
import logging
import re
import threading
import time
import uuid
from collections.abc import Callable
from contextlib import contextmanager
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from ..foundation.api import (
    DEFAULT_SETTINGS,
    atomic_write_bytes,
    is_transient_windows_read_sharing_error,
    loads_strict_json,
    operation_scope,
    read_owned_operation_failure,
    record_operation_failure,
)
from .dashboard_job_catalog import read_job_catalog
from .dashboard_locks import ControlBusyError, control_lock

_LOGGER = logging.getLogger(__name__)


class DeliveryJobError(ValueError):
    def __init__(self, code, message, status=409):
        super().__init__(message)
        self.code,self.status=code,status


def _now(): return datetime.now(timezone.utc).isoformat().replace('+00:00','Z')


def _digest(value):
    return hashlib.sha256(json.dumps(value,ensure_ascii=False,sort_keys=True,separators=(',',':'),allow_nan=False).encode('utf8')).hexdigest()


LEGACY_DEPLOYMENT_PROFILE='iqs.delivery-deployment/1.0.0'
PREVIOUS_DEPLOYMENT_PROFILE='iqs.delivery-deployment/1.1.0'
STABLE_DEPLOYMENT_PROFILE='iqs.delivery-deployment/1.2.0'


def delivery_deployment_fingerprint(config, *, profile=STABLE_DEPLOYMENT_PROFILE):
    """Bind delivery to its owners and destination, not future scan settings."""
    if profile==STABLE_DEPLOYMENT_PROFILE:
        frozen={'workspace_root':config.get('workspace_root')}
    elif profile in {LEGACY_DEPLOYMENT_PROFILE,PREVIOUS_DEPLOYMENT_PROFILE}:
        frozen=copy.deepcopy({k:v for k,v in config.items() if k not in {'execution_bundles','import_bundles'}})
    else:
        raise ValueError('delivery_deployment_profile_invalid')
    if profile==PREVIOUS_DEPLOYMENT_PROFILE and isinstance(frozen.get('prepare'),dict):
        frozen['prepare'].pop('recovery_work_decision_refs',None)
    return hashlib.sha256(json.dumps(frozen,sort_keys=True,ensure_ascii=False).encode('utf8')).hexdigest()


@dataclass(frozen=True, slots=True)
class _DeliveryAttempt:
    execution: Any
    deliver: Callable[[str], dict]


class _RequestDelivery:
    """Expose delivery commands with one captured view of the native inputs."""

    def __init__(self, jobs, attempt: _DeliveryAttempt):
        self.__jobs = jobs
        self.__attempt = attempt

    def submit(self, payload):
        return self.__jobs.submit(payload, attempt=self.__attempt)

    def control(self, job_id, action):
        return self.__jobs.control(job_id, action, attempt=self.__attempt)

    def get(self, job_id):
        return self.__jobs.get(job_id, execution=self.__attempt.execution)

    def catalog(self):
        return self.__jobs.catalog()

    def list(self):
        return self.__jobs.list(execution=self.__attempt.execution)


class DeliveryJobs:
    def __init__(self, execution, state_root, deployment_sha256, deliver_scope, resolve_batch,
                 *, fingerprint_profile=LEGACY_DEPLOYMENT_PROFILE, deployment_fingerprints=None, receiver_status=None, diagnostic_root=None):
        self.execution,self.state_root=execution,Path(state_root)
        self.diagnostic_root = Path(diagnostic_root or state_root)
        self.deployment_sha256,self.deliver_scope,self.resolve_batch=deployment_sha256,deliver_scope,resolve_batch
        profiles={LEGACY_DEPLOYMENT_PROFILE,PREVIOUS_DEPLOYMENT_PROFILE,STABLE_DEPLOYMENT_PROFILE}
        if fingerprint_profile not in profiles or set(deployment_fingerprints or {})-profiles:
            raise ValueError('delivery_deployment_profile_invalid')
        self.fingerprint_profile=fingerprint_profile
        self.deployment_fingerprints={**(deployment_fingerprints or {}),fingerprint_profile:deployment_sha256}
        self.session=uuid.uuid4().hex; self._threads={}
        self._dispatch_lock = threading.RLock()
        self.receiver_status = receiver_status
        self.__active = threading.local()

    @staticmethod
    def has_records(state_root):
        return next(Path(state_root).glob('deliveryjob_*.json'), None) is not None

    def for_request(self, execution, deliver):
        return _RequestDelivery(self, _DeliveryAttempt(execution, deliver))

    def _receiver(self):
        if not callable(self.receiver_status):
            raise DeliveryJobError('delivery_original_target_unavailable', '未配置原接收者只读status，不能猜测目标。')
        status = self.receiver_status()
        if not status.get('available') or not isinstance(status.get('store_id'), str) or not status['store_id']:
            raise DeliveryJobError('delivery_receiver_unavailable', '原StockWiki接收者status缺少实际store_id。')
        return {'component':'StockWiki','namespace':'quick_scan','store_id':status['store_id']}

    def _receiver_recheck_available(self, record, *, execution):
        return (record.get('deployment_fingerprint_profile') == STABLE_DEPLOYMENT_PROFILE
                and callable(self.receiver_status) and callable(getattr(execution, 'delivery_receivers', None)))

    def _check_receiver(self, record, *, execution):
        """Native data identities only; never infer a receiver from code paths."""
        if not callable(self.receiver_status):
            return  # Historical integration ports retain their original target checks.
        actual = self._receiver()
        expected = record.get('receiver')
        profile = record.get('deployment_fingerprint_profile', LEGACY_DEPLOYMENT_PROFILE)
        original_digest = self.deployment_fingerprints.get(profile)
        if expected is None and record['deployment_sha256'] != original_digest:
            found = []
            for entry in record['entries']:
                rows = execution.delivery_receivers(entry['bundle_id']).get('consumers', [])
                found.extend(row['consumer'] for row in rows if row.get('consumer') is not None)
            if not found or any(value != found[0] for value in found):
                raise DeliveryJobError('delivery_original_target_unavailable',
                    '旧记录没有可证实的唯一原outbox接收者；原sealed包可只读导出，再用现有明确导入动作选择目标。')
            expected = found[0]
        if expected is not None and expected != actual:
            raise DeliveryJobError('delivery_receiver_changed', '当前StockWiki store_id与原outbox接收者不同；未导入到新目标。')
        record.update(receiver=actual, receiver_observed_at=_now())

    def _registration(self, bundle_id, *, execution=None):
        gateway = self.execution if execution is None else execution
        reader = getattr(gateway, 'delivery_registration', gateway.bundle_registration)
        return reader(bundle_id)

    @staticmethod
    def _same_scope(original, current, profile):
        if 'delivery_scope' in original:
            return original['delivery_scope'] == current.get('delivery_scope')
        if profile == STABLE_DEPLOYMENT_PROFILE and 'delivery_scope' in current:
            # Old stable-target jobs stored a hash of unrelated send settings.
            # Preserve their original identity/scope; the native export and ACK
            # transaction validate actual work, manifest and receiver facts.
            fields = ('entity_id', 'scope', 'scope_id', 'security_id',
                      'company_preparation_id', 'expected_scope_bindings')
            return (isinstance(original.get('entity_id'), str)
                    and all(original[key] == current.get(key) for key in fields if key in original))
        return original.get('bundle_fingerprint') == current.get('bundle_fingerprint')

    def _path(self,job_id):
        if not isinstance(job_id,str) or not re.fullmatch('deliveryjob_[a-f0-9]{32}',job_id):
            raise DeliveryJobError('delivery_job_invalid','交付任务ID无效。',400)
        return self.state_root/(job_id+'.json')

    def _read_record(self, path):
        raw = path.read_bytes()
        if len(raw) > DEFAULT_SETTINGS.max_record_bytes:
            raise ValueError('large')
        value = loads_strict_json(raw.decode('utf8'))
        if not isinstance(value, dict):
            raise ValueError('invalid')
        if (value.get('protocol')!='iqs.delivery_job/1.0.0' or value.get('job_id')!=path.stem
            or re.fullmatch('[a-f0-9]{64}',str(value.get('deployment_sha256',''))) is None
            or value.get('state') not in {'running','partial','completed','abandoned'}
            or not isinstance(value.get('entries'),list) or not value['entries']
            or any(not isinstance(row,dict) or row.get('state') not in {'selected','importing','pending','delivered'}
                or re.fullmatch('[A-Za-z0-9_.-]{1,100}',str(row.get('bundle_id',''))) is None
                or re.fullmatch('[a-f0-9]{64}',str(row.get('bundle_fingerprint',''))) is None
                for row in value['entries'])):
            raise ValueError('invalid')
        profile=value.get('deployment_fingerprint_profile',LEGACY_DEPLOYMENT_PROFILE)
        if profile not in {LEGACY_DEPLOYMENT_PROFILE,PREVIOUS_DEPLOYMENT_PROFILE,STABLE_DEPLOYMENT_PROFILE}:
            raise ValueError('unknown_profile')
        if value['state']=='completed' and not self._completed_history(value):
            raise ValueError('invalid_completed_summary')
        receiver = value.get('receiver')
        if receiver is not None and (not isinstance(receiver, dict)
            or set(receiver) != {'component','namespace','store_id'}
            or receiver.get('component') != 'StockWiki' or receiver.get('namespace') != 'quick_scan'
            or not isinstance(receiver.get('store_id'), str) or not receiver['store_id']):
            raise ValueError('invalid_receiver')
        return value

    def catalog(self):
        return read_job_catalog(self.state_root, "deliveryjob_*.json", self._read_record)

    def _read(self,path,*,allow_completed_history=False,execution=None):
        execution = self.execution if execution is None else execution
        for attempt in range(8):
            try:
                value = self._read_record(path)
                profile = value.get('deployment_fingerprint_profile', LEGACY_DEPLOYMENT_PROFILE)
                expected = self.deployment_fingerprints.get(profile)
                receiver = value.get('receiver')
                same_target=(isinstance(expected,str) and value.get('deployment_sha256')==expected
                    or profile == STABLE_DEPLOYMENT_PROFILE and receiver is not None)
                verified=True
                if value['state']=='completed':
                    for entry in value['entries']:
                        try:
                            current=self._registration(entry['bundle_id'], execution=execution)
                            verified=verified and self._same_scope(entry,current,profile)
                        except Exception:
                            _LOGGER.debug("Delivery history registration check failed for %s", entry.get('bundle_id'), exc_info=True)
                            verified=False
                if not same_target or not verified:
                    if not verified:
                        if not allow_completed_history:
                            raise DeliveryJobError('delivery_bundle_changed', '原交付范围已变，不能恢复。')
                    elif self._receiver_recheck_available(value, execution=execution) and value['state'] in {'running','partial'}:
                        # Only schedules a fresh native identity check in the
                        # background; no import can run before _check_receiver.
                        value['current_target_verified'] = False
                        return value
                    if not allow_completed_history:
                        raise DeliveryJobError('delivery_original_target_unavailable',
                            '无法核实此旧记录的原接收目标；可只读查看，或独立导出原sealed包，不能猜测目标并导入。')
                    value.update(persisted_state=value['state'],state='historical_read_only',
                        read_only_history=True,current_target_verified=False,allowed_actions=[])
                    value['history_bundle_references_verified']=verified
                return value
            except PermissionError as source_error:
                if is_transient_windows_read_sharing_error(source_error, path) and attempt < 7:
                    time.sleep(.01)
                    continue
                raise DeliveryJobError('delivery_reference_busy','交付记录暂不可读；不会按空任务重做。') from source_error
            except FileNotFoundError as source_error:
                raise DeliveryJobError('delivery_job_unknown','没有该交付任务。',404) from source_error
            except (OSError,ValueError,TypeError,AttributeError) as error:
                if isinstance(error, DeliveryJobError):
                    raise
                raise DeliveryJobError('delivery_reference_invalid','交付引用损坏或目标已变，先核原状态。') from error

    @staticmethod
    def _completed_history(value):
        """Stored summaries are history, never a fresh original-owner ACK proof."""
        if value.get('state')!='completed' or re.fullmatch('[a-f0-9]{64}',str(value.get('deployment_sha256',''))) is None:
            return False
        for row in value['entries']:
            if (not isinstance(row,dict) or row.get('state')!='delivered'
                or re.fullmatch('[A-Za-z0-9_.-]{1,100}',str(row.get('bundle_id',''))) is None
                or re.fullmatch('[a-f0-9]{64}',str(row.get('bundle_fingerprint',''))) is None):
                return False
            summary=row.get('outcome')
            if (not isinstance(summary,dict) or summary.get('status')!='delivered'
                or type(summary.get('package_count')) is not int
                or type(summary.get('delivered_packages')) is not int
                or summary['package_count']<0 or summary['delivered_packages']!=summary['package_count']):
                return False
        return True

    def _write(self,path,value):
        """Write through an open transaction; refuse an unguarded write."""
        binding = getattr(self.__active, "binding", None)
        if binding is None:
            raise RuntimeError("delivery_job_write_outside_transaction")
        if path != self._path(value['job_id']):
            raise ValueError("delivery_job_scope_mismatch")
        binding.write(value)

    @contextmanager
    def transaction(self):
        """Open the only writable scope; it is closed when the block exits."""
        binding = _DeliveryJobTransaction(self)
        previous = getattr(self.__active, "binding", None)
        self.__active.binding = binding
        try:
            yield binding
        finally:
            self.__active.binding = previous
            binding.close()

    def _persist(self, path, value):
        raw = json.dumps(value, ensure_ascii=False, allow_nan=False, indent=2).encode('utf8')
        if len(raw) > DEFAULT_SETTINGS.max_record_bytes:
            raise DeliveryJobError('delivery_reference_too_large', '交付引用超过上限；原ACK保留，不能写入不可恢复记录。')
        atomic_write_bytes(path, raw)

    def submit(self, payload, *, attempt=None):
        attempt = _DeliveryAttempt(self.execution, self.deliver_scope) if attempt is None else attempt
        if not isinstance(payload,dict) or set(payload) not in ({'bundle_id'},{'batch_id'}):
            raise DeliveryJobError('delivery_selection_invalid','只能选择原执行包或公司批。',400)
        if 'batch_id' in payload:
            batch=self.resolve_batch(payload['batch_id'])
            original=batch['entries']
            candidates=[row for row in original if row['state']=='owner_ready']
            if not candidates: raise DeliveryJobError('delivery_batch_not_ready','该批次尚无原ready范围可交付。')
        else:
            original=candidates=[{'bundle_id':payload['bundle_id']}]
        entries=[]
        for row in candidates:
            registration=self._registration(row['bundle_id'], execution=attempt.execution)
            if 'bundle_fingerprint' in row and not self._same_scope(row,registration,self.fingerprint_profile):
                raise DeliveryJobError('delivery_bundle_changed','原批次输入已变，不能交付到另一范围。')
            entries.append({**registration,'state':'selected'})
        selection={'target':self.deployment_sha256,'selection':payload,
            'entries':[(row['bundle_id'],row['bundle_fingerprint']) for row in entries]}
        if self.fingerprint_profile!=LEGACY_DEPLOYMENT_PROFILE:
            selection['deployment_fingerprint_profile']=self.fingerprint_profile
        job_id='deliveryjob_'+_digest(selection)[:32];path=self._path(job_id)
        self.state_root.mkdir(parents=True,exist_ok=True)
        try:
            with self._dispatch_lock, control_lock(self.state_root/'delivery-control.lock'):
                if path.exists():
                    return {'attached':True,'job':self.get(job_id, execution=attempt.execution),'API_requests':0}
                record={'protocol':'iqs.delivery_job/1.0.0','job_id':job_id,'deployment_sha256':self.deployment_sha256,
                    'deployment_fingerprint_profile':self.fingerprint_profile,
                    'selection':payload,'entries':entries,'state':'running','session':self.session,
                    'worker_attempt_id':uuid.uuid4().hex,
                    'created_at':_now(),'partial_batch_selection':len(candidates)!=len(original),
                    'model_calls':0,'financial_accuracy_proven':False}
                if callable(self.receiver_status):
                    record['receiver'] = None  # Frozen by actual status in the worker, outside the UI lock.
                with self.transaction() as transaction:
                    transaction.write(record)
                self._launch(job_id, record['worker_attempt_id'], attempt)
                return {'attached':False,'job':record,'status':'accepted','API_requests':0}
        except ControlBusyError as source_error:
            raise DeliveryJobError('delivery_control_busy','另一交付操作正在登记，请刷新。') from source_error

    def _launch(self, job_id, attempt_id, attempt):
        # Both callers hold _dispatch_lock and have persisted this attempt.
        try:
            thread = threading.Thread(target=self._run, args=(job_id, attempt_id, attempt), daemon=True)
            self._threads[job_id] = (attempt_id, thread)
            thread.start()
        except Exception as error:
            self._threads.pop(job_id, None)
            diagnostic = self._attempt_failure(
                error, job_id, attempt_id, "delivery.worker", code="delivery_worker_start_failed",
            )
            error.details = {"failure_diagnostic": diagnostic}
            raise

    def _attempt_failure(self, error, job_id, attempt_id, stage, *, code, substep=None, disposition="deviation"):
        with operation_scope(job_id, attempt_id, recoverable=True):
            return record_operation_failure(
                error, stage, directory=self.diagnostic_root, code=code, substep=substep,
                disposition=disposition,
            )

    def _run(self, job_id, attempt_id, attempt):
        path=self._path(job_id)
        try:
            with control_lock(path.with_suffix('.lock')):
                record=self._read(path, execution=attempt.execution)
                # A queued worker may acquire this lock only after an explicit
                # abandon, or after another worker completed the same record.
                # Terminal durable state wins over a stale in-memory schedule.
                if record['state'] in {'completed','abandoned'} or record.get('worker_attempt_id') != attempt_id:
                    return
                if self._completed_history({**record,'state':'completed'}):
                    # All original accepted outcomes were committed before a
                    # crash writing the job-level marker. Close this reference
                    # only; no current receiver or new import is involved.
                    record.update(state='completed',finished_at=record.get('finished_at') or _now())
                    with self.transaction() as transaction:
                        transaction.write(record)
                    return
                record.update(state='running',session=self.session)
                try:
                    self._check_receiver(record, execution=attempt.execution)
                except Exception as error:
                    _LOGGER.debug("Delivery receiver check failed for %s", job_id, exc_info=True)
                    code = getattr(error, "code", "delivery_receiver_unavailable")
                    record["failure_diagnostic"] = self._attempt_failure(
                        error, job_id, attempt_id, "delivery.receiver", code=code,
                    )
                    for entry in record['entries']:
                        if entry['state'] != 'delivered':
                            entry.update(state='pending', error_code=getattr(error, 'code', 'delivery_receiver_unavailable'))
                    record.update(state='partial',finished_at=_now())
                    with self.transaction() as transaction:
                        transaction.write(record)
                    return
                with self.transaction() as transaction:
                    transaction.write(record)
                for entry in record['entries']:
                    if entry['state']=='delivered': continue
                    try:
                        current=self._registration(entry['bundle_id'], execution=attempt.execution)
                        if not self._same_scope(entry,current,record.get('deployment_fingerprint_profile',LEGACY_DEPLOYMENT_PROFILE)):
                            raise DeliveryJobError('delivery_bundle_changed','交付输入发生变化。')
                        entry.update(state='importing')
                        with self.transaction() as transaction:
                            transaction.write(record)
                        scope_attempt = f"{attempt_id}.{entry['bundle_id']}"
                        with operation_scope(job_id, scope_attempt, recoverable=True):
                            outcome = attempt.deliver(entry["bundle_id"])
                        items=outcome.get('items',[])
                        summary={'status':outcome['status'],'package_count':len(items),
                            'delivered_packages':sum(row.get('ack_reconciliation',{}).get('status')=='delivered' for row in items),
                            'error_codes':sorted({str(row['error_code'])[:100] for row in items if row.get('error_code')})[:20],
                            'details_owner':'Original StockWiki ACK and StockQA outbox; not copied to this job'}
                        entry.update(state='delivered' if outcome['status']=='delivered' else 'pending',
                            outcome=summary,observed_at=_now())
                    except Exception as exc:
                        _LOGGER.debug("Delivery scope failed for %s (%s)", job_id, entry.get("bundle_id"), exc_info=True)
                        code = getattr(exc, "code", "delivery_interrupted")
                        diagnostic = self._attempt_failure(
                            exc, job_id, attempt_id, "delivery.scope", code=code, substep=entry["bundle_id"],
                        )
                        entry.update(state='pending', error_code=code, observed_at=_now(), failure_diagnostic=diagnostic)
                    with self.transaction() as transaction:
                        transaction.write(record)
                record.update(state='completed' if all(row['state']=='delivered' for row in record['entries']) else 'partial',finished_at=_now())
                with self.transaction() as transaction:
                    transaction.write(record)
        except Exception as error:
            _LOGGER.debug("Delivery worker run failed for %s", job_id, exc_info=True)
            self._attempt_failure(
                error, job_id, attempt_id, "delivery.worker",
                code=getattr(error, "code", "delivery_worker_unconfirmed"),
            )
        finally:
            with self._dispatch_lock:
                if self._threads.get(job_id, (None, None))[1] is threading.current_thread():
                    self._threads.pop(job_id)

    def _has_worker(self, job_id, attempt_id):
        worker = self._threads.get(job_id)
        return worker is not None and worker[0] == attempt_id and worker[1].is_alive()

    def get(self,job_id,*,execution=None):
        with self._dispatch_lock:
            record = self._read(self._path(job_id), allow_completed_history=True, execution=execution)
            # Historical receipts used the session as the observation key.
            attempt_id = record.get('worker_attempt_id', record.get('session'))
            orphaned = record['state'] == 'running' and (
                record['session'] != self.session or not self._has_worker(job_id, attempt_id)
            )
        if orphaned:
            record["state"] = "needs_original_inspection"
            diagnostic = read_owned_operation_failure(self.diagnostic_root, job_id, attempt_id, "delivery.worker")
            record["failure_diagnostic"] = diagnostic or self._attempt_failure(
                None, job_id, attempt_id, "delivery.recovery", code="worker_state_unknown", disposition="unknown",
            )
        record['allowed_actions']=['resume','abandon'] if record['state'] in {'partial','needs_original_inspection'} else []
        record['counts']={'scopes':len(record['entries']),'delivered_scopes':sum(row['state']=='delivered' for row in record['entries'])}
        record['notice']='交付只复用原封存字节与ACK；completed表示所选范围已对账，不等于全池或金融审查通过。'
        if record.get('read_only_history'):
            record['notice']='无法核实原接收目标，此处只读保留历史交付记录；当前部署未重验原ACK，不能据此恢复、导入或认定当前范围完成。原sealed包仍可独立导出。'
        return record

    def list(self, *, execution=None):
        paths=list(self.state_root.glob('deliveryjob_*.json')) if self.state_root.exists() else []
        metadata_errors=set()
        timestamps={}
        for path in paths:
            try:
                timestamps[path]=path.stat().st_mtime
            except OSError:
                metadata_errors.add(path)
                timestamps[path]=float('inf')
        paths.sort(key=lambda p:(timestamps[p],p.name),reverse=True)
        jobs=[]
        for path in paths[:50]:
            try:
                if path in metadata_errors:
                    raise DeliveryJobError('delivery_reference_unreadable','交付引用元数据暂不可读。')
                jobs.append(self.get(path.stem, execution=execution))
            except DeliveryJobError as error:
                jobs.append({'job_id':path.stem,'state':'needs_original_inspection',
                    'reference_error':error.code,'allowed_actions':[],
                    'current_target_verified':False,'notice':'该引用不可读取或目标已变；不隐藏其他记录，不自动重做。'})
        return {'jobs':jobs,'total':len(paths),'API_requests':0}

    def active(self, *, compatible_target_sha256=None):
        if not self.state_root.exists():return False
        for path in self.state_root.glob('deliveryjob_*.json'):
            try:
                record=self.get(path.stem)
                if record.get('read_only_history') and record.get('persisted_state') in {'running','partial'}:
                    return True  # Unknown old receiver is not a new import destination.
                if (record['state']=='partial' and record.get('deployment_fingerprint_profile')==STABLE_DEPLOYMENT_PROFILE
                    and compatible_target_sha256==self.deployment_sha256):
                    continue  # No I/O is running; changing future scans preserves this exact destination.
                if record['state'] in {'running','partial','needs_original_inspection'}:return True
            except DeliveryJobError:
                return True
        return False

    def control(self,job_id,action,*,attempt=None):
        attempt = _DeliveryAttempt(self.execution, self.deliver_scope) if attempt is None else attempt
        if action not in {'resume','abandon'}: raise DeliveryJobError('delivery_action_invalid','不支持该交付操作。',400)
        path=self._path(job_id)
        try:
            with self._dispatch_lock:
                with control_lock(path.with_suffix('.lock')):
                    record=self._read(path, execution=attempt.execution)
                    if record['state'] in {'completed','abandoned'}:
                        return self.get(job_id, execution=attempt.execution)
                    if action=='abandon':
                        record.update(state='abandoned',abandoned_at=_now())
                    else:
                        if record['state'] == 'running' and self._has_worker(job_id, record.get('worker_attempt_id')):
                            return self.get(job_id, execution=attempt.execution)
                        # The lease session can outlive retries. Allocate a new
                        # durable occurrence only when actually scheduling work.
                        record.update(state='running', session=self.session, worker_attempt_id=uuid.uuid4().hex)
                    with self.transaction() as transaction:
                        transaction.write(record)
                if action=='resume':
                    self._launch(job_id, record['worker_attempt_id'], attempt)
            return self.get(job_id, execution=attempt.execution)
        except ControlBusyError as source_error:
            raise DeliveryJobError('delivery_still_running','原交付仍在进行，请等其安全完成，不重复派发。') from source_error


class _DeliveryJobTransaction:
    """One closed-on-exit write scope for a delivery job reference."""

    def __init__(self, jobs: DeliveryJobs):
        self.__jobs = jobs
        self.__closed = False

    def close(self) -> None:
        self.__closed = True

    def write(self, record: dict) -> None:
        if self.__closed:
            raise RuntimeError("delivery_job_transaction_closed")
        self.__jobs._persist(self.__jobs._path(record['job_id']), record)
