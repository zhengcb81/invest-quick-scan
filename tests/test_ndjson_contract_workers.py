"""Tests for persistent --serve-ndjson workers on subject_dispatch_cli and route_store_handoff."""

from __future__ import annotations

import json
import subprocess
import sys

from iqs_scan import REPO_ROOT


def test_subject_dispatch_cli_serve_ndjson_handles_multiple_requests():
    proc = subprocess.Popen(
        [
            sys.executable,
            "-B",
            "-X",
            "utf8",
            str(REPO_ROOT / "scripts" / "subject_dispatch_cli.py"),
            "--serve-ndjson",
            "--release-root",
            str(REPO_ROOT),
        ],
        cwd=str(REPO_ROOT),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert proc.stdin is not None and proc.stdout is not None
    try:
        # Send two invalid requests and verify persistent worker serves both cleanly without exiting.
        for idx in range(2):
            line = (
                json.dumps(
                    {"operation": "receipt", "value": {"bad": idx}},
                    ensure_ascii=False,
                ).encode("utf-8")
                + b"\n"
            )
            proc.stdin.write(line)
            proc.stdin.flush()
            resp = json.loads(proc.stdout.readline().decode("utf-8"))
            assert resp["returncode"] == 2
            assert resp["output"]["protocol"] == "iqs.subject_dispatch_validation/1.0.0"
            assert resp["output"]["status"] == "rejected"
            assert resp["output"]["API_requests"] == 0
            assert resp["output"]["database_writes"] == 0
            assert resp["output"]["identity_attested"] is False
        proc.stdin.close()
        assert proc.wait(timeout=10) == 0
    finally:
        if proc.poll() is None:
            proc.kill()


def test_route_store_handoff_serve_ndjson_handles_multiple_requests():
    proc = subprocess.Popen(
        [
            sys.executable,
            "-B",
            "-X",
            "utf8",
            str(REPO_ROOT / "scripts" / "route_store_handoff.py"),
            "--serve-ndjson",
            "--root",
            str(REPO_ROOT),
        ],
        cwd=str(REPO_ROOT),
        stdin=subprocess.PIPE,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert proc.stdin is not None and proc.stdout is not None
    try:
        for _ in range(2):
            line = (
                json.dumps(
                    {
                        "route_b64": "e30=",
                        "manifest_b64": "e30=",
                        "expected_decision_id": "invalid",
                    }
                ).encode("utf-8")
                + b"\n"
            )
            proc.stdin.write(line)
            proc.stdin.flush()
            resp = json.loads(proc.stdout.readline().decode("utf-8"))
            assert resp["returncode"] == 2
            assert resp["output"]["protocol"] == "iqs.route_store_validation/1.0.0"
            assert resp["output"]["status"] == "rejected"
            assert resp["output"]["error_code"] == "independent_anchor_required"
        proc.stdin.close()
        assert proc.wait(timeout=10) == 0
    finally:
        if proc.poll() is None:
            proc.kill()
