"""Load the single canonical IQS model/provider/routing configuration.

Supports a unified ``model_routing.json`` AND seamlessly falls back to / merges
legacy ``llm_apis.json`` (including nested ``quick_scan_model_policy``),
``quick_scan_rate_cards.json``, and ``config/models.json`` so zero existing
runtime configurations break while providing ONE source of truth for providers,
models, zero-cost subscription flags, tier ordering, concurrency/quota limits,
generation defaults, and failover error classification.
"""
from __future__ import annotations

import json
import math
import os
import threading
from collections.abc import Mapping
from pathlib import Path
from typing import Any

from iqs_scan import REPO_ROOT

ROOT = REPO_ROOT
CONFIG = ROOT / "config/models.json"
API_PROTOCOL = "iqs.model-route-config-api/1.0.0"
PUBLIC_API_EXPORTS = frozenset({
    "API_PROTOCOL",
    "PUBLIC_API_EXPORTS",
    "classify_failover_error",
    "credential_presence",
    "draft_routes",
    "get",
    "load",
    "load_model_routing",
    "load_zero_cost_models",
    "models",
    "resolve_runtime_controls",
    "routes",
    "search",
    "validate_reasoning_controls",
})
ALLOWED_REASONING_EFFORTS = frozenset({"none", "minimal", "low", "medium", "high"})
ALLOWED_THINKING_STRINGS = frozenset({"disabled", "enabled"})

DEFAULT_GENERATION_CONTROLS: dict[str, Any] = {
    "pack_size": 1,
    "thinking": True,
    "max_output_tokens": 8192,
}

DEFAULT_FAILOVER_POLICY: dict[str, Any] = {
    "max_attempts_per_dispatch_round": 4,
    "on_auth_error": "disable_route_then_next",
    "on_insufficient_balance": "disable_route_then_next",
    "on_quota_exhausted": "cooldown_group_then_next",
    "on_rate_limit": "respect_retry_after_then_next",
    "on_timeout": "fallback_next",
    "on_server_error": "bounded_retry_then_next",
    "on_transport_error": "bounded_retry_then_next",
    "on_malformed_response": "bounded_retry_then_next",
    "on_invalid_request": "stop_without_fallback",
    "on_missing_capability": "skip_before_dispatch",
    "on_fallback_success": "stop_dispatch_keep_primary_health",
    "on_low_score": "accept",
    "on_unknown_answer": "accept_with_gap",
}

_ZERO_COST_CACHE_LOCK = threading.Lock()
_ZERO_COST_CACHE: dict[tuple[tuple[str, int, int], ...], frozenset[tuple[str, str]]] = {}
_ROUTING_CACHE_LOCK = threading.Lock()
_ROUTING_CACHE: dict[tuple[tuple[str, int, int], ...], dict[str, Any]] = {}


def _read_json_dict(path: Path | None) -> dict[str, Any] | None:
    if path is None or not path.is_file():
        return None
    try:
        loaded = json.loads(path.read_text(encoding="utf-8-sig"))
    except (OSError, ValueError):
        return None
    return loaded if isinstance(loaded, dict) else None


def _parse_rate_float(value: Any) -> float | None:
    if value is None or isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        num = float(value)
        return num if math.isfinite(num) else None
    if isinstance(value, str):
        text = value.strip()
        if not text:
            return None
        try:
            num = float(text)
        except ValueError:
            return None
        return num if math.isfinite(num) else None
    return None


def _extract_rates_from_entry(entry: Mapping[str, Any]) -> tuple[float | None, float | None, float | None]:
    """Return ``(input_rate, output_rate, cache_rate)`` from either flat or rate-card shapes."""
    rates_obj = entry.get("rates")
    if isinstance(rates_obj, Mapping):
        in_r = _parse_rate_float(rates_obj.get("input_per_million_tokens", rates_obj.get("input_rate")))
        out_r = _parse_rate_float(rates_obj.get("output_per_million_tokens", rates_obj.get("output_rate")))
        cache_r = _parse_rate_float(
            rates_obj.get("cached_input_per_million_tokens", rates_obj.get("cache_rate", 0.0))
        )
        return in_r, out_r, cache_r
    in_r = _parse_rate_float(entry.get("input_rate"))
    out_r = _parse_rate_float(entry.get("output_rate"))
    cache_r = _parse_rate_float(entry.get("cache_rate")) if "cache_rate" in entry else None
    return in_r, out_r, cache_r


def _is_zero_cost_rates(in_r: float | None, out_r: float | None, cache_r: float | None) -> bool:
    if in_r is None or out_r is None:
        return False
    eff_cache = 0.0 if cache_r is None else cache_r
    return in_r == 0.0 and out_r == 0.0 and eff_cache == 0.0


def _entry_is_zero_cost(entry: Mapping[str, Any]) -> bool:
    if entry.get("zero_cost") is True:
        return True
    if entry.get("zero_cost") is False:
        return False
    in_r, out_r, cache_r = _extract_rates_from_entry(entry)
    return _is_zero_cost_rates(in_r, out_r, cache_r)


def _dedup_paths(paths: list[Path]) -> list[Path]:
    seen: set[str] = set()
    ordered: list[Path] = []
    for candidate in paths:
        try:
            resolved = candidate.resolve()
        except OSError:
            continue
        key = str(resolved).lower()
        if key in seen:
            continue
        seen.add(key)
        ordered.append(resolved)
    return ordered


def _collect_routing_candidate_paths(
    *,
    iqs_root: Path | str | None = None,
    config: Mapping[str, Any] | None = None,
    routing_path: Path | str | None = None,
    runtime_dir: Path | str | None = None,
    model_policy_path: Path | str | None = None,
    rate_cards_path: Path | str | None = None,
    models_json_path: Path | str | None = None,
) -> dict[str, list[Path]]:
    root = Path(iqs_root).resolve() if iqs_root is not None else ROOT.resolve()
    cfg = config if isinstance(config, Mapping) else {}
    raw_prep = cfg.get("prepare")
    prepare_cfg: Mapping[str, Any] = raw_prep if isinstance(raw_prep, Mapping) else {}

    runtime_dirs: list[Path] = []
    for raw_rt in (runtime_dir, cfg.get("runtime_dir"), prepare_cfg.get("runtime_dir")):
        if isinstance(raw_rt, (str, Path)) and str(raw_rt).strip():
            runtime_dirs.append(Path(str(raw_rt).strip()))

    policy_paths: list[Path] = []
    for raw_pol in (model_policy_path, cfg.get("model_policy_path")):
        if isinstance(raw_pol, (str, Path)) and str(raw_pol).strip():
            pol_path = Path(str(raw_pol).strip())
            policy_paths.append(pol_path)
            runtime_dirs.append(pol_path.parent)

    routing_paths: list[Path] = []
    for raw_rp in (routing_path, cfg.get("model_routing_path")):
        if isinstance(raw_rp, (str, Path)) and str(raw_rp).strip():
            routing_paths.append(Path(str(raw_rp).strip()))
    for rt in runtime_dirs:
        routing_paths.append(rt / "model_routing.json")
    routing_paths.append(root / "config" / "model_routing.json")

    for rt in runtime_dirs:
        policy_paths.append(rt / "llm_apis.json")

    rate_paths: list[Path] = []
    if isinstance(rate_cards_path, (str, Path)) and str(rate_cards_path).strip():
        rate_paths.append(Path(str(rate_cards_path).strip()))
    for rt in runtime_dirs:
        rate_paths.append(rt / "quick_scan_rate_cards.json")

    models_paths: list[Path] = []
    if isinstance(models_json_path, (str, Path)) and str(models_json_path).strip():
        models_paths.append(Path(str(models_json_path).strip()))
    models_paths.append(root / "config" / "models.json")

    return {
        "routing": _dedup_paths(routing_paths),
        "policy": _dedup_paths(policy_paths),
        "rate_cards": _dedup_paths(rate_paths),
        "models_json": _dedup_paths(models_paths),
    }


def _stat_signature(paths: list[Path]) -> tuple[tuple[str, int, int], ...]:
    sig: list[tuple[str, int, int]] = []
    for path in paths:
        try:
            st = os.stat(path)
        except OSError:
            continue
        sig.append((str(path), st.st_mtime_ns, st.st_size))
    return tuple(sig)


def load_zero_cost_models(
    iqs_root: Path | str | None = None,
    config: Mapping[str, Any] | None = None,
) -> frozenset[tuple[str, str]]:
    """Return ``(provider_lower, model_lower)`` pairs configured at $0/token (subscription).

    Single shared helper used by both ``background_worker`` and
    ``dashboard_iqs_insights``. Inspects:
    - unified ``model_routing.json`` (if present),
    - ``model_policy_path`` / ``llm_apis.json`` (both top-level ``models`` and
      nested ``quick_scan_model_policy.models``),
    - sibling/runtime ``quick_scan_rate_cards.json``, and
    - ``config/models.json``.
    """
    grouped = _collect_routing_candidate_paths(iqs_root=iqs_root, config=config)
    all_paths = [
        *grouped["routing"],
        *grouped["policy"],
        *grouped["rate_cards"],
        *grouped["models_json"],
    ]
    sig = _stat_signature(all_paths)
    with _ZERO_COST_CACHE_LOCK:
        cached = _ZERO_COST_CACHE.get(sig)
    if cached is not None:
        return cached

    found: set[tuple[str, str]] = set()
    rate_lookup: dict[tuple[str, str], tuple[float | None, float | None, float | None]] = {}
    explicit_non_zero: set[tuple[str, str]] = set()

    def _record_entry(entry: Mapping[str, Any], providers_map: Mapping[str, Any] | None = None) -> None:
        raw_prov = entry.get("provider") or entry.get("provider_config_ref") or ""
        prov = str(raw_prov).strip().lower()
        mod = str(entry.get("model") or "").strip().lower()
        if not mod and isinstance(providers_map, Mapping) and prov:
            pinfo = providers_map.get(str(raw_prov).strip()) or providers_map.get(prov)
            if isinstance(pinfo, Mapping):
                mod = str(pinfo.get("model") or "").strip().lower()
        if not prov or not mod:
            return
        in_r, out_r, cache_r = _extract_rates_from_entry(entry)
        if in_r is not None and out_r is not None:
            rate_lookup.setdefault((prov, mod), (in_r, out_r, cache_r))
        if _entry_is_zero_cost(entry):
            found.add((prov, mod))
        elif entry.get("zero_cost") is False or (
            in_r is not None and out_r is not None and not _is_zero_cost_rates(in_r, out_r, cache_r)
        ):
            explicit_non_zero.add((prov, mod))

    # 1. Inspect canonical rate cards & models.json first so rate_lookup is populated.
    for path in (*grouped["rate_cards"], *grouped["models_json"]):
        doc = _read_json_dict(path)
        if not doc:
            continue
        for key in ("rate_cards", "models"):
            entries = doc.get(key)
            if isinstance(entries, list):
                for entry in entries:
                    if isinstance(entry, Mapping):
                        _record_entry(entry)

    # 2. Inspect unified model_routing.json and llm_apis.json (including nested quick_scan_model_policy.models).
    for path in (*grouped["routing"], *grouped["policy"]):
        doc = _read_json_dict(path)
        if not doc:
            continue
        providers_map = doc.get("providers") if isinstance(doc.get("providers"), Mapping) else None
        if isinstance(providers_map, Mapping):
            for prov_ref, pinfo in providers_map.items():
                if not isinstance(pinfo, Mapping):
                    continue
                if _entry_is_zero_cost(pinfo):
                    mod = str(pinfo.get("model") or "").strip().lower()
                    prov = str(pinfo.get("provider") or prov_ref).strip().lower()
                    if prov and mod:
                        found.add((prov, mod))
        for list_source in (
            doc.get("models"),
            doc.get("rate_cards"),
            (doc.get("quick_scan_model_policy") or {}).get("models")
            if isinstance(doc.get("quick_scan_model_policy"), Mapping)
            else None,
        ):
            if not isinstance(list_source, list):
                continue
            for entry in list_source:
                if not isinstance(entry, Mapping):
                    continue
                _record_entry(entry, providers_map)
                # Cross-match nested policy routes against rate_lookup (e.g. rate cards / models.json).
                raw_prov = entry.get("provider") or entry.get("provider_config_ref") or ""
                prov = str(raw_prov).strip().lower()
                mod = str(entry.get("model") or "").strip().lower()
                if prov and mod and (prov, mod) not in explicit_non_zero:
                    rates = rate_lookup.get((prov, mod))
                    if rates is not None and _is_zero_cost_rates(*rates):
                        found.add((prov, mod))

    result = frozenset(found)
    with _ZERO_COST_CACHE_LOCK:
        _ZERO_COST_CACHE[sig] = result
    return result


def load_model_routing(
    *,
    iqs_root: Path | str | None = None,
    config: Mapping[str, Any] | None = None,
    routing_path: Path | str | None = None,
    runtime_dir: Path | str | None = None,
    model_policy_path: Path | str | None = None,
    rate_cards_path: Path | str | None = None,
    models_json_path: Path | str | None = None,
) -> dict[str, Any]:
    """Load the single canonical model routing view.

    Merges unified ``model_routing.json`` (when present) with legacy
    ``llm_apis.json`` + ``quick_scan_rate_cards.json`` + ``config/models.json``.
    Never exposes raw ``api_key`` secret values.
    """
    grouped = _collect_routing_candidate_paths(
        iqs_root=iqs_root,
        config=config,
        routing_path=routing_path,
        runtime_dir=runtime_dir,
        model_policy_path=model_policy_path,
        rate_cards_path=rate_cards_path,
        models_json_path=models_json_path,
    )
    all_paths = [
        *grouped["routing"],
        *grouped["policy"],
        *grouped["rate_cards"],
        *grouped["models_json"],
    ]
    sig = _stat_signature(all_paths)
    with _ROUTING_CACHE_LOCK:
        cached = _ROUTING_CACHE.get(sig)
    if cached is not None:
        return dict(cached)

    unified_doc: dict[str, Any] | None = None
    unified_path: Path | None = None
    for path in grouped["routing"]:
        doc = _read_json_dict(path)
        if doc is not None:
            unified_doc = doc
            unified_path = path
            break

    policy_doc: dict[str, Any] | None = None
    policy_path: Path | None = None
    for path in grouped["policy"]:
        doc = _read_json_dict(path)
        if doc is not None:
            policy_doc = doc
            policy_path = path
            break

    rate_cards_by_pair: dict[tuple[str, str], tuple[float | None, float | None, float | None]] = {}
    for path in grouped["rate_cards"]:
        doc = _read_json_dict(path)
        if not doc or not isinstance(doc.get("rate_cards"), list):
            continue
        for entry in doc["rate_cards"]:
            if not isinstance(entry, Mapping):
                continue
            prov = str(entry.get("provider") or "").strip().lower()
            mod = str(entry.get("model") or "").strip().lower()
            if prov and mod:
                rate_cards_by_pair[(prov, mod)] = _extract_rates_from_entry(entry)

    models_doc: dict[str, Any] | None = None
    for path in grouped["models_json"]:
        doc = _read_json_dict(path)
        if doc is not None:
            models_doc = doc
            break

    models_json_by_pair: dict[tuple[str, str], dict[str, Any]] = {}
    models_json_list: list[dict[str, Any]] = []
    if models_doc and isinstance(models_doc.get("models"), list):
        for entry in sorted(models_doc["models"], key=lambda m: m.get("priority", 999) if isinstance(m, Mapping) else 999):
            if not isinstance(entry, Mapping):
                continue
            prov = str(entry.get("provider") or entry.get("id") or "").strip().lower()
            mod = str(entry.get("model") or "").strip().lower()
            row = dict(entry)
            models_json_list.append(row)
            if prov and mod:
                models_json_by_pair[(prov, mod)] = row
                rate_cards_by_pair.setdefault((prov, mod), _extract_rates_from_entry(entry))

    # Build sanitized providers table (never expose inline api_key values).
    providers: dict[str, dict[str, Any]] = {}
    for src_doc in (policy_doc, unified_doc):
        raw_providers = src_doc.get("providers") if isinstance(src_doc, Mapping) else None
        if not isinstance(raw_providers, Mapping):
            continue
        for ref, pinfo in raw_providers.items():
            if not isinstance(ref, str) or not isinstance(pinfo, Mapping):
                continue
            clean = {
                k: v
                for k, v in pinfo.items()
                if k.lower() not in {"api_key", "apikey", "secret", "password", "authorization", "access_token"}
            }
            if "base_url" in clean and "endpoint" not in clean:
                clean["endpoint"] = clean["base_url"]
            if "api_key_env" in clean and "key_env" not in clean:
                clean["key_env"] = clean["api_key_env"]
            providers[ref] = {**providers.get(ref, {}), **clean}

    # Extract quota groups, budget, failover, generation_defaults.
    raw_qs_policy = policy_doc.get("quick_scan_model_policy") if isinstance(policy_doc, Mapping) else None
    qs_policy: Mapping[str, Any] = raw_qs_policy if isinstance(raw_qs_policy, Mapping) else {}
    quota_groups: dict[str, dict[str, Any]] = {}
    raw_groups = (
        unified_doc.get("quota_groups")
        if isinstance(unified_doc, Mapping) and isinstance(unified_doc.get("quota_groups"), (list, Mapping))
        else qs_policy.get("quota_groups")
    )
    if isinstance(raw_groups, list):
        for grp in raw_groups:
            if isinstance(grp, Mapping) and isinstance(grp.get("id"), str):
                quota_groups[grp["id"]] = dict(grp)
    elif isinstance(raw_groups, Mapping):
        for gid, grp in raw_groups.items():
            if isinstance(gid, str) and isinstance(grp, Mapping):
                quota_groups[gid] = {"id": gid, **dict(grp)}

    raw_budget = unified_doc.get("budget") if isinstance(unified_doc, Mapping) else None
    raw_qs_budget = qs_policy.get("budget")
    budget: dict[str, Any] = dict(
        raw_budget
        if isinstance(raw_budget, Mapping)
        else (raw_qs_budget if isinstance(raw_qs_budget, Mapping) else {})
    )

    failover = dict(DEFAULT_FAILOVER_POLICY)
    raw_qs_fb = qs_policy.get("fallback")
    if isinstance(raw_qs_fb, Mapping):
        failover.update(raw_qs_fb)
    if isinstance(unified_doc, Mapping):
        for fk in ("failover", "fallback"):
            raw_u_fb = unified_doc.get(fk)
            if isinstance(raw_u_fb, Mapping):
                failover.update(raw_u_fb)

    generation_defaults = dict(DEFAULT_GENERATION_CONTROLS)
    raw_dispatch = qs_policy.get("dispatch")
    dispatch_cfg: Mapping[str, Any] = raw_dispatch if isinstance(raw_dispatch, Mapping) else {}
    raw_pack = dispatch_cfg.get("max_questions_per_pack")
    if isinstance(raw_pack, int) and not isinstance(raw_pack, bool):
        generation_defaults["pack_size"] = raw_pack
    raw_u_gen = unified_doc.get("generation_defaults") if isinstance(unified_doc, Mapping) else None
    if isinstance(raw_u_gen, Mapping):
        for gk in ("pack_size", "thinking", "max_output_tokens"):
            if gk in raw_u_gen:
                generation_defaults[gk] = raw_u_gen[gk]

    # Build tier-ordered models list.
    raw_tiers: list[Mapping[str, Any]] = []
    source_kind = "merged_legacy"
    raw_u_models = unified_doc.get("models") if isinstance(unified_doc, Mapping) else None
    raw_qs_models = qs_policy.get("models")
    if isinstance(raw_u_models, list) and raw_u_models:
        raw_tiers = [m for m in raw_u_models if isinstance(m, Mapping)]
        source_kind = "model_routing"
    elif isinstance(raw_qs_models, list) and raw_qs_models:
        raw_tiers = [m for m in raw_qs_models if isinstance(m, Mapping)]
    elif models_json_list:
        raw_tiers = list(models_json_list)

    normalized_models: list[dict[str, Any]] = []
    zero_cost_set: set[tuple[str, str]] = set()
    for idx, raw in enumerate(raw_tiers, start=1):
        prov_ref = str(raw.get("provider_config_ref") or raw.get("provider") or "").strip()
        prov_info = providers.get(prov_ref, {})
        prov = str(raw.get("provider") or prov_info.get("provider") or prov_ref).strip()
        mod = str(raw.get("model") or prov_info.get("model") or "").strip()
        pair = (prov.lower(), mod.lower())
        mj = models_json_by_pair.get(pair, {})

        in_r, out_r, cache_r = _extract_rates_from_entry(raw)
        if in_r is None and out_r is None and pair in rate_cards_by_pair:
            in_r, out_r, cache_r = rate_cards_by_pair[pair]
        if raw.get("zero_cost") is True:
            zero_cost = True
        elif raw.get("zero_cost") is False:
            zero_cost = False
        else:
            zero_cost = _is_zero_cost_rates(in_r, out_r, cache_r)
        if zero_cost and prov and mod:
            zero_cost_set.add(pair)

        model_entry: dict[str, Any] = {
            "id": str(raw.get("id") or f"{prov or 'route'}-{idx}"),
            "tier": int(raw.get("tier") or raw.get("priority") or idx),
            "provider": prov,
            "provider_config_ref": prov_ref or prov,
            "model": mod,
            "enabled": bool(raw.get("enabled", True)),
            "quota_group": raw.get("quota_group"),
            "max_in_flight": raw.get("max_in_flight")
            or (quota_groups.get(str(raw.get("quota_group") or ""), {}).get("max_in_flight")),
            "zero_cost": zero_cost,
            "input_rate": in_r,
            "output_rate": out_r,
            "cache_rate": cache_r,
            "endpoint": raw.get("endpoint") or prov_info.get("endpoint") or mj.get("endpoint"),
            "key_env": raw.get("key_env") or raw.get("api_key_env") or prov_info.get("key_env") or mj.get("api_key_env"),
        }
        if raw.get("reasoning_effort") is not None:
            model_entry["reasoning_effort"] = raw["reasoning_effort"]
        elif prov_info.get("reasoning_effort") is not None:
            model_entry["reasoning_effort"] = prov_info["reasoning_effort"]
        if raw.get("thinking") is not None:
            model_entry["thinking"] = raw["thinking"]
        elif prov_info.get("thinking") is not None:
            model_entry["thinking"] = prov_info["thinking"]
        normalized_models.append(model_entry)

    # Include any additional $0-cost pairs from rate cards / models.json.
    for pair, rates in rate_cards_by_pair.items():
        if _is_zero_cost_rates(*rates):
            zero_cost_set.add(pair)

    default_provider = ""
    for candidate_prov in (
        unified_doc.get("default_provider") if isinstance(unified_doc, Mapping) else None,
        policy_doc.get("default_provider") if isinstance(policy_doc, Mapping) else None,
    ):
        if isinstance(candidate_prov, str) and candidate_prov.strip():
            default_provider = candidate_prov.strip()
            break
    if not default_provider:
        for item in normalized_models:
            if item.get("enabled") and item.get("provider_config_ref"):
                default_provider = str(item["provider_config_ref"])
                break
    if not default_provider and providers:
        enabled_refs = [k for k, v in providers.items() if v.get("enabled", True)]
        default_provider = enabled_refs[0] if enabled_refs else next(iter(providers))

    search_list: list[dict[str, Any]] = []
    for src_doc in (unified_doc, models_doc):
        if isinstance(src_doc, Mapping) and isinstance(src_doc.get("search"), list) and src_doc["search"]:
            search_list = _search_providers(src_doc)
            break

    result: dict[str, Any] = {
        "schema_version": "1.0.0",
        "source": source_kind,
        "routing_path": str(unified_path) if unified_path else None,
        "policy_path": str(policy_path) if policy_path else None,
        "default_provider": default_provider,
        "providers": providers,
        "models": normalized_models,
        "quota_groups": quota_groups,
        "generation_defaults": generation_defaults,
        "budget": budget,
        "failover": failover,
        "search": search_list,
        "zero_cost_models": frozenset(zero_cost_set),
    }
    with _ROUTING_CACHE_LOCK:
        _ROUTING_CACHE[sig] = result
    return dict(result)


def resolve_runtime_controls(
    config: Mapping[str, Any],
    *,
    iqs_root: Path | str | None = None,
    runtime_dir: Path | str | None = None,
) -> dict[str, Any]:
    """Dynamically resolve active runtime_dir, model_policy_path, provider, and generation controls."""
    cfg = config if isinstance(config, Mapping) else {}
    raw_prep = cfg.get("prepare")
    prepare_cfg: Mapping[str, Any] = raw_prep if isinstance(raw_prep, Mapping) else {}

    if runtime_dir is not None:
        active_rt = str(runtime_dir)
    elif "runtime_dir" in cfg:
        active_rt = str(cfg.get("runtime_dir") or "")
    else:
        active_rt = str(prepare_cfg.get("runtime_dir") or "")

    rt_path = Path(active_rt) if active_rt else Path("")
    raw_policy = cfg.get("model_policy_path")
    if isinstance(raw_policy, str) and raw_policy.strip():
        policy_path = Path(raw_policy.strip())
    elif rt_path.is_absolute() and (rt_path / "llm_apis.json").is_file():
        policy_path = rt_path / "llm_apis.json"
    else:
        policy_path = None

    routing = load_model_routing(
        iqs_root=iqs_root or cfg.get("iqs_root"),
        config=cfg,
        runtime_dir=rt_path if active_rt else None,
        model_policy_path=policy_path,
    )
    gen = dict(routing.get("generation_defaults") or DEFAULT_GENERATION_CONTROLS)

    pack_size = prepare_cfg.get("pack_size", cfg.get("pack_size", gen.get("pack_size", 1)))
    thinking = prepare_cfg.get("thinking", cfg.get("thinking", gen.get("thinking", True)))
    max_output_tokens = prepare_cfg.get(
        "max_output_tokens",
        cfg.get("max_output_tokens", gen.get("max_output_tokens", 8192)),
    )

    provider = ""
    for candidate in (
        routing.get("default_provider"),
        cfg.get("provider"),
        prepare_cfg.get("provider"),
    ):
        if isinstance(candidate, str) and candidate.strip():
            provider = candidate.strip()
            break

    return {
        "runtime_dir": active_rt,
        "model_policy_path": str(policy_path) if policy_path is not None else "",
        "provider": provider,
        "pack_size": pack_size,
        "thinking": thinking,
        "max_output_tokens": max_output_tokens,
        "routing": routing,
    }


def classify_failover_error(
    status_code: int | None = None,
    *,
    error_code: str | None = None,
    body_snippet: str | None = None,
    routing: Mapping[str, Any] | None = None,
) -> dict[str, Any]:
    """Classify an HTTP/transport provider error into a canonical failover category and action."""
    failover = dict(DEFAULT_FAILOVER_POLICY)
    if isinstance(routing, Mapping) and isinstance(routing.get("failover"), Mapping):
        failover.update(routing["failover"])

    text = f"{error_code or ''} {body_snippet or ''}".lower()
    if status_code == 402 or any(
        tok in text
        for tok in ("insufficient_balance", "insufficient balance", "insufficient_quota", "billing", "credit balance", "arrears", "余额不足")
    ):
        return {
            "category": "insufficient_balance",
            "action": failover.get("on_insufficient_balance", "disable_route_then_next"),
            "retryable": False,
            "fallback": True,
        }
    if status_code == 429 or any(
        tok in text for tok in ("rate_limit", "rate limit", "too many requests", "rpm", "tpm", "qps", "throttl")
    ):
        if "tpm" in text or "token" in text:
            category = "rate_limit_tpm"
        elif "rpm" in text or "request" in text:
            category = "rate_limit_rpm"
        else:
            category = "rate_limit"
        return {
            "category": category,
            "action": failover.get("on_rate_limit", "respect_retry_after_then_next"),
            "retryable": True,
            "fallback": True,
        }
    if status_code in (401, 403) or any(
        tok in text for tok in ("unauthorized", "invalid_api_key", "authentication", "forbidden")
    ):
        return {
            "category": "auth_error",
            "action": failover.get("on_auth_error", "disable_route_then_next"),
            "retryable": False,
            "fallback": True,
        }
    if status_code in (400, 422) or any(
        tok in text for tok in ("invalid_request", "invalid_param", "bad request", "invalid parameter")
    ):
        return {
            "category": "invalid_param",
            "action": failover.get("on_invalid_request", "stop_without_fallback"),
            "retryable": False,
            "fallback": False,
        }
    if status_code is not None and 500 <= status_code <= 599:
        return {
            "category": "server_error",
            "action": failover.get("on_server_error", "bounded_retry_then_next"),
            "retryable": True,
            "fallback": True,
        }
    if "timeout" in text:
        return {
            "category": "timeout",
            "action": failover.get("on_timeout", "fallback_next"),
            "retryable": True,
            "fallback": True,
        }
    return {
        "category": "transport_error" if not status_code else f"http_{status_code}",
        "action": failover.get("on_transport_error", "bounded_retry_then_next"),
        "retryable": True,
        "fallback": True,
    }


def validate_reasoning_controls(reasoning_effort, thinking) -> None:
    """Validate optional reasoning/thinking controls and reject conflicting pairs."""
    if reasoning_effort is not None:
        if not isinstance(reasoning_effort, str) or reasoning_effort not in ALLOWED_REASONING_EFFORTS:
            raise ValueError(f"unsupported reasoning_effort: {reasoning_effort!r}")
    if thinking is not None:
        if isinstance(thinking, bool):
            pass
        elif isinstance(thinking, str) and thinking in ALLOWED_THINKING_STRINGS:
            pass
        elif (
            isinstance(thinking, dict)
            and set(thinking) == {"type"}
            and isinstance(thinking.get("type"), str)
            and thinking["type"] in ALLOWED_THINKING_STRINGS
        ):
            pass
        else:
            raise ValueError(f"unsupported thinking control: {thinking!r}")
    if reasoning_effort is not None and thinking is not None:
        raise ValueError("conflicting reasoning_effort and thinking controls")


def load(path: Path | None = None) -> dict:
    document = json.loads((path or CONFIG).read_text(encoding="utf-8-sig"))
    if not isinstance(document, dict):
        raise ValueError("model config must be a JSON object")
    models = document.get("models")
    search = document.get("search")
    if not isinstance(models, list) or not models:
        raise ValueError("model config has no models")
    if not isinstance(search, list) or not search:
        raise ValueError("model config has no search providers")
    ids = [m["id"] for m in models]
    if len(ids) != len(set(ids)):
        raise ValueError("duplicate model id")
    for item in models:
        validate_reasoning_controls(item.get("reasoning_effort"), item.get("thinking"))
    return document


def credential_presence(path: Path, *, environ=None) -> dict[str, bool]:
    """Report only booleans for credential names the deployment actually configures."""
    try:
        document = load(path)
    except FileNotFoundError:
        return {}
    names = {entry["api_key_env"] for entry in (*document["models"], *document["search"])}
    flags = os.environ if environ is None else environ
    return {name: bool(flags.get(name)) for name in sorted(names)}


def models() -> list[dict]:
    """Model providers with the same field contract routes() exposes.

    config/models.json stores `api_key_env`; consumers read `key_env`. Mapping it
    here (not in each caller) keeps one field name at the boundary.
    """
    return _models(load())


def _models(document: dict) -> list[dict]:
    rows = []
    for item in sorted(document["models"], key=lambda m: m.get("priority", 999)):
        row = {
            "id": item["id"],
            "provider": item.get("provider", ""),
            "model": item["model"],
            "endpoint": item["endpoint"],
            "key_env": item["api_key_env"],
            "input_rate": item.get("input_rate"),
            "output_rate": item.get("output_rate"),
            "cache_rate": item.get("cache_rate"),
            "priority": item.get("priority", 999),
        }
        if item.get("reasoning_effort") is not None:
            row["reasoning_effort"] = item["reasoning_effort"]
        if item.get("thinking") is not None:
            row["thinking"] = item["thinking"]
        rows.append(row)
    return rows


def search() -> list[dict]:
    """Search providers with the same field contract routes() exposes.

    config/models.json stores `api_key_env`; consumers read `key_env`. Mapping it
    here keeps a single field name at the boundary instead of every caller
    translating (thin_scan raised KeyError('key_env') when this was missed).
    """
    return _search_providers(load())


def _search_providers(document: dict) -> list[dict]:
    return [
        {
            "id": item["id"],
            "provider": item.get("provider", ""),
            "endpoint": item["endpoint"],
            "key_env": item["api_key_env"],
            "cost_micros": item.get("cost_micros", 0),
            "priority": item.get("priority", 999),
        }
        for item in sorted(document["search"], key=lambda s: s.get("priority", 999))
    ]


def draft_routes(path: Path | None = None) -> tuple[dict, list[dict]]:
    """Resolve search and model routes from one snapshot for a draft execution."""
    document = load(path)
    return _search_providers(document)[0], _models(document)


def get(model_id: str) -> dict:
    for item in load()["models"]:
        if item["id"] == model_id:
            return item
    raise KeyError("unknown model id: " + model_id)


def routes() -> dict:
    """Keyed view over models() for callers that address a route by id."""
    result = {}
    for item in models():
        entry = {
            "model": item["model"],
            "key_env": item["key_env"],
            "endpoint": item["endpoint"],
            "input_rate": item["input_rate"],
            "output_rate": item["output_rate"],
            "cache_rate": item["cache_rate"],
        }
        if "reasoning_effort" in item:
            entry["reasoning_effort"] = item["reasoning_effort"]
        if "thinking" in item:
            entry["thinking"] = item["thinking"]
        result[item["id"]] = entry
    return result
