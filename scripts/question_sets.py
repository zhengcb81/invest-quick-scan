"""Published file command and documented legacy question operations."""

from iqs_scan.questions.question_sets import (
    ANSWER_RULE,
    API_PROTOCOL,
    PUBLIC_API_EXPORTS,
    applied_contexts,
    basic_questions,
    compose,
    compose_from_route,
    load_library,
    main,
    metric_mapping,
    normalize,
    summarize,
    validate_manifest_metric_contract,
)

__all__ = (
    "ANSWER_RULE",
    "API_PROTOCOL",
    "PUBLIC_API_EXPORTS",
    "applied_contexts",
    "basic_questions",
    "compose",
    "compose_from_route",
    "load_library",
    "main",
    "metric_mapping",
    "normalize",
    "summarize",
    "validate_manifest_metric_contract",
)

if __name__ == "__main__":
    main()
