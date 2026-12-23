"""Start the IQS local product HTTP API service for investment-dashboard."""
from __future__ import annotations

import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from iqs_scan import REPO_ROOT

from ..foundation.api import (
    DEFAULT_SETTINGS,
    IQSSettings,
    RuntimeArgumentParser,
    operation_scope,
    record_operation_checkpoint,
    record_operation_failure,
    redact_diagnostic_text,
    run_cli_entrypoint,
)
from ._background_process import run_background
from .dashboard_configuration import ProductError
from .dashboard_configuration_file import DashboardConfigurationFile
from .dashboard_http import product_handler
from .dashboard_iqs_insights import warm_insights_caches
from .dashboard_service import DashboardService

ROOT = REPO_ROOT


def _api_only_base_handler(diagnostic_root: Path):
    class ApiOnlyHandler(BaseHTTPRequestHandler):
        server_version = "IQSLocal/1.0"

        def handle_one_request(self):
            with operation_scope():
                super().handle_one_request()

        def log_request(self, code="-", size="-"):
            status = str(code)
            if status.isascii() and status.isdecimal():
                state = "completed" if int(status) < 400 else "refused"
                record_operation_checkpoint(
                    "dashboard.http.access",
                    state,
                    directory=diagnostic_root,
                    evidence_ref="iqs:http-status/" + status,
                )

        def log_message(self, _format, *_args):
            return

        def _not_found(self, *, head=False):
            raw = b"Not found\n"
            self.send_response(404)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            if not head:
                self.wfile.write(raw)

        def do_GET(self):
            self._not_found()

        def do_HEAD(self):
            self._not_found(head=True)

    return ApiOnlyHandler


def _main(argv=None, *, default_data_root=ROOT, default_ui_root=None):
    del default_ui_root
    parser = RuntimeArgumentParser(description="IQS 本机产品 HTTP API 服务（供 investment-dashboard 调用）。")
    parser.add_argument("--ui-root", type=Path, default=None, help="已退役兼容参数（忽略）")
    parser.add_argument(
        "--data-root",
        type=Path,
        default=default_data_root,
        required=default_data_root is None,
        help="IQS配置、题库与运行数据根目录",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=None,
        help=f"本机端口；0 表示由系统分配（默认 {DEFAULT_SETTINGS.workbench_port}，可通过 IQS_WORKBENCH_PORT 覆盖）",
    )
    parser.add_argument("--no-refresh", action="store_true", help="兼容参数（API 模式不写静态快照）")
    parser.add_argument("--api-only", action="store_true", help="仅启动 /api/product/* 本机接口（现为默认模式）")
    parser.add_argument("--dashboard-config", type=Path, help="本机owner与执行配置；默认config/dashboard.local.json")
    parser.add_argument("--plan", action="store_true", help="显示启动范围，不读取owner、不启动服务")
    args = parser.parse_args(argv)
    if args.port is None:
        try:
            args.port = IQSSettings.read_env_int(
                "IQS_WORKBENCH_PORT",
                DEFAULT_SETTINGS.workbench_port,
                min_value=0,
                max_value=65535,
            )
        except ValueError as error:
            parser.error(str(error))
    if not 0 <= args.port <= 65535:
        parser.error("--port must be between 0 and 65535")

    data_root = args.data_root.resolve()
    if not data_root.is_dir():
        record_operation_failure(None, "dashboard.startup", code="dashboard_data_root_missing", refusal=True)
        parser.exit(2, "Data root is missing; provide --data-root.\n")
    scripts = data_root / "scripts"
    entry = scripts / "open_dashboard.py"
    if (
        default_data_root is not None
        and data_root != ROOT
        and entry.is_file()
        and (scripts / "dashboard_service.py").is_file()
        and entry.resolve() != Path(sys.argv[0]).resolve()
    ):
        command = [
            sys.executable, "-B", "-X", "utf8", str(entry),
            "--data-root", str(data_root), "--port", str(args.port), "--api-only",
        ]
        if args.dashboard_config is not None:
            command.extend(["--dashboard-config", str(args.dashboard_config.resolve())])
        if args.no_refresh:
            command.append("--no-refresh")
        if args.plan:
            command.append("--plan")
        return run_background(command, check=False).returncode

    config_path = (
        args.dashboard_config.resolve()
        if args.dashboard_config
        else data_root / "config" / "dashboard.local.json"
    )
    try:
        config = DashboardConfigurationFile(config_path).load(data_root)
    except (OSError, UnicodeError, ValueError, ProductError, RecursionError) as error:
        record_operation_failure(error, "dashboard.config", code="dashboard_config_invalid", refusal=True)
        parser.exit(2, f"Dashboard configuration is invalid: {redact_diagnostic_text(str(error))}\n")
    state_root = Path(config["state_root"]).resolve()
    if args.plan:
        sys.stdout.write(
            json.dumps(
                {
                    "ui_static_root": None,
                    "api_only": True,
                    "data_root": str(data_root),
                    "refresh": False,
                    "no_refresh_requested": args.no_refresh,
                    "tests": False,
                    "model_calls": False,
                    "owner_reads": False,
                    "writes": False,
                    "listener": False,
                },
                ensure_ascii=False,
            )
            + "\n"
        )
        sys.stdout.flush()
        return 0

    try:
        service = DashboardService(root=data_root, config_path=config_path, ui_served=False)
    except Exception as error:
        code = getattr(error, "code", "dashboard_service_init_failed")
        record_operation_failure(error, "dashboard.startup", directory=state_root, code=code)
        sys.stderr.write(f"Cannot initialize dashboard service: {redact_diagnostic_text(str(code))}\n")
        return 2
    try:
        handler = product_handler(_api_only_base_handler(state_root), service)
    except ValueError as error:
        record_operation_failure(
            error, "dashboard.config", code="invalid_setup_upload_timeout",
            directory=state_root, refusal=True,
        )
        parser.exit(2, redact_diagnostic_text(str(error)) + "\n")
    try:
        server = ThreadingHTTPServer(("127.0.0.1", args.port), handler)
    except OSError as error:
        record_operation_failure(error, "dashboard.bind", directory=state_root, code="dashboard_bind_failed")
        sys.stderr.write(f"Cannot bind local dashboard: {redact_diagnostic_text(str(error))}\n")
        return 2
    server.daemon_threads = True
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    threading.Thread(
        target=warm_insights_caches,
        args=(data_root, service.config),
        daemon=True,
        name="iqs-insights-prewarm",
    ).start()
    record_operation_checkpoint("dashboard.startup", "completed", directory=state_root)
    sys.stdout.write(
        json.dumps(
            {
                "status": "ready",
                "url": url,
                "port": server.server_address[1],
                "model_calls": 0,
                "network_calls": 0,
                "refreshed": False,
                "api_only": True,
            },
            ensure_ascii=False,
        )
        + "\n"
    )
    sys.stdout.flush()
    try:
        server.serve_forever(poll_interval=0.2)
    except KeyboardInterrupt:
        return 130
    finally:
        server.server_close()
    return 0


def main(argv=None, *, default_data_root=ROOT, default_ui_root=None) -> int:
    return run_cli_entrypoint(
        lambda: _main(argv, default_data_root=default_data_root, default_ui_root=default_ui_root),
        stage="iqs.workbench",
    )


def installed_main(argv=None) -> int:
    """Use the installed service with explicit business data root."""
    return run_cli_entrypoint(
        lambda: _main(argv, default_data_root=None, default_ui_root=None),
        stage="iqs.workbench",
    )
