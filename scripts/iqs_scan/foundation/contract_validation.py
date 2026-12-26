"""Trusted semantic validators shared by quick-scan contract entry points.

JSON Schema validates shape.  These functions close relationships that JSON
Schema cannot express, such as an embedded security belonging to its parent
entity or a profile observation belonging to the profile entity.

This module owns the score-answer, work-item, observation, query, exchange and
metrics/rules contract families. The identity/listing family and the
analysis-subject family are owned by their own modules and are re-exported
here under their published names. Importing them through this facade still
loads every family schema this module owns, so family-scoped callers should
import the family owners directly.
"""
from __future__ import annotations

import hashlib
import json
import operator
from typing import Any, Iterable, Mapping

from jsonschema import Draft202012Validator, FormatChecker
from jsonschema import ValidationError as JsonSchemaValidationError
from referencing import Registry, Resource

from ._contract_shared import _validate_draft7
from ._schema_resources import _matches_identity_reference, read_schema_json
from .analysis_subject_contract import (
    analysis_subject_perimeter_sha256 as analysis_subject_perimeter_sha256,
)
from .analysis_subject_contract import (
    analysis_subject_perimeter_snapshot as analysis_subject_perimeter_snapshot,
)
from .analysis_subject_contract import (
    validate_analysis_subject as validate_analysis_subject,
)
from .analysis_subject_contract import (
    validate_analysis_subject_event as validate_analysis_subject_event,
)
from .analysis_subject_contract import (
    validate_analysis_subject_transition as validate_analysis_subject_transition,
)
from .exchange_contract import validate_package_integrity
from .identity_contract import (
    IDENTITY_COMPACT_WIRE_PROFILE_SCHEMA as IDENTITY_COMPACT_WIRE_PROFILE_SCHEMA,
)
from .identity_contract import (
    IDENTITY_SCHEMA as IDENTITY_SCHEMA,
)
from .identity_contract import (
    IDENTITY_WIRE_PROFILE_SCHEMA as IDENTITY_WIRE_PROFILE_SCHEMA,
)
from .identity_contract import (
    SOURCE_BINDING_SCHEMA as SOURCE_BINDING_SCHEMA,
)
from .identity_contract import (
    SOURCE_BINDING_V21_SCHEMA as SOURCE_BINDING_V21_SCHEMA,
)
from .identity_contract import (
    STOCKWIKI_G2B_COMPACT_WIRE_PROFILE as STOCKWIKI_G2B_COMPACT_WIRE_PROFILE,
)
from .identity_contract import (
    STOCKWIKI_G2B_WIRE_PROFILE as STOCKWIKI_G2B_WIRE_PROFILE,
)
from .identity_contract import (
    STOCKWIKI_G2B_WIRE_PROFILES as STOCKWIKI_G2B_WIRE_PROFILES,
)
from .identity_contract import (
    identity_cli_request_schema as identity_cli_request_schema,
)
from .identity_contract import (
    identity_schema_for_wire_profile as identity_schema_for_wire_profile,
)
from .identity_contract import (
    validate_entity as validate_entity,
)
from .identity_contract import (
    validate_entity_relationship as validate_entity_relationship,
)
from .identity_contract import (
    validate_identifier_claim_v21 as validate_identifier_claim_v21,
)
from .identity_contract import (
    validate_identity_event as validate_identity_event,
)
from .identity_contract import (
    validate_identity_transition as validate_identity_transition,
)
from .identity_contract import (
    validate_identity_v20_read as validate_identity_v20_read,
)
from .identity_contract import (
    validate_legacy_entity_read as validate_legacy_entity_read,
)
from .identity_contract import (
    validate_name_alias_claim_v21 as validate_name_alias_claim_v21,
)
from .identity_contract import (
    validate_universe_manifest as validate_universe_manifest,
)

API_PROTOCOL = "iqs.content-contract-api/1.0.0"
PUBLIC_API_EXPORTS = frozenset({
    "API_PROTOCOL", "PUBLIC_API_EXPORTS", "JsonSchemaValidationError",
    "validate_parsed_answer", "validate_entity", "identity_schema_for_wire_profile",
    "identity_cli_request_schema",
    "validate_analysis_subject", "validate_work_item",
})


SCORE_SCHEMA = read_schema_json("quick_scan/score.schema.json")
WORK_SCHEMA = read_schema_json("quick_scan/work.schema.json")
OBSERVATION_V2_SCHEMA = read_schema_json("observation-v2.schema.json")
METRIC_SCHEMA = read_schema_json("quick_scan/metric.schema.json")
RULE_SCHEMA = read_schema_json("quick_scan/rule.schema.json")
QUERY_SCHEMA = read_schema_json("quick_scan/query.schema.json")
EXCHANGE_SCHEMA = read_schema_json("quick_scan/exchange.schema.json")
OBSERVATION_SCHEMA = read_schema_json("observation.schema.json")
ANSWER_SCHEMA = read_schema_json("answer-content.schema.json")

REGISTRY: Registry[Any] = Registry[Any]().with_resources([
    ("urn:iqs:observation:1", Resource.from_contents(OBSERVATION_SCHEMA)),
    ("urn:iqs:answer-content:1", Resource.from_contents(ANSWER_SCHEMA)),
    ("urn:iqs:quick-scan:exchange:1", Resource.from_contents(EXCHANGE_SCHEMA)),
])


def _validate_202012(schema: dict, value: object) -> None:
    Draft202012Validator(
        schema, registry=REGISTRY, format_checker=FormatChecker()
    ).validate(value)


def validate_parsed_answer(
    value: dict, *, trusted_check_level_receipts: Mapping[str, dict] | None = None,
    expected_entity_id: str | None = None,
    expected_observation_id: str | None = None,
) -> None:
    """Validate score state and refuse self-awarded check levels."""
    _validate_draft7(SCORE_SCHEMA, value)
    level = value["check_level"]
    receipt = value.get("check_level_receipt_id")
    if level == "unverified_model_output":
        return
    trusted = trusted_check_level_receipts or {}
    record = trusted.get(receipt) if isinstance(trusted, Mapping) and isinstance(receipt, str) else None
    if not isinstance(record, dict):
        raise ValueError("check level is not backed by a trusted receipt record")
    required = {
        "receipt_id", "entity_id", "question_id", "observation_id",
        "authorized_check_level", "issuer", "status", "receipt_sha256",
    }
    if not required <= record.keys() or record["receipt_id"] != receipt:
        raise ValueError("check level receipt is incomplete or mis-keyed")
    if expected_entity_id is None or expected_observation_id is None:
        raise ValueError("verified check levels require expected entity and observation context")
    allowed_issuers = {
        "execution_verified": {"stockqa"},
        "screening_audited": {"iqs", "stockwiki"},
        "formal_research_accepted": {"stockwiki", "invest-core"},
    }
    if (record["status"] != "active"
            or record["entity_id"] != expected_entity_id
            or record["question_id"] != value["question_id"]
            or record["observation_id"] != expected_observation_id
            or record["authorized_check_level"] != level
            or record["issuer"] not in allowed_issuers[level]):
        raise ValueError("check level receipt does not authorize this answer")
    digest = record["receipt_sha256"]
    body = {key: item for key, item in record.items() if key != "receipt_sha256"}
    actual = hashlib.sha256(
        json.dumps(body, ensure_ascii=False, sort_keys=True,
                   separators=(",", ":"), allow_nan=False).encode("utf-8")
    ).hexdigest()
    if not isinstance(digest, str) or digest != actual:
        raise ValueError("check level receipt hash mismatch")


def validate_work_item(
    value: dict, *, scope_owner_entity_id: str | None = None
) -> None:
    """Historical v1 read path; never authorizes a new identity-bound dispatch."""
    if value.get("schema_version") == "2.0.0":
        raise ValueError("v2 work requires the identity-bound validator; legacy read rejected")
    _validate_work_item_common(value, scope_owner_entity_id=scope_owner_entity_id)


def _validate_work_item_common(value: dict, *, scope_owner_entity_id: str | None) -> None:
    _validate_draft7(WORK_SCHEMA, value)
    attempts = value.get("attempts", [])
    attempt_ids = [item["attempt_id"] for item in attempts]
    if len(set(attempt_ids)) != len(attempt_ids):
        raise ValueError("work item contains duplicate attempt_id values")
    if value.get("status") == "uncertain":
        uncertain_id = value.get("uncertain_attempt_id")
        if not isinstance(uncertain_id, str) or attempt_ids.count(uncertain_id) != 1:
            raise ValueError("uncertain_attempt_id must bind exactly one persisted attempt")
    scope = value["scope"]
    if scope == "entity":
        if value["scope_id"] != value["entity_id"]:
            raise ValueError("entity scope_id must equal entity_id")
    else:
        if scope_owner_entity_id is None:
            raise ValueError("security/segment scope requires authoritative owner lookup")
        if scope_owner_entity_id != value["entity_id"]:
            raise ValueError("scope belongs to another entity")


def _owner_context_v2(context: Mapping[str, object] | None) -> Mapping[str, Any]:
    """Check the shape of an owner-supplied identity projection, not its provenance."""
    if not isinstance(context, Mapping):
        raise ValueError("v2 work requires trusted identity owner context")
    required = {"entity_id", "identity_state", "identity_revision", "source_binding_version",
                "scan_eligibility", "active_source_binding_refs", "security_binding_refs",
                "segment_ids"}
    if not required <= context.keys():
        raise ValueError("trusted identity owner context is incomplete")
    state = context["identity_state"]
    eligible = context["scan_eligibility"]
    if (state, eligible) not in {("provisional", "eligible_provisional"),
                                 ("verified", "eligible_verified")}:
        raise ValueError("identity owner does not authorize dispatch")
    for field in ("identity_revision", "source_binding_version"):
        value = context[field]
        if isinstance(value, bool) or not isinstance(value, int) or value < 1:
            raise ValueError(f"invalid owner {field}")
    refs = context["active_source_binding_refs"]
    bindings = context["security_binding_refs"]
    segments = context["segment_ids"]
    if (not _matches_identity_reference("entity", context["entity_id"])
            or not isinstance(refs, list) or not refs
            or not all(_matches_identity_reference("binding", ref) for ref in refs)
            or refs != sorted(set(refs))
            or not isinstance(bindings, Mapping) or not bindings
            or not all(_matches_identity_reference("security", security_id)
                       and isinstance(ref, str) and ref in refs
                       for security_id, ref in bindings.items())
            or set(bindings.values()) != set(refs)
            or len(bindings) != len(set(bindings.values()))
            or not isinstance(segments, list)
            or not all(_matches_identity_reference("segment", segment_id) for segment_id in segments)):
        raise ValueError("trusted identity binding projection is invalid")
    if state == "provisional" and len(refs) != 1:
        raise ValueError("provisional identity must bind one source security")
    return context


def validate_work_item_v2(
    value: dict, *, trusted_identity_context: Mapping[str, object] | None
) -> None:
    """New-write gate: exact owner identity revision, binding set, scope and eligibility."""
    if value.get("schema_version") != "2.0.0":
        raise ValueError("v2 work requires schema_version 2.0.0")
    context = _owner_context_v2(trusted_identity_context)
    _validate_work_item_common(value, scope_owner_entity_id=context["entity_id"])
    for field in ("entity_id", "identity_state", "identity_revision", "source_binding_version"):
        if value[field] != context[field]:
            raise ValueError(f"work {field} differs from trusted identity owner")
    scope = value["scope"]
    if scope == "security":
        ref = context["security_binding_refs"].get(value["scope_id"])
        if ref is None:
            raise ValueError("security scope is absent from trusted identity owner")
        expected_refs = [ref]
    else:
        if scope == "segment" and value["scope_id"] not in context["segment_ids"]:
            raise ValueError("segment scope is absent from trusted identity owner")
        expected_refs = context["active_source_binding_refs"]
    if value["source_binding_refs"] != expected_refs:
        raise ValueError("work source bindings differ from trusted identity owner")


def validate_observation_identity_v2(
    observation: dict, work_item: dict, *,
    trusted_dispatch_identity_context: Mapping[str, object] | None,
    expected_observation_id: str | None,
) -> None:
    """Validate a persisted v2 envelope against its immutable dispatch snapshot.

    This checks self-consistent work/attempt lineage and identity, not independent
    search receipt or S05 answer-content/package proof. It does not authorize a
    current score. A late observation may remain valid history.
    """
    if observation.get("schema_version") != "2.0.0":
        raise ValueError("v2 identity observation requires schema_version 2.0.0")
    if expected_observation_id is None:
        raise ValueError("v2 identity observation requires an independently stored ID")
    _validate_202012(OBSERVATION_V2_SCHEMA, observation)
    validate_work_item_v2(work_item, trusted_identity_context=trusted_dispatch_identity_context)
    if observation["observation_id"] != expected_observation_id:
        raise ValueError("v2 observation differs from independently stored ID")
    body = {key: value for key, value in observation.items() if key != "observation_id"}
    actual_hash = hashlib.sha256(json.dumps(
        body, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")).hexdigest()
    if observation["observation_id"] != "obs_" + actual_hash:
        raise ValueError("v2 observation immutable hash mismatch")
    if work_item["status"] not in {"result_ready", "delivered"}:
        raise ValueError("v2 observation requires persisted result-ready or delivered work")
    payload_hash = hashlib.sha256(json.dumps(
        observation, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False
    ).encode("utf-8")).hexdigest()
    if (work_item.get("observation_ref") != observation["observation_id"]
            or work_item.get("observation_hash") != payload_hash
            or not work_item.get("request_cache_key")):
        raise ValueError("v2 observation does not match persisted work result")
    pairs = {
        "work_item_id": "work_item_id", "work_generation": "generation",
        "entity_id": "entity_id", "question_id": "question_id", "scope": "scope",
        "scope_id": "scope_id", "question_fingerprint": "question_fingerprint",
        "routing_fingerprint": "routing_fingerprint",
        "identity_state_at_answer": "identity_state",
        "identity_revision": "identity_revision", "source_binding_version": "source_binding_version",
        "source_binding_refs": "source_binding_refs",
    }
    for observation_field, work_field in pairs.items():
        if observation[observation_field] != work_item[work_field]:
            raise ValueError(f"v2 observation {observation_field} differs from dispatched work")
    if (observation["run_id"] not in work_item["run_ids"]
            or observation["scan_id"] not in work_item["scan_ids"]):
        raise ValueError("v2 observation run or scan was not attached to work")
    execution = observation["execution"]
    attempts = [item for item in work_item["attempts"]
                if item["attempt_id"] == execution["attempt_id"]]
    if len(attempts) != 1:
        raise ValueError("v2 observation execution attempt was not persisted on work")
    attempt = attempts[0]
    attempt_pairs = {
        "provider": "provider", "model_requested": "model_requested",
        "model_resolved": "model_resolved", "request_id": "request_id",
        "started_at": "started_at", "answered_at": "answered_at",
        "prompt_sha256": "prompt_hash",
    }
    if any(attempt.get(work_field) != execution[execution_field]
           for execution_field, work_field in attempt_pairs.items()):
        raise ValueError("v2 observation execution differs from persisted attempt")
    if observation["observed_at"] != execution["answered_at"]:
        raise ValueError("v2 observation time differs from persisted attempt")
    if observation["answer"]["status"] != work_item.get("response_status"):
        raise ValueError("v2 observation disposition differs from persisted work")
    if (observation["answer"]["status"] in {"scored", "answered"}
            and (execution["search_status"] != "executed"
                 or not execution["search_receipt_id"])):
        raise ValueError("v2 successful answer requires an executed search receipt reference")
    scope = observation["scope"]
    if scope == "entity" and (observation["security_id"] is not None
                              or observation["segment_id"] is not None):
        raise ValueError("v2 entity observation cannot claim a security or segment")
    if scope == "security" and (observation["security_id"] != observation["scope_id"]
                                or observation["segment_id"] is not None):
        raise ValueError("v2 security observation scope differs from security ID")
    if scope == "segment" and (observation["segment_id"] != observation["scope_id"]
                               or observation["security_id"] is not None):
        raise ValueError("v2 segment observation scope differs from segment ID")
    if observation["answer"]["question_id"] != observation["question_id"]:
        raise ValueError("v2 observation answer question differs from work")


def observation_identity_is_current(
    observation: dict, trusted_current_identity_context: Mapping[str, object] | None, *,
    trusted_dispatch_identity_context: Mapping[str, object] | None = None,
    persisted_work_item: dict | None = None,
    persisted_attempt: Mapping[str, object] | None = None,
    trusted_search_receipt: Mapping[str, object] | None = None,
    trusted_ingest_receipt: Mapping[str, object] | None = None,
    trusted_content_receipt: Mapping[str, object] | None = None,
    expected_observation_id: str | None = None,
) -> bool:
    """Fail-closed current-score gate over independent persisted lineage proofs.

    All trusted_* and persisted_* inputs must be fetched from their authoritative
    stores. An observation's own claimed IDs are never proof of those records.
    """
    if not isinstance(observation, dict) or observation.get("schema_version") != "2.0.0":
        return False
    if (not isinstance(persisted_work_item, dict) or persisted_attempt is None
            or trusted_search_receipt is None or trusted_ingest_receipt is None
            or trusted_content_receipt is None
            or trusted_dispatch_identity_context is None or expected_observation_id is None):
        return False
    try:
        validate_observation_identity_v2(
            observation, persisted_work_item,
            trusted_dispatch_identity_context=trusted_dispatch_identity_context,
            expected_observation_id=expected_observation_id,
        )
        context = _owner_context_v2(trusted_current_identity_context)
    except (ValueError, TypeError, KeyError, JsonSchemaValidationError):
        return False
    answer = observation["answer"]
    score = answer.get("score")
    if (persisted_work_item["status"] != "delivered"
            or answer["status"] != "scored" or answer["response_kind"] != "score"
            or isinstance(score, bool) or not isinstance(score, int) or not 1 <= score <= 10):
        return False
    execution = observation["execution"]
    if (not isinstance(persisted_attempt, Mapping)
            or persisted_attempt.get("status") != "completed"
            or persisted_attempt.get("work_item_id") != persisted_work_item["work_item_id"]
            or any(persisted_attempt.get(field) != execution[source] for field, source in {
                "attempt_id": "attempt_id", "provider": "provider",
                "model_requested": "model_requested", "model_resolved": "model_resolved",
                "request_id": "request_id", "started_at": "started_at",
                "answered_at": "answered_at", "prompt_hash": "prompt_sha256",
            }.items())):
        return False
    if (not isinstance(trusted_search_receipt, Mapping)
            or trusted_search_receipt.get("receipt_id") != execution["search_receipt_id"]
            or trusted_search_receipt.get("work_item_id") != persisted_work_item["work_item_id"]
            or trusted_search_receipt.get("attempt_id") != execution["attempt_id"]
            or trusted_search_receipt.get("request_id") != execution["request_id"]
            or trusted_search_receipt.get("search_status") != "executed"):
        return False
    if (not isinstance(trusted_ingest_receipt, Mapping)
            or trusted_ingest_receipt.get("consumer") != "stockwiki"
            or trusted_ingest_receipt.get("ack_status") != "accepted"
            or trusted_ingest_receipt.get("work_item_id") != persisted_work_item["work_item_id"]
            or trusted_ingest_receipt.get("observation_id") != observation["observation_id"]
            or trusted_ingest_receipt.get("observation_hash") != persisted_work_item["observation_hash"]):
        return False
    if (not isinstance(trusted_content_receipt, Mapping)
            or trusted_content_receipt.get("issuer") != "stockwiki"
            or trusted_content_receipt.get("status") != "validated"
            or trusted_content_receipt.get("validation_scope") != "frozen_package_and_answer_semantics"
            or trusted_content_receipt.get("schema_version") != "2.0.0"
            or trusted_content_receipt.get("observation_id") != observation["observation_id"]
            or trusted_content_receipt.get("observation_hash") != persisted_work_item["observation_hash"]
            or trusted_content_receipt.get("module_package_id") != observation["module_package_id"]
            or trusted_content_receipt.get("question_id") != observation["question_id"]):
        return False
    scope = observation.get("scope")
    if scope == "entity":
        if observation.get("scope_id") != context["entity_id"]:
            return False
        expected_refs = context["active_source_binding_refs"]
    elif scope == "security":
        security_id = observation.get("security_id")
        if security_id != observation.get("scope_id"):
            return False
        ref = context["security_binding_refs"].get(security_id)
        if ref is None:
            return False
        expected_refs = [ref]
    elif scope == "segment":
        if observation.get("segment_id") != observation.get("scope_id") or observation.get("scope_id") not in context["segment_ids"]:
            return False
        expected_refs = context["active_source_binding_refs"]
    else:
        return False
    pairs = {
        "entity_id": "entity_id", "identity_state_at_answer": "identity_state",
        "identity_revision": "identity_revision", "source_binding_version": "source_binding_version",
    }
    return (observation.get("source_binding_refs") == expected_refs
            and all(observation.get(field) == context[owner_field]
                    for field, owner_field in pairs.items()))


def validate_question_mapping(value: dict) -> None:
    _validate_draft7(METRIC_SCHEMA, value)


def validate_rule(value: dict) -> None:
    _validate_draft7(RULE_SCHEMA, value)


def _validate_score_ref(score_ref: dict) -> None:
    if score_ref["status"] == "scored":
        required = (
            "information_as_of", "observed_at", "observation_id",
            "model_resolved", "check_level",
        )
        if any(score_ref.get(field) is None for field in required):
            raise ValueError("scored result is missing lineage, model, level, or time")


def _validate_coverage(coverage: dict) -> None:
    requested = set(coverage["requested_field_ids"])
    covered = set(coverage["covered_field_ids"])
    missing = set(coverage["missing_field_ids"])
    if covered & missing:
        raise ValueError("covered and missing fields overlap")
    if covered | missing != requested:
        raise ValueError("coverage fields do not partition requested fields")
    if coverage["status"] == "complete" and missing:
        raise ValueError("complete coverage cannot have missing fields")
    if coverage["status"] == "not_covered" and covered:
        raise ValueError("not_covered cannot have covered fields")


def validate_query_response(value: dict) -> None:
    """Validate query response shape and cross-object consistency."""
    _validate_202012(QUERY_SCHEMA, value)
    if value.get("message_type") != "response":
        raise ValueError("expected a query response")
    operation = value["operation"]
    result = value["result"]
    coverage = result.get("coverage")
    if coverage is not None:
        _validate_coverage(coverage)
    if operation == "search":
        status, items = result["status"], result["items"]
        if status == "ok" and (not items or coverage["status"] != "complete"):
            raise ValueError("ok search requires non-empty items and complete coverage")
        for item in items:
            for score_ref in item["score_refs"]:
                _validate_score_ref(score_ref)
    elif operation == "get_profiles":
        profile_ids: set[str] = set()
        for profile in result["profiles"]:
            entity_id = profile["entity_id"]
            if entity_id in profile_ids:
                raise ValueError("duplicate profile entity")
            profile_ids.add(entity_id)
            for observation in profile["observations"]:
                if observation.get("entity_id") != entity_id:
                    raise ValueError("profile contains observation for another entity")


def validate_exchange_package(value: dict) -> None:
    _validate_202012(EXCHANGE_SCHEMA, value)
    if value.get("extensions"):
        raise ValueError("unregistered exchange extensions are forbidden")
    validate_package_integrity(value)


def assert_same_entity(*entity_ids: str) -> None:
    if not entity_ids or len(set(entity_ids)) != 1:
        raise ValueError("cross-object entity mismatch")


def converted_ordinary_share_price(price: float, adr_ratio: float | None) -> float:
    if isinstance(price, bool) or not isinstance(price, (int, float)) or price < 0:
        raise ValueError("price must be a non-negative number")
    if isinstance(adr_ratio, bool) or not isinstance(adr_ratio, (int, float)) or adr_ratio <= 0:
        raise ValueError("verified positive adr_ratio is required")
    return float(price) / float(adr_ratio)


def reconcile_answer_score(
    *, expected_question_id: str, actual_question_id: str,
    outer_score: object, inner_score: object,
) -> int:
    if expected_question_id != actual_question_id:
        raise ValueError("question_id mismatch")
    if (isinstance(outer_score, bool) or not isinstance(outer_score, int) or not 1 <= outer_score <= 10
            or isinstance(inner_score, bool) or not isinstance(inner_score, int) or not 1 <= inner_score <= 10):
        raise ValueError("score must be an integer from 1 to 10")
    if outer_score != inner_score:
        raise ValueError("outer and inner score mismatch")
    return inner_score


def coverage_rate(*, selected_count: int, valid_scored_count: int,
                  na_count: int, na_is_audited: bool) -> float:
    if any(isinstance(v, bool) or not isinstance(v, int) or v < 0
           for v in (selected_count, valid_scored_count, na_count)):
        raise ValueError("coverage counts must be non-negative integers")
    denominator = selected_count - na_count if na_is_audited else selected_count
    if denominator <= 0 or valid_scored_count > denominator:
        raise ValueError("invalid coverage denominator")
    return valid_scored_count / denominator


_OPS = {
    ">": operator.gt, ">=": operator.ge, "<": operator.lt,
    "<=": operator.le, "==": operator.eq, "!=": operator.ne,
}


def evaluate_rule(rule: dict, fields: Mapping[str, object]) -> str:
    """Evaluate a validated rule with fail/pass/unknown semantics."""
    validate_rule(rule)
    if "condition" in rule:
        condition = rule["condition"]
        value = fields.get(condition["field"])
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            return "unknown"
        return "pass" if _OPS[condition["op"]](value, condition["value"]) else "fail"
    if "not" in rule:
        value = evaluate_rule(rule["not"], fields)
        return {"pass": "fail", "fail": "pass", "unknown": "unknown"}[value]
    key = "all" if "all" in rule else "any"
    values = [evaluate_rule(child, fields) for child in rule[key]]
    if key == "all":
        return "fail" if "fail" in values else "unknown" if "unknown" in values else "pass"
    return "pass" if "pass" in values else "unknown" if "unknown" in values else "fail"


def evaluate_policy(root_rule: dict, fields: Mapping[str, object],
                    critical_gates: Iterable[dict] = ()) -> str:
    for gate in critical_gates:
        if evaluate_rule({"condition": gate}, fields) != "pass":
            return "fail"
    return evaluate_rule(root_rule, fields)


def metrics_comparable(left: dict, right: dict) -> bool:
    for item in (left, right):
        _validate_draft7(METRIC_SCHEMA, item)
    if left["metric_id"] != right["metric_id"] or left["unit"] != right["unit"]:
        return False
    if "non_comparable" in (left["comparability_scope"], right["comparability_scope"]):
        return False
    if "within_cohort_only" in (left["comparability_scope"], right["comparability_scope"]):
        return left["cohort"] == right["cohort"]
    return True


def diagnostic_decision(*, has_unanswered_risk: bool, evidence_status: str) -> str:
    if evidence_status not in {"not_applicable", "unknown", "valid"}:
        raise ValueError("invalid evidence status")
    if evidence_status == "not_applicable":
        return "skip_diagnostic"
    if evidence_status == "unknown":
        return "needs_verification"
    return "trigger_diagnostic" if has_unanswered_risk else "skip_diagnostic"
