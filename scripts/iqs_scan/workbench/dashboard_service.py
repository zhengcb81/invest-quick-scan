"""Configuration and native owner lifecycle for the local workbench."""

from __future__ import annotations

from copy import deepcopy
from functools import partial
import hashlib
import json
import os
from pathlib import Path
import secrets
import threading
import time
from urllib.parse import urlsplit

from ..foundation.api import operation_state_root, record_operation_failure
from .dashboard_configuration import ROOT, ProductError, defaults, redact, validate_config
from .dashboard_deployment import DashboardDeployment
from .dashboard_import_delivery import apply_import
from .dashboard_iqs_link import normalize_loopback_origin
from .dashboard_locks import control_lock, ControlBusyError
from .dashboard_request_context import RequestContext, bind_response_diagnostics, response_diagnostic_root
from .dashboard_requests import DashboardRequest, ResultSnapshots, record_partial_failure, setup_view

__all__ = ["DashboardService", "ProductError", "ROOT", "defaults", "redact", "validate_config"]

class DashboardService:
    def __init__(self, root=ROOT, config_path=None, owner_factory=None, execution_factory=None, prepare_factory=None,
                 return_bridge_factory=None):
        self.root = Path(root).resolve()
        self.config_path = Path(config_path or self.root/'config/dashboard.local.json').resolve()
        self.csrf_token = secrets.token_urlsafe(32)
        self._lock = threading.RLock()
        self._commands_in_flight = 0
        self._owner_factory, self._execution_factory = owner_factory, execution_factory
        self._prepare_factory = prepare_factory
        self._return_bridge_factory = return_bridge_factory
        self.__config = None
        self._config_revision = None
        self._deployment = None
        self._runtime_origin = None
        try:
            self._load()
        except (ProductError, OSError) as error:
            code = error.code if isinstance(error, ProductError) else "dashboard_config_unreadable"
            record_operation_failure(error, "dashboard.config", code=code,
                                     refusal=isinstance(error, ProductError) and error.status < 500,
                                     directory=operation_state_root(self.root / "runs"))
            raise

    @property
    def config(self):
        """A detached view for callers composing a new configuration."""
        with self._lock:
            return deepcopy(self.__config)

    def _load(self, *, inactive_checked_config=None, keep_active_revision=False):
        raw = self.config_path.read_bytes() if self.config_path.is_file() else b''
        revision = hashlib.sha256(raw).hexdigest()
        if revision == self._config_revision:
            return
        try:
            supplied = json.loads(raw.decode('utf-8-sig')) if raw else {}
        except (ValueError, UnicodeError) as exc:
            raise ProductError('config_invalid_json', '连接配置不是有效UTF-8 JSON。') from exc
        config = validate_config(supplied, self.root)
        old = self.__config
        additive = old is not None and self._append_only(old, config)
        if old is not None and not additive:
            if keep_active_revision and self._commands_in_flight:
                return
            if config != inactive_checked_config:
                self._assert_inactive(next_config=config)
            self._deployment.close_batch()
        if additive:
            self._deployment = self._deployment.with_added_bundles(config)
        else:
            self._deployment = DashboardDeployment(
                self.root, config, owner_factory=self._owner_factory,
                execution_factory=self._execution_factory, prepare_factory=self._prepare_factory,
                return_bridge_factory=self._return_bridge_factory, on_prepared=self._register_prepared,
                deliver_scope=self._deliver_scope, resolve_batch=self._delivery_batch,
            )
        self.__config = config
        self._config_revision = revision
        self._snapshots = ResultSnapshots()

    @staticmethod
    def _append_only(old, new):
        maps = {'execution_bundles', 'import_bundles'}
        return ({k:v for k,v in old.items() if k not in maps} == {k:v for k,v in new.items() if k not in maps}
            and all(all(new[key].get(name) == row for name, row in old[key].items()) for key in maps))


    def _assert_inactive(self, *, next_config=None):
        if self._commands_in_flight:
            raise ProductError('execution_active', '原操作正在处理，请等当前操作结束再切换工作区。', 409)
        self._deployment.assert_inactive(next_config)

    def _gateway(self, kind):
        return self._deployment.gateway(kind)

    def _preparer(self):
        return self._deployment.preparer()

    def _preparation_jobs(self):
        return self._deployment.preparation_jobs()

    def _delivery_jobs(self):
        return self._deployment.delivery_jobs()

    def _delivery_batch(self, batch_id):
        with self._lock:
            batch = self._deployment.batches()
        return batch.get(batch_id)

    def _deliver_scope(self, bundle_id):
        # Capture trusted local references briefly; all slow native I/O runs
        # OUTSIDE the service lock. Active delivery jobs forbid target switches.
        with self._lock:
            config = {**deepcopy(self.__config), 'iqs_root': str(self.root)}
            config['bundles'] = config['execution_bundles']
        from .dashboard_execution import ExecutionGateway
        from .dashboard_owner import OwnerGateway
        execution=(self._execution_factory or ExecutionGateway)(config)
        owner_factory=self._owner_factory or OwnerGateway
        log_failure = partial(record_partial_failure, directory=config["state_root"])
        outcomes=[];recovered=set();referenced=[];original=[]
        # Read accepted ACKs before rebuilding optional UI export archives. A
        # process may have died after receiver commit but before local ACK save.
        # Native StockQA still validates the exact original package and target.
        if callable(getattr(execution,'delivery_receivers',None)):
            try:
                snapshot=execution.delivery_receivers(bundle_id)
                referenced=[row['question_id'] for row in snapshot.get('items',[]) if row.get('status')=='referenced']
                original=snapshot.get('consumers',[])
                owner=owner_factory({**config,'bundles':{}})
                receiver=owner.status()
                target={'component':'StockWiki','namespace':'quick_scan','store_id':receiver.get('store_id')}
                groups={}
                for row in original:
                    if (receiver.get('available') and target['store_id'] and row.get('consumer')==target
                        and row.get('package_id') and row.get('observation_id') and row.get('work_store')):
                        groups.setdefault((row['work_store'],row['package_id']),[]).append(row)
                for (ledger,package_id),rows in groups.items():
                    try:
                        mapping={row['observation_id']:row['work_item_id'] for row in rows}
                        acks=[row['ack'] for row in owner.delivery_status(package_id).get('receipts',[])
                            if isinstance(row.get('ack'),dict) and row['ack'].get('observation_id') in mapping
                            and row['ack'].get('status') in {'accepted','already_present'}]
                        if not acks: continue
                        result=execution.acknowledge_delivery({'work_store':ledger,'work_item_ids':mapping},{'acks':acks})
                        done={row['work_item_id'] for row in result.get('items',[]) if row.get('state')=='delivered'}
                        if result.get('status')=='delivered': done.update(mapping.values())
                        recovered.update(done)
                        if set(mapping.values()) <= done:
                            outcomes.append({'package_id':package_id,'status':'already_present',
                                'ack_reconciliation':result})
                    except Exception as exc:
                        log_failure(exc, 'delivery.ack.lookup')
                        # Missing/unusable ACKs retain the established import
                        # path; a successful sibling ACK is already durable.
                        continue
            except Exception as exc:
                log_failure(exc, 'delivery.receivers.lookup')
        if original and all(row['work_item_id'] in recovered for row in original):
            return {'status':'delivered','items':outcomes,'referenced_question_ids':referenced,
                'API_requests':0,'financial_accuracy_proven':False}
        try:
            exported=execution.export_delivery({'bundle_id':bundle_id})
        except Exception as exc:
            if not recovered: raise
            outcomes.append({'status':'pending','error_code':getattr(exc,'code','delivery_interrupted'),
                             'failure_diagnostic': log_failure(exc, 'delivery.export')})
            return {'status':'partial','items':outcomes,'referenced_question_ids':referenced,
                'API_requests':0,'financial_accuracy_proven':False}
        for name,bundle in exported['import_bundles'].items():
            if bundle.get('work_item_ids') and set(bundle['work_item_ids'].values()) <= recovered:
                continue
            try:
                owner=owner_factory({**config,'bundles':{name:bundle}})
                result=apply_import(owner,bundle,{'bundle_id':name},execution=execution,
                    workspace=config['workspace_root'],record_failure=log_failure,automatic=True)
                outcomes.append({'bundle_id':name,'status':result.get('status'),
                    'package_id':result.get('receipt',{}).get('package_id'),
                    'ack_reconciliation':result.get('ack_reconciliation')})
            except Exception as exc:
                outcomes.append({'bundle_id':name,'status':'pending','error_code':getattr(exc,'code','delivery_interrupted'),
                                 'failure_diagnostic': log_failure(exc, 'delivery.import')})
        referenced=exported.get('referenced_question_ids',[])
        reference_only=(bool(referenced) and not exported['import_bundles']
            and len(exported['items'])==len(referenced)
            and all(row.get('status')=='referenced' for row in exported['items']))
        delivered=(bool(outcomes) or reference_only) and exported['status']=='exported' and all(row.get('ack_reconciliation',{}).get('status')=='delivered' for row in outcomes)
        return {'status':'delivered' if delivered else 'partial' if outcomes else 'pending','items':outcomes,
            'referenced_question_ids':referenced,
            'API_requests':0,'financial_accuracy_proven':False}

    def _register_prepared(self, result, deployment):
        with self._lock:
            self._load()
            if deployment != {k:v for k,v in self.__config.items() if k not in {'execution_bundles','import_bundles'}}:
                raise ProductError('preparation_target_changed', '原准备已保留，但工作区或策略已变化，不能登记到新目标。', 409)
            rows = result.get('execution_bundles')
            cached=result.get('cached_scopes',[])
            count=result.get('cached_question_count',0)
            if result.get('status')=='cached':
                valid_scopes=(isinstance(cached,list) and bool(cached) and all(isinstance(scope,dict)
                    and isinstance(scope.get('items'),list) and isinstance(scope.get('subject_ref'),dict)
                    and type(scope.get('question_count')) is int and scope['question_count']==len(scope['items']) for scope in cached))
                items=[item for scope in cached for item in scope['items']] if valid_scopes else []
                ids=[item.get('question_id') for item in items if isinstance(item,dict)]
                if (rows!=[] or not cached or type(count) is not int or count<=0 or len(items)!=count
                    or type(result.get('question_count_total')) is not int or result['question_count_total']!=count or len(ids)!=count
                    or any(not isinstance(q,str) or not q for q in ids)
                    or len(set(ids))!=count
                    or any(not isinstance(item.get('observation_id'),str) or not item['observation_id'] for item in items)):
                    raise ProductError('preparation_result_invalid','缓存完成需要逐题原观察引用，空范围不能算成功。',409)
                return {'bundle_ids':[],'question_count_total':count,'cached_question_count':count,'API_requests':0}
            if result.get('status') != 'prepared' or not isinstance(rows, list) or not rows:
                raise ProductError('preparation_result_invalid', '原准备没有完整的执行范围集合。', 409)
            config = {**self.__config, 'execution_bundles':dict(self.__config['execution_bundles'])}
            ids = []
            for row in rows:
                name, bundle = row['bundle_id'], row['execution_bundle']
                if name in ids or name in config['execution_bundles'] and config['execution_bundles'][name] != bundle:
                    raise ProductError('prepared_bundle_conflict', '同ID原执行包已存在且内容不同。', 409)
                ids.append(name)
                config['execution_bundles'][name] = bundle
            config = validate_config(config, self.root)
            self._save_config(config)
            return {'bundle_ids':ids, 'question_count_total':result.get('question_count_total'),
                **({'cached_question_count':count} if count else {}),'API_requests':0}

    def _save_config(self, config, *, inactive_checked=False):
        self.config_path.parent.mkdir(parents=True, exist_ok=True)
        try:
            with control_lock(self.config_path.with_name(self.config_path.name+'.lock')):
                current = self.config_path.read_bytes() if self.config_path.is_file() else b''
                if hashlib.sha256(current).hexdigest() != self._config_revision:
                    raise ProductError('stale_setup', '连接配置已变化，请刷新重试；原准备不会重做。', 409)
                temporary = self.config_path.with_name(self.config_path.name+'.'+secrets.token_hex(8)+'.tmp')
                try:
                    temporary.write_text(json.dumps(config, ensure_ascii=False, indent=2)+'\n', encoding='utf8')
                    os.replace(temporary, self.config_path)
                finally:
                    temporary.unlink(missing_ok=True)
        except ControlBusyError as source_error:
            raise ProductError('setup_busy','另一个服务正在保存连接，刷新后重试；原准备结果保留。',409) from source_error
        # The locked setup path already checked inactivity before writing.
        # A different externally loaded configuration must still be checked.
        self._load(inactive_checked_config=config if inactive_checked else None)

    def bind_runtime_origin(self, origin):
        """G-IQS-01: record the address this process actually bound.

        The launcher only knows the port after `find_free_port`, so the origin
        cannot come from configuration alone. An explicit `dashboard_origin`
        still wins: a deliberately fixed deployment address must never be
        replaced by discovery. An unusable value is ignored rather than stored.
        """
        value = normalize_loopback_origin(origin)
        self._runtime_origin = value
        return value

    def _setup(self, body=None):
        if body is None:
            return setup_view(self.__config, self._config_revision, self.config_path)
        if set(body) != {'config', 'revision_sha256'}:
            raise ProductError('invalid_setup_request', '提交config与revision_sha256。')
        current = self.config_path.read_bytes() if self.config_path.is_file() else b''
        if body['revision_sha256'] != hashlib.sha256(current).hexdigest():
            raise ProductError('stale_setup', '连接配置已变化，请刷新后再保存。', 409)
        config = validate_config(body['config'], self.root)
        if current and config == self.__config:
            return self._setup()  # No write, reconfiguration or interruption.
        self._gateway('execution')  # Include persisted references on first access.
        self._assert_inactive(next_config=config)
        self._save_config(config, inactive_checked=True)
        return self._setup()

    def record_transport_refusal(self, code, *, error=None):
        return record_operation_failure(error, "http.transport", code=code, refusal=True,
                                        directory=self.__config["state_root"])

    def record_transport_delivery_failure(self, status, *, error):
        return record_operation_failure(error, "http.response", code="response_delivery_failed",
                                        directory=response_diagnostic_root(self.__config["state_root"]), substep=f"status-{status}")


    def dispatch(self, method, target, body=None):
        """Return an HTTP status and JSON envelope; authentication is transport-owned."""
        started = time.monotonic()
        registered = False
        body = {} if body is None else body
        diagnostic_root = self.__config["state_root"]
        try:
            path = urlsplit(target).path.rstrip('/')
            with self._lock:
                diagnostic_root = self.__config["state_root"]
                self._load(keep_active_revision=method == 'GET')
                diagnostic_root = self.__config["state_root"]
                bind_response_diagnostics(diagnostic_root)
                if method == 'PUT' and path == '/api/product/setup':
                    if not isinstance(body, dict):
                        raise ProductError('invalid_body', '请求内容必须是JSON对象。')
                    result = self._setup(body)
                    request = None
                else:
                    context = RequestContext.capture(
                        self.__config, self._config_revision, self.config_path, self.csrf_token, self._runtime_origin,
                    )
                    request = DashboardRequest(context, self._deployment.request_ports(), self._snapshots)
                    read_only_post = method == 'POST' and path.removeprefix('/api/product/') in {
                        'prepare/preview', 'tasks/preview', 'batches/preview', 'universe/preview', 'import/preview'}
                    if method != 'GET' and not read_only_post:
                        self._commands_in_flight += 1
                        registered = True
            if request is not None:
                result = request.dispatch(method, target, body)
            return 200, {'ok': True, 'data': redact(result), 'elapsed_ms': round((time.monotonic()-started)*1000)}
        except Exception as exc:
            bind_response_diagnostics(diagnostic_root)
            known = isinstance(exc, ProductError) or hasattr(exc, "code")
            status = getattr(exc, "status", 500) if known else 500
            code = getattr(exc, "code", "internal_error")
            details = dict(getattr(exc, "details", {}) or {})
            source = details.get("failure_diagnostic")
            if not isinstance(source, dict) or not source.get("recorded"):
                source = record_operation_failure(exc, "http.request", code=code, refusal=status < 500,
                                                  directory=diagnostic_root)
            details["failure_diagnostic"] = {"recorded": source["recorded"], "details_ref": source.get("details_ref")}
            return status, {"ok": False, "error": {
                "code": code, "message": str(exc)[:500] if known else "本地组件处理失败，请检查doctor与组件状态。",
                "details": redact(details)}}
        finally:
            if registered:
                with self._lock:
                    self._commands_in_flight -= 1
