"""Unified pre-import CLI diagnostic bootstrap for all IQS entrypoints (RC-07 / AT-14)."""

from __future__ import annotations

from collections.abc import Callable
import sys
import threading
import traceback
from typing import Any

from .process_logs import redact_diagnostic_text
from .runtime_feedback import operation_scope, record_operation_failure, track_failure_recording

_BOOTSTRAP_STATE = threading.local()


def _exit_code_from_system_exit(exc: SystemExit) -> int:
    code = exc.code
    if code is None:
        return 0
    if isinstance(code, int):
        return code
    if sys.stderr is not None:
        try:
            sys.stderr.write(redact_diagnostic_text(str(code)) + "\n")
            sys.stderr.flush()
        except (OSError, ValueError):
            return 1
    return 1


def emit_redacted_traceback() -> int:
    """Write the current exception traceback (redacted) to stderr and return exit code 1."""
    if sys.stderr is not None:
        try:
            sys.stderr.write(redact_diagnostic_text(traceback.format_exc()))
            sys.stderr.flush()
        except (OSError, ValueError):
            return 1
    return 1


def run_cli_entrypoint(
    target: Callable[..., Any],
    argv: Any = None,
    *,
    stage: str | None = None,
) -> int:
    """Execute any IQS CLI entrypoint inside a single pre-import diagnostic boundary.

    - Records unhandled exceptions and unrecorded non-zero exits to the rotating local diagnostic
      journal with 100% redacted summaries and tail tracebacks.
    - Preserves original exit codes and stdout machine protocols without leaking raw secrets.
    """
    active = getattr(_BOOTSTRAP_STATE, "active", False)
    if active:
        outcome = target() if argv is None else target(argv)
        return outcome if isinstance(outcome, int) else 0

    _BOOTSTRAP_STATE.active = True
    mod = getattr(target, "__module__", "") or "iqs_scan"
    name = getattr(target, "__name__", "main")
    stage_label = stage or f"cli.{mod}.{name}"
    try:
        with operation_scope():
            with track_failure_recording() as tracker:
                try:
                    outcome = target() if argv is None else target(argv)
                    exit_code = outcome if isinstance(outcome, int) and not isinstance(outcome, bool) else 0
                    if exit_code != 0 and not tracker["recorded"]:
                        record_operation_failure(
                            None,
                            stage_label,
                            code="cli_exit_nonzero",
                            refusal=True,
                        )
                    return exit_code
                except KeyboardInterrupt:
                    return 130
                except SystemExit as exc:
                    exit_code = _exit_code_from_system_exit(exc)
                    if exit_code != 0 and not tracker["recorded"]:
                        record_operation_failure(
                            exc,
                            stage_label,
                            code="cli_exit_nonzero",
                            refusal=True,
                        )
                    return exit_code
                except Exception as exc:
                    record_operation_failure(
                        exc,
                        stage_label,
                        code="cli_unhandled_exception",
                    )
                    return emit_redacted_traceback()
    finally:
        _BOOTSTRAP_STATE.active = False
