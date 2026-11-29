"""Read-only preflight for search-backed portable observation packages (1.2.0)."""

from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

from ..foundation.api import RuntimeArgumentParser, record_operation_failure
from .stockqa_receipt_lookup import ReceiptLookupUnavailable, StockQAReceiptLookup


SHA256 = re.compile(r"[0-9a-f]{64}")


def _read_json(path: Path):
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _check_item(observation: dict) -> tuple[list[str], str | None]:
    problems: list[str] = []
    answer = observation.get("answer") or {}
    execution = observation.get("execution") or {}
    if observation.get("schema_version") != "1.2.0":
        problems.append("schema_not_1_2_0")
    if observation.get("task_mode") != "primary":
        problems.append("task_mode_not_primary")
    if not isinstance(answer, dict) or not isinstance(execution, dict):
        return problems + ["observation_invalid"], None

    status, score = answer.get("status"), answer.get("score")
    if status == "scored" and not (type(score) is int and 1 <= score <= 10):
        problems.append("scored_score_invalid")
    if status != "scored" and score is not None:
        problems.append("score_without_scored")
    evidence = answer.get("evidence")
    evidence = [entry for entry in evidence if isinstance(entry, dict)] if isinstance(evidence, list) else []
    if not evidence:
        problems.append("evidence_empty")
    for entry in evidence:
        url, eid = entry.get("url"), entry.get("id")
        if not (isinstance(url, str) and url.startswith("https://")):
            problems.append("evidence_url_invalid")
        elif eid != "src_" + hashlib.sha256(url.encode("utf-8")).hexdigest()[:16]:
            problems.append("evidence_id_not_canonical")
    if execution.get("search_status") != "executed":
        return problems, None
    for key in ("prompt_sha256", "request_payload_sha256"):
        value = execution.get(key)
        if not (isinstance(value, str) and SHA256.fullmatch(value)):
            problems.append("execution_" + key + "_missing")
    receipt = execution.get("search_receipt_id")
    if not isinstance(receipt, str) or not receipt:
        problems.append("search_receipt_missing")
    return problems, receipt if not problems else None


def preflight(packages, lookup_receipts):
    """Evaluate local facts, then answer only unresolved receipt questions at their owner."""
    results = []
    pending = []
    receipt_issue = None
    for path, package in packages:
        items = package.get("items") if isinstance(package, dict) else None
        problems: list[str] = []
        if not isinstance(items, list) or not items:
            problems.append("items_empty")
            items = []
        first = {}
        for index, item in enumerate(items):
            observation = item.get("observation") if isinstance(item, dict) else None
            if not isinstance(observation, dict):
                problems.append(f"item[{index}]:observation_missing")
                continue
            if index == 0:
                first = observation
            errors, reference = _check_item(observation)
            problems.extend(f"item[{index}]:{error}" for error in errors)
            if reference is not None:
                pending.append((problems, index, reference))
        results.append({
            "package": str(path), "observation_id": first.get("observation_id"),
            "question_id": first.get("question_id"), "items": len(items), "problems": problems,
        })
    if pending:
        references = tuple(dict.fromkeys(reference for _, _, reference in pending))
        try:
            found = lookup_receipts(references)
        except ReceiptLookupUnavailable as error:
            receipt_issue = error
            for errors, index, _ in pending:
                errors.append(f"item[{index}]:search_receipt_lookup_unavailable")
        else:
            for errors, index, reference in pending:
                if reference not in found:
                    errors.append(f"item[{index}]:search_receipt_not_found")
    for result in results:
        result["result"] = "fail" if result["problems"] else "pass"
    return results, receipt_issue


def main() -> int:
    parser = RuntimeArgumentParser(description=__doc__)
    parser.add_argument("packages", nargs="+", type=Path)
    parser.add_argument("--work", type=Path, help="StockQA-owned native ledger for executed search receipts.")
    parser.add_argument("--stockqa-inspect", type=Path, help="Path to the StockQA receipt inspection executable.")
    parser.add_argument("--json", type=Path)
    args = parser.parse_args()
    try:
        results, receipt_issue = preflight(
            ((path, _read_json(path)) for path in args.packages),
            StockQAReceiptLookup(args.work, args.stockqa_inspect),
        )
        if receipt_issue is not None:
            diagnostic = record_operation_failure(
                receipt_issue, "observation.preflight.stockqa", code="search_receipt_lookup_unavailable",
            )
            reference = diagnostic.get("details_ref")
            if reference is not None:
                for result in results:
                    if any(reason.endswith(":search_receipt_lookup_unavailable") for reason in result["problems"]):
                        result["details_ref"] = reference
        document = {
            "protocol": "iqs.observation-import-preflight/1.0.0", "packages": len(results),
            "pass": sum(r["result"] == "pass" for r in results),
            "fail": sum(r["result"] == "fail" for r in results), "results": results,
        }
        if args.json:
            args.json.parent.mkdir(parents=True, exist_ok=True)
            args.json.write_text(json.dumps(document, ensure_ascii=False, indent=2), encoding="utf-8")
    except (OSError, ValueError, UnicodeError) as error:
        record_operation_failure(error, "observation.preflight.io", code="observation_preflight_io_failed")
        raise
    print(json.dumps({k: document[k] for k in ("packages", "pass", "fail")}))
    for item in results:
        print(item["result"], Path(item["package"]).name, item["problems"])
    return 0 if document["fail"] == 0 else 1
