"""Owner of the identity and listing contract family.

This family owns the frozen identity schema and every validator that binds
issuer, security and listing identity to authoritative receipts, source
bindings and market registries. The analysis-subject, work-item and
query/exchange families own their own contracts in their own modules; nothing
here reads their schemas and they do not import this module.

JSON Schema validates shape.  These functions close relationships that JSON
Schema cannot express, such as a listing belonging to its issuer's security
or an embedded security belonging to its parent entity.
"""
from __future__ import annotations

import re
from copy import deepcopy
from datetime import datetime, timezone
from typing import Iterable, Mapping

from ._contract_shared import (
    JsonSchemaValidationError,
    _listing_datetime,
    _validate_draft7,
    _validate_effective_interval,
)
from ._schema_resources import read_schema_json

API_PROTOCOL = "iqs.identity-contract-api/1.0.0"
PUBLIC_API_EXPORTS = frozenset({
    "API_PROTOCOL", "PUBLIC_API_EXPORTS",
    "identity_cli_request_schema", "identity_schema_for_wire_profile",
    "validate_entity", "validate_entity_relationship",
    "validate_identifier_claim_v21", "validate_identity_event",
    "validate_identity_transition", "validate_identity_v20_read",
    "validate_legacy_entity_read", "validate_name_alias_claim_v21",
    "validate_universe_manifest",
})

IDENTITY_SCHEMA = read_schema_json("quick_scan/identity.schema.json")
STOCKWIKI_G2B_WIRE_PROFILE = "stockwiki-g2b/1.0.0"
IDENTITY_WIRE_PROFILE_SCHEMA = read_schema_json("quick_scan/identity-wire-profile.schema.json")
STOCKWIKI_G2B_COMPACT_WIRE_PROFILE = "stockwiki-g2b/1.1.0"
IDENTITY_COMPACT_WIRE_PROFILE_SCHEMA = read_schema_json("quick_scan/identity-wire-profile-1.1.schema.json")
STOCKWIKI_G2B_WIRE_PROFILES = frozenset({STOCKWIKI_G2B_WIRE_PROFILE, STOCKWIKI_G2B_COMPACT_WIRE_PROFILE})


def identity_cli_request_schema() -> dict:
    """Return the request schema shipped with this version of the identity contract."""
    return read_schema_json("quick_scan/identity-cli-request.schema.json")


def identity_schema_for_wire_profile(wire_profile: str | None = None) -> dict:
    """Derive a consumer dialect without modifying the frozen identity schema.

    The default remains the historical contract; only an explicit registered
    profile permits owner BIND spellings. The explicit 1.1 profile additionally
    supports compact references without modifying the historical 1.0 dialect.
    Caller copies cannot
    change either global schema or a subsequent legacy validation.
    """
    schema = deepcopy(IDENTITY_SCHEMA)
    if wire_profile is None or wire_profile == "legacy":
        return schema
    profiles = {
        STOCKWIKI_G2B_WIRE_PROFILE: IDENTITY_WIRE_PROFILE_SCHEMA,
        STOCKWIKI_G2B_COMPACT_WIRE_PROFILE: IDENTITY_COMPACT_WIRE_PROFILE_SCHEMA,
    }
    if wire_profile not in profiles:
        raise ValueError("unknown identity wire profile")
    binding_ref_schema = profiles[wire_profile]["definitions"]["SourceBindingRef"]
    for definition, field in (("ListingV21", "source_binding_ref"),
                              ("SourceBindingV21", "binding_ref")):
        schema["definitions"][definition]["properties"][field] = deepcopy(binding_ref_schema)
    if wire_profile == STOCKWIKI_G2B_COMPACT_WIRE_PROFILE:
        # The native owner may know the issuer and exact listing while its
        # jurisdiction remains unknown. Preserve null on reads; do not invent
        # a country or weaken the legacy write contract or ownership joins.
        schema["definitions"]["VerifiedEntityV21"]["properties"]["incorporation_country"]["type"] = ["string", "null"]
    return schema


SOURCE_BINDING_SCHEMA = {
    "$schema": "http://json-schema.org/draft-07/schema#",
    "definitions": IDENTITY_SCHEMA["definitions"],
    "$ref": "#/definitions/SourceBindingV2",
}
SOURCE_BINDING_V21_SCHEMA = {
    "$schema": "http://json-schema.org/draft-07/schema#",
    "definitions": IDENTITY_SCHEMA["definitions"],
    "$ref": "#/definitions/SourceBindingV21",
}


def _validate_entity_ownership(value: dict, *, verify_base: bool = True) -> None:
    entity_id = value["entity_id"]
    security_ids: set[str] = set()
    binding_refs: set[str] = set()
    for security in value["securities"]:
        if security["entity_id"] != entity_id:
            raise ValueError("embedded security belongs to another entity")
        if security["security_id"] in security_ids:
            raise ValueError("duplicate security_id in entity")
        security_ids.add(security["security_id"])
        binding_ref = security.get("source_binding_ref")
        if binding_ref is not None:
            if binding_ref in binding_refs:
                raise ValueError("duplicate source binding in entity")
            binding_refs.add(binding_ref)
    if not verify_base:
        return
    is_provisional = value.get("identity_state") == "provisional"
    for security in value["securities"]:
        base_id = security.get("ordinary_security_ref")
        if base_id is None:
            continue
        if security.get("security_type") not in {"adr", "gdr", "cdr"}:
            raise ValueError("only depositary securities can reference an ordinary base")
        if base_id == security["security_id"]:
            raise ValueError("security cannot be its own ordinary base")
        base = next((item for item in value["securities"] if item["security_id"] == base_id), None)
        if not is_provisional and (base is None or base.get("security_type") != "ordinary"):
            raise ValueError("ordinary base must belong to the same entity")


def _identity_receipt(
    value: dict, receipt_id: str, trusted_receipts: Mapping[str, dict] | None,
    *, wire_profile: str | None = None,
) -> dict:
    if not isinstance(trusted_receipts, Mapping):
        raise ValueError("new identity requires authoritative receipt lookup")
    receipt = trusted_receipts.get(receipt_id)
    if not isinstance(receipt, dict):
        raise ValueError("identity receipt is missing")
    active_fields = [receipt[field] for field in ("status", "effective_status") if field in receipt]
    status_present = "status" in receipt or wire_profile in STOCKWIKI_G2B_WIRE_PROFILES
    revision = receipt.get("identity_revision")
    if (receipt.get("receipt_id") != receipt_id
            or receipt.get("entity_id") != value["entity_id"]
            or type(revision) is not int or revision < 1
            or revision != value["identity_revision"]
            or not status_present or not active_fields
            or any(status != "active" for status in active_fields)):
        raise ValueError("identity receipt does not bind this active revision")
    recorded_at = receipt.get("recorded_at")
    if not isinstance(recorded_at, str):
        raise ValueError("identity receipt needs a UTC recorded_at")
    try:
        parsed_at = datetime.fromisoformat(recorded_at.replace("Z", "+00:00"))
    except (AttributeError, ValueError) as exc:
        raise ValueError("identity receipt needs a UTC recorded_at") from exc
    if parsed_at.tzinfo is None or parsed_at.utcoffset() != timezone.utc.utcoffset(parsed_at):
        raise ValueError("identity receipt needs a UTC recorded_at")
    return receipt


def _source_binding(
    value: dict, security: dict, trusted_bindings: Mapping[str, dict] | None
) -> dict:
    """Resolve a current owner-held source row, never a row echoed by the input."""
    if not isinstance(trusted_bindings, Mapping):
        raise ValueError("new identity requires authoritative source binding lookup")
    binding_ref = security["source_binding_ref"]
    binding = trusted_bindings.get(binding_ref)
    if not isinstance(binding, dict):
        raise ValueError("source binding is missing")
    try:
        _validate_draft7(SOURCE_BINDING_SCHEMA, binding)
    except JsonSchemaValidationError as exc:
        raise ValueError("source binding shape is invalid") from exc
    expected = {
        "binding_ref": binding_ref,
        "entity_id": value["entity_id"],
        "security_id": security["security_id"],
        "market": security["market"],
        "exchange_raw": security["exchange_raw"],
        "ticker": security["ticker"],
        "status": "active",
    }
    if any(binding.get(field) != item for field, item in expected.items()):
        raise ValueError("source binding differs from current entity or listing")
    for field in ("source_namespace", "source_record_id", "source_canonical_name"):
        item = binding.get(field)
        if not isinstance(item, str) or not item.strip() or item != item.strip():
            raise ValueError("source binding lacks a stable provenance field")
    return binding


_V2_LEGACY_STRIP_FIELDS = frozenset({
    "identity_schema_version",
    "identity_state",
    "identity_revision",
    "scope_attestation_id",
    "verified_issuer_receipt_id",
})


def validate_legacy_entity_read(value: dict) -> None:
    """Read a v1 Entity or downward-project a v2/v2.1 Entity without upgrading eligibility."""
    if not isinstance(value, dict):
        raise ValueError("entity payload must be an object")
    if "identity_state" in value or "identity_revision" in value or "identity_schema_version" in value:
        if "identity_schema_version" in value:
            _validate_draft7(IDENTITY_SCHEMA, value)
            if "securities" not in value:
                raise ValueError("expected an Entity")
            if "listings" in value:
                _validate_entity_v21_ownership(value, trusted_market_registry={})
            else:
                _validate_entity_ownership(value, verify_base=False)
            return
        projected = {k: v for k, v in value.items() if k not in _V2_LEGACY_STRIP_FIELDS}
    else:
        projected = value
    legacy_schema = {
        "$schema": "http://json-schema.org/draft-07/schema#",
        "definitions": IDENTITY_SCHEMA["definitions"],
        "$ref": "#/definitions/Entity",
    }
    _validate_draft7(legacy_schema, projected)
    _validate_entity_ownership(projected, verify_base=False)


def validate_identity_v20_read(
    value: dict, *, trusted_identity_receipts: Mapping[str, dict] | None = None,
    trusted_source_bindings: Mapping[str, dict] | None = None,
) -> None:
    """Validate a historical v2.0 identity without authorizing new writes.

    A schema-valid receipt ID supplied by an LLM or import row alone is never
    eligibility evidence. The caller must resolve it from its trusted store.
    This compatibility reader does not authorize new writes or scan eligibility.
    """
    if value.get("identity_schema_version") != "2.0.0":
        raise ValueError("historical identity reader accepts only schema 2.0.0")
    if "identity_state" not in value or "identity_revision" not in value:
        raise ValueError("historical v2 identity requires explicit state and revision")
    if isinstance(value.get("securities"), list):
        for security in value["securities"]:
            if (isinstance(security, dict)
                    and security.get("security_type") not in {"adr", "gdr", "cdr"}
                    and security.get("adr_ratio") is not None):
                raise ValueError("ADR ratio is only valid for depositary securities")
    _validate_draft7(IDENTITY_SCHEMA, value)
    if "securities" not in value:
        raise ValueError("expected an Entity")
    _validate_entity_ownership(value)
    securities = value["securities"]
    source_bindings = {
        security["security_id"]: _source_binding(value, security, trusted_source_bindings)
        for security in securities
    }
    if value["identity_state"] == "provisional":
        receipt = _identity_receipt(
            value, value["scope_attestation_id"], trusted_identity_receipts
        )
        binding = source_bindings[securities[0]["security_id"]]
        source_listing = {
            "market": securities[0]["market"],
            "exchange_raw": securities[0]["exchange_raw"],
            "ticker": securities[0]["ticker"],
            "canonical_name": value["canonical_name"],
        }
        known_attributes = {
            "incorporation_country": value["incorporation_country"],
            "exchange": securities[0]["exchange"],
            "currency": securities[0]["currency"],
            "security_type": securities[0]["security_type"],
            "listing_status": securities[0]["listing_status"],
        }
        if (receipt.get("kind") != "provisional_scope"
                or receipt.get("scope") != "listed_operating_company"
                or receipt.get("basis") not in {
                    "official_equity_category", "user_exact_security_attestation"
                }
                or receipt.get("negative_scope_flag") is not False
                or receipt.get("security_id") != securities[0]["security_id"]
                or receipt.get("source_binding_ref") != securities[0]["source_binding_ref"]
                or receipt.get("source_listing") != source_listing
                or binding["source_canonical_name"] != value["canonical_name"]
                or receipt.get("source_namespace") != binding["source_namespace"]
                or receipt.get("source_record_id") != binding["source_record_id"]
                or receipt.get("known_attributes") != known_attributes
                or not isinstance(receipt.get("evidence_ref"), str)
                or not receipt["evidence_ref"].strip()):
            raise ValueError("provisional scope has no positive listing qualification")
        if receipt["basis"] == "official_equity_category" and not receipt[
            "evidence_ref"
        ].startswith("https://"):
            raise ValueError("official qualification needs an HTTPS source")
        if (receipt["basis"] == "user_exact_security_attestation"
                and (not isinstance(receipt.get("actor_id"), str)
                     or not receipt["actor_id"].strip())):
            raise ValueError("manual qualification needs an actor")
        return
    if value["identity_state"] != "verified":
        raise ValueError("invalid identity state")
    receipt = _identity_receipt(
        value, value["verified_issuer_receipt_id"], trusted_identity_receipts
    )
    actual_ids = {security["security_id"] for security in securities}
    recorded_ids = receipt.get("security_ids")
    recorded_attributes = receipt.get("security_attributes")
    if (receipt.get("kind") != "verified_issuer"
            or receipt.get("same_legal_issuer") is not True
            or not isinstance(recorded_ids, list)
            or not all(isinstance(item, str) for item in recorded_ids)
            or len(recorded_ids) != len(actual_ids)
            or set(recorded_ids) != actual_ids
            or receipt.get("incorporation_country") != value["incorporation_country"]
            or receipt.get("canonical_name") != value["canonical_name"]
            or not isinstance(recorded_attributes, dict)
            or set(recorded_attributes) != actual_ids
            or not isinstance(receipt.get("evidence_ref"), str)
            or not receipt["evidence_ref"].startswith("https://")):
        raise ValueError("verified identity lacks exact issuer evidence")
    for security in securities:
        binding = source_bindings[security["security_id"]]
        expected_attributes = {
            field: security[field]
            for field in (
                "market", "exchange_raw", "exchange", "ticker", "currency", "security_type",
                "listing_status", "source_binding_ref",
            )
        }
        expected_attributes.update({
            "source_namespace": binding["source_namespace"],
            "source_record_id": binding["source_record_id"],
            "source_canonical_name": binding["source_canonical_name"],
        })
        if recorded_attributes[security["security_id"]] != expected_attributes:
            raise ValueError("verified security attributes differ from evidence")
        if security["adr_ratio"] is not None:
            ratios = receipt.get("verified_adr_ratios", {})
            if (not isinstance(ratios, dict)
                    or ratios.get(security["security_id"]) != security["adr_ratio"]):
                raise ValueError("ADR ratio is not backed by verified issuer evidence")


def _validate_entity_v21_ownership(
    value: dict, *, trusted_market_registry: Mapping[str, Iterable[str]]
) -> tuple[list[dict], list[dict]]:
    """Validate v2.1 issuer/security/listing ownership and local references."""
    entity_id = value["entity_id"]
    securities = value["securities"]
    listings = value["listings"]
    security_by_id: dict[str, dict] = {}
    for security in securities:
        if security["entity_id"] != entity_id:
            raise ValueError("security belongs to another entity")
        security_id = security["security_id"]
        if security_id in security_by_id:
            raise ValueError("duplicate security_id in entity")
        security_by_id[security_id] = security

    listing_ids: set[str] = set()
    binding_refs: set[str] = set()
    natural_keys: set[tuple[object, ...]] = set()
    listings_by_symbol: dict[
        tuple[str, str], list[tuple[str | None, datetime | None, datetime | None]]
    ] = {}
    for listing in listings:
        if listing["entity_id"] != entity_id:
            raise ValueError("listing belongs to another entity")
        listing_id = listing["listing_id"]
        if listing_id in listing_ids:
            raise ValueError("duplicate listing_id in entity")
        listing_ids.add(listing_id)
        security = security_by_id.get(listing["security_id"])
        if security is None:
            raise ValueError("listing security does not exist in this entity")
        if security["entity_id"] != listing["entity_id"]:
            raise ValueError("listing security belongs to another entity")
        market = listing["market"]
        if market in trusted_market_registry:
            registered_mics = trusted_market_registry[market]
            if (isinstance(registered_mics, (str, bytes))
                    or not isinstance(registered_mics, (set, frozenset, list, tuple))
                    or not registered_mics
                    or any(not isinstance(registered_mic, str)
                           or not re.fullmatch(r"[A-Z0-9]{4}", registered_mic)
                           for registered_mic in registered_mics)):
                raise ValueError("trusted market registry entry is invalid")
            mic = listing["exchange_mic"]
            if mic is not None and mic not in registered_mics:
                raise ValueError("listing MIC does not belong to trusted market jurisdiction")
        binding_ref = listing["source_binding_ref"]
        if binding_ref in binding_refs:
            raise ValueError("duplicate source binding in entity")
        binding_refs.add(binding_ref)
        natural_key = (
            listing["market"], listing["exchange_mic"],
            listing["exchange_raw"].strip().casefold(),
            listing["ticker"].strip().casefold(), listing["valid_from"], listing["valid_to"],
        )
        if natural_key in natural_keys:
            raise ValueError("duplicate venue-qualified listing key in entity")
        natural_keys.add(natural_key)
        start = _listing_datetime(listing["valid_from"])
        end = _listing_datetime(listing["valid_to"])
        if start is not None and end is not None and start >= end:
            raise ValueError("listing validity must use an ordered half-open interval")
        symbol_key = (listing["market"], listing["ticker"].strip().casefold())
        mic = listing["exchange_mic"]
        for prior_mic, prior_start, prior_end in listings_by_symbol.get(
            symbol_key, []
        ):
            overlaps = ((end is None or prior_start is None or end > prior_start)
                        and (prior_end is None or start is None or prior_end > start))
            if overlaps:
                if mic is None or prior_mic is None:
                    raise ValueError("listing venue is ambiguous without MIC")
                if mic == prior_mic:
                    raise ValueError("overlapping venue-qualified listing key in entity")
        listings_by_symbol.setdefault(symbol_key, []).append((mic, start, end))

    is_provisional = value.get("identity_state") == "provisional"
    for security in securities:
        kind = security.get("security_type")
        if kind not in {"adr", "gdr", "cdr"} and security.get("adr_ratio") is not None:
            raise ValueError("ADR ratio is only valid for depositary securities")
        base_id = security.get("ordinary_security_ref")
        if base_id is None:
            continue
        base = security_by_id.get(base_id)
        if kind not in {"adr", "gdr", "cdr"} or base_id == security["security_id"]:
            raise ValueError("ordinary base must be an ordinary security of this entity")
        if not is_provisional and (base is None or base.get("security_type") != "ordinary"):
            raise ValueError("ordinary base must be an ordinary security of this entity")
    return securities, listings


def _source_binding_v21(
    value: dict, listing: dict, trusted_bindings: Mapping[str, dict] | None,
    *, source_binding_schema: dict | None = None,
) -> dict:
    """Resolve an owner-held listing binding and compare every identity field."""
    if not isinstance(trusted_bindings, Mapping):
        raise ValueError("new identity requires authoritative source binding lookup")
    binding_ref = listing["source_binding_ref"]
    binding = trusted_bindings.get(binding_ref)
    if not isinstance(binding, dict):
        raise ValueError("source binding is missing")
    try:
        _validate_draft7(source_binding_schema or SOURCE_BINDING_V21_SCHEMA, binding)
    except JsonSchemaValidationError as exc:
        raise ValueError("source binding shape is invalid") from exc
    expected_status = "retired" if listing["listing_status"] == "delisted" else "active"
    expected = {
        "binding_ref": binding_ref, "entity_id": value["entity_id"],
        "security_id": listing["security_id"], "listing_id": listing["listing_id"],
        "market": listing["market"], "exchange_raw": listing["exchange_raw"],
        "exchange_mic": listing["exchange_mic"], "ticker_raw": listing["ticker_raw"],
        "ticker": listing["ticker"], "valid_from": listing["valid_from"],
        "valid_to": listing["valid_to"], "status": expected_status,
    }
    if any(binding.get(field) != item for field, item in expected.items()):
        raise ValueError("source binding differs from current entity or listing")
    for field in ("source_namespace", "source_record_id", "source_canonical_name"):
        item = binding.get(field)
        if not isinstance(item, str) or not item.strip() or item != item.strip():
            raise ValueError("source binding lacks a stable provenance field")
    return binding


def _receipt_has_exact_ids(receipt: dict, field: str, actual: set[str]) -> bool:
    recorded = receipt.get(field)
    return (
        isinstance(recorded, list)
        and all(isinstance(item, str) for item in recorded)
        and len(recorded) == len(set(recorded))
        and set(recorded) == actual
    )


def validate_entity(
    value: dict, *, trusted_identity_receipts: Mapping[str, dict] | None = None,
    trusted_source_bindings: Mapping[str, dict] | None = None,
    trusted_market_registry: Mapping[str, Iterable[str]] | None = None,
    wire_profile: str | None = None,
) -> None:
    """Validate v2.1 identity consistency; optional profile is read-wire only.

    Selecting a wire profile never grants write/scan eligibility or proves
    that caller-supplied context came from an authoritative owner.
    """
    if value.get("identity_schema_version") != "2.1.0":
        raise ValueError("new writes require identity schema 2.1.0")
    identity_schema = identity_schema_for_wire_profile(wire_profile)
    _validate_draft7(identity_schema, value)
    if "securities" not in value or "listings" not in value:
        raise ValueError("expected a v2.1 issuer Entity")
    if trusted_market_registry is None:
        market_registry: Mapping[str, Iterable[str]] = {}
    elif isinstance(trusted_market_registry, Mapping):
        market_registry = trusted_market_registry
    else:
        raise ValueError("trusted market/MIC registry must be a mapping when supplied")
    securities, listings = _validate_entity_v21_ownership(
        value, trusted_market_registry=market_registry
    )
    bindings = {
        listing["listing_id"]: _source_binding_v21(
            value, listing, trusted_source_bindings,
            source_binding_schema={
                "$schema": "http://json-schema.org/draft-07/schema#",
                "definitions": identity_schema["definitions"],
                "$ref": "#/definitions/SourceBindingV21",
            },
        )
        for listing in listings
    }

    if value["identity_state"] == "provisional":
        receipt = _identity_receipt(
            value, value["scope_attestation_id"], trusted_identity_receipts,
            wire_profile=wire_profile,
        )
        listing = listings[0]
        security = securities[0]
        binding = bindings[listing["listing_id"]]
        source_listing = {
            **{field: listing[field] for field in (
                "listing_id", "security_id", "market", "exchange_raw", "exchange_mic",
                "ticker_raw", "ticker", "valid_from", "valid_to",
            )},
            "canonical_name": binding["source_canonical_name"],
        }
        known_attributes = {
            "incorporation_country": value["incorporation_country"],
            "security_type": security["security_type"],
            "share_class": security["share_class"],
            "currency": listing["currency"],
            "listing_status": listing["listing_status"],
        }
        if (receipt.get("kind") != "provisional_scope"
                or receipt.get("scope") != "listed_operating_company"
                or receipt.get("basis") not in {
                    "official_equity_category", "user_exact_security_attestation"
                }
                or receipt.get("negative_scope_flag") is not False
                or receipt.get("security_id") != security["security_id"]
                or receipt.get("listing_id") != listing["listing_id"]
                or receipt.get("source_binding_ref") != listing["source_binding_ref"]
                or receipt.get("source_listing") != source_listing
                or receipt.get("source_namespace") != binding["source_namespace"]
                or receipt.get("source_record_id") != binding["source_record_id"]
                or receipt.get("known_attributes") != known_attributes
                or not (
                    isinstance(receipt.get("evidence_ref"), str)
                    and receipt["evidence_ref"].strip()
                    or wire_profile in STOCKWIKI_G2B_WIRE_PROFILES
                    and receipt.get("basis") == "user_exact_security_attestation"
                    and "evidence_ref" in receipt
                    and receipt["evidence_ref"] is None
                )):
            raise ValueError("provisional scope has no positive listing qualification")
        if receipt["basis"] == "official_equity_category" and not receipt[
            "evidence_ref"
        ].startswith("https://"):
            raise ValueError("official qualification needs an HTTPS source")
        if (receipt["basis"] == "user_exact_security_attestation"
                and (not isinstance(receipt.get("actor_id"), str)
                     or not receipt["actor_id"].strip())):
            raise ValueError("manual qualification needs an actor")
        return

    if value["identity_state"] != "verified":
        raise ValueError("invalid identity state")
    receipt = _identity_receipt(
        value, value["verified_issuer_receipt_id"], trusted_identity_receipts,
        wire_profile=wire_profile,
    )
    security_ids = {security["security_id"] for security in securities}
    listing_ids = {listing["listing_id"] for listing in listings}
    if (receipt.get("kind") != "verified_issuer"
            or receipt.get("same_legal_issuer") is not True
            or not _receipt_has_exact_ids(receipt, "security_ids", security_ids)
            or not _receipt_has_exact_ids(receipt, "listing_ids", listing_ids)
            or receipt.get("incorporation_country") != value["incorporation_country"]
            or receipt.get("canonical_name") != value["canonical_name"]
            or not isinstance(receipt.get("security_attributes"), dict)
            or set(receipt["security_attributes"]) != security_ids
            or not isinstance(receipt.get("listing_attributes"), dict)
            or set(receipt["listing_attributes"]) != listing_ids
            or not isinstance(receipt.get("evidence_ref"), str)
            or not receipt["evidence_ref"].startswith("https://")):
        raise ValueError("verified identity lacks exact issuer evidence")

    expected_adr_ratios: dict[str, float] = {}
    for security in securities:
        expected_security = {
            field: security[field]
            for field in ("security_type", "share_class", "adr_ratio", "ordinary_security_ref")
        }
        if receipt["security_attributes"][security["security_id"]] != expected_security:
            raise ValueError("verified security attributes differ from evidence")
        if security["adr_ratio"] is not None:
            expected_adr_ratios[security["security_id"]] = security["adr_ratio"]

    for listing in listings:
        binding = bindings[listing["listing_id"]]
        expected_listing = {
            field: listing[field]
            for field in (
                "security_id", "market", "exchange_raw", "exchange_mic", "ticker_raw",
                "ticker", "currency", "listing_status", "source_binding_ref", "valid_from",
                "valid_to",
            )
        }
        expected_listing.update({
            field: binding[field]
            for field in ("source_namespace", "source_record_id", "source_canonical_name")
        })
        if receipt["listing_attributes"][listing["listing_id"]] != expected_listing:
            raise ValueError("verified listing attributes differ from evidence")
    if receipt.get("verified_adr_ratios", {}) != expected_adr_ratios:
        raise ValueError("ADR ratio is not backed by verified issuer evidence")


def validate_entity_relationship(value: dict) -> None:
    """Validate a sourced corporate/group relation without equating issuers."""
    schema = {
        "$schema": "http://json-schema.org/draft-07/schema#",
        "definitions": IDENTITY_SCHEMA["definitions"],
        "$ref": "#/definitions/EntityRelationshipV21",
    }
    _validate_draft7(schema, value)
    if value["from_entity_id"] == value["to_entity_id"]:
        raise ValueError("relationship cannot relate an entity to itself")
    _validate_effective_interval(value["valid_from"], value["valid_to"])


def validate_name_alias_claim_v21(value: dict) -> None:
    """Validate sourced, non-unique alias claims without granting merge authority."""
    schema = {
        "$schema": "http://json-schema.org/draft-07/schema#",
        "definitions": IDENTITY_SCHEMA["definitions"],
        "$ref": "#/definitions/NameAliasClaimV21",
    }
    _validate_draft7(schema, value)
    _validate_effective_interval(value["valid_from"], value["valid_to"])
    if value["verification_status"] == "verified" and not value["evidence_ref"].strip():
        raise ValueError("verified alias claim needs evidence")


def validate_identifier_claim_v21(value: dict) -> None:
    """Validate a sourced identifier claim; linking still needs a trusted scheme registry."""
    schema = {
        "$schema": "http://json-schema.org/draft-07/schema#",
        "definitions": IDENTITY_SCHEMA["definitions"],
        "$ref": "#/definitions/IssuerIdentifierClaimV21",
    }
    _validate_draft7(schema, value)
    _validate_effective_interval(value["valid_from"], value["valid_to"])
    if value["verification_status"] == "verified" and not value["evidence_ref"].strip():
        raise ValueError("verified identifier claim needs evidence")


def validate_identity_event(value: dict) -> None:
    """Validate an append-only identity event bound to one revision step."""
    schema = {
        "$schema": "http://json-schema.org/draft-07/schema#",
        "definitions": IDENTITY_SCHEMA["definitions"],
        "$ref": "#/definitions/IdentityEventV21",
    }
    _validate_draft7(schema, value)
    if value["to_revision"] != value["from_revision"] + 1:
        raise ValueError("identity event must advance exactly one revision")
    related = value["related_entity_ids"]
    if value["entity_id"] in related:
        raise ValueError("identity event cannot merge or split into itself")
    if (value["event_type"] in {"renamed", "ticker_changed"}
            and value["old_value"] == value["new_value"]):
        raise ValueError("no-op identity event is not allowed")
    if (value["event_type"] == "identity_corrected"
            and value["field_path"] is not None
            and value["old_value"] == value["new_value"]):
        raise ValueError("no-op identity correction is not allowed")
    if value["event_type"] == "renamed" and value["field_path"] != "canonical_name":
        raise ValueError("rename event must target canonical_name")
    if value["event_type"] == "security_added":
        if value["security_id"] is None or value["affected_security_ids"] != [value["security_id"]]:
            raise ValueError("security-added event must bind its exact affected security")
    if (value["event_type"] == "ticker_changed"
            and (value["listing_id"] not in value["affected_listing_ids"]
                 or value["security_id"] not in value["affected_security_ids"]
                 or value["field_path"] != "ticker")):
        raise ValueError("ticker change must bind its exact listing and security")
    if (value["event_type"] == "ticker_changed"
            and (value["affected_listing_ids"] != [value["listing_id"]]
                 or value["affected_security_ids"] != [value["security_id"]])):
        raise ValueError("ticker change affected IDs must be exact")
    if (value["event_type"] in {"listing_added", "listing_retired"}
            and (value["listing_id"] not in value["affected_listing_ids"]
                 or value["security_id"] not in value["affected_security_ids"])):
        raise ValueError("listing event must bind its exact listing and security")
    if (value["event_type"] in {"listing_added", "listing_retired"}
            and (value["affected_listing_ids"] != [value["listing_id"]]
                 or value["affected_security_ids"] != [value["security_id"]])):
        raise ValueError("listing event affected IDs must be exact")


def validate_identity_transition(value: dict, before_entity: dict, after_entity: dict) -> None:
    """Check a single-issuer event against immutable before/after snapshots."""
    validate_identity_event(value)
    if (before_entity.get("entity_id") != value["entity_id"]
            or after_entity.get("entity_id") != value["entity_id"]
            or before_entity.get("identity_revision") != value["from_revision"]
            or after_entity.get("identity_revision") != value["to_revision"]):
        raise ValueError("identity transition snapshots do not match event revisions")
    _validate_transition_snapshot_references(before_entity, value["entity_id"])
    _validate_transition_snapshot_references(after_entity, value["entity_id"])
    before = deepcopy(before_entity)
    after = deepcopy(after_entity)
    before.pop("identity_revision", None)
    after.pop("identity_revision", None)
    event_type = value["event_type"]
    if event_type == "renamed":
        if (before_entity.get("canonical_name") != value["old_value"]
                or after_entity.get("canonical_name") != value["new_value"]):
            raise ValueError("rename event does not match before/after names")
        expected_security_ids = {row["security_id"] for row in before_entity["securities"]}
        expected_listing_ids = {row["listing_id"] for row in before_entity["listings"]}
        if (expected_security_ids != {row["security_id"] for row in after_entity["securities"]}
                or expected_listing_ids != {row["listing_id"] for row in after_entity["listings"]}
                or set(value["affected_security_ids"]) != expected_security_ids
                or set(value["affected_listing_ids"]) != expected_listing_ids):
            raise ValueError("rename affected IDs must exactly cover the issuer's securities and listings")
        before["canonical_name"] = after["canonical_name"]
    elif event_type == "ticker_changed":
        listing_id = value["listing_id"]
        old_listing = next((x for x in before["listings"] if x["listing_id"] == listing_id), None)
        new_listing = next((x for x in after["listings"] if x["listing_id"] == listing_id), None)
        if (old_listing is None or new_listing is None
                or old_listing["ticker"] != value["old_value"]
                or new_listing["ticker"] != value["new_value"]
                or old_listing["security_id"] != value["security_id"]
                or new_listing["security_id"] != value["security_id"]):
            raise ValueError("ticker event does not match before/after listing")
        old_listing["ticker"] = new_listing["ticker"]
    elif event_type == "security_added":
        security_id = value["security_id"]
        before_ids = {x["security_id"] for x in before["securities"]}
        after_ids = {x["security_id"] for x in after["securities"]}
        if security_id in before_ids or security_id not in after_ids:
            raise ValueError("security-added event does not match before/after securities")
        added = after_ids - before_ids
        if added != {security_id}:
            raise ValueError("security-added event must bind the exact added security set")
        after["securities"] = before["securities"]
    elif event_type in {"listing_added", "listing_retired"}:
        listing_id = value["listing_id"]
        before_by_id = {x["listing_id"]: x for x in before["listings"]}
        after_by_id = {x["listing_id"]: x for x in after["listings"]}
        if event_type == "listing_added":
            if listing_id in before_by_id or listing_id not in after_by_id:
                raise ValueError("listing-added event does not match before/after listings")
            if after_by_id[listing_id]["security_id"] != value["security_id"]:
                raise ValueError("listing-added event security does not match added listing")
            added = set(after_by_id) - set(before_by_id)
            if added != {listing_id}:
                raise ValueError("listing-added event must bind the exact added listing set")
            after["listings"] = before["listings"]
        else:
            if listing_id not in before_by_id or listing_id not in after_by_id:
                raise ValueError("listing-retired event must preserve its listing history")
            if (before_by_id[listing_id]["security_id"] != value["security_id"]
                    or after_by_id[listing_id]["security_id"] != value["security_id"]):
                raise ValueError("listing-retired event security does not match historical listing")
            if (before_by_id[listing_id]["listing_status"] == "delisted"
                    or after_by_id[listing_id]["listing_status"] != "delisted"):
                raise ValueError("listing-retired event must change status to delisted")
            before_by_id[listing_id]["listing_status"] = after_by_id[listing_id]["listing_status"]
    else:
        raise ValueError("event type requires an owner transaction beyond a single-issuer snapshot")
    if before != after:
        raise ValueError("identity event does not explain the exact snapshot change")


def _validate_transition_snapshot_references(snapshot: Mapping, entity_id: str) -> None:
    """Require every event snapshot to have internally resolvable local security links."""
    securities: dict[str, Mapping] = {}
    for security in snapshot["securities"]:
        if security["entity_id"] != entity_id or security["security_id"] in securities:
            raise ValueError("transition snapshot contains a duplicate or foreign security")
        securities[security["security_id"]] = security
    listing_ids: set[str] = set()
    for listing in snapshot["listings"]:
        if (listing["entity_id"] != entity_id
                or listing["listing_id"] in listing_ids
                or listing["security_id"] not in securities):
            raise ValueError("transition snapshot listing references a missing or foreign security")
        listing_ids.add(listing["listing_id"])


def validate_universe_manifest(value: dict) -> None:
    _validate_draft7(IDENTITY_SCHEMA, value)
    members = value.get("members")
    if not isinstance(members, list):
        raise ValueError("expected a UniverseManifest")
    entity_ids = [member["entity_id"] for member in members]
    if len(entity_ids) != len(set(entity_ids)):
        raise ValueError("duplicate universe member")
    if value["total_entities"] != len(members):
        raise ValueError("total_entities does not match members")
    active = sum(member["membership_status"] == "active" for member in members)
    pinned = sum(member["manual_pin"] is True for member in members)
    if value["active_entities"] != active:
        raise ValueError("active_entities does not match members")
    if value.get("manual_pinned_count", 0) != pinned:
        raise ValueError("manual_pinned_count does not match members")
