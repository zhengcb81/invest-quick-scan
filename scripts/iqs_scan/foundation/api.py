"""Public Python operations owned by the foundation capability."""
from __future__ import annotations

import logging

from ._schema_resources import read_schema_json as read_bundled_schema
from .canonical_json import canonical_bytes, unique_json_object
from .canonical_json import digest as module_digest
from .cli_bootstrap import run_cli_entrypoint
from .feedback_io import (
    FEEDBACK_ATTEMPT_ENV,
    FEEDBACK_OUT_ENV,
    FEEDBACK_RUN_ENV,
    FEEDBACK_SCHEMA,
    append_feedback,
    diagnose_feedback,
    feedback_path,
)
from .file_lock import ControlBusyError, control_lock
from .json_io import (
    DuplicateJsonKeyError,
    atomic_write_bytes,
    atomic_write_json,
    atomic_write_text,
    is_transient_windows_read_sharing_error,
    is_transient_windows_sharing_error,
    loads_strict_json,
    physical_path,
    read_json,
    replace_after_readers_close,
    write_json,
)
from .process_logs import (
    read_process_log,
    redact_diagnostic_text,
    redacted_output_lines,
    register_process_log,
)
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
    record_operation_checkpoint,
    record_operation_failure,
    run_diagnostic_command,
)
from .runtime_log import RotatingJsonlWriter
from .settings import (
    DEFAULT_SETTINGS,
    DEFAULT_WORKBENCH_PORT,
    IQSSettings,
    load_settings,
)
from .work_contract import API_PROTOCOL as WORK_CONTRACT_PROTOCOL
from .work_contract import freshness_status, parse_utc, ttl_valid_until

_LOGGER = logging.getLogger(__name__)
_DOMAIN_EXPORTS_ERROR: Exception | None = None
try:
    from ._domain_exports import (
        ROUTE_SCHEMA,
        JsonSchemaValidationError,
        build_search_receipt,
        core_construct_ids,
        exchange_sha256,
        identity_cli_request_schema,
        identity_schema_for_wire_profile,
        independent_support,
        metric_coordinate,
        observation_schema_for,
        parse_version,
        profile_descriptor,
        question_definition_sha256,
        seal_release,
        seal_route_decision,
        search_receipt_sha256,
        search_receipt_utc_now,
        validate_analysis_subject,
        validate_entity,
        validate_metric_coordinates,
        validate_module,
        validate_package_integrity,
        validate_parsed_answer,
        validate_profile_descriptor,
        validate_registry,
        validate_release,
        validate_route_decision,
        validate_schema,
        validate_search_receipt,
        validate_upgrade,
        validate_work_item,
    )
except (ImportError, OSError, ValueError) as _domain_error:
    # Diagnostics must still work when a registry, schema file or optional
    # schema dependency is the part of the installation that failed.
    _LOGGER.debug("Optional foundation schema exports unavailable at import time", exc_info=True)
    _DOMAIN_EXPORTS_ERROR = _domain_error


def __getattr__(name):
    if name in __all__ and _DOMAIN_EXPORTS_ERROR is not None:
        raise _DOMAIN_EXPORTS_ERROR
    raise AttributeError(name)


def __dir__():
    return sorted(set(globals()) | set(__all__))


API_PROTOCOL = "iqs.foundation-api/1.0.0"

__all__ = (
    "API_PROTOCOL",
    "DEFAULT_SETTINGS",
    "DEFAULT_WORKBENCH_PORT",
    "DuplicateJsonKeyError",
    "IQSSettings",
    "WORK_CONTRACT_PROTOCOL",
    "ControlBusyError",
    "control_lock",
    "atomic_write_bytes",
    "atomic_write_json",
    "atomic_write_text",
    "is_transient_windows_read_sharing_error",
    "is_transient_windows_sharing_error",
    "load_settings",
    "loads_strict_json",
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
    "RotatingJsonlWriter",
    "run_cli_entrypoint",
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
