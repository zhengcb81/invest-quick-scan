"""Compact, local job references. A catalog is never an execution decision."""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class NativeJobRef:
    job_id: str
    updated_at: str


@dataclass(frozen=True)
class NativeJobCatalog:
    references: tuple[NativeJobRef, ...]
    degraded: bool = False


def read_job_catalog(directory: Path, pattern: str, read: Callable[[Path], dict]) -> NativeJobCatalog:
    """Read each original once for sorting without consulting execution or receivers."""
    try:
        paths = [path for path in directory.iterdir() if path.match(pattern)]
    except FileNotFoundError:
        return NativeJobCatalog(())
    except OSError:
        return NativeJobCatalog((), degraded=True)

    references = []
    degraded = False
    for path in paths:
        try:
            record = read(path)
            updated_at = record.get("updated_at") or record.get("created_at") or ""
            if not isinstance(updated_at, str):
                raise ValueError("catalog_timestamp_invalid")
        except (OSError, ValueError, TypeError, KeyError, AttributeError, RecursionError):
            # A durable reference can remain findable even if its contents cannot be projected.
            degraded = True
            updated_at = ""
        references.append(NativeJobRef(path.stem, updated_at))
    return NativeJobCatalog(tuple(references), degraded)
