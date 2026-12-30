"""Versioned pure preview contract. Content integrity never grants permission.

Query v2 and legacy refresh remain unchanged. The owner independently supplies
the current W15 plan, membership, policy and original QA budget quote. This
module has no databases, authentication, queue, model client or HTTP execution.
"""


import copy
from pathlib import Path
from typing import Any

from jsonschema import Draft202012Validator, FormatChecker, ValidationError, validators
from referencing import Registry, Resource

from iqs_scan.foundation import api as module_contract
from iqs_scan.foundation.api import read_bundled_schema

from . import query_contract as query
from . import query_vendor_contract
from .query_vendor_contract import profile_query_schema as vendor_profile_query_schema

API_PROTOCOL = "iqs.refresh-preview-api/1.0.0"
PUBLIC_API_EXPORTS = frozenset({
    "API_PROTOCOL", "PUBLIC_API_EXPORTS", "validate_route_targets",
    "MAX_BYTES", "create_preview", "digest", "validate_policy",
    "validate_preview", "validate_request", "validate_frozen_record", "inspect_preview",
})

SCHEMA = read_bundled_schema("quick_scan/refresh-v1.schema.json")
CURRENCY_SCHEMA = read_bundled_schema("quick_scan/refresh-v1.1.schema.json")
CONTROL_SCHEMA = read_bundled_schema("quick_scan/refresh-v1.2.schema.json")
TARGET_SCHEMA = read_bundled_schema("quick_scan/refresh-v1.3.schema.json")
EXPOSURE_SCHEMA = read_bundled_schema("quick_scan/refresh-v1.4.schema.json")
PROFILE_EXPOSURE_SCHEMA = read_bundled_schema("quick_scan/refresh-v1.5.schema.json")
ORDERED_SCHEMA = read_bundled_schema("quick_scan/refresh-v1.6.schema.json")
REGISTRY: Registry[Any] = Registry[Any]().with_resources(
    [
        (s["$id"], Resource.from_contents(s))
        for s in (
            SCHEMA,
            CURRENCY_SCHEMA,
            CONTROL_SCHEMA,
            TARGET_SCHEMA,
            EXPOSURE_SCHEMA,
            PROFILE_EXPOSURE_SCHEMA,
            ORDERED_SCHEMA,
            query.profile_query_schema(),
            vendor_profile_query_schema(),
        )
    ]
)
MAX_BYTES = None
DISPATCH = {"dispatch_new_work", "dispatch_new_generation", "resume_existing_work"}
HELD = {"deferred_unknown", "deferred_scope_unbound", "manual_refresh_required"}


def paid_work_count(items):
    # An already durable answer only needs delivery. This does not decide
    # retries: uncertain attempts remain governed by the original executor.
    return sum(
        i["decision"] in DISPATCH
        and not (
            i["decision"] == "resume_existing_work" and i["existing_work_status"] == "result_ready"
        )
        for i in items
    )


def digest(value):
    return module_contract.module_digest(value)


_SCHEMAS_BY_DIALECT = {
    "1.0.0": SCHEMA,
    "1.1.0": CURRENCY_SCHEMA,
    "1.2.0": CONTROL_SCHEMA,
    "1.3.0": TARGET_SCHEMA,
    "1.4.0": EXPOSURE_SCHEMA,
    "1.5.0": PROFILE_EXPOSURE_SCHEMA,
    "1.6.0": ORDERED_SCHEMA,
}


def _json_value_key(value):
    """Hashable JSON equality, keeping booleans distinct from numbers."""
    if isinstance(value, dict):
        return dict, frozenset((key, _json_value_key(child)) for key, child in value.items())
    if isinstance(value, list):
        return list, tuple(_json_value_key(child) for child in value)
    if isinstance(value, bool):
        return bool, value
    return value


def _check_unique_items(validator, enabled, values, schema):
    if enabled and validator.is_type(values, "array"):
        keys = set()
        for value in values:
            key = _json_value_key(value)
            if key in keys:
                yield ValidationError("array items must be unique")
                return
            keys.add(key)


# The general JSON Schema validator compares rows of objects pairwise.
# Archived owner records may have thousands of structured rows.
_InspectionValidator = validators.extend(
    Draft202012Validator, {"uniqueItems": _check_unique_items}
)


_SHAPE_VALIDATOR_CACHE: dict[tuple[str, str, bool], Draft202012Validator] = {}
_ORDERED_TARGETS_VALIDATOR = Draft202012Validator(
    {"$ref": ORDERED_SCHEMA["$id"] + "#/$defs/OrderedRouteTargets"},
    registry=REGISTRY,
    format_checker=FormatChecker(),
)


def _shape(value, kind, *, request_protocol=None, max_bytes=MAX_BYTES):
    protocol = request_protocol
    if protocol is None and isinstance(value, dict):
        protocol = value.get("protocol")
    schema = _SCHEMAS_BY_DIALECT.get(
        protocol.rsplit("/", 1)[-1] if isinstance(protocol, str) else "",
        SCHEMA,
    )
    try:
        if max_bytes is not None and len(module_contract.canonical_bytes(value)) > max_bytes:
            raise ValueError("refresh_input_too_large")
        use_inspection = max_bytes is None
        cache_key = (schema["$id"], kind, use_inspection)
        compiled = _SHAPE_VALIDATOR_CACHE.get(cache_key)
        if compiled is None:
            validator_cls = _InspectionValidator if use_inspection else Draft202012Validator
            compiled = validator_cls(
                {"$ref": schema["$id"] + "#/$defs/" + kind},
                registry=REGISTRY,
                format_checker=FormatChecker(),
            )
            _SHAPE_VALIDATOR_CACHE[cache_key] = compiled
        compiled.validate(value)
    except (ValidationError, TypeError, ValueError, RecursionError) as error:
        raise ValueError("refresh_document_invalid") from error


def validate_request(request):
    _shape(request, "Request")
    source = request["source_query"]
    selected = query
    if (
        request["protocol"]
        in {
            "iqs.refresh_request/1.1.0",
            "iqs.refresh_request/1.4.0",
            "iqs.refresh_request/1.5.0",
            "iqs.refresh_request/1.6.0",
            "iqs.refresh_request/1.2.0",
            "iqs.refresh_request/1.3.0",
        }
        and source.get("schema_version") == "2.6.0"
    ):
        selected = query_vendor_contract
    selected.validate_request(source)
    if source["payload"]["snapshot_id"] is None:
        raise ValueError("refresh_frozen_snapshot_required")
    if request["consumer_id"] != source["consumer_id"]:
        raise ValueError("refresh_consumer_mismatch")
    query.index_subject_refs(request["subject_refs"])
    captured = {digest(r) for r in source["payload"]["subject_refs"]}
    if any(digest(r) not in captured for r in request["subject_refs"]):
        raise ValueError("refresh_subject_outside_snapshot")
    if set(request["field_ids"]) - set(source["payload"]["field_ids"]):
        raise ValueError("refresh_field_outside_snapshot")
    if query.parse_utc_timestamp(request["requested_at"]) < query.parse_utc_timestamp(source["requested_at"]):
        raise ValueError("refresh_request_before_query")


def validate_route_targets(targets, *, provider=None, model=None):
    """Validate a frozen ordered choice, never authenticate or dispatch it."""
    try:
        _ORDERED_TARGETS_VALIDATOR.validate(targets)
    except (ValidationError, TypeError, ValueError, RecursionError) as error:
        raise ValueError("refresh_ordered_targets_invalid") from error
    ids, accounts = set(), set()
    for target in targets:
        identity = (target["provider_config_ref"], target["model"])
        if (target["route_id"] in ids or identity in accounts
            or any(value != value.strip() for value in target.values())):
            raise ValueError("refresh_ordered_targets_ambiguous")
        ids.add(target["route_id"])
        accounts.add(identity)
    first = targets[0]
    if ((provider is not None and first["provider"] != provider)
        or (model is not None and first["model"] != model)):
        raise ValueError("refresh_ordered_primary_mismatch")
    return copy.deepcopy(targets)


def validate_policy(policy):
    """Validate owner-configured structure, never a consumer permission claim."""
    _shape(policy, "OwnerPolicy")
    if policy["protocol"] == "stockwiki.refresh_owner_policy/1.6.0":
        targets = validate_route_targets(policy["ordered_route_targets"],
                                         provider=policy["provider"], model=policy["model"])
        if any(targets[0][key] != policy["qa"][key]
               for key in ("route_id", "provider_config_ref")):
            raise ValueError("refresh_ordered_primary_mismatch")
    if type(policy["policy_version"]) is not int or type(policy["ttl_hours"]) is not int:
        raise ValueError("refresh_integer_required")
    dynamic_routes = policy.get("route_resolution", "explicit_routes") == "current_owner_members"
    dynamic_fields = policy.get("field_permission", "explicit_fields") == "current_manifest"
    if (dynamic_routes and policy["routes"]) or (not dynamic_routes and not policy["routes"]):
        raise ValueError("refresh_policy_route_permission_ambiguous")
    if (dynamic_fields and policy["field_ids"]) or (not dynamic_fields and not policy["field_ids"]):
        raise ValueError("refresh_policy_field_permission_ambiguous")
    seen = set()
    for row in policy["routes"]:
        ref = row["subject_ref"]
        query.index_subject_refs([ref])
        key = digest(ref)
        if key in seen:
            raise ValueError("refresh_policy_duplicate_subject")
        seen.add(key)
        if row["subject_key"] != ref["analysis_subject_id"] + "@" + str(
            ref["analysis_subject_revision"]
        ):
            raise ValueError("refresh_policy_subject_key_mismatch")
        scope = "segment" if ref["scope"] == "segment" else "entity"
        scope_id = ref["segment_id"] if scope == "segment" else ref["entity_id"]
        if row["scope"] != scope or row["scope_id"] != scope_id:
            raise ValueError("refresh_policy_route_scope_mismatch")
    for key in ("code_root", "work_store", "budget_policy_file"):
        if not Path(policy["qa"][key]).is_absolute():
            raise ValueError("refresh_policy_absolute_path_required")
    return copy.deepcopy(policy)


def _check_state(request, state):
    targeted = request["protocol"] == "iqs.refresh_request/1.3.0"
    controlled = request["protocol"] in {
        "iqs.refresh_request/1.2.0",
        "iqs.refresh_request/1.3.0",
    }
    _shape(state, "OwnerState", request_protocol=request["protocol"])
    if request["protocol"] == "iqs.refresh_request/1.6.0":
        validate_route_targets(state["ordered_route_targets"],
                               provider=state["provider"], model=state["model"])
    numbers = [
        state["policy_version"],
        state["ttl_hours"],
        *state["member_versions"].values(),
        *[a[k] for a in state["anchors"] for k in ("anchor_version", "identity_revision")],
        state["quote"]["max_cost_micros"],
        state["quote"]["max_http_requests"],
        *[i["generation"] for i in state["items"] if i["generation"] is not None],
    ]
    if any(type(n) is not int for n in numbers):
        raise ValueError("refresh_integer_required")
    refs = {digest(r): r for r in request["subject_refs"]}
    if set(state["member_versions"]) != {r["entity_id"] for r in refs.values()}:
        raise ValueError("refresh_owner_roster_scope_mismatch")
    if {digest(a["subject_ref"]) for a in state["anchors"]} != set(refs):
        raise ValueError("refresh_owner_anchor_scope_mismatch")
    if len(state["anchors"]) != len(refs):
        raise ValueError("refresh_duplicate_anchor")
    seen = set()
    covered = set()
    expected = {(key, field) for key in refs for field in request["field_ids"]}
    for item in state["items"]:
        key = digest(item["subject_ref"])
        pair = (key, item["field_id"])
        unique = (*pair, item["question_id"])
        if pair not in expected or unique in seen:
            raise ValueError("refresh_owner_plan_scope_mismatch")
        seen.add(unique)
        covered.add(pair)
        if (item["decision"] == "reuse") != (item["reuse_observation_id"] is not None):
            raise ValueError("refresh_original_reference_required")
        if item["decision"] in DISPATCH and item["generation"] is None:
            raise ValueError("refresh_work_generation_required")
        if item["decision"] == "resume_existing_work" and item["existing_work_status"] is None:
            raise ValueError("refresh_existing_work_status_required")
    if covered != expected:
        raise ValueError("refresh_owner_plan_incomplete")
    if controlled:
        requested = {(r["work_item_id"], r["decision_id"]) for r in request["work_decision_refs"]}
        observed = set()
        for item in state["items"]:
            control = item["owner_control"]
            key = (control["source_work_item_id"], control["decision_id"])
            if (
                key in observed
                or control["cohort_id"] != request["cohort_id"]
                or control["target_generation"] != control["source_generation"] + 1
                or item["decision"]
                not in {
                    "dispatch_new_generation",
                    "deferred_unknown",
                    "manual_refresh_required",
                }
                or (
                    item["decision"] == "dispatch_new_generation"
                    and item["generation"] != control["target_generation"]
                )
                or (
                    item["decision"] != "dispatch_new_generation" and item["generation"] is not None
                )
            ):
                raise ValueError("refresh_owner_control_mismatch")
            if (control["purpose"] == "comparison") != (control["comparison_controls"] is not None):
                raise ValueError("refresh_owner_control_options_mismatch")
            if targeted and control["comparison_target"] is not None:
                target = control["comparison_target"]
                if (
                    target["provider"] != state["provider"]
                    or target["model"] != state["model"]
                    or target["owner_policy_sha256"] != state["policy_sha256"]
                ):
                    raise ValueError("refresh_owner_control_target_mismatch")
            observed.add(key)
        if observed != requested:
            raise ValueError("refresh_owner_control_scope_mismatch")
    source_filter = request["source_query"]["payload"]["model_filter"]
    if (request["protocol"] == "iqs.refresh_request/1.6.0"
        and len(state["ordered_route_targets"]) > 1 and source_filter is not None):
        raise ValueError("refresh_ordered_models_require_unfiltered_capture")
    if source_filter is not None and source_filter != {
        "provider": state["provider"],
        "model_resolved": state["model"],
    }:
        raise ValueError("refresh_selected_model_outside_snapshot_filter")
    tasks = paid_work_count(state["items"])
    quote = state["quote"]
    if request["protocol"] in {"iqs.refresh_request/1.4.0", "iqs.refresh_request/1.5.0"}:
        if set(request["question_ids"]) != {i["question_id"] for i in state["items"]}:
            raise ValueError("refresh_exposure_question_scope_mismatch")
        tasks = quote["planned_physical_requests"] if tasks else 0
    if tasks and quote["budget_available"] and quote["max_http_requests"] < tasks:
        raise ValueError("refresh_quote_request_bound_insufficient")
    if not tasks and (quote["max_http_requests"] or quote["max_cost_micros"]):
        raise ValueError("refresh_no_work_must_be_zero_cost")


_OWNER_PREVIEW_FIELDS = (
    "store_id", "policy_id", "policy_version", "policy_sha256", "provider", "model", "items", "quote",
)


def _preview_scope(request):
    scope = dict(
        source_snapshot_id=request["source_query"]["payload"]["snapshot_id"],
        subject_refs=request["subject_refs"],
        field_ids=request["field_ids"],
        consumer_id=request["consumer_id"],
        origin_task_id=request["origin_task_id"],
    )
    if request["protocol"] in {
        "iqs.refresh_request/1.2.0",
        "iqs.refresh_request/1.3.0",
    }:
        scope.update(
            cohort_id=request["cohort_id"],
            work_decision_refs=request["work_decision_refs"],
        )
    if request["protocol"] in {"iqs.refresh_request/1.4.0", "iqs.refresh_request/1.5.0"}:
        scope.update(
            cohort_id=request["cohort_id"],
            continuation_decision_ref=request["continuation_decision_ref"],
            question_ids=request["question_ids"],
        )
        if request["protocol"] == "iqs.refresh_request/1.5.0":
            scope["execution_profile_sha256"] = request["execution_profile_sha256"]
    return scope


def create_preview(request, owner_state, *, created_at, expires_at):
    validate_request(request)
    _check_state(request, owner_state)
    created, end = query.parse_utc_timestamp(created_at), query.parse_utc_timestamp(expires_at)
    if created < query.parse_utc_timestamp(request["requested_at"]) or not created < end:
        raise ValueError("refresh_preview_time_invalid")
    state = copy.deepcopy(owner_state)
    if request["protocol"] in {
        "iqs.refresh_request/1.2.0",
        "iqs.refresh_request/1.3.0",
    }:
        for item in state["items"]:
            c = item["owner_control"]
            expected = (
                "deferred_unknown"
                if created < query.parse_utc_timestamp(c["next_retry_at"])
                else (
                    "manual_refresh_required"
                    if c["purpose"] == "retry_unknown_answer"
                    and item["existing_work_status"] == "result_ready"
                    else "dispatch_new_generation"
                )
            )
            if (
                item["decision"] != expected
                or item["existing_work_status"] not in {"failed", "result_ready", "delivered"}
                or c["purpose"] == "retry_unusable_checkpoint"
                and item["existing_work_status"] != "result_ready"
                or c["purpose"] == "retry_unusable_answer"
                and item["existing_work_status"] != "failed"
            ):
                raise ValueError("refresh_owner_control_schedule_mismatch")
    tasks = any(i["decision"] in DISPATCH for i in state["items"])
    paid_tasks = paid_work_count(state["items"])
    if (
        request["protocol"] in {"iqs.refresh_request/1.4.0", "iqs.refresh_request/1.5.0"}
        and paid_tasks
    ):
        paid_tasks = state["quote"]["planned_physical_requests"]
    held = any(i["decision"] in HELD for i in state["items"])
    status = (
        "blocked"
        if held or (paid_tasks and not state["quote"]["budget_available"])
        else "ready" if tasks else "noop"
    )
    scope = _preview_scope(request)
    result = dict(
        protocol="stockwiki.refresh_preview/" + request["protocol"].split("/")[-1],
        operation="request_refresh",
        request_sha256=digest(request),
        scope_sha256=digest(scope),
        owner_state_sha256=digest(state),
        source_snapshot_id=scope["source_snapshot_id"],
        **{key: state[key] for key in _OWNER_PREVIEW_FIELDS},
        created_at=created_at,
        expires_at=expires_at,
        status=status,
        requires_user_confirmation=False,
        dispatch_started=False,
        API_requests=0
    )
    if request["protocol"] == "iqs.refresh_request/1.6.0":
        result["ordered_route_targets"] = copy.deepcopy(state["ordered_route_targets"])
    result["preview_id"] = "rv1_" + digest(result)
    _shape(result, "Preview")
    return result


def validate_preview(preview, *, request, owner_state, now=None):
    _shape(preview, "Preview")
    if type(preview["API_requests"]) is not int or type(preview["policy_version"]) is not int:
        raise ValueError("refresh_integer_required")
    expected = create_preview(
        request,
        owner_state,
        created_at=preview["created_at"],
        expires_at=preview["expires_at"],
    )
    if preview != expected:
        raise ValueError("refresh_preview_owner_mismatch")
    if now is not None and query.parse_utc_timestamp(now) < query.parse_utc_timestamp(preview["created_at"]):
        raise ValueError("refresh_preview_not_yet_created")
    return copy.deepcopy(preview)



def _verify_frozen_binding(request, preview, owner_state, *, max_bytes):
    _shape(request, "Request", max_bytes=max_bytes)
    protocol = request["protocol"]
    _shape(preview, "Preview", request_protocol=protocol, max_bytes=max_bytes)
    _shape(owner_state, "OwnerState", request_protocol=protocol, max_bytes=max_bytes)

    if (
        preview["request_sha256"] != digest(request)
        or preview["owner_state_sha256"] != digest(owner_state)
        or preview["policy_sha256"] != owner_state["policy_sha256"]
        or preview["preview_id"] != "rv1_" + digest(
            {key: value for key, value in preview.items() if key != "preview_id"}
        )
    ):
        raise ValueError("refresh_frozen_record_mismatch")
    return protocol


def validate_frozen_record(*, request, preview, owner_state):
    """Verify an original stored triple without applying a current planner or clock."""
    protocol = _verify_frozen_binding(request, preview, owner_state, max_bytes=MAX_BYTES)
    return {"request_protocol": protocol}


def inspect_preview(preview, *, request, owner_state, now):
    """Read the archived preview at a stated time without granting execution."""
    protocol = _verify_frozen_binding(request, preview, owner_state, max_bytes=None)
    scope = _preview_scope(request)
    fields = _OWNER_PREVIEW_FIELDS
    if protocol == "iqs.refresh_request/1.6.0":
        fields += ("ordered_route_targets",)
    if (
        preview["source_snapshot_id"] != scope["source_snapshot_id"]
        or preview["scope_sha256"] != digest(scope)
        or any(preview[key] != owner_state[key] for key in fields)
    ):
        raise ValueError("refresh_preview_owner_mismatch")
    created = query.parse_utc_timestamp(preview["created_at"])
    expires = query.parse_utc_timestamp(preview["expires_at"])
    read_at = query.parse_utc_timestamp(now)
    if not query.parse_utc_timestamp(request["requested_at"]) <= created < expires:
        raise ValueError("refresh_preview_time_invalid")
    if read_at < created:
        raise ValueError("refresh_preview_not_yet_created")
    return {
        "preview": copy.deepcopy(preview),
        "age_seconds": int((read_at - created).total_seconds()),
        "expired": read_at >= expires,
        "requires_user_confirmation": False,
    }
