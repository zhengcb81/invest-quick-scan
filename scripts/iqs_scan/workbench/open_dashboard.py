"""Start the IQS-owned local workbench with the existing UI as static files."""
from __future__ import annotations

import json
import mimetypes
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path, PurePosixPath
from urllib.parse import unquote, urlsplit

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
from .workbench_snapshot import (
    build_workbench_snapshot,
    load_workbench_snapshot,
    write_workbench_snapshot,
)

ROOT = REPO_ROOT
GENERATED = {"bank", "versions", "roster", "answers", "manifest"}
STATIC_SUFFIXES = {".html", ".js", ".mjs", ".css", ".json", ".svg", ".png", ".ico",
                   ".woff2", ".txt", ".map"}
WINDOWS_DEVICE_NAMES = {"CON", "NUL", "AUX", "PRN", *(f"COM{i}" for i in range(1, 10)),
                        *(f"LPT{i}" for i in range(1, 10))}


def _handler(static_root: Path | None, snapshot_path: Path, load_snapshot):
    root = static_root.resolve() if static_root is not None else None
    index = (root / "index.html") if root is not None else None
    diagnostic_root = snapshot_path.parent.parent

    class StaticUIHandler(BaseHTTPRequestHandler):
        server_version = "IQSLocal/1.0"

        def handle_one_request(self):
            with operation_scope():
                super().handle_one_request()

        def log_request(self, code="-", size="-"):
            status = str(code)
            if status.isascii() and status.isdecimal():
                state = "completed" if int(status) < 400 else "refused"
                record_operation_checkpoint("dashboard.http.access", state, directory=diagnostic_root,
                                            evidence_ref="iqs:http-status/" + status)

        def log_message(self, _format, *_args):
            return

        def _send_static(self, status: int, raw: bytes, content_type: str, *, no_store=False, head=False):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(raw)))
            self.send_header("Cache-Control", "no-store" if no_store else "no-cache")
            self.send_header("X-Content-Type-Options", "nosniff")
            self.end_headers()
            if not head:
                self.wfile.write(raw)

        def _reply_json(self, payload, *, head=False):
            raw = (json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":")) + "\n").encode("utf-8")
            self._send_static(200, raw, "application/json; charset=utf-8", no_store=True, head=head)

        def _generated(self, url_path: str, *, head=False):
            if url_path == "/generated/snapshot.json":
                self._reply_json(load_snapshot(snapshot_path), head=head)
                return True
            prefix = "/generated/"
            name = url_path[len(prefix):-5] if url_path.startswith(prefix) and url_path.endswith(".json") else ""
            if name in GENERATED:
                snapshot = load_snapshot(snapshot_path)
                payload = snapshot.get(name)
                if payload is None:
                    payload = {"section": name, "availability": snapshot["availability"].get(name, "unavailable"),
                               "data": None, "warnings": [warning for warning in snapshot["warnings"]
                                                            if warning.get("section") in {name, "snapshot"}]}
                self._reply_json(payload, head=head)
                return True
            if url_path.startswith(prefix):
                self._send_static(404, b"Not found\n", "text/plain; charset=utf-8", no_store=True, head=head)
                return True
            return False

        def _static_file(self, url_path: str, *, head=False):
            if root is None or index is None:
                self._send_static(404, b"Not found\n", "text/plain; charset=utf-8", no_store=True, head=head)
                return
            if url_path == "/":
                candidate = index
            else:
                if "\\" in url_path or ":" in url_path or "\0" in url_path:
                    self._send_static(404, b"Not found\n", "text/plain; charset=utf-8", head=head)
                    return
                decoded = url_path
                parts = PurePosixPath(decoded.lstrip("/")).parts
                if (not parts or any(part in {"", ".", ".."} or part.startswith(".") for part in parts)
                        or any(part.split(".", 1)[0].upper() in WINDOWS_DEVICE_NAMES for part in parts)):
                    self._send_static(404, b"Not found\n", "text/plain; charset=utf-8", head=head)
                    return
                candidate = root.joinpath(*parts)
            try:
                resolved = candidate.resolve(strict=True)
                if (not resolved.is_relative_to(root) or not resolved.is_file()
                        or resolved.suffix.lower() not in STATIC_SUFFIXES
                        or candidate.is_symlink()
                        or bool(getattr(candidate.stat(), "st_file_attributes", 0) & 0x400)):
                    raise OSError("outside static root or not a file")
                raw = resolved.read_bytes()
            except (OSError, RuntimeError, ValueError, UnicodeError):
                self._send_static(404, b"Not found\n", "text/plain; charset=utf-8", head=head)
                return
            content_type = mimetypes.guess_type(resolved.name)[0] or "application/octet-stream"
            if content_type.startswith("text/") or content_type in {"application/javascript", "application/json", "image/svg+xml"}:
                content_type += "; charset=utf-8"
            self._send_static(200, raw, content_type, head=head)

        def _serve(self, *, head=False):
            try:
                url_path = unquote(urlsplit(self.path).path, errors="strict")
                if self._generated(url_path, head=head):
                    return
                self._static_file(url_path, head=head)
            except (ValueError, UnicodeError):
                self._send_static(400, b"Invalid path\n", "text/plain; charset=utf-8", no_store=True, head=head)

        def do_GET(self):
            self._serve()

        def do_HEAD(self):
            self._serve(head=True)

    return StaticUIHandler


def _main(argv=None, *, default_data_root=ROOT, default_ui_root=None):
    parser = RuntimeArgumentParser(description="本机公司快扫工作台；浏览不调用模型，启动不运行测试。")
    parser.add_argument("--ui-root", type=Path, default=None,
                        help="UI源码仓，只读取 src/app 静态文件；也可通过 IQS_UI_ROOT 指定")
    parser.add_argument("--data-root", type=Path, default=default_data_root,
                        required=default_data_root is None, help="IQS配置、题库与运行数据根目录")
    parser.add_argument(
        "--port", type=int, default=None,
        help=f"本机端口；0 表示由系统分配（默认 {DEFAULT_SETTINGS.workbench_port}，可通过 IQS_WORKBENCH_PORT 覆盖）",
    )
    parser.add_argument("--no-refresh", action="store_true", help="仅读取已有展示快照，不重新读取owner或写快照")
    parser.add_argument("--api-only", action="store_true", help="仅启动 /api/product/* 本机接口，不需要静态UI目录")
    parser.add_argument("--dashboard-config", type=Path, help="本机owner与执行配置；默认config/dashboard.local.json")
    parser.add_argument("--plan", action="store_true", help="显示启动范围，不读取owner、不写快照、不启动服务")
    args = parser.parse_args(argv)
    if args.port is None:
        try:
            args.port = IQSSettings.read_env_int(
                "IQS_WORKBENCH_PORT", DEFAULT_SETTINGS.workbench_port, min_value=0, max_value=65535,
            )
        except ValueError as error:
            parser.error(str(error))
    if not 0 <= args.port <= 65535:
        parser.error("--port must be between 0 and 65535")
    if args.ui_root is None:
        if default_ui_root is not None:
            args.ui_root = Path(default_ui_root)
        else:
            try:
                env_ui_root = IQSSettings.read_env_str("IQS_UI_ROOT")
            except ValueError as error:
                parser.error(str(error))
            if env_ui_root:
                args.ui_root = Path(env_ui_root)

    static_root: Path | None = None
    ui_root: Path | None = None
    if not args.api_only:
        if args.ui_root is None:
            record_operation_failure(None, "dashboard.startup", code="ui_static_app_missing", refusal=True)
            parser.exit(2, "UI static app is missing; provide --ui-root or set IQS_UI_ROOT with src/app/index.html.\n")
        ui_root = args.ui_root.resolve()
        static_root = ui_root / "src" / "app"
        if not (static_root / "index.html").is_file():
            record_operation_failure(None, "dashboard.startup", code="ui_static_app_missing", refusal=True)
            parser.exit(2, "UI static app is missing; provide --ui-root or set IQS_UI_ROOT with src/app/index.html.\n")
    data_root = args.data_root.resolve()
    if not data_root.is_dir():
        record_operation_failure(None, "dashboard.startup", code="dashboard_data_root_missing", refusal=True)
        parser.exit(2, "Data root is missing; provide --data-root.\n")
    scripts = data_root / "scripts"
    entry = scripts / "open_dashboard.py"
    if (default_data_root is not None and data_root != ROOT and entry.is_file()
            and (scripts / "dashboard_service.py").is_file()
            and entry.resolve() != Path(sys.argv[0]).resolve()):
        # Start the selected checkout through its CLI in its own interpreter.
        command = [sys.executable, "-B", "-X", "utf8", str(entry), "--data-root", str(data_root),
                   "--port", str(args.port)]
        if args.api_only:
            command.append("--api-only")
        elif ui_root is not None:
            command.extend(["--ui-root", str(ui_root)])
        if args.dashboard_config is not None:
            command.extend(["--dashboard-config", str(args.dashboard_config.resolve())])
        if args.no_refresh:
            command.append("--no-refresh")
        if args.plan:
            command.append("--plan")
        return run_background(command, check=False).returncode

    config_path = args.dashboard_config.resolve() if args.dashboard_config else data_root / "config" / "dashboard.local.json"
    try:
        config = DashboardConfigurationFile(config_path).load(data_root)
    except (OSError, UnicodeError, ValueError, ProductError, RecursionError) as error:
        record_operation_failure(error, "dashboard.config", code="dashboard_config_invalid", refusal=True)
        parser.exit(2, f"Dashboard configuration is invalid: {redact_diagnostic_text(str(error))}\n")
    state_root = Path(config["state_root"]).resolve()
    snapshot_path = state_root / "workbench" / "snapshot.json"
    if args.plan:
        sys.stdout.write(json.dumps({"ui_static_root": str(static_root) if static_root is not None else None,
                          "api_only": bool(args.api_only), "data_root": str(data_root),
                          "snapshot_path": str(snapshot_path), "refresh": False,
                          "no_refresh_requested": args.no_refresh, "tests": False,
                          "model_calls": False, "owner_reads": False, "writes": False,
                          "listener": False}, ensure_ascii=False) + "\n")
        sys.stdout.flush()
        return 0

    ui_served = static_root is not None
    try:
        service = DashboardService(root=data_root, config_path=config_path, ui_served=ui_served)
        if not args.no_refresh:
            snapshot = build_workbench_snapshot(data_root, service.config)
            write_workbench_snapshot(snapshot_path, snapshot)
    except Exception as error:
        code = getattr(error, "code", "snapshot_export_failed")
        record_operation_failure(error, "dashboard.snapshot", directory=state_root, code=code)
        sys.stderr.write(f"Cannot build the read-only dashboard snapshot: {redact_diagnostic_text(str(code))}\n")
        return 2
    try:
        handler = product_handler(_handler(static_root, snapshot_path, load_workbench_snapshot), service)
    except ValueError as error:
        record_operation_failure(error, "dashboard.config", code="invalid_setup_upload_timeout",
                                 directory=state_root, refusal=True)
        parser.exit(2, redact_diagnostic_text(str(error)) + "\n")
    try:
        server = ThreadingHTTPServer(("127.0.0.1", args.port), handler)
    except OSError as error:
        record_operation_failure(error, "dashboard.bind", directory=state_root, code="dashboard_bind_failed")
        sys.stderr.write(f"Cannot bind local dashboard: {redact_diagnostic_text(str(error))}\n")
        return 2
    server.daemon_threads = True
    url = f"http://127.0.0.1:{server.server_address[1]}/"
    if ui_served:
        service.bind_runtime_origin(url)
    threading.Thread(
        target=warm_insights_caches,
        args=(data_root, service.config),
        daemon=True,
        name="iqs-insights-prewarm",
    ).start()
    record_operation_checkpoint("dashboard.startup", "completed", directory=state_root)
    sys.stdout.write(json.dumps({"status": "ready", "url": url, "port": server.server_address[1],
                      "snapshot": str(snapshot_path), "model_calls": 0, "network_calls": 0,
                      "refreshed": not args.no_refresh, "api_only": bool(args.api_only)}, ensure_ascii=False) + "\n")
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
    """Use the installed service, with explicit UI and business data roots."""
    return run_cli_entrypoint(
        lambda: _main(argv, default_data_root=None, default_ui_root=None),
        stage="iqs.workbench",
    )
