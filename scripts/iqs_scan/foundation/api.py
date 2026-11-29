"""Public Python operations owned by the foundation capability."""

from .canonical_json import canonical_bytes, digest as module_digest, unique_json_object

from .feedback_io import (
    FEEDBACK_ATTEMPT_ENV,
    FEEDBACK_OUT_ENV,
    FEEDBACK_RUN_ENV,
    FEEDBACK_SCHEMA,
    append_feedback,
    diagnose_feedback,
    feedback_path,
)
from ._schema_resources import read_schema_json as read_bundled_schema
from .json_io import physical_path, replace_after_readers_close
from .file_lock import ControlBusyError, control_lock
from .process_logs import read_process_log, redact_diagnostic_text, redacted_output_lines, register_process_log
from .runtime_feedback import (
    RuntimeArgumentParser,
    child_feedback_environment,
    exception_diagnostic,
    operation_scope,
    operation_state_root,
    own_child_operation_scope,
    read_operation_failure,
    read_owned_operation_failure,
    read_run_trace,
    read_runs_failure,
    record_operation_failure,
    record_operation_checkpoint,
    run_diagnostic_command,
)
from .work_contract import API_PROTOCOL as WORK_CONTRACT_PROTOCOL
from .work_contract import freshness_status, parse_utc, ttl_valid_until


def __getattr__(name):
    # Diagnostics must still work when a registry, schema file or optional
    # schema dependency is the part of the installation that failed.
    if name not in __all__:
        raise AttributeError(name)
    from . import _domain_exports
    value = getattr(_domain_exports, name)
    globals()[name] = value
    return value


def __dir__():
    return sorted(set(globals()) | set(__all__))


API_PROTOCOL = "iqs.foundation-api/1.0.0"

__all__ = (
    "API_PROTOCOL",
    "WORK_CONTRACT_PROTOCOL",
    "ControlBusyError",
    "control_lock",
    "FEEDBACK_ATTEMPT_ENV",
    "FEEDBACK_OUT_ENV",
    "FEEDBACK_RUN_ENV",
    "FEEDBACK_SCHEMA",
    "RuntimeArgumentParser",
    "read_bundled_schema",
    "child_feedback_environment",
    "JsonSchemaValidationError",
    "ROUTE_SCHEMA",
    "append_feedback",
    "diagnose_feedback",
    "feedback_path",
    "redact_diagnostic_text",
    "redacted_output_lines",
    "exception_diagnostic",
    "read_process_log",
    "register_process_log",
    "operation_scope",
    "operation_state_root",
    "own_child_operation_scope",
    "read_operation_failure",
    "read_owned_operation_failure",
    "read_run_trace",
    "read_runs_failure",
    "record_operation_failure",
    "record_operation_checkpoint",
    "run_diagnostic_command",
    "build_search_receipt",
    "canonical_bytes",
    "core_construct_ids",
    "exchange_sha256",
    "freshness_status",
    "identity_cli_request_schema",
    "identity_schema_for_wire_profile",
    "independent_support",
    "metric_coordinate",
    "module_digest",
    "observation_schema_for",
    "parse_utc",
    "ttl_valid_until",
    "parse_version",
    "profile_descriptor",
    "question_definition_sha256",
    "read_json",
    "physical_path",
    "replace_after_readers_close",
    "seal_release",
    "seal_route_decision",
    "search_receipt_sha256",
    "search_receipt_utc_now",
    "unique_json_object",
    "validate_analysis_subject",
    "validate_entity",
    "validate_metric_coordinates",
    "validate_module",
    "validate_package_integrity",
    "validate_parsed_answer",
    "validate_profile_descriptor",
    "validate_registry",
    "validate_release",
    "validate_route_decision",
    "validate_schema",
    "validate_search_receipt",
    "validate_upgrade",
    "validate_work_item",
    "write_json",
)
