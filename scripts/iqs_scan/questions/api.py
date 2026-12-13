"""Public Python operations owned by the questions capability."""

from .frozen_release_projection import (
    create_company_assessment_v2,
    create_execution_profile,
    create_projection,
    create_question_config,
)
from .module_registry import (
    FACT_BANK_RESOURCE,
    load_package,
    observation_ingest_ready,
    resolve_default_routing_package_id,
    validate_fact_bank,
)
from .question_bank import (
    load_manifest as load_bank_manifest,
)
from .question_bank import (
    summarize as summarize_bank,
)
from .question_fingerprints import (
    question_fingerprint,
)
from .question_library import (
    ALWAYS_APPLICABLE_DIAGNOSTICS,
    load_library,
    valid_url,
    validate_profile,
)
from .question_manifest import (
    fact_questions,
    metric_contract_version_for_schema,
    metric_mapping,
    question_field_id,
    select_fact_questions,
    validate_manifest_metric_contract,
)
from .question_prompts import (
    legacy_typed_semantic_rules,
    standard_prompt,
    typed_semantic_rules,
)
from .question_sets import (
    basic_questions,
    compose_from_route,
)
from .question_sets import (
    compose as compose_questions,
)
from .question_sets import (
    load_library as load_active_bank,
)
from .routing import (
    resolve_route_decision,
    validate_route_for_execution,
    validate_route_snapshot,
)

API_PROTOCOL = "iqs.questions-api/1.1.0"

__all__ = (
    "ALWAYS_APPLICABLE_DIAGNOSTICS",
    "API_PROTOCOL",
    "FACT_BANK_RESOURCE",
    "basic_questions",
    "compose_from_route",
    "compose_questions",
    "create_company_assessment_v2",
    "create_execution_profile",
    "create_projection",
    "create_question_config",
    "fact_questions",
    "legacy_typed_semantic_rules",
    "load_active_bank",
    "load_bank_manifest",
    "load_library",
    "load_package",
    "metric_contract_version_for_schema",
    "metric_mapping",
    "observation_ingest_ready",
    "question_field_id",
    "question_fingerprint",
    "resolve_default_routing_package_id",
    "resolve_route_decision",
    "select_fact_questions",
    "standard_prompt",
    "summarize_bank",
    "typed_semantic_rules",
    "validate_profile",
    "valid_url",
    "validate_fact_bank",
    "validate_manifest_metric_contract",
    "validate_route_for_execution",
    "validate_route_snapshot",
)
