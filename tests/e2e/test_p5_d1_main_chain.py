"""P5-06 D1: real workbench HTTP main chain, exact wire protocol, 14 dynamic env vars.

Every assertion crosses a real process or socket boundary: the workbench runs as
its own ``iqs-workbench`` OS process on a real ``127.0.0.1`` listener, and each
official entrypoint runs as its own windowless subprocess. Nothing here patches
or imports the code under test into the pytest process.
"""
from __future__ import annotations

import json
import socket
import subprocess
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

import e2e_p5_support as support
import pytest

#: The fourteen ``IQS_*`` variables ``IQSSettings.from_env`` resolves dynamically.
DYNAMIC_ENV_VARS = (
    "IQS_WORKBENCH_PORT",
    "IQS_STOCKWIKI_ROOT",
    "IQS_STOCKQA_ROOT",
    "IQS_UI_ROOT",
    "IQS_VIEWER_ROOT",
    "IQS_MODULE_PACKAGE_ID",
    "IQS_EXECUTION_CALL_TIMEOUT_SECONDS",
    "IQS_RECORD_LOCK_TIMEOUT_SECONDS",
    "IQS_DASHBOARD_MAX_BODY_BYTES",
    "IQS_DASHBOARD_SETUP_UPLOAD_TIMEOUT_SECONDS",
    "IQS_DASHBOARD_SETUP_MAX_BYTES",
    "IQS_RUNTIME_LOG_MAX_BYTES",
    "IQS_RUNTIME_LOG_BACKUP_COUNT",
    "IQS_RUNTIME_LOG_LOCK_TIMEOUT_SECONDS",
)

PROFILE = {
    "company": "P5 Chain Co",
    "ticker": "P5C",
    "exchange": "NASDAQ",
    "as_of": "2026-12-01",
    "company_type": "operating",
    "stage": "scaling",
    "routing_confidence": "high",
    "routing_rationale": "p5 synthetic main chain",
    "industry_modules": ["auto"],
    "routing_sources": [{"url": "https://example.invalid/p5", "published_at": "2026-11-01"}],
}


def _port_is_free(port: int) -> bool:
    """Report whether the product could bind this port again.

    ``ThreadingHTTPServer`` sets ``allow_reuse_address``, so the probe must use
    ``SO_REUSEADDR`` too; otherwise POSIX keeps the port un-bindable while
    accepted connections drain through TIME_WAIT and the check would be wrong.
    """
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as probe:
        probe.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            probe.bind(("127.0.0.1", port))
        except OSError:
            return False
    return True


def _server_fixture(tmp_path: Path, *, port: object = 0):
    data = tmp_path / "data"
    data.mkdir()
    ui = support.write_ui_root(tmp_path / "ui")
    support.write_config(data, state_root=tmp_path / "state")
    return support.WorkbenchServer(
        data_root=data, ui_root=ui, port=port, stderr_path=tmp_path / "server.err",
    )


def _envelope(body: bytes) -> dict:
    payload = json.loads(body.decode("utf-8"))
    assert isinstance(payload, dict)
    return payload


@pytest.mark.e2e_offline
def test_default_workbench_port_is_8766_on_a_real_listener(tmp_path):
    """The documented default port must bind for real, not merely appear in help text."""
    assert _port_is_free(8766), "port 8766 must be available to prove the real default binding"
    data = tmp_path / "data"
    data.mkdir()
    ui = support.write_ui_root(tmp_path / "ui")
    support.write_config(data, state_root=tmp_path / "state")
    env = support.clean_env()
    env.pop("IQS_WORKBENCH_PORT", None)

    with support.WorkbenchServer(data_root=data, ui_root=ui, port=None,
                                 env=env, stderr_path=tmp_path / "server.err") as server:
        # port=None omits --port, so the CLI resolves its own default.
        assert server.ready is not None
        assert server.bound_port == 8766, server.ready
        assert server.url == "http://127.0.0.1:8766/"
        assert server.ready["model_calls"] == 0
        assert server.ready["network_calls"] == 0
        status, headers, body = support.http_get(server.url + "api/product/status")
        assert status == 200
        assert headers["Content-Type"] == "application/json; charset=utf-8"
        assert _envelope(body)["ok"] is True

    assert _port_is_free(8766), "the listener must release 8766 on shutdown"


@pytest.mark.e2e_offline
def test_exact_json_wire_protocol_success_error_and_read_only_guards(tmp_path):
    """The product envelope is exactly {ok:true,data,...} or {ok:false,error:{code,...}}."""
    with _server_fixture(tmp_path) as server:
        status, headers, body = support.http_get(server.url + "api/product/status")
        assert status == 200
        assert headers["Cache-Control"] == "no-store"
        assert headers["X-Content-Type-Options"] == "nosniff"
        success = _envelope(body)
        assert success["ok"] is True
        assert isinstance(success["data"], dict)
        assert success["data"]["api_version"] == "1.0.0"
        csrf = success["data"]["csrf_token"]
        assert isinstance(csrf, str) and len(csrf) >= 16
        assert "error" not in success

        # A typed domain refusal keeps the same envelope with a machine code.
        status, headers, body = support.http_get(server.url + "api/product/universe")
        assert status == 503
        refused = _envelope(body)
        assert refused["ok"] is False
        assert refused["error"]["code"] == "owner_not_configured"
        assert refused["error"]["details"]["missing"] == ["stockwiki_root"]
        assert "data" not in refused

        # Static UI keeps its own content type and no-store contract.
        status, headers, body = support.http_get(server.url)
        assert status == 200
        assert headers["Content-Type"] == "text/html; charset=utf-8"
        assert b"<html" in body

        # Unknown static paths are a plain 404, never a fabricated JSON success.
        status, headers, body = support.http_get(server.url + "definitely-missing.txt")
        assert status == 404
        assert body == b"Not found\n"

        # HEAD carries headers but no body.
        head_request = Request(server.url + "generated/snapshot.json", method="HEAD")
        with urlopen(head_request, timeout=20) as head_response:  # noqa: S310 - literal loopback
            assert int(head_response.status) == 200
            assert head_response.headers["Content-Type"] == "application/json; charset=utf-8"
            assert head_response.read() == b""

        # GET on the snapshot endpoint returns the exact workbench-snapshot protocol payload.
        status, headers, body = support.http_get(server.url + "generated/snapshot.json")
        assert status == 200
        snapshot = _envelope(body)
        assert snapshot["protocol"] == "iqs.workbench-snapshot/1.0.0"
        assert isinstance(snapshot["availability"], dict)
        assert isinstance(snapshot["warnings"], list)


@pytest.mark.e2e_offline
def test_write_routes_require_the_csrf_token_and_reject_path_traversal(tmp_path):
    """Writes are CSRF-gated; traversal and encoded separators never escape the UI root."""
    with _server_fixture(tmp_path) as server:
        payload = json.dumps({"profile": {"company": "P5 Co", "ticker": "P5"}}).encode("utf-8")
        status, _headers, body = support.http_post(server.url + "api/product/jobs/submit", payload)
        assert status == 403
        denied = _envelope(body)
        assert denied["ok"] is False
        assert denied["error"]["code"] == "csrf_required"

        status, _headers, body = support.http_get(server.url + "api/product/status")
        csrf = _envelope(body)["data"]["csrf_token"]
        token_payload = json.dumps({"profile": {"company": "P5 Co"}}).encode("utf-8")
        request = Request(
            server.url + "api/product/prepare/preview", data=token_payload, method="POST",
            headers={"Content-Type": "application/json", "X-IQS-CSRF": csrf},
        )
        try:
            with urlopen(request, timeout=30) as response:  # noqa: S310 - literal loopback
                status = response.status
                accepted = json.loads(response.read().decode("utf-8"))
        except HTTPError as error:
            status = error.code
            accepted = json.loads(error.read().decode("utf-8"))
        # The CSRF token was accepted: the server now answers with the product
        # envelope, either a typed preview or a typed domain refusal.
        assert status in (200, 400, 422), status
        assert isinstance(accepted, dict) and accepted.get("ok") in (True, False)
        if accepted["ok"]:
            assert isinstance(accepted["data"], dict)
        else:
            assert isinstance(accepted["error"]["code"], str) and accepted["error"]["code"]

        for traversal in ("../config/dashboard.local.json", "%2e%2e/%2e%2e/pyproject.toml",
                          "..%5c..%5cwindows%5cwin.ini", "generated/../api/product/status"):
            status, _headers, body = support.http_get(server.url + traversal)
            assert status in (404, 400), f"{traversal} -> {status}"
            assert b"pkg" not in body.lower()
            assert b"[project]" not in body


@pytest.mark.e2e_offline
def test_all_fourteen_dynamic_env_vars_change_real_observable_behaviour(tmp_path):
    """Each ``IQS_*`` variable must be read dynamically and produce a real effect."""
    # 1. IQS_WORKBENCH_PORT moves the real listener.
    data = tmp_path / "data-port"
    data.mkdir()
    ui = support.write_ui_root(tmp_path / "ui-port")
    support.write_config(data, state_root=tmp_path / "state-port")
    chosen = support.free_loopback_port()
    env = support.clean_env(IQS_WORKBENCH_PORT=str(chosen))
    with support.WorkbenchServer(data_root=data, ui_root=ui, port=None, env=env,
                                 stderr_path=tmp_path / "port.err") as server:
        assert server.bound_port == chosen

    # 2. IQS_UI_ROOT supplies the static root when --ui-root is absent.
    data_ui = tmp_path / "data-ui"
    data_ui.mkdir()
    ui_env_root = support.write_ui_root(tmp_path / "ui-env")
    support.write_config(data_ui, state_root=tmp_path / "state-ui")
    env_ui = support.clean_env(IQS_UI_ROOT=str(ui_env_root), IQS_WORKBENCH_PORT="0")
    plan = support.run_cli(
        "open_dashboard.py",
        args=["--data-root", data_ui, "--plan"],
        env=env_ui,
    )
    assert plan.returncode == 0, support.stderr_text(plan)
    planned = support.machine_stdout(plan, context="ui-root plan")
    assert Path(planned["ui_static_root"]) == (ui_env_root / "src" / "app").resolve()

    # 3. A rejected numeric variable stops the real CLI before it serves anything.
    greedy_runs = tmp_path / "greedy-feedback"
    greedy = support.run_cli(
        "open_dashboard.py",
        args=["--data-root", data_ui, "--ui-root", ui_env_root, "--plan"],
        env=support.clean_env(
            IQS_WORKBENCH_PORT="8_766", IQS_FEEDBACK_RUNS_ROOT=str(greedy_runs),
        ),
    )
    assert greedy.returncode == 2
    assert "IQS_WORKBENCH_PORT" in support.stderr_text(greedy)
    assert support.stdout_text(greedy) == ""
    assert (greedy_runs / "dashboard-runtime").is_dir()

    # 4. The remaining variables resolve through the real settings contract in a
    #    real interpreter, and every one is honoured (not silently ignored).
    probe = (
        "import json, sys;"
        "from iqs_scan.foundation.api import IQSSettings;"
        "settings = IQSSettings.from_env();"
        "print(json.dumps({"
        "'workbench_port': settings.workbench_port,"
        "'stockwiki_root': settings.stockwiki_root,"
        "'stockqa_root': settings.stockqa_root,"
        "'ui_root': settings.ui_root,"
        "'viewer_root': settings.viewer_root,"
        "'module_package_id': settings.module_package_id,"
        "'execution_call_timeout_seconds': settings.execution_call_timeout_seconds,"
        "'record_lock_timeout_seconds': settings.record_lock_timeout_seconds,"
        "'http_max_body_bytes': settings.http_max_body_bytes,"
        "'http_setup_upload_timeout_seconds': settings.http_setup_upload_timeout_seconds,"
        "'dashboard_setup_max_bytes': settings.dashboard_setup_max_bytes,"
        "'runtime_log_max_bytes': settings.runtime_log_max_bytes,"
        "'runtime_log_backup_count': settings.runtime_log_backup_count,"
        "'runtime_log_lock_timeout_seconds': settings.runtime_log_lock_timeout_seconds,"
        "}))"
    )
    overrides = {
        "IQS_WORKBENCH_PORT": "8891",
        "IQS_STOCKWIKI_ROOT": str(tmp_path / "wiki"),
        "IQS_STOCKQA_ROOT": str(tmp_path / "qa"),
        "IQS_UI_ROOT": str(tmp_path / "ui"),
        "IQS_VIEWER_ROOT": str(tmp_path / "viewer"),
        "IQS_MODULE_PACKAGE_ID": "pkg_" + "a" * 64,
        "IQS_EXECUTION_CALL_TIMEOUT_SECONDS": "12.5",
        "IQS_RECORD_LOCK_TIMEOUT_SECONDS": "2.5",
        "IQS_DASHBOARD_MAX_BODY_BYTES": "4096",
        "IQS_DASHBOARD_SETUP_UPLOAD_TIMEOUT_SECONDS": "3.5",
        "IQS_DASHBOARD_SETUP_MAX_BYTES": "2048",
        "IQS_RUNTIME_LOG_MAX_BYTES": "1024",
        "IQS_RUNTIME_LOG_BACKUP_COUNT": "3",
        "IQS_RUNTIME_LOG_LOCK_TIMEOUT_SECONDS": "6.5",
    }
    assert set(overrides) == set(DYNAMIC_ENV_VARS)
    resolved = support.run_cli(
        [support.sys.executable, "-B", "-X", "utf8", "-c", probe],
        env=support.clean_env(**overrides),
    )
    assert resolved.returncode == 0, support.stderr_text(resolved)
    values = json.loads(support.stdout_text(resolved))
    assert values["workbench_port"] == 8891
    assert values["stockwiki_root"] == str(tmp_path / "wiki")
    assert values["stockqa_root"] == str(tmp_path / "qa")
    assert values["viewer_root"] == str(tmp_path / "viewer")
    assert values["module_package_id"] == "pkg_" + "a" * 64
    assert values["execution_call_timeout_seconds"] == 12.5
    assert values["record_lock_timeout_seconds"] == 2.5
    assert values["http_max_body_bytes"] == 4096
    assert values["http_setup_upload_timeout_seconds"] == 3.5
    assert values["dashboard_setup_max_bytes"] == 2048
    assert values["runtime_log_max_bytes"] == 1024
    assert values["runtime_log_backup_count"] == 3
    assert values["runtime_log_lock_timeout_seconds"] == 6.5

    # 5. IQS_FEEDBACK_RUNS_ROOT relocates the rotating diagnostics for a real run.
    runs_root = tmp_path / "feedback"
    turned_away = support.run_cli(
        "scan_result_check.py",
        args=["--not-a-real-flag"],
        env=support.clean_env(IQS_FEEDBACK_RUNS_ROOT=str(runs_root)),
    )
    assert turned_away.returncode == 2
    journal = runs_root / "dashboard-runtime" / "runtime-failures.jsonl"
    assert journal.is_file(), sorted(p.name for p in runs_root.rglob("*"))
    rows = support.json_lines(journal.read_text(encoding="utf-8"))
    assert rows and any(row.get("owner") == "invest-quick-scan" for row in rows)


@pytest.mark.e2e_offline
def test_all_five_official_entrypoints_really_run_from_the_source_checkout(tmp_path):
    """Each ``[project.scripts]`` target executes for real and keeps stdout pure."""
    empty = tmp_path / "cwd"
    empty.mkdir()
    ui = support.write_ui_root(tmp_path / "ui")
    data = tmp_path / "data"
    data.mkdir()
    support.write_config(data, state_root=tmp_path / "state")
    env = support.clean_env()

    specifiers = support.entrypoint_specifiers()
    assert set(specifiers) == {
        "iqs-temporal-assess", "iqs-query", "iqs-snapshot", "iqs-thin-scan", "iqs-workbench",
    }
    executed: set[str] = set()

    observation = support.write_json(tmp_path / "observation.json", {
        "observation_id": "OBS_P5_D1", "entity_id": "ENT_P5_D1", "identity_revision": 1,
        "scope": "entity", "field_id": "iqs.field.IQS_01", "question_id": "IQS_01",
        "question_version": "1.0.0", "question_semantic_sha256": "a" * 64,
        "question_definition_sha256": "b" * 64, "module_package_id": "synthetic-package",
        "module_release_id": "synthetic-release", "template_version": "1.0.0",
        "information_cutoff": "2026-11-01", "observed_at": "2026-11-01T09:00:00Z",
        "event_invalidated_at": None,
        "execution": {"provider": "synthetic", "model_resolved": "synthetic"},
        "answer": {"status": "scored", "information_as_of": "2026-11-01", "evidence": []},
    })
    temporal = support.run_entrypoint(
        specifiers["iqs-temporal-assess"],
        args=["--input", observation, "--now", "2026-11-01T12:00:00Z"],
        env=env, cwd=empty,
    )
    assert temporal.returncode == 0, support.stderr_text(temporal)[-1500:]
    temporal_report = support.machine_stdout(temporal, context="iqs-temporal-assess")
    assert isinstance(temporal_report["decision"], str) and temporal_report["decision"]
    assert "clock_assessments" in temporal_report
    executed.add("iqs-temporal-assess")

    query = support.run_entrypoint(
        specifiers["iqs-query"],
        args=["--input", support.write_json(tmp_path / "query.json", {}),
              "--operation", "facts-capabilities"],
        env=env, cwd=empty,
    )
    assert query.returncode == 0, support.stderr_text(query)[-1500:]
    query_report = support.machine_stdout(query, context="iqs-query")
    assert isinstance(query_report, dict) and query_report
    executed.add("iqs-query")

    snapshot_path = tmp_path / "snapshot.json"
    snapshot = support.run_entrypoint(
        specifiers["iqs-snapshot"],
        args=["--plan", "--data-root", data, "--output", snapshot_path],
        env=env, cwd=empty,
    )
    assert snapshot.returncode == 0, support.stderr_text(snapshot)[-1500:]
    snapshot_report = support.machine_stdout(snapshot, context="iqs-snapshot")
    assert snapshot_report["reads_owner"] is False
    assert snapshot_report["writes"] is False
    executed.add("iqs-snapshot")

    questions = support.write_json(tmp_path / "questions.json", {
        "questions": [{"id": "IQS_01", "question": "What does the company do?", "core": True}],
    })
    thin_out = tmp_path / "thin-out"
    thin = support.run_entrypoint(
        specifiers["iqs-thin-scan"],
        args=["--dry-run", "--company", "P5 Co", "--out", thin_out, "--questions", questions],
        env=env, cwd=empty,
    )
    assert thin.returncode == 0, support.stderr_text(thin)[-1500:]
    thin_report = support.machine_stdout(thin, context="iqs-thin-scan")
    assert thin_report["company"] == "P5 Co"
    assert thin_report["questions"] == 1
    assert (thin_out / "answers.json").is_file()
    executed.add("iqs-thin-scan")

    workbench_plan = support.run_entrypoint(
        specifiers["iqs-workbench"],
        args=["--plan", "--ui-root", ui, "--data-root", data],
        env=env, cwd=empty,
    )
    assert workbench_plan.returncode == 0, support.stderr_text(workbench_plan)[-1500:]
    workbench_report = support.machine_stdout(workbench_plan, context="iqs-workbench")
    assert workbench_report["listener"] is False
    assert workbench_report["writes"] is False
    assert workbench_report["model_calls"] is False
    executed.add("iqs-workbench")

    assert executed == set(specifiers), f"entrypoints never executed: {set(specifiers) - executed}"

    # A real listener owned by the same entrypoint serves the chain afterwards.
    port = support.free_loopback_port()
    env_live = support.clean_env(IQS_WORKBENCH_PORT=str(port))
    with support.WorkbenchServer(data_root=data, ui_root=ui, port=None, env=env_live,
                                 stderr_path=tmp_path / "live.err") as server:
        assert server.bound_port == port
        status, _headers, body = support.http_get(server.url + "api/product/status")
        assert status == 200 and _envelope(body)["ok"] is True


@pytest.mark.e2e_offline
def test_question_bank_to_summary_to_answer_page_main_chain(tmp_path):
    """Assemble a real question bank, roll up a run, and render the answer page."""
    bank = tmp_path / "bank"
    profile = support.write_json(tmp_path / "profile.json", PROFILE)
    composed = support.run_cli(
        "compose_company_bank.py",
        args=["--profile", profile, "--out-dir", bank,
              "--now-utc", "2026-12-08T00:00:00Z", "--allow-coverage-gap"],
    )
    assert composed.returncode == 0, support.stderr_text(composed)[-2000:]
    report = support.machine_stdout(composed, context="compose_company_bank")
    assert report["status"] == "composed"
    assert report["questions"] == report["core"] + report["context"]
    assert report["questions"] > 0 and report["core"] > 0
    assert report["package_id"].startswith("pkg_")
    manifest_path = Path(report["manifest"])
    assert manifest_path.is_file()
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    question_ids = [question["id"] for question in manifest["questions"]]
    assert question_ids and len(set(question_ids)) == len(question_ids)

    # Observation rollup over a real run produced from the assembled bank.
    run_dir = tmp_path / "run"
    run_dir.mkdir()
    answers = [
        {"question_id": question_ids[0], "module_id": "common", "status": "scored",
         "score": 8, "evidence": [{"url": "https://example.invalid/a"}],
         "counterevidence": None},
        {"question_id": question_ids[1], "module_id": "common", "status": "insufficient_evidence",
         "score": None, "summary": "synthetic gap", "evidence": []},
    ]
    support.write_json(run_dir / "answers.json", {
        "company": "P5 Chain Co", "importable": True,
        "summary": {"method": "draft_unweighted_mean_of_scored_not_official",
                    "core_total": len(answers), "core_scored": 1, "core_mean": 8.0},
        "meta": {"calls": 2, "searches": 2, "cost_micros": 1400},
        "answers": answers,
    })
    summary = support.run_cli("scan_summary.py", args=["--run", run_dir, "--json"])
    assert summary.returncode == 0, support.stderr_text(summary)[-1500:]
    rolled = support.json_document_stdout(summary, context="scan_summary")
    assert rolled["questions"] == 2
    assert rolled["scored"] == 1
    assert rolled["coverage_pct"] == 50.0
    assert rolled["insufficient_reasons"]["synthetic gap"] == 1

    # Answer page renders the same question ids without mutating the export.
    export = tmp_path / "export"
    export.mkdir()
    run_export = support.write_json(export / "research-run.json", {
        "run_id": "P5_D1_RUN", "mode": "fixture",
        "slots": [
            {"question_id": question_ids[0],
             "answer": {"status": "scored", "summary": "Synthetic reference", "score": 8,
                        "evidence": [{"id": "E1", "url": "https://example.invalid/a",
                                      "title": "Filing <title>"}]}},
            {"question_id": question_ids[1],
             "answer": {"status": "insufficient_evidence", "score": None}},
        ],
    })
    observation = support.write_json(tmp_path / "recovery-observation.json", {
        "runtime_summary": {},
    })
    before = (run_export.read_bytes(), observation.read_bytes())
    page_path = tmp_path / "report" / "answers.html"
    page = support.run_cli(
        "run_answers_page.py",
        args=["--export", export, "--observation", observation, "--output", page_path],
    )
    assert page.returncode == 0, support.stderr_text(page)[-1500:]
    html = page_path.read_text(encoding="utf-8")
    assert question_ids[0] in html and question_ids[1] in html
    assert "Filing &lt;title&gt;" in html
    assert (run_export.read_bytes(), observation.read_bytes()) == before


ROUTING_PROGRAM = """
import json, sys
from pathlib import Path
from iqs_scan.questions import module_registry
from iqs_scan.questions import routing

root = Path(sys.argv[1])
package_id = json.loads(
    (root / "questions" / "releases" / "current.json").read_text(encoding="utf-8")
)["package_id"]
package, modules, release, _extra = module_registry.load_package(package_id, root=root)
closure = routing.resolve_module_dependency_closure(
    ["common", "operating", "auto"], modules
)
closure_repeat = routing.resolve_module_dependency_closure(
    ["common", "operating", "auto"], modules
)
refusals = {}
for label, value in (("zero", 0), ("bool", True), ("negative", -1)):
    try:
        routing.enforce_route_budget({"marker": label}, value)
    except ValueError as error:
        refusals[label] = str(error)
accepted = routing.enforce_route_budget({"marker": "ok"}, 24)

# Every frozen historical release must stay cold-readable, byte-stable and
# distinct from the current one; nothing may be mutated by reading it.
frozen = {}
for path in sorted((root / "questions" / "releases" / "packages").glob("pkg_*.json")):
    before = path.read_bytes()
    historical_package, historical_modules, historical_release, _ = (
        module_registry.load_package(path.stem, root=root)
    )
    after = path.read_bytes()
    frozen[path.stem] = {
        "package_id": historical_package["package_id"],
        "release_id": historical_release["release_id"],
        "modules": len(historical_modules),
        "question_floor": routing.minimum_question_count(historical_modules),
        "unchanged": before == after,
    }
print(json.dumps({
    "package_id": package["package_id"],
    "release_id": release["release_id"],
    "module_count": len(modules),
    "minimum": routing.minimum_question_count(modules),
    "closure": closure,
    "closure_stable": closure == closure_repeat,
    "refusals": refusals,
    "accepted": accepted,
    "authority_bytes": sorted(release)[:6],
    "frozen_count": len(frozen),
    "frozen": frozen,
    "current_in_frozen": package["package_id"] in frozen,
}))
"""


@pytest.mark.e2e_offline
def test_routing_dependency_closure_and_dispatch_budget_boundary(tmp_path):
    """The routing floor and dispatch budget stay enforced through real product code."""
    routing_run = support.run_cli(
        [support.sys.executable, "-B", "-X", "utf8", "-c", ROUTING_PROGRAM, str(support.ROOT)],
    )
    assert routing_run.returncode == 0, support.stderr_text(routing_run)[-2000:]
    facts = support.machine_stdout(routing_run, context="routing")
    assert facts["package_id"].startswith("pkg_")
    assert facts["module_count"] > 10
    assert facts["minimum"] == 24
    assert facts["closure"]["module_ids"] == ["common", "operating", "auto"]
    assert facts["closure"]["issues"] == []
    assert facts["closure_stable"] is True
    assert facts["accepted"] == 24
    assert set(facts["refusals"]) == {"zero", "bool", "negative"}
    for message in facts["refusals"].values():
        assert "max_questions must be a positive integer" in message

    # 铁律3: the frozen historical release list stays cold-readable and unmutated.
    assert facts["frozen_count"] >= 2, facts["frozen_count"]
    assert facts["current_in_frozen"] is True, facts["frozen"]
    for package_id, entry in facts["frozen"].items():
        assert entry["package_id"] == package_id
        assert entry["release_id"].startswith("modrel_")
        assert entry["modules"] > 0
        assert entry["question_floor"] >= 1
        assert entry["unchanged"] is True, f"reading a frozen release mutated it: {package_id}"
    assert facts["release_id"].startswith("modrel_")

    # The dispatch budget is really enforced by the composing CLI, and an
    # explicit small budget is honoured exactly while a large one is capped by
    # the released bank rather than padded.
    profile = support.write_json(tmp_path / "budget-profile.json", PROFILE)
    trimmed = support.run_cli(
        "compose_company_bank.py",
        args=["--profile", profile, "--out-dir", tmp_path / "budget-small",
              "--now-utc", "2026-12-08T00:00:00Z", "--allow-coverage-gap",
              "--max-questions", "5"],
    )
    assert trimmed.returncode == 0, support.stderr_text(trimmed)[-1500:]
    small = support.machine_stdout(trimmed, context="budget-small")
    assert small["status"] == "composed"
    assert small["questions"] == 5
    assert small["core"] == 5

    generous = support.run_cli(
        "compose_company_bank.py",
        args=["--profile", profile, "--out-dir", tmp_path / "budget-large",
              "--now-utc", "2026-12-08T00:00:00Z", "--allow-coverage-gap",
              "--max-questions", "1000"],
    )
    assert generous.returncode == 0, support.stderr_text(generous)[-1500:]
    large = support.machine_stdout(generous, context="budget-large")
    assert large["questions"] == large["core"] + large["context"]
    assert large["questions"] > small["questions"]
    assert large["core"] >= facts["minimum"]

    # A refused compose writes no manifest and reports the gap explicitly.
    gap = support.run_cli(
        "compose_company_bank.py",
        args=["--profile", support.write_json(tmp_path / "gap-profile.json", {
            "company": "P5 Gap Co", "ticker": "P5G", "exchange": "NASDAQ",
            "as_of": "2026-12-01", "company_type": "operating", "stage": "scaling",
            "routing_confidence": "high", "routing_rationale": "p5",
            "industry_modules": [], "routing_sources": [
                {"url": "https://example.invalid/p5", "published_at": "2026-11-01"},
            ],
        }), "--out-dir", tmp_path / "budget-gap",
              "--now-utc", "2026-12-08T00:00:00Z"],
    )
    assert gap.returncode == 2, support.stderr_text(gap)[-1200:]
    refused = support.machine_stdout(gap, context="budget-gap")
    assert refused["status"] == "rejected"
    assert refused["coverage_gaps"]
    assert not (tmp_path / "budget-gap" / "manifest.json").exists()


@pytest.mark.e2e_offline
def test_question_bank_dispatch_validates_identically_with_zero_network_and_writes(tmp_path):
    """The real dispatch contract validates a released bank with 0 requests and 0 writes."""
    bank = tmp_path / "bank-standard"
    profile = support.write_json(tmp_path / "dispatch-profile.json", PROFILE)
    composed = support.run_cli(
        "question_sets.py",
        args=["compose", "--profile", profile, "--mode", "quick",
              "--out-dir", bank, "--answer-format", "standard-1",
              "--now-utc", "2026-12-08T00:00:00Z"],
    )
    assert composed.returncode == 0, support.stderr_text(composed)[-2000:]
    composed_report = support.json_document_stdout(composed, context="compose standard-1")
    assert composed_report["question_count"] > 0
    manifest_path = bank / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    assert manifest["answer_format"] == "standard-1"
    question_ids = [question["id"] for question in manifest["questions"]]
    assert len(question_ids) == composed_report["question_count"]

    def dispatch(operation: str, payload) -> tuple[subprocess.CompletedProcess[bytes], dict]:
        request = support.write_json(tmp_path / f"dispatch-{operation}.json", payload)
        result = support.run_cli(
            "subject_dispatch_cli.py",
            args=["--operation", operation, "--input", request],
        )
        return result, support.machine_stdout(result, context=f"dispatch {operation}")

    questions_run, questions = dispatch("questions", {"manifest": manifest})
    assert questions_run.returncode == 0, support.stderr_text(questions_run)[-1500:]
    assert questions["protocol"] == "iqs.subject_dispatch_validation/1.0.0"
    assert questions["operation"] == "questions"
    assert questions["status"] == "validated"
    assert questions["API_requests"] == 0
    assert questions["database_writes"] == 0
    assert questions["identity_attested"] is False
    transport = questions["result"]
    assert transport["question_transport"] == "stockqa.identified_questions/1.0.0"
    delivered = [item["question_id"] for item in transport["questions"]]
    assert delivered == question_ids
    assert all(isinstance(item["text"], str) and item["text"] for item in transport["questions"])

    release_run, release = dispatch("release", {"manifest": manifest})
    assert release_run.returncode == 0, support.stderr_text(release_run)[-1500:]
    assert release["status"] == "validated"
    assert release["API_requests"] == 0
    assert release["database_writes"] == 0
    assert release["result"]["module_package_id"] == manifest["module_package_id"]
    assert release["result"]["release_id"] == manifest["module_release_id"]

    profile_run, execution_profile = dispatch(
        "execution-profile",
        {"manifest": manifest, "observation_schema_version": "1.2.0"},
    )
    assert profile_run.returncode == 0, support.stderr_text(profile_run)[-1500:]
    assert execution_profile["status"] == "validated"
    assert execution_profile["API_requests"] == 0
    assert execution_profile["database_writes"] == 0
    assert execution_profile["result"]["observation_schema_version"] == "1.2.0"

    # Negative control: the same bank compiled for the legacy format is refused,
    # so the standard-1 gate above is a real contract and not a free pass.
    legacy_bank = tmp_path / "bank-legacy"
    legacy = support.run_cli(
        "compose_company_bank.py",
        args=["--profile", profile, "--out-dir", legacy_bank,
              "--now-utc", "2026-12-08T00:00:00Z", "--allow-coverage-gap"],
    )
    assert legacy.returncode == 0, support.stderr_text(legacy)[-1500:]
    legacy_manifest = json.loads((legacy_bank / "manifest.json").read_text(encoding="utf-8"))
    assert legacy_manifest["answer_format"] != "standard-1"
    legacy_run, legacy_reply = dispatch("questions", {"manifest": legacy_manifest})
    assert legacy_run.returncode == 2
    assert legacy_reply["status"] == "rejected"
    assert legacy_reply["error_code"] == "subject_dispatch_contract_rejected"
    assert legacy_reply["API_requests"] == 0
    assert legacy_reply["database_writes"] == 0
