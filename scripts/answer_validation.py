"""Compatibility entry for iqs_scan.answers.answer_validation."""
from iqs_scan.answers.api import (
    API_PROTOCOL,
    PUBLIC_API_EXPORTS,
    AnswerSemanticsRejected,
    frozen_answer_semantics,
    original_answer_resources,
    project_original_semantic_resources,
)

__all__ = [
    "API_PROTOCOL",
    "PUBLIC_API_EXPORTS",
    "AnswerSemanticsRejected",
    "frozen_answer_semantics",
    "original_answer_resources",
    "project_original_semantic_resources",
]
