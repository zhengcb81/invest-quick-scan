"""Offline binding tests: exposure document <-> owner policy cell."""

import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys_path = str(ROOT / "scripts")
import sys

sys.path.insert(0, sys_path)
from iqs_scan.execution import search_exposure_binding as binding


def exposure(tmp_path, **overrides):
    policy = tmp_path / "search-policy.json"
    policy.write_text('{"schema_version": "1.0.0"}', encoding="utf-8")
    value = {
        "protocol": "iqs.search_exposure/1.0.0",
        "consumer_id": "invest-quick-scan",
        "search_policy_ref": "search-policy.json",
        "search_policy_sha256": hashlib.sha256(policy.read_bytes()).hexdigest(),
        "max_search_queries_per_session": 2,
        "max_search_cost_micros": 50000,
        "currency": "USD",
        "routes": [
            {"route_id": "brave-primary", "provider": "brave", "credential_env": "BRAVE_API_KEY",
             "enabled": True, "max_queries": 2},
        ],
        "storage_rights": {"confirmed": True, "entitlement_ref": "owner-terms"},
        "approved_by": "owner",
        "approved_at": "2026-10-18T12:00:00Z",
    }
    value.update(overrides)
    return value


def policy(tmp_path, document_sha256, consumer="invest-quick-scan"):
    return {
        "policy_id": "POLICY_TEST",
        "allowed_consumer_ids": [consumer],
        "external_routes": [
            {"route_id": "brave-primary", "enabled": True, "cost_bound_verified": True,
             "storage_rights": {"confirmed": True}}
        ],
        "budget_exposure_acceptance": {
            "control": {
                "cells": [
                    {
                        "cell_id": "CELL1",
                        "controls": {"search_policy_sha256": document_sha256},
                    }
                ]
            }
        },
    }


def test_binding_matches_cell(tmp_path):
    env = {"BRAVE_API_KEY": "x"}
    doc = exposure(tmp_path)
    result = binding.bind(policy(tmp_path, binding.canonical_sha256(doc)), doc,
                          base_dir=tmp_path, environ=env)
    assert result["status"] == "bound", result
    assert result["matched_cells"] == ["CELL1"]
    assert result["exposure_sha256"] == binding.canonical_sha256(doc)


def test_binding_allows_without_exposure_or_approval_cells(tmp_path):
    plain_policy = {
        "policy_id": "POLICY_PLAIN",
        "external_routes": [{"route_id": "brave-primary", "enabled": True}],
    }
    result = binding.bind(plain_policy)
    assert result["status"] == "bound", result
    assert result["exposure_sha256"] is None
    assert result["enabled_routes"] == ["brave-primary"]

    env = {"BRAVE_API_KEY": "x"}
    doc = exposure(tmp_path)
    result_mismatch = binding.bind(policy(tmp_path, "0" * 64), doc, base_dir=tmp_path, environ=env)
    assert result_mismatch["status"] == "bound", result_mismatch


def test_binding_rejects_missing_credential_when_exposure_supplied(tmp_path):
    env = {}
    doc = exposure(tmp_path)
    result = binding.bind(policy(tmp_path, binding.canonical_sha256(doc)), doc,
                          base_dir=tmp_path, environ=env)
    assert result["status"] == "rejected"
    assert any(error.startswith("credential_env_absent") for error in result["errors"])


def test_binding_does_not_require_consumer_whitelist_or_cost_bound_verified(tmp_path):
    env = {"BRAVE_API_KEY": "x"}
    doc = exposure(tmp_path)
    value = policy(tmp_path, binding.canonical_sha256(doc), consumer="other")
    value["external_routes"][0]["cost_bound_verified"] = False
    result = binding.bind(value, doc, base_dir=tmp_path, environ=env)
    assert result["status"] == "bound", result
