"""P5-06 D4: upstream truncation, corruption and malformed responses.

Every assertion here crosses a real boundary. The upstream is a real
``127.0.0.1:0`` ``ThreadingHTTPServer`` (:class:`LocalLoopbackStub`), the product
runs as a real windowless ``scripts/<entry>.py`` subprocess, and the workbench
cases travel over a real loopback TCP connection to the real ``iqs-workbench``
listener. Nothing imports or patches the code under test.

Covered facts (all observed, never simulated):

* ``drop_after_headers`` / ``truncated_content_length`` -> ``IncompleteRead`` ->
  persisted ``provider_transport_error`` diagnostic, zero scored answers.
* ``malformed_json`` -> ``JSONDecodeError`` -> persisted
  ``provider_invalid_response`` diagnostic, no traceback on stderr.
* an oversized request body is refused from its declared length, before the
  product reads it, with the configured ``IQS_DASHBOARD_MAX_BODY_BYTES`` bound.
* the owner JSONL reader isolates an unusable line instead of aborting the batch.
* a corrupt optional sidecar is reported without changing the primary result.
"""
from __future__ import annotations

import json
import time
from http.client import HTTPConnection
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import e2e_p5_support as support
import pytest

from tools.anti_trick_gate_spec.fixtures import LocalLoopbackStub

#: Credential variable the synthetic route file names; its value is synthetic.
SEARCH_KEY_ENV = "IQS_P5_D4_SYNTHETIC_KEY"
SEARCH_KEY = "p5-d4-synthetic-key-not-a-credential"
RUN_ID = "run-p5d4"
ATTEMPT_ID = "attempt-p5d4"
#: Generous upper bound: a hang fails, an exact duration is never asserted.
BOUNDED_SECONDS = 60.0
#: Small enough to send an over-limit body without a long write.
BODY_LIMIT = 1024


# ---------------------------------------------------------------------------
# Real CLI rig for the thin-scan provider path
# ---------------------------------------------------------------------------

def _write_routes(base: Path, endpoint: str) -> Path:
    """Declare the real route file whose search endpoint is the loopback stub."""
    routes = base / "routes.json"
    routes.write_text(json.dumps({
        "models": [{"id": "unused", "model": "unused",
                    "endpoint": endpoint + "/v1/model",
                    "api_key_env": SEARCH_KEY_ENV + "_MODEL"}],
        "search": [{"id": "p5-d4", "endpoint": endpoint + "/v1/search",
                    "api_key_env": SEARCH_KEY_ENV, "cost_micros": 0}],
    }), encoding="utf-8", newline="\n")
    return routes


def _write_questions(base: Path) -> Path:
    questions = base / "questions.json"
    questions.write_text(json.dumps({"questions": [
        {"id": "q-1", "question": "p5-d4 synthetic upstream fault question"},
    ]}), encoding="utf-8", newline="\n")
    return questions


def _scan_env(base: Path) -> dict[str, str]:
    """A clean child env whose diagnostics land under ``base``, never the repo."""
    return support.clean_env(
        **{
            SEARCH_KEY_ENV: SEARCH_KEY,
            "RESEARCH_FEEDBACK_OUT": str(base / "observations.jsonl"),
            "IQS_FEEDBACK_RUNS_ROOT": str(base / "runs"),
        }
    )


def _scan(base: Path, endpoint: str, *, searches: int = 1):
    """Run the real thin-scan CLI against the loopback upstream."""
    return support.run_cli(
        "thin_scan.py",
        args=["--company", "P5 D4 Synthetic Co", "--out", base / "result",
              "--model-config", _write_routes(base, endpoint),
              "--questions", _write_questions(base),
              "--max-searches-per-question", searches],
        env=_scan_env(base),
        timeout=120.0,
    )


def _answers(base: Path) -> list[dict[str, Any]]:
    document = json.loads((base / "result" / "answers.json").read_text(encoding="utf-8"))
    assert isinstance(document.get("answers"), list)
    return document["answers"]


def _observations(base: Path) -> list[dict[str, Any]]:
    path = base / "observations.jsonl"
    assert path.is_file(), "the typed diagnostic was not published"
    return support.json_lines(path.read_text(encoding="utf-8"))


def _diagnostic(base: Path, reference: str) -> dict[str, Any]:
    """Read the persisted diagnostic back through its public reader."""
    result = support.run_cli(
        "iqs_feedback_owner.py",
        args=["--runs-root", base / "runs", "get-diagnostic", reference],
        env=support.clean_env(),
        timeout=60.0,
    )
    assert result.returncode == 0, support.stderr_text(result)
    return support.machine_stdout(result, context="get-diagnostic")["diagnostic"]


# ---------------------------------------------------------------------------
# Real owner JSONL journal rig
# ---------------------------------------------------------------------------

def _event(index: int) -> dict[str, Any]:
    return {
        "schema_version": "iqs-runtime-log/1",
        "timestamp_utc": f"2026-12-08T00:00:0{index}.000000Z",
        "owner": "invest-quick-scan",
        "run_id": RUN_ID,
        "attempt_id": ATTEMPT_ID,
        "step_id": f"p5d4.step/{index}",
        "state": "completed",
        "version": "iqs-runtime-trace/1",
    }


def _duplicate_key_line() -> str:
    """One object that repeats ``step_id``; strict JSON forbids that repetition."""
    return (
        '{"schema_version":"iqs-runtime-log/1",'
        '"timestamp_utc":"2026-12-08T00:00:04.000000Z",'
        '"owner":"invest-quick-scan",'
        '"run_id":"' + RUN_ID + '","attempt_id":"' + ATTEMPT_ID + '",'
        '"step_id":"p5d4.step/dup-first",'
        '"step_id":"p5d4.step/dup-last",'
        '"state":"completed","version":"iqs-runtime-trace/1"}'
    )


def _nonfinite_line(token: str) -> str:
    """One well-shaped row carrying a non-finite value (``NaN`` / ``Infinity``)."""
    return (
        '{"schema_version":"iqs-runtime-log/1",'
        '"timestamp_utc":"2026-12-08T00:00:09.000000Z",'
        '"owner":"invest-quick-scan",'
        '"run_id":"' + RUN_ID + '","attempt_id":"' + ATTEMPT_ID + '",'
        '"step_id":"p5d4.step/nonfinite","state":"completed",'
        '"version":"iqs-runtime-trace/1","ratio":' + token + '}'
    )


def _trace(state_root: Path, runs: Path):
    """Run the real public reader for the owner's JSONL journal."""
    return support.run_cli(
        "iqs_feedback_owner.py",
        args=["get-run-trace", RUN_ID, ATTEMPT_ID, "--state-root", state_root],
        env=support.clean_env(IQS_FEEDBACK_RUNS_ROOT=str(runs)),
        timeout=60.0,
    )


# ---------------------------------------------------------------------------
# Real saved-run and workbench rig
# ---------------------------------------------------------------------------

def _write_saved_run(run_dir: Path) -> None:
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "answers.json").write_text(json.dumps({
        "answers": [{"question_id": "q-1", "status": "scored", "score": 7,
                     "evidence": ["https://example.invalid/p5-d4"]}],
        "bank": {"question_count": 1},
        "meta": {"calls": 1, "searches": 1, "cost_micros": 0},
    }), encoding="utf-8", newline="\n")
    (run_dir / "run-log.json").write_text("{}\n", encoding="utf-8", newline="\n")
    (run_dir / "index.html").write_text(
        "<!doctype html><html><body>p5-d4</body></html>\n", encoding="utf-8", newline="\n")


def _check_run(run_dir: Path, previous: Path, runs: Path, out: Path):
    """Run the real saved-run checker with an explicit optional sidecar."""
    return support.run_cli(
        "scan_result_check.py",
        args=["--run", run_dir, "--previous-check", previous],
        env=support.clean_env(RESEARCH_FEEDBACK_OUT=str(out),
                              IQS_FEEDBACK_RUNS_ROOT=str(runs)),
        timeout=120.0,
    )


def _post(url: str, target: str, payload: Any, token: str, *, timeout: float = 30.0):
    """Submit a real same-origin write to the real listener and decode the envelope."""
    parts = urlsplit(url)
    host = parts.hostname
    assert host is not None, "the loopback URL carries a host"
    connection = HTTPConnection(host, parts.port, timeout=timeout)
    try:
        connection.request("POST", target, body=json.dumps(payload).encode("utf-8"), headers={
            "Content-Type": "application/json",
            "X-IQS-CSRF": token,
            "Origin": "http://" + parts.netloc,
        })
        response = connection.getresponse()
        return int(response.status), json.loads(response.read().decode("utf-8"))
    finally:
        connection.close()


def _csrf(server) -> str:
    status, _, body = support.http_get(server.url + "api/product/status")
    assert status == 200
    return json.loads(body.decode("utf-8"))["data"]["csrf_token"]


# ---------------------------------------------------------------------------
# 1. Real 200 headers, then the connection drops
# ---------------------------------------------------------------------------

@pytest.mark.e2e_offline
def test_upstream_drop_after_headers_is_bounded_and_typed(tmp_path):
    """A dropped body must produce one typed diagnostic, never a hang or a score."""
    base = tmp_path / "scan"
    base.mkdir()
    with LocalLoopbackStub(fault_mode="drop_after_headers") as stub:
        started = time.monotonic()
        result = _scan(base, stub.base_url)
        elapsed = time.monotonic() - started
        assert stub.request_count == 1, "the upstream request never happened"
        assert [(row["method"], row["path"]) for row in stub.requests] == [("POST", "/v1/search")]

    assert elapsed < BOUNDED_SECONDS, f"the CLI hung for {elapsed:.1f}s on a dropped body"
    assert result.returncode == 0, support.stderr_text(result)
    payload = support.machine_stdout(result, context="thin_scan")
    assert payload["scored"] == 0
    assert payload["searches"] == 1

    answers = _answers(base)
    assert [answer["status"] for answer in answers] == ["insufficient_evidence"]
    assert answers[0]["problems"] == ["search_transport_error"]

    observation, = _observations(base)
    assert observation["actual"] == "provider_transport_error"
    assert observation["details_ref"].startswith("iqs:diagnostic/")
    diagnostic = _diagnostic(base, observation["details_ref"])
    assert diagnostic["observation"] == observation
    assert [cause["type"] for cause in diagnostic["chain"]][0] == "IncompleteRead"


# ---------------------------------------------------------------------------
# 2. Truncated body: Content-Length 4096, 15 bytes delivered
# ---------------------------------------------------------------------------

@pytest.mark.e2e_offline
def test_truncated_content_length_body_is_never_accepted_as_valid(tmp_path):
    """A body shorter than its own Content-Length is not a valid response."""
    base = tmp_path / "scan"
    base.mkdir()
    with LocalLoopbackStub(fault_mode="truncated_content_length") as stub:
        result = _scan(base, stub.base_url)
        assert stub.request_count == 1
        assert stub.requests[0]["method"] == "POST"

    assert result.returncode == 0, support.stderr_text(result)
    payload = support.machine_stdout(result, context="thin_scan")
    assert payload["scored"] == 0

    answers = _answers(base)
    assert [answer["status"] for answer in answers] == ["insufficient_evidence"]
    assert answers[0]["problems"] == ["search_transport_error"]
    # The fifteen delivered bytes ("{\"partial\": true") never become a record.
    assert not answers[0].get("evidence")
    assert "partial" not in json.dumps(answers)

    observation, = _observations(base)
    assert observation["actual"] == "provider_transport_error"
    diagnostic = _diagnostic(base, observation["details_ref"])
    assert [cause["type"] for cause in diagnostic["chain"]][0] == "IncompleteRead"


# ---------------------------------------------------------------------------
# 3. Over-limit payload against the configured body bound
# ---------------------------------------------------------------------------

@pytest.mark.e2e_offline
def test_over_limit_body_is_refused_from_its_declared_length(tmp_path):
    """The configured bound refuses the body unread, quickly, and never succeeds."""
    data = tmp_path / "data"
    data.mkdir()
    ui = support.write_ui_root(tmp_path / "ui")
    support.write_config(data, state_root=tmp_path / "state")
    env = support.clean_env(IQS_DASHBOARD_MAX_BODY_BYTES=str(BODY_LIMIT))

    with support.WorkbenchServer(data_root=data, ui_root=ui, env=env,
                                stderr_path=tmp_path / "server.err") as server:
        token = _csrf(server)
        started = time.monotonic()
        status, payload = _post(server.url, "/api/product/prepare/preview",
                                {"path": "x" * (BODY_LIMIT * 4)}, token)
        elapsed = time.monotonic() - started

        assert elapsed < BOUNDED_SECONDS, f"the listener blocked for {elapsed:.1f}s"
        assert status == 413
        assert payload["ok"] is False
        assert payload["error"]["code"] == "body_too_large"
        assert str(BODY_LIMIT) in payload["error"]["message"]
        assert payload["error"]["details"] == {}

        # The oversized body neither wedged nor half-applied the listener.
        healthy, _, _ = support.http_get(server.url + "api/product/status")
        assert healthy == 200


# ---------------------------------------------------------------------------
# 4. Malformed JSON from a 200 response
# ---------------------------------------------------------------------------

@pytest.mark.e2e_offline
def test_malformed_upstream_json_is_diagnosed_without_leaking_internals(tmp_path):
    """Invalid JSON is a typed refusal: no score, no traceback, no internal paths."""
    base = tmp_path / "scan"
    base.mkdir()
    with LocalLoopbackStub(fault_mode="malformed_json") as stub:
        result = _scan(base, stub.base_url)
        assert stub.request_count == 1

    assert result.returncode == 0, support.stderr_text(result)
    # Exactly one JSON line: the machine protocol survives the fault intact.
    payload = support.machine_stdout(result, context="thin_scan")
    assert payload["scored"] == 0
    assert payload["calls"] == 0

    answers = _answers(base)
    assert [answer["status"] for answer in answers] == ["insufficient_evidence"]
    assert answers[0]["problems"] == ["search_transport_error"]
    assert "truncated" not in json.dumps(answers)

    observation, = _observations(base)
    assert observation["actual"] == "provider_invalid_response"
    diagnostic = _diagnostic(base, observation["details_ref"])
    assert [cause["type"] for cause in diagnostic["chain"]][0] == "JSONDecodeError"

    stderr = support.stderr_text(result)
    assert "Traceback (most recent call last)" not in stderr
    assert "provider_transport.py" not in stderr
    assert "dashboard_" not in stderr


# ---------------------------------------------------------------------------
# 5. Single-record isolation while ingesting JSONL
# ---------------------------------------------------------------------------

@pytest.mark.e2e_offline
def test_jsonl_ingest_isolates_each_unusable_line_and_keeps_valid_records(tmp_path):
    """Blank, non-object and torn-final lines are skipped; every good row survives."""
    state_root = tmp_path / "state"
    state_root.mkdir()
    runs = tmp_path / "runs"
    lines = [
        json.dumps(_event(1)),
        "",
        json.dumps([_event(2)]),
        json.dumps(_event(3)),
        _duplicate_key_line(),
        json.dumps(_event(5)),
        '{"truncated": ',
    ]
    journal = state_root / "runtime-events.jsonl"
    journal.write_text("\n".join(lines), encoding="utf-8", newline="\n")
    assert not journal.read_text(encoding="utf-8").endswith("\n")

    result = _trace(state_root, runs)

    assert result.returncode == 0, support.stderr_text(result)
    events = support.machine_stdout(result, context="get-run-trace")["events"]
    assert [event["step_id"] for event in events] == [
        "p5d4.step/1", "p5d4.step/3", "p5d4.step/dup-last", "p5d4.step/5",
    ]
    # Seven physical lines, three unusable, four records: the counts match reality.
    assert len(lines) == 7
    assert len(events) == len(lines) - 3
    assert all(event["owner"] == "invest-quick-scan" for event in events)
    # A valid row after the corrupt ones still arrived: the batch was not aborted.
    assert events[-1]["step_id"] == "p5d4.step/5"
    assert not (runs / "dashboard-runtime" / "diagnostics").exists()
    # The repeated key collapses to its last value instead of aborting the batch;
    # this reader does not reject duplicates (recorded in the D4 report).
    assert [event["step_id"] for event in events].count("p5d4.step/dup-last") == 1
    assert "p5d4.step/dup-first" not in [event["step_id"] for event in events]


# ---------------------------------------------------------------------------
# 5b. Non-finite values cannot become a partial success
# ---------------------------------------------------------------------------

@pytest.mark.e2e_offline
def test_jsonl_nonfinite_values_refuse_the_batch_without_partial_output(tmp_path):
    """NaN and Infinity are refused, with one accurate diagnostic and no partial rows."""
    state_root = tmp_path / "state"
    state_root.mkdir()
    runs = tmp_path / "runs"
    lines = [
        json.dumps(_event(1)),
        _nonfinite_line("NaN"),
        _nonfinite_line("Infinity"),
        json.dumps(_event(4)),
    ]
    (state_root / "runtime-events.jsonl").write_text(
        "\n".join(lines) + "\n", encoding="utf-8", newline="\n")

    result = _trace(state_root, runs)

    assert result.returncode != 0
    assert support.stdout_text(result) == "", "a partial event list was published"
    diagnostics = sorted((runs / "dashboard-runtime" / "diagnostics").glob("*.jsonl"))
    assert len(diagnostics) == 1, "exactly one refusal concerns exactly one broken read"
    record = json.loads(diagnostics[0].read_text(encoding="utf-8"))
    assert record["observation"]["actual"] == "cli_unhandled_exception"
    assert [cause["type"] for cause in record["chain"]][0] == "ValueError"


# ---------------------------------------------------------------------------
# 6. A corrupt OPTIONAL diagnostic file never blocks the primary result
# ---------------------------------------------------------------------------

@pytest.mark.e2e_offline
def test_corrupt_optional_sidecar_does_not_block_the_primary_result(tmp_path):
    """The primary report is byte-identical with a corrupt or a valid sidecar."""
    runs = tmp_path / "runs"
    run_dir = runs / "case-01"
    _write_saved_run(run_dir)

    corrupt = tmp_path / "previous-check-corrupt.json"
    corrupt.write_text('{"ok": true, "usable": tr', encoding="utf-8", newline="\n")
    valid = tmp_path / "previous-check-valid.json"
    valid.write_text(json.dumps({"question_count": 1, "scored": 1, "ok": True, "usable": True}),
                     encoding="utf-8", newline="\n")
    corrupt_out = tmp_path / "corrupt-observations.jsonl"
    valid_out = tmp_path / "valid-observations.jsonl"

    corrupt_result = _check_run(run_dir, corrupt, runs, corrupt_out)
    valid_result = _check_run(run_dir, valid, runs, valid_out)

    assert corrupt_result.returncode == 0
    assert valid_result.returncode == 0
    corrupt_report = json.loads(support.stdout_text(corrupt_result))
    valid_report = json.loads(support.stdout_text(valid_result))
    assert corrupt_report == valid_report
    assert corrupt_report["ok"] is True
    assert corrupt_report["usable"] is True
    assert corrupt_report["scored"] == 1

    # The bad optional file is reported, and it published no observation at all.
    corrupt_stderr = support.stderr_text(corrupt_result)
    assert "feedback observation skipped" in corrupt_stderr
    assert "JSONDecodeError" in corrupt_stderr
    assert not corrupt_out.exists()
    # The healthy sidecar does publish, which proves the reporting path is live.
    row, = support.json_lines(valid_out.read_text(encoding="utf-8"))
    assert row["check_id"] == "coverage-claim"
    assert support.stderr_text(valid_result) == ""


# ---------------------------------------------------------------------------
# 7. The dashboard boundary: a configured upstream is never contacted
# ---------------------------------------------------------------------------

@pytest.mark.e2e_offline
def test_workbench_request_never_reaches_a_configured_upstream_stub(tmp_path):
    """A real product request is served, diagnosed on disk, and fetches no upstream.

    The dashboard has no upstream-fetch route: the only JSON HTTP client lives in
    ``providers/provider_transport.py`` and is reachable from the scan process. So
    the upstream stub is configured, listening, and provably never contacted, while
    the request itself still produces a typed diagnostic on disk.
    """
    data = tmp_path / "data"
    data.mkdir()
    ui = support.write_ui_root(tmp_path / "ui")

    with LocalLoopbackStub() as stub:
        routes = tmp_path / "routes.json"
        routes.write_text(json.dumps({
            "models": [{"id": "p5-d4", "model": "p5-d4",
                        "endpoint": stub.base_url + "/v1/model",
                        "api_key_env": SEARCH_KEY_ENV}],
            "search": [{"id": "p5-d4", "endpoint": stub.base_url + "/v1/search",
                        "api_key_env": SEARCH_KEY_ENV, "cost_micros": 0}],
        }), encoding="utf-8", newline="\n")
        support.write_config(data, state_root=tmp_path / "state",
                            model_policy_path=str(routes))

        with support.WorkbenchServer(data_root=data, ui_root=ui,
                                    stderr_path=tmp_path / "server.err") as server:
            token = _csrf(server)
            status, payload = _post(server.url, "/api/product/prepare/preview",
                                    {"questions": ["q-1"]}, token)
            assert status == 400
            assert payload["ok"] is False
            assert payload["error"]["code"] == "selection_invalid"
            failure = payload["error"]["details"]["failure_diagnostic"]
            assert failure["recorded"] is True
            reference = failure["details_ref"]
            assert reference.startswith("iqs:diagnostic/")

            # The refusal was persisted inside the server process, with its own code.
            persisted = (tmp_path / "state" / "diagnostics"
                         / (reference.rsplit("/", 1)[1] + ".jsonl"))
            assert persisted.is_file()
            record = json.loads(persisted.read_text(encoding="utf-8"))
            assert record["observation"]["owner"] == "invest-quick-scan"
            assert record["observation"]["actual"] == "selection_invalid"
            assert record["observation"]["refusal_code"] == "selection_invalid"

            # The server declares zero outbound work, and the stub agrees.
            doctor_status, _, doctor_body = support.http_get(server.url + "api/product/doctor")
            assert doctor_status == 200
            doctor = json.loads(doctor_body.decode("utf-8"))["data"]
            assert doctor["paid_connectivity_tested"] is False
            assert doctor["API_requests"] == 0
            assert doctor["network_calls"] == 0
            assert stub.request_count == 0

        assert stub.request_count == 0
