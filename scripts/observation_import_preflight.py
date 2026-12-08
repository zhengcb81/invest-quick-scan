"""Legacy IQS file entry for the declared acceptance capability."""

__all__ = ["main"]


if __name__ == "__main__":
    from iqs_scan.foundation.cli_bootstrap import (
        emit_redacted_traceback,
        run_cli_entrypoint,
    )
    from iqs_scan.foundation.runtime_feedback import record_operation_failure

    try:
        from iqs_scan.acceptance.observation_import_preflight import main as _entry
    except Exception as _import_error:
        record_operation_failure(_import_error, "iqs.observation_import_preflight.import", code="cli_import_failed")
        raise SystemExit(emit_redacted_traceback()) from _import_error
    raise SystemExit(run_cli_entrypoint(_entry, stage="iqs.observation_import_preflight"))
else:
    from iqs_scan.acceptance.observation_import_preflight import main
