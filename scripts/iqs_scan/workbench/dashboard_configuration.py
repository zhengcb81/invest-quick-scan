"""Validated configuration for the local workbench deployment."""

from __future__ import annotations

import re
import sys
from pathlib import Path

from iqs_scan import REPO_ROOT

from ..foundation.api import DEFAULT_SETTINGS, DEFAULT_WORKBENCH_PORT, IQSSettings
from .dashboard_iqs_link import normalize_loopback_origin
from .dashboard_owner import TIMEOUT_SECONDS_MAX, valid_timeout_seconds
from .dashboard_prepare_settings import DashboardPrepareError, parse_recovery_refs

ROOT = REPO_ROOT
SECRET_KEYS = {'api_key', 'apikey', 'api_secret', 'secret', 'password', 'authorization',
               'access_token', 'refresh_token', 'probe_token'}
PATH_KEYS = {'stockwiki_root', 'stockwiki_python', 'stockqa_root', 'stockqa_python',
             'workspace_root', 'runtime_dir', 'state_root', 'model_policy_path', 'iqs_release_root',
             'return_bridge_workspace_root'}
BUNDLE_PATHS = {'questions', 'manifest', 'identity_snapshot', 'c06_authority', 'owner_config',
                'admission_config', 'spend_authorization', 'inspection_request', 'search_policy',
                'runtime_dir', 'package', 'release', 'work_store', 'shared_company_config',
                'native_work_selection'}
BUNDLE_KEYS = BUNDLE_PATHS | {'entity_id', 'company', 'provider', 'confirmation_id',
    'inspection_schema_version', 'pack_size', 'thinking', 'max_output_tokens', 'work_lease_seconds', 'security_scope_id',
    'package_sha256', 'release_sha256', 'work_item_ids', 'company_preparation_id', 'scope', 'scope_id', 'security_id', 'expected_scope_bindings', 'recovery_subset', 'execution_question_ids', 'execution_question_count', 'native_work_selection_sha256'}
CONFIG_KEYS = PATH_KEYS | {'schema_version', 'universe_id', 'execution_bundles', 'import_bundles',
                          'timeout_seconds', 'workspace_kind', 'workspace_label', 'prepare', 'batch',
                          'dashboard_origin'}
# Optional loopback origin used only to build safe links back to this UI.
DASHBOARD_ORIGIN_KEY = 'dashboard_origin'
PREPARE_KEYS = {'state_root', 'admission_config', 'module_package_id', 'producer',
    'authorization_reference', 'agent', 'runtime_dir', 'spend_authorization', 'search_policy',
    'pack_size', 'thinking', 'max_output_tokens', 'work_lease_seconds', 'routing_profiles', 'worker_timeout_seconds', 'native_timeout_seconds', 'delegation_ttl_seconds', 'recovery_work_decision_refs', 'shared_company_config', 'record_lock_timeout_seconds'}
PREPARE_PATHS = {'state_root', 'admission_config', 'runtime_dir', 'search_policy', 'shared_company_config'}


class ProductError(Exception):
    def __init__(self, code, message, status=400, details=None):
        super().__init__(message)
        self.code, self.status, self.details = code, status, details or {}


def redact(value):
    if isinstance(value, dict):
        return {str(key): ('[redacted]' if str(key).lower() in SECRET_KEYS else redact(item))
                for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [redact(item) for item in value]
    return value


def reject_credentials(value):
    if isinstance(value, dict):
        for key, item in value.items():
            if not isinstance(key, str):
                raise ProductError('invalid_json_key', 'JSON对象的字段名必须是字符串。')
            if key.lower() in SECRET_KEYS:
                raise ProductError('inline_credentials_forbidden', '密钥只放环境变量，不通过界面保存。')
            reject_credentials(item)
    elif isinstance(value, list):
        for item in value:
            reject_credentials(item)


def defaults(root):
    root = Path(root).resolve()
    stockwiki_root = IQSSettings.read_env_str('IQS_STOCKWIKI_ROOT')
    stockqa_root = IQSSettings.read_env_str('IQS_STOCKQA_ROOT')
    llm = (Path(stockqa_root) / 'llm_apis.json') if stockqa_root else None
    has_llm = llm is not None and llm.is_file()
    return {'schema_version': '1.0.0', 'stockwiki_root': stockwiki_root,
        'stockqa_root': stockqa_root, 'stockwiki_python': sys.executable,
        'stockqa_python': sys.executable, 'workspace_root': '',
        'workspace_kind': 'unconfigured', 'workspace_label': '待连接公司快扫工作区',
        'state_root': str(root/'runs/dashboard-runtime'),
        # CROSS-ID-DASHBOARD-RETURN: the Dashboard's own StockWiki business
        # workspace. Empty keeps cross-ID returns degraded exactly as before.
        'return_bridge_workspace_root': '',
        'runtime_dir': stockqa_root if has_llm else '', 'model_policy_path': str(llm) if has_llm else '',
        'iqs_release_root': '', 'universe_id': 'default',
        'execution_bundles': {}, 'import_bundles': {}, 'prepare': {},
        'batch': {'max_concurrency': 1}, 'timeout_seconds': DEFAULT_SETTINGS.dashboard_timeout_seconds}


def validate_config(value, root):
    if not isinstance(value, dict) or set(value)-CONFIG_KEYS:
        raise ProductError('invalid_config', '连接配置必须是模板中声明的字段。')
    reject_credentials(value)
    result = {**defaults(root), **value}
    if result['schema_version'] != '1.0.0':
        raise ProductError('unsupported_config_version', '不支持该连接配置版本。')
    resolved_cache: dict[str, str] = {}

    def _resolve_local(item: str) -> str:
        cached = resolved_cache.get(item)
        if cached is not None:
            return cached
        path = Path(item)
        resolved = str((Path(root) / path if not path.is_absolute() else path).resolve())
        resolved_cache[item] = resolved
        return resolved

    for key in PATH_KEYS:
        item = result.get(key)
        if item is None:
            continue
        if not isinstance(item, str) or '\0' in item or len(item)>4096 or '://' in item:
            raise ProductError('invalid_path', f'{key}必须为本机路径。')
        if item:
            result[key] = _resolve_local(item)
    for kind in ('execution_bundles', 'import_bundles'):
        if not isinstance(result[kind], dict):
            raise ProductError('invalid_bundles', '注册输入必须是以bundle_id为键的对象。')
        if len(result[kind]) > 5000:
            raise ProductError('invalid_bundles', f'{kind}最多可登记5000个输入包，本次为{len(result[kind])}个。')
        normalized = {}
        for name, bundle in result[kind].items():
            if not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,95}', name):
                raise ProductError('invalid_bundle_id', '输入包ID格式无效。')
            if not isinstance(bundle, dict) or set(bundle)-BUNDLE_KEYS:
                raise ProductError('invalid_bundle', '输入包包含未知字段，不能提交命令或脚本。')
            normalized[name] = dict(bundle)
            if 'work_lease_seconds' in bundle and (type(bundle['work_lease_seconds']) is not int
                    or not 1 <= bundle['work_lease_seconds'] <= 86400):
                raise ProductError('invalid_work_lease', '新工作租约须为1至86400整秒；不更新已有租约。')
            for key in BUNDLE_PATHS & bundle.keys():
                item = bundle[key]
                if not isinstance(item, str) or not item or '\0' in item or '://' in item:
                    raise ProductError('invalid_bundle_path', f'{name}.{key}须为本机文件引用。')
                normalized[name][key] = _resolve_local(item)
        result[kind] = normalized
    if not valid_timeout_seconds(result['timeout_seconds']):
        raise ProductError('invalid_timeout', f'超时范围为1至{TIMEOUT_SECONDS_MAX}秒。')
    for key in ('universe_id', 'workspace_kind', 'workspace_label'):
        if not isinstance(result[key], str) or not result[key] or len(result[key]) > 256:
            raise ProductError('invalid_config', f'{key}必须是非空短文本。')
    origin = result.get('dashboard_origin')
    if origin is not None:
        normalized_origin = normalize_loopback_origin(origin)
        if normalized_origin is None:
            raise ProductError('invalid_dashboard_origin',
                               f'dashboard_origin 必须是本机 http(s) origin，例如 http://127.0.0.1:{DEFAULT_WORKBENCH_PORT}。')
        result['dashboard_origin'] = normalized_origin
    options = result['prepare']
    if not isinstance(options, dict) or set(options)-PREPARE_KEYS:
        raise ProductError('invalid_prepare_config', '公司准备配置包含未知字段。')
    if 'work_lease_seconds' in options and (type(options['work_lease_seconds']) is not int
            or not 1 <= options['work_lease_seconds'] <= 86400):
        raise ProductError('invalid_work_lease', '新工作租约须为1至86400整秒；不更新已有租约。')
    if 'recovery_work_decision_refs' in options:
        try:
            parse_recovery_refs(options)
        except DashboardPrepareError as error:
            raise ProductError('invalid_prepare_config', '恢复模式须显式选择唯一的原工作与原控制决策引用。') from error
    result['prepare'] = dict(options)
    for key,lower,upper in [('worker_timeout_seconds',60,3600),('native_timeout_seconds',30,900)]:
        if key in options and (type(options[key]) is not int or not lower<=options[key]<=upper):
            raise ProductError('invalid_prepare_timeout',f'prepare.{key}超出允许范围。')
    if 'record_lock_timeout_seconds' in options:
        value = options['record_lock_timeout_seconds']
        if type(value) not in (int, float) or not 0 <= value <= TIMEOUT_SECONDS_MAX:
            raise ProductError('invalid_prepare_timeout', 'prepare.record_lock_timeout_seconds 超出允许范围。')
    if options.get(
        'native_timeout_seconds', DEFAULT_SETTINGS.prepare_native_timeout_seconds,
    ) > options.get(
        'worker_timeout_seconds', DEFAULT_SETTINGS.prepare_worker_timeout_seconds,
    ):
        raise ProductError('invalid_prepare_timeout','native阶段超时不能大于完整准备超时。')
    for key in PREPARE_PATHS & options.keys():
        item = options[key]
        if not isinstance(item, str) or not item or '\0' in item or '://' in item:
            raise ProductError('invalid_prepare_path', f'prepare.{key}必须是本机路径。')
        path = Path(item)
        result['prepare'][key] = str((Path(root)/path if not path.is_absolute() else path).resolve())
    batch = result['batch']
    if (not isinstance(batch, dict) or set(batch)-{'max_concurrency'}
        or type(batch.get('max_concurrency', 1)) is not int or batch.get('max_concurrency', 1) < 1):
        raise ProductError('invalid_batch_config', '公司并发须为大于等于1的整数；题目预算仍由原账本控制。')
    return result
