"""A public paged pool projection can be larger than its old DTO quota."""

from copy import deepcopy

import pytest

from iqs_scan.foundation.api import canonical_bytes
from iqs_scan.query import query_pool_contract as pool
from iqs_scan.query.query_contract_cli import MAX_BYTES as MAX_TRANSPORT_BYTES
from iqs_scan.query.query_contract import observation_variant_key
from test_query_contract_v2 import SUBJECT, _query_cli, digest, observation

STORE = "POOL_PAGE_FIXTURE"
DAY = "2026-10-09"
READ_AT = "2026-10-10T09:00:00Z"


def frozen_page():
    fields = [f"IQS_{number:03d}" for number in range(1, 181)]
    selection = dict(field_ids=fields, information_cutoff=DAY, model_filter=None)
    request = dict(
        message_type="request", schema_version="2.1.0", operation="search",
        request_id="synthetic-pool-page", consumer_id="invest-quick-scan", requested_at=READ_AT,
        payload=dict(universe_id="synthetic-owner-pool", **selection,
                     view="all_relevant", page_size=100, snapshot_id=None, cursor=None,
                     filters=dict(text="", markets=[], industries=[], stages=[],
                                  company_types=[], score_policy=None)),
    )

    variants = {}
    references = []
    for field in fields:
        original = observation()
        original.update(field_id=field, question_id=field)
        key = observation_variant_key(original)
        shared = [value for axis, value in enumerate(key) if axis not in {0, 12, 13, 14}]
        definition = dict(protocol="stockwiki.c06_shared_caliber/1.0.0",
                          cohort=original["cohort"], variant_key=shared)
        variant_id = digest(definition)
        variants[variant_id] = definition
        references.append(dict(
            field_id=field, question_id=field, status="scored", score=8, information_cutoff=DAY,
            observed_at=READ_AT, provider=original["execution"]["provider"],
            model_resolved=original["execution"]["model_resolved"], check_level="unverified_model_output",
            check_level_receipt_id=None, evidence_review_status="unreviewed", qualification_status="review_pending",
            variant_id=variant_id, validity_status="not_assessed",
        ))

    rows = []
    for company in range(1, 102):
        issuer = f"ENT_{company:08x}-1111-4111-8111-111111111111"
        subject = dict(SUBJECT, entity_id=issuer, primary_issuer_id=issuer, scope_id=issuer,
                       analysis_subject_id=f"ASJ_{company:08x}-2222-4222-8222-222222222222")
        originals = [
            dict(ref, observation_id="obs_" + digest([issuer, ref["field_id"]]),
                 payload_sha256=digest([subject, ref]))
            for ref in references
        ]
        rows.append(dict(subject_ref=subject, canonical_name=f"Offline fixture {company}",
                         observation_refs=originals, scope_kind="consolidated_reporting_perimeter",
                         perimeter_coverage="complete", scope_as_of=DAY, identity_state="verified",
                         securities=[], scan_enabled=True, member_version=1))

    marks = [dict(namespace=namespace, status="available", sequence=1, read_at=READ_AT)
             for namespace in ("universe", "identity", "analysis_subjects", "observations")]
    coverage = dict(status="complete", requested_field_ids=fields,
                    covered_field_ids=fields, missing_field_ids=[])
    index = dict(
        protocol="stockwiki.c06_pool_index/1.1.0", universe_id=request["payload"]["universe_id"],
        selection=selection, owner_store_id=STORE, active_entity_count=len(rows),
        rows=rows, variants=variants, missing_entity_ids=[], missing_subject_refs=[],
        profile_batch_count=101, read_at=READ_AT, source_watermarks=marks,
        source_consistency="sequential_owner_reads", status="ok", coverage=coverage,
        c06_envelope_validated=False, original_profile_envelopes_validated=True,
        financial_accuracy_proven=False, facts_producer_ready=False, API_requests=0,
    )
    index["content_sha256"] = digest(index)
    index["snapshot_id"] = "pool1_" + index["content_sha256"]
    query_hash = pool.query_sha256(request)
    capture = pool.capture_id(index, query_hash)
    page = [dict(row, selection_outcome="not_requested", selection_explanations=[]) for row in rows[:100]]
    result = dict(
        status="ok", rows=page, calibers=variants, total_subject_count=len(rows), matched_subject_count=len(rows),
        condition_counts={"pass": 0, "fail": 0, "unknown": 0}, coverage=coverage, next_cursor="opaque-owner-cursor",
        candidate_set=None, screening_coverage_status="not_requested", financial_accuracy_proven=False,
        facts_producer_ready=False, full_C06_milestone_accepted=False, API_requests=0,
        watermark=dict(store_id=STORE, snapshot_id=capture, query_sha256=query_hash,
                       pool_index_sha256=index["content_sha256"], read_at=READ_AT,
                       source_watermarks=marks, source_consistency="sequential_owner_reads"),
    )
    response = dict(message_type="response", schema_version="2.1.0", operation="search",
                    request_id=request["request_id"], response_at=READ_AT, result=result)
    return dict(response=response, request=request, index=index, selected_rows=page, store_id=STORE)


def test_public_pool_page_returns_full_available_response_below_transport_budget(tmp_path):
    packet = frozen_page()
    response = packet["response"]
    encoded = pool.module_contract.canonical_bytes
    assert 8 * 1024 * 1024 < len(canonical_bytes(response))
    assert len(canonical_bytes(packet)) < MAX_TRANSPORT_BYTES
    assert pool.MAX_INDEX_BYTES is None or len(canonical_bytes(packet["index"])) < pool.MAX_INDEX_BYTES
    code, envelope = _query_cli(tmp_path, "pool-response", packet)
    assert code == 0, envelope
    assert envelope["result"] == response
    assert len(response["result"]["rows"]) == 100
    assert sum(len(row["observation_refs"]) for row in response["result"]["rows"]) == 18_000
    assert response["result"]["total_subject_count"] == 101
    assert response["result"]["next_cursor"] == "opaque-owner-cursor"
    assert envelope["API_requests"] == envelope["database_writes"] == 0
    assert response["result"]["financial_accuracy_proven"] is False

    altered = deepcopy(response)
    altered["result"]["rows"][0]["observation_refs"][0]["payload_sha256"] = "0" * 64
    with pytest.raises(ValueError, match="pool_response_row_mismatch"):
        pool.validate_response(**{**packet, "response": altered})
