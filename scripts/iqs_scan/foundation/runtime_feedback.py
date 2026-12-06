"""Durable IQS runtime diagnostics and the public F4 occurrence produced from each."""

from __future__ import annotations

import argparse
from contextlib import contextmanager
from contextvars import ContextVar
import hashlib
import json
import logging
import os
from pathlib import Path
import re
import sys
import threading
import traceback
import uuid

from .feedback_io import FEEDBACK_SCHEMA, append_feedback
from .json_io import atomic_write_json, physical_path
from .process_logs import redact_diagnostic_text
from .runtime_log import (
    append_operation_checkpoint,
    append_operation_failure,
    read_operation_failures,
    read_operation_trace,
)

OWNER = "invest-quick-scan"
DEFAULT_STATE_ROOT = Path(__file__).resolve().parents[3] / "runs" / "dashboard-runtime"
REFERENCE = "iqs:diagnostic/"
TRACE_VERSION = "iqs-runtime-trace/1"
_SCOPE = ContextVar("iqs_operation_scope", default=(None, None))
_OWNED_SCOPE = ContextVar("iqs_owned_operation", default=None)
_NATIVE_RUN_ENV = "IQS_NATIVE_RUN_ID"
_NATIVE_ATTEMPT_ENV = "IQS_NATIVE_ATTEMPT_ID"
_SUMMARY_CHAR_LIMIT = 500
_TRACEBACK_TAIL_LINES = 24
_TRACEBACK_TAIL_CHARS = 4000
_logger = logging.getLogger(__name__)
_recording_state = threading.local()


def _mark_failure_recorded() -> None:
    trackers = getattr(_recording_state, "trackers", None)
    if trackers:
        for state in trackers:
            state["recorded"] = True


@contextmanager
def track_failure_recording():
    """Track whether any failure diagnostic was recorded inside a CLI bootstrap scope."""
    trackers = getattr(_recording_state, "trackers", None)
    if trackers is None:
        trackers = []
        _recording_state.trackers = trackers
    state = {"recorded": False}
    trackers.append(state)
    try:
        yield state
    finally:
        trackers.pop()


def operation_identifiers(run_id=None, attempt_id=None, *, feedback_environment=None):
    inherited_run, inherited_attempt = _SCOPE.get()
    environment = os.environ if feedback_environment is None else feedback_environment
    run = _scope(environment.get("RESEARCH_FEEDBACK_RUN_ID") or run_id or inherited_run, "run-" + uuid.uuid4().hex)
    attempt = _scope(environment.get("RESEARCH_FEEDBACK_ATTEMPT_ID") or attempt_id or inherited_attempt,
                     "attempt-" + uuid.uuid4().hex)
    return run, attempt


def child_feedback_environment(run_id=None, attempt_id=None, *, same_owner=False):
    """Return this child's public tracing fields without changing the process environment."""
    run, attempt = operation_identifiers(run_id, attempt_id)
    fields = {"RESEARCH_FEEDBACK_RUN_ID": run, "RESEARCH_FEEDBACK_ATTEMPT_ID": attempt}
    for key in ("RESEARCH_FEEDBACK_OUT", "RESEARCH_FEEDBACK_DIR"):
        if os.environ.get(key):
            fields[key] = os.environ[key]
    owned = _OWNED_SCOPE.get()
    if same_owner and owned:
        fields.update({_NATIVE_RUN_ENV: owned[0], _NATIVE_ATTEMPT_ENV: owned[1]})
    return fields


@contextmanager
def operation_scope(run_id=None, attempt_id=None, *, recoverable=False):
    token = _SCOPE.set(operation_identifiers(run_id, attempt_id))
    owner_token = _OWNED_SCOPE.set((run_id, attempt_id)) if recoverable else None
    try:
        yield
    finally:
        if owner_token is not None:
            _OWNED_SCOPE.reset(owner_token)
        _SCOPE.reset(token)


@contextmanager
def own_child_operation_scope():
    """Restore the native reference only in this module's own worker process."""
    run, attempt = os.environ.get(_NATIVE_RUN_ENV), os.environ.get(_NATIVE_ATTEMPT_ENV)
    has_owner = bool(run and attempt)
    with operation_scope(run, attempt, recoverable=has_owner):
        yield has_owner


def _record_from_exception(error):
    """An outer catch returns the original owner's existing diagnostic."""
    seen = set()
    pending = [error]
    while pending:
        current = pending.pop()
        if not isinstance(current, BaseException) or id(current) in seen:
            continue
        seen.add(id(current))
        attrs = BaseException.__dict__["__dict__"].__get__(current)
        details = attrs.get("details")
        if type(details) is dict:
            saved = details.get("failure_diagnostic")
            if (type(saved) is dict and saved.get("recorded") and type(saved.get("observation")) is dict
                    and saved["observation"].get("owner") == OWNER):
                return saved
        pending.extend((BaseException.__context__.__get__(current), BaseException.__cause__.__get__(current)))
    return None


def operation_state_root(runs_root=None):
    """Locate the same native diagnostics for direct commands and owner lookups."""
    root = runs_root or os.environ.get("IQS_FEEDBACK_RUNS_ROOT")
    return Path(root) / "dashboard-runtime" if root else DEFAULT_STATE_ROOT


class RuntimeArgumentParser(argparse.ArgumentParser):
    """Keep argparse's on-screen diagnostics; capture the refusal without its raw arguments."""

    def error(self, message, *, feedback_environment=None, sidecar=None):
        directory = sidecar.resolve().parent if sidecar is not None else operation_state_root()
        try:
            super().error(redact_diagnostic_text(message))
        except SystemExit as error:
            record_operation_failure(
                error, "cli.arguments", code="invalid_arguments", refusal=True,
                directory=directory, sidecar=sidecar, feedback_environment=feedback_environment,
            )
            raise


def run_diagnostic_command(main):
    """Keep the terminal exception shape while retaining the original cause locally."""
    try:
        return main()
    except Exception as error:
        record_operation_failure(error, "cli.execute")
        if sys.stderr is not None:
            try:
                sys.stderr.write(redact_diagnostic_text(traceback.format_exc(chain=False)))
            except (OSError, ValueError):
                return 1
        return 1


def _tracking_incomplete():
    try:
        print("IQS failure tracking incomplete", file=sys.stderr)
    except (ValueError, OSError):
        return


def record_operation_checkpoint(stage, state, *, directory=None, elapsed_ms=None, evidence_ref=None):
    """Write a safe lifecycle marker without changing the owner's business result."""
    try:
        if state not in {"started", "completed", "refused", "failed"}:
            raise ValueError("invalid_checkpoint_state")
        root = Path(directory) if directory is not None else operation_state_root()
        run_id, attempt_id = operation_identifiers()
        payload = {"owner": OWNER, "run_id": run_id, "attempt_id": attempt_id,
                   "step_id": _scope(stage, "operation"), "state": state, "version": TRACE_VERSION}
        owned = _OWNED_SCOPE.get()
        if owned:
            payload.update(native_run_id=owned[0], native_attempt_id=owned[1])
        if type(elapsed_ms) is int and elapsed_ms >= 0:
            payload["elapsed_ms"] = elapsed_ms
        if evidence_ref:
            ref, _, digest = evidence_ref.partition("@")
            payload["evidence_ref"] = _scope(ref, "reference-unavailable")
            if re.fullmatch(r"[a-f0-9]{64}", digest):
                payload["evidence_ref"] += "@" + digest
        if not append_operation_checkpoint(root, payload):
            _tracking_incomplete()
    except Exception as _err:
        _logger.debug("IQS checkpoint tracking failed (%s)", type(_err).__name__)
        _tracking_incomplete()


def read_run_trace(directory, run_id, attempt_id):
    return read_operation_trace(Path(directory), OWNER, run_id, attempt_id)


def _safe_redacted_summary(current: BaseException, *, limit: int = _SUMMARY_CHAR_LIMIT) -> str:
    try:
        raw = BaseException.__str__(current)
    except (TypeError, ValueError, RuntimeError, AttributeError, RecursionError):
        return ""
    if not isinstance(raw, str) or not raw:
        return ""
    cleaned = redact_diagnostic_text(raw).replace("\r", " ").replace("\n", " ").strip()
    if len(cleaned) > limit:
        cleaned = cleaned[: limit - 3] + "..."
    return cleaned


def _safe_redacted_traceback_tail(
    error: BaseException,
    *,
    max_lines: int = _TRACEBACK_TAIL_LINES,
    max_chars: int = _TRACEBACK_TAIL_CHARS,
) -> str:
    try:
        lines: list[str] = []
        tb = BaseException.__dict__["__traceback__"].__get__(error)
        while tb is not None:
            code = tb.tb_frame.f_code
            lines.append(f'  File "{Path(code.co_filename).name}", line {tb.tb_lineno}, in {code.co_name}')
            tb = tb.tb_next
        exc_type = type.__getattribute__(type(error), "__name__")
        summary = _safe_redacted_summary(error)
        lines.append(f"{exc_type}: {summary}" if summary else exc_type)
        tail = "\n".join(lines[-max_lines:])
    except (TypeError, ValueError, RuntimeError, AttributeError, RecursionError):
        return ""
    redacted = redact_diagnostic_text(tail)
    if len(redacted) > max_chars:
        redacted = "..." + redacted[-(max_chars - 3):]
    return redacted


def exception_diagnostic(error):
    """Capture native exception relations, coordinates, redacted summaries, and tail traceback (never locals)."""
    chain = []
    pending = [("raised", error)]
    seen = set()
    while pending:
        relation, current = pending.pop()
        if not isinstance(current, BaseException) or id(current) in seen:
            continue
        seen.add(id(current))
        name = type.__getattribute__(type(current), "__name__")
        summary = _safe_redacted_summary(current)
        item = {"relation": relation, "type": name, "frames": []}
        if summary:
            item["summary"] = summary
        tb = BaseException.__traceback__.__get__(current)
        while tb is not None:
            code = tb.tb_frame.f_code
            item["frames"].append({"file": Path(code.co_filename).name,
                                   "function": code.co_name, "line": tb.tb_lineno})
            tb = tb.tb_next
        if isinstance(current, OSError):
            item["family"] = "OSError"
            number = OSError.errno.__get__(current)
            if type(number) is int:
                item["errno"] = number
        chain.append(item)
        pending.append(("context", BaseException.__context__.__get__(current)))
        pending.append(("cause", BaseException.__cause__.__get__(current)))
    diagnostic = {"chain": chain}
    if isinstance(error, BaseException):
        top_summary = _safe_redacted_summary(error)
        if top_summary:
            diagnostic["summary"] = top_summary
        tail = _safe_redacted_traceback_tail(error)
        if tail:
            diagnostic["traceback_tail"] = tail
    return diagnostic


def _structural_chain(chain: list[dict]) -> list[dict]:
    """Keep only native structural cause coordinates for contract failure envelopes."""
    return [{k: v for k, v in item.items() if k != "summary"} for item in chain if isinstance(item, dict)]


def _scope(raw, default):
    if not isinstance(raw, str) or not raw:
        return default
    if re.fullmatch(r"[a-zA-Z0-9_.:/-]+", raw) and not any(x in raw for x in ("..", "://", ":/")):
        return raw
    return "ref-" + hashlib.sha256(raw.encode("utf8")).hexdigest()


def _outbox(directory):
    override = os.environ.get("RESEARCH_FEEDBACK_DIR")
    return Path(override) if override else directory / "observations"


def _publish(record, directory, key, sidecar=None):
    row = record["observation"]
    explicit = sidecar or os.environ.get("RESEARCH_FEEDBACK_OUT")
    if explicit:
        return append_feedback(Path(explicit), [row], warn=False)
    stem = _outbox(directory) / ("feedback-" + key)
    atomic_write_json(stem.with_suffix(".jsonl"), row)
    marker = {field: row[field] for field in ("owner", "run_id", "attempt_id", "step_id")}
    atomic_write_json(stem.with_suffix(".ready"), marker)
    return True


def _diagnostic_path(directory, reference):
    match = re.fullmatch(re.escape(REFERENCE) + "([0-9a-f]{32})", reference)
    if not match:
        raise ValueError("invalid_diagnostic_reference")
    return physical_path(directory / "diagnostics" / (match[1] + ".jsonl"))


def _diagnostic_reference(run, attempt, step):
    identity = [OWNER, run, attempt, step, "operation-outcome"]
    return REFERENCE + uuid.uuid5(uuid.NAMESPACE_URL, json.dumps(identity, ensure_ascii=True)).hex


def read_operation_failure(directory, reference, *, republish=False):
    """Read or re-deliver the original diagnostic. Neither action re-runs the failed work."""
    path = _diagnostic_path(Path(directory), reference)
    record = json.loads(path.read_text(encoding="utf8"))
    if record["observation"]["details_ref"] != reference:
        raise ValueError("diagnostic_reference_mismatch")
    if republish and not record.get("feedback_recorded"):
        record["feedback_recorded"] = _publish(record, path.parent.parent, path.stem)
        if record["feedback_recorded"]:
            atomic_write_json(path, record)
    return record


def _recover_owned_failure(rows, native, step_ids, reference):
    """Project the retained cause without inventing a successful sidecar delivery."""
    restored = None
    for row in rows:
        if ((row.get("native_run_id"), row.get("native_attempt_id")) != native
                or row.get("step_id") not in step_ids or row.get("state") != "failed"
                or row.get("details_ref") not in (None, reference)
                or not all(isinstance(row.get(key), str) for key in ("run_id", "attempt_id", "code", "version"))
                or not isinstance(row.get("chain"), list)):
            continue
        observed = {key: row[key] for key in ("owner", "run_id", "attempt_id", "step_id", "version")}
        observed["actual"] = row["code"]
        candidate = {"observation": observed, "chain": _structural_chain(row["chain"]), "recorded": True,
                     "native_run_id": native[0], "native_attempt_id": native[1]}
        if restored is not None and restored != candidate:
            return None
        restored = candidate
    return restored


def read_owned_operation_failure(directory, run_id, attempt_id, *steps):
    """Look up a prior failure by the durable owning job and attempt, without delivery or execution."""
    native = (run_id, attempt_id)
    rows = None
    for step in steps:
        reference = _diagnostic_reference(run_id, attempt_id, step)
        step_ids = (step, step + "/" + reference.removeprefix(REFERENCE))
        try:
            record = read_operation_failure(directory, reference)
            observed = record["observation"]
            if (observed["owner"] == OWNER and isinstance(observed["actual"], str) and record.get("recorded") is True
                    and observed["step_id"] in step_ids and isinstance(record.get("chain"), list)
                    and (record.get("native_run_id"), record.get("native_attempt_id")) == native):
                return record
        except (OSError, ValueError, KeyError, TypeError, AttributeError, RecursionError) as _err:
            _logger.debug(
                "Per-cause diagnostic unavailable for %s (%s); falling back to journal",
                reference,
                type(_err).__name__,
            )
        if rows is None:
            rows = read_operation_failures(Path(directory), OWNER, run_id, attempt_id)
        restored = _recover_owned_failure(rows, native, step_ids, reference)
        if restored is not None:
            return restored
    return None


def read_runs_failure(runs_root, reference, *, republish=False):
    """Older explicit runs roots stored diagnostics beside the business runs."""
    try:
        return read_operation_failure(operation_state_root(runs_root), reference, republish=republish)
    except FileNotFoundError:
        return read_operation_failure(runs_root, reference, republish=republish)


def record_operation_failure(error, stage, *, directory=None, code="execution_failed",
                             run_id=None, attempt_id=None, refusal=False,
                             disposition="deviation", evidence_ref=None, sidecar=None,
                             substep=None, feedback_environment=None, include_message=True):
    """Best-effort capture at the owner boundary; diagnostics never own payment or work state."""
    _mark_failure_recorded()
    result = {"recorded": False, "feedback_recorded": False}
    local_record = None
    unavailable = False
    try:
        prior = _record_from_exception(error)
        if prior is not None:
            return prior
        root = Path(directory) if directory is not None else operation_state_root()
        owned = _OWNED_SCOPE.get()
        original_run, original_attempt = owned or _SCOPE.get()
        run_id = run_id or original_run
        attempt_id = attempt_id or original_attempt
        run, attempt = operation_identifiers(run_id, attempt_id, feedback_environment=feedback_environment)
        stage = _scope(stage, "operation")
        step = stage + "/" + _scope(substep, "substep") if substep else stage
        code = code if isinstance(code, str) and re.fullmatch(r"[a-z][a-z0-9_]{0,79}", code) else "execution_failed"
        reference = _diagnostic_reference(*(owned or (run, attempt)), step)
        key = reference.removeprefix(REFERENCE)
        if owned and (run, attempt) != owned:
            # More than one native occurrence can belong to a single supervisor attempt.
            step += "/" + key
        result.update({"details_ref": reference})
        path = _diagnostic_path(root, reference)
        if path.is_file():
            return read_operation_failure(root, reference, republish=True)
        row = {"schema_version": FEEDBACK_SCHEMA, "owner": OWNER, "origin_owner": OWNER,
               "run_id": run, "attempt_id": attempt, "step_id": step, "check_id": "operation-outcome",
               "expected": "completed", "actual": code, "disposition": disposition,
               "issue_key": "iqs-runtime/" + stage + "/" + code, "version": "iqs-runtime/1",
               "evidence_ref": evidence_ref or reference, "details_ref": reference}
        if refusal:
            row["refusal_code"] = code
        diag_payload = exception_diagnostic(error) if error is not None else {"chain": []}
        structural_chain = _structural_chain(diag_payload.get("chain", []))
        result.update({"chain": structural_chain})
        local_record = (
            root,
            row,
            structural_chain,
            owned,
            diag_payload.get("summary") if include_message else None,
            diag_payload.get("traceback_tail") if include_message else None,
        )
        record = {**result, "recorded": True, "observation": row}
        if run_id:
            record["native_run_id"] = _scope(run_id, run)
        if attempt_id:
            record["native_attempt_id"] = _scope(attempt_id, attempt)
        try:
            atomic_write_json(path, record)
        except OSError:
            # Storage and outbox are independent destinations. If the native
            # write fails, publish only references which actually exist.
            row.pop("details_ref")
            if not evidence_ref:
                row.pop("evidence_ref")
            result.pop("details_ref")
            result["feedback_recorded"] = _publish({"observation": row}, root, key, sidecar)
            unavailable = True
            return result
        result = record
        result["feedback_recorded"] = _publish(record, root, key, sidecar)
        if result["feedback_recorded"]:
            atomic_write_json(path, result)
        else:
            unavailable = True
    except Exception as _err:
        # Optional reporting must also tolerate broken exception introspection,
        # clocks, JSON encoding, rich custom exception attributes and storage I/O.
        _logger.debug("IQS diagnostic recording failed (%s)", type(_err).__name__)
        unavailable = True
    finally:
        if local_record is not None:
            try:
                root_dir, obs_row, chain_list, owned_scope, summary, tb_tail = local_record
                if not append_operation_failure(
                    root_dir, obs_row, chain_list, owned_scope,
                    summary=summary, traceback_tail=tb_tail,
                ):
                    unavailable = True
            except Exception as _err:
                _logger.debug("IQS local failure journal append failed (%s)", type(_err).__name__)
                unavailable = True
        if unavailable:
            _tracking_incomplete()
    return result
