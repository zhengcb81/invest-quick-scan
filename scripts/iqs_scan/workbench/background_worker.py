"""Headless InvestQuickScan background worker (direct ``fast-tick`` engine).

Manages the Windows Scheduled Task and finite direct high-concurrency scanning
ticks backed by :mod:`iqs_scan.workbench.fast_runner`. All legacy 15-step
prepare -> admission -> StockQAbyLLM -> deliver orchestration has been retired.
"""
from __future__ import annotations

import argparse
import json
import os
import subprocess
import sys
import tempfile
from collections.abc import Sequence
from datetime import datetime
from pathlib import Path
from typing import Any
from xml.sax.saxutils import escape as xml_escape

from iqs_scan import REPO_ROOT

from .dashboard_configuration_file import DashboardConfigurationFile
from .dashboard_iqs_insights import read_background_monitor
from .fast_runner import (
    DEFAULT_GLM_CONCURRENCY,
    DEFAULT_SEARCH_CONCURRENCY,
    FastBudgetLedger,
    run_iqs_fast_tick,
)
from .worker_catalog import (
    DEFAULT_TTL_HOURS,
    STAGE_ORDER,
    _utc_now,
    resolve_work_db_path,
)

__all__ = [
    "DEFAULT_DAILY_USD_CAP",
    "DEFAULT_INTERVAL_MINUTES",
    "DEFAULT_MAX_COMPANIES",
    "DEFAULT_STAGE",
    "DEFAULT_TASK_NAME",
    "DEFAULT_TICK_SECONDS",
    "DEFAULT_TTL_HOURS",
    "STAGE_ORDER",
    "install_windows_task",
    "main",
    "render_windows_task_xml",
    "run_iqs_background_tick",
    "run_iqs_fast_tick",
    "uninstall_windows_task",
]

DEFAULT_TASK_NAME = r"\InvestQuickScan-Background-Worker"
DEFAULT_DAILY_USD_CAP = 2.00
DEFAULT_MAX_COMPANIES = 30
DEFAULT_INTERVAL_MINUTES = 1
DEFAULT_TICK_SECONDS = 2400
DEFAULT_STAGE = "auto"


def _iso_utc(dt: datetime | None = None) -> str:
    return (dt if dt is not None else _utc_now()).strftime("%Y-%m-%dT%H:%M:%SZ")


def run_iqs_background_tick(
    dashboard_config_path: Path | str,
    *,
    daily_usd_cap: float = DEFAULT_DAILY_USD_CAP,
    max_companies: int = DEFAULT_MAX_COMPANIES,
    tick_seconds: float = DEFAULT_TICK_SECONDS,
    stage: str = DEFAULT_STAGE,
    ttl_hours: int | None = None,
    as_of: str | None = None,
    glm_concurrency: int = DEFAULT_GLM_CONCURRENCY,
    search_concurrency: int = DEFAULT_SEARCH_CONCURRENCY,
    overflow_minimax: bool = False,
    dry_run: bool = False,
    iqs_root: Path | str | None = None,
) -> dict[str, Any]:
    """Alias that always executes the direct concurrent ``fast-tick`` engine."""
    return run_iqs_fast_tick(
        dashboard_config_path,
        daily_usd_cap=daily_usd_cap,
        max_companies=max_companies,
        glm_concurrency=glm_concurrency,
        search_concurrency=search_concurrency,
        tick_seconds=tick_seconds,
        stage=stage,
        ttl_hours=ttl_hours,
        as_of=as_of,
        overflow_minimax=overflow_minimax,
        dry_run=dry_run,
        iqs_root=iqs_root,
    )


def _pythonw_for_windows_task(python_executable: str) -> str:
    exe = Path(python_executable)
    if exe.name.lower() == "python.exe":
        candidate = exe.with_name("pythonw.exe")
        if candidate.is_file():
            return str(candidate)
    return str(exe)


def render_windows_task_xml(
    *,
    script_path: Path,
    dashboard_config_path: Path,
    python_executable: str | None = None,
    interval_minutes: int = DEFAULT_INTERVAL_MINUTES,
    daily_usd_cap: float = DEFAULT_DAILY_USD_CAP,
    max_companies: int = DEFAULT_MAX_COMPANIES,
    tick_seconds: int = DEFAULT_TICK_SECONDS,
    stage: str = DEFAULT_STAGE,
    ttl_hours: int | None = None,
    engine: str = "fast",
    glm_concurrency: int = DEFAULT_GLM_CONCURRENCY,
    search_concurrency: int = DEFAULT_SEARCH_CONCURRENCY,
    overflow_minimax: bool = False,
) -> str:
    del engine  # Fast direct engine is now the sole engine.
    if interval_minutes < 1 or interval_minutes > 1440:
        raise ValueError("interval_minutes must be in [1, 1440]")
    py = _pythonw_for_windows_task(python_executable or sys.executable)
    args = [
        "-B",
        "-X",
        "utf8",
        str(script_path.resolve()),
        "fast-tick",
        "--config",
        str(dashboard_config_path.resolve()),
        "--daily-usd-cap",
        f"{float(daily_usd_cap):g}",
        "--max-companies",
        str(int(max_companies)),
        "--tick-seconds",
        str(int(tick_seconds)),
        "--glm-concurrency",
        str(max(1, min(4, int(glm_concurrency)))),
        "--search-concurrency",
        str(max(1, min(8, int(search_concurrency)))),
    ]
    if stage != DEFAULT_STAGE:
        args.extend(["--stage", stage])
    if ttl_hours is not None:
        args.extend(["--ttl-hours", str(int(ttl_hours))])
    if overflow_minimax:
        args.append("--overflow-minimax")
    arg_str = " ".join(f'"{a}"' if " " in a else a for a in args)
    start_boundary = _iso_utc()
    return f"""<?xml version="1.0" encoding="UTF-16"?>
<Task version="1.2" xmlns="http://schemas.microsoft.com/windows/2004/02/mit/task">
  <RegistrationInfo>
    <Description>InvestQuickScan Direct Concurrent Background Worker (fast-tick)</Description>
  </RegistrationInfo>
  <Triggers>
    <TimeTrigger>
      <Repetition>
        <Interval>PT{int(interval_minutes)}M</Interval>
        <StopAtDurationEnd>false</StopAtDurationEnd>
      </Repetition>
      <StartBoundary>{xml_escape(start_boundary)}</StartBoundary>
      <Enabled>true</Enabled>
    </TimeTrigger>
  </Triggers>
  <Principals>
    <Principal id="Author">
      <LogonType>InteractiveToken</LogonType>
      <RunLevel>LeastPrivilege</RunLevel>
    </Principal>
  </Principals>
  <Settings>
    <MultipleInstancesPolicy>IgnoreNew</MultipleInstancesPolicy>
    <DisallowStartIfOnBatteries>false</DisallowStartIfOnBatteries>
    <StopIfGoingOnBatteries>false</StopIfGoingOnBatteries>
    <AllowHardTerminate>true</AllowHardTerminate>
    <StartWhenAvailable>true</StartWhenAvailable>
    <RunOnlyIfNetworkAvailable>true</RunOnlyIfNetworkAvailable>
    <AllowStartOnDemand>true</AllowStartOnDemand>
    <Enabled>true</Enabled>
    <Hidden>true</Hidden>
    <ExecutionTimeLimit>PT1H</ExecutionTimeLimit>
    <Priority>7</Priority>
  </Settings>
  <Actions Context="Author">
    <Exec>
      <Command>{xml_escape(py)}</Command>
      <Arguments>{xml_escape(arg_str)}</Arguments>
      <WorkingDirectory>{xml_escape(str(script_path.resolve().parents[1]))}</WorkingDirectory>
    </Exec>
  </Actions>
</Task>
"""


def install_windows_task(
    *,
    task_name: str = DEFAULT_TASK_NAME,
    script_path: Path,
    dashboard_config_path: Path,
    python_executable: str | None = None,
    interval_minutes: int = DEFAULT_INTERVAL_MINUTES,
    daily_usd_cap: float = DEFAULT_DAILY_USD_CAP,
    max_companies: int = DEFAULT_MAX_COMPANIES,
    tick_seconds: int = DEFAULT_TICK_SECONDS,
    stage: str = DEFAULT_STAGE,
    ttl_hours: int | None = None,
    engine: str = "fast",
    glm_concurrency: int = DEFAULT_GLM_CONCURRENCY,
    search_concurrency: int = DEFAULT_SEARCH_CONCURRENCY,
    overflow_minimax: bool = False,
) -> dict[str, Any]:
    xml_text = render_windows_task_xml(
        script_path=script_path,
        dashboard_config_path=dashboard_config_path,
        python_executable=python_executable,
        interval_minutes=interval_minutes,
        daily_usd_cap=daily_usd_cap,
        max_companies=max_companies,
        tick_seconds=tick_seconds,
        stage=stage,
        ttl_hours=ttl_hours,
        engine=engine,
        glm_concurrency=glm_concurrency,
        search_concurrency=search_concurrency,
        overflow_minimax=overflow_minimax,
    )
    if os.name != "nt":
        return {"installed": False, "reason": "windows_only", "task_name": task_name}
    with tempfile.NamedTemporaryFile("wb", suffix=".xml", delete=False) as tmp:
        tmp.write(xml_text.encode("utf-16"))
        xml_path = Path(tmp.name)
    try:
        proc = subprocess.run(
            ["schtasks", "/Create", "/TN", task_name, "/XML", str(xml_path), "/F"],
            capture_output=True,
            text=True,
            check=False,
        )
        return {
            "installed": proc.returncode == 0,
            "returncode": proc.returncode,
            "task_name": task_name,
            "engine": "fast",
            "stdout": proc.stdout.strip(),
            "stderr": proc.stderr.strip(),
        }
    finally:
        xml_path.unlink(missing_ok=True)


def uninstall_windows_task(*, task_name: str = DEFAULT_TASK_NAME) -> dict[str, Any]:
    if os.name != "nt":
        return {"uninstalled": False, "reason": "windows_only", "task_name": task_name}
    proc = subprocess.run(
        ["schtasks", "/Delete", "/TN", task_name, "/F"],
        capture_output=True,
        text=True,
        check=False,
    )
    return {
        "uninstalled": proc.returncode == 0,
        "returncode": proc.returncode,
        "task_name": task_name,
    }


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(description="InvestQuickScan direct concurrent background worker")
    sub = parser.add_subparsers(dest="command", required=True)

    for cmd_name in ("fast-tick", "tick"):
        p = sub.add_parser(cmd_name, help="Run one direct concurrent scan tick")
        p.add_argument("--config", type=Path, default=REPO_ROOT / "config" / "dashboard.local.json")
        p.add_argument("--daily-usd-cap", type=float, default=DEFAULT_DAILY_USD_CAP)
        p.add_argument("--max-companies", type=int, default=DEFAULT_MAX_COMPANIES)
        p.add_argument("--tick-seconds", type=float, default=DEFAULT_TICK_SECONDS)
        p.add_argument("--stage", choices=("auto", *STAGE_ORDER), default=DEFAULT_STAGE)
        p.add_argument("--ttl-hours", type=int, default=None)
        p.add_argument("--as-of", type=str, default=None)
        p.add_argument("--glm-concurrency", type=int, default=DEFAULT_GLM_CONCURRENCY)
        p.add_argument("--search-concurrency", type=int, default=DEFAULT_SEARCH_CONCURRENCY)
        p.add_argument("--overflow-minimax", action="store_true")
        p.add_argument("--dry-run", action="store_true")

    p_st = sub.add_parser("status", help="Read current background progress and spend")
    p_st.add_argument("--config", type=Path, default=REPO_ROOT / "config" / "dashboard.local.json")
    p_st.add_argument("--daily-usd-cap", type=float, default=DEFAULT_DAILY_USD_CAP)

    p_rec = sub.add_parser("reconcile", help="Reconcile stale FAST_* in_flight budget attempts")
    p_rec.add_argument("--config", type=Path, default=REPO_ROOT / "config" / "dashboard.local.json")
    p_rec.add_argument("--max-age-seconds", type=float, default=360.0)

    p_ins = sub.add_parser("install-task", help="Install Windows Scheduled Task for fast-tick")
    p_ins.add_argument("--task-name", default=DEFAULT_TASK_NAME)
    p_ins.add_argument("--config", type=Path, default=REPO_ROOT / "config" / "dashboard.local.json")
    p_ins.add_argument("--python", default=None)
    p_ins.add_argument("--interval-minutes", type=int, default=DEFAULT_INTERVAL_MINUTES)
    p_ins.add_argument("--daily-usd-cap", type=float, default=DEFAULT_DAILY_USD_CAP)
    p_ins.add_argument("--max-companies", type=int, default=DEFAULT_MAX_COMPANIES)
    p_ins.add_argument("--tick-seconds", type=int, default=DEFAULT_TICK_SECONDS)
    p_ins.add_argument("--stage", choices=("auto", *STAGE_ORDER), default=DEFAULT_STAGE)
    p_ins.add_argument("--ttl-hours", type=int, default=None)
    p_ins.add_argument("--engine", choices=("fast",), default="fast")
    p_ins.add_argument("--glm-concurrency", type=int, default=DEFAULT_GLM_CONCURRENCY)
    p_ins.add_argument("--search-concurrency", type=int, default=DEFAULT_SEARCH_CONCURRENCY)
    p_ins.add_argument("--overflow-minimax", action="store_true")

    p_un = sub.add_parser("uninstall-task", help="Remove Windows Scheduled Task")
    p_un.add_argument("--task-name", default=DEFAULT_TASK_NAME)
    return parser


def main(argv: Sequence[str] | None = None, *, script_path: Path | None = None) -> int:
    args = _build_parser().parse_args(list(argv) if argv is not None else None)
    eff_script = script_path or (REPO_ROOT / "scripts" / "iqs_background_worker.py")

    if args.command in {"fast-tick", "tick"}:
        report = run_iqs_fast_tick(
            args.config,
            daily_usd_cap=args.daily_usd_cap,
            max_companies=args.max_companies,
            glm_concurrency=args.glm_concurrency,
            search_concurrency=args.search_concurrency,
            tick_seconds=args.tick_seconds,
            stage=args.stage,
            ttl_hours=args.ttl_hours,
            as_of=args.as_of,
            overflow_minimax=args.overflow_minimax,
            dry_run=args.dry_run,
        )
        print(json.dumps(report, ensure_ascii=False))
        return 0

    if args.command == "status":
        cfg_path = args.config.resolve()
        cfg = DashboardConfigurationFile(cfg_path).load(REPO_ROOT)
        mon = read_background_monitor(cfg_path, cfg, iqs_root=REPO_ROOT, daily_usd_cap=args.daily_usd_cap)
        print(json.dumps(mon, ensure_ascii=False))
        return 0

    if args.command == "reconcile":
        cfg = DashboardConfigurationFile(args.config.resolve()).load(REPO_ROOT)
        work_db = resolve_work_db_path(cfg) or (Path(str(cfg["state_root"])) / "work.sqlite")
        ledger = FastBudgetLedger(
            work_db,
            daily_cap_micros=2_000_000,
            policy_id="u25-flagship-4tier-v1",
            policy_version="fast-direct/1.0.0",
        )
        healed = ledger.reconcile_stale_fast_attempts(max_age_seconds=args.max_age_seconds)
        print(json.dumps({"reconciled": healed}, ensure_ascii=False))
        return 0

    if args.command == "install-task":
        res = install_windows_task(
            task_name=args.task_name,
            script_path=eff_script,
            dashboard_config_path=args.config,
            python_executable=args.python,
            interval_minutes=args.interval_minutes,
            daily_usd_cap=args.daily_usd_cap,
            max_companies=args.max_companies,
            tick_seconds=args.tick_seconds,
            stage=args.stage,
            ttl_hours=args.ttl_hours,
            engine=args.engine,
            glm_concurrency=args.glm_concurrency,
            search_concurrency=args.search_concurrency,
            overflow_minimax=args.overflow_minimax,
        )
        print(json.dumps(res, ensure_ascii=False))
        return 0 if res.get("installed") else 1

    if args.command == "uninstall-task":
        res = uninstall_windows_task(task_name=args.task_name)
        print(json.dumps(res, ensure_ascii=False))
        return 0 if res.get("uninstalled") else 1

    return 2
