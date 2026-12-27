"""Historical Red/Green Adversarial Benchmark Harness for invest-quick-scan.

Supports four end-to-end workflows over the permanent 84-company CN/HK/US benchmark cohort
(42 GREEN vs 42 RED = 60 compounder/value-trap + 24 cyclical-bottom & turnaround/falling-knife):

1. ``validate_cohort`` — verifies dataset integrity & real v3.7.0 route resolution.
2. ``simulate_cohort`` — runs offline structural & stress tests (normal, LLM 5-7
   compression, optical-trap illusion, Wave B + StockWiki simulation) against the
   real published package, real ``lens-triggers.json``, and real leaderboard engine.
3. ``prepare_live_run`` — prepares zero-leakage point-in-time Pass-1 (base+specialized)
   and Pass-2 (declaratively triggered lenses) workspaces for external LLM execution.
4. ``evaluate_live_run`` & ``compare_scorecards`` — scores real external LLM / StockWiki
   observations on AUC, Cohen's d, Precision@K, per-market & per-trap-taxonomy catch
   rate, LLM 5-7 score compression, temporal hindsight leakage (published_at > as_of),
   and per-question discriminative power (empirical Wave B input).
"""
from __future__ import annotations

import hashlib
import json
import math
import sqlite3
import statistics
import tempfile
from collections import defaultdict
from collections.abc import Mapping, Sequence
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any

from iqs_scan import REPO_ROOT
from iqs_scan.questions import api as qapi
from iqs_scan.questions import question_sets as qs
from iqs_scan.questions import routing as route_engine
from iqs_scan.workbench import dashboard_iqs_insights as ins
from iqs_scan.workbench import worker_catalog as wc

DEFAULT_COHORT_PATH = REPO_ROOT / "benchmarks" / "red_green" / "cohort.v1.json"
BENCHMARK_UNIVERSE_ID = "BENCH_RED_GREEN_V1"

_SCAN_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS quick_scan_entity (
    entity_id TEXT PRIMARY KEY,
    canonical_name TEXT,
    incorporation_country TEXT,
    identity_state TEXT
);
CREATE TABLE IF NOT EXISTS quick_scan_security (
    security_id TEXT PRIMARY KEY,
    entity_id TEXT,
    market TEXT,
    exchange TEXT,
    ticker TEXT,
    currency TEXT,
    listing_status TEXT
);
CREATE TABLE IF NOT EXISTS quick_scan_member (
    universe_id TEXT,
    entity_id TEXT,
    membership_status TEXT,
    priority INTEGER
);
"""

_OBS_SCHEMA_SQL = """
CREATE TABLE IF NOT EXISTS quick_scan_observation (
    observation_id TEXT PRIMARY KEY,
    entity_id TEXT,
    security_id TEXT,
    question_id TEXT,
    scope TEXT,
    observed_at TEXT,
    information_cutoff TEXT,
    provider TEXT,
    model_resolved TEXT,
    answer_status TEXT,
    reported_score REAL,
    review_status TEXT,
    publication_status TEXT,
    import_sequence INTEGER,
    payload_json TEXT
);
"""

_RED_FLAG_LENS_IDS = frozenset({
    "accounting_redflags_deep",
    "governance_redflags_deep",
    "solvency_stress_deep",
})
_ARCHETYPE_DEEP_LENS_IDS = frozenset({
    "middleman_deep",
    "critical_part_deep",
    "razor_blade_deep",
    "network_deep",
    "scale_shared_deep",
    "toll_pricing_deep",
    "workflow_lockin_deep",
})


def _utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _file_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def load_cohort(cohort_path: Path | str = DEFAULT_COHORT_PATH) -> dict[str, Any]:
    path = Path(cohort_path)
    doc = json.loads(path.read_text(encoding="utf-8-sig"))
    if not isinstance(doc, dict) or doc.get("schema_version") != "iqs-red-green-cohort/1":
        raise ValueError(f"Invalid red/green cohort schema at {path}")
    companies = doc.get("companies")
    if not isinstance(companies, list) or not companies:
        raise ValueError(f"Cohort has no companies at {path}")
    return doc


def _resolve_benchmark_package_id(iqs_root: Path, package_id: str | None = None) -> str:
    if isinstance(package_id, str) and package_id.strip():
        return package_id.strip()
    # Prefer the latest routing package with fact bank if present; else default routing package.
    pkg_dir = iqs_root / "questions" / "releases" / "packages"
    default_route = qapi.resolve_default_routing_package_id(root=iqs_root)
    if pkg_dir.is_dir() and default_route:
        try:
            route_pkg = json.loads((pkg_dir / f"{default_route}.json").read_text(encoding="utf-8-sig"))
            route_rel = route_pkg.get("release_id")
            for cand in sorted(pkg_dir.glob("pkg_*.json")):
                data = json.loads(cand.read_text(encoding="utf-8-sig"))
                if (
                    data.get("release_id") == route_rel
                    and "questions/facts.json" in (data.get("format_resources") or {})
                ):
                    return str(data["package_id"])
        except Exception:
            pass
    if default_route:
        return default_route
    raise ValueError(f"No routing package available under {iqs_root}")


def _filter_companies(
    companies: Sequence[Mapping[str, Any]],
    *,
    markets: Sequence[str] | None = None,
    entity_ids: Sequence[str] | None = None,
    sample_per_group: int | None = None,
) -> list[dict[str, Any]]:
    selected = [dict(c) for c in companies]
    if markets:
        allowed_m = {m.strip().upper() for m in markets if m.strip()}
        selected = [c for c in selected if str(c.get("market") or "").upper() in allowed_m]
    if entity_ids:
        wanted = {e.strip() for e in entity_ids if e.strip()}
        selected = [c for c in selected if c.get("entity_id") in wanted]
    if sample_per_group is not None:
        if sample_per_group <= 0:
            raise ValueError("sample_per_group must be > 0")
        greens = [c for c in selected if c.get("group") == "green"]
        reds = [c for c in selected if c.get("group") == "red"]
        # Round-robin across markets so small samples remain cross-market balanced.
        def _balanced_take(items: list[dict[str, Any]], n: int) -> list[dict[str, Any]]:
            by_mkt: dict[str, list[dict[str, Any]]] = defaultdict(list)
            for item in items:
                by_mkt[str(item.get("market") or "")].append(item)
            out: list[dict[str, Any]] = []
            mkt_keys = [m for m in ("CN", "HK", "US") if m in by_mkt] + sorted(
                m for m in by_mkt if m not in {"CN", "HK", "US"}
            )
            while len(out) < n and any(by_mkt.values()):
                for m in mkt_keys:
                    if by_mkt[m] and len(out) < n:
                        out.append(by_mkt[m].pop(0))
            return out

        selected = _balanced_take(greens, sample_per_group) + _balanced_take(reds, sample_per_group)
    return selected


def _seed_scan_db(scan_db: Path, companies: Sequence[Mapping[str, Any]]) -> None:
    scan_db.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(scan_db)
    con.executescript(_SCAN_SCHEMA_SQL)
    con.execute("DELETE FROM quick_scan_member WHERE universe_id = ?", (BENCHMARK_UNIVERSE_ID,))
    for idx, c in enumerate(companies, 1):
        eid = str(c["entity_id"])
        sec_id = f"SEC_{eid}"
        con.execute(
            "INSERT OR REPLACE INTO quick_scan_entity VALUES (?, ?, ?, ?)",
            (eid, c["name"], c["market"], "active"),
        )
        con.execute(
            "INSERT OR REPLACE INTO quick_scan_security VALUES (?, ?, ?, ?, ?, ?, ?)",
            (sec_id, eid, c["market"], c["exchange"], c["ticker"], c["currency"], "active"),
        )
        con.execute(
            "INSERT INTO quick_scan_member VALUES (?, ?, ?, ?)",
            (BENCHMARK_UNIVERSE_ID, eid, "active", idx),
        )
    con.commit()
    con.close()


def _profile_entry_from_company(company: Mapping[str, Any]) -> dict[str, Any]:
    rp = company["routing_profile"]
    entry: dict[str, Any] = {
        "entity_id": company["entity_id"],
        "verified_facts": list(rp["verified_facts"]),
    }
    if rp.get("business_subtype"):
        entry["business_subtype"] = rp["business_subtype"]
    return entry


def _route_company(
    company: Mapping[str, Any],
    *,
    package_id: str,
    iqs_root: Path,
    enabled_lenses: Sequence[str] | None = None,
    requested_mode: str = "full",
) -> dict[str, Any]:
    eid = str(company["entity_id"])
    route_input = {
        "entity_id": eid,
        "identity_ref": f"benchmark:{eid}",
        "company": company["name"],
        "ticker": company["ticker"],
        "exchange": company["exchange"],
        "as_of": company["as_of"],
        "security_id": f"SEC_{eid}",
        "requested_mode": requested_mode,
        "verified_facts": company["routing_profile"]["verified_facts"],
    }
    user_policy = {"enabled_lenses": list(enabled_lenses)} if enabled_lenses else None
    return route_engine.resolve_route_decision(
        route_input,
        package_id=package_id,
        user_policy=user_policy,
        now_utc=f"{company['as_of']}T12:00:00Z",
        root=iqs_root,
    )


def validate_cohort(
    *,
    cohort_path: Path | str = DEFAULT_COHORT_PATH,
    iqs_root: Path | str = REPO_ROOT,
    package_id: str | None = None,
    route_check: bool = True,
) -> dict[str, Any]:
    """Validate cohort balance, schema integrity, and real v3.6.0 routing for every company."""
    root = Path(iqs_root)
    doc = load_cohort(cohort_path)
    companies = doc["companies"]
    resolved_pkg = _resolve_benchmark_package_id(root, package_id)
    catalog = wc.load_active_question_bank_catalog(root, module_package_id=resolved_pkg)
    if catalog is None:
        raise ValueError(f"Failed to load catalog for package {resolved_pkg}")

    known_qids: set[str] = set()
    supersedes_to_current: dict[str, str] = {}
    for mod in catalog["modules"].values():
        for q in mod.get("questions") or ():
            if isinstance(q, Mapping) and isinstance(q.get("id"), str):
                qid_cur = q["id"]
                known_qids.add(qid_cur)
                sup = q.get("supersedes")
                if isinstance(sup, str) and sup:
                    supersedes_to_current[sup] = qid_cur
    subtypes_ctx = catalog["contexts"].get("subtypes") or {}

    seen_ids: set[str] = set()
    by_market_group: dict[str, dict[str, int]] = defaultdict(lambda: {"green": 0, "red": 0})
    categories_seen: dict[str, set[str]] = {"green": set(), "red": set()}
    industries_covered: set[str] = set()
    types_covered: set[str] = set()
    issues: list[str] = []

    for c in companies:
        eid = str(c.get("entity_id") or "")
        if not eid or eid in seen_ids:
            issues.append(f"duplicate_or_empty_entity_id:{eid}")
        seen_ids.add(eid)
        group = str(c.get("group") or "")
        market = str(c.get("market") or "")
        if group not in {"green", "red"}:
            issues.append(f"invalid_group:{eid}:{group}")
            continue
        by_market_group[market][group] += 1
        categories_seen[group].add(str(c.get("category") or "unknown"))
        try:
            date.fromisoformat(str(c.get("as_of") or ""))
        except ValueError:
            issues.append(f"invalid_as_of:{eid}:{c.get('as_of')}")

        rp = c.get("routing_profile") or {}
        ctype = rp.get("company_type")
        inds = list(rp.get("industries") or ())
        if isinstance(ctype, str):
            types_covered.add(ctype)
        industries_covered.update(str(i) for i in inds)

        sub = rp.get("business_subtype")
        if sub:
            allowed_subs = {
                s for parent in [ctype, *inds] if parent
                for s in (subtypes_ctx.get(parent) or {})
            }
            if sub not in allowed_subs:
                issues.append(f"invalid_business_subtype:{eid}:{sub}")

        prof_entry = _profile_entry_from_company(c)
        spec = wc._resolve_entity_profile_spec(eid, f"prof_{eid}", prof_entry, catalog)
        if spec is None:
            issues.append(f"spec_resolution_failed:{eid}")
        if route_check:
            try:
                decision = _route_company(c, package_id=resolved_pkg, iqs_root=root)
                if decision.get("status") != "resolved":
                    issues.append(f"route_not_resolved:{eid}:{decision.get('status')}")
            except Exception as exc:
                issues.append(f"route_error:{eid}:{exc}")

        ref = c.get("reference_scores") or {}
        for section in ("core", "exp", "arch", "lenses"):
            for qid, val in (ref.get(section) or {}).items():
                if qid not in known_qids and qid not in supersedes_to_current:
                    issues.append(f"unknown_reference_qid:{eid}:{qid}")
                if not isinstance(val, (int, float)) or isinstance(val, bool) or not 1 <= float(val) <= 10:
                    issues.append(f"invalid_reference_score:{eid}:{qid}:{val}")

    if issues:
        raise ValueError("Cohort validation failed: " + "; ".join(issues[:10]))

    return {
        "valid": True,
        "cohort_version": doc.get("dataset_version"),
        "package_id": resolved_pkg,
        "total_companies": len(companies),
        "by_market_group": {m: dict(cnts) for m, cnts in sorted(by_market_group.items())},
        "green_categories": sorted(categories_seen["green"]),
        "red_categories": sorted(categories_seen["red"]),
        "types_covered": sorted(types_covered),
        "industries_covered": sorted(industries_covered),
    }


def _roc_auc(pos_scores: Sequence[float], neg_scores: Sequence[float]) -> float | None:
    if not pos_scores or not neg_scores:
        return None
    wins = 0.0
    total = len(pos_scores) * len(neg_scores)
    for p in pos_scores:
        for n in neg_scores:
            if p > n:
                wins += 1.0
            elif p == n:
                wins += 0.5
    return round(wins / total, 4)


def _cohens_d(pos: Sequence[float], neg: Sequence[float]) -> float | None:
    if not pos or not neg:
        return None
    mean_p, mean_n = statistics.mean(pos), statistics.mean(neg)
    var_p = statistics.variance(pos) if len(pos) > 1 else 0.0
    var_n = statistics.variance(neg) if len(neg) > 1 else 0.0
    pooled = math.sqrt((var_p + var_n) / 2.0)
    return round((mean_p - mean_n) / pooled, 2) if pooled > 1e-9 else 99.0


def _precision_at_k(rows: Sequence[Mapping[str, Any]], score_key: str, k: int) -> float | None:
    ranked = [r for r in rows if r.get(score_key) is not None]
    if not ranked:
        return None
    ranked.sort(key=lambda r: (-float(r[score_key]), str(r["entity_id"])))
    top = ranked[: min(k, len(ranked))]
    hits = sum(1 for r in top if r["group"] == "green")
    return round(hits / len(top), 4)


def _group_stats(rows: Sequence[Mapping[str, Any]], score_key: str) -> dict[str, Any]:
    pos = [float(r[score_key]) for r in rows if r["group"] == "green" and r.get(score_key) is not None]
    neg = [float(r[score_key]) for r in rows if r["group"] == "red" and r.get(score_key) is not None]
    if not pos or not neg:
        return {"green_count": len(pos), "red_count": len(neg), "auc": None}
    min_pos = round(min(pos), 2)
    max_neg = round(max(neg), 2)
    return {
        "green_count": len(pos),
        "red_count": len(neg),
        "green_mean": round(statistics.mean(pos), 2),
        "red_mean": round(statistics.mean(neg), 2),
        "mean_gap": round(statistics.mean(pos) - statistics.mean(neg), 2),
        "min_green": min_pos,
        "max_red": max_neg,
        "separation_margin": round(min_pos - max_neg, 2),
        "red_above_min_green": sum(1 for n in neg if n >= min_pos),
        "auc": _roc_auc(pos, neg),
        "cohens_d": _cohens_d(pos, neg),
        "precision_at_10": _precision_at_k(rows, score_key, 10),
        "precision_at_20": _precision_at_k(rows, score_key, 20),
    }


def _compress_score(raw: float, strength: float = 0.45, center: float = 5.5) -> float:
    val = center + (raw - center) * (1.0 - strength)
    return float(round(max(1.0, min(10.0, val)), 0))


def _is_company_flagged(row: Mapping[str, Any]) -> bool:
    return bool(
        row.get("veto_flags")
        or row.get("lens_alerts")
        or any(a.get("tier") == "trap" for a in (row.get("moat_archetypes") or ()))
    )


def _composite_v360_score(row: Mapping[str, Any], lens_avgs: Mapping[str, float | None]) -> float | None:
    raw_q = row.get("quality_score")
    if raw_q is None:
        return None
    q = float(raw_q)
    penalty = 0.0
    rf = lens_avgs.get("red_flag_avg")
    sub = lens_avgs.get("subtype_alpha_avg")
    if rf is not None and rf < 5.0:
        penalty += (5.0 - rf) * 0.45
    if sub is not None and sub < 5.0:
        penalty += (5.0 - sub) * 0.45
    trap_count = sum(1 for a in (row.get("moat_archetypes") or ()) if a.get("tier") == "trap")
    penalty += trap_count * 0.6
    bonus = 0.0
    verified_count = sum(1 for a in (row.get("moat_archetypes") or ()) if a.get("tier") == "verified")
    arch_deep = lens_avgs.get("archetype_deep_avg")
    if verified_count > 0 and (arch_deep or 0.0) >= 7.5:
        bonus += min(0.8, verified_count * 0.35)
    return round(max(1.0, min(10.0, q - penalty + bonus)), 2)


def _read_observations_raw(obs_db: Path) -> dict[str, dict[str, dict[str, Any]]]:
    """Read latest observation per (entity_id, question_id) directly for leakage & per-question audits."""
    if not obs_db.is_file():
        return {}
    con = sqlite3.connect(f"file:{obs_db.resolve().as_posix()}?mode=ro", uri=True)
    con.row_factory = sqlite3.Row
    result: dict[str, dict[str, dict[str, Any]]] = defaultdict(dict)
    try:
        rows = con.execute(
            """
            SELECT entity_id, question_id, answer_status, reported_score,
                   observed_at, model_resolved, import_sequence, payload_json
            FROM quick_scan_observation
            ORDER BY import_sequence ASC, observed_at ASC
            """
        ).fetchall()
        for row in rows:
            result[str(row["entity_id"])][str(row["question_id"])] = dict(row)
    finally:
        con.close()
    return dict(result)


def _extract_lens_bucket_avgs(
    obs_by_q: Mapping[str, Mapping[str, Any]],
    catalog: Mapping[str, Any],
) -> dict[str, float | None]:
    q_to_mod: dict[str, str] = {}
    for mod_id, mod in (catalog.get("modules") or {}).items():
        if not isinstance(mod, Mapping) or mod.get("kind") != "lenses":
            continue
        for q in mod.get("questions") or ():
            if isinstance(q, Mapping) and isinstance(q.get("id"), str):
                q_to_mod[q["id"]] = str(mod_id)

    rf_vals: list[float] = []
    arch_vals: list[float] = []
    sub_vals: list[float] = []
    for qid, rec in obs_by_q.items():
        mod_id = q_to_mod.get(qid)
        if not mod_id or rec.get("answer_status") != "scored":
            continue
        sc = rec.get("reported_score")
        if sc is None:
            continue
        val = float(sc)
        if mod_id in _RED_FLAG_LENS_IDS:
            rf_vals.append(val)
        elif mod_id in _ARCHETYPE_DEEP_LENS_IDS:
            arch_vals.append(val)
        else:
            sub_vals.append(val)
    return {
        "red_flag_avg": round(statistics.mean(rf_vals), 2) if rf_vals else None,
        "archetype_deep_avg": round(statistics.mean(arch_vals), 2) if arch_vals else None,
        "subtype_alpha_avg": round(statistics.mean(sub_vals), 2) if sub_vals else None,
    }


def _audit_hindsight_leakage(
    companies: Sequence[Mapping[str, Any]],
    raw_obs: Mapping[str, Mapping[str, Mapping[str, Any]]],
) -> dict[str, Any]:
    """Detect temporal hindsight leakage where cited evidence published_at > company.as_of."""
    total_obs_with_evidence = 0
    total_citations = 0
    leaked_citations = 0
    leaked_observations = 0
    leaked_entities: list[dict[str, Any]] = []

    for c in companies:
        eid = str(c["entity_id"])
        cutoff = date.fromisoformat(str(c["as_of"]))
        entity_leaks: list[dict[str, str]] = []
        for qid, rec in (raw_obs.get(eid) or {}).items():
            raw_payload = rec.get("payload_json")
            if not isinstance(raw_payload, str) or not raw_payload.strip():
                continue
            try:
                parsed = json.loads(raw_payload)
            except ValueError:
                continue
            ans = parsed.get("answer") if isinstance(parsed, Mapping) else None
            ev_list = ans.get("evidence") if isinstance(ans, Mapping) else None
            if not isinstance(ev_list, list) or not ev_list:
                continue
            total_obs_with_evidence += 1
            obs_leaked = False
            for ev in ev_list:
                if not isinstance(ev, Mapping):
                    continue
                total_citations += 1
                pub = ev.get("published_at")
                if not isinstance(pub, str) or not pub.strip() or pub.strip().lower() == "unknown":
                    continue
                try:
                    pub_date = date.fromisoformat(pub.strip()[:10])
                except ValueError:
                    continue
                if pub_date > cutoff:
                    leaked_citations += 1
                    obs_leaked = True
                    entity_leaks.append({
                        "question_id": qid,
                        "published_at": pub.strip()[:10],
                        "as_of": str(c["as_of"]),
                        "url": str(ev.get("url") or ""),
                    })
            if obs_leaked:
                leaked_observations += 1
        if entity_leaks:
            leaked_entities.append({
                "entity_id": eid,
                "name": c["name"],
                "as_of": c["as_of"],
                "leaked_count": len(entity_leaks),
                "samples": entity_leaks[:5],
            })

    return {
        "total_observations_with_evidence": total_obs_with_evidence,
        "total_citations_checked": total_citations,
        "leaked_observations": leaked_observations,
        "leaked_citations": leaked_citations,
        "citation_leakage_rate": round(leaked_citations / total_citations, 4) if total_citations else 0.0,
        "leaked_entities": leaked_entities,
    }


def _audit_score_compression(
    companies: Sequence[Mapping[str, Any]],
    raw_obs: Mapping[str, Mapping[str, Mapping[str, Any]]],
) -> dict[str, Any]:
    """Measure score dispersion and detect LLM 5-7 compression."""
    all_scores: list[float] = []
    for c in companies:
        eid = str(c["entity_id"])
        for rec in (raw_obs.get(eid) or {}).values():
            if rec.get("answer_status") == "scored" and rec.get("reported_score") is not None:
                all_scores.append(float(rec["reported_score"]))
    if not all_scores:
        return {"total_scored": 0, "compression_warning": False}
    n = len(all_scores)
    low_1_4 = sum(1 for s in all_scores if s <= 4.0)
    mid_5_7 = sum(1 for s in all_scores if 5.0 <= s <= 7.0)
    high_8_10 = sum(1 for s in all_scores if s >= 8.0)
    mid_ratio = round(mid_5_7 / n, 4)
    std_dev = round(statistics.pstdev(all_scores), 3) if n > 1 else 0.0
    return {
        "total_scored": n,
        "mean": round(statistics.mean(all_scores), 2),
        "std_dev": std_dev,
        "share_1_to_4": round(low_1_4 / n, 4),
        "share_5_to_7": mid_ratio,
        "share_8_to_10": round(high_8_10 / n, 4),
        "compression_warning": mid_ratio >= 0.70 or std_dev < 1.35,
    }


def _per_question_discrimination(
    companies: Sequence[Mapping[str, Any]],
    raw_obs: Mapping[str, Mapping[str, Mapping[str, Any]]],
    catalog: Mapping[str, Any],
) -> list[dict[str, Any]]:
    """Rank every question/construct by ROC-AUC and GREEN-vs-RED gap (Wave B empirical signal)."""
    qid_to_construct: dict[str, str] = {}
    qid_to_module: dict[str, str] = {}
    for mod_id, mod in (catalog.get("modules") or {}).items():
        if not isinstance(mod, Mapping):
            continue
        for q in mod.get("questions") or ():
            if not isinstance(q, Mapping) or not isinstance(q.get("id"), str):
                continue
            qid = q["id"]
            qid_to_module[qid] = str(mod_id)
            cid = q.get("construct_id")
            if isinstance(cid, str) and cid:
                qid_to_construct[qid] = cid

    buckets: dict[str, dict[str, list[float]]] = defaultdict(lambda: {"green": [], "red": []})
    for c in companies:
        eid = str(c["entity_id"])
        grp = str(c["group"])
        for qid, rec in (raw_obs.get(eid) or {}).items():
            if rec.get("answer_status") != "scored" or rec.get("reported_score") is None:
                continue
            # Roll type replacements into their canonical core construct slot for cross-type comparison.
            slot = qid_to_construct.get(qid, qid)
            buckets[slot][grp].append(float(rec["reported_score"]))

    ranking: list[dict[str, Any]] = []
    for slot, grp_vals in buckets.items():
        g_vals, r_vals = grp_vals["green"], grp_vals["red"]
        if len(g_vals) < 2 or len(r_vals) < 2:
            continue
        auc = _roc_auc(g_vals, r_vals)
        gap = round(statistics.mean(g_vals) - statistics.mean(r_vals), 2)
        ranking.append({
            "question_or_construct": slot,
            "module_id": qid_to_module.get(slot, "core"),
            "green_n": len(g_vals),
            "red_n": len(r_vals),
            "green_mean": round(statistics.mean(g_vals), 2),
            "red_mean": round(statistics.mean(r_vals), 2),
            "mean_gap": gap,
            "auc": auc,
        })
    ranking.sort(key=lambda item: (-(item["auc"] or 0.0), -item["mean_gap"], item["question_or_construct"]))
    return ranking


def evaluate_live_run(
    observations_db: Path | str,
    *,
    cohort_path: Path | str = DEFAULT_COHORT_PATH,
    scan_db: Path | str | None = None,
    iqs_root: Path | str = REPO_ROOT,
    package_id: str | None = None,
    model_label: str = "live-llm",
    markets: Sequence[str] | None = None,
    entity_ids: Sequence[str] | None = None,
    output_json: Path | str | None = None,
    output_md: Path | str | None = None,
) -> dict[str, Any]:
    """Evaluate real external LLM or StockWiki observations against the Red/Green ground truth."""
    root = Path(iqs_root)
    obs_path = Path(observations_db)
    if not obs_path.is_file():
        raise FileNotFoundError(f"Observations database not found: {obs_path}")
    doc = load_cohort(cohort_path)
    companies = _filter_companies(doc["companies"], markets=markets, entity_ids=entity_ids)
    resolved_pkg = _resolve_benchmark_package_id(root, package_id)
    catalog = wc.load_active_question_bank_catalog(root, module_package_id=resolved_pkg)
    if catalog is None:
        raise ValueError(f"Failed to load catalog for package {resolved_pkg}")

    raw_obs = _read_observations_raw(obs_path)
    routing_profiles = {f"prof_{c['entity_id']}": _profile_entry_from_company(c) for c in companies}

    with tempfile.TemporaryDirectory() as tmp:
        tmp_root = Path(tmp)
        ws = tmp_root / "ws"
        qdir = ws / "data" / "quick_scan"
        qdir.mkdir(parents=True)
        state = tmp_root / "state"
        state.mkdir()

        target_scan_db = Path(scan_db) if scan_db else (qdir / "scan.sqlite")
        if scan_db is None:
            _seed_scan_db(target_scan_db, companies)
        else:
            # Copy scan_db into temp workspace layout alongside obs_db copy/symlink-free path
            (qdir / "scan.sqlite").write_bytes(target_scan_db.read_bytes())
        (qdir / "scan_observations.sqlite").write_bytes(obs_path.read_bytes())

        cfg = {
            "workspace_root": str(ws),
            "state_root": str(state),
            "universe_id": BENCHMARK_UNIVERSE_ID,
            "prepare": {
                "module_package_id": resolved_pkg,
                "routing_profiles": routing_profiles,
            },
        }
        lb = ins.read_leaderboard(cfg, iqs_root=root, status="all", sort_by="quality_score", sort_dir="desc", limit=500)
        by_id = {row["entity_id"]: row for row in lb["items"]}

    company_rows: list[dict[str, Any]] = []
    for c in companies:
        eid = str(c["entity_id"])
        row = by_id.get(eid)
        ent_obs = raw_obs.get(eid) or {}
        if row is None:
            continue
        lens_avgs = _extract_lens_bucket_avgs(ent_obs, catalog)
        flagged = _is_company_flagged(row)
        v360_score = _composite_v360_score(row, lens_avgs)
        company_rows.append({
            "entity_id": eid,
            "group": c["group"],
            "name": c["name"],
            "ticker": c["ticker"],
            "market": c["market"],
            "as_of": c["as_of"],
            "category": c["category"],
            "mirror_pair": c.get("mirror_pair"),
            "answered_count": row["answered_count"],
            "scored_count": row["scored_count"],
            "avg_reported_score": row["avg_reported_score"],
            "quality_score": row["quality_score"],
            "quality_score_uncapped": row["quality_score_uncapped"],
            "attractiveness_score": row["attractiveness_score"],
            "reversal_score": row.get("reversal_score"),
            "reversal_score_uncapped": row.get("reversal_score_uncapped"),
            "reversal_status": row.get("reversal_status"),
            "reversal_flags": row.get("reversal_flags") or [],
            "v360_composite_score": v360_score,
            "veto_capped": row["veto_capped"],
            "veto_flags": row["veto_flags"],
            "lens_alerts": row["lens_alerts"],
            "moat_archetypes": row["moat_archetypes"],
            "flagged": flagged,
            "severe_flagged": bool(
                row["veto_flags"] or any(a["severity"] == "severe" for a in row["lens_alerts"])
            ),
            **lens_avgs,
        })

    evaluated_rows = [r for r in company_rows if r["scored_count"] > 0]
    green_rows = [r for r in evaluated_rows if r["group"] == "green"]
    red_rows = [r for r in evaluated_rows if r["group"] == "red"]

    # Alert/veto binary filter confusion matrix (what happens when user checks exclude_vetoed + exclude_lens_alerts)
    tp_traps_caught = sum(1 for r in red_rows if r["flagged"])
    fp_compounders_flagged = sum(1 for r in green_rows if r["flagged"])
    tn_compounders_clean = len(green_rows) - fp_compounders_flagged
    fn_traps_missed = len(red_rows) - tp_traps_caught

    rev_red_blocked = sum(1 for r in red_rows if r.get("reversal_status") in {"blocked", "premature"})
    rev_green_eligible = sum(1 for r in green_rows if r.get("reversal_status") == "eligible")
    rev_green_blocked = sum(1 for r in green_rows if r.get("reversal_status") in {"blocked", "premature"})

    by_market: dict[str, Any] = {}
    for m in ("CN", "HK", "US"):
        m_rows = [r for r in evaluated_rows if r["market"] == m]
        if not m_rows:
            continue
        m_g = [r for r in m_rows if r["group"] == "green"]
        m_r = [r for r in m_rows if r["group"] == "red"]
        by_market[m] = {
            "quality_score": _group_stats(m_rows, "quality_score"),
            "v360_composite": _group_stats(m_rows, "v360_composite_score"),
            "trap_catch_rate": round(sum(1 for r in m_r if r["flagged"]) / len(m_r), 4) if m_r else None,
            "compounder_fp_rate": round(sum(1 for r in m_g if r["flagged"]) / len(m_g), 4) if m_g else None,
        }

    by_trap_taxonomy: dict[str, Any] = {}
    for cat in sorted({r["category"] for r in red_rows}):
        c_rows = [r for r in red_rows if r["category"] == cat]
        q_vals = [float(r["quality_score"]) for r in c_rows if r["quality_score"] is not None]
        v_vals = [float(r["v360_composite_score"]) for r in c_rows if r["v360_composite_score"] is not None]
        by_trap_taxonomy[cat] = {
            "count": len(c_rows),
            "caught_count": sum(1 for r in c_rows if r["flagged"]),
            "severe_or_veto_count": sum(1 for r in c_rows if r["severe_flagged"]),
            "catch_rate": round(sum(1 for r in c_rows if r["flagged"]) / len(c_rows), 4),
            "mean_quality_score": round(statistics.mean(q_vals), 2) if q_vals else None,
            "mean_v360_score": round(statistics.mean(v_vals), 2) if v_vals else None,
        }

    missed_traps = [
        {
            "entity_id": r["entity_id"],
            "name": r["name"],
            "market": r["market"],
            "category": r["category"],
            "quality_score": r["quality_score"],
            "v360_composite_score": r["v360_composite_score"],
        }
        for r in red_rows
        if not r["flagged"]
    ]
    false_positive_compounders = [
        {
            "entity_id": r["entity_id"],
            "name": r["name"],
            "market": r["market"],
            "category": r["category"],
            "quality_score": r["quality_score"],
            "lens_alerts": r["lens_alerts"],
            "veto_flags": r["veto_flags"],
        }
        for r in green_rows
        if r["flagged"]
    ]

    scorecard = {
        "schema_version": "iqs-red-green-scorecard/1",
        "generated_at": _utc_now_iso(),
        "model_label": model_label,
        "cohort_version": doc.get("dataset_version"),
        "package_id": resolved_pkg,
        "coverage": {
            "total_target": len(companies),
            "evaluated": len(evaluated_rows),
            "green_evaluated": len(green_rows),
            "red_evaluated": len(red_rows),
        },
        "overall": {
            "avg_reported_score": _group_stats(evaluated_rows, "avg_reported_score"),
            "quality_score": _group_stats(evaluated_rows, "quality_score"),
            "attractiveness_score": _group_stats(evaluated_rows, "attractiveness_score"),
            "reversal_score": _group_stats(evaluated_rows, "reversal_score"),
            "v360_composite": _group_stats(evaluated_rows, "v360_composite_score"),
        },
        "reversal_gate_confusion": {
            "red_blocked_or_premature": rev_red_blocked,
            "red_missed": len(red_rows) - rev_red_blocked,
            "green_eligible": rev_green_eligible,
            "green_false_blocked": rev_green_blocked,
            "trap_block_rate": round(rev_red_blocked / len(red_rows), 4) if red_rows else None,
            "winner_pass_rate": round(rev_green_eligible / len(green_rows), 4) if green_rows else None,
        },
        "alert_filter_confusion": {
            "traps_caught": tp_traps_caught,
            "traps_missed": fn_traps_missed,
            "compounders_clean": tn_compounders_clean,
            "compounders_false_positive": fp_compounders_flagged,
            "trap_recall": round(tp_traps_caught / len(red_rows), 4) if red_rows else None,
            "compounder_fp_rate": round(fp_compounders_flagged / len(green_rows), 4) if green_rows else None,
            "clean_pool_precision": (
                round(tn_compounders_clean / (tn_compounders_clean + fn_traps_missed), 4)
                if (tn_compounders_clean + fn_traps_missed) > 0
                else None
            ),
        },
        "by_market": by_market,
        "by_trap_taxonomy": by_trap_taxonomy,
        "compression_audit": _audit_score_compression(companies, raw_obs),
        "hindsight_leakage_audit": _audit_hindsight_leakage(companies, raw_obs),
        "per_question_discrimination": _per_question_discrimination(companies, raw_obs, catalog),
        "missed_traps": missed_traps,
        "false_positive_compounders": false_positive_compounders,
        "companies": company_rows,
    }

    if output_json:
        out_j = Path(output_json)
        out_j.parent.mkdir(parents=True, exist_ok=True)
        out_j.write_text(json.dumps(scorecard, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    if output_md:
        out_m = Path(output_md)
        out_m.parent.mkdir(parents=True, exist_ok=True)
        out_m.write_text(render_scorecard_markdown(scorecard), encoding="utf-8")
    return scorecard


def _write_simulated_obs_db(
    obs_db: Path,
    companies: Sequence[Mapping[str, Any]],
    catalog: Mapping[str, Any],
    *,
    scenario: str,
) -> dict[str, list[str]]:
    """Populate a realistic SQLite observations DB for offline structural/stress simulation."""
    obs_db.parent.mkdir(parents=True, exist_ok=True)
    con = sqlite3.connect(obs_db)
    con.executescript(_OBS_SCHEMA_SQL)
    triggered_by_entity: dict[str, list[str]] = {}
    seq = 0

    compress = scenario in {"llm_5_7_compressed", "wave_b_stockwiki_compressed"}
    apply_wave_b = scenario in {"wave_b_stockwiki_normal", "wave_b_stockwiki_compressed"}
    optical_illusion = scenario == "optical_trap_illusion"

    def _xform(val: float, *, is_trap_optical: bool = False) -> float:
        out = min(9.0, val + 1.5) if (optical_illusion and is_trap_optical) else float(val)
        return _compress_score(out) if compress else out

    optical_qids = {
        "IQS_01", "IQS_02", "IQS_10", "IQS_19", "IQS_20", "IQS_22",
        "BANK_06", "PROPERTY_DEVELOPER_06", "HOLDING_06", "CAPITAL_MARKETS_06",
    }

    supersedes_to_current: dict[str, str] = {}
    for mod in (catalog.get("modules") or {}).values():
        if not isinstance(mod, Mapping):
            continue
        for q in mod.get("questions") or ():
            if isinstance(q, Mapping) and isinstance(q.get("id"), str):
                sup = q.get("supersedes")
                if isinstance(sup, str) and sup:
                    supersedes_to_current[sup] = q["id"]

    for c in companies:
        eid = str(c["entity_id"])
        sec_id = f"SEC_{eid}"
        ref = c["reference_scores"]
        is_red = c["group"] == "red"
        prof_entry = _profile_entry_from_company(c)
        spec = wc._resolve_entity_profile_spec(eid, f"prof_{eid}", prof_entry, catalog)
        assert spec is not None, f"Spec resolution failed for {eid}"

        all_scores: dict[str, float | None] = {}
        for qid, val in ref["core"].items():
            base = ref.get("wave_b_adj", {}).get(qid, val) if apply_wave_b else val
            eff_qid = supersedes_to_current.get(qid, qid)
            all_scores[eff_qid] = _xform(base, is_trap_optical=(is_red and qid in optical_qids))
        for qid, val in ref["exp"].items():
            eff_qid = supersedes_to_current.get(qid, qid)
            all_scores[eff_qid] = _xform(val)
        for i in range(1, 8):
            aqid = f"ARCH_0{i}"
            raw_a = ref["arch"].get(aqid)
            all_scores[aqid] = None if raw_a is None else _xform(raw_a)
        for rqid, rval in (ref.get("ai_radar") or {}).items():
            eff_rqid = supersedes_to_current.get(rqid, rqid)
            all_scores[eff_rqid] = None if rval is None else _xform(rval)

        obs_for_triggers = {
            qid: (
                {"answer_status": "scored", "reported_score": sc}
                if sc is not None
                else {"answer_status": "not_applicable", "reported_score": None}
            )
            for qid, sc in all_scores.items()
        }
        triggered = wc.resolve_triggered_lenses(spec, obs_for_triggers, catalog)
        triggered_by_entity[eid] = triggered

        for lid in triggered:
            mod = catalog["modules"][lid]
            for q in mod["questions"]:
                lqid = q["id"]
                sup_qid = q.get("supersedes")
                if lqid in ref["lenses"]:
                    all_scores[lqid] = _xform(ref["lenses"][lqid])
                elif isinstance(sup_qid, str) and sup_qid in ref["lenses"]:
                    all_scores[lqid] = _xform(ref["lenses"][sup_qid])

        for qid, sc in all_scores.items():
            seq += 1
            status = "scored" if sc is not None else "not_applicable"
            trend = ref.get("trends", {}).get(qid, "stable")
            payload = json.dumps({
                "answer": {
                    "status": status,
                    "score": int(sc) if sc is not None else None,
                    "confidence": "high",
                    "trend": trend,
                    "summary": f"Point-in-time simulation ({scenario}) as of {c['as_of']}",
                    "evidence": [
                        {
                            "title": f"{c['name']} filing",
                            "url": f"https://example.invalid/{eid.lower()}/{qid.lower()}",
                            "published_at": c["as_of"],
                            "period": c["as_of"][:4],
                            "claim": "Simulated point-in-time citation",
                        }
                    ],
                }
            }, ensure_ascii=False)
            con.execute(
                "INSERT INTO quick_scan_observation VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    f"sim_{seq}", eid, sec_id, qid, "entity",
                    f"{c['as_of']}T12:00:00Z", c["as_of"],
                    "simulation", f"sim-{scenario}", status, sc,
                    "review_pending", "published", seq, payload,
                ),
            )
    con.commit()
    con.close()
    return triggered_by_entity


def simulate_cohort(
    *,
    cohort_path: Path | str = DEFAULT_COHORT_PATH,
    iqs_root: Path | str = REPO_ROOT,
    package_id: str | None = None,
    scenarios: Sequence[str] = ("normal", "llm_5_7_compressed", "optical_trap_illusion"),
    markets: Sequence[str] | None = None,
    sample_per_group: int | None = None,
    output_dir: Path | str | None = None,
) -> dict[str, Any]:
    """Run offline structural & stress-test simulation across all 60 companies on real v3.6.0 code."""
    root = Path(iqs_root)
    doc = load_cohort(cohort_path)
    companies = _filter_companies(doc["companies"], markets=markets, sample_per_group=sample_per_group)
    resolved_pkg = _resolve_benchmark_package_id(root, package_id)
    catalog = wc.load_active_question_bank_catalog(root, module_package_id=resolved_pkg)
    if catalog is None:
        raise ValueError(f"Failed to load catalog for package {resolved_pkg}")

    results_by_scenario: dict[str, dict[str, Any]] = {}
    out_root = Path(output_dir) if output_dir else None
    if out_root:
        out_root.mkdir(parents=True, exist_ok=True)

    with tempfile.TemporaryDirectory() as tmp:
        tmp_path = Path(tmp)
        scan_db = tmp_path / "scan.sqlite"
        _seed_scan_db(scan_db, companies)

        for scen in scenarios:
            obs_db = tmp_path / f"obs_{scen}.sqlite"
            triggered = _write_simulated_obs_db(obs_db, companies, catalog, scenario=scen)
            out_j = (out_root / f"scorecard_{scen}.json") if out_root else None
            out_m = (out_root / f"scorecard_{scen}.md") if out_root else None
            card = evaluate_live_run(
                obs_db,
                cohort_path=cohort_path,
                scan_db=scan_db,
                iqs_root=root,
                package_id=resolved_pkg,
                model_label=f"sim:{scen}",
                markets=markets,
                entity_ids=[c["entity_id"] for c in companies],
                output_json=out_j,
                output_md=out_m,
            )
            card["triggered_lenses_by_entity"] = triggered
            results_by_scenario[scen] = card

    summary = {
        "schema_version": "iqs-red-green-simulation/1",
        "generated_at": _utc_now_iso(),
        "package_id": resolved_pkg,
        "cohort_size": len(companies),
        "scenarios": results_by_scenario,
    }
    if out_root:
        (out_root / "comparison.md").write_text(
            render_comparison_markdown(list(results_by_scenario.values())),
            encoding="utf-8",
        )
    return summary


def prepare_live_run(
    output_dir: Path | str,
    *,
    cohort_path: Path | str = DEFAULT_COHORT_PATH,
    iqs_root: Path | str = REPO_ROOT,
    package_id: str | None = None,
    stage: str = "pass1",
    observations_db: Path | str | None = None,
    requested_mode: str = "full",
    markets: Sequence[str] | None = None,
    sample_per_group: int | None = None,
    entity_ids: Sequence[str] | None = None,
    strict_cutoff_reminder: bool = True,
) -> dict[str, Any]:
    """Prepare a zero-leakage point-in-time live LLM evaluation workspace (Pass 1 or Pass 2).

    NEVER leaks ground-truth ``group``, ``category``, ``mirror_pair``,
    ``subsequent_outcome``, or ``reference_scores`` into any exported prompt or route.
    """
    if stage not in {"pass1", "pass2"}:
        raise ValueError("stage must be 'pass1' or 'pass2'")
    root = Path(iqs_root)
    out = Path(output_dir)
    out.mkdir(parents=True, exist_ok=True)

    cpath = Path(cohort_path)
    doc = load_cohort(cpath)
    companies = _filter_companies(
        doc["companies"],
        markets=markets,
        entity_ids=entity_ids,
        sample_per_group=sample_per_group,
    )
    resolved_pkg = _resolve_benchmark_package_id(root, package_id)
    catalog = wc.load_active_question_bank_catalog(root, module_package_id=resolved_pkg)
    if catalog is None:
        raise ValueError(f"Failed to load catalog for package {resolved_pkg}")

    scan_db = out / "data" / "quick_scan" / "scan.sqlite"
    if stage == "pass1" or not scan_db.is_file():
        _seed_scan_db(scan_db, companies)

    routing_profiles = {f"prof_{c['entity_id']}": _profile_entry_from_company(c) for c in companies}
    (out / "routing_profiles.json").write_text(
        json.dumps(routing_profiles, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )

    raw_obs = _read_observations_raw(Path(observations_db)) if (stage == "pass2" and observations_db) else {}
    if stage == "pass2" and not observations_db:
        raise ValueError("stage='pass2' requires observations_db from Pass 1")

    tasks_root = out / ("tasks_pass1" if stage == "pass1" else "tasks_pass2")
    tasks_root.mkdir(parents=True, exist_ok=True)
    exported_tasks: list[dict[str, Any]] = []
    cutoff_note = (
        "\n【严格历史截止日回测约束】本题属于历史时点评测：严禁引用或参考截止日（as_of）之后发布的任何财报、新闻、监管公告、股价表现或事后结果。"
    )

    for c in companies:
        eid = str(c["entity_id"])
        prof_entry = routing_profiles[f"prof_{eid}"]
        spec = wc._resolve_entity_profile_spec(eid, f"prof_{eid}", prof_entry, catalog)
        assert spec is not None

        enabled_lenses: list[str] | None = None
        if stage == "pass2":
            ent_obs = raw_obs.get(eid) or {}
            enabled_lenses = wc.resolve_triggered_lenses(spec, ent_obs, catalog)
            if not enabled_lenses:
                exported_tasks.append({
                    "entity_id": eid,
                    "as_of": c["as_of"],
                    "triggered_lenses": [],
                    "question_count": 0,
                    "skipped_no_triggers": True,
                })
                continue

        decision = _route_company(
            c,
            package_id=resolved_pkg,
            iqs_root=root,
            enabled_lenses=enabled_lenses,
            requested_mode=requested_mode,
        )
        tdir = tasks_root / eid
        tdir.mkdir(parents=True, exist_ok=True)
        qs.compose_from_route(
            decision,
            tdir,
            now_utc=f"{c['as_of']}T12:00:00Z",
            expected_route_decision_id=decision["decision_id"],
            answer_format="standard-1",
            root=root,
        )
        (tdir / "route.json").write_text(
            json.dumps(decision, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
        manifest = json.loads((tdir / "manifest.json").read_text(encoding="utf-8-sig"))
        q_list = list(manifest["questions"])

        if stage == "pass2" and enabled_lenses:
            lens_set = set(enabled_lenses)
            lens_only = [q for q in q_list if q.get("module_id") in lens_set]
            # Write clean lens-only execution queue so Pass 2 incurs ZERO repeat cost on Pass 1 questions.
            pass2_prompts = [
                {
                    "question_id": q["id"],
                    "module_id": q["module_id"],
                    "dimension": q.get("dimension"),
                    "prompt": q["prompt"] + (cutoff_note if strict_cutoff_reminder else ""),
                }
                for q in lens_only
            ]
            (tdir / "pass2_lens_questions.json").write_text(
                json.dumps(pass2_prompts, ensure_ascii=False, indent=2) + "\n",
                encoding="utf-8",
            )
            exported_tasks.append({
                "entity_id": eid,
                "as_of": c["as_of"],
                "triggered_lenses": enabled_lenses,
                "question_count": len(pass2_prompts),
                "task_dir": str(tdir),
            })
        else:
            if strict_cutoff_reminder:
                qjson_path = tdir / "questions.json"
                qgroups = json.loads(qjson_path.read_text(encoding="utf-8-sig"))
                for grp in qgroups:
                    if isinstance(grp, dict) and isinstance(grp.get("questions"), list):
                        grp["questions"] = [str(p) + cutoff_note for p in grp["questions"]]
                qjson_path.write_text(
                    json.dumps(qgroups, ensure_ascii=False, indent=2) + "\n",
                    encoding="utf-8",
                )
            exported_tasks.append({
                "entity_id": eid,
                "as_of": c["as_of"],
                "question_count": len(q_list),
                "task_dir": str(tdir),
            })

    bench_manifest = {
        "schema_version": "iqs-red-green-live-plan/1",
        "created_at": _utc_now_iso(),
        "stage": stage,
        "cohort_sha256": _file_sha256(cpath),
        "cohort_version": doc.get("dataset_version"),
        "package_id": resolved_pkg,
        "requested_mode": requested_mode,
        "strict_cutoff_reminder": strict_cutoff_reminder,
        "universe_id": BENCHMARK_UNIVERSE_ID,
        "scan_db": str(scan_db),
        "task_count": len(exported_tasks),
        "total_questions": sum(int(t["question_count"]) for t in exported_tasks),
        "tasks": exported_tasks,
    }
    manifest_name = "live_plan_pass1.json" if stage == "pass1" else "live_plan_pass2.json"
    (out / manifest_name).write_text(
        json.dumps(bench_manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return bench_manifest


def render_scorecard_markdown(card: Mapping[str, Any]) -> str:
    """Render one Red/Green scorecard as a clean Markdown report."""
    lines: list[str] = [
        f"# IQS 红绿对抗评测报告 — `{card['model_label']}`",
        "",
        f"- **生成时间**：`{card['generated_at']}` | **题库包**：`{card['package_id']}` | **数据集版本**：`{card['cohort_version']}`",
        f"- **覆盖度**：`{card['coverage']['evaluated']}/{card['coverage']['total_target']}` 家"
        f"（GREEN `{card['coverage']['green_evaluated']}` vs RED `{card['coverage']['red_evaluated']}`）",
        "",
        "## 1. 整体区分度指标",
        "",
        "| 指标维度 | GREEN 均分 | RED 均分 | 均差 | 隔离带 (`min绿-max红`) | ROC-AUC | Cohen's d | P@10 | P@20 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for label, key in (
        ("裸观测均分 (`avg_reported_score`)", "avg_reported_score"),
        ("核心质量分+否决 (`quality_score`)", "quality_score"),
        ("吸引力分 (`attractiveness_score`)", "attractiveness_score"),
        ("`v3.6.0` 综合信号 (`v360_composite`)", "v360_composite"),
    ):
        st = card["overall"][key]
        lines.append(
            f"| {label} | {st.get('green_mean', '—')} | {st.get('red_mean', '—')} | "
            f"{st.get('mean_gap', '—')} | {st.get('separation_margin', '—')} | "
            f"**{st.get('auc', '—')}** | {st.get('cohens_d', '—')} | "
            f"{st.get('precision_at_10', '—')} | {st.get('precision_at_20', '—')} |"
        )

    af = card["alert_filter_confusion"]
    comp = card["compression_audit"]
    leak = card["hindsight_leakage_audit"]
    lines.extend([
        "",
        "## 2. 预警拦截、分数压缩与事后泄漏审计",
        "",
        f"- **红绿拦截混淆矩阵**（`veto_flags` + `lens_alerts` + `trap` 原型）："
        f"陷阱拦截 **`{af['traps_caught']}/{af['traps_caught'] + af['traps_missed']}`**（Recall=`{af['trap_recall']}`），"
        f"牛股误报 **`{af['compounders_false_positive']}/{af['compounders_clean'] + af['compounders_false_positive']}`**（FPR=`{af['compounder_fp_rate']}`），"
        f"洁净池精确率 Precision=`{af['clean_pool_precision']}`。",
        f"- **LLM 分数压缩审计**：`1–4分`=`{comp.get('share_1_to_4', 0)*100:.1f}%`，"
        f"`5–7分`=`{comp.get('share_5_to_7', 0)*100:.1f}%`，`8–10分`=`{comp.get('share_8_to_10', 0)*100:.1f}%`，"
        f"标准差=`{comp.get('std_dev', 0)}`，压缩警报=`{comp.get('compression_warning')}`。",
        f"- **历史时点事后泄漏审计**（`evidence.published_at > as_of`）："
        f"核查引用 `{leak['total_citations_checked']}` 条，越界泄漏 **`{leak['leaked_citations']}`** 条（泄漏率=`{leak['citation_leakage_rate']*100:.2f}%`）。",
        "",
        "## 3. 分市场区分度（A股 / 港股 / 美股）",
        "",
        "| 市场 | `quality` 均差 | `quality` AUC | `v360` 均差 | `v360` AUC | 陷阱拦截率 | 牛股误报率 |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ])
    for m, mst in card["by_market"].items():
        qst, vst = mst["quality_score"], mst["v360_composite"]
        lines.append(
            f"| {m} | {qst.get('mean_gap', '—')} | {qst.get('auc', '—')} | "
            f"{vst.get('mean_gap', '—')} | {vst.get('auc', '—')} | "
            f"{mst.get('trap_catch_rate', '—')} | {mst.get('compounder_fp_rate', '—')} |"
        )

    lines.extend([
        "",
        "## 4. 八类价值陷阱分型拦截率",
        "",
        "| 陷阱类型 (`category`) | 数量 | 预警拦截 | 严重/否决 | 拦截率 | 质量均分 | `v360` 均分 |",
        "|---|---:|---:|---:|---:|---:|---:|",
    ])
    for cat, cst in card["by_trap_taxonomy"].items():
        lines.append(
            f"| `{cat}` | {cst['count']} | {cst['caught_count']} | {cst['severe_or_veto_count']} | "
            f"{cst['catch_rate']*100:.1f}% | {cst['mean_quality_score']} | {cst['mean_v360_score']} |"
        )

    top_q = (card.get("per_question_discrimination") or [])[:12]
    if top_q:
        lines.extend([
            "",
            "## 5. 单题区分力 Top 12（Wave B 实证迭代依据）",
            "",
            "| 构念 / 题目 | 模块 | GREEN 均分 | RED 均分 | 均差 | ROC-AUC |",
            "|---|---|---:|---:|---:|---:|",
        ])
        for q in top_q:
            lines.append(
                f"| `{q['question_or_construct']}` | `{q['module_id']}` | {q['green_mean']} | "
                f"{q['red_mean']} | {q['mean_gap']} | {q['auc']} |"
            )

    if card["missed_traps"]:
        lines.extend(["", "## 6. 漏网陷阱（需针对性优化提示词或透镜触发）", ""])
        for mt in card["missed_traps"]:
            lines.append(
                f"- `{mt['entity_id']}` {mt['name']} ({mt['market']} / `{mt['category']}`): "
                f"quality={mt['quality_score']}, v360={mt['v360_composite_score']}"
            )
    if card["false_positive_compounders"]:
        lines.extend(["", "## 7. 误报牛股（需检查过严阈值）", ""])
        for fp in card["false_positive_compounders"]:
            lines.append(f"- `{fp['entity_id']}` {fp['name']} ({fp['market']}): quality={fp['quality_score']}")

    return "\n".join(lines) + "\n"


def render_comparison_markdown(scorecards: Sequence[Mapping[str, Any]]) -> str:
    """Render side-by-side head-to-head comparison across multiple model runs or stress scenarios."""
    lines = [
        "# IQS 红绿对抗多模型 / 多场景横向对比",
        "",
        "| 模型 / 场景 | 样本数 | `quality` 均差 / AUC | `v360` 均差 / AUC | 陷阱拦截率 | 牛股误报率 | 5–7分占比 | 事后泄漏率 |",
        "|---|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for card in scorecards:
        q = card["overall"]["quality_score"]
        v = card["overall"]["v360_composite"]
        af = card["alert_filter_confusion"]
        comp = card["compression_audit"]
        leak = card["hindsight_leakage_audit"]
        trap_rec = f"{af['trap_recall']*100:.1f}%" if af.get("trap_recall") is not None else "—"
        fp_rate = f"{af['compounder_fp_rate']*100:.1f}%" if af.get("compounder_fp_rate") is not None else "—"
        lines.append(
            f"| `{card['model_label']}` | {card['coverage']['evaluated']} | "
            f"{q.get('mean_gap', '—')} / {q.get('auc', '—')} | "
            f"{v.get('mean_gap', '—')} / {v.get('auc', '—')} | "
            f"**{trap_rec}** | **{fp_rate}** | "
            f"{comp.get('share_5_to_7', 0)*100:.1f}% | {leak.get('citation_leakage_rate', 0)*100:.2f}% |"
        )
    return "\n".join(lines) + "\n"


def compare_scorecards(
    scorecard_paths: Sequence[Path | str],
    *,
    output_md: Path | str | None = None,
) -> dict[str, Any]:
    cards = [json.loads(Path(p).read_text(encoding="utf-8-sig")) for p in scorecard_paths]
    md = render_comparison_markdown(cards)
    if output_md:
        out_m = Path(output_md)
        out_m.parent.mkdir(parents=True, exist_ok=True)
        out_m.write_text(md, encoding="utf-8")
    return {"count": len(cards), "models": [c["model_label"] for c in cards], "markdown": md}
