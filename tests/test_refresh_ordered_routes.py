"""Ordered model choices extend the original preview, not a new permission system."""
import copy
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'scripts'))
from test_refresh_contract import inputs, policy, preview

from iqs_scan.query import refresh_contract as refresh


def targets():
    return [dict(provider='mimo', model='mimo-v2.6-pro', route_id='route1',
                 provider_config_ref='primary', quota_group='group1'),
            dict(provider='mimo', model='mimo-v2.6-flash', route_id='route2',
                 provider_config_ref='secondary', quota_group='group2')]


def ordered_inputs():
    request, state = inputs()
    request['protocol'] = 'iqs.refresh_request/1.6.0'
    request['source_query']['schema_version'] = '2.6.0'
    state['ordered_route_targets'] = targets()
    return request, state


def test_ordered_routes_are_bound_to_original_preview_and_order():
    request, state = ordered_inputs()
    frozen = copy.deepcopy((request, state))
    result = preview(request, state)
    assert result['ordered_route_targets'] == targets()
    assert result['API_requests'] == 0 and not result['dispatch_started']
    refresh.validate_preview(result, request=request, owner_state=state)
    assert (request, state) == frozen
    changed = copy.deepcopy(state)
    changed['ordered_route_targets'][1]['route_id'] = 'other-account'
    with pytest.raises(ValueError):
        refresh.validate_preview(result, request=request, owner_state=changed)


def test_owner_routes_start_at_exact_primary_and_have_unique_accounts(tmp_path):
    value = policy(tmp_path)
    value.update(protocol='stockwiki.refresh_owner_policy/1.6.0', ordered_route_targets=targets())
    value['qa']['quote_schema_version'] = '1.6.0'
    assert refresh.validate_policy(value) == value
    for mutation in ('reverse', 'duplicate', 'alias', 'model', 'extra'):
        changed = copy.deepcopy(value)
        if mutation == 'reverse':
            changed['ordered_route_targets'].reverse()
        elif mutation == 'duplicate':
            changed['ordered_route_targets'].append(copy.deepcopy(targets()[0]))
        elif mutation == 'extra':
            changed['ordered_route_targets'][0]['confirmed'] = True
        else:
            changed['ordered_route_targets'][0][
                'provider_config_ref' if mutation == 'alias' else 'model'] = 'wrong'
        with pytest.raises(ValueError):
            refresh.validate_policy(changed)


def test_old_single_model_contract_does_not_gain_route_fallback():
    request, state = inputs()
    original = preview(request, state)
    assert 'ordered_route_targets' not in original
    state['ordered_route_targets'] = targets()
    with pytest.raises(ValueError):
        preview(request, state)


@pytest.mark.parametrize('fault', ['empty', 'duplicate_id', 'duplicate_target', 'invalid_value'])
def test_standalone_targets_validator_rejects_ambiguous_order(fault):
    selected = targets()
    if fault == 'empty': selected = []
    elif fault == 'duplicate_id': selected[1]['route_id'] = selected[0]['route_id']
    elif fault == 'duplicate_target': selected.append(dict(selected[0], route_id='route3'))
    else: selected[1]['quota_group'] = ''
    with pytest.raises(ValueError):
        refresh.validate_route_targets(selected)


def test_module_refresh_schema_accepts_successful_scan_cache_clock_fields():
    import json

    from jsonschema import Draft202012Validator, FormatChecker, ValidationError

    schema_path = Path(__file__).resolve().parents[1] / "schemas/quick_scan/module-refresh.schema.json"
    schema = json.loads(schema_path.read_text(encoding="utf-8"))
    validator = Draft202012Validator(schema, format_checker=FormatChecker())
    h = "a" * 64
    plan = {
        "protocol": "stockwiki.module_refresh_plan/1.0.0",
        "schema_version": "1.0.0",
        "subject_key": "ASJ_1@1",
        "identity_revision": 1,
        "perimeter_sha256": h,
        "decision_id": f"route_{h}",
        "anchor_version": 1,
        "manifest_raw_sha256": h,
        "module_package_id": "pkg_1",
        "module_release_id": "modrel_1",
        "module_locks": [
            {"module_id": "common", "version": "3.0.0", "artifact_ref": "a.json", "artifact_sha256": h}
        ],
        "aggregation_policy": "core-constructs-v1",
        "provider": "minimax",
        "model": "MiniMax-M3.1-Flash",
        "scope": "entity",
        "scope_id": "ENT_1",
        "information_cutoff": "2026-12-17",
        "cutoff_policy": "exact_period",
        "ttl_hours": 24,
        "cache_clock": "successful_scan",
        "now": "2026-12-17T19:30:00Z",
        "fields": [
            {
                "field_id": "IQS_01",
                "decision": "dispatch_new_work",
                "freshness_status": "absent",
                "reasons": ["field_missing"],
                "generation": 1,
                "logical_todo_key": "TODO_1",
                "reuse_observation_id": None,
                "request_identity_key": "RID_1",
                "cache_clock": "successful_scan",
                "cache_started_at": None,
                "cache_valid_until": None,
                "information_as_of": None,
            }
        ],
        "totals": {
            "fields": 1,
            "reuse": 0,
            "planned_dispatches": 1,
            "deferred_unknown": 0,
            "resume_existing_work": 0,
            "deferred_scope_unbound": 0,
        },
        "module_changes": {"entered": [], "exited": [], "retained": ["common"], "version_changed": []},
        "comparison": {
            "retained_question_ids": ["IQS_01"],
            "added_question_ids": [],
            "removed_question_ids": [],
            "meaning_changed_question_ids": [],
            "comparable_intersection": ["IQS_01"],
            "aggregation_rules_comparable": True,
            "same_question_basket": True,
            "old_scores_recomputed": False,
            "history_rewritten": False,
        },
        "dispatch_started": False,
        "model_API_requests": 0,
        "history_rewritten": False,
        "paid_execution_binding_required": "stockqa_q13_durable_reconciliation_and_generation_binding",
        "refresh_id": f"refresh_{h}",
        "reused_observations": {},
    }
    validator.validate(plan)
    bad = copy.deepcopy(plan)
    bad["cache_clock"] = "invalid_clock"
    with pytest.raises(ValidationError):
        validator.validate(bad)
