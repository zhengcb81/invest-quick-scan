"""Shared read-only question catalog, DB path, freshness, and cooldown helpers.

Extracted as a leaf module so both ``background_worker`` and
``dashboard_iqs_insights`` can consume them without an import cycle.
"""
from __future__ import annotations

import json
import logging
import os
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from ..foundation import module_contract as _module_contract
from ..questions import api as _questions_api
from ..questions import module_registry as _module_registry
from ..questions import question_sets as _question_sets

_LOGGER = logging.getLogger(__name__)

DEFAULT_TTL_HOURS = 2160
DEFAULT_DIMENSION_TTL_HOURS: dict[str, int] = {
    "valuation": 336,            # 14 days (price & multiple sensitive)
    "market_expectations": 336,  # 14 days (module override for EXP_01..04)
    "growth": 2160,              # 90 days (quarterly earnings cycle)
    "business": 4320,            # 180 days (structural business model)
    "moat": 4320,                # 180 days (structural competitive advantage)
    "execution": 4320,           # 180 days
    "financial": 4320,           # 180 days
    "governance": 4320,          # 180 days
    "resilience": 4320,          # 180 days
    "facts": 4320,               # 180 days
}
_VOLATILE_MODULE_TTL_HOURS: dict[str, int] = {
    "market_expectations": 336,       # 14 days
    "cyclical": 2160,                 # 90 days
    "turnaround": 2160,               # 90 days
    "distressed": 2160,               # 90 days
    "recovery": 2160,                 # 90 days
    "accounting_redflags_deep": 2160, # 90 days (quarterly red-flag forensics)
    "governance_redflags_deep": 2160, # 90 days
    "solvency_stress_deep": 2160,     # 90 days
    "cycle_clearing_deep": 2160,      # 90 days (supply-clearing & cycle trough)
    "turnaround_viability_deep": 2160, # 90 days (turnaround inflection & survival)
    "aidd_discovery_platform_deep": 2160,    # 90 days (clinical readouts & MNC deal cash)
    "aidd_enablers_manufacturing_deep": 2160, # 90 days (orders, consumables & geopolitical cycle)
    "ai_software_moat_deep": 2160,            # 90 days (AI ARR, NDR, seat-to-usage shift)
    "ai_knowledge_intermediary_deep": 2160,   # 90 days (Agentic disintermediation & AI disruption)
    "shareholder_yield_asset_deep": 2160,     # 90 days (yield/buyback/CapEx quarterly changes)
    "premium_baijiu_luxury_deep": 2160,       # 90 days (wholesale price & channel inventory)
    "pharma_biotech_deep": 2160,              # 90 days (clinical readouts & NRDL)
    "buy_side_inversion_catalyst_deep": 720,  # 30 days (catalysts, policy/legal tails & sizing)
}
_NON_PHYSICAL_SUPPLY_CHAIN_TYPES = frozenset({
    "bank",
    "insurer",
    "capital_markets",
    "holding",
})
_PHYSICAL_SUPPLY_CHAIN_FACT_IDS = frozenset({
    "FACT_04",
    "FACT_05",
    "FACT_06",
    "FACT_07",
    "FACT_08",
    "FACT_09",
})
MAX_TRIGGERED_LENSES = 4
MOAT_ARCHETYPE_DEEP_DIVE_MIN_SCORE = 5.0
MOAT_ARCHETYPE_DEEP_DIVE_TRIGGERS: dict[str, str] = {
    "ARCH_01": "middleman_deep",
    "ARCH_02": "critical_part_deep",
    "ARCH_03": "razor_blade_deep",
    "ARCH_04": "network_deep",
    "ARCH_05": "scale_shared_deep",
    "ARCH_06": "toll_pricing_deep",
    "ARCH_07": "workflow_lockin_deep",
}
_RED_FLAG_LENS_IDS = frozenset({
    "accounting_redflags_deep",
    "governance_redflags_deep",
    "solvency_stress_deep",
})
_LENS_TRIGGERS_RELPATH = Path("questions") / "lens-triggers.json"
STAGE_ORDER = ("basic", "specialized", "facts")

_PERMANENT_BLOCK_STATUSES = frozenset({
    "prepare_blocked",
    "blocked",
})
_TRANSIENT_FAILURE_STATUSES = frozenset({
    "failed",
    "prepare_failed",
    "execution_failed",
})
_NON_COOLDOWN_STATUSES = frozenset({
    "delivery_pending",
    "timed_out",
    "daily_budget_cap_reached",
})
_HARD_FAILURE_STATUSES = _PERMANENT_BLOCK_STATUSES | _TRANSIENT_FAILURE_STATUSES
_TRANSIENT_BACKOFF_SECONDS: tuple[int, ...] = (300, 1800, 7200)
_PERMANENT_BLOCK_ERROR_CODES = frozenset({
    "entity_not_found",
    "entity_missing",
    "identity_unresolved",
    "no_active_security",
    "delisted",
    "security_selection_required",
    "subject_selection_required",
    "subject_authority_missing",
    "subject_not_found",
    "routing_profile_missing",
    "preparation_blocked",
    "no_questions_applicable",
})
_TRANSIENT_ERROR_HINTS = (
    "timeout",
    "timed_out",
    "rate_limit",
    "429",
    "500",
    "502",
    "503",
    "504",
    "connection",
    "network",
    "dns",
    "transport",
    "http_",
    "child_exit",
    "launch_failed",
    "needs_original_inspection",
    "config",
    "mismatch",
    "busy",
    "lock",
    "budget",
    "model_",
    "provider_",
    "execution_",
    "prepare_failed",
    "delivery_",
    "worker_error",
)
_SUCCESS_STATUSES = frozenset({"completed", "cached", "delivered"})


def _utc_now() -> datetime:
    return datetime.now(timezone.utc)


def _parse_utc_timestamp(value: Any) -> datetime | None:
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text:
        return None
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=timezone.utc)
    return parsed.astimezone(timezone.utc)


def _positive_int(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ValueError(f"{name} must be a positive integer")
    return value


def _nonnegative_int(value: Any, name: str) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        raise ValueError(f"{name} must be a non-negative integer")
    return value


def _read_json_if_file(path: Path | str | None) -> dict[str, Any] | None:
    if not path:
        return None
    candidate = Path(path)
    if not candidate.is_file():
        return None
    try:
        loaded = json.loads(candidate.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    return loaded if isinstance(loaded, dict) else None


def resolve_work_db_path(config: Mapping[str, Any]) -> Path | None:
    """Locate StockQA's ``work.sqlite`` from dashboard configuration without creating files."""
    prepare = config.get("prepare")
    if isinstance(prepare, Mapping):
        admission = _read_json_if_file(prepare.get("admission_config"))
        if admission and isinstance(admission.get("work_store"), str) and admission["work_store"].strip():
            return Path(admission["work_store"].strip())

    execution_bundles = config.get("execution_bundles")
    if isinstance(execution_bundles, Mapping):
        for bundle in execution_bundles.values():
            if not isinstance(bundle, Mapping):
                continue
            admission = _read_json_if_file(bundle.get("admission_config"))
            if admission and isinstance(admission.get("work_store"), str) and admission["work_store"].strip():
                return Path(admission["work_store"].strip())

    import_bundles = config.get("import_bundles")
    if isinstance(import_bundles, Mapping):
        for bundle in import_bundles.values():
            if isinstance(bundle, Mapping) and isinstance(bundle.get("work_store"), str) and bundle["work_store"].strip():
                return Path(bundle["work_store"].strip())

    runtime_candidates: list[Path] = []
    for raw_runtime in (
        prepare.get("runtime_dir") if isinstance(prepare, Mapping) else None,
        config.get("runtime_dir"),
    ):
        if isinstance(raw_runtime, str) and raw_runtime.strip():
            runtime_path = Path(raw_runtime.strip())
            runtime_candidates.append(runtime_path / "work.sqlite")
            runtime_candidates.append(runtime_path.parent / "work.sqlite")
    state_root = config.get("state_root")
    if isinstance(state_root, str) and state_root.strip():
        runtime_candidates.append(Path(state_root.strip()) / "work.sqlite")

    for candidate in runtime_candidates:
        if candidate.is_file():
            return candidate
    return runtime_candidates[0] if runtime_candidates else None


def resolve_observations_db_path(config: Mapping[str, Any]) -> Path | None:
    """Locate StockWiki's ``scan_observations.sqlite`` without creating files."""
    raw_ws = config.get("workspace_root")
    if isinstance(raw_ws, str) and raw_ws.strip():
        return Path(raw_ws.strip()) / "data" / "quick_scan" / "scan_observations.sqlite"
    return None


def read_owner_refresh_ttl_hours(
    config: Mapping[str, Any],
    *,
    default_ttl_hours: int = DEFAULT_TTL_HOURS,
) -> int:
    """Read ``ttl_hours`` from ``owner-workspace/config/quick_scan_refresh.json``."""
    return read_owner_refresh_policy(config, default_ttl_hours=default_ttl_hours)["ttl_hours"]


def read_owner_refresh_policy(
    config: Mapping[str, Any],
    *,
    default_ttl_hours: int = DEFAULT_TTL_HOURS,
) -> dict[str, Any]:
    """Read refresh TTL policy (uniform fallback + per-dimension TTL map) from owner workspace."""
    _positive_int(default_ttl_hours, "default_ttl_hours")
    ttl_hours = default_ttl_hours
    dim_ttls: dict[str, int] | None = dict(DEFAULT_DIMENSION_TTL_HOURS)
    raw_ws = config.get("workspace_root")
    if isinstance(raw_ws, str) and raw_ws.strip():
        policy = _read_json_if_file(Path(raw_ws.strip()) / "config" / "quick_scan_refresh.json")
        if policy is not None:
            raw_ttl = policy.get("ttl_hours")
            if isinstance(raw_ttl, int) and not isinstance(raw_ttl, bool) and raw_ttl > 0:
                ttl_hours = raw_ttl
            if policy.get("use_dimension_ttl") is False:
                dim_ttls = None
            else:
                raw_dim_map = policy.get("dimension_ttl_hours")
                if isinstance(raw_dim_map, Mapping):
                    merged = dict(DEFAULT_DIMENSION_TTL_HOURS)
                    for key, val in raw_dim_map.items():
                        if (
                            isinstance(key, str)
                            and key.strip()
                            and isinstance(val, int)
                            and not isinstance(val, bool)
                            and val > 0
                        ):
                            merged[key.strip()] = val
                    dim_ttls = merged
    return {"ttl_hours": ttl_hours, "dimension_ttl_hours": dim_ttls}


def resolve_question_ttl_hours(
    qid: str,
    *,
    default_ttl_hours: int,
    dimension_ttl_hours: Mapping[str, int] | None = None,
    question_ttl_keys: Mapping[str, tuple[str, str]] | None = None,
    module_ttl_hours: Mapping[str, int] | None = None,
) -> int:
    """Resolve effective TTL hours for one question ID using dimension/module SSOT tiers."""
    if dimension_ttl_hours is None:
        return default_ttl_hours
    override_q = dimension_ttl_hours.get(qid)
    if isinstance(override_q, int) and not isinstance(override_q, bool) and override_q > 0:
        return override_q
    meta = question_ttl_keys.get(qid) if question_ttl_keys is not None else None
    if meta is None:
        if qid.startswith("FACT_"):
            val = dimension_ttl_hours.get("facts")
            if isinstance(val, int) and not isinstance(val, bool) and val > 0:
                return val
        return default_ttl_hours
    dim, mod_id = meta
    override_mod = dimension_ttl_hours.get(mod_id)
    if isinstance(override_mod, int) and not isinstance(override_mod, bool) and override_mod > 0:
        return override_mod
    dim_val = dimension_ttl_hours.get(dim)
    resolved = (
        dim_val
        if isinstance(dim_val, int) and not isinstance(dim_val, bool) and dim_val > 0
        else default_ttl_hours
    )
    volatile_map = module_ttl_hours if module_ttl_hours is not None else _VOLATILE_MODULE_TTL_HOURS
    volatile_cap = volatile_map.get(mod_id)
    if volatile_cap is not None and volatile_cap < resolved:
        return volatile_cap
    return resolved


def _default_basic_profile() -> dict[str, Any]:
    return {
        "company_type": None,
        "industry_modules": [],
        "stage": None,
        "business_subtype": None,
        "cycle_sensitive": None,
        "overlays": [],
        "diagnostic_modules": ["dupont", "porter"],
        "investment_lenses": [],
    }


def load_active_question_bank_catalog(
    iqs_root: Path | str,
    *,
    module_package_id: str | None = None,
) -> dict[str, Any] | None:
    """Load the active immutable question bank package and precompute canonical hashes."""
    root = Path(iqs_root)
    resolved_pkg = (
        module_package_id.strip()
        if isinstance(module_package_id, str) and module_package_id.strip()
        else None
    )
    if resolved_pkg is None:
        env_pkg = os.environ.get("IQS_MODULE_PACKAGE_ID", "").strip()
        resolved_pkg = env_pkg or None
    if resolved_pkg is None:
        try:
            resolved_pkg = _questions_api.resolve_default_routing_package_id(root=root)
        except Exception:
            _LOGGER.debug("Active routing package resolution unavailable under %s", root, exc_info=True)
            return None
    if not resolved_pkg:
        return None
    try:
        package, modules, release, contexts = _module_registry.load_package(resolved_pkg, root=root)
    except Exception:
        _LOGGER.debug("Failed to load active question package %s", resolved_pkg, exc_info=True)
        return None

    basic_profile = _default_basic_profile()
    basic_question_ids: list[str] = []
    basic_hashes: dict[str, tuple[str, str]] = {}
    for mod_id in ("common", "dupont", "porter"):
        mod = modules.get(mod_id)
        if not isinstance(mod, Mapping):
            continue
        for raw_q in sorted(mod.get("questions") or (), key=lambda item: str(item.get("id") or "")):
            qid = raw_q.get("id")
            if not isinstance(qid, str) or not qid:
                continue
            basic_question_ids.append(qid)
            def_sha = _module_contract.question_definition_sha256(raw_q)
            sem_sha = _question_sets.question_fingerprint(
                {**raw_q, "module_id": mod_id},
                basic_profile,
                contexts,
                package,
                release,
                "standard-1",
            )
            basic_hashes[qid] = (def_sha, sem_sha)

    question_ttl_keys: dict[str, tuple[str, str]] = {}
    module_ttl_hours: dict[str, int] = dict(_VOLATILE_MODULE_TTL_HOURS)
    construct_to_qids_sets: dict[str, set[str]] = {}
    for mod_id, mod in modules.items():
        if not isinstance(mod, Mapping):
            continue
        mod_meta = mod.get("metadata")
        if isinstance(mod_meta, Mapping):
            raw_mttl = mod_meta.get("ttl_hours")
            if isinstance(raw_mttl, int) and not isinstance(raw_mttl, bool) and raw_mttl > 0:
                module_ttl_hours[str(mod_id)] = raw_mttl
        for raw_q in mod.get("questions") or ():
            qid = raw_q.get("id") if isinstance(raw_q, Mapping) else None
            if not isinstance(qid, str) or not qid:
                continue
            dim = str(raw_q.get("dimension") or "").strip() or "other"
            question_ttl_keys[qid] = (dim, str(mod_id))
            cid = raw_q.get("construct_id")
            if isinstance(cid, str) and cid.strip():
                construct_to_qids_sets.setdefault(cid.strip(), set()).add(qid)
            for rep in raw_q.get("replaces") or ():
                if isinstance(rep, str) and rep.strip():
                    construct_to_qids_sets.setdefault(rep.strip(), set()).add(qid)
    construct_to_qids: dict[str, list[str]] = {
        cid: sorted(qids) for cid, qids in construct_to_qids_sets.items()
    }
    lens_triggers = load_lens_triggers(root)

    fact_bank = package.get("format_resources", {}).get(_module_registry.FACT_BANK_RESOURCE)
    has_fact_bank = isinstance(fact_bank, Mapping) and bool(fact_bank.get("questions"))
    general_fact_ids: list[str] = []
    general_fact_hashes: dict[str, tuple[str, str]] = {}
    if has_fact_bank:
        for fq_raw in fact_bank.get("questions") or ():
            fid_raw = fq_raw.get("id") if isinstance(fq_raw, Mapping) else None
            if isinstance(fid_raw, str) and fid_raw:
                question_ttl_keys[fid_raw] = ("facts", "facts")
        general_selected = _question_sets.manifest_contract.select_fact_questions(
            fact_bank, basic_profile, "full"
        )
        for fq in general_selected:
            fid = fq.get("id")
            if not isinstance(fid, str) or not fid:
                continue
            general_fact_ids.append(fid)
            def_sha = _module_contract.question_definition_sha256(fq)
            sem_sha = _question_sets.question_fingerprint(
                fq, basic_profile, contexts, package, release, "standard-1"
            )
            general_fact_hashes[fid] = (def_sha, sem_sha)

    return {
        "module_package_id": str(package.get("package_id") or resolved_pkg),
        "module_release_id": str(release.get("release_id") or package.get("release_id") or ""),
        "package": package,
        "modules": modules,
        "release": release,
        "contexts": contexts,
        "basic_question_ids": basic_question_ids,
        "basic_hashes": basic_hashes,
        "question_ttl_keys": question_ttl_keys,
        "module_ttl_hours": module_ttl_hours,
        "construct_to_qids": construct_to_qids,
        "lens_triggers": lens_triggers,
        "fact_bank": fact_bank if has_fact_bank else None,
        "has_fact_bank": has_fact_bank,
        "general_fact_ids": general_fact_ids,
        "general_fact_hashes": general_fact_hashes,
    }


def _resolve_entity_profile_spec(
    entity_id: str,
    profile_id: str,
    profile_entry: Mapping[str, Any],
    catalog: Mapping[str, Any],
) -> dict[str, Any] | None:
    """Derive specialized modules, profile context, and canonical question hashes in-memory."""
    verified_facts = profile_entry.get("verified_facts")
    if not isinstance(verified_facts, list) or not verified_facts:
        return None
    modules = catalog.get("modules")
    if not isinstance(modules, Mapping):
        return None
    package = catalog["package"]
    release = catalog["release"]
    contexts = catalog["contexts"]

    company_type: str | None = None
    industry_modules: list[str] = []
    stage: str | None = None
    overlays: list[str] = []
    diagnostics: set[str] = {"dupont", "porter"}
    cycle_sensitive: bool | None = None
    cycle_position = "unknown"
    recovery_review = False
    raw_profile_sub = profile_entry.get("business_subtype")
    business_subtype: str | None = (
        raw_profile_sub.strip()
        if isinstance(raw_profile_sub, str) and raw_profile_sub.strip()
        else None
    )
    business_subtypes: list[str] = []
    raw_profile_subs = profile_entry.get("business_subtypes")
    if isinstance(raw_profile_subs, list):
        for s in raw_profile_subs:
            if isinstance(s, str) and s.strip() and s.strip() not in business_subtypes:
                business_subtypes.append(s.strip())
    if business_subtype and business_subtype not in business_subtypes:
        business_subtypes.insert(0, business_subtype)

    for fact in verified_facts:
        if not isinstance(fact, Mapping):
            continue
        mid = fact.get("module_id")
        if not isinstance(mid, str) or mid not in modules:
            continue
        conf = fact.get("confidence")
        if conf not in {"high", "medium"}:
            continue
        kind = modules[mid].get("kind")
        if kind == "types" and company_type is None:
            company_type = mid
        elif kind == "industries" and mid not in industry_modules:
            industry_modules.append(mid)
        elif kind == "stages":
            if mid == "cyclical":
                cycle_sensitive = True
                raw_pos = fact.get("cycle_position")
                if isinstance(raw_pos, str) and raw_pos:
                    cycle_position = raw_pos
            elif stage is None:
                stage = mid
        elif kind == "overlays" and mid not in overlays:
            overlays.append(mid)
        elif kind == "diagnostics":
            diagnostics.add(mid)
            if mid == "recovery":
                recovery_review = True
        if fact.get("evidence_type") == "business_cycle":
            cycle_sensitive = True
            raw_pos = fact.get("cycle_position")
            if isinstance(raw_pos, str) and raw_pos:
                cycle_position = raw_pos
        raw_sub = fact.get("business_subtype")
        if isinstance(raw_sub, str) and raw_sub.strip():
            if business_subtype is None:
                business_subtype = raw_sub.strip()
            if raw_sub.strip() not in business_subtypes:
                business_subtypes.append(raw_sub.strip())
        raw_subs = fact.get("business_subtypes")
        if isinstance(raw_subs, list):
            for s in raw_subs:
                if isinstance(s, str) and s.strip() and s.strip() not in business_subtypes:
                    business_subtypes.append(s.strip())

    industry_modules.sort()
    overlays.sort()
    if company_type is None or stage is None:
        return None
    if company_type in {"operating", "pre_revenue"} and not industry_modules:
        return None

    if (
        stage in {"turnaround", "declining"}
        or "distressed" in overlays
        or (cycle_sensitive and cycle_position in {"downturn", "trough", "recovery"})
    ):
        if "recovery" in modules and not modules["recovery"].get("deprecated_in"):
            diagnostics.add("recovery")
            recovery_review = True

    profile_context = {
        "company_type": company_type,
        "industry_modules": industry_modules,
        "stage": stage,
        "business_subtype": None,
        "cycle_sensitive": cycle_sensitive,
        "recovery_review": recovery_review,
        "overlays": overlays,
        "diagnostic_modules": sorted(diagnostics),
        "investment_lenses": [],
    }
    auto_extensions = sorted(
        mid
        for mid, mod in modules.items()
        if isinstance(mod, Mapping)
        and mod.get("kind") == "common_extensions"
        and isinstance(mod.get("activation"), Mapping)
        and mod["activation"].get("mode") == "automatic"
        and not mod.get("deprecated_in")
    )
    specialized_module_ids: list[str] = [*auto_extensions, company_type, *industry_modules, stage]
    if cycle_sensitive and "cyclical" in modules and "cyclical" not in specialized_module_ids:
        specialized_module_ids.append("cyclical")
    specialized_module_ids.extend(overlays)
    for diag_id in sorted(diagnostics - {"dupont", "porter"}):
        if diag_id in modules:
            specialized_module_ids.append(diag_id)

    specialized_qids: list[str] = []
    specialized_hashes: dict[str, tuple[str, str]] = {}
    for mod_id in specialized_module_ids:
        mod = modules.get(mod_id)
        if not isinstance(mod, Mapping):
            continue
        for raw_q in sorted(mod.get("questions") or (), key=lambda item: str(item.get("id") or "")):
            qid = raw_q.get("id")
            if not isinstance(qid, str) or not qid or qid in specialized_hashes:
                continue
            specialized_qids.append(qid)
            def_sha = _module_contract.question_definition_sha256(raw_q)
            sem_sha = _question_sets.question_fingerprint(
                {**raw_q, "module_id": mod_id},
                profile_context,
                contexts,
                package,
                release,
                "standard-1",
            )
            specialized_hashes[qid] = (def_sha, sem_sha)

    fact_ids: list[str] = []
    fact_hashes: dict[str, tuple[str, str]] = {}
    fact_bank = catalog.get("fact_bank")
    if isinstance(fact_bank, Mapping) and fact_bank.get("questions"):
        selected_facts = _question_sets.manifest_contract.select_fact_questions(
            fact_bank, profile_context, "full"
        )
        skip_physical_chain = company_type in _NON_PHYSICAL_SUPPLY_CHAIN_TYPES
        for fq in selected_facts:
            fid = fq.get("id")
            if not isinstance(fid, str) or not fid:
                continue
            if skip_physical_chain and fid in _PHYSICAL_SUPPLY_CHAIN_FACT_IDS:
                continue
            fact_ids.append(fid)
            def_sha = _module_contract.question_definition_sha256(fq)
            sem_sha = _question_sets.question_fingerprint(
                fq, profile_context, contexts, package, release, "standard-1"
            )
            fact_hashes[fid] = (def_sha, sem_sha)

    return {
        "entity_id": entity_id,
        "profile_id": profile_id,
        "business_subtype": business_subtype,
        "business_subtypes": business_subtypes,
        "profile_context": profile_context,
        "specialized_module_ids": specialized_module_ids,
        "specialized_question_ids": specialized_qids,
        "specialized_hashes": specialized_hashes,
        "fact_ids": fact_ids,
        "fact_hashes": fact_hashes,
    }


def _default_lens_triggers() -> dict[str, Any]:
    return {
        "version": "1.1.0",
        "observation_triggers": [
            {
                "id": f"default_{qid.lower()}",
                "question_id": qid,
                "op": ">=",
                "threshold": MOAT_ARCHETYPE_DEEP_DIVE_MIN_SCORE,
                "lens_id": lens_id,
            }
            for qid, lens_id in MOAT_ARCHETYPE_DEEP_DIVE_TRIGGERS.items()
        ],
        "subtype_lenses": {},
        "module_lenses": {},
        "overlay_lenses": {},
    }


def load_lens_triggers(iqs_root: Path | str) -> dict[str, Any]:
    """Load declarative conditional lens trigger rules from ``questions/lens-triggers.json``."""
    raw = _read_json_if_file(Path(iqs_root) / _LENS_TRIGGERS_RELPATH)
    if not isinstance(raw, Mapping):
        return _default_lens_triggers()
    obs_rules = raw.get("observation_triggers")
    subtype_map = raw.get("subtype_lenses")
    module_map = raw.get("module_lenses")
    overlay_map = raw.get("overlay_lenses")
    return {
        "version": str(raw.get("version") or "1.0.0"),
        "observation_triggers": [
            dict(item) for item in obs_rules if isinstance(item, Mapping)
        ] if isinstance(obs_rules, list) else [],
        "subtype_lenses": {
            str(k): [str(v) for v in vals if isinstance(v, str) and v.strip()]
            for k, vals in subtype_map.items()
            if isinstance(k, str) and k.strip() and isinstance(vals, list)
        } if isinstance(subtype_map, Mapping) else {},
        "module_lenses": {
            str(k): [str(v) for v in vals if isinstance(v, str) and v.strip()]
            for k, vals in module_map.items()
            if isinstance(k, str) and k.strip() and isinstance(vals, list)
        } if isinstance(module_map, Mapping) else {},
        "overlay_lenses": {
            str(k): [str(v) for v in vals if isinstance(v, str) and v.strip()]
            for k, vals in overlay_map.items()
            if isinstance(k, str) and k.strip() and isinstance(vals, list)
        } if isinstance(overlay_map, Mapping) else {},
    }


def _compare_threshold(score: float, op: str, threshold: float) -> bool:
    if op == ">=":
        return score >= threshold
    if op == "<=":
        return score <= threshold
    if op == ">":
        return score > threshold
    if op == "<":
        return score < threshold
    if op == "==":
        return score == threshold
    return False


def _construct_to_qids_from_catalog(catalog: Mapping[str, Any]) -> Mapping[str, Sequence[str]]:
    cached = catalog.get("construct_to_qids")
    if isinstance(cached, Mapping):
        return cached
    modules = catalog.get("modules")
    if not isinstance(modules, Mapping):
        return {}
    mapping: dict[str, set[str]] = {}
    for mod in modules.values():
        if not isinstance(mod, Mapping):
            continue
        for raw_q in mod.get("questions") or ():
            if not isinstance(raw_q, Mapping):
                continue
            qid = raw_q.get("id")
            if not isinstance(qid, str) or not qid:
                continue
            cid = raw_q.get("construct_id")
            if isinstance(cid, str) and cid.strip():
                mapping.setdefault(cid.strip(), set()).add(qid)
            for rep in raw_q.get("replaces") or ():
                if isinstance(rep, str) and rep.strip():
                    mapping.setdefault(rep.strip(), set()).add(qid)
    return {cid: sorted(qids) for cid, qids in mapping.items()}


def resolve_triggered_archetype_lenses(
    entity_obs: Mapping[str, Mapping[str, Any]] | None,
    catalog: Mapping[str, Any] | None,
    *,
    min_score: float = MOAT_ARCHETYPE_DEEP_DIVE_MIN_SCORE,
) -> list[str]:
    """Return sorted deep-dive lens IDs unlocked by scored ARCH_01..07 radar hits."""
    if not entity_obs or not isinstance(catalog, Mapping):
        return []
    modules = catalog.get("modules")
    if not isinstance(modules, Mapping):
        return []
    triggered: list[str] = []
    for radar_qid, lens_id in MOAT_ARCHETYPE_DEEP_DIVE_TRIGGERS.items():
        if lens_id not in modules:
            continue
        obs = entity_obs.get(radar_qid)
        if not isinstance(obs, Mapping) or obs.get("answer_status") != "scored":
            continue
        raw_score = obs.get("reported_score")
        if raw_score is None or isinstance(raw_score, bool):
            continue
        try:
            score_val = float(raw_score)
        except (TypeError, ValueError):
            continue
        if score_val >= min_score:
            triggered.append(lens_id)
    return sorted(set(triggered))


def resolve_triggered_lenses(
    spec: Mapping[str, Any] | None,
    entity_obs: Mapping[str, Mapping[str, Any]] | None,
    catalog: Mapping[str, Any] | None,
    *,
    min_archetype_score: float | None = None,
) -> list[str]:
    """Evaluate declarative ``lens-triggers.json`` rules (subtypes + overlays + observations)."""
    if not isinstance(catalog, Mapping):
        return []
    modules = catalog.get("modules")
    if not isinstance(modules, Mapping):
        return []
    triggers = catalog.get("lens_triggers")
    if not isinstance(triggers, Mapping):
        triggers = _default_lens_triggers()

    priorities: dict[str, tuple[int, float, str]] = {}

    def _record(lens_id: str, tier: int, score_sort: float = 0.0) -> None:
        if lens_id not in modules:
            return
        mod = modules.get(lens_id)
        if not isinstance(mod, Mapping) or mod.get("kind") != "lenses" or mod.get("deprecated_in"):
            return
        rank = (tier, score_sort, lens_id)
        prev = priorities.get(lens_id)
        if prev is None or rank < prev:
            priorities[lens_id] = rank

    # Merge declarative triggers from lens-triggers.json AND module-level SSOT metadata.triggers
    subtype_map: dict[str, list[str]] = {
        str(k): list(v) for k, v in (triggers.get("subtype_lenses") or {}).items()
    }
    module_map: dict[str, list[str]] = {
        str(k): list(v) for k, v in (triggers.get("module_lenses") or {}).items()
    }
    overlay_map: dict[str, list[str]] = {
        str(k): list(v) for k, v in (triggers.get("overlay_lenses") or {}).items()
    }
    obs_rules: list[dict[str, Any]] = [
        dict(r) for r in (triggers.get("observation_triggers") or ()) if isinstance(r, Mapping)
    ]
    seen_obs_ids = {str(r.get("id")) for r in obs_rules if r.get("id")}
    for mod_id, mod in modules.items():
        if not isinstance(mod, Mapping) or mod.get("kind") != "lenses" or mod.get("deprecated_in"):
            continue
        mod_meta = mod.get("metadata")
        if not isinstance(mod_meta, Mapping):
            continue
        mtrig = mod_meta.get("triggers")
        if not isinstance(mtrig, Mapping):
            continue
        for st in mtrig.get("subtypes") or ():
            lst = subtype_map.setdefault(str(st), [])
            if mod_id not in lst:
                lst.append(str(mod_id))
        for dm in mtrig.get("modules") or ():
            lst = module_map.setdefault(str(dm), [])
            if mod_id not in lst:
                lst.append(str(mod_id))
        for ov in mtrig.get("overlays") or ():
            lst = overlay_map.setdefault(str(ov), [])
            if mod_id not in lst:
                lst.append(str(mod_id))
        for orule in mtrig.get("observations") or ():
            if isinstance(orule, Mapping) and orule.get("id") and str(orule["id"]) not in seen_obs_ids:
                obs_rules.append({**dict(orule), "lens_id": str(mod_id)})
                seen_obs_ids.add(str(orule["id"]))

    # 1. Industry / company-type business_subtype(s) triggers (supports multi-tag list + legacy single string)
    ctx = spec.get("profile_context") if isinstance(spec, Mapping) else None
    if isinstance(ctx, Mapping):
        sub_list: list[str] = []
        if isinstance(spec, Mapping):
            for s in spec.get("business_subtypes") or ():
                if isinstance(s, str) and s.strip() and s.strip() not in sub_list:
                    sub_list.append(s.strip())
            raw_sub = spec.get("business_subtype")
            if isinstance(raw_sub, str) and raw_sub.strip() and raw_sub.strip() not in sub_list:
                sub_list.append(raw_sub.strip())
        for s in ctx.get("business_subtypes") or ():
            if isinstance(s, str) and s.strip() and s.strip() not in sub_list:
                sub_list.append(s.strip())
        ctx_sub = ctx.get("business_subtype")
        if isinstance(ctx_sub, str) and ctx_sub.strip() and ctx_sub.strip() not in sub_list:
            sub_list.append(ctx_sub.strip())

        if subtype_map and sub_list:
            parents: list[str] = []
            ctype = ctx.get("company_type")
            if isinstance(ctype, str) and ctype.strip():
                parents.append(ctype.strip())
            for ind in ctx.get("industry_modules") or ():
                if isinstance(ind, str) and ind.strip():
                    parents.append(ind.strip())
            for sub_clean in sub_list:
                for parent in parents:
                    for lens_id in subtype_map.get(f"{parent}.{sub_clean}") or ():
                        _record(lens_id, tier=1)
                # Also allow fully-qualified "parent.sub" entries directly in business_subtypes
                if "." in sub_clean:
                    for lens_id in subtype_map.get(sub_clean) or ():
                        _record(lens_id, tier=1)

        # 2. Routed stage / cycle module triggers (e.g., cyclical -> cycle_clearing_deep,
        #    turnaround / declining -> turnaround_viability_deep)
        if module_map:
            active_mods: set[str] = set()
            if isinstance(spec, Mapping):
                for m in spec.get("specialized_module_ids") or ():
                    if isinstance(m, str) and m.strip():
                        active_mods.add(m.strip())
            raw_stage = ctx.get("stage")
            if isinstance(raw_stage, str) and raw_stage.strip():
                active_mods.add(raw_stage.strip())
            if ctx.get("cycle_sensitive") is True:
                active_mods.add("cyclical")
            for mod_id in sorted(active_mods):
                for lens_id in module_map.get(mod_id) or ():
                    _record(lens_id, tier=1)

        # 3. Overlay triggers (e.g., distressed -> turnaround_viability_deep)
        if overlay_map:
            for ov in ctx.get("overlays") or ():
                if not isinstance(ov, str) or not ov.strip():
                    continue
                for lens_id in overlay_map.get(ov.strip()) or ():
                    _record(lens_id, tier=2)

    # 4. Observation triggers (ARCH_01..07 radars, critical red-flag constructs, deep value)
    if entity_obs and obs_rules:
        construct_to_qids = _construct_to_qids_from_catalog(catalog)
        for rule in obs_rules:
            obs_lens_id = rule.get("lens_id")
            if not isinstance(obs_lens_id, str) or obs_lens_id not in modules:
                continue
            op = str(rule.get("op") or ">=").strip()
            raw_thr = rule.get("threshold")
            if raw_thr is None or isinstance(raw_thr, bool):
                continue
            try:
                threshold = float(raw_thr)
            except (TypeError, ValueError):
                continue

            qid_rule = rule.get("question_id")
            cid_rule = rule.get("construct_id")
            if (
                min_archetype_score is not None
                and isinstance(qid_rule, str)
                and qid_rule in MOAT_ARCHETYPE_DEEP_DIVE_TRIGGERS
                and op == ">="
            ):
                threshold = float(min_archetype_score)

            candidate_qids: list[str] = []
            if isinstance(qid_rule, str) and qid_rule.strip():
                candidate_qids = [qid_rule.strip()]
            elif isinstance(cid_rule, str) and cid_rule.strip():
                cid_clean = cid_rule.strip()
                mapped = list(construct_to_qids.get(cid_clean) or ())
                candidate_qids = mapped if mapped else [cid_clean]
            if not candidate_qids:
                continue

            for qid in candidate_qids:
                obs = entity_obs.get(qid)
                if not isinstance(obs, Mapping) or obs.get("answer_status") != "scored":
                    continue
                raw_score = obs.get("reported_score")
                if raw_score is None or isinstance(raw_score, bool):
                    continue
                try:
                    score_val = float(raw_score)
                except (TypeError, ValueError):
                    continue
                if _compare_threshold(score_val, op, threshold):
                    mod_meta = modules[obs_lens_id].get("metadata") if isinstance(modules[obs_lens_id], Mapping) else None
                    is_rf = obs_lens_id in _RED_FLAG_LENS_IDS or (
                        isinstance(mod_meta, Mapping) and mod_meta.get("alert_category") == "red_flag"
                    )
                    if is_rf:
                        _record(obs_lens_id, tier=0, score_sort=score_val)
                    elif isinstance(cid_rule, str) and cid_rule.strip():
                        _record(obs_lens_id, tier=2, score_sort=-score_val)
                    else:
                        _record(obs_lens_id, tier=3, score_sort=-score_val)

    # 5. SSOT mutual-exclusion suppression: more specific lenses suppress overlapping generic lenses.
    suppressed: set[str] = set()
    for active_lid in list(priorities):
        mod = modules.get(active_lid)
        mod_meta = mod.get("metadata") if isinstance(mod, Mapping) else None
        if isinstance(mod_meta, Mapping):
            for victim in mod_meta.get("supersedes_lenses") or ():
                if isinstance(victim, str) and victim != active_lid:
                    suppressed.add(victim)
    for victim in suppressed:
        priorities.pop(victim, None)

    if len(priorities) <= MAX_TRIGGERED_LENSES:
        return sorted(priorities)
    capped = sorted(priorities.items(), key=lambda item: item[1])[:MAX_TRIGGERED_LENSES]
    return sorted(lens_id for lens_id, _ in capped)


def expand_specialized_spec_with_triggered_lenses(
    spec: Mapping[str, Any],
    entity_obs: Mapping[str, Mapping[str, Any]] | None,
    catalog: Mapping[str, Any] | None,
    *,
    min_score: float = MOAT_ARCHETYPE_DEEP_DIVE_MIN_SCORE,
) -> tuple[list[str], dict[str, tuple[str, str]], list[str]]:
    """Expand an entity's specialized question IDs/hashes for declaratively triggered lenses."""
    base_qids = list(spec.get("specialized_question_ids") or ())
    base_hashes: dict[str, tuple[str, str]] = dict(spec.get("specialized_hashes") or {})
    triggered = resolve_triggered_lenses(
        spec,
        entity_obs,
        catalog,
        min_archetype_score=min_score,
    )
    if not triggered or not isinstance(catalog, Mapping):
        return base_qids, base_hashes, []
    modules = catalog.get("modules")
    package = catalog.get("package")
    release = catalog.get("release")
    contexts = catalog.get("contexts")
    if not isinstance(modules, Mapping) or package is None or release is None or contexts is None:
        return base_qids, base_hashes, []

    base_ctx = spec.get("profile_context")
    lens_profile = {
        **(dict(base_ctx) if isinstance(base_ctx, Mapping) else {}),
        "investment_lenses": sorted(
            set((base_ctx or {}).get("investment_lenses") or ()) | set(triggered)
            if isinstance(base_ctx, Mapping)
            else set(triggered)
        ),
    }
    for lens_id in triggered:
        mod = modules.get(lens_id)
        if not isinstance(mod, Mapping):
            continue
        for raw_q in sorted(mod.get("questions") or (), key=lambda item: str(item.get("id") or "")):
            qid = raw_q.get("id")
            if not isinstance(qid, str) or not qid or qid in base_hashes:
                continue
            base_qids.append(qid)
            def_sha = _module_contract.question_definition_sha256(raw_q)
            sem_sha = _question_sets.question_fingerprint(
                {**raw_q, "module_id": lens_id},
                lens_profile,
                contexts,
                package,
                release,
                "standard-1",
            )
            base_hashes[qid] = (def_sha, sem_sha)
    return base_qids, base_hashes, triggered


def _index_entity_routing_profiles(
    routing_profiles: Mapping[str, Any] | None,
) -> dict[str, tuple[str, Mapping[str, Any]]]:
    indexed: dict[str, tuple[str, Mapping[str, Any]]] = {}
    if not isinstance(routing_profiles, Mapping):
        return indexed
    for profile_id in sorted(routing_profiles):
        entry = routing_profiles[profile_id]
        if not isinstance(profile_id, str) or not profile_id.strip() or not isinstance(entry, Mapping):
            continue
        eid = entry.get("entity_id")
        if isinstance(eid, str) and eid.strip() and eid not in indexed:
            indexed[eid] = (profile_id, entry)
    return indexed


def _evaluate_question_freshness(
    question_ids: Sequence[str],
    entity_obs: Mapping[str, Mapping[str, Any]] | None,
    *,
    expected_hashes: Mapping[str, tuple[str, str]] | None,
    cutoff_utc: datetime,
    reference_utc: datetime | None = None,
    default_ttl_hours: int | None = None,
    dimension_ttl_hours: Mapping[str, int] | None = None,
    question_ttl_keys: Mapping[str, tuple[str, str]] | None = None,
    module_ttl_hours: Mapping[str, int] | None = None,
) -> dict[str, Any]:
    """Classify each target question as fresh, missing, expired (>TTL), or upgraded (bank hash mismatch)."""
    obs_map = entity_obs or {}
    fresh: list[str] = []
    missing: list[str] = []
    expired: list[str] = []
    upgraded: list[str] = []
    needed: list[str] = []
    for qid in question_ids:
        obs = obs_map.get(qid)
        if obs is None:
            missing.append(qid)
            needed.append(qid)
            continue
        exp = expected_hashes.get(qid) if expected_hashes is not None else None
        if exp is not None:
            exp_def, exp_sem = exp
            obs_def = obs.get("definition_sha256")
            obs_sem = obs.get("semantic_sha256")
            if (obs_def and obs_def != exp_def) or (obs_sem and obs_sem != exp_sem):
                upgraded.append(qid)
                needed.append(qid)
                continue
        if (
            dimension_ttl_hours is not None
            and reference_utc is not None
            and default_ttl_hours is not None
        ):
            q_ttl = resolve_question_ttl_hours(
                qid,
                default_ttl_hours=default_ttl_hours,
                dimension_ttl_hours=dimension_ttl_hours,
                question_ttl_keys=question_ttl_keys,
                module_ttl_hours=module_ttl_hours,
            )
            q_cutoff = reference_utc - timedelta(hours=q_ttl)
        else:
            q_cutoff = cutoff_utc
        obs_dt = obs.get("observed_at")
        if not isinstance(obs_dt, datetime) or obs_dt < q_cutoff:
            expired.append(qid)
            needed.append(qid)
            continue
        fresh.append(qid)

    if not needed:
        bucket = "complete"
    elif not fresh and not expired and not upgraded:
        bucket = "unscanned"
    elif missing:
        bucket = "incomplete"
    else:
        bucket = "stale_or_upgraded"

    return {
        "bucket": bucket,
        "fresh": fresh,
        "missing": missing,
        "expired": expired,
        "upgraded": upgraded,
        "needed": needed,
    }


def _read_tick_history(state_root: Path) -> list[dict[str, Any]]:
    records: list[dict[str, Any]] = []
    seen_tick_ids: set[str] = set()
    runs_path = state_root / "iqs-background-runs.jsonl"
    if runs_path.is_file():
        try:
            for line in runs_path.read_text(encoding="utf-8", errors="replace").splitlines():
                stripped = line.strip()
                if not stripped:
                    continue
                try:
                    item = json.loads(stripped)
                except ValueError:
                    continue
                if isinstance(item, dict):
                    tid = item.get("tick_id")
                    if isinstance(tid, str) and tid:
                        if tid in seen_tick_ids:
                            continue
                        seen_tick_ids.add(tid)
                    records.append(item)
        except OSError:
            pass
    status_doc = _read_json_if_file(state_root / "iqs-background-status.json")
    if status_doc is not None:
        tid = status_doc.get("tick_id")
        if isinstance(tid, str) and tid and tid in seen_tick_ids:
            pass
        elif records and records[-1] == status_doc:
            pass
        else:
            records.append(status_doc)
    return records


def _classify_failure_cooldown(status: str, error_code: str | None = None) -> str:
    """Classify a company tick outcome into ``'none'``, ``'transient'``, or ``'permanent'``."""
    norm_status = str(status or "").strip()
    norm_code = str(error_code or "").strip().lower()
    if norm_status in _NON_COOLDOWN_STATUSES or norm_status in _SUCCESS_STATUSES:
        return "none"
    if norm_status not in _HARD_FAILURE_STATUSES:
        return "none"
    if norm_status in _PERMANENT_BLOCK_STATUSES:
        if norm_code and any(hint in norm_code for hint in _TRANSIENT_ERROR_HINTS):
            return "transient"
        return "permanent"
    if norm_code and norm_code in _PERMANENT_BLOCK_ERROR_CODES:
        return "permanent"
    return "transient"


def _dedup_tick_history(
    history_records: Sequence[Mapping[str, Any]],
) -> list[Mapping[str, Any]]:
    deduped: list[Mapping[str, Any]] = []
    seen_tick_ids: set[str] = set()
    for tick in history_records:
        if not isinstance(tick, Mapping):
            continue
        tid = tick.get("tick_id")
        if isinstance(tid, str) and tid:
            if tid in seen_tick_ids:
                continue
            seen_tick_ids.add(tid)
        deduped.append(tick)
    return deduped


def cooled_down_entities(
    state_root: Path,
    *,
    now_utc: datetime | None = None,
    cooldown_days: int = 3,
    stage: str | None = None,
    tick_history: Sequence[Mapping[str, Any]] | None = None,
    transient_backoff_seconds: Sequence[int] = _TRANSIENT_BACKOFF_SECONDS,
    demote_recent_hours: float | None = None,
) -> set[str]:
    """Return entity IDs currently in cooldown based on observability logs."""
    _nonnegative_int(cooldown_days, "cooldown_days")
    if demote_recent_hours is None and cooldown_days == 0:
        return set()
    reference = now_utc or _utc_now()
    history_records = _dedup_tick_history(
        tick_history if tick_history is not None else _read_tick_history(state_root)
    )

    events_by_entity: dict[str, list[tuple[datetime, str, str]]] = {}
    for tick in history_records:
        tick_ts = _parse_utc_timestamp(tick.get("finished_at") or tick.get("started_at"))
        tick_stage = tick.get("active_stage") if isinstance(tick.get("active_stage"), str) else "basic"
        companies = tick.get("companies")
        if not isinstance(companies, list):
            continue
        for entry in companies:
            if not isinstance(entry, Mapping):
                continue
            entity_id = entry.get("entity_id")
            if not isinstance(entity_id, str) or not entity_id.strip():
                continue
            entry_stage = entry.get("stage") if isinstance(entry.get("stage"), str) else tick_stage
            if stage is not None and entry_stage != stage:
                continue
            entry_ts = _parse_utc_timestamp(entry.get("finished_at")) or tick_ts
            if entry_ts is None:
                continue
            status = str(entry.get("status") or "")
            error_code = entry.get("error_code") if isinstance(entry.get("error_code"), str) else None
            if status in _SUCCESS_STATUSES:
                events_by_entity.setdefault(entity_id, []).append((entry_ts, "success", ""))
            else:
                kind = _classify_failure_cooldown(status, error_code)
                if (
                    kind == "none"
                    and demote_recent_hours is not None
                    and status == "delivery_pending"
                ):
                    kind = "demote_stalled"
                if kind != "none":
                    events_by_entity.setdefault(entity_id, []).append((entry_ts, kind, error_code or ""))

    excluded: set[str] = set()
    perm_cutoff = reference - timedelta(days=cooldown_days)
    demote_cutoff = (
        reference - timedelta(hours=float(demote_recent_hours))
        if demote_recent_hours is not None
        else None
    )
    backoff_ladder = tuple(int(s) for s in transient_backoff_seconds if int(s) > 0) or _TRANSIENT_BACKOFF_SECONDS
    max_transient_secs = cooldown_days * 86400 if cooldown_days > 0 else max(backoff_ladder)

    for entity_id, events in events_by_entity.items():
        events.sort(key=lambda item: item[0])
        latest_success_ts: datetime | None = None
        for ts, kind, _ in events:
            if kind == "success":
                latest_success_ts = ts
        unresolved = [
            (ts, kind)
            for ts, kind, _ in events
            if kind != "success" and (latest_success_ts is None or ts >= latest_success_ts)
        ]
        if not unresolved:
            continue
        if demote_cutoff is not None:
            if unresolved[-1][0] >= demote_cutoff:
                excluded.add(entity_id)
            continue

        perm_ts_list = [ts for ts, kind in unresolved if kind == "permanent"]
        if perm_ts_list and perm_ts_list[-1] >= perm_cutoff:
            excluded.add(entity_id)
            continue

        transient_ts_list = [ts for ts, kind in unresolved if kind == "transient"]
        if transient_ts_list:
            consec_count = len(transient_ts_list)
            idx = min(consec_count - 1, len(backoff_ladder) - 1)
            backoff_secs = min(backoff_ladder[idx], max_transient_secs)
            latest_transient_ts = transient_ts_list[-1]
            if (reference - latest_transient_ts) < timedelta(seconds=backoff_secs):
                excluded.add(entity_id)

    return excluded


def recently_cached_entities(
    state_root: Path,
    *,
    now_utc: datetime | None = None,
    cooldown_days: int = 3,
    stage: str | None = None,
    active_release_id: str | None = None,
    tick_history: Sequence[Mapping[str, Any]] | None = None,
) -> set[str]:
    """Return entity IDs recently confirmed all-cached so they do not starve later ticks."""
    _nonnegative_int(cooldown_days, "cooldown_days")
    if cooldown_days == 0:
        return set()
    reference = now_utc or _utc_now()
    cutoff = reference - timedelta(days=cooldown_days)

    latest_cached: dict[str, datetime] = {}
    history_records = tick_history if tick_history is not None else _read_tick_history(state_root)
    for tick in history_records:
        tick_ts = _parse_utc_timestamp(tick.get("finished_at") or tick.get("started_at"))
        tick_stage = tick.get("active_stage") if isinstance(tick.get("active_stage"), str) else "basic"
        tick_release = tick.get("module_release_id") if isinstance(tick.get("module_release_id"), str) else None
        companies = tick.get("companies")
        if not isinstance(companies, list):
            continue
        for entry in companies:
            if not isinstance(entry, dict):
                continue
            entity_id = entry.get("entity_id")
            if not isinstance(entity_id, str) or not entity_id.strip():
                continue
            if str(entry.get("status") or "") != "cached":
                continue
            entry_stage = entry.get("stage") if isinstance(entry.get("stage"), str) else tick_stage
            if stage is not None and entry_stage != stage:
                continue
            entry_release = entry.get("module_release_id") if isinstance(entry.get("module_release_id"), str) else tick_release
            if active_release_id and entry_release and entry_release != active_release_id:
                continue
            entry_ts = _parse_utc_timestamp(entry.get("finished_at")) or tick_ts
            if entry_ts is None:
                continue
            prev = latest_cached.get(entity_id)
            if prev is None or entry_ts > prev:
                latest_cached[entity_id] = entry_ts

    return {eid for eid, ts in latest_cached.items() if ts >= cutoff}
