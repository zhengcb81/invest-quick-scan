"""Direct owner job manager for InvestQuickScan backed by ``fast_runner``.

Implements the frozen ``iqs-job/1`` contract required by ``investment-dashboard``
without StockQAbyLLM, multi-stage prepare/delivery ceremony, or legacy batch stores.
Every ``run_scan`` command launches ``run_iqs_fast_tick`` directly in a background
thread while preserving durable command idempotency and the 12-field ``JobView``.
"""
from __future__ import annotations

import base64
import hashlib
import json
import re
import secrets
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping

from ..foundation.api import atomic_write_json
from .dashboard_configuration import ProductError
from .fast_runner import run_iqs_fast_tick

__all__ = [
    "FastJobManager",
    "MAPPING_VERSION",
    "OWNER_ID",
    "OWNER_JOB_ID_PATTERN",
    "WIRE_PROTOCOL",
]

OWNER_ID = "invest-quick-scan"
WIRE_PROTOCOL = "iqs-job/1"
MAPPING_VERSION = "iqs.owner_job_actions/1.0.0"
OWNER_JOB_ID_PATTERN = r"run-[a-f0-9]{32}"
_JOB_ID_RE = re.compile(OWNER_JOB_ID_PATTERN)
_COMMAND_ID_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:\-]{0,127}")
_IDEMPOTENCY_RE = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/+-]{0,255}")
_VALID_ACTIONS = frozenset({"cancel", "resume", "retry", "reconcile"})
_MAX_PAGE_LIMIT = 100


def _now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _api_error(code: str, message: str, correlation_id: str = "", *, retryable: bool = False) -> dict[str, Any]:
    return {
        "code": str(code)[:200],
        "message": str(message)[:500],
        "owner": OWNER_ID,
        "retryable": bool(retryable),
        "next_actions": [],
        "correlation_id": str(correlation_id)[:200],
    }


def _cost_value(usd: float) -> dict[str, Any]:
    return {
        "value": f"{max(0.0, float(usd)):.6f}",
        "currency": "USD",
        "unit": "USD",
        "scale": 0,
        "period_start": None,
        "period_end": None,
        "period_kind": None,
        "fiscal_year": None,
        "basis": None,
        "scenario": None,
        "actual_or_forecast": "actual",
        "analysis_subject_id": None,
    }


class FastJobManager:
    """Durable JSON-backed job ledger launching ``run_iqs_fast_tick`` directly."""

    def __init__(
        self,
        state_root: Path | str,
        *,
        config_path: Path | str,
        iqs_root: Path | str,
        runner: Callable[..., dict[str, Any]] | None = None,
    ) -> None:
        self.state_root = Path(state_root).resolve()
        self.config_path = Path(config_path).resolve()
        self.iqs_root = Path(iqs_root).resolve()
        self._runner = runner or run_iqs_fast_tick
        self._ledger_path = self.state_root / "fast-jobs.json"
        self._lock = threading.RLock()
        self._threads: dict[str, threading.Thread] = {}

    def _load(self) -> dict[str, Any]:
        if not self._ledger_path.is_file():
            return {"jobs": {}, "commands": {}}
        try:
            doc = json.loads(self._ledger_path.read_text(encoding="utf-8"))
            if isinstance(doc, dict) and isinstance(doc.get("jobs"), dict) and isinstance(doc.get("commands"), dict):
                return doc
        except (OSError, ValueError):
            pass
        return {"jobs": {}, "commands": {}}

    def _save(self, doc: dict[str, Any]) -> None:
        self.state_root.mkdir(parents=True, exist_ok=True)
        atomic_write_json(self._ledger_path, doc)

    @staticmethod
    def _validate_command(command: Any) -> dict[str, Any]:
        required = {
            "command_id",
            "idempotency_key",
            "owner",
            "company",
            "requested_action",
            "explicit_scope",
            "as_of",
            "limits_ref",
        }
        if not isinstance(command, Mapping) or set(command) != required:
            raise ProductError("command_invalid", "命令必须是完整CommandRequest字段且不含未知字段。", 400)
        cmd_id = command["command_id"]
        if not isinstance(cmd_id, str) or not _COMMAND_ID_RE.fullmatch(cmd_id):
            raise ProductError("command_id_invalid", "command_id格式无效。", 400)
        idem = command["idempotency_key"]
        if not isinstance(idem, str) or not _IDEMPOTENCY_RE.fullmatch(idem):
            raise ProductError("idempotency_key_invalid", "idempotency_key格式无效。", 400)
        if command["owner"] != OWNER_ID or command["requested_action"] != "run_scan":
            raise ProductError("command_owner_mismatch", "本owner只接受invest-quick-scan的run_scan命令。", 400)
        if not isinstance(command["company"], Mapping) or not isinstance(command["explicit_scope"], Mapping):
            raise ProductError("command_invalid", "company与explicit_scope必须是JSON对象。", 400)
        return dict(command)

    def _project_view(self, rec: Mapping[str, Any]) -> dict[str, Any]:
        status = str(rec.get("status") or "unknown")
        if status not in {"queued", "running", "succeeded", "failed", "cancelled", "unknown"}:
            status = "unknown"
        if status in {"queued", "running"}:
            actions = ["cancel", "reconcile"]
        elif status == "unknown":
            actions = ["reconcile"]
        else:
            actions = []
        cost_usd = rec.get("cost_usd")
        has_cost = isinstance(cost_usd, (int, float)) and not isinstance(cost_usd, bool)
        cost_val = _cost_value(float(cost_usd)) if isinstance(cost_usd, (int, float)) and not isinstance(cost_usd, bool) else None
        return {
            "command_id": str(rec["command_id"]),
            "owner": OWNER_ID,
            "owner_job_id": str(rec["owner_job_id"]),
            "status": status,
            "status_known": status != "unknown",
            "allowed_actions": actions,
            "started_at": rec.get("started_at"),
            "updated_at": str(rec.get("updated_at") or rec.get("started_at") or _now_iso()),
            "cost": cost_val,
            "cost_state": "known" if has_cost else "unknown",
            "error": rec.get("error"),
            "recovery_capability": "durable_owner_job",
        }

    def _launch_worker(self, job_id: str, entity_ids: list[str] | None, stage: str, as_of: str | None) -> None:
        def _run() -> None:
            try:
                report = self._runner(
                    self.config_path,
                    daily_usd_cap=2.0,
                    max_companies=max(1, len(entity_ids)) if entity_ids else 5,
                    stage=stage,
                    as_of=as_of,
                    entity_ids=entity_ids,
                    tick_seconds=1800.0,
                    iqs_root=self.iqs_root,
                )
                now = _now_iso()
                with self._lock:
                    doc = self._load()
                    rec = doc["jobs"].get(job_id)
                    if rec is not None and rec.get("status") != "cancelled":
                        st = str(report.get("status") or "ok")
                        rec["status"] = "succeeded" if st in {"ok", "dry_run", "skipped_busy"} else "failed"
                        rec["updated_at"] = now
                        spent = report.get("today_spent_usd")
                        if isinstance(spent, (int, float)) and not isinstance(spent, bool):
                            rec["cost_usd"] = float(spent)
                        if rec["status"] == "failed":
                            rec["error"] = _api_error(
                                str(report.get("stop_reason") or "fast_scan_failed"),
                                "快速扫描未完成。",
                                job_id,
                                retryable=True,
                            )
                        self._save(doc)
            except Exception as exc:
                now = _now_iso()
                with self._lock:
                    doc = self._load()
                    rec = doc["jobs"].get(job_id)
                    if rec is not None and rec.get("status") != "cancelled":
                        rec["status"] = "failed"
                        rec["updated_at"] = now
                        rec["error"] = _api_error(type(exc).__name__, "快速扫描执行异常。", job_id, retryable=True)
                        self._save(doc)

        thread = threading.Thread(target=_run, daemon=True, name=f"iqs-job-{job_id[:12]}")
        self._threads[job_id] = thread
        thread.start()

    def submit_run_scan(self, body: Mapping[str, Any]) -> dict[str, Any]:
        if not isinstance(body, Mapping) or "command_request" not in body:
            raise ProductError("command_invalid", "请求须包含command_request。", 400)
        command = self._validate_command(body["command_request"])
        cmd_id = command["command_id"]
        idem_key = command["idempotency_key"]
        fp = hashlib.sha256(
            json.dumps(command, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
        ).hexdigest()

        with self._lock:
            doc = self._load()
            existing_job_id = doc["commands"].get(cmd_id)
            if existing_job_id and existing_job_id in doc["jobs"]:
                rec = doc["jobs"][existing_job_id]
                if rec.get("fingerprint") != fp:
                    raise ProductError("command_conflict", "同command_id已绑定不同请求。", 409)
                return {"protocol": WIRE_PROTOCOL, "job_view": self._project_view(rec)}
            for rec in doc["jobs"].values():
                if rec.get("idempotency_key") == idem_key:
                    if rec.get("fingerprint") != fp:
                        raise ProductError("idempotency_conflict", "同idempotency_key已绑定不同请求。", 409)
                    return {"protocol": WIRE_PROTOCOL, "job_view": self._project_view(rec)}

            job_id = f"run-{secrets.token_hex(16)}"
            now = _now_iso()
            company = command["company"]
            scope = command["explicit_scope"]
            eids: list[str] = []
            if isinstance(company.get("entity_id"), str) and company["entity_id"].strip():
                eids.append(company["entity_id"].strip())
            if isinstance(scope.get("entity_ids"), list):
                for item in scope["entity_ids"]:
                    if isinstance(item, str) and item.strip() and item.strip() not in eids:
                        eids.append(item.strip())
            stage = str(scope.get("stage") or "auto")
            if stage not in {"auto", "basic", "specialized", "facts"}:
                stage = "auto"
            as_of = command.get("as_of") if isinstance(command.get("as_of"), str) else None

            rec = {
                "owner_job_id": job_id,
                "command_id": cmd_id,
                "idempotency_key": idem_key,
                "fingerprint": fp,
                "status": "running",
                "started_at": now,
                "updated_at": now,
                "cost_usd": 0.0,
                "error": None,
                "entity_ids": eids or None,
                "stage": stage,
                "as_of": as_of,
            }
            doc["jobs"][job_id] = rec
            doc["commands"][cmd_id] = job_id
            self._save(doc)
            self._launch_worker(job_id, eids or None, stage, as_of)
            return {"protocol": WIRE_PROTOCOL, "job_view": self._project_view(rec)}

    def get_status(self, owner_job_id: str) -> dict[str, Any]:
        if not isinstance(owner_job_id, str) or not _JOB_ID_RE.fullmatch(owner_job_id):
            raise ProductError("owner_job_id_invalid", "owner_job_id格式无效。", 400)
        with self._lock:
            doc = self._load()
            rec = doc["jobs"].get(owner_job_id)
            if rec is None:
                raise ProductError("job_not_found", "未找到该扫描任务。", 404)
            return {"protocol": WIRE_PROTOCOL, "job_view": self._project_view(rec)}

    def get_command(self, command_id: str) -> dict[str, Any]:
        if not isinstance(command_id, str) or not _COMMAND_ID_RE.fullmatch(command_id):
            raise ProductError("command_id_invalid", "command_id格式无效。", 400)
        with self._lock:
            doc = self._load()
            job_id = doc["commands"].get(command_id)
            rec = doc["jobs"].get(job_id) if job_id else None
            if rec is None:
                raise ProductError("job_not_found", "未找到该命令对应的任务。", 404)
            return {"protocol": WIRE_PROTOCOL, "job_view": self._project_view(rec)}

    def list_jobs(self, *, cursor: str | None = None, limit: int | str = 50) -> dict[str, Any]:
        try:
            lim = int(limit)
            if lim < 1 or lim > _MAX_PAGE_LIMIT:
                raise ValueError
        except (TypeError, ValueError) as exc:
            raise ProductError("invalid_query", "任务分页参数无效。", 400) from exc
        offset = 0
        if cursor is not None:
            try:
                raw = base64.urlsafe_b64decode(cursor + "=" * (-len(cursor) % 4)).decode("utf-8")
                offset = int(raw)
                if offset < 0:
                    raise ValueError
            except Exception as exc:
                raise ProductError("cursor_invalid", "cursor无效。", 400) from exc
        with self._lock:
            doc = self._load()
            rows = sorted(
                doc["jobs"].values(),
                key=lambda r: (str(r.get("updated_at") or ""), str(r.get("owner_job_id") or "")),
                reverse=True,
            )
            page_rows = rows[offset : offset + lim]
            next_off = offset + lim if offset + lim < len(rows) else None
            next_cursor = (
                base64.urlsafe_b64encode(str(next_off).encode("utf-8")).rstrip(b"=").decode("ascii")
                if next_off is not None
                else None
            )
            snap_id = hashlib.sha256(f"{len(rows)}|{rows[0]['owner_job_id'] if rows else ''}".encode()).hexdigest()[:16]
            return {
                "protocol": WIRE_PROTOCOL,
                "items": [self._project_view(r) for r in page_rows],
                "page": {
                    "next_cursor": next_cursor,
                    "snapshot_id": f"iqsjobs-{snap_id}",
                    "total": len(rows),
                    "total_status": "exact",
                },
            }

    def act(self, owner_job_id: str, request: Mapping[str, Any]) -> dict[str, Any]:
        if not isinstance(owner_job_id, str) or not _JOB_ID_RE.fullmatch(owner_job_id):
            raise ProductError("owner_job_id_invalid", "owner_job_id格式无效。", 400)
        action = request.get("action")
        if action not in _VALID_ACTIONS:
            raise ProductError("invalid_action", "动作仅支持 cancel/resume/retry/reconcile。", 400)
        with self._lock:
            doc = self._load()
            rec = doc["jobs"].get(owner_job_id)
            if rec is None:
                raise ProductError("job_not_found", "未找到该扫描任务。", 404)
            outcome = "noop"
            if action == "cancel" and rec.get("status") in {"queued", "running"}:
                rec["status"] = "cancelled"
                rec["updated_at"] = _now_iso()
                self._save(doc)
                outcome = "cancelled"
            elif action == "reconcile":
                thread = self._threads.get(owner_job_id)
                if rec.get("status") == "running" and (thread is None or not thread.is_alive()):
                    rec["status"] = "failed"
                    rec["updated_at"] = _now_iso()
                    rec["error"] = _api_error("worker_exited", "原后台线程已退出。", owner_job_id, retryable=True)
                    self._save(doc)
                outcome = "reconciled"
            elif action in {"resume", "retry"}:
                raise ProductError("action_not_allowed", f"当前任务不支持 {action}，请提交新扫描。", 409)
            return {
                "protocol": WIRE_PROTOCOL,
                "job_view": self._project_view(rec),
                "action_result": {"action": action, "outcome": outcome},
            }
