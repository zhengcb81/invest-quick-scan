"""Same-origin loopback transport for the existing dashboard server."""
from __future__ import annotations

import hmac
import json
import re
import time
from urllib.parse import urlsplit

from ..foundation.api import (
    DEFAULT_SETTINGS,
    IQSSettings,
    loads_strict_json,
    operation_scope,
)

MAX_BODY = DEFAULT_SETTINGS.http_max_body_bytes
_BODY_TIMEOUT = DEFAULT_SETTINGS.http_body_timeout_seconds
_MAX_JSON_DEPTH = DEFAULT_SETTINGS.http_max_json_depth
# A setup PUT carries the configuration plus a fixed SHA-256 revision and JSON keys.
_SETUP_ENVELOPE_BYTES = len(json.dumps({"config": None, "revision_sha256": "0" * 64})) - len("null")


def _max_body_bytes():
    try:
        limit = IQSSettings.read_env_optional_int("IQS_DASHBOARD_MAX_BODY_BYTES", min_value=1)
        return MAX_BODY if limit is None else limit
    except ValueError:
        return MAX_BODY


class _SetupUploadTimeout(TimeoutError):
    """The operator's optional complete-upload deadline expired."""


def _setup_upload_timeout():
    try:
        return IQSSettings.read_env_optional_float(
            "IQS_DASHBOARD_SETUP_UPLOAD_TIMEOUT_SECONDS", strictly_positive=True,
        )
    except ValueError as error:
        raise ValueError("IQS_DASHBOARD_SETUP_UPLOAD_TIMEOUT_SECONDS 必须为有限的正秒数。") from error


def product_handler(base_handler, service):
    """Extend a static handler; no listener, database or model client is created here."""
    upload_seconds = _setup_upload_timeout()

    class ProductHandler(base_handler):
        def handle_one_request(self):
            with operation_scope():
                self._request_diagnostic_root = service.transport_diagnostic_root()
                super().handle_one_request()

        def _reply(self, status, payload, *, diagnostic_root):
            raw = json.dumps(payload, ensure_ascii=False, allow_nan=False).encode('utf8')
            try:
                self.send_response(status)
                self.send_header('Content-Type', 'application/json; charset=utf-8')
                self.send_header('Content-Length', str(len(raw)))
                self.send_header('Cache-Control', 'no-store')
                self.send_header('X-Content-Type-Options', 'nosniff')
                self.end_headers()
                if self.command != 'HEAD':
                    self.wfile.write(raw)
            except OSError as error:
                # The owner has already decided the result. The peer can no
                # longer receive it, so retain the transport error without retry.
                self.close_connection = True
                service.record_transport_delivery_failure(status, error=error, diagnostic_root=diagnostic_root)

        def _respond(self, method, body=None):
            response = service.respond(method, self.path, body)
            self._reply(response.status, response.payload, diagnostic_root=response.diagnostic_root)

        def _deny(self, status, code, message, *, error=None, drain=True):
            root = self._request_diagnostic_root
            service.record_transport_refusal(code, error=error, diagnostic_root=root)
            if drain:
                self._drain_rejected_body()
            self.close_connection = True
            self._reply(status, {'ok': False, 'error': {'code': code, 'message': message, 'details': {}}},
                        diagnostic_root=root)
            return False

        def _setup_write(self):
            return self.command == "PUT" and urlsplit(self.path).path.rstrip("/") == "/api/product/setup"

        def _read_setup_body(self, length):
            # Allocate only for bytes delivered by this authenticated loopback client.
            deadline = time.monotonic() + upload_seconds if upload_seconds is not None else None
            raw = bytearray()
            read = getattr(self.rfile, "read1", self.rfile.read)
            try:
                while len(raw) < length:
                    if deadline is not None:
                        remaining = deadline - time.monotonic()
                        if remaining <= 0:
                            raise _SetupUploadTimeout()
                        self.connection.settimeout(min(_BODY_TIMEOUT, remaining))
                    try:
                        chunk = read(min(64 * 1024, length - len(raw)))
                    except TimeoutError as error:
                        if deadline is not None and time.monotonic() >= deadline:
                            raise _SetupUploadTimeout() from error
                        raise
                    if not chunk:
                        break
                    raw.extend(chunk)
                if deadline is not None and time.monotonic() >= deadline:
                    raise _SetupUploadTimeout()
            finally:
                self.connection.settimeout(_BODY_TIMEOUT)
            return raw

        def _drain_rejected_body(self):
            """Consume a small declared body before closing, so TCP delivers the denial."""
            if getattr(self, '_request_body_consumed', False) or self.command not in {'POST', 'PUT', 'PATCH', 'DELETE'}:
                return
            if self.headers.get('Transfer-Encoding') is not None:
                return
            lengths = self.headers.get_all('Content-Length', [])
            if len(lengths) != 1 or not lengths[0].isascii() or not lengths[0].isdecimal():
                return
            try:
                length = int(lengths[0])
            except ValueError:
                return
            if not 0 <= length <= _max_body_bytes():
                return
            if self._setup_write():
                budget = service.setup_file_byte_budget
                if budget is not None and length > budget + _SETUP_ENVELOPE_BYTES:
                    return
            if length:
                try:
                    self.connection.settimeout(2)
                    body = self.rfile.read(length)
                except OSError:
                    return
                if len(body) != length:
                    return
            self._request_body_consumed = True

        def _guard(self, write=False):
            port = self.server.server_address[1]
            allowed_hosts = {f'127.0.0.1:{port}', f'localhost:{port}'}
            hosts = self.headers.get_all('Host', [])
            if len(hosts) != 1 or hosts[0] not in allowed_hosts:
                return self._deny(403, 'invalid_host', '仅支持当前本机服务地址。')
            origins = self.headers.get_all('Origin', [])
            if len(origins) > 1 or (origins and origins[0] not in {f'http://{h}' for h in allowed_hosts}):
                return self._deny(403, 'invalid_origin', '请求必须来自当前本机界面。')
            if self.headers.get('Sec-Fetch-Site') == 'cross-site':
                return self._deny(403, 'cross_site_request', '不接受跨站请求。')
            if write:
                tokens = self.headers.get_all('X-IQS-CSRF', [])
                if len(tokens) != 1 or not hmac.compare_digest(tokens[0].encode('utf8'), service.csrf_token.encode('ascii')):
                    return self._deny(403, 'csrf_required', '请刷新本机页面后重试。')
            return True

        def _is_api(self):
            return urlsplit(self.path).path.startswith('/api/')

        def _reply_html_report(self, report_id):
            diagnostic_root = self._request_diagnostic_root
            try:
                raw, sha256, _filename, diagnostic_root = service.read_strategy_report_html(report_id)
            except Exception as exc:
                status = getattr(exc, 'status', 500)
                code = getattr(exc, 'code', 'internal_error')
                message = getattr(exc, 'message', '无法读取策略报告 HTML。')
                self._reply(status, {'ok': False, 'error': {'code': code, 'message': message, 'details': {}}},
                            diagnostic_root=diagnostic_root)
                return
            try:
                self.send_response(200)
                self.send_header('Content-Type', 'text/html; charset=utf-8')
                self.send_header('Content-Length', str(len(raw)))
                self.send_header('ETag', f'"{sha256}"')
                self.send_header('Cache-Control', 'private, max-age=60')
                self.send_header('X-Content-Type-Options', 'nosniff')
                self.send_header('Content-Security-Policy', 'sandbox allow-scripts')
                self.end_headers()
                if self.command != 'HEAD':
                    self.wfile.write(raw)
            except OSError as error:
                self.close_connection = True
                service.record_transport_delivery_failure(200, error=error, diagnostic_root=diagnostic_root)

        def do_GET(self):
            if not self._guard():
                return
            if self._is_api():
                clean_path = urlsplit(self.path).path.rstrip('/')
                match = re.fullmatch(r'/api/product/reports/([A-Za-z0-9][A-Za-z0-9._-]{0,191})/html', clean_path)
                if match:
                    self._reply_html_report(match[1])
                    return
                self._respond('GET')
            else:
                super().do_GET()

        def do_HEAD(self):
            if not self._guard():
                return
            if self._is_api():
                self._deny(405, 'method_not_allowed', '接口只支持声明的方法。')
            else:
                super().do_HEAD()

        def _write(self):
            if not self._guard(write=True):
                return
            if not self._is_api():
                self._deny(405, 'method_not_allowed', '静态资源不可写入。')
                return
            if self.headers.get('Transfer-Encoding') is not None:
                self._deny(400, 'invalid_transfer_encoding', '不支持分块请求。')
                return
            setup = self._setup_write()
            lengths = self.headers.get_all('Content-Length', [])
            try:
                if len(lengths) != 1 or not lengths[0].isascii() or not lengths[0].isdecimal():
                    raise ValueError('length')
                length = int(lengths[0])
                if not length:
                    self._deny(413, 'body_too_large', '请求内容不能为空。')
                    return
                if setup:
                    budget = service.setup_file_byte_budget
                    if budget is not None and length > budget + _SETUP_ENVELOPE_BYTES:
                        self._deny(413, 'setup_request_byte_budget_exceeded',
                                   f'设置字节预算为 {budget}，含版本封装最多 {budget + _SETUP_ENVELOPE_BYTES} 字节，本次为 {length}。',
                                   drain=False)
                        return
                elif length > _max_body_bytes():
                    self._deny(413, 'body_too_large', f'请求内容不能超过{_max_body_bytes()}字节。')
                    return
            except ValueError as error:
                self._deny(400, 'invalid_content_length', '请求长度无效。', error=error)
                return
            content_types = self.headers.get_all('Content-Type', [])
            if len(content_types) != 1 or content_types[0].split(';', 1)[0].strip().lower() != 'application/json':
                self._deny(415, 'json_required', '请提交JSON对象。')
                return
            try:
                self.connection.settimeout(_BODY_TIMEOUT)
                raw = self._read_setup_body(length) if setup else self.rfile.read(length)
                self._request_body_consumed = len(raw) == length
                if len(raw) != length:
                    raise ValueError('incomplete body')
                body = loads_strict_json(raw.decode('utf-8'))
                if not isinstance(body, dict):
                    raise ValueError('object required')
                # Protect Python serializers from stack-overflowing payloads (>512 levels)
                # without rejecting normal deeply nested documents (no 64-level cap).
                pending = [] if setup else [(body, 0)]
                while pending:
                    value, depth = pending.pop()
                    if depth > _MAX_JSON_DEPTH:
                        raise ValueError('JSON recursion safety limit')
                    if isinstance(value, dict):
                        pending.extend((item, depth + 1) for item in value.values())
                    elif isinstance(value, list):
                        pending.extend((item, depth + 1) for item in value)
            except _SetupUploadTimeout as error:
                self._deny(408, 'setup_upload_timeout', f'设置上传超过配置的 {upload_seconds:g} 秒总时限。',
                           error=error, drain=False)
                return
            except (ValueError, UnicodeError, OSError, RecursionError) as error:
                self._deny(400, 'invalid_json', '请求须为有效且无重复字段的JSON对象。', error=error, drain=not setup)
                return
            self._respond(self.command, body)

        def do_POST(self):
            return self._write()

        def do_PUT(self):
            return self._write()

        def do_DELETE(self):
            if self._guard(write=True):
                self._deny(405, 'method_not_allowed', '不支持删除接口。')

    return ProductHandler
