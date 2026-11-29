"""Read this release's built-in schemas without consulting deployment state."""

from __future__ import annotations

from importlib.resources import files
from importlib.resources.abc import Traversable
import json
from pathlib import Path, PurePosixPath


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
    """Read canonical JSON from a relative path inside the shipped schema bundle."""
    location = PurePosixPath(relative)
    if location.is_absolute() or ".." in location.parts or "\\" in relative or ":" in relative:
        raise ValueError("schema path must be relative to the bundled schemas")
    return json.loads(schema_resources().joinpath(*location.parts).read_text(encoding="utf-8"))
