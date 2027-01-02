"""Slim, direct local HTTP product service for InvestQuickScan.

Replaces the 15-file prepare/execution/delivery/batch/workbench_store ceremony
with one clean dispatcher serving every ``/api/product/*`` endpoint required by
``investment-dashboard``:
  * Read-only StockWiki identity/universe/history/assessment views
  * Direct SQLite IQS insights (leaderboard, background monitor, company answers)
  * Strategy reports (list, detail, HTML)
  * Direct ``fast_runner`` job submission & status (``/api/product/jobs/*``)
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import secrets
import threading
import time
from copy import deepcopy
from dataclasses import dataclass
from pathlib import Path
from typing import Any
from urllib.parse import parse_qs, urlsplit

from ..foundation.api import (
    operation_state_root,
    record_operation_failure,
    redact_diagnostic_text,
)
from .dashboard_assessment_views import AssessmentViews, pin_company_result_route
from .dashboard_configuration import (
    ROOT,
    ProductError,
    defaults,
    redact,
    validate_config,
)
from .dashboard_configuration_file import DashboardConfigurationFile
from .dashboard_iqs_insights import (
    read_background_monitor,
    read_company_answers,
    read_leaderboard,
)
from .dashboard_iqs_link import normalize_loopback_origin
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
from .dashboard_owner import OwnerGateway
from .dashboard_return_bridge import ReturnBridge
from .dashboard_strategy_reports import (
    get_strategy_report,
    list_strategy_reports,
    read_strategy_report_html,
    resolve_reports_root,
)
from .fast_jobs import (
    MAPPING_VERSION,
    OWNER_JOB_ID_PATTERN,
    WIRE_PROTOCOL,
    FastJobManager,
)
from .llm_telemetry import read_iqs_llm_telemetry

__all__ = ["DashboardService", "ObservedResponse", "ProductError", "ROOT", "defaults", "redact", "validate_config"]


@dataclass(frozen=True)
class ObservedResponse:
    status: int
    payload: dict[str, Any]
    diagnostic_root: Path | None = None


class _ResultSnapshots:
    def __init__(self, max_entries: int = 32) -> None:
        self._max = max_entries
        self._lock = threading.Lock()
        self._store: dict[str, tuple[str, str, dict[str, Any]]] = {}

    def read(self, token: str | None, fingerprint: str, revision: str) -> dict[str, Any] | None:
        if not token:
            return None
        with self._lock:
            entry = self._store.get(token)
            if entry is None or entry[0] != fingerprint or entry[1] != revision:
                return None
            return deepcopy(entry[2])

    def retain(self, token: str | None, snapshot: dict[str, Any], fingerprint: str, revision: str) -> str:
        tok = token or f"snap_{secrets.token_hex(12)}"
        with self._lock:
            if len(self._store) >= self._max and tok not in self._store:
                self._store.pop(next(iter(self._store)), None)
            self._store[tok] = (fingerprint, revision, deepcopy(snapshot))
        return tok


class _EntityCache:
    def __init__(self, ttl_seconds: float = 15.0) -> None:
        self._ttl = ttl_seconds
        self._lock = threading.Lock()
        self._items: dict[tuple[str, str, str, object], tuple[float, dict[str, Any]]] = {}

    @staticmethod
    def _db_stamp(workspace_root: str) -> object:
        try:
            st = os.stat(Path(workspace_root) / "data" / "quick_scan" / "scan.sqlite")
            return (st.st_mtime_ns, st.st_size)
        except OSError:
            return None

    def get_or_load(self, workspace_root: str, revision: str, entity_id: str, loader: Any) -> dict[str, Any]:
        key = (workspace_root, revision, entity_id, self._db_stamp(workspace_root))
        now = time.monotonic()
        with self._lock:
            hit = self._items.get(key)
            if hit is not None and now - hit[0] < self._ttl:
                return deepcopy(hit[1])
        val = loader()
        with self._lock:
            if len(self._items) >= 256:
                self._items.clear()
            self._items[key] = (time.monotonic(), deepcopy(val))
        return val

    def clear(self) -> None:
        with self._lock:
            self._items.clear()


class DashboardService:
    """Slim product API service over StockWiki, direct SQLite insights, and fast_runner."""

    def __init__(
        self,
        root: Path | str = ROOT,
        config_path: Path | str | None = None,
        owner_factory: Any = None,
        execution_factory: Any = None,
        prepare_factory: Any = None,
        return_bridge_factory: Any = None,
        job_manager: FastJobManager | None = None,
        *,
        ui_served: bool = False,
    ) -> None:
        del prepare_factory
        self.root = Path(root).resolve()
        self.config_path = Path(config_path or self.root / "config" / "dashboard.local.json").resolve()
        self.csrf_token = secrets.token_urlsafe(32)
        self._ui_served = bool(ui_served)
        self._runtime_origin: str | None = None
        self._owner_factory = owner_factory
        self._execution_factory = execution_factory
        self._return_bridge_factory = return_bridge_factory
        self._custom_job_manager = job_manager
        self._lock = threading.RLock()
        self._snapshots = _ResultSnapshots()
        self._entity_cache = _EntityCache()
        self._settings_file = DashboardConfigurationFile(self.config_path)
        self.__config: dict[str, Any] = {}
        self._config_revision = ""
        self._config_stat: object = None
        self._status_cache: tuple[float, dict[str, Any], dict[str, Any]] | None = None
        self._load()

    def _stat_key(self) -> object:
        try:
            st = os.stat(self.config_path)
            return (st.st_ino, st.st_mtime_ns, st.st_ctime_ns, st.st_size)
        except OSError:
            return None

    def _load(self) -> None:
        st_key = self._stat_key()
        if self.__config and st_key == self._config_stat:
            return
        snap = self._settings_file.read()
        self._config_stat = self._stat_key()
        if snap.sha256 == self._config_revision and self.__config:
            return
        try:
            raw = snap.document()
        except (ValueError, UnicodeError) as exc:
            raise ProductError("config_invalid_json", "连接配置不是有效UTF-8 JSON。") from exc
        self.__config = validate_config(raw, self.root)
        self._config_revision = snap.sha256
        self._entity_cache.clear()
        self._status_cache = None
        self._owner_instance: Any = None
        self._assessment_reader: Any = None
        self._return_bridge: Any = None
        self._jobs_instance: FastJobManager | None = self._custom_job_manager

    @property
    def ui_served(self) -> bool:
        return self._ui_served

    @property
    def setup_file_byte_budget(self) -> int:
        return 4 * 1024 * 1024

    @property
    def config(self) -> dict[str, Any]:
        with self._lock:
            return deepcopy(self.__config)

    def bind_runtime_origin(self, origin: str | None) -> str | None:
        if not self._ui_served:
            self._runtime_origin = None
            return None
        self._runtime_origin = normalize_loopback_origin(origin) if origin else None
        return self._runtime_origin

    def transport_diagnostic_root(self) -> Path:
        sr = self.__config.get("state_root")
        return operation_state_root(Path(sr) if sr else (self.root / "runs"))

    def record_transport_refusal(self, code: str, *, error: Any = None, diagnostic_root: Path | None = None) -> None:
        record_operation_failure(error, "dashboard.http", code=code, refusal=True, directory=diagnostic_root)

    def record_transport_delivery_failure(self, status: int, *, error: Any = None, diagnostic_root: Path | None = None) -> None:
        record_operation_failure(error, f"dashboard.http.delivery.{status}", code="delivery_failed", directory=diagnostic_root)

    def _owner(self) -> Any:
        if self._owner_instance is None:
            cfg = self.__config
            if self._owner_factory is not None:
                self._owner_instance = self._owner_factory(cfg)
            else:
                self._owner_instance = OwnerGateway(cfg)
        return self._owner_instance

    def _company_results(self) -> Any:
        return self._owner()

    def _bridge(self) -> Any:
        if self._return_bridge is None:
            cfg = self.__config
            if self._return_bridge_factory is not None:
                self._return_bridge = self._return_bridge_factory(cfg)
            else:
                self._return_bridge = ReturnBridge(cfg)
        return self._return_bridge

    def _jobs(self) -> FastJobManager:
        if self._jobs_instance is None:
            self._jobs_instance = FastJobManager(
                self.__config["state_root"],
                config_path=self.config_path,
                iqs_root=self.root,
            )
        return self._jobs_instance

    def _assessments(self) -> AssessmentViews:
        origin = self.__config.get("dashboard_origin") or self._runtime_origin
        return AssessmentViews(
            owner=self._owner,
            company_results=self._company_results,
            return_bridge=self._bridge,
            origin=origin,
            record_failure=lambda err, stage: record_operation_failure(
                err, stage, directory=self.transport_diagnostic_root()
            ),
            ui_served=self._ui_served,
        )

    def read_strategy_report_html(self, report_id: str) -> tuple[bytes, str, str, Path]:
        with self._lock:
            self._load()
            diag = self.transport_diagnostic_root()
            reports_root = resolve_reports_root(self.__config, fallback_iqs_root=self.root)
            raw, sha, fname = read_strategy_report_html(reports_root, report_id)
            return raw, sha, fname, diag

    def _safe_status_pair(self) -> tuple[dict[str, Any], dict[str, Any]]:
        now = time.monotonic()
        if self._status_cache is not None and now - self._status_cache[0] < 5.0:
            return deepcopy(self._status_cache[1]), deepcopy(self._status_cache[2])
        try:
            st = self._owner().status()
            owner_val = st if isinstance(st, dict) else {"available": False}
        except Exception as exc:
            owner_val = {"available": False, "error": {"code": getattr(exc, "code", type(exc).__name__)}}
        if self._execution_factory is not None:
            try:
                est = self._execution_factory(self.__config).status()
                exec_val = est if isinstance(est, dict) else {"available": True, "engine": "fast_direct"}
            except Exception as exc:
                exec_val = {"available": False, "error": {"code": getattr(exc, "code", type(exc).__name__)}}
        else:
            exec_val = {"available": True, "engine": "fast_direct"}
        self._status_cache = (now, deepcopy(owner_val), deepcopy(exec_val))
        return owner_val, exec_val

    def _safe_owner_status(self) -> dict[str, Any]:
        owner_val, _ = self._safe_status_pair()
        return owner_val

    def dispatch(self, method: str, target: str, body: dict[str, Any] | None = None) -> tuple[int, dict[str, Any]]:
        resp = self.respond(method, target, body)
        return resp.status, resp.payload

    def respond(self, method: str, target: str, body: dict[str, Any] | None = None) -> ObservedResponse:
        if method == "GET" and urlsplit(target).path.rstrip("/") == "/api/product/health":
            return ObservedResponse(
                200,
                {"ok": True, "data": {"status": "ok", "api_only": not self._ui_served, "ui_served": self._ui_served}},
                diagnostic_root=self.transport_diagnostic_root(),
            )
        with self._lock:
            self._load()
            diag = self.transport_diagnostic_root()
        try:
            data = self._dispatch(method, target, {} if body is None else body)
            return ObservedResponse(200, {"ok": True, "data": data}, diagnostic_root=diag)
        except ProductError as exc:
            return ObservedResponse(
                exc.status,
                {"ok": False, "error": {"code": exc.code, "message": str(exc), "details": exc.details}},
                diagnostic_root=diag,
            )
        except Exception as exc:
            code = getattr(exc, "code", "internal_error")
            status = getattr(exc, "status", 500)
            if not isinstance(status, int) or not 400 <= status <= 599:
                status = 500
            record_operation_failure(exc, "dashboard.dispatch", code=str(code), directory=diag)
            return ObservedResponse(
                status,
                {
                    "ok": False,
                    "error": {
                        "code": str(code),
                        "message": redact_diagnostic_text(str(exc))[:300],
                        "details": {},
                    },
                },
                diagnostic_root=diag,
            )

    def _dispatch(self, method: str, target: str, body: dict[str, Any]) -> Any:
        parsed = urlsplit(target)
        if not parsed.path.startswith("/api/product/"):
            raise ProductError("not_found", "未找到接口。", 404)
        path = parsed.path.removeprefix("/api/product/").rstrip("/")
        query = {k: vals[-1] for k, vals in parse_qs(parsed.query).items()}
        raw_query = parse_qs(parsed.query, keep_blank_values=True)
        cfg = self.config

        if method == "GET":
            return self._dispatch_get(path, query, raw_query, cfg)
        if method == "PUT":
            if path == "setup":
                if set(body) != {"config", "revision_sha256"}:
                    raise ProductError("invalid_setup_request", "提交config与revision_sha256。")
                if body["revision_sha256"] != self._config_revision:
                    raise ProductError("stale_setup", "连接配置已变化，请刷新后再保存。", 409)
                validated = validate_config(body["config"], self.root)
                self._settings_file.commit(validated, expected_sha256=self._config_revision)
                self._load()
                return {
                    "config": self.config,
                    "revision_sha256": self._config_revision,
                    "editable": True,
                    "config_path": str(self.config_path),
                    "credential_values_returned": False,
                }
            raise ProductError("method_or_route_not_allowed", "该接口或方法不支持。", 405)
        if method == "POST":
            return self._dispatch_post(path, body, cfg)
        raise ProductError("method_or_route_not_allowed", "该接口或方法不支持。", 405)

    def _dispatch_get(self, path: str, query: dict[str, str], raw_query: dict[str, list[str]], cfg: dict[str, Any]) -> Any:
        if path == "health":
            return {"status": "ok", "api_only": not self._ui_served, "ui_served": self._ui_served}
        if path == "status":
            owner, execution = self._safe_status_pair()
            return {
                "api_version": "1.0.0",
                "csrf_token": self.csrf_token,
                "ui_served": self._ui_served,
                "api_only": not self._ui_served,
                "owner": owner,
                "execution": execution,
                "data": {
                    "workspace_kind": cfg["workspace_kind"],
                    "workspace_label": cfg["workspace_label"],
                    "workspace_root": cfg["workspace_root"],
                },
                "read_has_model_calls": False,
                "owner_job_facade": {
                    "wire_protocol": WIRE_PROTOCOL,
                    "mapping_version": MAPPING_VERSION,
                    "routes": {
                        "submit": "POST jobs/submit",
                        "status": "GET jobs/{owner_job_id}",
                        "actions": "GET jobs/{owner_job_id} via job_view.allowed_actions",
                        "act": "POST jobs/{owner_job_id}/{cancel|resume|retry|reconcile}",
                        "list": "GET jobs?cursor&limit",
                        "command_binding": "GET jobs/commands/{command_id}",
                    },
                    "limits_ref_registry": [],
                    "job_id_kinds": ["run"],
                },
            }
        if path == "setup":
            return {
                "config": cfg,
                "revision_sha256": self._config_revision,
                "editable": True,
                "config_path": str(self.config_path),
                "credential_values_returned": False,
            }
        if path == "doctor":
            owner = self._safe_owner_status()
            return {
                "owner": owner,
                "execution": {"available": True, "engine": "fast_direct"},
                "ready": bool(owner.get("available")),
                "environment_presence": {
                    "ZAI_API_KEY": bool(os.environ.get("ZAI_API_KEY")),
                    "MINIMAX_API_KEY": bool(os.environ.get("MINIMAX_API_KEY")),
                    "DEEPSEEK_API_KEY": bool(os.environ.get("DEEPSEEK_API_KEY")),
                },
                "API_requests": 0,
                "network_calls": 0,
            }
        if path == "background/status":
            try:
                cap = float(query.get("daily_usd_cap", "2.0"))
            except ValueError as exc:
                raise ProductError("invalid_query", "每日预算参数无效。") from exc
            return read_background_monitor(self.config_path, cfg, iqs_root=self.root, daily_usd_cap=cap)
        if path == "llm-telemetry":
            window = query.get("window", "today")
            if window not in {"today", "7d", "30d"}:
                raise ProductError("invalid_query", "时间窗口参数无效，仅支持 today / 7d / 30d。")
            try:
                cap = float(query.get("daily_usd_cap", "2.0"))
            except ValueError as exc:
                raise ProductError("invalid_query", "每日预算参数无效。") from exc
            return read_iqs_llm_telemetry(
                cfg, iqs_root=self.root, window=window, daily_usd_cap=cap
            )
        if path == "leaderboard":
            return self._read_leaderboard(query, cfg)
        if path == "reports":
            return list_strategy_reports(
                resolve_reports_root(cfg, fallback_iqs_root=self.root),
                category=query.get("category"),
                query=query.get("query") if "query" in query else query.get("q"),
                version=query.get("version"),
            )
        m = re.fullmatch(r"reports/([A-Za-z0-9][A-Za-z0-9._-]{0,191})", path)
        if m:
            return get_strategy_report(resolve_reports_root(cfg, fallback_iqs_root=self.root), m[1])
        if path == "jobs":
            return self._jobs().list_jobs(cursor=query.get("cursor"), limit=query.get("limit", "50"))
        m = re.fullmatch(r"jobs/commands/([A-Za-z0-9][A-Za-z0-9._:\-]{0,127})", path)
        if m:
            return self._jobs().get_command(m[1])
        m = re.fullmatch(r"jobs/([A-Za-z0-9][A-Za-z0-9._:\-]{0,127})", path)
        if m:
            return self._jobs().get_status(m[1])
        if path == "results":
            return self._read_results(query)
        if path == "coverage":
            return self._owner().coverage()
        if path in {"entity", "entity-view", "history", "facts"}:
            eid = query.get("id", query.get("entity_id", ""))
            if not eid:
                raise ProductError("entity_required", "请选择已注册公司。")
            if path == "entity":
                res = self._entity_cache.get_or_load(
                    cfg["workspace_root"], self._config_revision, eid, lambda: self._owner().entity(eid)
                )
                res["iqs_link"] = self._assessments().iqs_link(eid, query.get("return"))
                return res
            if path == "entity-view":
                res = self._owner().entity_view(eid)
                if isinstance(res, dict):
                    res["iqs_link"] = self._assessments().iqs_link(eid, query.get("return"))
                return res
            return getattr(self._owner(), path)(eid)
        if path == "link":
            eid = query.get("id", query.get("entity_id", ""))
            pin_list = raw_query.get("result") or raw_query.get("result_id") or []
            pin_id: str | None = pin_list[0] if pin_list else None
            assessments = self._assessments()
            link = assessments.iqs_link(eid, query.get("return"))
            if pin_id:
                pin_data = assessments.read_company_result(eid, pin_id)
                link = pin_company_result_route(link, pin_data["company_result"])
            return link
        if path == "company/result":
            eid = query.get("id", query.get("entity_id", ""))
            if not eid:
                raise ProductError("entity_required", "请选择已注册公司。")
            rid_list = raw_query.get("result_id") or []
            rid: str | None = rid_list[0] if rid_list else None
            return self._assessments().company_assessment_result(eid, rid, query.get("return"))
        if path == "company/history":
            eid = query.get("id", query.get("entity_id", ""))
            if not eid:
                raise ProductError("entity_required", "请选择已注册公司。")
            try:
                lim, off = int(query.get("limit", "20")), int(query.get("offset", "0"))
                if lim < 1 or off < 0:
                    raise ValueError
            except ValueError as exc:
                raise ProductError("invalid_query", "公司结果分页无效。") from exc
            return self._assessments().company_assessment_history(eid, lim, off)
        if path == "company/answers":
            eid = query.get("id", query.get("entity_id", ""))
            if not eid:
                raise ProductError("entity_required", "请选择已注册公司。")
            inc = query.get("include_history", "").lower() in {"1", "true", "yes"}
            return read_company_answers(cfg, eid, iqs_root=self.root, include_history=inc)
        if path == "universe":
            return self._owner().universe_list(query.get("universe_id", cfg["universe_id"]))
        if path == "universe/request":
            payload = {k: query[k] for k in ("universe_id", "idempotency_key", "request_id") if k in query}
            return read_membership_request(self._owner(), payload)
        if path == "universe/history":
            try:
                lim = int(query.get("limit", "50"))
                after_ver: int | None = int(query["after_version"]) if "after_version" in query else None
                pin_ver: int | None = int(query["version_pin"]) if "version_pin" in query else None
            except ValueError as exc:
                raise ProductError("invalid_query", "成员历史参数无效。") from exc
            return read_membership_history(
                self._owner(),
                {
                    "universe_id": query.get("universe_id", cfg["universe_id"]),
                    "entity_id": query.get("entity_id"),
                    "limit": lim,
                    "after_version": after_ver,
                    "version_pin": pin_ver,
                },
            )
        raise ProductError("method_or_route_not_allowed", "该接口或方法不支持。", 405)

    def _dispatch_post(self, path: str, body: dict[str, Any], cfg: dict[str, Any]) -> Any:
        del cfg
        if path == "jobs/submit":
            return self._jobs().submit_run_scan(body)
        m = re.fullmatch(rf"jobs/({OWNER_JOB_ID_PATTERN})/(cancel|resume|retry|reconcile)", path)
        if m:
            if not isinstance(body, dict) or set(body) != {"idempotency_key"} or not isinstance(body.get("idempotency_key"), str):
                raise ProductError("invalid_body", "job动作体必须是{idempotency_key}。")
            return self._jobs().act(m[1], {"action": m[2], "idempotency_key": body["idempotency_key"]})
        if path == "universe/preview":
            if body.get("idempotency_key") is not None:
                return preview_keyed_membership(self._owner(), body)
            return self._owner().universe_preview(body)
        if path == "universe/apply":
            if body.get("idempotency_key") is not None:
                return apply_keyed_membership(self._owner(), body)
            return self._owner().universe_apply(body)
        raise ProductError("method_or_route_not_allowed", "该接口或方法不支持。", 405)

    def _read_results(self, query: dict[str, str]) -> dict[str, Any]:
        try:
            lim, off = int(query.get("limit", "50")), int(query.get("offset", "0"))
            filters = json.loads(query.get("filters", "{}"))
            conditions = json.loads(query.get("conditions", "[]"))
            combine = query.get("condition_combine", "all")
            if not isinstance(filters, dict) or not isinstance(conditions, list) or combine not in {"all", "any"} or lim < 1 or off < 0:
                raise ValueError
        except (ValueError, TypeError) as exc:
            raise ProductError("invalid_query", "分页或筛选条件无效。") from exc
        sel = {
            "query": query.get("query", ""),
            "filters": filters,
            "conditions": conditions,
            "condition_combine": combine,
            "view": query.get("view", "all_relevant"),
            "limit": lim,
        }
        fp = hashlib.sha256(json.dumps(sel, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        tok = query.get("snapshot_token")
        snap = self._snapshots.read(tok, fp, self._config_revision)
        res = self._owner().search(
            sel["query"],
            lim,
            off,
            filters=filters,
            conditions=conditions or None,
            condition_combine=combine,
            view=sel["view"],
            snapshot=snap,
        )
        if isinstance(res, dict) and isinstance(res.get("snapshot"), dict):
            out_tok = self._snapshots.retain(tok if snap is not None else None, res["snapshot"], fp, self._config_revision)
            res["snapshot_token"] = out_tok
            res["snapshot_refreshed"] = bool(tok or off) and out_tok != tok
        return res

    def _read_leaderboard(self, query: dict[str, str], cfg: dict[str, Any]) -> dict[str, Any]:
        def _opt_float(k: str) -> float | None:
            raw = query.get(k)
            return float(raw) if isinstance(raw, str) and raw else None

        def _opt_int(k: str) -> int | None:
            raw = query.get(k)
            return int(raw) if isinstance(raw, str) and raw else None

        try:
            search_q = query["query"] if "query" in query else query.get("q", "")
            return read_leaderboard(
                cfg,
                iqs_root=self.root,
                universe_id=query.get("universe_id") or cfg.get("universe_id"),
                query=str(search_q),
                market=query.get("market", ""),
                sector=query.get("sector", ""),
                status=query.get("status", "all"),
                min_avg_score=_opt_float("min_avg_score"),
                min_quality_score=_opt_float("min_quality_score"),
                min_attractiveness_score=_opt_float("min_attractiveness_score"),
                min_reversal_score=_opt_float("min_reversal_score"),
                reversal_status=query.get("reversal_status", ""),
                exclude_vetoed=str(query.get("exclude_vetoed", "")).strip().lower() in {"1", "true", "yes"},
                exclude_lens_alerts=str(query.get("exclude_lens_alerts", "")).strip().lower() in {"1", "true", "yes"},
                moat_archetype=query.get("moat_archetype", ""),
                min_archetype_score=_opt_float("min_archetype_score"),
                min_scored=_opt_int("min_scored"),
                dimension=query.get("dimension", ""),
                min_dimension_score=_opt_float("min_dimension_score"),
                question_id=query.get("question_id", ""),
                min_question_score=_opt_float("min_question_score"),
                sort_by=query.get("sort_by", "avg_score"),
                sort_dir=query.get("sort_dir", "desc"),
                limit=int(query.get("limit", "100")),
                offset=int(query.get("offset", "0")),
            )
        except ValueError as exc:
            raise ProductError("invalid_query", "排行榜筛选参数无效。") from exc
