"""Load the single IQS model/provider configuration."""
from __future__ import annotations

import json
import os
from pathlib import Path

from iqs_scan import REPO_ROOT

ROOT = REPO_ROOT
CONFIG = ROOT / "config/models.json"
API_PROTOCOL = "iqs.model-route-config-api/1.0.0"
PUBLIC_API_EXPORTS = frozenset({
    "API_PROTOCOL", "PUBLIC_API_EXPORTS", "load", "models", "search", "get", "routes", "credential_presence", "draft_routes",
})
ALLOWED_REASONING_EFFORTS = frozenset({"none", "minimal", "low", "medium", "high"})
ALLOWED_THINKING_STRINGS = frozenset({"disabled", "enabled"})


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
