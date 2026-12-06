"""Formal offline command ``iqs-temporal-assess`` (P3-06A install entry).

Runs the real temporal reuse interpreter on one observation JSON document
with an explicitly supplied clock. No network, no wall clock, no neighbor
imports, no interactive prompts. ``--help`` documents the flags but is not
acceptance: the command runs the actual ``assess_reuse`` path and exits

* 0 — a decision was produced (any decision, including refresh_required),
* 2 — a named time-semantics refusal (malformed input/policy),
* 1 — environmental failure (unreadable input, missing packaged resource);
      the original exception propagates so the cause stays discoverable.
"""
from __future__ import annotations

import argparse
import json
import sys

from iqs_scan.foundation.api import record_operation_failure, run_cli_entrypoint

from .assess import assess_reuse
from .errors import TimeSemanticsError
from .policy import (
    CANDIDATE_FAMILY,
    CANDIDATE_VERSION,
    LEGACY_FAMILY,
    LEGACY_VERSION,
    load_observation_clock_policies,
    resolve_policy,
)

PROTOCOL = "iqs.temporal_assess_cli/1.0.0"

_CHECK_LEVELS = (
    "unverified_model_output",
    "execution_verified",
    "screening_audited",
    "formal_research_accepted",
)

_CONTEXT_FIELDS = (
    "entity_id",
    "identity_revision",
    "scope",
    "question_id",
    "question_semantic_sha256",
    "question_definition_sha256",
    "question_version",
    "module_package_id",
    "module_release_id",
    "template_version",
)

_SCOPE_ID_KEYS = {"entity": "entity_id", "security": "security_id", "segment": "segment_id"}


def _refusal(code: str, detail: str) -> dict:
    return {"protocol": PROTOCOL, "refused": True, "error_code": code, "detail": detail[:200]}


def _build_context(observation: dict) -> dict:
    """Derive the routing context from the observation itself.

    Mirrors the frozen payload binding: scope_id follows the scope's canonical
    key, provider/model come from the execution receipt, and the caller-level
    screening floor defaults to the lowest (conservative-permissive) level
    because a bare CLI observation carries no screening context.
    """
    scope = observation.get("scope")
    scope_key = _SCOPE_ID_KEYS.get(scope) if isinstance(scope, str) else None
    if scope_key is None or scope_key not in observation:
        raise TimeSemanticsError("observation_scope_invalid", repr(scope))
    scope_id = observation[scope_key]
    if not isinstance(scope_id, str) or not scope_id:
        raise TimeSemanticsError("observation_scope_id_invalid", scope_key)
    execution = observation.get("execution")
    if not isinstance(execution, dict):
        raise TimeSemanticsError("execution_invalid", type(execution).__name__)
    context = {key: observation[key] for key in _CONTEXT_FIELDS if key in observation}
    context.update(
        scope_id=scope_id,
        provider=execution.get("provider"),
        model=execution.get("model_resolved"),
    )
    return context


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="iqs-temporal-assess",
        description="Offline temporal reuse assessment for one IQS observation (JSON).",
    )
    parser.add_argument(
        "--input", default="-",
        help="Observation JSON document path; '-' (default) reads stdin.",
    )
    parser.add_argument(
        "--now", required=True,
        help="Explicit UTC clock for this assessment (RFC3339, Z or +00:00).",
    )
    parser.add_argument(
        "--policy-family", default=f"{LEGACY_FAMILY}/{LEGACY_VERSION}",
        choices=[f"{LEGACY_FAMILY}/{LEGACY_VERSION}", f"{CANDIDATE_FAMILY}/{CANDIDATE_VERSION}"],
        help="Reuse policy family/version (default: frozen legacy min-TTL rule).",
    )
    parser.add_argument(
        "--ttl-hours", type=int, default=24,
        help="TTL hours for the legacy family (default: 24); ignored by the candidate family.",
    )
    parser.add_argument(
        "--information-cutoff",
        help="Assessment cutoff override; defaults to the observation's own information_cutoff.",
    )
    parser.add_argument(
        "--minimum-check-level", default="unverified_model_output", choices=_CHECK_LEVELS,
        help="Caller screening floor for the context gate (default: lowest level).",
    )
    return parser


def _run(options: argparse.Namespace) -> int:
    if options.input == "-":
        observation = json.load(sys.stdin)
    else:
        with open(options.input, "rb") as handle:
            observation = json.load(handle)
    if not isinstance(observation, dict):
        raise TimeSemanticsError("observation_invalid", type(observation).__name__)
    if "policy_selection" in observation:
        raise TimeSemanticsError(
            "policy_selection_reserved", "observation document must not carry policy_selection"
        )

    cutoff = options.information_cutoff or observation.get("information_cutoff")
    if not isinstance(cutoff, str):
        raise TimeSemanticsError("cutoff_invalid", repr(cutoff)[:60])

    catalog, bindings = load_observation_clock_policies()
    question_id = observation.get("question_id")
    policy = catalog.get(question_id)
    if not isinstance(policy, dict):
        raise TimeSemanticsError("time_policy_unavailable", repr(question_id))
    if question_id not in bindings:
        raise TimeSemanticsError("time_policy_definition_unbound", repr(question_id))

    context = _build_context(observation)
    context["minimum_check_level"] = options.minimum_check_level
    selection = resolve_policy(options.policy_family, ttl_hours=options.ttl_hours)
    result = assess_reuse(
        observation, {**policy, "policy_selection": selection},
        now_utc=options.now, information_cutoff=cutoff, context=context,
    )
    json.dump(result, sys.stdout, ensure_ascii=False, sort_keys=True, default=str)
    sys.stdout.write("\n")
    return 0


def _main(argv=None) -> int:
    options = build_parser().parse_args(argv)
    try:
        return _run(options)
    except TimeSemanticsError as error:
        record_operation_failure(
            error, "temporal.assess", code=error.error_code, refusal=True
        )
        json.dump(_refusal(error.error_code, error.detail if error.detail else str(error)),
                  sys.stdout, ensure_ascii=False, sort_keys=True)
        sys.stdout.write("\n")
        return 2


def main(argv=None) -> int:
    return run_cli_entrypoint(lambda: _main(argv), stage="iqs.temporal_assess")
