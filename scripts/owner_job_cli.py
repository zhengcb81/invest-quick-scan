#!/usr/bin/env python3
"""Minimal loopback HTTP CLI for InvestQuickScan's ``iqs-job/1`` facade."""
from __future__ import annotations

import argparse
import json
import sys
import urllib.error
import urllib.request
from typing import Any
from urllib.parse import quote, urlencode, urlsplit

from iqs_scan.foundation.api import (
    operation_state_root,
    record_operation_failure,
    redact_diagnostic_text,
)

WIRE_PROTOCOL = "iqs-job/1"


def _is_loopback_origin(origin: str) -> bool:
    try:
        parts = urlsplit(origin)
    except ValueError:
        return False
    return parts.scheme in {"http", "https"} and parts.hostname in {"127.0.0.1", "localhost", "::1"} and not parts.path.strip("/")


def _request(
    origin: str,
    method: str,
    path: str,
    *,
    body: dict[str, Any] | None = None,
    csrf_token: str | None = None,
    timeout: float = 30.0,
) -> tuple[int, dict[str, Any]]:
    return _http_json(origin, method, path, body=body, csrf_token=csrf_token, timeout=timeout)


def _http_json(
    origin: str,
    method: str,
    path: str,
    *,
    body: dict[str, Any] | None = None,
    csrf_token: str | None = None,
    timeout: float = 30.0,
) -> tuple[int, dict[str, Any]]:
    url = origin.rstrip("/") + path
    headers = {"Accept": "application/json"}
    raw: bytes | None = None
    if body is not None:
        raw = json.dumps(body, ensure_ascii=False, allow_nan=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    if csrf_token:
        headers["X-IQS-CSRF"] = csrf_token
    req = urllib.request.Request(url, data=raw, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return int(resp.status), json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            payload = json.loads(exc.read().decode("utf-8"))
        except Exception:
            payload = {"ok": False, "error": {"code": f"http_{exc.code}", "message": str(exc)}}
        return int(exc.code), payload


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--origin", required=True)
    parser.add_argument(
        "--operation",
        required=True,
        choices=("submit", "get-status", "get-command", "allowed-actions", "act", "list-jobs"),
    )
    parser.add_argument("--owner-job-id")
    parser.add_argument("--command-id")
    parser.add_argument("--action")
    parser.add_argument("--idempotency-key")
    parser.add_argument("--cursor")
    parser.add_argument("--limit", type=int, default=50)
    args = parser.parse_args(argv)
    if not _is_loopback_origin(args.origin):
        record_operation_failure(
            None,
            "job.cli.origin",
            code="origin_invalid",
            refusal=True,
            directory=operation_state_root(),
        )
        print(
            json.dumps(
                {
                    "protocol": WIRE_PROTOCOL,
                    "ok": False,
                    "error": {"code": "origin_invalid", "message": "origin must be a loopback http(s) URL"},
                },
                ensure_ascii=False,
            )
        )
        return 2

    try:
        if args.operation in {"submit", "act"}:
            st_code, st_env = _request(args.origin, "GET", "/api/product/status")
            csrf = (st_env.get("data") or {}).get("csrf_token") if st_code == 200 else None
            if args.operation == "submit":
                body = json.loads(sys.stdin.read() or "{}")
                status, env = _request(args.origin, "POST", "/api/product/jobs/submit", body=body, csrf_token=csrf)
            else:
                jid = quote(str(args.owner_job_id or ""), safe="")
                status, env = _request(
                    args.origin,
                    "POST",
                    f"/api/product/jobs/{jid}/{args.action}",
                    body={"idempotency_key": args.idempotency_key},
                    csrf_token=csrf,
                )
        elif args.operation == "get-status":
            jid = quote(str(args.owner_job_id or ""), safe="")
            status, env = _request(args.origin, "GET", f"/api/product/jobs/{jid}")
        elif args.operation == "get-command":
            cid = quote(str(args.command_id or ""), safe="")
            status, env = _request(args.origin, "GET", f"/api/product/jobs/commands/{cid}")
        elif args.operation == "allowed-actions":
            jid = quote(str(args.owner_job_id or ""), safe="")
            status, env = _request(args.origin, "GET", f"/api/product/jobs/{jid}")
            if status == 200 and isinstance(env.get("data"), dict):
                view = env["data"].get("job_view") or {}
                env = {
                    "protocol": WIRE_PROTOCOL,
                    "ok": True,
                    "data": {
                        "owner_job_id": view.get("owner_job_id") or args.owner_job_id,
                        "status": view.get("status"),
                        "status_known": view.get("status_known"),
                        "allowed_actions": view.get("allowed_actions") or [],
                    },
                }
        else:  # list-jobs
            params: dict[str, Any] = {"limit": args.limit}
            if args.cursor is not None:
                params["cursor"] = args.cursor
            status, env = _request(args.origin, "GET", "/api/product/jobs?" + urlencode(params))
    except Exception as exc:
        record_operation_failure(exc, "job.cli.transport", code="transport_error", directory=operation_state_root())
        print(
            json.dumps(
                {
                    "protocol": WIRE_PROTOCOL,
                    "ok": False,
                    "error": {
                        "code": "transport_error",
                        "message": redact_diagnostic_text(str(exc))[:300],
                    },
                },
                ensure_ascii=False,
            )
        )
        return 1

    env.setdefault("protocol", WIRE_PROTOCOL)
    print(json.dumps(env, ensure_ascii=False))
    if 200 <= status < 300 and env.get("ok") is True:
        return 0
    return 2 if 400 <= status < 500 else 1


if __name__ == "__main__":
    raise SystemExit(main())
