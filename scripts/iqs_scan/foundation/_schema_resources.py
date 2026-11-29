"""Read this release's built-in schemas without consulting deployment state."""

from __future__ import annotations

from importlib.resources import files
from importlib.resources.abc import Traversable
import json
from pathlib import Path


def schema_resources() -> Traversable:
    """Return the canonical source tree or its read-only installed projection."""
    installed = files("iqs_scan").joinpath("schema_assets")
    if installed.is_dir():
        return installed

    package = Path(__file__).resolve().parents[1]
    if package.parent.name == "scripts":
        return package.parent.parent / "schemas"
    return installed


def read_schema_json(relative: str) -> dict:
    return json.loads(schema_resources().joinpath(*relative.split("/")).read_text(encoding="utf-8"))
