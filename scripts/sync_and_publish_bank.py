"""Single-command SSOT question-bank sync & immutable release publisher (IQS v4.0+).

Plug-and-play workflow for adding any future investment framework lens:
  1. Drop ONE JSON file in ``questions/lenses/<my_framework>.json`` with its
     questions and optional ``metadata`` (``ttl_hours``, ``alert_label``,
     ``alert_category``, ``scoring_gate``, ``supersedes_lenses``,
     ``scoring_context``, ``triggers``).
  2. Run: ``python scripts/sync_and_publish_bank.py --bump-minor`` (or ``--sync-only``).

This tool automatically synchronizes:
  - ``questions/catalog.json`` (module discovery, counts, version)
  - ``questions/scoring-contexts.json`` (from module ``metadata.scoring_context``)
  - ``questions/routing-policy.v2.json`` (all lens/module rules + ``router_version``)
  - ``questions/lens-triggers.json`` (merged from module ``metadata.triggers``)
  - ``scripts/iqs_scan/questions/routing.py`` (``ROUTER_VERSION`` constant if needed)
and publishes the immutable library + routing + fact-bank packages cleanly.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT / "scripts") not in sys.path:
    sys.path.insert(0, str(REPO_ROOT / "scripts"))

from iqs_scan.questions import module_registry as registry  # noqa: E402
from iqs_scan.questions import question_sets as qs  # noqa: E402
from iqs_scan.questions import routing  # noqa: E402

KIND_DIR_MAP: dict[str, str] = {
    "common": "questions/common.json",
    "common_extensions": "questions/common_extensions",
    "types": "questions/types",
    "industries": "questions/industries",
    "stages": "questions/stages",
    "overlays": "questions/overlays",
    "diagnostics": "questions/diagnostics",
    "lenses": "questions/lenses",
}
KIND_ORDER: dict[str, int] = {
    "common": 0,
    "common_extensions": 1,
    "types": 2,
    "industries": 3,
    "stages": 4,
    "overlays": 5,
    "diagnostics": 6,
    "lenses": 7,
}
AXIS_BY_KIND: dict[str, tuple[str, str]] = {
    "common": ("common", "always"),
    "common_extensions": ("common_extension", "common_extension"),
    "types": ("type", "primary_business"),
    "industries": ("industry", "material_industry"),
    "stages": ("lifecycle", "primary_stage"),
    "overlays": ("attribute", "material_attribute"),
    "diagnostics": ("diagnostic", "user_diagnostic"),
    "lenses": ("lens", "user_lens"),
}


def _read_json(path: Path) -> dict[str, Any]:
    return json.loads(path.read_text(encoding="utf-8-sig"))


def _write_json(path: Path, data: dict[str, Any]) -> None:
    path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def _bump_semver(version: str, bump: str) -> str:
    major, minor, patch = (int(x) for x in version.split("."))
    if bump == "major":
        return f"{major + 1}.0.0"
    if bump == "minor":
        return f"{major}.{minor + 1}.0"
    if bump == "patch":
        return f"{major}.{minor}.{patch + 1}"
    return version


def discover_source_modules(root: Path) -> list[tuple[str, dict[str, Any]]]:
    """Scan all canonical question module JSON files under ``questions/``."""
    found: list[tuple[str, dict[str, Any]]] = []
    common_path = root / "questions" / "common.json"
    if common_path.is_file():
        found.append(("questions/common.json", _read_json(common_path)))
    for kind, rel_dir in KIND_DIR_MAP.items():
        if kind == "common":
            continue
        folder = root / rel_dir
        if not folder.is_dir():
            continue
        for file_path in sorted(folder.glob("*.json")):
            rel_path = file_path.relative_to(root).as_posix()
            found.append((rel_path, _read_json(file_path)))
    found.sort(key=lambda item: (KIND_ORDER.get(item[1].get("kind", ""), 99), item[1].get("module_id", "")))
    return found


def sync_bank_registries(
    root: Path = REPO_ROOT,
    *,
    catalog_version: str | None = None,
    router_version: str | None = None,
    bump: str = "none",
) -> dict[str, Any]:
    """Synchronize catalog, scoring-contexts, routing-policy, and lens-triggers from module JSONs."""
    discovered = discover_source_modules(root)
    if not discovered:
        raise ValueError("no question modules discovered")

    catalog_path = root / "questions" / "catalog.json"
    contexts_path = root / "questions" / "scoring-contexts.json"
    policy_path = root / "questions" / "routing-policy.v2.json"
    triggers_path = root / "questions" / "lens-triggers.json"
    routing_py_path = root / "scripts" / "iqs_scan" / "questions" / "routing.py"

    catalog = _read_json(catalog_path)
    contexts = _read_json(contexts_path)
    policy = _read_json(policy_path)
    triggers = _read_json(triggers_path)

    existing_entries = {e["id"]: e for e in catalog.get("modules", [])}
    new_entries: list[dict[str, Any]] = []
    for rel_path, mod in discovered:
        mid = mod["module_id"]
        prev = existing_entries.get(mid, {})
        entry: dict[str, Any] = {
            "id": mid,
            "kind": mod["kind"],
            "name": mod["name"],
            "path": rel_path,
            "question_count": len(mod["questions"]),
            "applies_when": mod["applies_when"],
        }
        if prev.get("deprecated_in") or mod.get("deprecated_in"):
            entry["applies_when"] = mod["applies_when"]
        new_entries.append(entry)

        # Sync scoring_context and optional subtype_contexts from module metadata
        raw_meta = mod.get("metadata")
        meta: dict[str, Any] = raw_meta if isinstance(raw_meta, dict) else {}
        sc_text = meta.get("scoring_context")
        if isinstance(sc_text, str) and sc_text.strip():
            kind_bucket = contexts.setdefault(mod["kind"], {})
            if isinstance(kind_bucket, dict):
                kind_bucket[mid] = sc_text.strip()
        st_contexts = meta.get("subtype_contexts")
        if isinstance(st_contexts, dict):
            subtypes_root = contexts.setdefault("subtypes", {})
            if isinstance(subtypes_root, dict):
                for key, val in st_contexts.items():
                    if isinstance(key, str) and "." in key and isinstance(val, str) and val.strip():
                        ind, sub = key.split(".", 1)
                        ind_bucket = subtypes_root.setdefault(ind.strip(), {})
                        if isinstance(ind_bucket, dict):
                            ind_bucket[sub.strip()] = val.strip()

    # Sync routing-policy.v2.json rules (and auto-remap superseded mandatory_question_ids)
    existing_rules = {r["module_id"]: r for r in policy.get("rules", [])}
    synced_rules: list[dict[str, Any]] = []
    for _, mod in discovered:
        mid = mod["module_id"]
        if mid in existing_rules:
            rule = dict(existing_rules[mid])
            sup_map = {
                str(q["supersedes"]): str(q["id"])
                for q in mod.get("questions", [])
                if isinstance(q, dict) and q.get("supersedes") and q.get("id")
            }
            if sup_map and rule.get("mandatory_question_ids"):
                rule["mandatory_question_ids"] = [
                    sup_map.get(str(qid), str(qid)) for qid in rule["mandatory_question_ids"]
                ]
            synced_rules.append(rule)
        else:
            axis, pred = AXIS_BY_KIND[mod["kind"]]
            if mod["kind"] == "lenses":
                synced_rules.append({
                    "module_id": mid,
                    "axis": "lens",
                    "predicate": "user_lens",
                    "minimum_confidence": "high",
                    "evidence_tags": ["user_request"],
                    "excluded_tags": [],
                    "mandatory_question_ids": [],
                })
            else:
                synced_rules.append({
                    "module_id": mid,
                    "axis": axis,
                    "predicate": pred,
                    "minimum_confidence": "medium",
                    "evidence_tags": [mid],
                    "excluded_tags": [],
                    "mandatory_question_ids": [],
                })
    synced_rules.sort(key=lambda r: r["module_id"])
    policy_changed = synced_rules != policy.get("rules", [])
    policy["rules"] = synced_rules

    # Sync lens-triggers.json declaratively from module metadata.triggers
    obs_by_id: dict[str, dict[str, Any]] = {
        str(item["id"]): dict(item)
        for item in triggers.get("observation_triggers", [])
        if isinstance(item, dict) and item.get("id")
    }
    subtype_map: dict[str, list[str]] = {
        str(k): list(v) for k, v in (triggers.get("subtype_lenses") or {}).items()
    }
    module_map: dict[str, list[str]] = {
        str(k): list(v) for k, v in (triggers.get("module_lenses") or {}).items()
    }
    overlay_map: dict[str, list[str]] = {
        str(k): list(v) for k, v in (triggers.get("overlay_lenses") or {}).items()
    }

    # Remove deprecated lenses from auto-triggers; add/update active lenses' metadata.triggers
    deprecated_lenses = {
        mod["module_id"]
        for _, mod in discovered
        if mod.get("kind") == "lenses" and mod.get("deprecated_in")
    }
    for mapping in (subtype_map, module_map, overlay_map):
        for k in list(mapping):
            mapping[k] = [lid for lid in mapping[k] if lid not in deprecated_lenses]
            if not mapping[k]:
                del mapping[k]
    for tid in list(obs_by_id):
        if obs_by_id[tid].get("lens_id") in deprecated_lenses:
            del obs_by_id[tid]

    for _, mod in discovered:
        if mod.get("kind") != "lenses" or mod.get("deprecated_in"):
            continue
        mid = mod["module_id"]
        raw_lmeta = mod.get("metadata")
        lmeta: dict[str, Any] = raw_lmeta if isinstance(raw_lmeta, dict) else {}
        raw_mtrig = lmeta.get("triggers")
        mtrig: dict[str, Any] = raw_mtrig if isinstance(raw_mtrig, dict) else {}
        for st in mtrig.get("subtypes") or ():
            lst = subtype_map.setdefault(str(st), [])
            if mid not in lst:
                lst.append(mid)
        for dep_mod in mtrig.get("modules") or ():
            lst = module_map.setdefault(str(dep_mod), [])
            if mid not in lst:
                lst.append(mid)
        for ov in mtrig.get("overlays") or ():
            lst = overlay_map.setdefault(str(ov), [])
            if mid not in lst:
                lst.append(mid)
        for obs_rule in mtrig.get("observations") or ():
            if isinstance(obs_rule, dict) and obs_rule.get("id"):
                obs_by_id[str(obs_rule["id"])] = {**obs_rule, "lens_id": mid}

    old_triggers_snapshot = {
        k: triggers.get(k)
        for k in ("observation_triggers", "subtype_lenses", "module_lenses", "overlay_lenses")
    }
    triggers["observation_triggers"] = list(obs_by_id.values())
    triggers["subtype_lenses"] = {k: subtype_map[k] for k in sorted(subtype_map)}
    triggers["module_lenses"] = {k: module_map[k] for k in sorted(module_map)}
    triggers["overlay_lenses"] = {k: overlay_map[k] for k in sorted(overlay_map)}
    new_triggers_snapshot = {
        k: triggers.get(k)
        for k in ("observation_triggers", "subtype_lenses", "module_lenses", "overlay_lenses")
    }
    if new_triggers_snapshot != old_triggers_snapshot and isinstance(triggers.get("version"), str):
        triggers["version"] = _bump_semver(triggers["version"], "minor")

    # Resolve versions
    old_cat_ver = str(catalog["version"])
    new_cat_ver = catalog_version or (_bump_semver(old_cat_ver, bump) if bump != "none" else old_cat_ver)
    catalog["version"] = new_cat_ver
    catalog["modules"] = new_entries

    old_router_ver = str(policy["router_version"])
    if router_version:
        new_router_ver = router_version
    elif policy_changed or bump != "none":
        new_router_ver = _bump_semver(old_router_ver, "minor")
    else:
        new_router_ver = old_router_ver
    policy["router_version"] = new_router_ver

    _write_json(catalog_path, catalog)
    _write_json(contexts_path, contexts)
    _write_json(policy_path, policy)
    _write_json(triggers_path, triggers)

    # Keep routing.py ROUTER_VERSION in sync when routing_py_path exists
    if routing_py_path.is_file():
        src = routing_py_path.read_text(encoding="utf-8")
        updated = re.sub(
            r'^ROUTER_VERSION\s*=\s*"[^"]+"',
            f'ROUTER_VERSION = "{new_router_ver}"',
            src,
            count=1,
            flags=re.MULTILINE,
        )
        if updated != src:
            routing_py_path.write_text(updated, encoding="utf-8")

    # Keep compatibility main_questions.json in sync when present in root
    main_q_path = root / "main_questions.json"
    if main_q_path.is_file():
        common_mod = next((m for _, m in discovered if m.get("module_id") == "common"), None)
        if isinstance(common_mod, dict):
            exported = qs.export_questions(
                sorted(common_mod["questions"], key=lambda q: q["id"]),
                contexts=contexts,
            )
            main_q_path.write_text(json.dumps(exported, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    return {
        "catalog_version": new_cat_ver,
        "router_version": new_router_ver,
        "module_count": len(new_entries),
        "question_count": sum(e["question_count"] for e in new_entries),
        "deprecated_lenses": sorted(deprecated_lenses),
    }


def publish_all(root: Path = REPO_ROOT) -> dict[str, Any]:
    """Validate and publish library (router 1.0.0), routing (router 2.x), and fact-bank packages."""
    registry.validate_source_registry(root=root)
    lib_pkg = registry.publish(
        root=root,
        renderer_version=qs.RENDERER_VERSION,
        router_version="1.0.0",
        renderer_rules_sha256=qs.renderer_rules_sha256(),
        activate=True,
    )
    route_pkg = routing.publish_routing_package(
        root=root,
        renderer_version=qs.RENDERER_VERSION,
        renderer_rules_sha256=qs.renderer_rules_sha256(),
        activate=False,
    )
    fact_pkg = registry.publish_fact_bank(route_pkg["package_id"], root=root)
    return {
        "library_package_id": lib_pkg["package_id"],
        "routing_package_id": route_pkg["package_id"],
        "fact_bank_package_id": fact_pkg["package_id"],
        "modules": route_pkg["modules"],
        "questions": route_pkg["questions"],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Sync SSOT question bank & publish immutable packages.")
    parser.add_argument("--root", type=Path, default=REPO_ROOT)
    parser.add_argument("--catalog-version", default=None)
    parser.add_argument("--router-version", default=None)
    parser.add_argument("--bump", choices=("none", "patch", "minor", "major"), default="none")
    parser.add_argument("--sync-only", action="store_true")
    args = parser.parse_args(argv)

    synced = sync_bank_registries(
        args.root,
        catalog_version=args.catalog_version,
        router_version=args.router_version,
        bump=args.bump,
    )
    print("SYNCED:", json.dumps(synced, ensure_ascii=False))
    if not args.sync_only:
        published = publish_all(args.root)
        print("PUBLISHED:", json.dumps(published, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
