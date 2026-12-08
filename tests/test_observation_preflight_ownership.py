"""Exercise the historical preflight CLI through its actual process."""

import hashlib
import json
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
NO_STORAGE_HOST = """
import runpy
import sys

class BlockStorage:
    def find_spec(self, name, path=None, target=None):
        if name == "sqlite3" or name.startswith("src."):
            raise ImportError("old preflight crossed into storage: " + name)

sys.meta_path.insert(0, BlockStorage())
script, *arguments = sys.argv[1:]
from pathlib import Path
sys.path.insert(0, str(Path(script).parent))
sys.argv = [script, *arguments]
runpy.run_path(script, run_name="__main__")
"""


def _observation(version="1.2.0", search="provided", receipt=None):
    url = "https://fixture.example/issuer"
    return {
        "schema_version": version,
        "task_mode": "primary",
        "answer": {"status": "scored", "score": 7, "evidence": [
            {"url": url, "id": "src_" + hashlib.sha256(url.encode()).hexdigest()[:16]}
        ]},
        "execution": {"search_status": search, "prompt_sha256": "a"*64,
                      "request_payload_sha256": "b"*64, "search_receipt_id": receipt},
    }


def _native(tmp_path, observation, *options):
    source = tmp_path / "package.json"
    output = tmp_path / "result.json"
    source.write_text(json.dumps({"items": [{"observation": observation}]}), encoding="utf-8")
    command = ROOT / "scripts/observation_import_preflight.py"
    executed = subprocess.run(
        [sys.executable, "-I", "-B", "-X", "utf8", "-c", NO_STORAGE_HOST,
         str(command), str(source), "--json", str(output), *map(str, options)],
        cwd=tmp_path, text=True, encoding="utf-8", capture_output=True, timeout=20,
        env={**os.environ, "IQS_FEEDBACK_RUNS_ROOT": str(tmp_path / "runs"),
             "RESEARCH_FEEDBACK_OUT": str(tmp_path / "outbox.jsonl")},
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=False,
    )
    assert output.is_file(), executed.stderr
    return executed.returncode, json.loads(output.read_bytes())["results"][0]


def test_old_file_preflight_validates_provided_evidence_without_loading_storage(tmp_path):
    code, result = _native(tmp_path, _observation())
    assert code == 0 and result["result"] == "pass"


def test_other_wire_format_does_not_generate_unchecked_missing_receipt_claim(tmp_path):
    code, result = _native(tmp_path, _observation("1.1.0", "executed", "owner-opaque-reference"))
    assert code == 1
    assert result["problems"] == ["item[0]:schema_not_1_2_0"]


def test_preflight_substitutes_only_the_public_receipt_lookup_once():
    from iqs_scan.acceptance.observation_import_preflight import preflight

    seen = []
    first = "receipt-opaque-A"
    second = "receipt-opaque-B"

    def lookup(ids):
        seen.append(ids)
        return {first}

    packages = [
        ("first.json", {"items": [{"observation": _observation(search="executed", receipt=first)},
                                  {"observation": _observation(search="executed", receipt=second)}]}),
        ("second.json", {"items": [{"observation": _observation(search="executed", receipt=first)}]}),
    ]
    result, issue = preflight(packages, lookup)
    assert issue is None
    assert seen == [(first, second)]
    assert [entry["result"] for entry in result] == ["fail", "pass"]
    assert result[0]["problems"] == ["item[1]:search_receipt_not_found"]


def test_missing_owner_is_cold_replayable_and_does_not_claim_absent_receipt(tmp_path):
    code, result = _native(
        tmp_path, _observation(search="executed", receipt="owner-opaque-reference"),
        "--work", tmp_path / "owner-ledger", "--stockqa-inspect", tmp_path / "absent.exe",
    )
    assert code == 1
    assert result["problems"] == ["item[0]:search_receipt_lookup_unavailable"]
    assert not (tmp_path / "owner-ledger").exists()
    original, = [json.loads(line) for line in (tmp_path / "outbox.jsonl").read_text(encoding="utf-8").splitlines()]
    assert original["details_ref"] == result["details_ref"]

    recovered = subprocess.run(
        [sys.executable, "-B", "-X", "utf8", str(ROOT / "scripts/iqs_feedback_owner.py"), "get-diagnostic",
         original["details_ref"], "--state-root", str(tmp_path / "runs/dashboard-runtime")],
        cwd=tmp_path, capture_output=True, text=True, encoding="utf-8", timeout=20,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=False,
    )
    assert recovered.returncode == 0, recovered.stderr
    diagnostic = json.loads(recovered.stdout)["diagnostic"]
    assert diagnostic["observation"]["actual"] == "search_receipt_lookup_unavailable"
    assert any(item["type"] == "FileNotFoundError" for item in diagnostic["chain"])
