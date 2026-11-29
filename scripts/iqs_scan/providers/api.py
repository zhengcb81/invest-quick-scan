"""Public Python operations owned by the providers capability."""

from .model_config import (
    credential_presence,
    draft_routes,
    models,
    search as search_providers,
    routes,
)
from .model_invocation import (
    ask_model,
)
from .provider_transport import (
    post_json,
    provider_question_scope,
)

API_PROTOCOL = "iqs.providers-api/1.0.0"

__all__ = (
    "API_PROTOCOL",
    "ask_model",
    "credential_presence",
    "draft_routes",
    "models",
    "post_json",
    "provider_question_scope",
    "routes",
    "search_providers",
)
