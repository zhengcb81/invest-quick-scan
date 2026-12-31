"""IQS client for StockWiki's public dashboard owner commands."""
from __future__ import annotations

import contextlib
import copy
import json
import os
import queue
import re
import subprocess
import sys
import tempfile
import threading
from collections.abc import Mapping
from datetime import datetime, timezone
from pathlib import Path

from ..foundation.api import DEFAULT_SETTINGS, record_operation_failure
from ._background_process import run_background
from .dashboard_company_projection import ProjectionError, read_company_assessment
from .dashboard_json import decode_owner_json

_ORIG_RUN_BACKGROUND = run_background
_REAL_SUBPROCESS_POPEN = subprocess.Popen

PROTOCOL = "iqs.dashboard.owner/1.0.0"
REQUEST_PROTOCOL = "stockwiki.quick_scan_dashboard_request/1.0.0"
REPLY_PROTOCOL = "stockwiki.quick_scan_dashboard_reply/1.0.0"
MEMBERSHIP_REQUEST_PROTOCOL = "stockwiki.membership_request/1.0.0"
OWNER_COMMAND = "stockwiki.quick_scan_dashboard_cli"
_ID = re.compile(r"^[A-Za-z0-9_.:-]{1,200}$")
_ROOTS = ("stockwiki_root", "workspace_root")
# Public surface for sibling dashboard modules (the module-boundary gate
# enforces cross-module use of public names only): the same response size
# limit and the same sanitized child-process environment.
OWNER_RESPONSE_LIMIT = DEFAULT_SETTINGS.max_record_bytes
TIMEOUT_SECONDS_MAX = DEFAULT_SETTINGS.dashboard_timeout_seconds_max


def valid_timeout_seconds(value):
    """One deployment timeout rule shared with the settings validator."""
    return type(value) in (int, float) and 1 <= value <= TIMEOUT_SECONDS_MAX


class DashboardOwnerError(ValueError):
    def __init__(self, code: str, message: str, status: int = 400, details=None):
        self.code, self.message, self.status = code, message, status
        self.details = dict(details or {})
        super().__init__(message)

    def as_dict(self):
        return {"code": self.code, "message": self.message,
                "status": self.status, "details": self.details}


def _identifier(value, name):
    if not isinstance(value, str) or not _ID.fullmatch(value):
        raise DashboardOwnerError("invalid_identifier", f"{name} must be an exact registered identifier")
    return value


def _payload(value, allowed):
    if not isinstance(value, dict):
        raise DashboardOwnerError("invalid_payload", "Expected a JSON object")
    unknown = set(value) - set(allowed)
    if unknown:
        raise DashboardOwnerError("unknown_field", "Unsupported payload field", details={"fields": sorted(unknown)})
    return dict(value)


def owner_environment(base: Mapping[str, str] | None = None):
    result = dict(os.environ if base is None else base)
    for key in list(result):
        upper = key.upper()
        if any(term in upper for term in ("API_KEY", "APIKEY", "TOKEN", "SECRET", "PASSWORD")):
            result.pop(key, None)
    for key in ("PYTHONPATH", "PYTHONHOME", "PYTEST_ADDOPTS", "PYTEST_PLUGINS", "STOCKQA_RUN_LIVE_E2E"):
        result.pop(key, None)
    result.update(PYTHONDONTWRITEBYTECODE="1", PYTHONIOENCODING="utf-8")
    return result


class OwnerGateway:
    """Trust paths only from deployment config, never request JSON."""
    def __init__(self, config: dict, *, child_environment: Mapping[str, str] | None = None):
        if not isinstance(config, dict):
            raise DashboardOwnerError("deployment_invalid", "Owner deployment must be an object", 503)
        self.config = copy.deepcopy(config)
        self.__environment = dict(child_environment) if child_environment is not None else None
        self._ndjson_session: _DashboardOwnerNdjsonSession | None = None

    @contextlib.contextmanager
    def import_session(self):
        """Reuse one warm StockWiki dashboard CLI across a multi-bundle import batch."""
        if (
            self._ndjson_session is not None
            or run_background is not _ORIG_RUN_BACKGROUND
            or subprocess.Popen is not _REAL_SUBPROCESS_POPEN
        ):
            yield self
            return
        try:
            config = self._deployment()
        except DashboardOwnerError:
            yield self
            return
        bundles = config.get("bundles")
        if not isinstance(bundles, dict) or not bundles or not config.get("iqs_root"):
            yield self
            return
        session = _DashboardOwnerNdjsonSession(config, self._child_environment())
        self._ndjson_session = session
        try:
            yield self
        finally:
            self._ndjson_session = None
            session.close()

    def _child_environment(self):
        return owner_environment() if self.__environment is None else owner_environment(self.__environment)

    def _deployment(self):
        config = copy.deepcopy(self.config)
        missing = [key for key in (*_ROOTS, "stockwiki_python") if not config.get(key)]
        if missing:
            raise DashboardOwnerError("owner_not_configured", "StockWiki owner is not configured", 503,
                                      {"missing": missing})
        for key in _ROOTS:
            config[key] = str(Path(config[key]).expanduser().resolve())
            if not Path(config[key]).is_dir():
                raise DashboardOwnerError("deployment_path_missing", f"Configured {key} does not exist", 503)
        executable = Path(config["stockwiki_python"]).expanduser().resolve()
        if not executable.is_file():
            raise DashboardOwnerError("owner_python_missing", "Configured StockWiki interpreter is absent", 503)
        config["stockwiki_python"] = str(executable)
        timeout = config.get("timeout_seconds", 30)
        if not valid_timeout_seconds(timeout):
            raise DashboardOwnerError("deployment_invalid", f"timeout_seconds must be between 1 and {TIMEOUT_SECONDS_MAX}", 503)
        return config

    def _call(self, operation, payload=None):
        if payload is None:
            payload = {}
        elif not isinstance(payload, dict):
            raise DashboardOwnerError("invalid_payload", "Expected a JSON object")
        config = self._deployment()
        if operation in {"company_result", "company_history"}:
            try:
                return read_company_assessment(config, operation, payload, environment=self._child_environment())
            except ProjectionError as error:
                raise DashboardOwnerError(error.code, error.message, error.status) from error
        wire_operation = "entity_view_inputs" if operation == "entity_view" else operation
        reply = self._owner_command(config, wire_operation, payload)
        if operation == "status":
            return {**reply, "registered_bundles": sorted(config.get("bundles", {}))}
        if operation == "entity_view":
            return _temporal_view(reply, payload["entity_id"])
        if operation == "entity":
            _require_entity_detail(reply, payload["entity_id"])
        if operation in {"history", "facts"}:
            _require_entity_records(reply, payload["entity_id"])
        return reply

    def _decode_owner_reply(self, operation, returncode, response):
        try:
            if (not isinstance(response, dict) or response.get("protocol") != REPLY_PROTOCOL
                or response.get("operation") != operation):
                raise ValueError("invalid_owner_envelope")
            key = "result" if returncode == 0 else "error"
            if set(response) != {"protocol", "operation", key} or not isinstance(response[key], dict):
                raise ValueError("invalid_owner_envelope")
            if key == "error":
                value = response[key]
                if (not isinstance(value.get("code"), str) or not isinstance(value.get("message"), str)
                    or type(value.get("status")) is not int or not 400 <= value["status"] <= 599
                    or not isinstance(value.get("details"), dict)):
                    raise ValueError("invalid_owner_error")
        except (ValueError, RecursionError) as error:
            raise DashboardOwnerError("owner_response_invalid", "StockWiki worker returned an invalid response", 502) from error
        if key == "error":
            value = response["error"]
            raise DashboardOwnerError(value["code"], value["message"], value["status"], value.get("details"))
        return response["result"]

    def _owner_command(self, config, operation, payload):
        code = Path(config["stockwiki_root"])
        if not (code / "stockwiki/quick_scan_dashboard_cli.py").is_file():
            raise DashboardOwnerError("owner_code_missing", "StockWiki dashboard command is missing", 503)
        request = {"protocol": REQUEST_PROTOCOL, "operation": operation, "payload": payload}
        try:
            wire = json.dumps(request, ensure_ascii=False, allow_nan=False)
        except (ValueError, TypeError, RecursionError) as error:
            raise DashboardOwnerError("invalid_payload", "Expected a serializable JSON object") from error
        session = self._ndjson_session
        if session is not None and not session.disabled:
            reply_pair = session.call(wire)
            if reply_pair is not None:
                rc, resp = reply_pair
                return self._decode_owner_reply(operation, rc, resp)
        command = [config["stockwiki_python"], "-B", "-X", "utf8", "-m", OWNER_COMMAND,
                   "--root", config["workspace_root"]]
        for key in ("universe_id", "workspace_kind"):
            if config.get(key):
                command.extend(("--" + key.replace("_", "-"), config[key]))
        if operation in {"import_preview", "import_apply"}:
            command.extend(_bundle_arguments(config, payload.get("bundle_id")))
        try:
            result = run_background(command, cwd=code, input=wire,
                                    text=True, encoding="utf-8", errors="strict", capture_output=True,
                                    timeout=config.get("timeout_seconds", 30), env=self._child_environment())
        except subprocess.TimeoutExpired as error:
            raise DashboardOwnerError("owner_timeout", "StockWiki owner request timed out", 504) from error
        except OSError as error:
            raise DashboardOwnerError("owner_process_unavailable", "Cannot start StockWiki interpreter", 503) from error
        except UnicodeError as error:
            raise DashboardOwnerError("owner_response_invalid", "StockWiki returned invalid UTF-8", 502) from error
        if len(result.stdout.encode("utf-8")) > OWNER_RESPONSE_LIMIT:
            raise DashboardOwnerError("owner_response_too_large", "StockWiki response exceeded the dashboard limit", 502)
        try:
            response = decode_owner_json(result.stdout)
        except (ValueError, RecursionError) as error:
            raise DashboardOwnerError("owner_response_invalid", "StockWiki worker returned an invalid response", 502) from error
        return self._decode_owner_reply(operation, result.returncode, response)

    def _membership_request_command(self, operation, payload):
        """Use StockWiki's fixed public membership-request CLI only.

        The executable path and workspace root come from trusted deployment
        configuration. Business JSON cannot choose a module, command, or path.
        """
        allowed_fields = {
            "apply": {"action", "universe_id", "entity_id", "reason", "priority", "pin",
                      "idempotency_key", "expected_member_version", "expected_identity_revision"},
            "lookup": {"universe_id", "idempotency_key", "request_id"},
            "history": {"universe_id", "entity_id", "limit", "after_version", "version_pin"},
        }
        if operation not in allowed_fields:
            raise DashboardOwnerError("owner_operation_unknown", "Unsupported membership operation", 404)
        payload = _payload(payload, allowed_fields[operation])
        config = self._deployment()
        code = Path(config["stockwiki_root"])
        cli = code / "dashboard_membership_request_cli.py"
        if not cli.is_file():
            raise DashboardOwnerError(
                "owner_membership_request_unsupported",
                "The configured StockWiki release does not provide the membership request protocol",
                503, {"required_protocol": "stockwiki.membership_request/1.0.0"})
        command = [config["stockwiki_python"], "-B", "-X", "utf8", str(cli), operation,
                   "--root", config["workspace_root"]]
        try:
            wire = json.dumps(payload, ensure_ascii=False, allow_nan=False)
            result = run_background(command, cwd=code, input=wire, text=True, encoding="utf-8",
                                    errors="strict", capture_output=True,
                                    timeout=config.get("timeout_seconds", 30), env=self._child_environment())
        except (ValueError, TypeError, RecursionError) as error:
            raise DashboardOwnerError("invalid_payload", "Expected a serializable JSON object") from error
        except subprocess.TimeoutExpired as error:
            raise DashboardOwnerError("owner_timeout", "StockWiki membership request timed out", 504) from error
        except OSError as error:
            raise DashboardOwnerError("owner_process_unavailable", "Cannot start StockWiki interpreter", 503) from error
        except UnicodeError as error:
            raise DashboardOwnerError("owner_response_invalid", "StockWiki returned invalid UTF-8", 502) from error
        if len(result.stdout.encode("utf-8")) > OWNER_RESPONSE_LIMIT or (
            result.returncode != 0 and len(result.stderr.encode("utf-8")) > OWNER_RESPONSE_LIMIT
        ):
            raise DashboardOwnerError("owner_response_too_large", "StockWiki response exceeded the dashboard limit", 502)
        try:
            if result.returncode == 0:
                response = decode_owner_json(result.stdout)
                if (not isinstance(response, dict)
                        or response.get("protocol") != MEMBERSHIP_REQUEST_PROTOCOL):
                    raise ValueError("invalid_membership_response")
                if operation == "apply":
                    valid = (isinstance(response.get("canonical_payload"), dict)
                             and isinstance(response.get("request_id"), str))
                elif operation == "lookup":
                    valid = response.get("status") in {"found", "not_found"}
                    if response.get("status") == "found":
                        valid = isinstance(response.get("request"), dict)
                else:
                    valid = isinstance(response.get("items"), list)
                if not valid:
                    raise ValueError("invalid_membership_response")
                return response
            error_response = decode_owner_json(result.stderr)
            if (not isinstance(error_response, dict)
                    or error_response.get("schema_version") != "stockwiki.membership_request/1.0.0"
                    or not isinstance(error_response.get("error_code"), str)):
                raise ValueError("invalid_membership_error")
        except (ValueError, RecursionError) as error:
            raise DashboardOwnerError("owner_response_invalid", "StockWiki membership CLI returned an invalid response", 502) from error
        code = error_response["error_code"]
        status = {
            "membership_request_invalid": 400,
            "unknown_request_field": 400,
            "request_not_json": 400,
            "request_not_object": 400,
            "idempotency_key_conflict": 409,
            "membership_state_conflict": 409,
            "member_version_conflict": 409,
            "identity_revision_conflict": 409,
            "membership_history_pin_unavailable": 409,
            "entity_not_found": 404,
            "universe_not_found": 404,
            "membership_request_not_found": 404,
            "internal_refused": 503,
        }.get(code, 400)
        raise DashboardOwnerError(code, "StockWiki refused the membership request", status,
                                  {"owner_protocol": "stockwiki.membership_request/1.0.0"})

    def membership_request_capability(self):
        """Report code-level protocol availability without opening owner data."""
        try:
            config = self._deployment()
            available = (Path(config["stockwiki_root"]) / "dashboard_membership_request_cli.py").is_file()
        except DashboardOwnerError:
            available = False
        return {"protocol": "stockwiki.membership_request/1.0.0", "supported": available,
                "reason": None if available else "owner_membership_request_unsupported"}

    def membership_request_apply(self, payload):
        return self._membership_request_command("apply", payload)

    def membership_request_read(self, payload):
        return self._membership_request_command("lookup", payload)

    def membership_history(self, payload):
        return self._membership_request_command("history", payload)

    def status(self):
        try:
            return {**self._call("status"), "membership_request": self.membership_request_capability()}
        except DashboardOwnerError as error:
            return {"protocol": PROTOCOL, "available": False, "status": "unavailable",
                    "membership_request": self.membership_request_capability(),
                    "error": error.as_dict(), "network_calls": 0, "llm_calls": 0}

    def search(self, query="", limit=50, offset=0, filters=None, *, conditions=None,
               condition_combine="all", snapshot=None, view="all_relevant"):
        if not isinstance(query, str) or len(query) > 1000:
            raise DashboardOwnerError("query_invalid", "Query must be a string of at most 1000 characters")
        if type(limit) is not int or not 1 <= limit <= 100 or type(offset) is not int or offset < 0:
            raise DashboardOwnerError("pagination_invalid", "limit must be 1–100 and offset must be nonnegative")
        if filters is not None and not isinstance(filters, dict):
            raise DashboardOwnerError("filters_invalid", "Filters must be an object")
        return self._call("search", {"query": query, "limit": limit, "offset": offset, "filters": filters,
                                     "conditions": conditions, "condition_combine": condition_combine,
                                     "snapshot": snapshot, "view": view})

    def coverage(self):
        return self._call("coverage")

    def entity(self, entity_id):
        return self._call("entity", {"entity_id": _identifier(entity_id, "entity_id")})

    def entity_view(self, entity_id):
        return self._call("entity_view", {"entity_id": _identifier(entity_id, "entity_id")})

    def history(self, entity_id):
        return self._call("history", {"entity_id": _identifier(entity_id, "entity_id")})

    def facts(self, entity_id):
        return self._call("facts", {"entity_id": _identifier(entity_id, "entity_id")})

    def company_result(self, entity_id, result_id=None):
        """B03: one immutable company assessment snapshot (read-only)."""
        return self._call("company_result", {
            "entity_id": _identifier(entity_id, "entity_id"),
            "result_id": _identifier(result_id, "result_id") if result_id else None})

    def company_history(self, entity_id, limit=20, offset=0):
        """B03: bounded history of registered company results (read-only)."""
        if type(limit) is not int or not 1 <= limit <= 50 or type(offset) is not int or offset < 0:
            raise DashboardOwnerError("pagination_invalid", "limit must be 1-50 and offset must be nonnegative")
        return self._call("company_history", {"entity_id": _identifier(entity_id, "entity_id"),
                                              "limit": limit, "offset": offset})

    def universe_list(self, universe_id="default"):
        return self._call("universe_list", {"universe_id": _identifier(universe_id, "universe_id")})

    def universe_preview(self, payload):
        return self._call("universe_preview", _payload(payload, {
            "action", "entity_id", "query", "universe_id", "reason", "priority", "pin"}))

    def universe_apply(self, payload):
        return self._call("universe_apply", _payload(payload, {
            "action", "entity_id", "universe_id", "reason", "priority", "pin", "preview_token"}))

    def delivery_status(self, package_id=None):
        return self._call("delivery_status", {"package_id": _identifier(package_id, "package_id") if package_id else None})

    def import_preview(self, payload):
        return self._call("import_preview", _payload(payload, {"bundle_id"}))

    def import_apply(self, payload):
        return self._call("import_apply", _payload(payload, {"bundle_id", "preview_token"}))


class _DashboardOwnerNdjsonSession:
    """Persistent StockWiki dashboard CLI session for multi-bundle import batches."""

    def __init__(self, config: dict, env: Mapping[str, str]) -> None:
        self._config = config
        self._env = dict(env)
        self._timeout = float(config.get("timeout_seconds", 30))
        self._lock = threading.Lock()
        self._temp_dir: tempfile.TemporaryDirectory[str] | None = None
        self._proc: subprocess.Popen[bytes] | None = None
        self._lines: queue.Queue[bytes | None] | None = None
        self._stderr_chunks: list[bytes] = []
        self.disabled = False

    def _start_locked(self) -> bool:
        if self._proc is not None and self._proc.poll() is None:
            return True
        self._stop_locked()
        bundles = self._config.get("bundles") or {}
        manifest_doc: dict[str, dict[str, object]] = {}
        for bid, rec in bundles.items():
            if not isinstance(rec, dict) or not rec.get("package") or not rec.get("release"):
                continue
            manifest_doc[bid] = {
                "package": str(Path(rec["package"]).expanduser().resolve()),
                "release": str(Path(rec["release"]).expanduser().resolve()),
                "package_sha256": rec.get("package_sha256"),
                "release_sha256": rec.get("release_sha256"),
            }
        if not manifest_doc:
            self.disabled = True
            return False
        self._temp_dir = tempfile.TemporaryDirectory(prefix="iqs-owner-ndjson-")
        manifest_path = Path(self._temp_dir.name) / "bundles.json"
        manifest_path.write_text(
            json.dumps(manifest_doc, ensure_ascii=False, allow_nan=False), encoding="utf-8"
        )
        command = [
            self._config["stockwiki_python"],
            "-B",
            "-X",
            "utf8",
            "-m",
            OWNER_COMMAND,
            "--root",
            self._config["workspace_root"],
            "--iqs-code-root",
            str(Path(self._config["iqs_root"]).expanduser().resolve()),
            "--bundles-manifest",
            str(manifest_path),
            "--serve-ndjson",
        ]
        if self._config.get("iqs_release_root"):
            command.extend(
                (
                    "--iqs-release-root",
                    str(Path(self._config["iqs_release_root"]).expanduser().resolve()),
                )
            )
        for key in ("universe_id", "workspace_kind"):
            if self._config.get(key):
                command.extend(("--" + key.replace("_", "-"), self._config[key]))
        self._stderr_chunks = []
        try:
            proc = subprocess.Popen(
                command,
                cwd=str(Path(self._config["stockwiki_root"])),
                env=self._env,
                stdin=subprocess.PIPE,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
        except OSError:
            self.disabled = True
            self._stop_locked()
            return False
        lines: queue.Queue[bytes | None] = queue.Queue()

        def _read_stdout() -> None:
            assert proc.stdout is not None
            try:
                while True:
                    line = proc.stdout.readline()
                    if not line:
                        break
                    lines.put(line)
            except OSError:
                pass
            finally:
                lines.put(None)

        def _read_stderr() -> None:
            assert proc.stderr is not None
            total = 0
            try:
                while True:
                    chunk = proc.stderr.read(4096)
                    if not chunk:
                        break
                    if total < 65536:
                        self._stderr_chunks.append(chunk)
                        total += len(chunk)
            except OSError:
                pass

        threading.Thread(target=_read_stdout, daemon=True).start()
        threading.Thread(target=_read_stderr, daemon=True).start()
        self._proc = proc
        self._lines = lines
        return True

    def _stop_locked(self) -> None:
        proc = self._proc
        self._proc = None
        self._lines = None
        if proc is not None:
            try:
                if proc.stdin is not None and not proc.stdin.closed:
                    proc.stdin.close()
            except OSError:
                pass
            try:
                if proc.poll() is None:
                    proc.wait(timeout=2.0)
            except (OSError, subprocess.TimeoutExpired):
                try:
                    proc.terminate()
                    proc.wait(timeout=2.0)
                except (OSError, subprocess.TimeoutExpired):
                    try:
                        proc.kill()
                        proc.wait(timeout=1.0)
                    except OSError:
                        pass
            for stream in (proc.stdout, proc.stderr):
                try:
                    if stream is not None and not stream.closed:
                        stream.close()
                except OSError:
                    pass
        if self._temp_dir is not None:
            try:
                self._temp_dir.cleanup()
            except OSError:
                pass
            self._temp_dir = None

    def close(self) -> None:
        with self._lock:
            self._stop_locked()

    def call(self, wire_json: str) -> tuple[int, dict] | None:
        encoded = (wire_json + "\n").encode("utf-8")
        with self._lock:
            if self.disabled or not self._start_locked():
                return None
            proc = self._proc
            lines = self._lines
            assert proc is not None and proc.stdin is not None and lines is not None
            try:
                proc.stdin.write(encoded)
                proc.stdin.flush()
                raw_line = lines.get(timeout=self._timeout)
            except (OSError, queue.Empty):
                self._stop_locked()
                self.disabled = True
                return None
            if raw_line is None or len(raw_line) > OWNER_RESPONSE_LIMIT:
                self._stop_locked()
                self.disabled = True
                return None
            try:
                envelope = decode_owner_json(raw_line.decode("utf-8"))
            except (UnicodeDecodeError, ValueError, RecursionError):
                self._stop_locked()
                self.disabled = True
                return None
            if (
                not isinstance(envelope, dict)
                or type(envelope.get("returncode")) is not int
                or not isinstance(envelope.get("response"), dict)
            ):
                self._stop_locked()
                self.disabled = True
                return None
            return envelope["returncode"], envelope["response"]


def _bundle_arguments(config, bundle_id):
    _identifier(bundle_id, "bundle_id")
    bundles = config.get("bundles", {})
    record = bundles.get(bundle_id) if isinstance(bundles, dict) else None
    if not isinstance(record, dict):
        raise DashboardOwnerError("bundle_not_registered", "Bundle is not registered in server deployment", 404)
    if not config.get("iqs_root") or not record.get("package") or not record.get("release"):
        raise DashboardOwnerError("bundle_configuration_invalid", "Registered bundle is incomplete", 503)
    arguments = ["--iqs-code-root", str(Path(config["iqs_root"]).expanduser().resolve()),
                 "--bundle-id", bundle_id]
    if config.get("iqs_release_root"):
        arguments.extend(("--iqs-release-root", str(Path(config["iqs_release_root"]).expanduser().resolve())))
    for key in ("package", "release"):
        arguments.extend(("--" + key, str(Path(record[key]).expanduser().resolve())))
        if record.get(key + "_sha256") is not None:
            arguments.extend(("--" + key + "-sha256", str(record[key + "_sha256"])))
    return arguments


def _require_entity_detail(detail, entity_id):
    invalid = DashboardOwnerError("owner_response_invalid", "StockWiki returned a different entity", 502)
    entity = detail.get("entity")
    groups = detail.get("groups", [])
    if (not isinstance(entity, dict) or entity.get("entity_id") != entity_id
        or detail.get("entity_id", entity_id) != entity_id or not isinstance(groups, list)):
        raise invalid
    for group in groups:
        if not isinstance(group, dict) or group.get("entity_id", entity_id) != entity_id:
            raise invalid
        fields = group.get("fields", [])
        if (not isinstance(fields, list) or any(not isinstance(field, dict)
            or field.get("entity_id", entity_id) != entity_id for field in fields)):
            raise invalid


def _require_entity_records(reply, entity_id):
    rows = reply.get("observations")
    if reply.get("entity_id") != entity_id or not isinstance(rows, list):
        raise DashboardOwnerError("owner_response_invalid", "StockWiki returned a different entity history", 502)
    for row in rows:
        if not isinstance(row, dict) or row.get("entity_id") != entity_id:
            raise DashboardOwnerError("owner_response_invalid", "StockWiki returned a different entity history", 502)
        payload = row.get("payload")
        if isinstance(payload, dict) and payload.get("entity_id", entity_id) != entity_id:
            raise DashboardOwnerError("owner_response_invalid", "StockWiki returned a different entity history", 502)


def _temporal_view(reply, entity_id):
    if (set(reply) != {"entity_id", "detail", "observations"} or reply["entity_id"] != entity_id
        or not isinstance(reply["detail"], dict) or not isinstance(reply["observations"], dict)
        or any(not isinstance(row, dict) or row.get("entity_id") != entity_id
               or row.get("observation_id") != key for key, row in reply["observations"].items())):
        raise DashboardOwnerError("owner_response_invalid", "StockWiki returned invalid entity view inputs", 502)
    _require_entity_detail(reply["detail"], entity_id)
    return {
        "protocol": "iqs.company_research_view/1.0.0",
        "generated_at": datetime.now(timezone.utc).isoformat().replace("+00:00", "Z"),
        "entity": reply["detail"],
        "observations": reply["observations"],
    }


def worker_main():
    """Forward the old worker invocation used by a dashboard already running."""
    if sys.argv[1:] != ["--worker"]:
        record_operation_failure(None, "owner.worker.arguments", code="invalid_arguments", refusal=True)
        return 2
    try:
        raw = sys.stdin.buffer.read(OWNER_RESPONSE_LIMIT + 1)
        if len(raw) > OWNER_RESPONSE_LIMIT:
            raise DashboardOwnerError("request_too_large", "Owner request exceeds limit")
        request = decode_owner_json(raw.decode("utf-8"))
        gateway = OwnerGateway(request["config"])
        result = gateway._call(request["operation"], request["payload"])
        response, code = {"protocol": PROTOCOL, "result": result}, 0
    except DashboardOwnerError as error:
        record_operation_failure(error, "owner.worker", code=error.code)
        response, code = {"protocol": PROTOCOL, "error": error.as_dict()}, 2
    except (ValueError, KeyError, TypeError, RecursionError) as source_error:
        record_operation_failure(source_error, "owner.worker.request", code="invalid_payload", refusal=True)
        payload_error = DashboardOwnerError("invalid_payload", "Expected a legacy dashboard request")
        response, code = {"protocol": PROTOCOL, "error": payload_error.as_dict()}, 2
    print(json.dumps(response, ensure_ascii=False, allow_nan=False))
    return code
