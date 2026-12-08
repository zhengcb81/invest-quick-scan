"""Domain-facing foundation operations whose schemas load only on use."""

from .analysis_subject_contract import validate_analysis_subject
from .contract_validation import (
    JsonSchemaValidationError,
    validate_parsed_answer,
    validate_work_item,
)
from .exchange_contract import (
    canonical_sha256 as exchange_sha256,
)
from .exchange_contract import (
    independent_support,
    validate_package_integrity,
)
from .identity_contract import (
    identity_cli_request_schema,
    identity_schema_for_wire_profile,
    validate_entity,
)
from .json_io import (
    read_json,
    write_json,
)
from .metric_coordinates import (
    metric_coordinate,
    validate_metric_coordinates,
)
from .module_contract import (
    ROUTE_SCHEMA,
    core_construct_ids,
    parse_version,
    question_definition_sha256,
    seal_release,
    seal_route_decision,
    validate_module,
    validate_registry,
    validate_release,
    validate_route_decision,
    validate_schema,
    validate_upgrade,
)
from .observation_profiles import (
    profile_descriptor,
    validate_profile_descriptor,
)
from .observation_profiles import (
    schema_for as observation_schema_for,
)
from .search_receipt import (
    canonical_sha256 as search_receipt_sha256,
)
from .search_receipt import (
    from_response as build_search_receipt,
)
from .search_receipt import (
    utc_now as search_receipt_utc_now,
)
from .search_receipt import (
    validate as validate_search_receipt,
)

__all__ = (
    "JsonSchemaValidationError",
    "ROUTE_SCHEMA",
    "build_search_receipt",
    "core_construct_ids",
    "exchange_sha256",
    "identity_cli_request_schema",
    "identity_schema_for_wire_profile",
    "independent_support",
    "metric_coordinate",
    "observation_schema_for",
    "parse_version",
    "profile_descriptor",
    "question_definition_sha256",
    "read_json",
    "seal_release",
    "seal_route_decision",
    "search_receipt_sha256",
    "search_receipt_utc_now",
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
