"""Owner of the analysis-subject and reporting-scope contract family.

This family owns reporting-perimeter hashing and every validator that binds
an analysis subject, its scope kind and its append-only scope events to
trusted issuer registries. It reuses the frozen identity schema definitions
through the single schema reader and shares period parsing with the identity
family through the shared contract helpers; it never imports the identity
family module, the work-item family or the query stack.

JSON Schema validates shape.  These functions close relationships that JSON
Schema cannot express, such as a membership being effective at scope_as_of.
"""
from __future__ import annotations

from typing import Mapping

from .canonical_json import digest as canonical_digest

from ._contract_shared import (
    _listing_datetime,
    _validate_draft7,
    _validate_effective_interval,
)
from ._schema_resources import read_schema_json

API_PROTOCOL = "iqs.analysis-subject-contract-api/1.0.0"
PUBLIC_API_EXPORTS = frozenset({
    "API_PROTOCOL", "PUBLIC_API_EXPORTS",
    "analysis_subject_perimeter_sha256", "analysis_subject_perimeter_snapshot",
    "validate_analysis_subject", "validate_analysis_subject_event",
    "validate_analysis_subject_transition",
})

IDENTITY_SCHEMA = read_schema_json("quick_scan/identity.schema.json")


def analysis_subject_perimeter_snapshot(value: Mapping) -> dict:
    """Return the order-independent immutable fields covered by a perimeter receipt."""
    memberships = sorted(
        (dict(member) for member in value["memberships"]),
        key=lambda member: member["entity_id"],
    )
    return {
        "analysis_subject_id": value["analysis_subject_id"],
        "analysis_subject_revision": value["analysis_subject_revision"],
        "primary_issuer_id": value["primary_issuer_id"],
        "scope_kind": value["scope_kind"],
        "scope_as_of": value["scope_as_of"],
        "perimeter_coverage": value["perimeter_coverage"],
        "memberships": memberships,
    }


def analysis_subject_perimeter_sha256(value: Mapping) -> str:
    """Hash the exact reporting perimeter; display-name edits do not change it."""
    return canonical_digest(analysis_subject_perimeter_snapshot(value))


def _analysis_subject_receipt_key(value: Mapping) -> str:
    return f"{value['analysis_subject_id']}@{value['analysis_subject_revision']}"


def _require_trusted_reporting_perimeter(
    value: Mapping, receipts: Mapping[str, dict] | None,
) -> None:
    if not isinstance(receipts, Mapping):
        raise ValueError("consolidated subject lacks an exact trusted reporting-perimeter receipt")
    receipt = receipts.get(_analysis_subject_receipt_key(value))
    if (not isinstance(receipt, Mapping)
            or receipt.get("status") != "verified"
            or not isinstance(receipt.get("receipt_id"), str)
            or not receipt["receipt_id"].strip()
            or receipt.get("analysis_subject_id") != value["analysis_subject_id"]
            or receipt.get("analysis_subject_revision") != value["analysis_subject_revision"]
            or receipt.get("primary_issuer_id") != value["primary_issuer_id"]
            or not isinstance(receipt.get("evidence_ref"), str)
            or not receipt["evidence_ref"].startswith("https://")
            or receipt.get("perimeter_sha256") != analysis_subject_perimeter_sha256(value)):
        raise ValueError("consolidated subject lacks an exact trusted reporting-perimeter receipt")


def validate_analysis_subject(
    value: dict, *, trusted_issuer_states: Mapping[str, str] | None = None,
    trusted_listing_to_issuer: Mapping[str, str] | None = None,
    trusted_reporting_perimeter_receipts: Mapping[str, dict] | None = None,
) -> None:
    """Validate a subject against owner issuer/listing registries and a trusted perimeter receipt."""
    schema = {
        "$schema": "http://json-schema.org/draft-07/schema#",
        "definitions": IDENTITY_SCHEMA["definitions"],
        "$ref": "#/definitions/AnalysisSubjectV10",
    }
    _validate_draft7(schema, value)
    if not isinstance(trusted_issuer_states, Mapping):
        raise ValueError("analysis subject requires trusted issuer registry")
    memberships = value["memberships"]
    member_ids = [member["entity_id"] for member in memberships]
    if len(member_ids) != len(set(member_ids)):
        raise ValueError("duplicate issuer membership in analysis subject")
    primary = [m for m in memberships if m["role"] == "primary_issuer"]
    if len(primary) != 1 or primary[0]["entity_id"] != value["primary_issuer_id"]:
        raise ValueError("analysis subject must have exactly its declared primary issuer")
    primary_state = trusted_issuer_states.get(value["primary_issuer_id"])
    if primary_state not in {"provisional", "verified"}:
        raise ValueError("primary issuer is not in the trusted issuer registry")
    as_of = _listing_datetime(value["scope_as_of"])
    if as_of is None:
        raise ValueError("analysis subject scope_as_of must be a valid timestamp")
    has_provisional_member = primary_state == "provisional"
    for member in memberships:
        member_state = trusted_issuer_states.get(member["entity_id"])
        if member_state not in {"provisional", "verified"}:
            raise ValueError("analysis subject member is not in the trusted issuer registry")
        if member_state == "provisional":
            has_provisional_member = True
        _validate_effective_interval(member["valid_from"], member["valid_to"])
        start = _listing_datetime(member["valid_from"])
        end = _listing_datetime(member["valid_to"])
        if (start is not None and as_of < start) or (end is not None and as_of >= end):
            raise ValueError("analysis subject membership is not effective at scope_as_of")
    if value["scope_kind"] == "provisional_listing_scope":
        if primary_state != "provisional":
            raise ValueError("verified issuer cannot use provisional listing scope")
        if member_ids != [value["primary_issuer_id"]]:
            raise ValueError("provisional listing scope cannot include another issuer")
        if not isinstance(trusted_listing_to_issuer, Mapping):
            raise ValueError("provisional subject requires trusted issuer registry listing mapping")
        if trusted_listing_to_issuer.get(value["anchor_listing_id"]) != value["primary_issuer_id"]:
            raise ValueError("anchor listing does not belong to the provisional issuer")
    elif value["scope_kind"] == "standalone_issuer":
        if member_ids != [value["primary_issuer_id"]]:
            raise ValueError("standalone scope cannot include another issuer")
    elif value["scope_kind"] == "consolidated_reporting_group":
        subject_key = f"{value['analysis_subject_id']}@{value['analysis_subject_revision']}"
        if not has_provisional_member:
            _require_trusted_reporting_perimeter(value, trusted_reporting_perimeter_receipts)
        elif (isinstance(trusted_reporting_perimeter_receipts, Mapping)
              and subject_key in trusted_reporting_perimeter_receipts):
            _require_trusted_reporting_perimeter(value, trusted_reporting_perimeter_receipts)


def validate_analysis_subject_event(value: dict) -> None:
    """Validate an append-only reporting-scope event with a single revision step."""
    schema = {
        "$schema": "http://json-schema.org/draft-07/schema#",
        "definitions": IDENTITY_SCHEMA["definitions"],
        "$ref": "#/definitions/AnalysisSubjectEventV10",
    }
    _validate_draft7(schema, value)
    if value["to_revision"] != value["from_revision"] + 1:
        raise ValueError("analysis subject event must advance exactly one revision")
    if value["old_value"] == value["new_value"]:
        raise ValueError("no-op analysis subject event is not allowed")


def validate_analysis_subject_transition(
    value: dict, before_subject: dict, after_subject: dict, *,
    trusted_issuer_states: Mapping[str, str],
    trusted_listing_to_issuer: Mapping[str, str] | None = None,
    trusted_reporting_perimeter_receipts: Mapping[str, dict] | None = None,
) -> None:
    """Bind a subject event to exact immutable before/after scope snapshots."""
    validate_analysis_subject_event(value)
    if (before_subject.get("analysis_subject_id") != value["analysis_subject_id"]
            or after_subject.get("analysis_subject_id") != value["analysis_subject_id"]
            or before_subject.get("analysis_subject_revision") != value["from_revision"]
            or after_subject.get("analysis_subject_revision") != value["to_revision"]):
        raise ValueError("analysis subject transition snapshots do not match event revisions")

    validate_analysis_subject(
        before_subject, trusted_issuer_states=trusted_issuer_states,
        trusted_listing_to_issuer=trusted_listing_to_issuer,
        trusted_reporting_perimeter_receipts=trusted_reporting_perimeter_receipts,
    )
    validate_analysis_subject(
        after_subject, trusted_issuer_states=trusted_issuer_states,
        trusted_listing_to_issuer=trusted_listing_to_issuer,
        trusted_reporting_perimeter_receipts=trusted_reporting_perimeter_receipts,
    )
    before = {key: value for key, value in before_subject.items()
              if key != "analysis_subject_revision"}
    after = {key: value for key, value in after_subject.items()
             if key != "analysis_subject_revision"}
    changed = {key for key in before.keys() | after.keys() if before.get(key) != after.get(key)}
    event_type = value["event_type"]

    if event_type == "display_name_changed":
        if (before_subject["display_name"] != value["old_value"]
                or after_subject["display_name"] != value["new_value"]
                or changed != {"display_name"}):
            raise ValueError("display-name event does not explain the exact subject change")
        expected_affected = {before_subject["primary_issuer_id"]}
    elif event_type == "perimeter_changed":
        allowed = {"scope_as_of", "perimeter_coverage", "memberships"}
        if (not changed or not changed <= allowed
                or before_subject["primary_issuer_id"] != after_subject["primary_issuer_id"]
                or before_subject["scope_kind"] != after_subject["scope_kind"]
                or value["old_value"] != analysis_subject_perimeter_sha256(before_subject)
                or value["new_value"] != analysis_subject_perimeter_sha256(after_subject)):
            raise ValueError("perimeter event does not explain the exact subject change")
        expected_affected = _changed_membership_ids(before_subject, after_subject)
        if not expected_affected:
            expected_affected = {before_subject["primary_issuer_id"]}
    elif event_type == "primary_issuer_changed":
        old_primary = before_subject["primary_issuer_id"]
        new_primary = after_subject["primary_issuer_id"]
        changed_members = _changed_membership_ids(before_subject, after_subject)
        before_members = {m["entity_id"]: m for m in before_subject["memberships"]}
        after_members = {m["entity_id"]: m for m in after_subject["memberships"]}
        role_swap_only = changed_members == {old_primary, new_primary}
        for entity_id in (old_primary, new_primary):
            before_member = before_members.get(entity_id)
            after_member = after_members.get(entity_id)
            if before_member is None or after_member is None:
                role_swap_only = False
                break
            before_non_role = {k: v for k, v in before_member.items() if k != "role"}
            after_non_role = {k: v for k, v in after_member.items() if k != "role"}
            if before_non_role != after_non_role:
                role_swap_only = False
        if (old_primary == new_primary
                or value["old_value"] != old_primary
                or value["new_value"] != new_primary
                or not changed <= {"primary_issuer_id", "memberships"}
                or changed != {"primary_issuer_id", "memberships"}
                or not role_swap_only
                or before_members[old_primary]["role"] != "primary_issuer"
                or after_members[new_primary]["role"] != "primary_issuer"
                or after_members[old_primary]["role"] == "primary_issuer"
                or before_members[new_primary]["role"] == "primary_issuer"):
            raise ValueError("primary-issuer event does not explain the exact subject change")
        expected_affected = {old_primary, new_primary}
    elif event_type == "scope_kind_changed":
        if (before_subject["scope_kind"] == after_subject["scope_kind"]
                or value["old_value"] != before_subject["scope_kind"]
                or value["new_value"] != after_subject["scope_kind"]
                or not changed <= {"scope_kind", "memberships", "perimeter_coverage", "anchor_listing_id"}
                or "scope_kind" not in changed):
            raise ValueError("scope-kind event does not explain the exact subject change")
        expected_affected = _changed_membership_ids(before_subject, after_subject)
        if not expected_affected:
            expected_affected = {before_subject["primary_issuer_id"]}
    else:
        raise ValueError("unsupported analysis subject event type")

    if set(value["affected_entity_ids"]) != expected_affected:
        raise ValueError("analysis subject event affected entities do not match the exact scope change")


def _changed_membership_ids(before_subject: Mapping, after_subject: Mapping) -> set[str]:
    before = {member["entity_id"]: member for member in before_subject["memberships"]}
    after = {member["entity_id"]: member for member in after_subject["memberships"]}
    return {entity_id for entity_id in before.keys() | after.keys()
            if before.get(entity_id) != after.get(entity_id)}
