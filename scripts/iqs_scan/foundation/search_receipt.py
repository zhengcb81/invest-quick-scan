"""Build and validate a verified search receipt from a provider response.

Offline only. The receipt binds the raw provider response hash to an owner
search exposure; it never treats a search result as an accepted answer.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import logging
from pathlib import Path

from jsonschema import Draft202012Validator

from ._schema_resources import read_schema_json

_LOGGER = logging.getLogger(__name__)
API_PROTOCOL = "iqs.search-receipt-api/1.0.0"
PUBLIC_API_EXPORTS = frozenset({
    "API_PROTOCOL", "PUBLIC_API_EXPORTS", "utc_now", "canonical_sha256",
    "from_response", "validate",
})
SCHEMA = read_schema_json("quick_scan/search-receipt-v1.schema.json")
VALIDATOR = Draft202012Validator(SCHEMA)


def utc_now():
    from datetime import datetime, timezone

    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def canonical_sha256(value):
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def from_response(
    raw,
    *,
    exposure=None,
    policy_sha256=None,
    provider,
    route_id,
    query,
    requested_at,
    completed_at,
    cost_micros,
    currency=None,
    max_search_cost_micros=None,
):
    if not isinstance(raw, (bytes, bytearray, str)):
        raise ValueError("search_response_must_be_bytes_or_text")
    try:
        payload = json.loads(raw.decode("utf-8") if isinstance(raw, (bytes, bytearray)) else raw)
    except (UnicodeError, json.JSONDecodeError) as error:
        raise ValueError("search_response_not_strict_json") from error
    rows = payload.get("results") if isinstance(payload, dict) else None
    if not isinstance(rows, list):
        raise ValueError("search_response_results_required")
    results = []
    for row in rows:
        if not isinstance(row, dict) or not isinstance(row.get("url"), str) or not isinstance(row.get("title"), str):
            raise ValueError("search_response_result_invalid")
        score = row.get("rerank_score", 0)
        if isinstance(score, bool) or not isinstance(score, (int, float)):
            raise ValueError("search_response_rerank_score_invalid")
        item = {
            "title": row["title"],
            "url": row["url"],
            "snippet": row.get("snippet") or "",
            "rerank_score": float(score),
        }
        if isinstance(row.get("summary"), str):
            item["summary"] = row["summary"]
        if isinstance(row.get("content"), str):
            item["content"] = row["content"]
        results.append(item)
    resolved_currency = currency
    if resolved_currency is None and isinstance(exposure, dict):
        resolved_currency = exposure.get("currency")
    if not isinstance(resolved_currency, str) or not resolved_currency:
        resolved_currency = "USD"
    receipt = {
        "protocol": "iqs.search_receipt/1.0.0",
        "exposure_sha256": canonical_sha256(exposure) if isinstance(exposure, dict) else None,
        "policy_sha256": policy_sha256,
        "provider": provider,
        "route_id": route_id,
        "query": query,
        "requested_at": requested_at,
        "completed_at": completed_at,
        "status": "ok" if results else "empty",
        "results": results,
        "result_count": len(results),
        "cost_micros": cost_micros,
        "currency": resolved_currency,
        "response_sha256": hashlib.sha256(raw if isinstance(raw, (bytes, bytearray)) else raw.encode("utf-8")).hexdigest(),
    }
    validate(
        receipt,
        exposure=exposure,
        max_search_cost_micros=max_search_cost_micros,
        currency=currency,
    )
    return receipt


def validate(receipt, *, exposure=None, max_search_cost_micros=None, currency=None):
    VALIDATOR.validate(receipt)
    if receipt["completed_at"] < receipt["requested_at"]:
        raise ValueError("search_receipt_time_order_invalid")
    cost_cap = max_search_cost_micros
    expected_currency = currency
    if isinstance(exposure, dict):
        if cost_cap is None and isinstance(exposure.get("max_search_cost_micros"), int) and not isinstance(exposure.get("max_search_cost_micros"), bool):
            cost_cap = exposure["max_search_cost_micros"]
        if expected_currency is None and isinstance(exposure.get("currency"), str) and exposure["currency"]:
            expected_currency = exposure["currency"]
    if cost_cap is not None and receipt["cost_micros"] > cost_cap:
        raise ValueError("search_receipt_cost_exceeds_exposure")
    if expected_currency is not None and receipt["currency"] != expected_currency:
        raise ValueError("search_receipt_currency_mismatch")
    if receipt["status"] == "ok" and receipt["result_count"] != len(receipt["results"]):
        raise ValueError("search_receipt_result_count_mismatch")
    return receipt


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--receipt", required=True, type=Path)
    parser.add_argument("--exposure", type=Path)
    args = parser.parse_args(argv)
    receipt = json.loads(args.receipt.read_text(encoding="utf-8"))
    exposure = json.loads(args.exposure.read_text(encoding="utf-8")) if args.exposure else None
    try:
        validate(receipt, exposure=exposure)
    except Exception as error:
        _LOGGER.debug("Search receipt CLI validation rejected", exc_info=True)
        print(json.dumps({"protocol": "iqs.search_receipt.validation/1.0.0", "status": "rejected",
                          "errors": [str(error).splitlines()[0]]}, ensure_ascii=False))
        return 2
    print(json.dumps({"protocol": "iqs.search_receipt.validation/1.0.0", "status": "valid",
                      "result_count": receipt["result_count"], "receipt_status": receipt["status"]},
                     ensure_ascii=False))
    return 0
