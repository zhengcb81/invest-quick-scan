"""Bind verified search receipts to a task exposure and checkpoint field.

Offline only. The checkpoint binding is a hash over canonical receipts; the
engine may store that hash, but this module never authorizes a send.
"""
from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path

from iqs_scan.foundation import api as receipts

_LOGGER = logging.getLogger(__name__)
PROTOCOL = "iqs.search_checkpoint_binding/1.0.0"


def canonical_sha256(value):
    return receipts.search_receipt_sha256(value)


def _extract_search_limits(profile):
    """Extract optional standard search budget limits without requiring exposure approval JSON."""
    if not isinstance(profile, dict):
        return {}, None
    candidates = [profile]
    execution = profile.get("execution_profile")
    if isinstance(execution, dict):
        candidates.append(execution)
        for key in ("search_policy", "search_exposure"):
            sub = execution.get(key)
            if isinstance(sub, dict):
                candidates.append(sub)
    for key in ("search_policy", "search_exposure"):
        sub = profile.get(key)
        if isinstance(sub, dict):
            candidates.append(sub)
    exposure = profile.get("search_exposure")
    if not isinstance(exposure, dict) and isinstance(execution, dict):
        exposure = execution.get("search_exposure")
    limits = {}
    for source in candidates:
        if "max_queries" not in limits:
            for field in ("max_search_queries_per_session", "max_search_queries"):
                val = source.get(field)
                if isinstance(val, int) and not isinstance(val, bool):
                    limits["max_queries"] = val
                    break
        if "max_cost" not in limits:
            val = source.get("max_search_cost_micros")
            if isinstance(val, int) and not isinstance(val, bool):
                limits["max_cost"] = val
        if "currency" not in limits:
            val = source.get("currency")
            if isinstance(val, str) and val:
                limits["currency"] = val
    return limits, exposure if isinstance(exposure, dict) else None


def bind(profile, receipt_rows, *, checkpoint=None):
    limits, exposure = _extract_search_limits(profile)
    errors = []
    if not isinstance(receipt_rows, list):
        return dict(protocol=PROTOCOL, status="rejected", errors=["receipts_must_be_list"])
    if not receipt_rows:
        return dict(protocol=PROTOCOL, status="rejected", errors=["receipts_required"])
    limit = limits.get("max_queries")
    if limit is not None and len(receipt_rows) > limit:
        errors.append("receipt_count_exceeds_exposure")
    max_cost = limits.get("max_cost")
    expected_currency = limits.get("currency")
    total_cost = 0
    checked = []
    for row in receipt_rows:
        try:
            receipts.validate_search_receipt(
                row,
                max_search_cost_micros=max_cost,
                currency=expected_currency,
            )
        except Exception as error:
            _LOGGER.debug("Search receipt validation failed", exc_info=True)
            errors.append("receipt_invalid:" + str(error).splitlines()[0])
            continue
        total_cost += row["cost_micros"]
        checked.append(row)
    if max_cost is not None and total_cost > max_cost:
        errors.append("receipt_cost_exceeds_exposure")
    if not any(row.get("status") == "ok" for row in checked):
        errors.append("receipts_without_ok_result")
    hashes = [canonical_sha256(row) for row in checked]
    if len(set(hashes)) != len(hashes):
        errors.append("duplicate_receipts")
    receipts_sha256 = canonical_sha256(hashes)
    if checkpoint is not None:
        if (
            not isinstance(checkpoint, dict)
            or not isinstance(checkpoint.get("search_receipts_sha256"), str)
            or len(checkpoint["search_receipts_sha256"]) != 64
        ):
            errors.append("checkpoint_receipts_sha256_required")
        elif checkpoint["search_receipts_sha256"] != receipts_sha256:
            errors.append("checkpoint_receipts_hash_mismatch")
    currency = expected_currency or (checked[0].get("currency") if checked else None)
    return dict(
        protocol=PROTOCOL,
        status="bound" if not errors else "rejected",
        exposure_sha256=canonical_sha256(exposure) if exposure is not None else None,
        receipt_count=len(checked),
        total_cost_micros=total_cost,
        currency=currency,
        receipts_sha256=receipts_sha256,
        errors=errors,
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--profile", type=Path)
    parser.add_argument("--receipts", required=True, type=Path)
    parser.add_argument("--checkpoint", type=Path)
    args = parser.parse_args(argv)
    profile = json.loads(args.profile.read_text(encoding="utf-8")) if args.profile else {}
    rows = json.loads(args.receipts.read_text(encoding="utf-8"))
    checkpoint = json.loads(args.checkpoint.read_text(encoding="utf-8")) if args.checkpoint else None
    result = bind(profile, rows, checkpoint=checkpoint)
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0 if result["status"] == "bound" else 2
