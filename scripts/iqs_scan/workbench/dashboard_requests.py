"""Route one product request through its captured configuration and owners."""

from __future__ import annotations

from copy import deepcopy
from functools import partial
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import threading
import time
from urllib.parse import parse_qs, urlsplit

from ..foundation.api import record_operation_failure
from .dashboard_assessment_views import AssessmentViews, pin_company_result_route
from .dashboard_configuration import ProductError, reject_credentials
from .dashboard_import_delivery import apply_import
from .dashboard_job_facade import (
    LIMITS_REF_REGISTRY, MAPPING_VERSION, WIRE_PROTOCOL, OWNER_JOB_ID_PATTERN as JOB_ID_PATTERN,
)
from .dashboard_membership_request import (
    apply_keyed_membership, preview_keyed_membership,
    membership_history as read_membership_history, membership_request_read as read_membership_request,
)


def setup_view(config, revision, path):
    return {'config': config, 'revision_sha256': revision, 'editable': True,
            'config_path': str(path), 'credential_values_returned': False}


def record_partial_failure(error, stage, directory):
    failure = record_operation_failure(error, stage, code=getattr(error, "code", "owner_unavailable"),
                                       directory=directory)
    return {"recorded": failure["recorded"], "details_ref": failure.get("details_ref")}


class ResultSnapshots:
    """Ephemeral pagination state for one configuration revision."""

    def __init__(self):
        self._entries = {}
        self._lock = threading.Lock()

    def read(self, token, fingerprint, revision, offset):
        with self._lock:
            now = time.monotonic()
            for key, entry in tuple(self._entries.items()):
                if now - entry["time"] >= 900:
                    self._entries.pop(key)
            if token:
                entry = self._entries.get(token)
                if (entry is None or entry["fingerprint"] != fingerprint
                        or entry.get("config_revision") != revision):
                    raise ProductError("snapshot_expired", "筛选快照已过期或条件已变化，请从第一页刷新。", 409)
                return deepcopy(entry["snapshot"])
            if offset:
                raise ProductError("snapshot_required", "翻页须使用第一页返回的筛选快照。", 409)
            return None

    def retain(self, token, snapshot, fingerprint, revision):
        with self._lock:
            if not token:
                if len(self._entries) >= 128:
                    self._entries.pop(next(iter(self._entries)))
                token = secrets.token_urlsafe(24)
            self._entries[token] = {"snapshot": deepcopy(snapshot), "fingerprint": fingerprint,
                                    "config_revision": revision, "time": time.monotonic()}
            return token


class DashboardRequest:
    def __init__(self, context, ports, snapshots):
        self.context = context
        self.config = context.configuration()
        self.ports = ports
        self.snapshots = snapshots
        self.assessments = AssessmentViews(
            owner=partial(ports.gateway, "owner"), return_bridge=ports.return_verifier,
            origin=context.origin, record_failure=self._record_partial_failure,
        )

    def _record_partial_failure(self, error, stage):
        return record_partial_failure(error, stage, self.context.diagnostic_root)

    def _safe_status(self, kind):
        try:
            return self.ports.gateway(kind).status()
        except Exception as exc:
            return {"available": False, "blocked_reasons": [getattr(exc, "code", "owner_unavailable")],
                    "failure_diagnostic": self._record_partial_failure(exc, "status." + kind),
                    "message": "组件状态暂不可用。"}

    def setup_view(self):
        return setup_view(self.config, self.context.revision, self.context.config_path)

    def dispatch(self, method, target, body):
        parsed = urlsplit(target)
        path = parsed.path.removeprefix('/api/product/').rstrip('/')
        query = {k: values[-1] for k, values in parse_qs(parsed.query).items()}
        raw_query = parse_qs(parsed.query, keep_blank_values=True)
        if not parsed.path.startswith('/api/product/'):
            raise ProductError('not_found', '未找到接口。', 404)
        if not isinstance(body, dict):
            raise ProductError('invalid_body', '请求内容必须是JSON对象。')
        if method == 'GET':
            if path == 'delivery/jobs':
                return self.ports.delivery_jobs().list()
            if path == 'jobs':
                return self.ports.job_facade().list_jobs(cursor=query.get('cursor'),
                    limit=query.get('limit', 50))
            # Keep the public command-binding fallback reachable: adapters may
            # first probe an owner_job_id and, on owner_job_id_invalid, resolve
            # the same value as a Dashboard command_id through jobs/commands/.
            # The facade remains the authority that validates owner job IDs.
            match = re.fullmatch(r'jobs/([A-Za-z0-9][A-Za-z0-9._:\-]{0,127})', path)
            if match:
                return self.ports.job_facade().get_status(match[1])
            match = re.fullmatch(r'jobs/commands/([A-Za-z0-9][A-Za-z0-9._:\-]{0,127})', path)
            if match:
                return self.ports.job_facade().get_command(match[1])
            if path == 'prepare/status':
                return self.ports.preparer().status()
            if path == 'prepare/jobs':
                return self.ports.preparation_jobs().list()
            match = re.fullmatch(r'prepare/jobs/(prepjob_[a-f0-9]{32})', path)
            if match:
                return self.ports.preparation_jobs().get(match[1])
            if path == 'batches':
                try:
                    return self.ports.batches().list(limit=int(query.get('limit',50)), offset=int(query.get('offset',0)))
                except ValueError as exc:
                    if hasattr(exc, 'code'): raise
                    raise ProductError('invalid_query','批任务分页无效。') from exc
            if path == 'status':
                owner, execution = self._safe_status('owner'), self._safe_status('execution')
                owner['registered_import_bundles'] = [{'bundle_id': name, 'entity_id': item.get('entity_id')}
                    for name, item in self.config['import_bundles'].items()]
                return {'api_version': '1.0.0', 'csrf_token': self.context.csrf_token,
                    'owner': owner, 'execution': execution, 'data': {'workspace_kind': self.config['workspace_kind'],
                    'workspace_label': self.config['workspace_label'], 'workspace_root': self.config['workspace_root']},
                    'read_has_model_calls': False,
                    # OWNERPKG-INVEST-QUICK-SCAN-01: the public job façade rides
                    # the same origin, transport guards and envelope as this
                    # control plane; this block is its route discovery record.
                    'owner_job_facade': {'wire_protocol': WIRE_PROTOCOL,
                        'mapping_version': MAPPING_VERSION,
                        'routes': {'submit': 'POST jobs/submit',
                                   'status': 'GET jobs/{owner_job_id}',
                                   'actions': 'GET jobs/{owner_job_id} via job_view.allowed_actions',
                                   'act': 'POST jobs/{owner_job_id}/{cancel|resume|retry|reconcile}',
                                   'list': 'GET jobs?cursor&limit',
                                   'command_binding': 'GET jobs/commands/{command_id}'},
                        'limits_ref_registry': sorted(key for key in LIMITS_REF_REGISTRY if key),
                        'job_id_kinds': [kind for kind in ('run', 'prepjob', 'deliveryjob', 'batch')]}}
            if path == 'setup':
                return self.setup_view()
            if path == 'settings':
                return self.ports.gateway('execution').settings()
            if path == 'tasks':
                try:
                    limit, offset = int(query.get('limit', 50)), int(query.get('offset', 0))
                except ValueError as source_error:
                    raise ProductError('invalid_query', '任务分页无效。') from source_error
                return self.ports.gateway('execution').tasks(inspect_owner=False, limit=limit, offset=offset)
            if path == 'doctor':
                owner, execution = self._safe_status('owner'), self._safe_status('execution')
                checks = [{'id': 'StockWiki', 'status': 'available' if owner.get('available') else 'blocked',
                    'message': '原身份与观察库可读' if owner.get('available') else owner.get('error', {}).get('code', 'owner_unavailable')},
                    {'id': 'StockQA', 'status': 'available' if execution.get('available') else 'blocked',
                     'message': '已登记原执行包部署文件可用，仍需逐包原预检' if execution.get('available') else '没有完整登记的执行包；先按部署说明准备原输入'},
                    {'id': 'model_policy', 'status': 'present' if self.config.get('model_policy_path') and Path(self.config['model_policy_path']).is_file() else 'missing',
                     'message': '仅检查原配置文件存在；模型顺序/预算由设置和原预检校验'}]
                blocked = [check['id'] for check in checks if check['status'] in {'blocked', 'missing'}]
                return {'owner': owner, 'execution': execution, 'checks': checks,
                    'ready': not blocked, 'blocked_reasons': blocked, 'paid_connectivity_tested': False,
                    'environment_presence': {name: bool(os.environ.get(name)) for name in (
                        'MIMO_API_KEY', 'MIMO_PLAN_API_KEY', 'MINIMAX_API_KEY', 'DEEPSEEK_API_KEY',
                        'ZAI_API_KEY', 'BRAVE_API_KEY', 'TAVILY_API_KEY')},
                    'configuration': self.setup_view(), 'API_requests': 0, 'network_calls': 0}
            if path == 'results':
                try:
                    limit, offset = int(query.get('limit', 50)), int(query.get('offset', 0))
                    filters = json.loads(query.get('filters', '{}'))
                    conditions = json.loads(query.get('conditions', '[]'))
                    combine = query.get('condition_combine', 'all')
                    if not isinstance(filters, dict) or not isinstance(conditions, list) or len(conditions) > 100 or combine not in {'all', 'any'} or not 1 <= limit <= 100 or offset < 0:
                        raise ValueError('bounds')
                except (ValueError, TypeError) as source_error:
                    raise ProductError('invalid_query', '分页或筛选条件无效。') from source_error
                selection = {'query': query.get('query', ''), 'filters': filters, 'conditions': conditions,
                    'condition_combine': combine, 'view': query.get('view', 'all_relevant'), 'limit': limit}
                fingerprint = hashlib.sha256(json.dumps(selection, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
                token = query.get('snapshot_token')
                snapshot = self.snapshots.read(token, fingerprint, self.context.revision, offset)
                result = self.ports.gateway('owner').search(selection['query'], limit, offset,
                    filters=filters, conditions=conditions or None, condition_combine=combine,
                    view=selection['view'], snapshot=snapshot)
                if isinstance(result, dict) and isinstance(result.get('snapshot'), dict):
                    result['snapshot_token'] = self.snapshots.retain(
                        token, result['snapshot'], fingerprint, self.context.revision)
                return result
            if path == 'coverage':
                return self.ports.gateway('owner').coverage()
            if path == 'entity-view':
                entity_id = query.get('id', query.get('entity_id', ''))
                if not entity_id:
                    raise ProductError('entity_required', '请选择已注册公司。')
                # CROSS-ID-DASHBOARD-RETURN: the UI's primary read gets the same
                # parallel prefetch as the entity route.
                prefetch = self.assessments.prefetch_entity_link_context(entity_id, query.get('return'))
                try:
                    result = self.ports.gateway('owner').entity_view(entity_id)
                finally:
                    if prefetch is not None:
                        prefetch['pool'].shutdown(wait=False)
                # CROSS-ID-DASHBOARD-RETURN: the UI composes its own back entry
                # from the same entity-scoped declaration the Dashboard reads.
                # The declaration rides at the TOP level so the projected
                # `entity` payload stays byte-identical to the plain entity
                # route; a cross-workspace return is confirmed here under the
                # identical StockWiki mapping rule (or degrades identically).
                if isinstance(result, dict):
                    result['iqs_link'] = self.assessments.iqs_link(entity_id, query.get('return'), prefetch=prefetch)
                return result
            if path in {'entity', 'history', 'facts'}:
                entity_id = query.get('id', query.get('entity_id', ''))
                if not entity_id:
                    raise ProductError('entity_required', '请选择已注册公司。')
                # CROSS-ID-DASHBOARD-RETURN: the link declaration's independent
                # reads start before the slow owner entity read and are joined
                # by `_iqs_link`; the route decision is unchanged.
                prefetch = self.assessments.prefetch_entity_link_context(entity_id, query.get('return')) if path == 'entity' else None
                try:
                    result = getattr(self.ports.gateway('owner'), path)(entity_id)
                finally:
                    if prefetch is not None:
                        prefetch['pool'].shutdown(wait=False)
                if path == 'entity':
                    # G-IQS-01: the frozen `IQSLink` travels with the entity so
                    # a consumer reads one declaration instead of guessing. An
                    # unconfigured or unreadable owner still yields an explicit
                    # link whose `unavailable`/`unreadable` reason says which
                    # it was, rather than a null the UI would misread as "no
                    # declaration".
                    #
                    # B03 LIVE-OWNER-VERIFY-REPAIR-01: this declaration must be
                    # present on the entity route. Without it the Dashboard
                    # `get_result` composition falls back to the legacy partial
                    # declaration and the composed deep link loses the latest
                    # company result's `result_id` pin, the first-observation
                    # anchor and the return context. The declaration is
                    # entity-scoped by construction (see `_iqs_link`), so it is
                    # rebuilt for THIS entity on every read and never cached
                    # across entities.
                    result['iqs_link'] = self.assessments.iqs_link(entity_id, query.get('return'), prefetch=prefetch)
                return result
            if path == 'universe':
                return self.ports.gateway('owner').universe_list(query.get('universe_id', self.config['universe_id']))
            if path == 'universe/request':
                allowed = {'universe_id', 'idempotency_key', 'request_id'}
                if set(query) - allowed or any(len(raw_query.get(key, [])) > 1 for key in allowed):
                    raise ProductError('invalid_query', '成员请求查询参数无效。')
                payload = {key: query[key] for key in allowed if key in query}
                return read_membership_request(self.ports.gateway('owner'), payload)
            if path == 'universe/history':
                allowed = {'universe_id', 'entity_id', 'limit', 'after_version', 'version_pin'}
                if set(query) - allowed or any(len(raw_query.get(key, [])) > 1 for key in allowed):
                    raise ProductError('invalid_query', '成员历史查询参数无效。')
                try:
                    limit_raw = query.get('limit', '50')
                    if (not limit_raw.isascii() or not limit_raw.isdecimal() or len(limit_raw) > 3):
                        raise ValueError('limit')
                    limit = int(limit_raw)
                    def optional_version(name):
                        value = query.get(name)
                        if value is None:
                            return None
                        if not value.isascii() or not value.isdecimal() or len(value) > 12:
                            raise ValueError(name)
                        return int(value)
                    after_version = optional_version('after_version')
                    version_pin = optional_version('version_pin')
                except ValueError as source_error:
                    raise ProductError('invalid_query', '成员历史分页或版本参数无效。') from source_error
                return read_membership_history(self.ports.gateway('owner'), {
                    'universe_id': query.get('universe_id', self.config['universe_id']),
                    'entity_id': query.get('entity_id'), 'limit': limit,
                    'after_version': after_version, 'version_pin': version_pin})
            if path == 'delivery':
                return self.ports.gateway('owner').delivery_status(query.get('package_id'))
            if path == 'link':
                entity_id = query.get('id', query.get('entity_id', ''))
                result_values = raw_query.get('result', [])
                result_id_values = raw_query.get('result_id', [])
                supplied_pin = bool(result_values or result_id_values)
                if (len(result_values) > 1 or len(result_id_values) > 1
                        or (result_values and result_id_values)
                        or (supplied_pin and (result_values + result_id_values)[0] == '')):
                    raise ProductError('invalid_query', '公司结果ID必须唯一且非空。')
                result_pin = ((result_values or result_id_values)[0]
                              if supplied_pin else None)
                pin_data = self.assessments.read_company_result(entity_id, result_pin) if result_pin else None
                result = self.assessments.iqs_link(entity_id, query.get('return'))
                if pin_data is not None:
                    result = pin_company_result_route(
                        result, pin_data['company_result'])
                return result
            if path == 'company/result':
                entity_id = query.get('id', query.get('entity_id', ''))
                if not entity_id:
                    raise ProductError('entity_required', '请选择已注册公司。')
                result_ids = raw_query.get('result_id', [])
                if len(result_ids) > 1 or (result_ids and result_ids[0] == ''):
                    raise ProductError('invalid_query', '公司结果ID必须唯一且非空。')
                result_id = result_ids[0] if result_ids else None
                return self.assessments.company_assessment_result(entity_id, result_id, query.get('return'))
            if path == 'company/history':
                entity_id = query.get('id', query.get('entity_id', ''))
                if not entity_id:
                    raise ProductError('entity_required', '请选择已注册公司。')
                try:
                    limit, offset = int(query.get('limit', 20)), int(query.get('offset', 0))
                except ValueError as source_error:
                    raise ProductError('invalid_query', '公司结果分页无效。') from source_error
                if not 1 <= limit <= 50 or offset < 0:
                    raise ProductError('invalid_query', '公司结果分页无效。')
                return self.assessments.company_assessment_history(entity_id, limit, offset)
        elif method == 'PUT':
            if path == 'settings':
                reject_credentials(body)
                return self.ports.gateway('execution').save_settings(body)
        elif method == 'POST':
            if path == 'tasks/deliver':
                return self.ports.delivery_jobs().submit(body, execution=self.ports.gateway("execution"))
            match=re.fullmatch(r'batches/([A-Za-z0-9_.-]{1,128})/deliver',path)
            if match:
                if body: raise ProductError('invalid_body','选择原公司批即可。')
                return self.ports.delivery_jobs().submit(
                    {"batch_id": match[1]}, execution=self.ports.gateway("execution"),
                )
            match=re.fullmatch(r'delivery/jobs/(deliveryjob_[a-f0-9]{32})/(resume|abandon)',path)
            if match:
                if body: raise ProductError('invalid_body','交付恢复无需额外参数。')
                return self.ports.delivery_jobs().control(*match.groups())
            if path == 'tasks/export-delivery':
                exported=self.ports.gateway('execution').export_delivery(body)
                return exported
            if path == 'prepare/preview':
                return self.ports.preparer().bank_preview(body)
            if path == 'prepare/apply':
                return self.ports.preparation_jobs().submit(body)
            match = re.fullmatch(r'prepare/jobs/(prepjob_[a-f0-9]{32})/(reconcile|abandon)', path)
            if match:
                if body: raise ProductError('invalid_body','恢复准备无需额外参数。')
                return getattr(self.ports.preparation_jobs(),match[2])(match[1])
            if path == 'batches/preview':
                return self.ports.batches().registration_preview(body, execution=self.ports.gateway("execution"))
            if path == 'batches/start':
                return self.ports.batches().start(body, execution=self.ports.gateway("execution"))
            match = re.fullmatch(r'batches/([A-Za-z0-9_.-]{1,128})/(pause|resume|abandon)', path)
            if match:
                if body: raise ProductError('invalid_body','批任务控制无需额外参数。')
                return self.ports.batches().control(*match.groups())
            if path in {'universe/preview', 'universe/apply', 'import/preview', 'import/apply'}:
                action = path.replace('/', '_')
                if path == 'import/apply':
                    bundle = self.config['import_bundles'].get(body.get('bundle_id'), {})
                    return apply_import(
                        self.ports.gateway('owner'), bundle, body,
                        execution=self.ports.gateway('execution'), workspace=self.config['workspace_root'],
                        record_failure=self._record_partial_failure,
                    )
                if path == 'universe/preview' and body.get('idempotency_key') is not None:
                    return preview_keyed_membership(self.ports.gateway('owner'), body)
                if path == 'universe/apply' and body.get('idempotency_key') is not None:
                    return apply_keyed_membership(self.ports.gateway('owner'), body)
                return getattr(self.ports.gateway('owner'), action)(body)
            if path == 'jobs/submit':
                return self.ports.job_facade().submit_run_scan(body)
            match = re.fullmatch(rf'jobs/({JOB_ID_PATTERN})/(cancel|resume|retry|reconcile)', path)
            if match:
                if not isinstance(body, dict) or set(body) != {'idempotency_key'} \
                        or not isinstance(body.get('idempotency_key'), str):
                    raise ProductError('invalid_body', 'job动作体必须是{idempotency_key}。')
                return self.ports.job_facade().act(match[1],
                    {'action': match[2], 'idempotency_key': body['idempotency_key']})
            if path in {'tasks/preview', 'tasks/start'}:
                return getattr(self.ports.gateway('execution'), path.split('/')[1])(body)
            match = re.fullmatch(r'tasks/([A-Za-z0-9_.-]{1,128})/(inspect|pause|resume|retire|seal)', path)
            if match:
                if match[2] in {'retire','seal'} and body:
                    raise ProductError('invalid_body', '该原启动控制无需额外参数。')
                return self.ports.gateway('execution').control(*match.groups())
        raise ProductError('method_or_route_not_allowed', '该接口或方法不支持。', 405)
