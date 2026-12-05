"""Validate an owner-approved bounded search exposure document.

Offline only: never calls a search provider and never reads credential values.
Presence of the named environment variables is recorded, not their content.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from datetime import datetime, timezone
from pathlib import Path

from jsonschema import Draft202012Validator, FormatChecker

from iqs_scan.foundation.api import read_bundled_schema

SCHEMA = read_bundled_schema("quick_scan/search-exposure-v1.schema.json")


def _is_non_bool_int(value):
    return isinstance(value, int) and not isinstance(value, bool)


def validate(document, *, base_dir=None, environ=None, policy_schema=None):
    del base_dir, policy_schema
    environ = os.environ if environ is None else environ
    if not isinstance(document, dict):
        return dict(
            protocol="iqs.search_exposure.validation/1.0.0",
            status="rejected",
            errors=["document_must_be_object"],
        )
    errors = []
    max_queries = document.get("max_search_queries_per_session")
    if max_queries is None:
        max_queries = document.get("max_search_queries")
    if max_queries is not None and (not _is_non_bool_int(max_queries) or max_queries < 1):
        errors.append("max_search_queries_invalid")
    max_cost = document.get("max_search_cost_micros")
    if max_cost is not None and (not _is_non_bool_int(max_cost) or max_cost < 0):
        errors.append("max_search_cost_micros_invalid")
    routes = document.get("routes")
    if routes is None:
        routes = document.get("external_routes")
    enabled_routes = []
    credential_presence = {}
    if routes is not None:
        if not isinstance(routes, list):
            errors.append("routes_must_be_list")
        else:
            route_ids = []
            for route in routes:
                if not isinstance(route, dict):
                    errors.append("route_must_be_object")
                    continue
                route_id = route.get("route_id")
                if isinstance(route_id, str) and route_id:
                    route_ids.append(route_id)
                enabled = route.get("enabled", True) is True
                cred_env = route.get("credential_env")
                if isinstance(cred_env, str) and cred_env:
                    present = cred_env in environ
                    credential_presence[cred_env] = present
                    if enabled and not present:
                        errors.append("credential_env_absent:" + cred_env)
                if enabled and isinstance(route_id, str) and route_id:
                    enabled_routes.append(route_id)
            if len(set(route_ids)) != len(route_ids):
                errors.append("duplicate_route_ids")
            if routes and not enabled_routes:
                errors.append("no_enabled_route")
    return dict(
        protocol="iqs.search_exposure.validation/1.0.0",
        status="valid" if not errors else "rejected",
        consumer_id=document.get("consumer_id"),
        search_policy_sha256=document.get("search_policy_sha256"),
        max_search_queries_per_session=max_queries,
        max_search_cost_micros=max_cost,
        currency=document.get("currency"),
        enabled_routes=enabled_routes,
        credential_presence=credential_presence,
        errors=errors,
    )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--document", required=True, type=Path)
    parser.add_argument("--base-dir", type=Path)
    parser.add_argument("--policy-schema", type=Path)
    args = parser.parse_args(argv)
    raw = args.document.read_bytes()
    try:
        document = json.loads(raw.decode("utf-8"))
    except (UnicodeError, json.JSONDecodeError):
        print(json.dumps(dict(protocol="iqs.search_exposure.validation/1.0.0", status="rejected",
                              errors=["document_not_strict_json"])))
        return 2
    schema = json.loads(args.policy_schema.read_text(encoding="utf-8")) if args.policy_schema else None
    result = validate(document, base_dir=args.base_dir or args.document.parent, policy_schema=schema)
    print(json.dumps(result, ensure_ascii=False, sort_keys=True))
    return 0 if result["status"] == "valid" else 2
