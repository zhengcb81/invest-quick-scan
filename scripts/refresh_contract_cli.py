"""Legacy IQS entry for the versioned query capability."""

__all__ = ["main"]


if __name__ == "__main__":
    from iqs_scan.foundation.cli_bootstrap import (
        emit_redacted_traceback,
        run_cli_entrypoint,
    )
    from iqs_scan.foundation.runtime_feedback import record_operation_failure
    from iqs_scan.query._contract_arguments import parse_refresh_args

    _parsed_args = parse_refresh_args()
    try:
        from iqs_scan.query.refresh_contract_cli import execute as _execute
    except Exception as _import_error:
        record_operation_failure(_import_error, "iqs.refresh.import", code="cli_import_failed")
        raise SystemExit(emit_redacted_traceback()) from _import_error
    raise SystemExit(run_cli_entrypoint(_execute, _parsed_args, stage="iqs.refresh"))
else:
    from iqs_scan.query.refresh_contract_cli import main
