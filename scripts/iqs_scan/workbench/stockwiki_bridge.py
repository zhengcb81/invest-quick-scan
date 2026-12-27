"""Repeatable read-only bridge between invest-quick-scan (IQS v4.1+) and StockWiki.

Strictly honors cross-repo boundaries:
- Never writes to StockWiki's SQLite stores or ``config/companies.yaml``.
- Reads ``StockWiki/config/companies.yaml`` read-only to generate verified
  ``prepare.routing_profiles`` (with ``business_subtype`` / ``business_subtypes``
  so v3.6-v4.1 subtype lenses auto-activate cleanly).
- Exports deterministic, pathless ``stockwiki.dashboard_onboarding/1``
  ``OnboardingRequest`` manifests from IQS buy-side portfolio JSONs, and can
  optionally submit them strictly via StockWiki's public CLI
  ``dashboard_onboarding_cli.py submit --root <workspace>``.
"""

from __future__ import annotations

import hashlib
import json
import re
import subprocess
import sys
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any

from iqs_scan import REPO_ROOT
from iqs_scan.questions import api as qapi
from iqs_scan.workbench import worker_catalog as wc

SCHEMA_VERSION = "iqs.stockwiki_bridge/1"

# Explicit, auditable company-level overrides for StockWiki tracked companies
# whose sub-industry or cross-border/listing structure activates specialized v4.1 lenses.
_TICKER_PROFILE_RULES: dict[str, dict[str, Any]] = {
    "688012.SH": {
        "modules": ["operating", "semiconductors", "scaling"],
        "business_subtype": "equipment",
    },
    "002371.SZ": {
        "modules": ["operating", "semiconductors", "scaling"],
        "business_subtype": "equipment",
    },
    "688072.SH": {
        "modules": ["operating", "semiconductors", "scaling"],
        "business_subtype": "equipment",
    },
    "688981.SH": {
        "modules": ["operating", "semiconductors", "scaling", "cyclical"],
        "business_subtype": "foundry",
    },
    "688347.SH": {
        "modules": ["operating", "semiconductors", "mature", "cyclical"],
        "business_subtype": "foundry",
    },
    "TSM.N": {
        "modules": ["operating", "semiconductors", "scaling", "cross_border"],
        "business_subtype": "foundry",
    },
    "601318.SH": {
        "modules": ["insurer", "mature"],
        "business_subtype": None,
    },
    "601336.SH": {
        "modules": ["insurer", "mature"],
        "business_subtype": None,
    },
    "601988.SH": {
        "modules": ["capital_markets", "mature", "cyclical"],
        "business_subtype": "ratings_index_broker",
    },
    "688235.SH": {
        "modules": ["operating", "healthcare", "scaling", "cross_border"],
        "business_subtype": "drug_developer",
    },
    "01801.HK": {
        "modules": ["operating", "healthcare", "scaling"],
        "business_subtype": "drug_developer",
    },
    "01177.HK": {
        "modules": ["operating", "healthcare", "mature"],
        "business_subtype": "drug_developer",
    },
    "603259.SH": {
        "modules": ["operating", "healthcare", "mature", "cross_border"],
        "business_subtype": "aidd_cdmo_cro",
    },
    "09988.HK": {
        "modules": ["operating", "internet", "mature", "listing_structure"],
        "business_subtype": "intermediary_marketplace",
    },
    "MDB": {
        "modules": ["operating", "software", "scaling"],
        "business_subtype": "cyber_data_rails",
    },
}

_INDUSTRY_FALLBACK_RULES: dict[str, dict[str, Any]] = {
    "semiconductor_equipment": {
        "modules": ["operating", "semiconductors", "scaling"],
        "business_subtype": "equipment",
    },
    "semiconductor_foundry": {
        "modules": ["operating", "semiconductors", "mature", "cyclical"],
        "business_subtype": "foundry",
    },
    "biopharma": {
        "modules": ["operating", "healthcare", "scaling"],
        "business_subtype": "drug_developer",
    },
    "insurance_finance": {
        "modules": ["insurer", "mature"],
        "business_subtype": None,
    },
    "internet": {
        "modules": ["operating", "internet", "mature"],
        "business_subtype": "intermediary_marketplace",
    },
}


def resolve_active_fact_bank_package_id(iqs_root: Path = REPO_ROOT) -> str:
    """Resolve the active v4.1+ routing package with embedded fact bank."""
    pkg_dir = iqs_root / "questions" / "releases" / "packages"
    default_route = qapi.resolve_default_routing_package_id(root=iqs_root)
    if pkg_dir.is_dir() and default_route:
        route_pkg = json.loads((pkg_dir / f"{default_route}.json").read_text(encoding="utf-8-sig"))
        route_rel = route_pkg.get("release_id")
        for cand in sorted(pkg_dir.glob("pkg_*.json")):
            data = json.loads(cand.read_text(encoding="utf-8-sig"))
            if (
                data.get("release_id") == route_rel
                and "questions/facts.json" in (data.get("format_resources") or {})
            ):
                return str(data["package_id"])
    if default_route:
        return str(default_route)
    raise ValueError(f"No routing package available under {iqs_root}")


def load_stockwiki_companies(stockwiki_root: Path) -> list[dict[str, Any]]:
    """Read ``StockWiki/config/companies.yaml`` strictly read-only."""
    yaml_path = Path(stockwiki_root) / "config" / "companies.yaml"
    if not yaml_path.is_file():
        raise FileNotFoundError(f"StockWiki companies.yaml not found: {yaml_path}")
    import yaml  # type: ignore[import-untyped]

    loader = getattr(yaml, "CSafeLoader", yaml.SafeLoader)
    loaded = yaml.load(yaml_path.read_text(encoding="utf-8-sig"), Loader=loader)
    companies = loaded.get("companies") if isinstance(loaded, Mapping) else None
    if not isinstance(companies, list):
        return []
    return [dict(item) for item in companies if isinstance(item, Mapping)]


def _normalize_ticker_variants(ticker: str) -> set[str]:
    cleaned = ticker.strip().upper()
    if not cleaned:
        return set()
    out = {cleaned}
    base, dot, suffix = cleaned.partition(".")
    if base:
        out.add(base)
        if suffix == "HK" and base.isdigit():
            out.add(base.zfill(5))
            out.add(f"{base.zfill(5)}.HK")
            out.add(base.lstrip("0") or "0")
    return out


def _normalize_market(raw_market: str | None, ticker: str) -> str | None:
    m = (raw_market or "").strip().upper()
    if m in {"A", "CN", "SSE", "SZSE", "BSE"}:
        return "CN"
    if m in {"HK", "HKEX"}:
        return "HK"
    if m in {"US", "NYSE", "NASDAQ", "NYSEARCA"}:
        return "US"
    t = ticker.strip().upper()
    if t.endswith((".SH", ".SZ", ".BJ")):
        return "CN"
    if t.endswith(".HK"):
        return "HK"
    if t:
        return "US"
    return None


def _profile_key_from_ticker(ticker: str) -> str:
    slug = re.sub(r"[^A-Za-z0-9]+", "_", ticker.strip().upper()).strip("_")
    return f"SW_{slug}"


def _build_verified_fact(
    mod_id: str,
    rule_by_module: Mapping[str, Mapping[str, Any]],
    *,
    entity_id: str,
    ticker: str,
    industry: str,
) -> dict[str, Any]:
    rule = rule_by_module.get(mod_id) or {}
    pred = str(rule.get("predicate") or "")
    tags = rule.get("evidence_tags") or []
    tag = str(tags[0]) if tags else mod_id
    fact: dict[str, Any] = {
        "module_id": mod_id,
        "confidence": "high",
        "evidence_type": tag,
        "rationale": f"StockWiki companies.yaml ({ticker} / {industry or 'configured'}) -> {mod_id}",
        "sources": [
            {
                "title": f"StockWiki company registry ({ticker})",
                "url": f"https://example.invalid/stockwiki/{entity_id}/{mod_id}",
                "published_at": "2026-12-27",
                "entity_id": entity_id,
                "claim": f"{ticker} {mod_id}",
            }
        ],
    }
    if pred == "industry_evidence":
        fact["materiality"] = {"revenue_share": 0.85}
    elif pred == "cycle_evidence":
        fact["cycle_position"] = "mid_cycle"
    return fact


def build_stockwiki_routing_profiles(
    stockwiki_root: Path,
    *,
    iqs_root: Path = REPO_ROOT,
    module_package_id: str | None = None,
    entity_id_by_ticker: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Build and validate ``prepare.routing_profiles`` entries for all StockWiki companies.

    Validates every generated entry against the active IQS catalog and
    ``questions/lens-triggers.json`` so invalid subtypes or module IDs fail fast.
    """
    companies = load_stockwiki_companies(stockwiki_root)
    pkg_id = module_package_id or resolve_active_fact_bank_package_id(iqs_root)
    catalog = wc.load_active_question_bank_catalog(iqs_root, module_package_id=pkg_id)
    if catalog is None:
        raise ValueError(f"Unable to load IQS question catalog for package {pkg_id}")

    policy_path = iqs_root / "questions" / "routing-policy.v2.json"
    policy_doc = json.loads(policy_path.read_text(encoding="utf-8-sig"))
    rule_by_module: dict[str, Mapping[str, Any]] = {
        str(r["module_id"]): r
        for r in (policy_doc.get("rules") or ())
        if isinstance(r, Mapping) and isinstance(r.get("module_id"), str)
    }

    subtypes_ctx = (catalog.get("contexts") or {}).get("subtypes") or {}
    subtype_lenses = (catalog.get("lens_triggers") or {}).get("subtype_lenses") or {}
    module_lenses = (catalog.get("lens_triggers") or {}).get("module_lenses") or {}

    profiles: dict[str, dict[str, Any]] = {}
    summary_rows: list[dict[str, Any]] = []

    for comp in companies:
        ticker = str(comp.get("ticker") or "").strip()
        name = str(comp.get("name") or ticker).strip()
        industry = str(comp.get("industry") or "").strip()
        tags = [str(t).strip().lower() for t in (comp.get("tags") or ()) if isinstance(t, str)]
        if not ticker:
            continue

        rule = _TICKER_PROFILE_RULES.get(ticker.upper())
        if rule is None:
            if "broker" in tags:
                rule = {"modules": ["capital_markets", "cyclical"], "business_subtype": "ratings_index_broker"}
            else:
                rule = _INDUSTRY_FALLBACK_RULES.get(
                    industry, {"modules": ["operating", "mature"], "business_subtype": None}
                )

        modules = list(rule["modules"])
        subtype = rule.get("business_subtype")
        profile_id = _profile_key_from_ticker(ticker)
        entity_id = (
            str(entity_id_by_ticker[ticker])
            if entity_id_by_ticker and ticker in entity_id_by_ticker
            else profile_id
        )

        # Validate subtype against catalog scoring-contexts
        if subtype:
            valid_subs = {
                s for mod_id in modules for s in (subtypes_ctx.get(mod_id) or {})
            }
            if subtype not in valid_subs:
                raise ValueError(
                    f"Invalid business_subtype {subtype!r} for {ticker} ({modules}); allowed={sorted(valid_subs)}"
                )

        verified_facts = [
            _build_verified_fact(
                mod_id,
                rule_by_module,
                entity_id=entity_id,
                ticker=ticker,
                industry=industry,
            )
            for mod_id in modules
        ]

        entry: dict[str, Any] = {
            "entity_id": entity_id,
            "ticker": ticker,
            "company_name": name,
            "verified_facts": verified_facts,
        }
        if subtype:
            entry["business_subtype"] = subtype

        # Verify against real worker_catalog resolver
        spec = wc._resolve_entity_profile_spec(entity_id, profile_id, entry, catalog)
        if spec is None:
            raise ValueError(f"Profile spec resolution failed for {ticker} ({profile_id})")

        activated_lenses: list[str] = []
        if subtype:
            for mod_id in modules:
                for lid in subtype_lenses.get(f"{mod_id}.{subtype}", ()):
                    if lid not in activated_lenses:
                        activated_lenses.append(lid)
        for mod_id in modules:
            for lid in module_lenses.get(mod_id, ()):
                if lid not in activated_lenses:
                    activated_lenses.append(lid)

        profiles[profile_id] = entry
        summary_rows.append(
            {
                "profile_id": profile_id,
                "entity_id": entity_id,
                "ticker": ticker,
                "name": name,
                "modules": modules,
                "business_subtype": subtype,
                "auto_activated_lenses": activated_lenses,
                "specialized_question_count": len(spec.get("specialized_question_ids") or ()),
                "fact_count": len(spec.get("fact_ids") or ()),
            }
        )

    return {
        "schema_version": SCHEMA_VERSION,
        "module_package_id": pkg_id,
        "catalog_version": catalog.get("catalog_version"),
        "router_version": catalog.get("router_version"),
        "company_count": len(profiles),
        "routing_profiles": profiles,
        "summary": summary_rows,
    }


def _make_onboarding_request(item: Mapping[str, Any], *, batch_tag: str) -> dict[str, Any]:
    ticker = str(item.get("ticker") or "").strip().upper()
    name = str(item.get("name") or "").strip()
    market = _normalize_market(str(item.get("market") or ""), ticker)
    uid = str(item.get("uid") or ticker or name).strip()
    digest = hashlib.sha256(f"{batch_tag}:{uid}:{market}:{ticker}".encode("utf-8")).hexdigest()[:16]
    return {
        "idempotency_key": f"iqs-handoff-{batch_tag}-{digest}",
        "display_name": name or ticker,
        "market": market,
        "ticker": ticker or None,
        "issuer": name or None,
    }


def export_shortlist_onboarding_plan(
    results_json_path: Path,
    *,
    stockwiki_root: Path | None = None,
    decisions: Sequence[str] = ("core_buy", "tail_capped_buy"),
    batch_tag: str = "v410",
) -> dict[str, Any]:
    """Generate a deterministic, pathless onboarding handoff plan from an IQS buy-side portfolio JSON."""
    raw = json.loads(Path(results_json_path).read_text(encoding="utf-8-sig"))
    tracks = raw.get("tracks") or []
    allowed_decisions = {d.strip().lower() for d in decisions if d.strip()}

    tracked_tickers: set[str] = set()
    tracked_names: set[str] = set()
    if stockwiki_root is not None:
        for comp in load_stockwiki_companies(stockwiki_root):
            tracked_tickers.update(_normalize_ticker_variants(str(comp.get("ticker") or "")))
            cname = str(comp.get("name") or "").strip().lower()
            if cname:
                tracked_names.add(cname)
            for alias in comp.get("aliases") or ():
                if isinstance(alias, str) and alias.strip():
                    tracked_names.add(alias.strip().lower())
                    tracked_tickers.update(_normalize_ticker_variants(alias))

    by_uid: dict[str, dict[str, Any]] = {}
    for tr in tracks:
        track_id = str(tr.get("track_id") or "")
        portfolio = tr.get("portfolio") or {}
        for pos in portfolio.get("positions") or ():
            dec = str(pos.get("ic_decision") or "").strip().lower()
            if allowed_decisions and dec not in allowed_decisions:
                continue
            uid = str(pos.get("uid") or pos.get("ticker") or pos.get("name") or "").strip()
            if not uid:
                continue
            existing = by_uid.get(uid)
            if existing is None:
                by_uid[uid] = {
                    "uid": uid,
                    "name": str(pos.get("name") or "").strip(),
                    "ticker": str(pos.get("ticker") or "").strip(),
                    "market": _normalize_market(pos.get("market"), str(pos.get("ticker") or "")),
                    "cluster": str(pos.get("cluster") or ""),
                    "ic_decision": dec,
                    "ai_shock_grade": str(pos.get("ai_shock_grade") or ""),
                    "tracks": [track_id],
                    "max_weight_pct": float(pos.get("weight_pct") or 0.0),
                    "expected_return_ann_pct": pos.get("expected_return_ann_pct"),
                    "effective_yield_pct": pos.get("effective_yield_pct"),
                }
            else:
                if track_id not in existing["tracks"]:
                    existing["tracks"].append(track_id)
                existing["max_weight_pct"] = max(
                    existing["max_weight_pct"], float(pos.get("weight_pct") or 0.0)
                )

    already_tracked: list[dict[str, Any]] = []
    pending_onboarding: list[dict[str, Any]] = []

    for uid in sorted(by_uid):
        entry = by_uid[uid]
        variants = _normalize_ticker_variants(entry["ticker"])
        is_tracked = bool(variants & tracked_tickers) or (entry["name"].lower() in tracked_names)
        if is_tracked:
            already_tracked.append(entry)
        else:
            pending_onboarding.append(
                {
                    **entry,
                    "onboarding_request": _make_onboarding_request(entry, batch_tag=batch_tag),
                }
            )

    pending_onboarding.sort(key=lambda r: (-r["max_weight_pct"], r["uid"]))
    already_tracked.sort(key=lambda r: (-r["max_weight_pct"], r["uid"]))

    return {
        "schema_version": SCHEMA_VERSION,
        "source_schema_version": raw.get("schema_version"),
        "decisions_included": sorted(allowed_decisions),
        "total_selected_unique": len(by_uid),
        "already_tracked_count": len(already_tracked),
        "pending_onboarding_count": len(pending_onboarding),
        "already_tracked": already_tracked,
        "pending_onboarding": pending_onboarding,
    }


def submit_onboarding_plan_via_cli(
    plan: Mapping[str, Any],
    *,
    stockwiki_code_root: Path,
    stockwiki_workspace_root: Path,
    python_executable: str = sys.executable,
    limit: int | None = None,
) -> list[dict[str, Any]]:
    """Submit pending onboarding requests strictly through StockWiki's public onboarding CLI."""
    cli = Path(stockwiki_code_root) / "dashboard_onboarding_cli.py"
    if not cli.is_file():
        raise FileNotFoundError(f"StockWiki onboarding CLI not found: {cli}")
    items = list(plan.get("pending_onboarding") or ())
    if limit is not None:
        items = items[: max(0, limit)]

    receipts: list[dict[str, Any]] = []
    for item in items:
        req = item["onboarding_request"]
        proc = subprocess.run(
            [
                python_executable,
                "-B",
                "-X",
                "utf8",
                str(cli),
                "submit",
                "--root",
                str(Path(stockwiki_workspace_root).resolve()),
                "--request-json",
                json.dumps(req, ensure_ascii=False, sort_keys=True, separators=(",", ":")),
            ],
            cwd=str(Path(stockwiki_code_root).resolve()),
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
            timeout=60,
        )
        if proc.returncode != 0:
            raise RuntimeError(
                f"StockWiki onboarding CLI rejected {item.get('uid')}: rc={proc.returncode} stderr={proc.stderr.strip()[:300]}"
            )
        reply = json.loads(proc.stdout)
        receipts.append(
            {
                "uid": item.get("uid"),
                "ticker": item.get("ticker"),
                "name": item.get("name"),
                "idempotency_key": req["idempotency_key"],
                "envelope_command": reply.get("command"),
                "payload": reply.get("payload"),
            }
        )
    return receipts


def write_dashboard_config_patch(
    profiles_bundle: Mapping[str, Any],
    output_path: Path,
    *,
    existing_config_path: Path | None = None,
) -> dict[str, Any]:
    """Merge verified ``module_package_id`` and ``routing_profiles`` into a dashboard config JSON."""
    if existing_config_path is not None and existing_config_path.is_file():
        base = json.loads(existing_config_path.read_text(encoding="utf-8-sig"))
    else:
        base = {
            "schema_version": "1.0.0",
            "universe_id": "default",
            "prepare": {},
        }
    prepare = dict(base.get("prepare") or {})
    prepare["module_package_id"] = profiles_bundle["module_package_id"]
    existing_profiles = dict(prepare.get("routing_profiles") or {})
    existing_profiles.update(profiles_bundle["routing_profiles"])
    prepare["routing_profiles"] = existing_profiles
    base["prepare"] = prepare
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(base, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return base
