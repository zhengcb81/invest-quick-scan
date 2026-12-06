"""Native reference persistence and validation for the dashboard execution owner."""

from __future__ import annotations

import hashlib
import json
import os
from collections.abc import Callable, Iterable
from datetime import datetime
from pathlib import Path
import re
import uuid

from ..foundation.api import record_operation_failure, replace_after_readers_close
from .dashboard_job_catalog import read_job_catalog


def read_execution_json(path):
    raw = Path(path).read_bytes()
    if len(raw) > 8 * 1024 * 1024:
        raise ValueError("input_too_large")
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError("duplicate_json_key")
            result[key] = value
        return result
    return json.loads(raw.decode("utf-8-sig"), object_pairs_hook=pairs,
                      parse_constant=lambda value: (_ for _ in ()).throw(ValueError("nonfinite_json")))


def _write(path, value):
    temporary = path.with_name(path.name + "." + uuid.uuid4().hex + ".pending")
    try:
        with temporary.open("x", encoding="utf-8", newline="\n") as stream:
            json.dump(value, stream, ensure_ascii=False, allow_nan=False, indent=2)
            stream.write("\n")
            stream.flush()
            os.fsync(stream.fileno())
        replace_after_readers_close(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def execution_json_digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=False,
                                     allow_nan=False, separators=(",", ":")).encode()).hexdigest()


STOPPED_PROCESS_EVIDENCE = frozenset({'known_local_exit', 'absent', 'original_pid_reused'})


def _valid_retirement(record):
    proof = record.get('retirement')
    fields = {'protocol', 'observed_at', 'process_evidence', 'bundle_fingerprint',
              'work_inspection_sha256', 'work_item_count', 'work_status_counts', 'proof_sha256'}
    if not isinstance(proof, dict) or set(proof) != fields:
        return False
    try:
        moment = proof['observed_at']
        if (proof['protocol'] != 'iqs.dashboard_stopped_reference/1.0.0'
            or not isinstance(moment, str) or not moment.endswith('Z')
            or datetime.fromisoformat(moment.replace('Z', '+00:00')).utcoffset() is None
            or proof['process_evidence'] not in STOPPED_PROCESS_EVIDENCE
            or proof['bundle_fingerprint'] != record['bundle_fingerprint']
            or re.fullmatch('[a-f0-9]{64}', str(proof['work_inspection_sha256'])) is None
            or type(proof['work_item_count']) is not int or proof['work_item_count'] < 1
            or not isinstance(proof['work_status_counts'], dict)
            or not proof['work_status_counts']
            or set(proof['work_status_counts']) - {'pending', 'failed', 'result_ready', 'delivered'}
            or any(type(count) is not int or count < 1 for count in proof['work_status_counts'].values())
            or sum(proof['work_status_counts'].values()) != proof['work_item_count']
            or proof['proof_sha256'] != execution_json_digest({k:v for k,v in proof.items() if k != 'proof_sha256'})):
            return False
        return True
    except (KeyError, TypeError, ValueError, OverflowError):
        return False


class ExecutionReferenceStore:
    """Persist and identify execution references in their original workspace."""

    def __init__(self, root: Path, is_registered: Callable[[str], bool]):
        self.__root = root
        self.__is_registered = is_registered

    def query(self, run_ids: Iterable[str] | None = None) -> list[dict]:
        if run_ids is None:
            return [self.__observe(path) for path in sorted(self.__root.glob("run-*.json"))]

        paths = [
            self.__root / (run_id + ".json") for run_id in set(run_ids)
            if isinstance(run_id, str) and re.fullmatch(r"run-[a-f0-9]{32}", run_id)
        ]
        values = []
        for path in sorted(paths):
            try:
                path.stat()
            except FileNotFoundError:
                continue
            except OSError:
                pass  # The original reader records unreadable history.
            values.append(self.__observe(path))
        return values

    def catalog(self):
        return read_job_catalog(self.__root, "run-*.json", self.__read)

    def write(self, path: Path, record: dict) -> None:
        _write(path, record)

    def __read(self, path: Path) -> dict:
        return _validate_reference(read_execution_json(path), path.stem)

    def __observe(self, path: Path) -> dict:
        value = None
        try:
            value = read_execution_json(path)
            return _validate_reference(value, path.stem)
        except (OSError, ValueError) as error:
            cause = execution_json_digest([type(error).__name__, str(error)])[:16]
            occurrence = execution_json_digest([path.stem, cause])[:24]
            diagnostic = record_operation_failure(
                error,
                "execution.reference",
                code="process_reference_corrupt",
                directory=self.__root,
                run_id=path.stem,
                attempt_id="reference-read-" + cause,
                substep="reference-" + occurrence,
            )
            bundle_id = value.get("bundle_id") if isinstance(value, dict) else None
            row = {
                "run_id": path.stem,
                "bundle_id": bundle_id if isinstance(bundle_id, str) and self.__is_registered(bundle_id) else None,
                "process_state": "needs_original_inspection",
                "launcher_state": "unknown",
                "reference_error": "process_reference_corrupt",
                "work_completion_authoritative": False,
                "allowed_actions": [],
                "blocked_reasons": ["process_reference_corrupt"],
                "progress_label": "本条启动记录损坏；原文件保留，请核对该任务的原owner。",
            }
            if reference := diagnostic.get("details_ref"):
                row["failure_details_ref"] = reference
            return row


def _validate_reference(value: object, file_id: str) -> dict:
    if not isinstance(value, dict) or not _matches_reference(value, file_id):
        raise ValueError("invalid_process_reference")
    return value


def _matches_reference(value: object, file_id: str) -> bool:
    return (
        isinstance(value, dict)
        and value.get("protocol") == "iqs.dashboard_process_reference/1.0.0"
        and re.fullmatch(r"run-[a-f0-9]{32}", file_id) is not None
        and value.get("run_id") == file_id
        and isinstance(value.get("bundle_id"), str)
        and re.fullmatch(r"[a-f0-9]{64}", str(value.get("bundle_fingerprint", ""))) is not None
        and value.get("process_state") in (
            "starting", "running", "process_exited", "launch_failed", "needs_original_inspection", "observed_stopped"
        )
        and value.get("launcher_state") in ("running", "draining", "paused", "retired")
        and ((value.get("process_state") == "observed_stopped") == (value.get("launcher_state") == "retired"))
        and (value.get("launcher_state") != "retired" or _valid_retirement(value))
    )
