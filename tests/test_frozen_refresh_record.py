"""Offline public validation of historical originals without replaying the planner."""
import json
from pathlib import Path
import subprocess
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from iqs_scan.query import refresh_contract as refresh
from test_refresh_contract import inputs, preview
from test_refresh_ordered_routes import ordered_inputs


@pytest.mark.parametrize("version", ["1.0.0", "1.1.0", "1.6.0"])
def test_original_frozen_record_uses_its_own_dialect(version):
    request, state = ordered_inputs() if version == "1.6.0" else inputs()
    if version == "1.1.0":
        request["protocol"] = "iqs.refresh_request/1.1.0"
        request["source_query"]["schema_version"] = "2.6.0"
        state["quote"]["currency"] = "CNY"
    frozen = dict(request=request, preview=preview(request, state), owner_state=state)
    cli = Path(__file__).resolve().parents[1] / "scripts/refresh_contract_cli.py"
    command = [sys.executable, "-B", "-X", "utf8", str(cli),
               "--operation", "frozen-record", "--input", "-"]

    def invoke(value):
        run = subprocess.run(command, input=json.dumps(value).encode(),
                             capture_output=True, timeout=25, check=False)
        return run.returncode, json.loads(run.stdout)

    code, reply = invoke(frozen)
    assert code == 0 and reply["status"] == "validated"
    assert reply["input_sha256"] == refresh.digest(frozen)
    assert reply["result"] == {"request_protocol": request["protocol"]}
    assert reply["API_requests"] == reply["database_writes"] == 0
    assert reply["permission_authenticated"] is False
    assert frozen["preview"]["expires_at"] == "2026-10-10T12:13:00Z"

    code, reply = _run_inspection({**frozen, "now": "2026-10-12T12:13:00Z"})
    assert code == 0 and reply["result"]["preview"] == frozen["preview"]
    assert reply["result"]["expired"] is True

    frozen["owner_state"]["model"] = "another-model"
    code, reply = invoke(frozen)
    assert code == 2 and reply["error_code"] == "refresh_contract_rejected"


def test_frozen_check_does_not_call_the_current_planner(monkeypatch):
    request, state = inputs()
    frozen = dict(request=request, preview=preview(request, state), owner_state=state)

    def unexpected(*args, **kwargs):
        pytest.fail("paid historical read entered the current planner")

    monkeypatch.setattr(refresh, "create_preview", unexpected)
    assert refresh.validate_frozen_record(**frozen) == {"request_protocol": request["protocol"]}



def test_resealed_preview_from_another_dialect_is_rejected():
    request, state = inputs()
    mismatched = preview(request, state)
    mismatched["protocol"] = "stockwiki.refresh_preview/1.1.0"
    mismatched["preview_id"] = "rv1_" + refresh.digest(
        {key: value for key, value in mismatched.items() if key != "preview_id"}
    )
    with pytest.raises(ValueError, match="refresh_document_invalid"):
        refresh.validate_frozen_record(request=request, preview=mismatched, owner_state=state)


def _run_inspection(value, *, operation="inspect-preview", tmp_path=None):
    cli = Path(__file__).resolve().parents[1] / "scripts/refresh_contract_cli.py"
    raw = json.dumps(value, ensure_ascii=False).encode() if isinstance(value, dict) else value
    input_path = "-"
    if tmp_path is not None:
        input_path = str(tmp_path / "record.json")
        Path(input_path).write_bytes(raw)
    call = subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(cli),
         "--operation", operation, "--input", input_path],
        input=raw if tmp_path is None else None,
        capture_output=True, timeout=105, check=False,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    assert call.stdout, call.stderr.decode("utf8", errors="replace")
    return call.returncode, json.loads(call.stdout)


def _read_request(*, now="2026-10-12T12:13:00Z"):
    request, state = inputs()
    return dict(request=request, owner_state=state, preview=preview(request, state), now=now)


def _reseal(record):
    record["preview"]["preview_id"] = "rv1_" + refresh.digest(
        {key: value for key, value in record["preview"].items() if key != "preview_id"}
    )


def test_read_only_inspection_accepts_old_ready_preview_without_rewriting_it(tmp_path):
    record = _read_request()
    original_hash = refresh.digest(record["preview"])
    assert record["preview"]["requires_user_confirmation"] is True
    record["client_trace"] = {"version": 2, "label": "synthetic additive metadata"}

    for directory in (None, tmp_path):
        code, reply = _run_inspection(record, tmp_path=directory)
        assert code == 0 and reply["status"] == "validated"
        assert reply["input_sha256"] == refresh.digest(record)
        assert reply["result"] == {
            "preview": record["preview"],
            "age_seconds": 173400,
            "expired": True,
            "requires_user_confirmation": False,
        }
        assert refresh.digest(reply["result"]["preview"]) == original_hash
        assert reply["permission_authenticated"] is False
        assert reply["API_requests"] == reply["database_writes"] == 0
    assert json.loads((tmp_path / "record.json").read_bytes()) == record

    # StockWiki's still-lived confirmation caller uses the separate old operation.
    record.pop("client_trace")
    code, reply = _run_inspection(record, operation="validate-preview")
    assert code == 2 and reply["error_code"] == "refresh_contract_rejected"
    record["now"] = "2026-10-10T12:04:00Z"
    code, reply = _run_inspection(record, operation="validate-preview")
    assert code == 0 and reply["result"] == record["preview"]


def test_read_only_inspection_can_read_large_canonical_owner_records(tmp_path):
    record = _read_request()
    row = {
        **record["owner_state"]["items"][0],
        "decision": "resume_existing_work",
        "existing_work_status": "result_ready",
    }
    rows = [
        {**row, "question_id": f"archived_question_{i:05d}_" + "x" * 130}
        for i in range(14500)
    ]
    quote = {
        **record["owner_state"]["quote"],
        "max_cost_micros": 0,
        "max_http_requests": 0,
        "budget_available": False,
    }
    record["owner_state"].update(items=rows, quote=quote)
    record["preview"].update(
        items=rows, quote=quote, owner_state_sha256=refresh.digest(record["owner_state"])
    )
    _reseal(record)
    assert len(json.dumps(record["preview"], separators=(",", ":")).encode()) > 8 * 1024 * 1024
    code, reply = _run_inspection(record, tmp_path=tmp_path)
    assert code == 0
    assert reply["result"]["preview"] == record["preview"]
    assert reply["result"]["preview"]["quote"]["max_cost_micros"] == 0
    assert reply["API_requests"] == reply["database_writes"] == 0
    assert reply["permission_authenticated"] is False


@pytest.mark.parametrize("fault", ["owner_bytes", "projected_quote", "scope_binding", "clock", "duplicate_key", "duplicate_row"])
def test_read_only_inspection_does_not_accept_bad_originals(fault):
    record = _read_request()
    if fault == "owner_bytes":
        record["owner_state"]["model"] = "another-model"
    elif fault == "projected_quote":
        record["preview"]["quote"] = {**record["preview"]["quote"], "max_cost_micros": 1}
        _reseal(record)
    elif fault == "scope_binding":
        record["preview"]["scope_sha256"] = "f" * 64
        _reseal(record)
    elif fault == "clock":
        record["now"] = "2026-10-09T12:00:00Z"
    elif fault == "duplicate_row":
        state = record["owner_state"]
        duplicate = {**state["items"][0], "generation": 1.0}
        state["items"].append(duplicate)
        record["preview"].update(items=state["items"], owner_state_sha256=refresh.digest(state))
        _reseal(record)
    else:
        raw = json.dumps(record).encode()
        record = b'{"now":"2026-10-12T12:13:00Z",' + raw[1:]
    code, reply = _run_inspection(record)
    assert code == 2 and reply["error_code"] == "refresh_contract_rejected"
    assert reply["API_requests"] == reply["database_writes"] == 0
    assert reply["permission_authenticated"] is False


def test_read_only_inspection_does_not_need_the_current_planner(monkeypatch):
    record = _read_request(now="2026-10-10T12:03:09Z")

    def unexpected(*args, **kwargs):
        pytest.fail("frozen preview was replanned")

    monkeypatch.setattr(refresh, "create_preview", unexpected)
    result = refresh.inspect_preview(**record)
    assert result["preview"] == record["preview"]
    assert result["age_seconds"] == 9 and result["expired"] is False
