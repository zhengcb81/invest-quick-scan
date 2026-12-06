"""Public compatibility entry for iqs_scan.answers.standard_answers."""

from iqs_scan.answers.standard_answers import (
    ANSWER_VALIDATION_API_PROTOCOL,
    PUBLIC_API_EXPORTS,
    ROOT,
    build_observations,
    compare,
    compose_facts,
    digest,
    main,
    metric_coordinate,
    observation_metadata,
    period_shape,
    question_field_id,
    read_resource,
    select_facts,
    standard_prompt,
    validate_content,
    validate_fact_library,
    validate_metric_coordinates,
    validate_observation,
    validate_visible_channels,
    validator,
    visible_answer_schema,
)

__all__ = [
    "ANSWER_VALIDATION_API_PROTOCOL",
    "PUBLIC_API_EXPORTS",
    "ROOT",
    "build_observations",
    "compare",
    "compose_facts",
    "digest",
    "main",
    "metric_coordinate",
    "observation_metadata",
    "period_shape",
    "question_field_id",
    "read_resource",
    "select_facts",
    "standard_prompt",
    "validate_content",
    "validate_fact_library",
    "validate_metric_coordinates",
    "validate_observation",
    "validate_visible_channels",
    "validator",
    "visible_answer_schema",
]

if __name__ == "__main__":
    from iqs_scan.foundation.cli_bootstrap import run_cli_entrypoint

    raise SystemExit(run_cli_entrypoint(main, stage="iqs.standard_answers"))
