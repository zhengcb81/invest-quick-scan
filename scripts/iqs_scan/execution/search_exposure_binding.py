"""Bind an owner-approved search exposure document to an owner policy cell.

Offline only. The cell's control.search_policy_sha256 must equal the canonical
hash of the exposure document, and the exposure must pass the offline exposure
contract (policy file hash, enabled routes, credential presence, storage rights).
"""
from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

from . import search_exposure_contract as exposure_contract

PROTOCOL = "iqs.search_exposure.binding/1.0.0"


def canonical_sha256(value):
    raw = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def bind(policy, exposure=None, *, base_dir=None, environ=None):
    errors = []
    document_sha256 = None
    enabled_routes = []
    if exposure is not None:
        checked = exposure_contract.validate(exposure, base_dir=base_dir, environ=environ)
        if checked["status"] != "valid":
            return dict(protocol=PROTOCOL, status="rejected", errors=checked["errors"])
        document_sha256 = canonical_sha256(exposure)
        enabled_routes = list(checked["enabled_routes"])
    elif not isinstance(policy, dict):
        return dict(protocol=PROTOCOL, status="rejected", errors=["owner_policy_must_be_object"])
    if isinstance(policy, dict):
        if not enabled_routes:
            routes = policy.get("external_routes")
            if isinstance(routes, list):
                enabled_routes = [
                    route["route_id"]
                    for route in routes
                    if isinstance(route, dict)
                    and route.get("enabled", True) is True
                    and isinstance(route.get("route_id"), str)
                    and route["route_id"]
                ]
    control = (
        policy.get("budget_exposure_acceptance", {}).get("control")
        if isinstance(policy, dict)
        else None
    )
    cells = control.get("cells") if isinstance(control, dict) else None
    matched = []
    if document_sha256 and isinstance(cells, list):
        for cell in cells:
            controls = cell.get("controls") if isinstance(cell, dict) else None
            if isinstance(controls, dict) and controls.get("search_policy_sha256") == document_sha256:
                matched.append(cell.get("cell_id"))
    return dict(
        protocol=PROTOCOL,
        status="bound" if not errors else "rejected",
        exposure_sha256=document_sha256,
        policy_id=policy.get("policy_id") if isinstance(policy, dict) else None,
        matched_cells=matched,
        enabled_routes=enabled_routes,
        errors=errors,
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--policy", required=True, type=Path)
    parser.add_argument("--exposure", type=Path)
    parser.add_argument("--base-dir", type=Path)
    args = parser.parse_args(argv)
    policy = json.loads(args.policy.read_text(encoding="utf-8"))
    exposure = json.loads(args.exposure.read_text(encoding="utf-8")) if args.exposure else None
    base_dir = args.base_dir or (args.exposure.parent if args.exposure else args.policy.parent)
    result = bind(policy, exposure, base_dir=base_dir)
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0 if result["status"] == "bound" else 2
