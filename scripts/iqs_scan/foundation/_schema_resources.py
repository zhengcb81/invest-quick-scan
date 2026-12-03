"""Read this release's built-in schemas without consulting deployment state."""

from __future__ import annotations

from functools import lru_cache
from importlib.resources import files
from importlib.resources.abc import Traversable
import json
import re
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


@lru_cache(maxsize=1)
def _identity_reference_patterns():
    definitions = read_schema_json("quick_scan/identity.schema.json")["definitions"]
    wire = read_schema_json("quick_scan/identity-wire-profile-1.1.schema.json")["definitions"]
    fields = {
        "entity": (definitions["ProvisionalEntityV20"]["properties"]["entity_id"],
                   definitions["ProvisionalEntityV21"]["properties"]["entity_id"]),
        "security": (definitions["Security"]["properties"]["security_id"],
                     definitions["SecurityV21"]["properties"]["security_id"]),
        "segment": (definitions["Segment"]["properties"]["segment_id"],),
        "binding": (wire["SourceBindingRef"],),
    }
    return {kind: tuple(re.compile(field["pattern"]) for field in schema_fields)
            for kind, schema_fields in fields.items()}


def _matches_identity_reference(kind: str, value: object) -> bool:
    """Read frozen identity spellings, without treating them as owner attestation."""
    return isinstance(value, str) and any(
        pattern.fullmatch(value) for pattern in _identity_reference_patterns()[kind]
    )
