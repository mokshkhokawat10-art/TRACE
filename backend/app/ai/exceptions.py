"""AI-layer errors. Each has a stable ``code`` and HTTP status, like every other ``TraceError``.

Messages are TRACE's own wording. Provider error text, request bodies, prompts and credentials
are never copied into them, so an error response cannot leak a key or repository content.
"""

from __future__ import annotations

from typing import Any

from app.core.exceptions import TraceError


class AIError(TraceError):
    """Base class: the AI layer could not produce an answer."""

    code = "ai_error"
    status_code = 502


class AINotConfiguredError(AIError):
    """No AI provider is configured (or it cannot be created): only the non-AI endpoints work."""

    code = "ai_not_configured"
    status_code = 503


class AICredentialsMissingError(AIError):
    """A provider is configured but no API key or credentials were found."""

    code = "ai_credentials_missing"
    status_code = 503


class AIAuthenticationError(AIError):
    """The provider rejected the credentials (invalid key, or not allowed to use the model)."""

    code = "ai_authentication_failed"
    status_code = 502


class AIRateLimitError(AIError):
    code = "ai_rate_limited"
    status_code = 429

    def __init__(self, message: str, retry_after: float | None = None) -> None:
        details: list[dict[str, Any]] | None = [{"retry_after_seconds": retry_after}] if retry_after else None
        super().__init__(message, details)
        self.retry_after = retry_after


class AITimeoutError(AIError):
    code = "ai_timeout"
    status_code = 504


class AIProviderUnavailableError(AIError):
    """The provider could not be reached, is overloaded, or returned a server error."""

    code = "ai_provider_unavailable"
    status_code = 503


class AIProviderError(AIError):
    """The provider rejected the request for another reason (unknown model, bad request...)."""

    code = "ai_provider_error"
    status_code = 502


class AIContextTooLargeError(AIError):
    code = "ai_context_too_large"
    status_code = 413


class AIRefusalError(AIError):
    """The model declined to answer (a safety refusal)."""

    code = "ai_refused"
    status_code = 422


class AIMalformedResponseError(AIError):
    """The model's output was not the JSON TRACE asked for, or was cut off."""

    code = "ai_malformed_response"
    status_code = 502


class AIInvalidPlanError(AIError):
    """Every query operation the model planned was rejected; ``details`` says why."""

    code = "ai_invalid_plan"
    status_code = 502
