"""Actual pytest shard execution must equal the complete discovered policy."""

import json
import os
import subprocess
import sys
from pathlib import Path

from tools.anti_trick_gate_spec.evidence import coverage
from tools.anti_trick_gate_spec.evidence import test_records as read_test_records


def test_real_shards_execute_the_complete_inventory_once(tmp_path):
    root = Path(__file__).resolve().parents[1]
    cases = tmp_path / "cases"
    cases.mkdir()
    (tmp_path / "pytest.ini").write_text(
        "[pytest]\nmarkers =\n    live: excluded from the offline inventory\n",
        encoding="utf-8",
    )
    (cases / "test_synthetic_inventory.py").write_text(
        "import pytest\n"
        "@pytest.mark.parametrize('value', range(24))\n"
        "def test_offline_state(value):\n"
        "    assert value >= 0\n"
        "@pytest.mark.live\n"
        "def test_live_item_is_excluded():\n"
        "    raise AssertionError('live test entered the offline shard')\n",
        encoding="utf-8",
    )
    environment = os.environ.copy()
    environment["PYTHONPATH"] = os.pathsep.join(
        part for part in (str(root), environment.get("PYTHONPATH")) if part
    )
    environment["PYTEST_DISABLE_PLUGIN_AUTOLOAD"] = "1"
    revision = "a" * 40

    def execute(name, *options):
        path = tmp_path / (name + ".json")
        result = subprocess.run(
            [
                sys.executable, "-B", "-m", "pytest",
                "cases", "--strict-markers", "-m", "not live",
                "-p", "no:cacheprovider", "-p", "tools.anti_trick_gate_spec.pytest_probe",
                "--s6-revision", revision, "--s6-evidence", str(path), *options,
            ],
            cwd=tmp_path, env=environment, capture_output=True, encoding="utf-8",
            stdin=subprocess.DEVNULL, timeout=20, check=False,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        assert result.returncode == 0, result.stdout + result.stderr
        return json.loads(path.read_text(encoding="utf-8"))

    inventory = execute("all", "--collect-only")
    shards = [
        execute(
            "shard-" + str(index), "-p", "tools.ci_test_shards",
            "--iqs-shard-index", str(index), "--iqs-shard-count", "3",
        )
        for index in range(3)
    ]
    assert all(shard["node_ids"] for shard in shards)
    identifiers = [node for shard in shards for node in shard["node_ids"]]
    assert len(identifiers) == len(set(identifiers)) == 24

    platform = inventory["platform"]
    policy = {
        "schema": "s6-test-policy/1",
        "platforms": {platform: {"roots": ["cases"], "markexpr": "not live"}},
    }
    expected, actual = read_test_records(revision, [inventory, *shards], policy)
    assert not coverage(expected, actual, required=[platform])
    expected, actual = read_test_records(revision, [inventory, *shards[:-1]], policy)
    assert coverage(expected, actual, required=[platform])
