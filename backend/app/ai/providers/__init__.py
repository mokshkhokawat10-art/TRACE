"""LLM providers. ``create_provider`` turns ``TRACE_AI_*`` settings into one.

To add a vendor: implement ``LLMProvider`` (``generate`` raising ``app.ai.exceptions`` errors,
optionally ``stream`` and ``health_check``), register a factory in ``PROVIDERS`` and add its name
to ``AIProviderName`` in ``app.core.config``. Nothing else in TRACE knows which vendor is used.
"""

from __future__ import annotations

from collections.abc import Callable

from app.ai.exceptions import AINotConfiguredError
from app.ai.providers.base import (
    ChatMessage,
    GenerationRequest,
    GenerationResult,
    LLMProvider,
    ProviderHealth,
    TokenUsage,
)
from app.ai.providers.mock import MockLLMProvider
from app.core.config import AISettings


def _anthropic(settings: AISettings) -> LLMProvider:
    from app.ai.providers.anthropic import AnthropicProvider  # imports the SDK only when it is used

    return AnthropicProvider(settings)


def _mock(settings: AISettings) -> LLMProvider:
    return MockLLMProvider(model=settings.model or "trace-mock-1")


PROVIDERS: dict[str, Callable[[AISettings], LLMProvider]] = {"anthropic": _anthropic, "mock": _mock}


def create_provider(settings: AISettings) -> LLMProvider:
    """The configured provider. Raises ``AINotConfiguredError`` when there is none."""
    if settings.provider is None:
        raise AINotConfiguredError(
            "No AI provider is configured. Set TRACE_AI_PROVIDER (for example 'anthropic' with an API key, or "
            "'mock' for the offline test provider). Every non-AI endpoint works without one."
        )
    factory = PROVIDERS.get(settings.provider)
    if factory is None:
        raise AINotConfiguredError(f"Unknown AI provider {settings.provider!r}.")
    return factory(settings)


__all__ = [
    "PROVIDERS", "ChatMessage", "GenerationRequest", "GenerationResult", "LLMProvider", "MockLLMProvider",
    "ProviderHealth", "TokenUsage", "create_provider",
]
