"""Public Python operations owned by the execution capability."""

from ..providers.api import credential_presence

API_PROTOCOL = "iqs.execution-api/1.0.0"


def provider_credential_presence(config_path):
    """Inspect the configured draft-scan providers without starting an operation."""
    return credential_presence(config_path)


__all__ = (
    "API_PROTOCOL",
    "provider_credential_presence",
)
