"""Repeatable CLI for IQS v4.1+ <-> StockWiki routing profiles & onboarding handoff."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))

from iqs_scan.workbench.stockwiki_bridge import (  # noqa: E402
    build_stockwiki_routing_profiles,
    export_shortlist_onboarding_plan,
    submit_onboarding_plan_via_cli,
    write_dashboard_config_patch,
)


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="stockwiki_bridge",
        description="Read-only IQS <-> StockWiki routing profile generator and onboarding handoff CLI.",
    )
    sub = p.add_subparsers(dest="command", required=True)

    rp = sub.add_parser("routing-profiles", help="Generate verified prepare.routing_profiles from StockWiki/config/companies.yaml")
    rp.add_argument("--stockwiki-root", type=Path, required=True)
    rp.add_argument("--package-id", default=None)
    rp.add_argument("--write-config", type=Path, default=None, help="Write or merge into a dashboard config JSON")
    rp.add_argument("--existing-config", type=Path, default=None)

    ob = sub.add_parser("onboarding-plan", help="Export StockWiki OnboardingRequest plan from IQS buy-side portfolio JSON")
    ob.add_argument("--results-json", type=Path, required=True)
    ob.add_argument("--stockwiki-root", type=Path, default=None)
    ob.add_argument("--decisions", default="core_buy,tail_capped_buy")
    ob.add_argument("--batch-tag", default="v410")
    ob.add_argument("--output-json", type=Path, default=None)
    ob.add_argument("--submit-workspace-root", type=Path, default=None, help="Optionally submit via dashboard_onboarding_cli.py")
    ob.add_argument("--submit-limit", type=int, default=None)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "routing-profiles":
        bundle = build_stockwiki_routing_profiles(
            args.stockwiki_root,
            iqs_root=REPO_ROOT,
            module_package_id=args.package_id,
        )
        if args.write_config is not None:
            write_dashboard_config_patch(
                bundle, args.write_config, existing_config_path=args.existing_config
            )
        print(
            json.dumps(
                {
                    "schema_version": bundle["schema_version"],
                    "module_package_id": bundle["module_package_id"],
                    "catalog_version": bundle["catalog_version"],
                    "router_version": bundle["router_version"],
                    "company_count": bundle["company_count"],
                    "summary": bundle["summary"],
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0

    if args.command == "onboarding-plan":
        decisions = [d.strip() for d in str(args.decisions).split(",") if d.strip()]
        plan = export_shortlist_onboarding_plan(
            args.results_json,
            stockwiki_root=args.stockwiki_root,
            decisions=decisions,
            batch_tag=args.batch_tag,
        )
        receipts = None
        if args.submit_workspace_root is not None:
            if args.stockwiki_root is None:
                raise SystemExit("--stockwiki-root is required when --submit-workspace-root is set")
            receipts = submit_onboarding_plan_via_cli(
                plan,
                stockwiki_code_root=args.stockwiki_root,
                stockwiki_workspace_root=args.submit_workspace_root,
                limit=args.submit_limit,
            )
            plan["submission_receipts"] = receipts
        if args.output_json is not None:
            args.output_json.parent.mkdir(parents=True, exist_ok=True)
            args.output_json.write_text(
                json.dumps(plan, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
            )
        print(
            json.dumps(
                {
                    "schema_version": plan["schema_version"],
                    "total_selected_unique": plan["total_selected_unique"],
                    "already_tracked_count": plan["already_tracked_count"],
                    "pending_onboarding_count": plan["pending_onboarding_count"],
                    "already_tracked_tickers": [x["ticker"] for x in plan["already_tracked"]],
                    "pending_sample": [x["ticker"] for x in plan["pending_onboarding"][:10]],
                    "submitted_count": len(receipts) if receipts is not None else 0,
                },
                ensure_ascii=False,
                indent=2,
            )
        )
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
