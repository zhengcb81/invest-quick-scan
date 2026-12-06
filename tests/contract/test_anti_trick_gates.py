"""S6 v2.0.0 strict static, manifest, CI-contract, and test-policy contract gates."""
from __future__ import annotations

import json
from pathlib import Path

from tools.anti_trick_gate_spec.ci_contract import check_ci_contract
from tools.anti_trick_gate_spec.evidence import (
    baseline,
    changed_inventory,
    compare,
    cycle_metrics_mismatch,
    renamed_waivers,
    slack,
    stale_sources,
    unregistered_sources,
    verify_manifest,
    zero_rule_violations,
)
from tools.anti_trick_gate_spec.static_scan import scan

ROOT = Path(__file__).resolve().parents[2]
SOURCES = ("scripts",)
MACHINE_ENTRYPOINTS = (
    "scripts/iqs_scan/tools/feedback_owner.py",
    "scripts/iqs_scan/workbench/dashboard_jobs.py",
    "scripts/iqs_scan/workbench/dashboard_service.py",
    "scripts/iqs_scan/workbench/open_dashboard.py",
)
BOOTSTRAP_FNS = ("run_cli_entrypoint",)
LOG_SINKS = ("record_operation_failure",)
ZERO_RULES = ("AT-11", "AT-13", "AT-14")


def inspect_sources():
    return scan(
        ROOT,
        SOURCES,
        pyproject=ROOT / "pyproject.toml",
        entry=MACHINE_ENTRYPOINTS,
        bootstrap_fns=BOOTSTRAP_FNS,
        log_sinks=LOG_SINKS,
        ruleset="2",
    )


def test_anti_trick_gate_spec_manifest_is_v2_verbatim():
    errors = verify_manifest(ROOT / "tools" / "anti_trick_gate_spec", expected_version="2.0.0")
    assert errors == ()


def test_anti_trick_baseline_covers_standalone_and_native_iqs_sources():
    result = inspect_sources()
    expected = {path.relative_to(ROOT).as_posix() for path in (ROOT / "scripts").rglob("*.py")}
    assert expected == set(result.files)
    assert result.internal_import_edges > 0
    assert result.cycle_metrics == {
        "scc_count": 0,
        "cycle_node_count": 0,
        "cycle_edge_count": 0,
    }

    saved = json.loads((ROOT / "tests/contract/ratchet_baseline.json").read_text(encoding="utf-8"))
    assert saved["schema"] == "s6-static-baseline/2"
    assert saved["spec_version"] == "2.0.0"

    current = baseline(result)
    assert not changed_inventory(result, saved, ROOT)
    assert not unregistered_sources(result, saved)
    assert not stale_sources(result, saved)
    assert not compare(current, saved)
    assert not slack(current, saved)
    assert cycle_metrics_mismatch(current, saved) is None
    assert not renamed_waivers(current, saved)
    assert not zero_rule_violations(result.findings, ZERO_RULES)


def test_ci_contract_and_test_policy_v2_are_valid():
    ci_cfg = json.loads((ROOT / "ci_contract.json").read_text(encoding="utf-8"))
    report = check_ci_contract(ROOT, ci_cfg)
    assert report["valid"] is True, report["errors"]

    policy = json.loads((ROOT / "tools/ci_test_policy.json").read_text(encoding="utf-8"))
    assert policy["schema"] == "s6-test-policy/2"
    assert set(policy["required_platforms"]) == {"linux", "windows"}
    assert policy["platforms"]["linux"]["max_runtime_skips"] == 0
    assert policy["platforms"]["windows"]["max_runtime_skips"] == 0
