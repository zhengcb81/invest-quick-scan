"""CLI entrypoint for the IQS 84-company Historical Red/Green Adversarial Benchmark."""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(ROOT / "scripts"))

from iqs_scan.benchmarks import (  # noqa: E402
    DEFAULT_COHORT_PATH,
    compare_scorecards,
    evaluate_live_run,
    prepare_live_run,
    simulate_cohort,
    validate_cohort,
)


def _split_csv(value: str | None) -> list[str] | None:
    if not value:
        return None
    parts = [p.strip() for p in value.split(",") if p.strip()]
    return parts or None


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(
        prog="red_green_benchmark",
        description="IQS 84-company Historical Red/Green Adversarial Benchmark CLI",
    )
    p.add_argument("--cohort", default=str(DEFAULT_COHORT_PATH), help="Path to cohort JSON")
    p.add_argument("--package-id", default=None, help="Explicit immutable question package ID")
    sub = p.add_subparsers(dest="command", required=True)

    sub.add_parser("validate", help="Validate 84-company cohort & real v3.7.0 routing")

    sim = sub.add_parser("simulate", help="Run offline structural & stress simulation on real v3.7.0 engine")
    sim.add_argument("--scenarios", default="normal,llm_5_7_compressed,optical_trap_illusion,wave_b_stockwiki_normal,wave_b_stockwiki_compressed")
    sim.add_argument("--markets", default=None, help="Comma-separated markets, e.g. CN,HK,US")
    sim.add_argument("--sample-per-group", type=int, default=None, help="Balanced sample size per group")
    sim.add_argument("--output-dir", default=None, help="Directory to write JSON & Markdown scorecards")

    prep = sub.add_parser("prepare-live", help="Export zero-leakage point-in-time live LLM tasks (Pass 1 or Pass 2)")
    prep.add_argument("--output-dir", required=True, help="Target workspace directory for benchmark tasks")
    prep.add_argument("--stage", choices=["pass1", "pass2"], default="pass1")
    prep.add_argument("--observations-db", default=None, help="Pass-1 observations SQLite (required for pass2)")
    prep.add_argument("--mode", choices=["quick", "full"], default="full")
    prep.add_argument("--markets", default=None)
    prep.add_argument("--sample-per-group", type=int, default=None)
    prep.add_argument("--entities", default=None, help="Comma-separated entity_ids")
    prep.add_argument("--no-strict-cutoff-reminder", action="store_true")

    ev = sub.add_parser("evaluate-live", help="Evaluate real external LLM / StockWiki SQLite observations")
    ev.add_argument("--observations-db", required=True, help="Path to scan_observations.sqlite")
    ev.add_argument("--scan-db", default=None, help="Optional scan.sqlite path (auto-seeded if omitted)")
    ev.add_argument("--model-label", default="live-llm", help="Label for this LLM run in reports")
    ev.add_argument("--markets", default=None)
    ev.add_argument("--entities", default=None)
    ev.add_argument("--output-json", default=None)
    ev.add_argument("--output-md", default=None)

    cmp_p = sub.add_parser("compare", help="Compare two or more saved JSON scorecards side-by-side")
    cmp_p.add_argument("scorecards", nargs="+", help="Paths to scorecard JSON files")
    cmp_p.add_argument("--output-md", default=None)
    return p


def main(argv: list[str] | None = None) -> int:
    args = build_parser().parse_args(argv)
    if args.command == "validate":
        res = validate_cohort(cohort_path=args.cohort, package_id=args.package_id)
        print(json.dumps(res, ensure_ascii=False, indent=2))
        return 0
    if args.command == "simulate":
        res = simulate_cohort(
            cohort_path=args.cohort,
            package_id=args.package_id,
            scenarios=_split_csv(args.scenarios) or ("normal",),
            markets=_split_csv(args.markets),
            sample_per_group=args.sample_per_group,
            output_dir=args.output_dir,
        )
        compact = {
            scen: {
                "quality": card["overall"]["quality_score"],
                "v360": card["overall"]["v360_composite"],
                "reversal": card["overall"]["reversal_score"],
                "alert_filter": card["alert_filter_confusion"],
                "reversal_gates": card["reversal_gate_confusion"],
                "compression": card["compression_audit"],
            }
            for scen, card in res["scenarios"].items()
        }
        print(json.dumps(compact, ensure_ascii=False, indent=2))
        return 0
    if args.command == "prepare-live":
        res = prepare_live_run(
            args.output_dir,
            cohort_path=args.cohort,
            package_id=args.package_id,
            stage=args.stage,
            observations_db=args.observations_db,
            requested_mode=args.mode,
            markets=_split_csv(args.markets),
            sample_per_group=args.sample_per_group,
            entity_ids=_split_csv(args.entities),
            strict_cutoff_reminder=not args.no_strict_cutoff_reminder,
        )
        print(json.dumps({k: v for k, v in res.items() if k != "tasks"}, ensure_ascii=False, indent=2))
        return 0
    if args.command == "evaluate-live":
        res = evaluate_live_run(
            args.observations_db,
            cohort_path=args.cohort,
            scan_db=args.scan_db,
            package_id=args.package_id,
            model_label=args.model_label,
            markets=_split_csv(args.markets),
            entity_ids=_split_csv(args.entities),
            output_json=args.output_json,
            output_md=args.output_md,
        )
        compact = {k: res[k] for k in ("model_label", "coverage", "overall", "alert_filter_confusion", "reversal_gate_confusion", "compression_audit", "hindsight_leakage_audit")}
        print(json.dumps(compact, ensure_ascii=False, indent=2))
        return 0
    if args.command == "compare":
        res = compare_scorecards(args.scorecards, output_md=args.output_md)
        print(res["markdown"])
        return 0
    return 1


if __name__ == "__main__":
    raise SystemExit(main())
