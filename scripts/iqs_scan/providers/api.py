"""Public Python operations owned by the providers capability."""

from .model_config import (
    classify_failover_error,
    credential_presence,
    draft_routes,
    load_model_routing,
    load_zero_cost_models,
    models,
    resolve_runtime_controls,
    routes,
)
from .model_config import (
    search as search_providers,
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
    "classify_failover_error",
    "credential_presence",
    "draft_routes",
    "load_model_routing",
    "load_zero_cost_models",
    "models",
    "post_json",
    "provider_question_scope",
    "resolve_runtime_controls",
    "routes",
    "search_providers",
)
