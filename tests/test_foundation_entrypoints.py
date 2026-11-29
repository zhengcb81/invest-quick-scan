"""Run the foundation's public scalar operations in a truly pure host."""

import subprocess
import sys
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
PURE_HOST = """
import hashlib
import sys

sys.path.insert(0, sys.argv[1])

class Block:
    def find_spec(self, name, path=None, target=None):
        excluded = (
            "iqs_scan.workbench", "iqs_scan.execution", "iqs_scan.providers",
            "iqs_scan.experiments", "sqlite3", "jsonschema", "urllib.request",
            "requests", "httpx",
        )
        if any(name == prefix or name.startswith(prefix + ".") for prefix in excluded):
            raise ImportError("pure foundation unexpectedly imports " + name)

sys.meta_path.insert(0, Block())
from iqs_scan.foundation import api

wire = api.canonical_bytes({"名称": "示例", "amount": 42})
assert api.module_digest({"amount": 42, "名称": "示例"}) == hashlib.sha256(wire).hexdigest()
assert api.parse_utc("2026-01-01T00:00:00Z").year == 2026
assert api.unique_json_object([("amount", 42)]) == {"amount": 42}
try:
    api.unique_json_object([("amount", 42), ("amount", 7)])
except ValueError:
    pass
else:
    raise AssertionError("ambiguous canonical JSON accepted")
"""


def test_foundation_scalar_contract_runs_without_storage_schema_or_network(tmp_path):
    result = subprocess.run(
        [sys.executable, "-I", "-B", "-X", "utf8", "-c", PURE_HOST, str(ROOT / "scripts")],
        cwd=tmp_path, text=True, encoding="utf-8", capture_output=True, timeout=20,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=False,
    )
    assert result.returncode == 0, result.stderr
