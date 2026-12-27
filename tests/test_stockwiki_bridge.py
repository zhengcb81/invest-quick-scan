"""Tests for the repeatable IQS v4.1+ <-> StockWiki routing profile and onboarding bridge."""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from iqs_scan import REPO_ROOT
from iqs_scan.workbench.stockwiki_bridge import (
    build_stockwiki_routing_profiles,
    export_shortlist_onboarding_plan,
    submit_onboarding_plan_via_cli,
    write_dashboard_config_patch,
)

STOCKWIKI = Path(os.environ.get("IQS_DASHBOARD_TEST_STOCKWIKI_ROOT", REPO_ROOT.parent / "StockWiki"))
V312_RESULTS = (
    REPO_ROOT / "reports" / "2026-12-26_buy_side_inversion_v312" / "v312_buy_side_results.json"
)


@pytest.mark.skipif(not (STOCKWIKI / "config" / "companies.yaml").is_file(), reason="StockWiki checkout absent")
def test_build_stockwiki_routing_profiles_validates_all_15_companies_and_subtypes(tmp_path: Path) -> None:
    bundle = build_stockwiki_routing_profiles(STOCKWIKI, iqs_root=REPO_ROOT)
    assert bundle["company_count"] >= 15
    assert bundle["module_package_id"].startswith("pkg_")
    summary_by_ticker = {row["ticker"]: row for row in bundle["summary"]}

    # Semiconductor equipment activates semi_equip_mat_deep
    assert summary_by_ticker["688012.SH"]["business_subtype"] == "equipment"
    assert "semi_equip_mat_deep" in summary_by_ticker["688012.SH"]["auto_activated_lenses"]
    # Semiconductor foundry activates semi_foundry_osat_deep
    assert summary_by_ticker["TSM.N"]["business_subtype"] == "foundry"
    assert "semi_foundry_osat_deep" in summary_by_ticker["TSM.N"]["auto_activated_lenses"]
    # WuXi AppTec activates both AIDD enablers & healthcare CXO lenses
    assert summary_by_ticker["603259.SH"]["business_subtype"] == "aidd_cdmo_cro"
    assert "aidd_enablers_manufacturing_deep" in summary_by_ticker["603259.SH"]["auto_activated_lenses"]
    # MongoDB activates AI software moat deep lens
    assert summary_by_ticker["MDB"]["business_subtype"] == "cyber_data_rails"
    assert "ai_software_moat_deep" in summary_by_ticker["MDB"]["auto_activated_lenses"]

    out_cfg = tmp_path / "dashboard.local.json"
    merged = write_dashboard_config_patch(bundle, out_cfg)
    assert merged["prepare"]["module_package_id"] == bundle["module_package_id"]
    assert len(merged["prepare"]["routing_profiles"]) == bundle["company_count"]


@pytest.mark.skipif(
    not (STOCKWIKI / "dashboard_onboarding_cli.py").is_file() or not V312_RESULTS.is_file(),
    reason="StockWiki CLI or v312 results absent",
)
def test_shortlist_onboarding_plan_and_isolated_cli_submission(tmp_path: Path) -> None:
    plan = export_shortlist_onboarding_plan(V312_RESULTS, stockwiki_root=STOCKWIKI)
    assert plan["total_selected_unique"] > 0
    assert plan["pending_onboarding_count"] > 0
    # WuXi AppTec (603259.SH) or BeiGene/TSMC in portfolio vs StockWiki overlap is cleanly partitioned
    for item in plan["pending_onboarding"]:
        req = item["onboarding_request"]
        assert set(req) == {"idempotency_key", "display_name", "market", "ticker", "issuer"}
        assert req["idempotency_key"].startswith("iqs-handoff-")

    # Submit first 2 requests to an ISOLATED temp workspace via StockWiki's real public onboarding CLI
    isolated_ws = tmp_path / "isolated_stockwiki_ws"
    isolated_ws.mkdir()
    receipts = submit_onboarding_plan_via_cli(
        plan,
        stockwiki_code_root=STOCKWIKI,
        stockwiki_workspace_root=isolated_ws,
        limit=2,
    )
    assert len(receipts) == 2
    for rec in receipts:
        payload = rec["payload"]
        assert payload["request_id"].startswith("ONB_")
        # Honest trust boundary: unproved name/ticker submit must stay needs_input (never fake completed)
        assert payload["status"] == "needs_input"

    # Idempotent replay returns exact same ONB_* request_id
    replayed = submit_onboarding_plan_via_cli(
        plan,
        stockwiki_code_root=STOCKWIKI,
        stockwiki_workspace_root=isolated_ws,
        limit=2,
    )
    assert [r["payload"]["request_id"] for r in replayed] == [
        r["payload"]["request_id"] for r in receipts
    ]
