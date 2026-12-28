"""Configuration and native owner lifecycle for the local workbench."""

from __future__ import annotations

import json
import logging
import os
import secrets
import sqlite3
import threading
import time
from copy import deepcopy
from pathlib import Path
from urllib.parse import urlsplit

from ..foundation.api import operation_state_root, record_operation_failure
from .dashboard_configuration import (
    ROOT,
    ProductError,
    defaults,
    redact,
    validate_config,
)
from .dashboard_configuration_file import (
    ConfigurationRevision,
    DashboardConfigurationFile,
)
from .dashboard_deployment import DashboardDeployment
from .dashboard_iqs_link import normalize_loopback_origin
from .dashboard_request_context import ObservedResponse, RequestContext
from .dashboard_requests import (
    DashboardRequest,
    EntityReadCache,
    ResultSnapshots,
    setup_view,
)
from .dashboard_strategy_reports import read_strategy_report_html, resolve_reports_root
from .workbench_store import WorkbenchStore

__all__ = ["DashboardService", "ProductError", "ROOT", "defaults", "redact", "validate_config"]

_LOGGER = logging.getLogger(__name__)
_UNSET_STAT = object()


class DashboardService:
    def __init__(self, root=ROOT, config_path=None, owner_factory=None, execution_factory=None, prepare_factory=None,
                 return_bridge_factory=None, *, ui_served=True):
        self.root = Path(root).resolve()
        self.config_path = Path(config_path or self.root/'config/dashboard.local.json').resolve()
        self.csrf_token = secrets.token_urlsafe(32)
        self._lock = threading.RLock()
        self._commands_in_flight = 0
        self._owner_factory, self._execution_factory = owner_factory, execution_factory
        self._prepare_factory = prepare_factory
        self._return_bridge_factory = return_bridge_factory
        self._ui_served = bool(ui_served)
        self.__config = None
        self._config_json = None
        self._config_revision = None
        self._config_stat_key = _UNSET_STAT
        self._workbench_fingerprint = _UNSET_STAT
        self.__config_persisted = False
        self._deployment = None
        self._runtime_origin = None
        self._entity_cache = EntityReadCache(ttl_seconds=15.0)
        self._status_cache_lock = threading.Lock()
        self._status_cache = None
        self._status_cache_ttl_seconds = 5.0
        try:
            self.__settings_file = DashboardConfigurationFile(self.config_path)
            self._load()
        except (ProductError, OSError) as error:
            code = error.code if isinstance(error, ProductError) else "dashboard_config_unreadable"
            record_operation_failure(error, "dashboard.config", code=code,
                                     refusal=isinstance(error, ProductError) and error.status < 500,
                                     directory=operation_state_root(self.root / "runs"))
            raise

    def _stat_config_file(self):
        """Return an O(1) file-identity tuple for `self.config_path` + `workbench.sqlite`."""
        try:
            st = os.stat(self.config_path)
            cfg_tok = (st.st_ino, st.st_mtime_ns, st.st_ctime_ns, st.st_size)
        except OSError:
            cfg_tok = None
        wb_tok = None
        if isinstance(self.__config, dict) and self.__config.get("state_root"):
            wb_tok = WorkbenchStore(self.__config["state_root"]).file_fingerprint()
        return (cfg_tok, wb_tok)

    def _merge_workbench_bundles(self, config: dict, *, config_sha256: str) -> tuple[dict, object]:
        state_root = Path(config["state_root"])
        store = WorkbenchStore(state_root)
        json_bundles = config.get("execution_bundles") or {}
        try:
            if store.exists():
                if json_bundles:
                    store.import_bundles_if_needed(json_bundles, config_sha256=config_sha256)
                db_bundles = store.list_bundles()
                if db_bundles:
                    merged = {**json_bundles, **db_bundles}
                    if merged != json_bundles:
                        config = {**config, "execution_bundles": merged}
            elif json_bundles and state_root.is_dir():
                store.import_bundles_if_needed(json_bundles, config_sha256=config_sha256)
        except (OSError, sqlite3.Error) as error:
            _LOGGER.debug("WorkbenchStore sync unavailable for %s: %s", state_root, error)
        return config, store.file_fingerprint()

    @property
    def ui_served(self) -> bool:
        return self._ui_served

    @property
    def config(self):
        """A detached view for callers composing a new configuration."""
        with self._lock:
            return deepcopy(self.__config)

    def _load(self, *, inactive_checked_config=None, keep_active_revision=False,
              snapshot: ConfigurationRevision | None = None):
        snapshot_supplied = snapshot is not None
        if not snapshot_supplied and keep_active_revision and self._config_stat_key is not _UNSET_STAT:
            stat_key = self._stat_config_file()
            if stat_key == self._config_stat_key:
                return
        stat_before = None if snapshot_supplied else self._stat_config_file()
        active_snapshot: ConfigurationRevision = (
            self.__settings_file.read() if snapshot is None else snapshot
        )
        revision = active_snapshot.sha256
        current_wb_fp = (
            WorkbenchStore(self.__config["state_root"]).file_fingerprint()
            if isinstance(self.__config, dict) and self.__config.get("state_root")
            else None
        )
        if (
            revision == self._config_revision
            and active_snapshot.exists == self.__config_persisted
            and current_wb_fp == self._workbench_fingerprint
        ):
            stat_after = None if snapshot_supplied else self._stat_config_file()
            if not snapshot_supplied and stat_before == stat_after:
                self._config_stat_key = stat_after
            elif snapshot_supplied:
                self._config_stat_key = _UNSET_STAT
            return
        try:
            supplied = active_snapshot.document()
        except (ValueError, UnicodeError) as exc:
            raise ProductError('config_invalid_json', '连接配置不是有效UTF-8 JSON。') from exc
        config = validate_config(supplied, self.root)
        config, wb_fp = self._merge_workbench_bundles(config, config_sha256=revision)
        registry_extension = self._deployment.with_added_bundles(config) if self._deployment is not None else None
        if self._deployment is not None and registry_extension is None:
            if keep_active_revision and self._commands_in_flight:
                return
            if config != inactive_checked_config:
                self._assert_inactive(next_config=config)
            self._deployment.close_batch()
        self._deployment = registry_extension or DashboardDeployment.create(
            self.root, config, owner_factory=self._owner_factory,
            execution_factory=self._execution_factory, prepare_factory=self._prepare_factory,
            return_bridge_factory=self._return_bridge_factory, on_prepared=self._register_prepared,
        )
        self.__config = config
        self._config_json = json.dumps(config, ensure_ascii=False)
        self._config_revision = revision
        self._workbench_fingerprint = wb_fp
        self.__config_persisted = active_snapshot.exists
        stat_after = None if snapshot_supplied else self._stat_config_file()
        self._config_stat_key = (
            stat_after if (not snapshot_supplied and stat_before == stat_after) else _UNSET_STAT
        )
        self._snapshots = ResultSnapshots()
        self._entity_cache.clear()
        with self._status_cache_lock:
            self._status_cache = None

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
            existing_bundles = dict(self.__config['execution_bundles'])
            new_bundles = {}
            ids = []
            for row in rows:
                name, bundle = row['bundle_id'], row['execution_bundle']
                if name in ids or name in existing_bundles and existing_bundles[name] != bundle:
                    raise ProductError('prepared_bundle_conflict', '同ID原执行包已存在且内容不同。', 409)
                ids.append(name)
                new_bundles[name] = bundle
            # Validate only the new bundles in O(1) without rewriting dashboard.local.json.
            validated_probe = validate_config(
                {**{k: v for k, v in self.__config.items() if k != 'execution_bundles'},
                 'execution_bundles': new_bundles},
                self.root,
            )
            validated_new = validated_probe['execution_bundles']
            if len(existing_bundles) + len(set(validated_new) - set(existing_bundles)) > 5000:
                raise ProductError('invalid_bundles', 'execution_bundles最多可登记5000个输入包。')
            store = WorkbenchStore(Path(self.__config['state_root']))
            try:
                store.put_bundles(validated_new, source='prepare', seed_existing=existing_bundles)
            except ValueError as error:
                if str(error) == 'prepared_bundle_conflict':
                    raise ProductError('prepared_bundle_conflict', '同ID原执行包已存在且内容不同。', 409) from error
                raise ProductError('invalid_bundle', '输入包注册失败。', 400) from error
            merged_bundles = {**existing_bundles, **validated_new}
            config = {**self.__config, 'execution_bundles': merged_bundles}
            registry_extension = self._deployment.with_added_bundles(config) if self._deployment is not None else None
            if registry_extension is not None:
                self._deployment = registry_extension
            self.__config = config
            self._config_json = json.dumps(config, ensure_ascii=False)
            self._workbench_fingerprint = store.file_fingerprint()
            self._config_stat_key = self._stat_config_file()
            with self._status_cache_lock:
                self._status_cache = None
            return {'bundle_ids':ids, 'question_count_total':result.get('question_count_total'),
                **({'cached_question_count':count} if count else {}),'API_requests':0}

    def _save_config(self, config, *, inactive_checked=False):
        written = self.__settings_file.commit(config, expected_sha256=self._config_revision)
        try:
            store = WorkbenchStore(Path(config["state_root"]))
            if store.exists():
                store.replace_bundles(config.get("execution_bundles") or {}, source="setup")
        except (OSError, sqlite3.Error) as error:
            _LOGGER.debug("Optional workbench.sqlite setup sync skipped: %s", error)
        self._load(snapshot=written, inactive_checked_config=config if inactive_checked else None)

    def bind_runtime_origin(self, origin):
        """G-IQS-01: record the address this process actually bound.

        The launcher only knows the port after `find_free_port`, so the origin
        cannot come from configuration alone. An explicit `dashboard_origin`
        still wins: a deliberately fixed deployment address must never be
        replaced by discovery. An unusable value is ignored rather than stored.
        When running with `ui_served=False` (`--api-only`), no UI origin is bound.
        """
        if not self._ui_served:
            self._runtime_origin = None
            return None
        value = normalize_loopback_origin(origin)
        self._runtime_origin = value
        return value

    def _setup(self, body=None):
        if body is None:
            return setup_view(self.__config, self._config_revision, self.config_path)
        if set(body) != {'config', 'revision_sha256'}:
            raise ProductError('invalid_setup_request', '提交config与revision_sha256。')
        if body['revision_sha256'] != self._config_revision:
            raise ProductError('stale_setup', '连接配置已变化，请刷新后再保存。', 409)
        config = validate_config(body['config'], self.root)
        if self.__config_persisted and config == self.__config:
            if self.__settings_file.read().sha256 != self._config_revision:
                raise ProductError('stale_setup', '连接配置已变化，请刷新后再保存。', 409)
            return self._setup()  # The existing deployment is still current.
        self._gateway('execution')  # Include persisted references on first access.
        self._assert_inactive(next_config=config)
        self._save_config(config, inactive_checked=True)
        return self._setup()

    @property
    def setup_file_byte_budget(self):
        """Optional local byte budget for the complete settings document."""
        return self.__settings_file.max_bytes

    def transport_diagnostic_root(self):
        """Capture early transport ownership without loading a new deployment."""
        with self._lock:
            return self.__config["state_root"]

    def record_transport_refusal(self, code, *, error=None, diagnostic_root):
        return record_operation_failure(error, "http.transport", code=code, refusal=True,
                                        directory=diagnostic_root)

    def record_transport_delivery_failure(self, status, *, error, diagnostic_root):
        return record_operation_failure(error, "http.response", code="response_delivery_failed",
                                        directory=diagnostic_root, substep=f"status-{status}")


    def read_strategy_report_html(self, report_id: str) -> tuple[bytes, str, str, Path]:
        """Read one indexed strategy report HTML document without JSON-wrapping it."""
        with self._lock:
            ro_config = dict(self.__config)
            diagnostic_root = self.__config["state_root"]
        reports_root = resolve_reports_root(ro_config, fallback_iqs_root=self.root)
        raw, sha256, filename = read_strategy_report_html(reports_root, report_id)
        return raw, sha256, filename, diagnostic_root

    def dispatch(self, method, target, body=None):
        """Return the established status/envelope pair for non-HTTP callers."""
        response = self.respond(method, target, body)
        return response.status, response.payload

    def _setup_port(self):
        """The service-owned reconfiguration entry exposed as a typed port."""
        return _ServiceSetupPort(self)

    def respond(self, method, target, body=None) -> ObservedResponse:
        """Capture the response owner together with the public status and body."""
        started = time.monotonic()
        registered = False
        body = {} if body is None else body
        path = urlsplit(target).path.rstrip('/')
        # The setup PUT re-loads the active configuration under the service
        # lock, so it must not count itself as an in-flight business command.
        setup_write = method == 'PUT' and path == '/api/product/setup'
        diagnostic_root = self.__config["state_root"]
        try:
            if method == 'GET' and path == '/api/product/health':
                if not isinstance(body, dict):
                    raise ProductError('invalid_body', '请求内容必须是JSON对象。')
                payload = {
                    "ok": True,
                    "data": {
                        "status": "ok",
                        "api_only": not self._ui_served,
                        "ui_served": self._ui_served,
                    },
                    "elapsed_ms": round((time.monotonic() - started) * 1000),
                }
                return ObservedResponse(200, payload, diagnostic_root)
            with self._lock:
                diagnostic_root = self.__config["state_root"]
                self._load(keep_active_revision=method == 'GET')
                diagnostic_root = self.__config["state_root"]
                status_cache_key = (self._config_revision, self._config_stat_key, self._ui_served)
                context = RequestContext.capture(
                    self.__config, self._config_revision, self.config_path,
                    self.csrf_token, self._runtime_origin,
                    serialized_config=self._config_json,
                    ui_served=self._ui_served,
                )
                ports = self._deployment.request_ports(self._setup_port)
                snapshots = self._snapshots
                entity_cache = self._entity_cache
                read_only_post = method == 'POST' and path.removeprefix('/api/product/') in {
                    'prepare/preview', 'tasks/preview', 'batches/preview', 'universe/preview',
                    'import/preview'}
                if method != 'GET' and not read_only_post and not setup_write:
                    self._commands_in_flight += 1
                    registered = True
            is_status_get = method == 'GET' and path == '/api/product/status' and isinstance(body, dict)
            if is_status_get:
                with self._status_cache_lock:
                    cached_status = self._status_cache
                    if (
                        cached_status is not None
                        and cached_status["key"] == status_cache_key
                        and (time.monotonic() - cached_status["time"]) < self._status_cache_ttl_seconds
                    ):
                        payload = {
                            "ok": True,
                            "data": deepcopy(cached_status["data"]),
                            "elapsed_ms": round((time.monotonic() - started) * 1000),
                        }
                        return ObservedResponse(200, payload, diagnostic_root)
            request = DashboardRequest(context, ports, snapshots, entity_cache=entity_cache)
            result = request.dispatch(method, target, body)
            if setup_write:
                # A successful setup may have moved the state root; report the
                # root that now owns the response.
                with self._lock:
                    diagnostic_root = self.__config["state_root"]
            redacted = redact(result)
            if is_status_get:
                with self._lock:
                    still_current = (
                        (self._config_revision, self._config_stat_key, self._ui_served)
                        == status_cache_key
                    )
                if still_current:
                    with self._status_cache_lock:
                        self._status_cache = {
                            "key": status_cache_key,
                            "data": deepcopy(redacted),
                            "time": time.monotonic(),
                        }
            payload = {"ok": True, "data": redacted, "elapsed_ms": round((time.monotonic()-started)*1000)}
            return ObservedResponse(200, payload, diagnostic_root)
        except Exception as exc:
            known = isinstance(exc, ProductError) or hasattr(exc, "code")
            status = getattr(exc, "status", 500) if known else 500
            code = getattr(exc, "code", "internal_error")
            details = dict(getattr(exc, "details", {}) or {})
            source = details.get("failure_diagnostic")
            if not isinstance(source, dict) or not source.get("recorded"):
                source = record_operation_failure(exc, "http.request", code=code, refusal=status < 500,
                                                  directory=diagnostic_root)
            details["failure_diagnostic"] = {"recorded": source["recorded"], "details_ref": source.get("details_ref")}
            payload = {"ok": False, "error": {
                "code": code, "message": str(exc)[:500] if known else "本地组件处理失败，请检查doctor与组件状态。",
                "details": redact(details)}}
            return ObservedResponse(status, payload, diagnostic_root)
        finally:
            if registered:
                with self._lock:
                    self._commands_in_flight -= 1


class _ServiceSetupPort:
    """The service-owned reconfiguration write, bound to one request.

    The port re-acquires the service lock and re-loads the active
    configuration before applying the body, exactly as the previous
    service-level interception did.
    """

    def __init__(self, service: DashboardService):
        self.__service = service

    def write(self, body):
        if not isinstance(body, dict):
            raise ProductError('invalid_body', '请求内容必须是JSON对象。')
        with self.__service._lock:
            return self.__service._setup(body)
