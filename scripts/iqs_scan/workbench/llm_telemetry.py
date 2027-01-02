"""Read-only multi-window background LLM telemetry and stuck diagnostics for IQS.

Reads strictly in read-only mode from ``work.sqlite`` (``quick_scan_budget_attempt``),
``scan_observations.sqlite`` (``quick_scan_observation``), ``iqs-background-status.json``,
and ``iqs-background-runs.jsonl``. Emits zero host paths and zero credentials.
"""
from __future__ import annotations

import contextlib
import json
import sqlite3
from collections.abc import Callable, Mapping
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from ..providers.model_config import load_zero_cost_models
from .model_switches import is_provider_disabled
from .worker_catalog import resolve_observations_db_path, resolve_work_db_path

__all__ = [
    "IQS_LLM_TELEMETRY_SCHEMA",
    "read_iqs_llm_telemetry",
]

IQS_LLM_TELEMETRY_SCHEMA = "iqs-bg-llm-telemetry/1"

_WINDOW_DAYS: dict[str, int] = {
    "today": 1,
    "7d": 7,
    "30d": 30,
}
_RESERVED_BUDGET_STATUSES = (
    "reserved",
    "in_flight",
    "uncertain",
    "outcome_uncertain",
    "response_unpriced",
    "failure_unpriced",
)
_STALE_IN_FLIGHT_SECONDS = 600.0       # 10 minutes in_flight -> stuck
_STALE_TICK_HEARTBEAT_SECONDS = 600.0  # 10 minutes running tick without status/DB heartbeat -> stuck
_STALE_IDLE_BACKLOG_SECONDS = 5400.0   # 90 minutes idle with remaining backlog -> warning


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _utc_iso(dt: datetime) -> str:
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _parse_iso(value: Any) -> datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed.replace(tzinfo=timezone.utc) if parsed.tzinfo is None else parsed.astimezone(timezone.utc)


def _micro_to_usd(micros: int) -> float:
    return round(max(0, int(micros)) / 1_000_000.0, 6)


def _open_ro(path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(f"file:{path.resolve().as_posix()}?mode=ro", uri=True, timeout=5.0)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA busy_timeout=5000")
    return conn


def _read_json_safe(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        loaded = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    return loaded if isinstance(loaded, dict) else None


def _read_runs_jsonl(state_root: Path) -> list[dict[str, Any]]:
    runs_path = state_root / "iqs-background-runs.jsonl"
    if not runs_path.is_file():
        return []
    try:
        lines = runs_path.read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return []
    out: list[dict[str, Any]] = []
    for raw in lines:
        s = raw.strip()
        if not s:
            continue
        try:
            item = json.loads(s)
        except ValueError:
            continue
        if isinstance(item, dict):
            out.append(item)
    return out


def _load_configured_providers(
    iqs_root: Path,
    *,
    switches_path: Path | None,
    now_utc: datetime,
) -> list[dict[str, Any]]:
    models_json = iqs_root / "config" / "models.json"
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    doc = _read_json_safe(models_json)
    if doc and isinstance(doc.get("models"), list):
        for entry in doc["models"]:
            if not isinstance(entry, dict):
                continue
            prov = str(entry.get("provider") or "").strip().lower()
            model = str(entry.get("model") or "").strip()
            if not prov or prov in seen:
                continue
            seen.add(prov)
            out.append({
                "provider": prov,
                "model_id": model or prov,
                "disabled": is_provider_disabled(
                    prov, worker="invest_quick_scan", switches_path=switches_path, now=now_utc
                ),
            })
    if "deepseek_search" not in seen:
        out.append({
            "provider": "deepseek_search",
            "model_id": "external_retrieval_v1",
            "disabled": is_provider_disabled(
                "deepseek_search", worker="invest_quick_scan", switches_path=switches_path, now=now_utc
            ),
        })
    return out


def read_iqs_llm_telemetry(
    config: Mapping[str, Any],
    *,
    iqs_root: Path,
    window: str = "today",
    daily_usd_cap: float = 2.0,
    switches_path: Path | None = None,
    now_fn: Callable[[], datetime] = _utc_now,
) -> dict[str, Any]:
    """Return multi-window IQS background LLM telemetry & stuck diagnostics (read-only)."""
    norm_window = window if window in _WINDOW_DAYS else "today"
    window_days = _WINDOW_DAYS[norm_window]
    observed = now_fn().astimezone(timezone.utc)
    observed_epoch = observed.timestamp()

    today_start_dt = observed.replace(hour=0, minute=0, second=0, microsecond=0)
    today_start_epoch = today_start_dt.timestamp()
    window_start_dt = today_start_dt - timedelta(days=window_days - 1)
    window_start_epoch = window_start_dt.timestamp()
    window_start_iso = _utc_iso(window_start_dt)
    recent_1h_epoch = (observed - timedelta(hours=1)).timestamp()

    date_keys = [
        (window_start_dt + timedelta(days=offset)).strftime("%Y-%m-%d")
        for offset in range(window_days)
    ]
    daily_map: dict[str, dict[str, Any]] = {
        day: {
            "date": day,
            "llm_calls": 0,
            "search_calls": 0,
            "llm_succeeded": 0,
            "llm_failed": 0,
            "rate_limited": 0,
            "observations_written": 0,
            "cost_usd": 0.0,
            "provider_calls": {},
        }
        for day in date_keys
    }

    state_root = Path(str(config.get("state_root") or "")).resolve() if config.get("state_root") else None
    work_db = resolve_work_db_path(config)
    obs_db = resolve_observations_db_path(config)
    zero_cost_models = load_zero_cost_models(iqs_root, config)

    # Read status.json + mtime
    status_doc: dict[str, Any] | None = None
    status_mtime_dt: datetime | None = None
    if state_root is not None:
        st_path = state_root / "iqs-background-status.json"
        status_doc = _read_json_safe(st_path)
        if st_path.is_file():
            with contextlib.suppress(OSError):
                status_mtime_dt = datetime.fromtimestamp(st_path.stat().st_mtime, tz=timezone.utc)

    # Read runs.jsonl for windowed tick counts & recent ticks
    runs_records = _read_runs_jsonl(state_root) if state_root is not None else []
    ticks_in_window = 0
    ticks_failed_in_window = 0
    recent_ticks: list[dict[str, Any]] = []
    for rec in runs_records:
        st_iso = rec.get("started_at") or rec.get("finished_at")
        st_dt = _parse_iso(st_iso)
        if st_dt is not None and st_dt >= window_start_dt:
            ticks_in_window += 1
            if str(rec.get("status") or "") in {"failed", "error"}:
                ticks_failed_in_window += 1
    for rec in reversed(runs_records[-10:]):
        companies = rec.get("companies") if isinstance(rec.get("companies"), list) else []
        recent_ticks.append({
            "tick_id": rec.get("tick_id"),
            "started_at": rec.get("started_at"),
            "finished_at": rec.get("finished_at"),
            "status": rec.get("status"),
            "stop_reason": rec.get("stop_reason"),
            "active_stage": rec.get("active_stage"),
            "companies_count": len(companies),
            "today_spent_usd": rec.get("today_spent_usd"),
            "fast_stats": rec.get("fast_stats") if isinstance(rec.get("fast_stats"), dict) else None,
        })

    # Query work.sqlite (quick_scan_budget_attempt)
    today_settled_micros = 0
    today_reserved_payg_micros = 0
    window_settled_micros = 0
    window_reserved_micros = 0
    in_flight_count = 0
    oldest_in_flight_epoch: float | None = None
    last_db_activity_epoch: float | None = None
    recent_1h_total = 0
    recent_1h_failed = 0

    llm_summary = {
        "total_calls": 0,
        "llm_calls": 0,
        "search_calls": 0,
        "succeeded": 0,
        "failed": 0,
        "rate_limited": 0,
        "in_flight": 0,
        "cost_usd": 0.0,
    }
    models_out: list[dict[str, Any]] = []
    error_breakdown: list[dict[str, Any]] = []

    if work_db is not None and work_db.is_file():
        try:
            conn = _open_ro(work_db)
        except sqlite3.Error:
            conn = None
        if conn is not None:
            with contextlib.closing(conn):
                try:
                    has_tbl = conn.execute(
                        "SELECT 1 FROM sqlite_master WHERE type='table' AND name='quick_scan_budget_attempt'"
                    ).fetchone()
                    if has_tbl is not None:
                        cols = {
                            r[1]
                            for r in conn.execute("PRAGMA table_info(quick_scan_budget_attempt)").fetchall()
                        }
                        has_http = "http_status_code" in cols
                        has_in_flight = "in_flight" in cols
                        has_completed = "completed_at" in cols
                        has_currency = "currency" in cols
                        currency_clause = " AND currency = 'USD'" if has_currency else ""

                        # Live in-flight & oldest age
                        inf_where = "status = 'in_flight' OR in_flight = 1" if has_in_flight else "status = 'in_flight'"
                        r_inf = conn.execute(
                            f"SELECT COUNT(*) AS cnt, MIN(COALESCE(send_intent_at, created_at)) AS oldest_ep FROM quick_scan_budget_attempt WHERE ({inf_where})"
                        ).fetchone()
                        if r_inf:
                            in_flight_count = int(r_inf["cnt"] or 0)
                            if isinstance(r_inf["oldest_ep"], (int, float)):
                                oldest_in_flight_epoch = float(r_inf["oldest_ep"])

                        r_last = conn.execute(
                            "SELECT MAX(COALESCE(completed_at, send_intent_at, created_at)) AS latest_ep FROM quick_scan_budget_attempt"
                            if has_completed
                            else "SELECT MAX(COALESCE(send_intent_at, created_at)) AS latest_ep FROM quick_scan_budget_attempt"
                        ).fetchone()
                        if r_last and isinstance(r_last["latest_ep"], (int, float)):
                            last_db_activity_epoch = float(r_last["latest_ep"])

                        # Today spend
                        for r in conn.execute(
                            f"""
                            SELECT provider, model_requested, status, reserved_cost_micros, actual_cost_micros
                            FROM quick_scan_budget_attempt
                            WHERE COALESCE(send_intent_at, created_at) >= ? {currency_clause}
                            """,
                            (today_start_epoch,),
                        ).fetchall():
                            st = str(r["status"] or "")
                            if st == "settled":
                                today_settled_micros += max(0, int(r["actual_cost_micros"] or 0))
                            elif st in _RESERVED_BUDGET_STATUSES:
                                prov_l = str(r["provider"] or "").lower()
                                mod_l = str(r["model_requested"] or "").lower()
                                if (prov_l, mod_l) not in zero_cost_models:
                                    today_reserved_payg_micros += max(0, int(r["reserved_cost_micros"] or 0))

                        # Recent 1h error rate
                        if has_http:
                            r_1h = conn.execute(
                                """
                                SELECT COUNT(*) AS total,
                                       SUM(CASE WHEN status = 'settled' AND (http_status_code IS NULL OR http_status_code != 200) THEN 1 ELSE 0 END) AS bad
                                FROM quick_scan_budget_attempt
                                WHERE COALESCE(send_intent_at, created_at) >= ?
                                """,
                                (recent_1h_epoch,),
                            ).fetchone()
                            if r_1h:
                                recent_1h_total = int(r_1h["total"] or 0)
                                recent_1h_failed = int(r_1h["bad"] or 0)

                        # Window breakdown by provider & model
                        succ_expr = "CASE WHEN status = 'settled' AND http_status_code = 200 THEN 1 ELSE 0 END" if has_http else "CASE WHEN status = 'settled' THEN 1 ELSE 0 END"
                        rl_expr = "CASE WHEN http_status_code = 429 THEN 1 ELSE 0 END" if has_http else "0"
                        fail_expr = "CASE WHEN status = 'settled' AND (http_status_code IS NULL OR http_status_code NOT IN (200, 429)) THEN 1 ELSE 0 END" if has_http else "0"
                        inf_expr = f"CASE WHEN {inf_where} THEN 1 ELSE 0 END"
                        avg_dur_expr = (
                            "CASE WHEN status = 'settled' AND http_status_code = 200 AND completed_at IS NOT NULL AND send_intent_at IS NOT NULL AND completed_at >= send_intent_at THEN completed_at - send_intent_at END"
                            if (has_completed and has_http)
                            else "NULL"
                        )
                        res_ph = ",".join("?" for _ in _RESERVED_BUDGET_STATUSES)
                        sql_models = f"""
                        SELECT
                            provider,
                            model_requested,
                            COUNT(*) AS calls,
                            SUM({succ_expr}) AS succeeded,
                            SUM({rl_expr}) AS rate_limited,
                            SUM({fail_expr}) AS other_failed,
                            SUM({inf_expr}) AS in_flight,
                            SUM(CASE WHEN status = 'settled' THEN COALESCE(actual_cost_micros, 0) ELSE 0 END) AS spent_micros,
                            SUM(CASE WHEN status IN ({res_ph}) THEN COALESCE(reserved_cost_micros, 0) ELSE 0 END) AS reserved_micros,
                            AVG({avg_dur_expr}) AS avg_dur,
                            MAX(COALESCE(send_intent_at, created_at)) AS last_ep
                        FROM quick_scan_budget_attempt
                        WHERE COALESCE(send_intent_at, created_at) >= ? {currency_clause}
                        GROUP BY provider, model_requested
                        ORDER BY calls DESC, provider ASC, model_requested ASC
                        """
                        for r in conn.execute(sql_models, (*_RESERVED_BUDGET_STATUSES, window_start_epoch)).fetchall():
                            prov = str(r["provider"] or "").lower()
                            mod = str(r["model_requested"] or "")
                            calls = int(r["calls"] or 0)
                            succ = int(r["succeeded"] or 0)
                            rl = int(r["rate_limited"] or 0)
                            ofail = int(r["other_failed"] or 0)
                            inf = int(r["in_flight"] or 0)
                            spent_m = max(0, int(r["spent_micros"] or 0))
                            res_m = max(0, int(r["reserved_micros"] or 0))
                            avg_d = r["avg_dur"]
                            last_ep = r["last_ep"]

                            window_settled_micros += spent_m
                            if (prov, mod.lower()) not in zero_cost_models:
                                window_reserved_micros += res_m
                            llm_summary["total_calls"] += calls
                            if prov == "deepseek_search":
                                llm_summary["search_calls"] += calls
                            else:
                                llm_summary["llm_calls"] += calls
                            llm_summary["succeeded"] += succ
                            llm_summary["rate_limited"] += rl
                            llm_summary["failed"] += ofail
                            llm_summary["in_flight"] += inf

                            models_out.append({
                                "provider": prov,
                                "model_id": mod,
                                "calls": calls,
                                "succeeded": succ,
                                "failed": ofail,
                                "rate_limited": rl,
                                "unknown": 0,
                                "in_flight": inf,
                                "input_tokens": 0,
                                "output_tokens": 0,
                                "total_tokens": 0,
                                "cost_usd": _micro_to_usd(spent_m),
                                "avg_latency_seconds": (
                                    round(float(avg_d), 1)
                                    if isinstance(avg_d, (int, float)) and avg_d >= 0
                                    else None
                                ),
                                "last_called_at": (
                                    _utc_iso(datetime.fromtimestamp(float(last_ep), tz=timezone.utc))
                                    if isinstance(last_ep, (int, float))
                                    else None
                                ),
                                "disabled_by_user": is_provider_disabled(
                                    prov, worker="invest_quick_scan", switches_path=switches_path, now=observed
                                ),
                            })

                        # Daily series in window
                        sql_daily = f"""
                        SELECT
                            strftime('%Y-%m-%d', COALESCE(send_intent_at, created_at), 'unixepoch') AS day,
                            provider,
                            COUNT(*) AS calls,
                            SUM({succ_expr}) AS succeeded,
                            SUM({rl_expr}) AS rate_limited,
                            SUM({fail_expr}) AS other_failed,
                            SUM(CASE WHEN status = 'settled' THEN COALESCE(actual_cost_micros, 0) ELSE 0 END) AS spent_micros
                        FROM quick_scan_budget_attempt
                        WHERE COALESCE(send_intent_at, created_at) >= ? {currency_clause}
                        GROUP BY day, provider
                        ORDER BY day ASC
                        """
                        for r in conn.execute(sql_daily, (window_start_epoch,)).fetchall():
                            day = str(r["day"] or "")
                            if day not in daily_map:
                                continue
                            prov = str(r["provider"] or "").lower()
                            calls = int(r["calls"] or 0)
                            entry = daily_map[day]
                            if prov == "deepseek_search":
                                entry["search_calls"] += calls
                            else:
                                entry["llm_calls"] += calls
                                entry["llm_succeeded"] += int(r["succeeded"] or 0)
                                entry["llm_failed"] += int(r["other_failed"] or 0)
                                entry["rate_limited"] += int(r["rate_limited"] or 0)
                            entry["cost_usd"] = round(
                                entry["cost_usd"] + _micro_to_usd(int(r["spent_micros"] or 0)), 6
                            )
                            if prov:
                                entry["provider_calls"][prov] = entry["provider_calls"].get(prov, 0) + calls

                        # Error breakdown in window
                        if has_http:
                            for r in conn.execute(
                                """
                                SELECT
                                    CASE
                                        WHEN http_status_code = 429 THEN 'HTTP_429_RATE_LIMIT'
                                        WHEN http_status_code IS NULL THEN 'TRANSPORT_OR_TIMEOUT'
                                        ELSE 'HTTP_' || CAST(http_status_code AS TEXT)
                                    END AS err_code,
                                    COUNT(*) AS cnt,
                                    MAX(COALESCE(completed_at, send_intent_at, created_at)) AS last_ep
                                FROM quick_scan_budget_attempt
                                WHERE COALESCE(send_intent_at, created_at) >= ?
                                  AND status = 'settled'
                                  AND (http_status_code IS NULL OR http_status_code != 200)
                                GROUP BY err_code
                                ORDER BY cnt DESC, err_code ASC
                                LIMIT 10
                                """,
                                (window_start_epoch,),
                            ).fetchall():
                                last_ep = r["last_ep"]
                                error_breakdown.append({
                                    "error_code": str(r["err_code"]),
                                    "count": int(r["cnt"] or 0),
                                    "last_seen_at": (
                                        _utc_iso(datetime.fromtimestamp(float(last_ep), tz=timezone.utc))
                                        if isinstance(last_ep, (int, float))
                                        else None
                                    ),
                                })
                except sqlite3.Error:
                    pass

    llm_summary["cost_usd"] = _micro_to_usd(window_settled_micros)

    # Query scan_observations.sqlite for windowed observations & companies touched
    obs_window_written = 0
    obs_window_companies = 0
    obs_all_time_total = 0
    obs_all_time_companies = 0
    latest_obs_iso: str | None = None
    if obs_db is not None and obs_db.is_file():
        try:
            oconn = _open_ro(obs_db)
        except sqlite3.Error:
            oconn = None
        if oconn is not None:
            with contextlib.closing(oconn):
                try:
                    r_all = oconn.execute(
                        "SELECT COUNT(*) AS cnt, COUNT(DISTINCT entity_id) AS ents, MAX(observed_at) AS latest FROM quick_scan_observation"
                    ).fetchone()
                    if r_all:
                        obs_all_time_total = int(r_all["cnt"] or 0)
                        obs_all_time_companies = int(r_all["ents"] or 0)
                        latest_obs_iso = str(r_all["latest"]) if r_all["latest"] else None

                    r_win = oconn.execute(
                        "SELECT COUNT(*) AS cnt, COUNT(DISTINCT entity_id) AS ents FROM quick_scan_observation WHERE observed_at >= ?",
                        (window_start_iso,),
                    ).fetchone()
                    if r_win:
                        obs_window_written = int(r_win["cnt"] or 0)
                        obs_window_companies = int(r_win["ents"] or 0)

                    for r in oconn.execute(
                        """
                        SELECT SUBSTR(observed_at, 1, 10) AS day, COUNT(*) AS cnt
                        FROM quick_scan_observation
                        WHERE observed_at >= ?
                        GROUP BY day
                        """,
                        (window_start_iso,),
                    ).fetchall():
                        day = str(r["day"] or "")
                        if day in daily_map:
                            daily_map[day]["observations_written"] = int(r["cnt"] or 0)
                except sqlite3.Error:
                    pass

    # Extract universe progress from status_doc
    universe_total = int((status_doc or {}).get("universe_total") or 0)
    scanned_complete = int((status_doc or {}).get("scanned_complete") or 0)
    incomplete_count = int((status_doc or {}).get("incomplete_count") or 0)
    unscanned_count = int((status_doc or {}).get("unscanned_count") or 0)
    active_stage = str((status_doc or {}).get("active_stage") or "basic")

    configured_providers = _load_configured_providers(
        iqs_root, switches_path=switches_path, now_utc=observed
    )
    glm_disabled = is_provider_disabled("glm", worker="invest_quick_scan", switches_path=switches_path, now=observed)
    mm_disabled = is_provider_disabled("minimax", worker="invest_quick_scan", switches_path=switches_path, now=observed)
    all_llm_disabled = glm_disabled and mm_disabled

    # Compute stuck / health diagnostics
    daily_cap_micros = int(round(max(0.01, float(daily_usd_cap)) * 1_000_000))
    tick_is_running = bool(
        status_doc
        and str(status_doc.get("status") or "") == "running"
        and status_doc.get("finished_at") is None
    )
    oldest_in_flight_s = (
        max(0.0, observed_epoch - oldest_in_flight_epoch)
        if oldest_in_flight_epoch is not None
        else None
    )
    activity_dts: list[datetime] = []
    if last_db_activity_epoch is not None:
        activity_dts.append(datetime.fromtimestamp(last_db_activity_epoch, tz=timezone.utc))
    if status_mtime_dt is not None:
        activity_dts.append(status_mtime_dt)
    if latest_obs_iso:
        obs_dt = _parse_iso(latest_obs_iso)
        if obs_dt is not None:
            activity_dts.append(obs_dt)
    last_activity_dt = max(activity_dts) if activity_dts else None
    seconds_since_last = (
        max(0.0, (observed - last_activity_dt).total_seconds())
        if last_activity_dt is not None
        else None
    )

    reasons: list[str] = []
    reason_codes: list[str] = []
    stuck = False

    if oldest_in_flight_s is not None and oldest_in_flight_s >= _STALE_IN_FLIGHT_SECONDS:
        stuck = True
        reason_codes.append("in_flight_stale")
        reasons.append(
            f"存在进行中请求卡住超过 {int(oldest_in_flight_s // 60)} 分钟（阈值 10 分钟），可能发生挂起或异常退出。"
        )
    if tick_is_running and (seconds_since_last is None or seconds_since_last >= _STALE_TICK_HEARTBEAT_SECONDS):
        stuck = True
        reason_codes.append("tick_heartbeat_stale")
        age_hint = f"{int(seconds_since_last // 60)} 分钟" if seconds_since_last is not None else "未知时长"
        reasons.append(
            f"当前批次标记为 running，但状态文件与数据库均已 {age_hint} 无心跳更新，疑似卡死。"
        )

    if all_llm_disabled:
        reason_codes.append("all_models_disabled_by_user")
        reasons.append("IQS 主力模型（GLM 与 MiniMax）均已由用户开关临时关闭，后台快筛已暂停。")
    elif today_settled_micros + today_reserved_payg_micros >= daily_cap_micros:
        reason_codes.append("daily_budget_cap_reached")
        reasons.append(f"今日费用已触及 ${daily_usd_cap:.2f} 预算硬顶，等待 UTC 次日重置。")
    elif (incomplete_count + unscanned_count) > 0 and not tick_is_running:
        if seconds_since_last is None or seconds_since_last >= _STALE_IDLE_BACKLOG_SECONDS:
            reason_codes.append("heartbeat_stale")
            age_hint = f"{int(seconds_since_last // 60)} 分钟前" if seconds_since_last is not None else "尚无记录"
            reasons.append(
                f"尚有 {incomplete_count + unscanned_count} 家公司待补全，最近活动在 {age_hint}（超过 90 分钟）。"
            )

    if recent_1h_total >= 10 and (recent_1h_failed / recent_1h_total) > 0.5:
        reason_codes.append("high_error_rate")
        pct = int(round(100.0 * recent_1h_failed / recent_1h_total))
        reasons.append(f"近 1 小时非 200 响应率偏高（{recent_1h_failed}/{recent_1h_total}，{pct}%）。")

    if stuck:
        worker_state = "stuck"
        health_status = "stuck"
    elif all_llm_disabled:
        worker_state = "paused_by_user"
        health_status = "paused"
    elif today_settled_micros + today_reserved_payg_micros >= daily_cap_micros:
        worker_state = "budget_capped"
        health_status = "warning"
    elif tick_is_running or in_flight_count > 0:
        worker_state = "running"
        health_status = "warning" if reason_codes else "healthy"
    elif reason_codes:
        worker_state = "degraded"
        health_status = "warning"
    else:
        worker_state = "idle"
        health_status = "healthy"

    sanitized_active_tick: dict[str, Any] | None = None
    if status_doc is not None:
        sanitized_active_tick = {
            "tick_id": status_doc.get("tick_id"),
            "started_at": status_doc.get("started_at"),
            "finished_at": status_doc.get("finished_at"),
            "status": status_doc.get("status"),
            "stop_reason": status_doc.get("stop_reason"),
            "active_stage": active_stage,
            "fast_stats": status_doc.get("fast_stats") if isinstance(status_doc.get("fast_stats"), dict) else None,
            "companies_count": len(status_doc.get("companies") or []),
        }

    return {
        "schema_version": IQS_LLM_TELEMETRY_SCHEMA,
        "observed_at": _utc_iso(observed),
        "window": norm_window,
        "window_days": window_days,
        "window_start_utc": window_start_iso,
        "worker_state": worker_state,
        "health": {
            "status": health_status,
            "stuck": stuck,
            "reasons": reasons,
            "reason_codes": reason_codes,
            "in_flight_count": in_flight_count,
            "oldest_in_flight_seconds": round(oldest_in_flight_s, 1) if oldest_in_flight_s is not None else None,
            "last_activity_at": _utc_iso(last_activity_dt) if last_activity_dt is not None else None,
            "seconds_since_last_activity": round(seconds_since_last, 1) if seconds_since_last is not None else None,
            "tick_running": tick_is_running,
        },
        "budget": {
            "today_spent_usd": _micro_to_usd(today_settled_micros),
            "today_reserved_usd": _micro_to_usd(today_reserved_payg_micros),
            "daily_cap_usd": round(float(daily_usd_cap), 6),
            "window_spent_usd": _micro_to_usd(window_settled_micros),
            "window_reserved_usd": _micro_to_usd(window_reserved_micros),
        },
        "coverage": {
            "universe_id": str(config.get("universe_id") or ""),
            "active_stage": active_stage,
            "universe_total": universe_total,
            "scanned_complete": scanned_complete,
            "incomplete_count": incomplete_count,
            "unscanned_count": unscanned_count,
            "window_observations_written": obs_window_written,
            "window_companies_touched": obs_window_companies,
            "all_time_observations": obs_all_time_total,
            "all_time_companies": obs_all_time_companies,
            "window_ticks_count": ticks_in_window,
            "window_ticks_failed": ticks_failed_in_window,
            "latest_observed_at": latest_obs_iso,
        },
        "llm_summary": llm_summary,
        "models": models_out,
        "configured_providers": configured_providers,
        "daily_series": [daily_map[day] for day in date_keys],
        "error_breakdown": error_breakdown,
        "active_tick": sanitized_active_tick,
        "recent_ticks": recent_ticks,
    }
