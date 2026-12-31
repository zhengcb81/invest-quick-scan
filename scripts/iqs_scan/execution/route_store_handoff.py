"""Public offline adapter for W15; reuse IQS's released routing/manifest validators.

The expected ID must come from caller-owned state. Content hashes are not
source authentication, a fee approval, or proof of real company evidence.
History validation never grants a new execution. No network or DB access.
"""

import argparse
import base64
import binascii
import copy
import hashlib
import json
import re
import sys
from collections import OrderedDict
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker, ValidationError

from iqs_scan import REPO_ROOT
from iqs_scan.foundation import api as module_contract
from iqs_scan.questions import api as question_manifest
from iqs_scan.questions import api as routing

ROOT = REPO_ROOT
PROTOCOL = "iqs.route_store_validation/1.0.0"
MAX_INPUT_BYTES = 8 * 1024 * 1024
_ROUTE_ID = re.compile(r"^route_[a-f0-9]{64}$")
DTO_SCHEMA = json.loads((ROOT / "schemas/quick_scan/route-store-validation.schema.json").read_bytes())
_DTO_VALIDATOR = Draft202012Validator(DTO_SCHEMA, format_checker=FormatChecker())


class RouteBundleError(ValueError):
    """Bounded, named refusal before the owner stores or dispatches a bundle."""

    def __init__(self, code, detail=""):
        self.code = code
        super().__init__(f"{code}: {detail}" if detail else code)


def _parse_raw(raw, kind):
    if not isinstance(raw, (bytes, bytearray)) or len(raw) > MAX_INPUT_BYTES:
        raise RouteBundleError(kind + "_too_large")
    raw_bytes = bytes(raw)
    try:
        document = json.loads(raw_bytes.decode("utf-8-sig"), object_pairs_hook=module_contract.unique_json_object)
        if not isinstance(document, dict):
            raise ValueError("object required")
        # The existing strict serializer also rejects NaN/Infinity/1e400 at
        # any depth, including optional metadata not selected by schemas.
        module_contract.canonical_bytes(document)
    except (UnicodeDecodeError, ValueError, RecursionError) as exc:
        raise RouteBundleError(kind + "_json_invalid", type(exc).__name__) from exc
    return document, raw_bytes


def _read(path, kind):
    try:
        with Path(path).open("rb") as handle:
            raw = handle.read(MAX_INPUT_BYTES + 1)
    except OSError as exc:
        raise RouteBundleError(kind + "_unreadable", type(exc).__name__) from exc
    return _parse_raw(raw, kind)


def _validate_route_bundle_parsed(
    route, route_raw, manifest, manifest_raw, *, root=ROOT, expected_decision_id,
    validation_mode="history", now_utc=None, _immutable_cache=None
):
    if not isinstance(expected_decision_id, str) or not _ROUTE_ID.fullmatch(expected_decision_id):
        raise RouteBundleError("independent_anchor_required")
    if validation_mode not in {"history", "execution"}:
        raise RouteBundleError("validation_mode_invalid")
    if validation_mode == "execution" and now_utc is None:
        raise RouteBundleError("execution_time_required")
    if validation_mode == "history" and now_utc is not None:
        raise RouteBundleError("unexpected_execution_time")
    if route.get("decision_id") != expected_decision_id:
        raise RouteBundleError("route_anchor_mismatch")
    if route.get("schema_version") != "2.0.0":
        raise RouteBundleError("route_schema_unsupported")
    if (manifest.get("route_decision") != route or
            manifest.get("route_decision_id") != expected_decision_id):
        raise RouteBundleError("route_manifest_binding_mismatch")
    if (manifest.get("schema_version") != "3.1" or
            not isinstance(manifest.get("module_package_id"), str)):
        # Older readers can retain legacy snapshots; this new adapter must
        # never fall through the legacy validator's intentional None result.
        raise RouteBundleError("published_manifest_required")
    route_sha = hashlib.sha256(route_raw).hexdigest()
    manifest_sha = hashlib.sha256(manifest_raw).hexdigest()
    cache_key = (
        (str(Path(root).resolve()), route_sha, manifest_sha, expected_decision_id)
        if _immutable_cache is not None
        else None
    )
    if cache_key is not None and cache_key in _immutable_cache:
        _immutable_cache.move_to_end(cache_key)
    else:
        try:
            routing.validate_route_snapshot(route, root=Path(root))
        except (ValueError, ValidationError, KeyError, TypeError, OSError) as exc:
            raise RouteBundleError("route_invalid", type(exc).__name__) from exc
        try:
            mappings = question_manifest.validate_manifest_metric_contract(manifest, root=Path(root))
        except (ValueError, ValidationError, KeyError, TypeError, OSError) as exc:
            raise RouteBundleError("manifest_invalid", type(exc).__name__) from exc
        if mappings is None:
            raise RouteBundleError("published_manifest_required")
        if cache_key is not None:
            _immutable_cache[cache_key] = True
            while len(_immutable_cache) > 64:
                _immutable_cache.popitem(last=False)
    if validation_mode == "execution":
        try:
            routing.validate_route_for_execution(route, root=Path(root), now_utc=now_utc,
                                                 expected_decision_id=expected_decision_id)
        except (ValueError, ValidationError, KeyError, TypeError, OSError) as exc:
            raise RouteBundleError("route_execution_invalid", type(exc).__name__) from exc
    result = {
        "protocol": PROTOCOL, "schema_version": "1.0.0", "status": "validated",
        "validation_mode": validation_mode, "expected_decision_id": expected_decision_id,
        "decision_id": route["decision_id"], "entity_id": route["entity_id"],
        "scope": route["scope"], "segment_id": route["segment_id"],
        "route_raw_sha256": route_sha,
        "manifest_raw_sha256": manifest_sha,
        "module_package_id": manifest["module_package_id"],
        "module_release_id": manifest["module_release_id"], "router_version": route["router_version"],
        "method_id": manifest["method_id"], "question_count": manifest["question_count"],
        "module_locks": copy.deepcopy(manifest["module_locks"]),
        "original_routing_execution": copy.deepcopy(manifest["routing_execution"]),
        "route_execution": copy.deepcopy(route["execution"]),
        "execution_checked_at": now_utc,
        "new_execution_authorized": validation_mode == "execution",
        "source_authentication": "caller_owned_anchor_and_trusted_validator_transport_required",
        "model_API_requests": 0, "database_writes": 0,
    }
    if "classification_confidence" in route:
        result["classification_confidence"] = copy.deepcopy(route["classification_confidence"])
    try:
        _DTO_VALIDATOR.validate(result)
    except ValidationError as exc:
        raise RouteBundleError("validator_output_invalid") from exc
    return result


def validate_route_bundle(route_path, manifest_path, *, root=ROOT, expected_decision_id,
                          validation_mode="history", now_utc=None):
    """Validate exactly one released route/manifest pair without persisting it.

    Consumers must obtain this DTO from a trusted validator transport and
    compare both input SHA256s before storage. They cannot authenticate a
    DTO by accepting an arbitrary object that claims to use this protocol.
    """
    if not isinstance(expected_decision_id, str) or not _ROUTE_ID.fullmatch(expected_decision_id):
        raise RouteBundleError("independent_anchor_required")
    if validation_mode not in {"history", "execution"}:
        raise RouteBundleError("validation_mode_invalid")
    if validation_mode == "execution" and now_utc is None:
        raise RouteBundleError("execution_time_required")
    if validation_mode == "history" and now_utc is not None:
        raise RouteBundleError("unexpected_execution_time")
    route, route_raw = _read(route_path, "route")
    manifest, manifest_raw = _read(manifest_path, "manifest")
    return _validate_route_bundle_parsed(
        route, route_raw, manifest, manifest_raw,
        root=root, expected_decision_id=expected_decision_id,
        validation_mode=validation_mode, now_utc=now_utc,
    )


def validate_route_bundle_bytes(route_raw, manifest_raw, *, root=ROOT, expected_decision_id,
                                validation_mode="history", now_utc=None, _immutable_cache=None):
    """Validate one released route/manifest pair directly from raw UTF-8 bytes."""
    if not isinstance(expected_decision_id, str) or not _ROUTE_ID.fullmatch(expected_decision_id):
        raise RouteBundleError("independent_anchor_required")
    if validation_mode not in {"history", "execution"}:
        raise RouteBundleError("validation_mode_invalid")
    if validation_mode == "execution" and now_utc is None:
        raise RouteBundleError("execution_time_required")
    if validation_mode == "history" and now_utc is not None:
        raise RouteBundleError("unexpected_execution_time")
    route, route_bytes = _parse_raw(route_raw, "route")
    manifest, manifest_bytes = _parse_raw(manifest_raw, "manifest")
    return _validate_route_bundle_parsed(
        route, route_bytes, manifest, manifest_bytes,
        root=root, expected_decision_id=expected_decision_id,
        validation_mode=validation_mode, now_utc=now_utc,
        _immutable_cache=_immutable_cache,
    )


def _serve_ndjson(*, default_root: Path) -> int:
    immutable_cache: OrderedDict[tuple[str, str, str, str], bool] = OrderedDict()
    for raw_line in sys.stdin.buffer:
        line = raw_line.strip()
        if not line:
            continue
        try:
            req = json.loads(
                line.decode("utf-8"), object_pairs_hook=module_contract.unique_json_object
            )
            if not isinstance(req, dict):
                raise RouteBundleError("route_input_invalid")
            route_b64 = req.get("route_b64")
            manifest_b64 = req.get("manifest_b64")
            if not isinstance(route_b64, str) or not isinstance(manifest_b64, str):
                raise RouteBundleError("route_input_invalid")
            try:
                route_raw = base64.b64decode(route_b64.encode("ascii"), validate=True)
                manifest_raw = base64.b64decode(manifest_b64.encode("ascii"), validate=True)
            except (ValueError, binascii.Error) as exc:
                raise RouteBundleError("route_input_invalid") from exc
            req_root = (
                Path(req["root"])
                if isinstance(req.get("root"), str) and req["root"]
                else default_root
            )
            result = validate_route_bundle_bytes(
                route_raw,
                manifest_raw,
                root=req_root,
                expected_decision_id=req.get("expected_decision_id"),
                validation_mode=req.get("validation_mode", "history"),
                now_utc=req.get("now_utc"),
                _immutable_cache=immutable_cache,
            )
            envelope = {"returncode": 0, "output": result}
        except RouteBundleError as exc:
            envelope = {
                "returncode": 2,
                "output": {"protocol": PROTOCOL, "status": "rejected", "error_code": exc.code},
            }
        except (UnicodeDecodeError, ValueError, TypeError, RecursionError):
            envelope = {
                "returncode": 2,
                "output": {
                    "protocol": PROTOCOL,
                    "status": "rejected",
                    "error_code": "route_input_invalid",
                },
            }
        sys.stdout.write(
            json.dumps(envelope, ensure_ascii=False, sort_keys=True, allow_nan=False) + "\n"
        )
        sys.stdout.flush()
    return 0


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--root", type=Path, default=ROOT)
    parser.add_argument("--route", type=Path)
    parser.add_argument("--manifest", type=Path)
    parser.add_argument("--expected-decision-id")
    parser.add_argument("--validation-mode", choices=("history", "execution"), default="history")
    parser.add_argument("--now-utc")
    parser.add_argument("--serve-ndjson", action="store_true")
    args = parser.parse_args(argv)
    if args.serve_ndjson:
        return _serve_ndjson(default_root=args.root)
    if args.route is None or args.manifest is None or not args.expected_decision_id:
        parser.error("--route, --manifest, and --expected-decision-id are required unless --serve-ndjson is set")
    try:
        result = validate_route_bundle(args.route, args.manifest, root=args.root,
                                       expected_decision_id=args.expected_decision_id,
                                       validation_mode=args.validation_mode, now_utc=args.now_utc)
    except RouteBundleError as exc:
        print(json.dumps({"protocol": PROTOCOL, "status": "rejected", "error_code": exc.code},
                         ensure_ascii=False, sort_keys=True))
        return 2
    print(json.dumps(result, ensure_ascii=False, sort_keys=True, allow_nan=False))
    return 0
