"""Real standalone temporal assessment against fixed C04 public reference values."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / "tests" / "fixtures" / "legacy_c04_values.json"
PROGRAM = """
from importlib.util import find_spec
import json
from pathlib import Path
import sys

assert sys.flags.isolated and sys.flags.no_site
sys.path.insert(0, sys.argv[1])
assert find_spec("stockwiki") is None

from iqs_scan.foundation.work_contract import API_PROTOCOL
from iqs_scan.workbench.iqs_temporal_vendor import (
    assess_reuse, load_observation_clock_policies, resolve_policy,
)

fixture = json.loads(Path(sys.argv[2]).read_text(encoding="utf-8"))
family = sys.argv[3]
catalog, bindings = load_observation_clock_policies()
policy = catalog["IQS_01"]
binding = bindings[policy["question_id"]]
context_fields = (
    "entity_id", "identity_revision", "scope", "question_id", "question_semantic_sha256",
    "question_definition_sha256", "question_version", "module_package_id",
    "module_release_id", "template_version",
)
reason = {"fresh": "fresh_and_compatible", "stale": "ttl_expired",
          "event_invalidated": "event_invalidated", "missing_date": "information_date_missing"}
for case in fixture["cases"]:
    observation = {
        "observation_id": "OBS_C04_OFFLINE", "entity_id": "ENT_C04_OFFLINE",
        "identity_revision": 1, "scope": "entity", "field_id": policy["field_id"],
        "question_id": policy["question_id"], "question_version": "1.0.0",
        "question_semantic_sha256": "a" * 64, "question_definition_sha256": binding["definition_sha256"],
        "module_package_id": "fixture-package", "module_release_id": binding["module_release_id"],
        "template_version": "1.0.0", "information_cutoff": "2026-11-01",
        "observed_at": case["observed_at"], "event_invalidated_at": case["event_invalidated_at"],
        "execution": {"provider": "offline-fixture", "model_resolved": "offline-fixture"},
        "answer": {"status": "scored", "information_as_of": case["information_as_of"], "evidence": []},
    }
    context = {name: observation[name] for name in context_fields}
    context.update(scope_id=observation["entity_id"], provider="offline-fixture", model="offline-fixture",
                   minimum_check_level="unverified_model_output")
    ttl = case["ttl_hours"] if family.startswith("legacy-min-ttl") else 24
    selection = resolve_policy(family, ttl_hours=ttl)
    checked = assess_reuse(
        observation, {**policy, "policy_selection": selection},
        now_utc=case["now"], information_cutoff=observation["information_cutoff"], context=context,
    )
    original = checked["legacy_equivalent"]
    expected = case["freshness_status"]
    valid_until = case["valid_until"]
    if family.startswith("semantic-clocks") and ttl != case["ttl_hours"]:
        candidate_reference = case["candidate_comparator"]
        expected, valid_until = candidate_reference["freshness_status"], candidate_reference["valid_until"]
    assert original["valid_until"] == valid_until, case["name"]
    assert original["freshness_status"] == expected, case["name"]
    assert original["decision"] == ("reuse_candidate" if expected == "fresh" else "refresh_required")
    assert original["reasons"] == [reason[expected]]
    assert original["oracle"] == API_PROTOCOL
    assert checked["candidate_only"] is True and checked["production_ready"] is False
    assert checked["actual_source_dates"]["information_as_of"] == case["information_as_of"]
    assert checked["actual_source_dates"]["verified_at"] is None
    if family.startswith("legacy-min-ttl"):
        assert checked["decision"] == original["decision"]
        assert checked["reason_codes"] == original["reasons"]
assert not any(name == "stockwiki" or name.startswith("stockwiki.") for name in sys.modules)
"""


@pytest.mark.parametrize("family", ["legacy-min-ttl/1.0.0", "semantic-clocks/0.1.0-candidate"])
def test_temporal_policy_runs_in_an_isolated_interpreter_from_fixed_c04_values(tmp_path, family):
    environment = {key: value for key, value in os.environ.items()
                   if key.upper() in {"PATH", "SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "TEMP", "TMP"}}
    result = subprocess.run(
        [sys.executable, "-I", "-S", "-B", "-c", PROGRAM, str(ROOT / "scripts"), str(FIXTURE), family],
        cwd=tmp_path, env=environment, stdin=subprocess.DEVNULL, capture_output=True,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), timeout=15, check=False,
    )
    assert result.returncode == 0, result.stderr.decode("utf-8", errors="replace")
    assert result.stdout == result.stderr == b""
    assert not list(tmp_path.iterdir())
