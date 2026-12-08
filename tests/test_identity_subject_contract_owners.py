"""The identity and analysis-subject contract families validate on their own.

Each family owner must load in an independent pure process with storage,
network, workbench and upper capabilities blocked, and with every schema
resource outside its family refused, and must still validate legal and
illegal original values from this file alone. The old facade keeps serving
its combined remaining families under its published names.
"""
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"

UNRELATED_BLOCKED = (
    "quick_scan/score.schema.json",          # answers family
    "quick_scan/work.schema.json",           # work family
    "observation-v2.schema.json",            # observation family
    "observation.schema.json",               # observation registry resource
    "answer-content.schema.json",            # answers registry resource
    "quick_scan/metric.schema.json",         # metrics family
    "quick_scan/rule.schema.json",           # rules family
    "quick_scan/query.schema.json",          # query family
    "quick_scan/exchange.schema.json",       # exchange family
)

IDENTITY_HOST = '''
import json
import sys
from copy import deepcopy

sys.path.insert(0, sys.argv[1])

UNRELATED = {
    "quick_scan/score.schema.json", "quick_scan/work.schema.json",
    "observation-v2.schema.json", "observation.schema.json",
    "answer-content.schema.json", "quick_scan/metric.schema.json",
    "quick_scan/rule.schema.json", "quick_scan/query.schema.json",
    "quick_scan/exchange.schema.json",
}
ALLOWED = {
    "quick_scan/identity.schema.json",
    "quick_scan/identity-wire-profile.schema.json",
    "quick_scan/identity-wire-profile-1.1.schema.json",
    "quick_scan/identity-cli-request.schema.json",
}


class HostBlock:
    def find_spec(self, name, path=None, target=None):
        excluded = (
            "iqs_scan.workbench", "iqs_scan.execution", "iqs_scan.providers",
            "iqs_scan.experiments", "iqs_scan.acceptance", "iqs_scan.tools",
            "iqs_scan.query", "iqs_scan.questions", "iqs_scan.answers",
            "sqlite3", "socket", "ssl", "urllib.request", "http.client",
            "requests", "httpx",
        )
        if any(name == prefix or name.startswith(prefix + ".") for prefix in excluded):
            raise ImportError("blocked host component: " + name)


sys.meta_path.insert(0, HostBlock())

import iqs_scan.foundation._schema_resources as resources

real_read = resources.read_schema_json


def limited(relative):
    if relative in UNRELATED:
        raise PermissionError("unrelated contract family schema blocked: " + relative)
    assert relative in ALLOWED, "unexpected schema read: " + relative
    return real_read(relative)


resources.read_schema_json = limited

from iqs_scan.foundation import identity_contract as identity  # noqa: E402

assert "iqs_scan.foundation.analysis_subject_contract" not in sys.modules, \\
    "identity family must not import the analysis-subject family"

MARKET_REGISTRY = {
    "US": {"XNAS", "XNYS"}, "JP": {"XTKS"}, "GB": {"XLON"},
    "SG": {"XSES"}, "CN": {"XSHG", "XSHE"}, "HK": {"XHKG"},
}


def validate_entity(value, **kwargs):
    kwargs.setdefault("trusted_market_registry", MARKET_REGISTRY)
    return identity.validate_entity(value, **kwargs)


def provisional_entity_v21():
    return {
        "identity_schema_version": "2.1.0", "identity_state": "provisional",
        "identity_revision": 1, "entity_id": "ENT_11111111-1111-4111-8111-111111111111",
        "canonical_name": "Example issuer", "incorporation_country": None,
        "scope_attestation_id": "ATT_V21", "company_wiki_ref": None,
        "formal_stockwiki_profile": None,
        "securities": [{
            "security_id": "SEC_22222222-2222-4222-8222-222222222222",
            "entity_id": "ENT_11111111-1111-4111-8111-111111111111",
            "security_type": None, "share_class": None, "adr_ratio": None,
            "ordinary_security_ref": None,
        }],
        "listings": [{
            "listing_id": "LST_33333333-3333-4333-8333-333333333333",
            "entity_id": "ENT_11111111-1111-4111-8111-111111111111",
            "security_id": "SEC_22222222-2222-4222-8222-222222222222",
            "market": "US", "exchange_raw": "NYSE ARCA", "exchange_mic": None,
            "ticker_raw": "EXAMPLE", "ticker": "EXAMPLE",
            "currency": None, "listing_status": None,
            "source_binding_ref": "BND_V21", "valid_from": None, "valid_to": None,
        }],
        "segments": [],
    }


def bindings_for_v21(entity):
    return {
        listing["source_binding_ref"]: {
            "binding_ref": listing["source_binding_ref"],
            "source_namespace": "fixture-exchange-master",
            "source_record_id": f"row:{listing['listing_id']}",
            "source_canonical_name": entity["canonical_name"],
            "entity_id": entity["entity_id"], "security_id": listing["security_id"],
            "listing_id": listing["listing_id"], "market": listing["market"],
            "exchange_raw": listing["exchange_raw"], "exchange_mic": listing["exchange_mic"],
            "ticker_raw": listing["ticker_raw"], "ticker": listing["ticker"],
            "valid_from": listing["valid_from"], "valid_to": listing["valid_to"],
            "status": "active",
        }
        for listing in entity["listings"]
    }


def scope_receipt_v21(entity):
    listing = entity["listings"][0]
    binding = bindings_for_v21(entity)[listing["source_binding_ref"]]
    return {
        "receipt_id": entity["scope_attestation_id"],
        "kind": "provisional_scope", "entity_id": entity["entity_id"],
        "identity_revision": entity["identity_revision"], "status": "active",
        "security_id": listing["security_id"], "listing_id": listing["listing_id"],
        "source_binding_ref": listing["source_binding_ref"],
        "source_namespace": binding["source_namespace"],
        "source_record_id": binding["source_record_id"],
        "source_listing": {
            **{field: listing[field] for field in (
                "listing_id", "security_id", "market", "exchange_raw", "exchange_mic",
                "ticker_raw", "ticker", "valid_from", "valid_to"
            )},
            "canonical_name": entity["canonical_name"],
        },
        "known_attributes": {
            "incorporation_country": entity["incorporation_country"],
            "security_type": entity["securities"][0]["security_type"],
            "share_class": entity["securities"][0]["share_class"],
            "currency": listing["currency"], "listing_status": listing["listing_status"],
        },
        "scope": "listed_operating_company", "basis": "user_exact_security_attestation",
        "negative_scope_flag": False, "evidence_ref": "user-selection-v21",
        "actor_id": "USER_1", "recorded_at": "2026-09-28T00:00:00Z",
    }


def expect_value_error(action, fragment):
    try:
        action()
    except ValueError as error:
        assert fragment in str(error), f"wrong reason: {error}"
        return
    raise AssertionError(f"expected ValueError containing {fragment!r}")


def legacy_entity_v1():
    return {
        "entity_id": "ENT_BYD_COMPANY",
        "canonical_name": "比亚迪股份有限公司",
        "incorporation_country": "CN",
        "company_wiki_ref": None,
        "formal_stockwiki_profile": None,
        "securities": [{
            "security_id": "SEC_002594_SZ", "entity_id": "ENT_BYD_COMPANY",
            "market": "CN", "exchange": "SZSE", "ticker": "002594",
            "currency": "CNY", "security_type": "ordinary", "adr_ratio": None,
            "ordinary_security_ref": None, "listing_status": "active",
        }],
        "segments": [],
    }


# Legal original v2.1 provisional identity validates with trusted context.
entity = provisional_entity_v21()
receipt = scope_receipt_v21(entity)
validate_entity(
    entity,
    trusted_identity_receipts={receipt["receipt_id"]: receipt},
    trusted_source_bindings=bindings_for_v21(entity),
)

# Illegal: a scope receipt bound to another listing is refused.
tampered = scope_receipt_v21(entity)
tampered["listing_id"] = "LST_99999999-9999-4999-8999-999999999999"
expect_value_error(
    lambda: validate_entity(
        entity,
        trusted_identity_receipts={tampered["receipt_id"]: tampered},
        trusted_source_bindings=bindings_for_v21(entity),
    ),
    "provisional scope has no positive listing qualification",
)

# Historical listing: delisted row matches a retired owner binding.
delisted = provisional_entity_v21()
listing = delisted["listings"][0]
listing.update({"listing_status": "delisted", "valid_from": "2020-01-01T00:00:00Z",
                "valid_to": "2025-01-01T00:00:00Z"})
delisted_receipt = scope_receipt_v21(delisted)
delisted_bindings = bindings_for_v21(delisted)
delisted_bindings[listing["source_binding_ref"]].update({
    "valid_from": listing["valid_from"], "valid_to": listing["valid_to"], "status": "retired",
})
validate_entity(
    delisted,
    trusted_identity_receipts={delisted_receipt["receipt_id"]: delisted_receipt},
    trusted_source_bindings=delisted_bindings,
)
delisted_bindings[listing["source_binding_ref"]]["status"] = "active"
expect_value_error(
    lambda: validate_entity(
        delisted,
        trusted_identity_receipts={delisted_receipt["receipt_id"]: delisted_receipt},
        trusted_source_bindings=delisted_bindings,
    ),
    "source binding differs",
)

# Historical v1 read path stays available and tolerates v2.1 entity fields (IQS-G15).
identity.validate_legacy_entity_read(legacy_entity_v1())
identity.validate_legacy_entity_read(provisional_entity_v21())
bad_v21_owner = provisional_entity_v21()
bad_v21_owner["securities"][0]["entity_id"] = "ENT_88888888-8888-4888-8888-888888888888"
expect_value_error(
    lambda: identity.validate_legacy_entity_read(bad_v21_owner),
    "belongs to another entity",
)

# Sourced group relationship: legal row accepted, self relation refused.
relationship = {
    "relationship_id": "REL_99999999-9999-4999-8999-999999999999",
    "from_entity_id": "ENT_11111111-1111-4111-8111-111111111111",
    "to_entity_id": "ENT_88888888-8888-4888-8888-888888888888",
    "relationship_type": "controlled_by", "verification_status": "verified",
    "source_namespace": "official-register", "source_record_id": "record:1",
    "evidence_ref": "https://example.org/relationship",
    "valid_from": "2020-01-01T00:00:00Z", "valid_to": None,
}
identity.validate_entity_relationship(relationship)
expect_value_error(
    lambda: identity.validate_entity_relationship(
        {**relationship, "to_entity_id": relationship["from_entity_id"]}),
    "cannot relate an entity to itself",
)

# Rename event plus before/after snapshots explain the exact change.
before = provisional_entity_v21()
after = deepcopy(before)
after["identity_revision"] = 2
after["canonical_name"] = "Renamed issuer"
rename = {
    "event_id": "EVT_aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
    "entity_id": before["entity_id"], "from_revision": 1, "to_revision": 2,
    "event_type": "renamed", "effective_at": "2026-01-01T00:00:00Z",
    "recorded_at": "2026-02-01T00:00:00Z", "source_namespace": "registry",
    "source_record_id": "R4", "evidence_ref": "https://example.org/rename",
    "actor_id": None, "related_entity_ids": [],
    "affected_security_ids": [before["securities"][0]["security_id"]],
    "affected_listing_ids": [before["listings"][0]["listing_id"]],
    "listing_id": None, "security_id": None, "field_path": "canonical_name",
    "old_value": before["canonical_name"], "new_value": after["canonical_name"],
    "reason": "Official name change.",
}
identity.validate_identity_transition(rename, before, after)
expect_value_error(
    lambda: identity.validate_identity_transition(
        {**rename, "affected_security_ids": []}, before, after),
    "rename affected IDs must exactly cover",
)

# The frozen identity schema stays untouched by a wire-profile dialect.
original = deepcopy(identity.IDENTITY_SCHEMA)
identity.identity_schema_for_wire_profile("stockwiki-g2b/1.0.0")
assert identity.IDENTITY_SCHEMA == original, "wire profile mutated the frozen schema"
assert identity.identity_cli_request_schema(), "identity CLI request schema readable"
expect_value_error(
    lambda: identity.identity_schema_for_wire_profile("stockwiki-g2b/9.9.9"),
    "unknown identity wire profile",
)

print("identity family owner: all checks passed")
'''

SUBJECT_HOST = '''
import hashlib
import json
import sys
from copy import deepcopy

sys.path.insert(0, sys.argv[1])

UNRELATED = {
    "quick_scan/score.schema.json", "quick_scan/work.schema.json",
    "observation-v2.schema.json", "observation.schema.json",
    "answer-content.schema.json", "quick_scan/metric.schema.json",
    "quick_scan/rule.schema.json", "quick_scan/query.schema.json",
    "quick_scan/exchange.schema.json",
    "quick_scan/identity-wire-profile.schema.json",
    "quick_scan/identity-wire-profile-1.1.schema.json",
    "quick_scan/identity-cli-request.schema.json",
}
ALLOWED = {"quick_scan/identity.schema.json"}


class HostBlock:
    def find_spec(self, name, path=None, target=None):
        excluded = (
            "iqs_scan.workbench", "iqs_scan.execution", "iqs_scan.providers",
            "iqs_scan.experiments", "iqs_scan.acceptance", "iqs_scan.tools",
            "iqs_scan.query", "iqs_scan.questions", "iqs_scan.answers",
            "sqlite3", "socket", "ssl", "urllib.request", "http.client",
            "requests", "httpx",
        )
        if any(name == prefix or name.startswith(prefix + ".") for prefix in excluded):
            raise ImportError("blocked host component: " + name)


sys.meta_path.insert(0, HostBlock())

import iqs_scan.foundation._schema_resources as resources

real_read = resources.read_schema_json


def limited(relative):
    if relative in UNRELATED:
        raise PermissionError("unrelated contract family schema blocked: " + relative)
    assert relative in ALLOWED, "unexpected schema read: " + relative
    return real_read(relative)


resources.read_schema_json = limited

from iqs_scan.foundation import analysis_subject_contract as subject  # noqa: E402

assert "iqs_scan.foundation.identity_contract" not in sys.modules, \\
    "analysis-subject family must not import the identity family"


def analysis_subject_v10():
    issuer_id = "ENT_11111111-1111-4111-8111-111111111111"
    return {
        "analysis_subject_schema_version": "1.0.0",
        "analysis_subject_id": "ASJ_99999999-9999-4999-8999-999999999999",
        "analysis_subject_revision": 1, "display_name": "Example reporting group",
        "primary_issuer_id": issuer_id, "anchor_listing_id": None,
        "scope_kind": "consolidated_reporting_group",
        "scope_as_of": "2026-06-30T00:00:00Z", "perimeter_coverage": "not_enumerated",
        "memberships": [{
            "entity_id": issuer_id, "role": "primary_issuer", "valid_from": None,
            "valid_to": None, "evidence_ref": "https://example.org/annual-report",
        }],
    }


def trusted_perimeter_receipts(*subjects):
    return {
        f"{item['analysis_subject_id']}@{item['analysis_subject_revision']}": {
            "receipt_id": f"RPR_{item['analysis_subject_revision']}",
            "analysis_subject_id": item["analysis_subject_id"],
            "analysis_subject_revision": item["analysis_subject_revision"],
            "primary_issuer_id": item["primary_issuer_id"],
            "status": "verified", "evidence_ref": "https://example.org/audited-report",
            "perimeter_sha256": subject.analysis_subject_perimeter_sha256(item),
        }
        for item in subjects
        if item["scope_kind"] == "consolidated_reporting_group"
    }


def expect_value_error(action, fragment):
    try:
        action()
    except ValueError as error:
        assert fragment in str(error), f"wrong reason: {error}"
        return
    raise AssertionError(f"expected ValueError containing {fragment!r}")


# Legal consolidated subject with its exact trusted perimeter receipt.
primary_id = "ENT_11111111-1111-4111-8111-111111111111"
base = analysis_subject_v10()
subject.validate_analysis_subject(
    base, trusted_issuer_states={primary_id: "verified"},
    trusted_reporting_perimeter_receipts=trusted_perimeter_receipts(base),
)

# Illegal: missing or stale receipt, or absent issuer registry.
expect_value_error(
    lambda: subject.validate_analysis_subject(
        base, trusted_issuer_states={primary_id: "verified"}),
    "trusted reporting-perimeter receipt",
)
stale = trusted_perimeter_receipts(base)
stale[f"{base['analysis_subject_id']}@{base['analysis_subject_revision']}"][
    "perimeter_sha256"] = "0" * 64
expect_value_error(
    lambda: subject.validate_analysis_subject(
        base, trusted_issuer_states={primary_id: "verified"},
        trusted_reporting_perimeter_receipts=stale),
    "trusted reporting-perimeter receipt",
)
expect_value_error(
    lambda: subject.validate_analysis_subject(base, trusted_issuer_states={}),
    "trusted issuer registry",
)

# Provisional subject stays exact-listing scoped and cannot expand.
provisional_subject = analysis_subject_v10()
provisional_subject.update({
    "scope_kind": "provisional_listing_scope", "perimeter_coverage": "not_applicable",
    "anchor_listing_id": "LST_33333333-3333-4333-8333-333333333333",
    "memberships": [{
        "entity_id": primary_id, "role": "primary_issuer",
        "valid_from": None, "valid_to": None, "evidence_ref": "receipt://ATT_V21",
    }],
})
subject.validate_analysis_subject(
    provisional_subject, trusted_issuer_states={primary_id: "provisional"},
    trusted_listing_to_issuer={"LST_33333333-3333-4333-8333-333333333333": primary_id},
)
expect_value_error(
    lambda: subject.validate_analysis_subject(
        {**provisional_subject,
         "anchor_listing_id": "LST_44444444-4444-4444-8444-444444444444"},
        trusted_issuer_states={primary_id: "provisional"},
        trusted_listing_to_issuer={"LST_33333333-3333-4333-8333-333333333333": primary_id}),
    "does not belong to the provisional issuer",
)

# The perimeter hash is deterministic and equals canonical JSON bytes.
first = subject.analysis_subject_perimeter_sha256(base)
assert first == subject.analysis_subject_perimeter_sha256(base)
canonical = json.dumps(subject.analysis_subject_perimeter_snapshot(base),
                       ensure_ascii=False, sort_keys=True,
                       separators=(",", ":"), allow_nan=False).encode("utf-8")
assert first == hashlib.sha256(canonical).hexdigest(), "perimeter hash drifted"

# Reporting-scope change: perimeter event explains the exact snapshot change.
after = deepcopy(base)
after["analysis_subject_revision"] = 2
additional_member = {
    "entity_id": "ENT_88888888-8888-4888-8888-888888888888",
    "role": "consolidated_subsidiary", "valid_from": None, "valid_to": None,
    "evidence_ref": "https://example.org/new-perimeter",
}
after["memberships"].append(additional_member)
after["perimeter_coverage"] = "complete_as_disclosed"
issuer_states = {primary_id: "verified", additional_member["entity_id"]: "verified"}
perimeter_event = {
    "event_id": "ASE_aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
    "analysis_subject_id": "ASJ_99999999-9999-4999-8999-999999999999",
    "from_revision": 1, "to_revision": 2, "event_type": "perimeter_changed",
    "effective_at": "2026-01-01T00:00:00Z", "recorded_at": "2026-02-01T00:00:00Z",
    "affected_entity_ids": [additional_member["entity_id"]],
    "evidence_ref": "https://example.org/new-perimeter", "reason": "New annual report scope.",
    "old_value": subject.analysis_subject_perimeter_sha256(base),
    "new_value": subject.analysis_subject_perimeter_sha256(after),
}
subject.validate_analysis_subject_event(perimeter_event)
subject.validate_analysis_subject_transition(
    perimeter_event, base, after, trusted_issuer_states=issuer_states,
    trusted_reporting_perimeter_receipts=trusted_perimeter_receipts(base, after),
)
expect_value_error(
    lambda: subject.validate_analysis_subject_event(
        {**perimeter_event, "to_revision": 3}),
    "exactly one revision",
)
expect_value_error(
    lambda: subject.validate_analysis_subject_transition(
        {**perimeter_event, "affected_entity_ids": [base["primary_issuer_id"]]},
        base, after, trusted_issuer_states=issuer_states,
        trusted_reporting_perimeter_receipts=trusted_perimeter_receipts(base, after)),
    "affected entities do not match",
)

# Primary-issuer change: pure role swap between two verified issuers.
alternate_primary = "ENT_77777777-7777-4777-8777-777777777777"
primary_before = analysis_subject_v10()
primary_before["memberships"].extend([
    {"entity_id": additional_member["entity_id"], "role": "consolidated_subsidiary",
     "valid_from": None, "valid_to": None, "evidence_ref": "https://example.org/member-c"},
    {"entity_id": alternate_primary, "role": "consolidated_subsidiary",
     "valid_from": None, "valid_to": None, "evidence_ref": "https://example.org/member-d"},
])
primary_after = deepcopy(primary_before)
primary_after["analysis_subject_revision"] = 2
primary_after["primary_issuer_id"] = alternate_primary
next(m for m in primary_after["memberships"] if m["entity_id"] == primary_before[
    "primary_issuer_id"])["role"] = "consolidated_subsidiary"
next(m for m in primary_after["memberships"] if m["entity_id"] == alternate_primary)[
    "role"] = "primary_issuer"
primary_event = {
    **perimeter_event, "event_type": "primary_issuer_changed",
    "affected_entity_ids": [primary_before["primary_issuer_id"], alternate_primary],
    "old_value": primary_before["primary_issuer_id"], "new_value": alternate_primary,
}
primary_states = {entity_id: "verified" for entity_id in (
    primary_before["primary_issuer_id"], additional_member["entity_id"], alternate_primary,
)}
subject.validate_analysis_subject_transition(
    primary_event, primary_before, primary_after, trusted_issuer_states=primary_states,
    trusted_reporting_perimeter_receipts=trusted_perimeter_receipts(
        primary_before, primary_after),
)
altered_third_party = deepcopy(primary_after)
next(m for m in altered_third_party["memberships"] if m["entity_id"] == additional_member[
    "entity_id"])["evidence_ref"] = "https://example.org/changed-member-c"
expect_value_error(
    lambda: subject.validate_analysis_subject_transition(
        primary_event, primary_before, altered_third_party,
        trusted_issuer_states=primary_states,
        trusted_reporting_perimeter_receipts=trusted_perimeter_receipts(
            primary_before, altered_third_party)),
    "primary-issuer event does not explain",
)

print("analysis-subject family owner: all checks passed")
'''

FACADE_HOST = '''
import sys

sys.path.insert(0, sys.argv[1])

UNRELATED = {
    "quick_scan/score.schema.json", "quick_scan/work.schema.json",
    "observation-v2.schema.json", "observation.schema.json",
    "answer-content.schema.json", "quick_scan/metric.schema.json",
    "quick_scan/rule.schema.json", "quick_scan/query.schema.json",
    "quick_scan/exchange.schema.json",
}

import iqs_scan.foundation._schema_resources as resources

real_read = resources.read_schema_json


def limited(relative):
    if relative in UNRELATED:
        raise PermissionError("unrelated contract family schema blocked: " + relative)
    return real_read(relative)


resources.read_schema_json = limited

from iqs_scan.foundation.contract_validation import validate_entity  # noqa: F401,E402

raise AssertionError("facade served identity validation without unrelated families")
'''


def run_spec(source: str, tmp_path: Path) -> str:
    result = subprocess.run(
        [sys.executable, "-I", "-B", "-X", "utf8", "-c", source, str(SCRIPTS)],
        cwd=tmp_path, text=True, encoding="utf-8", capture_output=True, timeout=60,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0), check=False,
    )
    return result


def test_identity_family_owner_validates_without_unrelated_family_schemas(tmp_path):
    result = run_spec(IDENTITY_HOST, tmp_path)
    assert result.returncode == 0, result.stderr


def test_subject_family_owner_validates_without_unrelated_family_schemas(tmp_path):
    result = run_spec(SUBJECT_HOST, tmp_path)
    assert result.returncode == 0, result.stderr


def test_facade_still_needs_its_combined_families(tmp_path):
    """The published facade keeps loading every family it owns; owners are the isolation path."""
    result = run_spec(FACADE_HOST, tmp_path)
    assert result.returncode != 0
    assert "unrelated contract family schema blocked: quick_scan/score.schema.json" in result.stderr


def test_published_entry_forwards_public_contracts_to_family_owners():
    sys.path.insert(0, str(SCRIPTS))
    import jsonschema

    from iqs_scan.foundation import _domain_exports, analysis_subject_contract, api
    from iqs_scan.foundation import contract_validation as cv
    from iqs_scan.foundation import identity_contract as identity

    assert cv.validate_entity is identity.validate_entity
    assert cv.validate_analysis_subject is analysis_subject_contract.validate_analysis_subject
    assert cv.identity_cli_request_schema is identity.identity_cli_request_schema
    assert cv.identity_schema_for_wire_profile is identity.identity_schema_for_wire_profile
    assert api.validate_entity is identity.validate_entity
    assert api.validate_analysis_subject is analysis_subject_contract.validate_analysis_subject
    assert api.identity_cli_request_schema is _domain_exports.identity_cli_request_schema
    assert cv.JsonSchemaValidationError is jsonschema.ValidationError
    assert cv.IDENTITY_SCHEMA is identity.IDENTITY_SCHEMA
    assert cv.API_PROTOCOL == "iqs.content-contract-api/1.0.0"
    assert cv.PUBLIC_API_EXPORTS == frozenset({
        "API_PROTOCOL", "PUBLIC_API_EXPORTS", "JsonSchemaValidationError",
        "validate_parsed_answer", "validate_entity", "identity_schema_for_wire_profile",
        "identity_cli_request_schema",
        "validate_analysis_subject", "validate_work_item",
    })
