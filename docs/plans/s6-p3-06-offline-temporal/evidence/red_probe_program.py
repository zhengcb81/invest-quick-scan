"""P3-06A Phase-1 probe: the ACTUAL assess.py path in a hermetic interpreter.

Same program is used for RED (baseline: no install entry) and GREEN (after
this card: clean wheel install). Refuses neighbor-repo modules and runs one
real assessment from the packaged resources; exit 0 + quiet = pass.
"""
import json
import sys

assert sys.flags.isolated, "probe requires -I (isolated from env and user site)"
from pathlib import Path
script_root = str(Path(__file__).resolve().parents[3])
assert not any(Path(entry).resolve().is_relative_to(Path(script_root)) for entry in sys.path), \
    "repo root must not be on sys.path"

from importlib.util import find_spec

banned = [name for name in ("stockwiki", "stockqa", "company_agent", "agent_runtime") if find_spec(name) is not None]
assert not banned, f"neighbor modules importable: {banned}"

from iqs_scan.foundation.api import API_PROTOCOL, WORK_CONTRACT_PROTOCOL, freshness_status, ttl_valid_until
from iqs_scan.workbench.iqs_temporal_vendor import (
    PROTOCOL, assess_reuse, load_observation_clock_policies, resolve_policy,
)

catalog, bindings = load_observation_clock_policies()
assert catalog and bindings, "packaged resources unreadable"
policy = catalog["IQS_01"]
binding = bindings[policy["question_id"]]

context_fields = (
    "entity_id", "identity_revision", "scope", "question_id", "question_semantic_sha256",
    "question_definition_sha256", "question_version", "module_package_id",
    "module_release_id", "template_version",
)

observation = {
    "observation_id": "OBS_P3_06A_PROBE", "entity_id": "ENT_P3_06A_PROBE",
    "identity_revision": 1, "scope": "entity", "field_id": policy["field_id"],
    "question_id": policy["question_id"], "question_version": "1.0.0",
    "question_semantic_sha256": "a" * 64, "question_definition_sha256": binding["definition_sha256"],
    "module_package_id": "probe-package", "module_release_id": binding["module_release_id"],
    "template_version": "1.0.0", "information_cutoff": "2026-11-01",
    "observed_at": "2026-10-31T11:00:00Z", "event_invalidated_at": None,
    "execution": {"provider": "offline-probe", "model_resolved": "offline-probe"},
    "answer": {"status": "scored", "information_as_of": "2026-10-31", "evidence": []},
}
context = {name: observation[name] for name in context_fields}
context.update(scope_id=observation["entity_id"], provider="offline-probe",
               model="offline-probe", minimum_check_level="unverified_model_output")

result = assess_reuse(
    observation, {**policy, "policy_selection": resolve_policy("legacy-min-ttl/1.0.0", ttl_hours=24)},
    now_utc="2026-10-31T23:00:00Z", information_cutoff=observation["information_cutoff"],
    context=context,
)
legacy = result["legacy_equivalent"]
assert legacy["freshness_status"] == "fresh", legacy
assert legacy["decision"] == "reuse_candidate", legacy
assert legacy["oracle"] == WORK_CONTRACT_PROTOCOL, legacy
assert API_PROTOCOL and PROTOCOL and ttl_valid_until
assert freshness_status({"information_as_of": "2026-10-31", "valid_until": "2026-11-02T00:00:00Z",
                         "event_invalidated_at": None}, "2026-11-01T00:00:00Z") == "fresh"
banned_loaded = [name for name in sys.modules if name == "stockwiki" or name.startswith(("stockwiki.", "stockqa.", "company_agent.", "agent_runtime."))]
assert not banned_loaded, f"neighbor modules loaded: {banned_loaded}"
result["probe"] = "p3-06a-offline-assess-path-ok"
json.dump(result, sys.stdout, ensure_ascii=False, sort_keys=True, default=str)
