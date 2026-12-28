"""Domain-grouped request handlers for the workbench product API.

``DashboardRequest.dispatch`` used to be one 300-line ``if/elif`` monolith. The
route surface is unchanged byte for byte; only its composition moved here, one
handler per business domain (catalog, results, company, universe, and the write
domains). Each handler returns :data:`UNMATCHED` when the path does not belong
to it, so the dispatcher can try the next domain without duplicating the
method/path parsing.
"""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from .dashboard_assessment_views import pin_company_result_route
from .dashboard_configuration import ProductError, reject_credentials
from .dashboard_import_delivery import apply_import
from .dashboard_iqs_insights import (
    read_background_monitor,
    read_company_answers,
    read_leaderboard,
)
from .dashboard_job_facade import MAPPING_VERSION, WIRE_PROTOCOL
from .dashboard_job_facade import OWNER_JOB_ID_PATTERN as JOB_ID_PATTERN
from .dashboard_membership_request import (
    apply_keyed_membership,
    preview_keyed_membership,
)
from .dashboard_membership_request import (
    membership_history as read_membership_history,
)
from .dashboard_membership_request import (
    membership_request_read as read_membership_request,
)
from .dashboard_strategy_reports import (
    get_strategy_report,
    list_strategy_reports,
    resolve_reports_root,
)

UNMATCHED = object()


def setup_view(config, revision, path):
    return {'config': config, 'revision_sha256': revision, 'editable': True,
            'config_path': str(path), 'credential_values_returned': False}


# ------------------------------------------------------------------ dispatch
def dispatch_request(request: Any, method: str, target: str, body: Any) -> Any:
    """Resolve one captured request through the typed domain handlers."""
    parsed = urlsplit(target)
    path = parsed.path.removeprefix('/api/product/').rstrip('/')
    query = {k: values[-1] for k, values in parse_qs(parsed.query).items()}
    raw_query = parse_qs(parsed.query, keep_blank_values=True)
    if not parsed.path.startswith('/api/product/'):
        raise ProductError('not_found', '未找到接口。', 404)
    if not isinstance(body, dict):
        raise ProductError('invalid_body', '请求内容必须是JSON对象。')
    if method == 'GET':
        return _dispatch_read(request, path, query, raw_query)
    if method == 'PUT':
        return _dispatch_put(request, path, body)
    if method == 'POST':
        return _dispatch_post(request, path, body)
    raise ProductError('method_or_route_not_allowed', '该接口或方法不支持。', 405)


def _dispatch_read(request, path, query, raw_query):
    for handler in (_read_catalog, _read_results, _read_company, _read_universe):
        value = handler(request, path, query, raw_query)
        if value is not UNMATCHED:
            return value
    raise ProductError('method_or_route_not_allowed', '该接口或方法不支持。', 405)


def _dispatch_put(request, path, body):
    if path == 'settings':
        reject_credentials(body)
        return request.ports.execution.write().save_settings(body)
    if path == 'setup':
        # Reconfiguration stays owned by the service: the port re-loads the
        # active configuration under the service lock before applying it.
        return request.ports.diagnostics.setup().write(body)
    raise ProductError('method_or_route_not_allowed', '该接口或方法不支持。', 405)


def _dispatch_post(request, path, body):
    # The order matches the historical single-chain dispatch: read-only
    # previews, durable controls, then the owner-job façade.
    for handler in (_write_task_delivery, _write_prepare, _write_batches,
                    _write_membership, _write_jobs, _write_task_scan):
        value = handler(request, path, body)
        if value is not UNMATCHED:
            return value
    raise ProductError('method_or_route_not_allowed', '该接口或方法不支持。', 405)


# --------------------------------------------------------------- read domains
def _read_catalog(request, path, query, raw_query):
    """Job, batch, preparation, status and setup reads."""
    if path == 'delivery/jobs':
        return request.ports.work.delivery_jobs().list()
    if path == 'jobs':
        return request.ports.work.job_facade().list_jobs(
            cursor=query.get('cursor'), limit=query.get('limit', 50))
    # Keep the public command-binding fallback reachable: adapters may first
    # probe an owner_job_id and, on owner_job_id_invalid, resolve the same value
    # as a Dashboard command_id through jobs/commands/. The façade remains the
    # authority that validates owner job IDs.
    match = re.fullmatch(r'jobs/([A-Za-z0-9][A-Za-z0-9._:\-]{0,127})', path)
    if match:
        return request.ports.work.job_facade().get_status(match[1])
    match = re.fullmatch(r'jobs/commands/([A-Za-z0-9][A-Za-z0-9._:\-]{0,127})', path)
    if match:
        return request.ports.work.job_facade().get_command(match[1])
    if path == 'prepare/status':
        return request.ports.work.preparer().status()
    if path == 'prepare/jobs':
        return request.ports.work.preparation_jobs().list()
    match = re.fullmatch(r'prepare/jobs/(prepjob_[a-f0-9]{32})', path)
    if match:
        return request.ports.work.preparation_jobs().get(match[1])
    if path == 'batches':
        try:
            return request.ports.work.batches().list(
                limit=int(query.get('limit', 50)), offset=int(query.get('offset', 0)))
        except ValueError as exc:
            if hasattr(exc, 'code'):
                raise
            raise ProductError('invalid_query', '批任务分页无效。') from exc
    if path == 'health':
        return {
            'status': 'ok',
            'api_only': not request.context.ui_served,
            'ui_served': request.context.ui_served,
        }
    if path == 'status':
        ro_config = request.context.readonly_config()
        owner, execution = request.safe_status('owner'), request.safe_status('execution')
        owner['registered_import_bundles'] = [
            {'bundle_id': name, 'entity_id': item.get('entity_id')}
            for name, item in ro_config['import_bundles'].items()]
        return {'api_version': '1.0.0', 'csrf_token': request.context.csrf_token,
                'ui_served': request.context.ui_served,
                'api_only': not request.context.ui_served,
                'owner': owner, 'execution': execution,
                'data': {'workspace_kind': ro_config['workspace_kind'],
                         'workspace_label': ro_config['workspace_label'],
                         'workspace_root': ro_config['workspace_root']},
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
                                     'limits_ref_registry': [],
                                     'job_id_kinds': [kind for kind in ('run', 'prepjob', 'deliveryjob', 'batch')]}}
    if path == 'setup':
        return request.setup_view()
    if path == 'settings':
        return request.ports.execution.read().settings()
    if path == 'tasks':
        try:
            limit, offset = int(query.get('limit', 50)), int(query.get('offset', 0))
        except ValueError as source_error:
            raise ProductError('invalid_query', '任务分页无效。') from source_error
        return request.ports.execution.read().tasks(
            inspect_owner=False, limit=limit, offset=offset)
    if path == 'background/status':
        try:
            daily_cap = float(query.get('daily_usd_cap', '2.0'))
        except ValueError as exc:
            raise ProductError('invalid_query', '每日预算参数无效。') from exc
        ro_config = request.context.readonly_config()
        iqs_root = Path(ro_config.get('iqs_root') or Path(__file__).resolve().parents[3])
        return read_background_monitor(
            Path(request.context.config_path),
            ro_config,
            iqs_root=iqs_root,
            daily_usd_cap=daily_cap,
        )
    if path == 'doctor':
        owner, execution = request.safe_status('owner'), request.safe_status('execution')
        model_policy = request.config.get('model_policy_path')
        checks = [
            {'id': 'StockWiki',
             'status': 'available' if owner.get('available') else 'blocked',
             'message': '原身份与观察库可读' if owner.get('available')
                        else owner.get('error', {}).get('code', 'owner_unavailable')},
            {'id': 'StockQA',
             'status': 'available' if execution.get('available') else 'blocked',
             'message': '已登记原执行包部署文件可用，仍需逐包原预检' if execution.get('available')
                        else '没有完整登记的执行包；先按部署说明准备原输入'},
            {'id': 'model_policy',
             'status': 'present' if model_policy and _is_file(model_policy) else 'missing',
             'message': '仅检查原配置文件存在；模型顺序/预算由设置和原预检校验'}]
        blocked = [check['id'] for check in checks if check['status'] in {'blocked', 'missing'}]
        return {'owner': owner, 'execution': execution, 'checks': checks,
                'ready': not blocked, 'blocked_reasons': blocked, 'paid_connectivity_tested': False,
                'environment_presence': request.provider_presence(),
                'configuration': request.setup_view(), 'API_requests': 0, 'network_calls': 0}
    return UNMATCHED


def _is_file(value):
    return Path(value).is_file()


def _read_results(request, path, query, raw_query):
    """The bounded company-result search and coverage reads."""
    if path == 'results':
        try:
            limit, offset = int(query.get('limit', 50)), int(query.get('offset', 0))
            filters = json.loads(query.get('filters', '{}'))
            conditions = json.loads(query.get('conditions', '[]'))
            combine = query.get('condition_combine', 'all')
            if (not isinstance(filters, dict) or not isinstance(conditions, list)
                    or combine not in {'all', 'any'} or limit < 1 or offset < 0):
                raise ValueError('bounds')
        except (ValueError, TypeError) as source_error:
            raise ProductError('invalid_query', '分页或筛选条件无效。') from source_error
        selection = {'query': query.get('query', ''), 'filters': filters, 'conditions': conditions,
                     'condition_combine': combine, 'view': query.get('view', 'all_relevant'),
                     'limit': limit}
        fingerprint = hashlib.sha256(
            json.dumps(selection, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        token = query.get('snapshot_token')
        snapshot = request.snapshots.read(token, fingerprint, request.context.revision)
        result = request.ports.owner.search().search(
            selection['query'], limit, offset, filters=filters,
            conditions=conditions or None, condition_combine=combine,
            view=selection['view'], snapshot=snapshot)
        if isinstance(result, dict) and isinstance(result.get('snapshot'), dict):
            output_token = request.snapshots.retain(
                token if snapshot is not None else None, result['snapshot'],
                fingerprint, request.context.revision)
            result['snapshot_token'] = output_token
            result['snapshot_refreshed'] = bool(token or offset) and output_token != token
        return result
    if path == 'coverage':
        return request.ports.owner.search().coverage()
    if path == 'reports':
        ro_config = request.context.readonly_config()
        reports_root = resolve_reports_root(ro_config, fallback_iqs_root=Path(__file__).resolve().parents[3])
        return list_strategy_reports(
            reports_root,
            category=query.get('category'),
            query=query.get('query') if 'query' in query else query.get('q'),
            version=query.get('version'),
        )
    report_match = re.fullmatch(r'reports/([A-Za-z0-9][A-Za-z0-9._-]{0,191})', path)
    if report_match:
        ro_config = request.context.readonly_config()
        reports_root = resolve_reports_root(ro_config, fallback_iqs_root=Path(__file__).resolve().parents[3])
        return get_strategy_report(reports_root, report_match[1])
    if path == 'leaderboard':
        try:
            limit = int(query.get('limit', '100'))
            offset = int(query.get('offset', '0'))
            min_avg_raw = query.get('min_avg_score')
            min_avg = float(min_avg_raw) if min_avg_raw not in (None, '') else None
            min_qual_raw = query.get('min_quality_score')
            min_qual = float(min_qual_raw) if min_qual_raw not in (None, '') else None
            min_attr_raw = query.get('min_attractiveness_score')
            min_attr = float(min_attr_raw) if min_attr_raw not in (None, '') else None
            min_rev_raw = query.get('min_reversal_score')
            min_rev = float(min_rev_raw) if min_rev_raw not in (None, '') else None
            exclude_vetoed = str(query.get('exclude_vetoed', '')).strip().lower() in {'1', 'true', 'yes'}
            exclude_lens_alerts = str(query.get('exclude_lens_alerts', '')).strip().lower() in {'1', 'true', 'yes'}
            min_arch_raw = query.get('min_archetype_score')
            min_arch = float(min_arch_raw) if min_arch_raw not in (None, '') else None
            min_scored_raw = query.get('min_scored')
            min_scored = int(min_scored_raw) if min_scored_raw not in (None, '') else None
            min_dim_raw = query.get('min_dimension_score')
            min_dim = float(min_dim_raw) if min_dim_raw not in (None, '') else None
            min_q_raw = query.get('min_question_score')
            min_q = float(min_q_raw) if min_q_raw not in (None, '') else None
        except ValueError as source_error:
            raise ProductError('invalid_query', '排行榜筛选参数无效。') from source_error
        ro_config = request.context.readonly_config()
        iqs_root = Path(ro_config.get('iqs_root') or Path(__file__).resolve().parents[3])
        search_q = query.get('query') if 'query' in query else query.get('q', '')
        return read_leaderboard(
            ro_config,
            iqs_root=iqs_root,
            universe_id=query.get('universe_id') or ro_config.get('universe_id'),
            query=search_q,
            market=query.get('market', ''),
            sector=query.get('sector', ''),
            status=query.get('status', 'all'),
            min_avg_score=min_avg,
            min_quality_score=min_qual,
            min_attractiveness_score=min_attr,
            min_reversal_score=min_rev,
            reversal_status=query.get('reversal_status', ''),
            exclude_vetoed=exclude_vetoed,
            exclude_lens_alerts=exclude_lens_alerts,
            moat_archetype=query.get('moat_archetype', ''),
            min_archetype_score=min_arch,
            min_scored=min_scored,
            dimension=query.get('dimension', ''),
            min_dimension_score=min_dim,
            question_id=query.get('question_id', ''),
            min_question_score=min_q,
            sort_by=query.get('sort_by', 'avg_score'),
            sort_dir=query.get('sort_dir', 'desc'),
            limit=limit,
            offset=offset,
        )
    return UNMATCHED


def _read_company(request, path, query, raw_query):
    """Entity-scoped reads and the company-result projections."""
    if path == 'entity-view':
        entity_id = query.get('id', query.get('entity_id', ''))
        if not entity_id:
            raise ProductError('entity_required', '请选择已注册公司。')
        # CROSS-ID-DASHBOARD-RETURN: the UI's primary read gets the same
        # parallel prefetch as the entity route.
        prefetch = request.assessments.prefetch_entity_link_context(
            entity_id, query.get('return'))
        try:
            result = request.ports.owner.entity().entity_view(entity_id)
        finally:
            if prefetch is not None:
                prefetch['pool'].shutdown(wait=False)
        # CROSS-ID-DASHBOARD-RETURN: the UI composes its own back entry from
        # the same entity-scoped declaration the Dashboard reads. The
        # declaration rides at the TOP level so the projected `entity` payload
        # stays byte-identical to the plain entity route; a cross-workspace
        # return is confirmed here under the identical StockWiki mapping rule
        # (or degrades identically).
        if isinstance(result, dict):
            result['iqs_link'] = request.assessments.iqs_link(
                entity_id, query.get('return'), prefetch=prefetch)
        return result
    if path in {'entity', 'history', 'facts'}:
        entity_id = query.get('id', query.get('entity_id', ''))
        if not entity_id:
            raise ProductError('entity_required', '请选择已注册公司。')
        # CROSS-ID-DASHBOARD-RETURN: the link declaration's independent reads
        # start before the slow owner entity read and are joined by
        # `iqs_link`; the route decision is unchanged.
        prefetch = (request.assessments.prefetch_entity_link_context(entity_id, query.get('return'))
                    if path == 'entity' else None)
        try:
            if path == 'entity' and request.entity_cache is not None:
                result = request.entity_cache.get_or_load(
                    workspace_root=request.context.workspace_root,
                    config_revision=request.context.revision,
                    entity_id=entity_id,
                    loader=lambda: request.ports.owner.entity().entity(entity_id),
                )
            else:
                result = getattr(request.ports.owner.entity(), path)(entity_id)
        finally:
            if prefetch is not None:
                prefetch['pool'].shutdown(wait=False)
        if path == 'entity':
            # G-IQS-01: the frozen `IQSLink` travels with the entity so a
            # consumer reads one declaration instead of guessing. An
            # unconfigured or unreadable owner still yields an explicit link
            # whose `unavailable`/`unreadable` reason says which it was,
            # rather than a null the UI would misread as "no declaration".
            #
            # B03 LIVE-OWNER-VERIFY-REPAIR-01: this declaration must be
            # present on the entity route. Without it the Dashboard
            # `get_result` composition falls back to the legacy partial
            # declaration and the composed deep link loses the latest company
            # result's `result_id` pin, the first-observation anchor and the
            # return context. The declaration is entity-scoped by construction
            # (see `_iqs_link`), so it is rebuilt for THIS entity on every read
            # and never cached across entities.
            result['iqs_link'] = request.assessments.iqs_link(
                entity_id, query.get('return'), prefetch=prefetch)
        return result
    if path == 'link':
        entity_id = query.get('id', query.get('entity_id', ''))
        result_values = raw_query.get('result', [])
        result_id_values = raw_query.get('result_id', [])
        supplied_pin = bool(result_values or result_id_values)
        if (len(result_values) > 1 or len(result_id_values) > 1
                or (result_values and result_id_values)
                or (supplied_pin and (result_values + result_id_values)[0] == '')):
            raise ProductError('invalid_query', '公司结果ID必须唯一且非空。')
        result_pin = ((result_values or result_id_values)[0] if supplied_pin else None)
        pin_data = (request.assessments.read_company_result(entity_id, result_pin)
                    if result_pin else None)
        result = request.assessments.iqs_link(entity_id, query.get('return'))
        if pin_data is not None:
            result = pin_company_result_route(result, pin_data['company_result'])
        return result
    if path == 'company/result':
        entity_id = query.get('id', query.get('entity_id', ''))
        if not entity_id:
            raise ProductError('entity_required', '请选择已注册公司。')
        result_ids = raw_query.get('result_id', [])
        if len(result_ids) > 1 or (result_ids and result_ids[0] == ''):
            raise ProductError('invalid_query', '公司结果ID必须唯一且非空。')
        result_id = result_ids[0] if result_ids else None
        return request.assessments.company_assessment_result(
            entity_id, result_id, query.get('return'))
    if path == 'company/history':
        entity_id = query.get('id', query.get('entity_id', ''))
        if not entity_id:
            raise ProductError('entity_required', '请选择已注册公司。')
        try:
            limit, offset = int(query.get('limit', 20)), int(query.get('offset', 0))
        except ValueError as source_error:
            raise ProductError('invalid_query', '公司结果分页无效。') from source_error
        if limit < 1 or offset < 0:
            raise ProductError('invalid_query', '公司结果分页无效。')
        return request.assessments.company_assessment_history(entity_id, limit, offset)
    if path == 'company/answers':
        entity_id = query.get('id', query.get('entity_id', ''))
        if not entity_id:
            raise ProductError('entity_required', '请选择已注册公司。')
        include_history = query.get('include_history', '').lower() in {'1', 'true', 'yes'}
        ro_config = request.context.readonly_config()
        iqs_root = Path(ro_config.get('iqs_root') or Path(__file__).resolve().parents[3])
        return read_company_answers(
            ro_config,
            entity_id,
            iqs_root=iqs_root,
            include_history=include_history,
        )
    return UNMATCHED


def _read_universe(request, path, query, raw_query):
    """Universe membership reads and delivery status."""
    if path == 'universe':
        return request.ports.owner.universe().universe_list(
            query.get('universe_id', request.config['universe_id']))
    if path == 'universe/request':
        allowed = {'universe_id', 'idempotency_key', 'request_id'}
        if set(query) - allowed or any(len(raw_query.get(key, [])) > 1 for key in allowed):
            raise ProductError('invalid_query', '成员请求查询参数无效。')
        payload = {key: query[key] for key in allowed if key in query}
        return read_membership_request(request.ports.owner.membership(), payload)
    if path == 'universe/history':
        allowed = {'universe_id', 'entity_id', 'limit', 'after_version', 'version_pin'}
        if set(query) - allowed or any(len(raw_query.get(key, [])) > 1 for key in allowed):
            raise ProductError('invalid_query', '成员历史查询参数无效。')
        try:
            limit_raw = query.get('limit', '50')
            if not limit_raw.isascii() or not limit_raw.isdecimal():
                raise ValueError('limit')
            limit = int(limit_raw)
            if limit < 1:
                raise ValueError('limit')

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
        return read_membership_history(request.ports.owner.membership(), {
            'universe_id': query.get('universe_id', request.config['universe_id']),
            'entity_id': query.get('entity_id'), 'limit': limit,
            'after_version': after_version, 'version_pin': version_pin})
    if path == 'delivery':
        return request.ports.owner.universe().delivery_status(query.get('package_id'))
    return UNMATCHED


# -------------------------------------------------------------- write domains
def _write_task_delivery(request, path, body):
    """Delivery submission and controls for original task/batch scopes."""
    if path == 'tasks/deliver':
        return request.ports.work.delivery_jobs().submit(body)
    match = re.fullmatch(r'batches/([A-Za-z0-9_.-]{1,128})/deliver', path)
    if match:
        if body:
            raise ProductError('invalid_body', '选择原公司批即可。')
        return request.ports.work.delivery_jobs().submit({"batch_id": match[1]})
    match = re.fullmatch(
        r'delivery/jobs/(deliveryjob_[a-f0-9]{32})/(resume|abandon)', path)
    if match:
        if body:
            raise ProductError('invalid_body', '交付恢复无需额外参数。')
        return request.ports.work.delivery_jobs().control(*match.groups())
    if path == 'tasks/export-delivery':
        return request.ports.execution.write().export_delivery(body)
    return UNMATCHED


def _write_prepare(request, path, body):
    """Bank preparation preview, submission and recovery."""
    if path == 'prepare/preview':
        return request.ports.work.preparer().bank_preview(body)
    if path == 'prepare/apply':
        return request.ports.work.preparation_jobs().submit(body)
    match = re.fullmatch(r'prepare/jobs/(prepjob_[a-f0-9]{32})/(reconcile|abandon)', path)
    if match:
        if body:
            raise ProductError('invalid_body', '恢复准备无需额外参数。')
        return getattr(request.ports.work.preparation_jobs(), match[2])(match[1])
    return UNMATCHED


def _write_batches(request, path, body):
    """Company-batch registration, start and controls."""
    if path == 'batches/preview':
        return request.ports.work.batches().registration_preview(
            body, execution=request.ports.execution.read())
    if path == 'batches/start':
        return request.ports.work.batches().start(
            body, execution=request.ports.execution.read())
    match = re.fullmatch(
        r'batches/([A-Za-z0-9_.-]{1,128})/(pause|resume|abandon|force_abandon)', path)
    if match:
        if body:
            raise ProductError('invalid_body', '批任务控制无需额外参数。')
        return request.ports.work.batches().control(*match.groups())
    return UNMATCHED


def _write_membership(request, path, body):
    """Universe membership and registered import writes."""
    if path not in {'universe/preview', 'universe/apply', 'import/preview', 'import/apply'}:
        return UNMATCHED
    if path == 'import/apply':
        bundle = request.config['import_bundles'].get(body.get('bundle_id'), {})
        return apply_import(
            request.ports.owner.import_apply(), bundle, body,
            execution=request.ports.execution.read(),
            workspace=request.config['workspace_root'],
            record_failure=request.record_partial_failure,
        )
    if path == 'import/preview':
        return request.ports.owner.import_apply().import_preview(body)
    membership = request.ports.owner.membership()
    if path == 'universe/preview' and body.get('idempotency_key') is not None:
        return preview_keyed_membership(membership, body)
    if path == 'universe/apply' and body.get('idempotency_key') is not None:
        return apply_keyed_membership(membership, body)
    if path == 'universe/preview':
        return request.ports.owner.universe().universe_preview(body)
    return request.ports.owner.universe().universe_apply(body)


def _write_jobs(request, path, body):
    """The public owner-job façade: submission and Dashboard actions."""
    if path == 'jobs/submit':
        return request.ports.work.job_facade().submit_run_scan(body)
    match = re.fullmatch(rf'jobs/({JOB_ID_PATTERN})/(cancel|resume|retry|reconcile)', path)
    if match:
        if (not isinstance(body, dict) or set(body) != {'idempotency_key'}
                or not isinstance(body.get('idempotency_key'), str)):
            raise ProductError('invalid_body', 'job动作体必须是{idempotency_key}。')
        return request.ports.work.job_facade().act(
            match[1], {'action': match[2], 'idempotency_key': body['idempotency_key']})
    return UNMATCHED


def _write_task_scan(request, path, body):
    """Original scan preview/start and per-task controls."""
    if path in {'tasks/preview', 'tasks/start'}:
        return getattr(request.ports.execution.write(), path.split('/')[1])(body)
    match = re.fullmatch(r'tasks/([A-Za-z0-9_.-]{1,128})/(inspect|pause|resume|retire|seal)', path)
    if match:
        if match[2] in {'retire', 'seal'} and body:
            raise ProductError('invalid_body', '该原启动控制无需额外参数。')
        return request.ports.execution.write().control(*match.groups())
    return UNMATCHED
