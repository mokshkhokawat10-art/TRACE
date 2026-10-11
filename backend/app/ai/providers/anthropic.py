"""Anthropic (Claude) provider, through the official ``anthropic`` Python SDK.

* Credentials: ``TRACE_AI_API_KEY`` if set; otherwise the SDK's own resolution
  (``ANTHROPIC_API_KEY``, ``ANTHROPIC_AUTH_TOKEN``, or an ``ant auth login`` profile). The key is
  handed to the SDK client and never logged or returned.
* Output: when TRACE asks for JSON, the request uses structured outputs
  (``output_config.format``) unless ``TRACE_AI_STRUCTURED_OUTPUT`` is off, and TRACE still
  validates the JSON itself.
* Sampling: current Claude models (Opus 5.x, Sonnet 5.x, Fable, Opus 4.7/4.8) fix sampling
  server-side and reject ``temperature``, so it is only sent to the older models known to accept
  it. The SDK's typed ``create`` has no ``temperature`` argument, so it travels in ``extra_body``.
* Thinking: not configured. Current models think adaptively by default; ``TRACE_AI_EFFORT`` sets
  ``output_config.effort`` (Opus 5.5 defaults to ``medium``).
* Refusals: with ``TRACE_AI_REFUSAL_FALLBACK`` (default on) and a model that supports it, the API
  retries a safety-declined request on Anthropic's recommended fallback model
  (``fallbacks: "default"``). A refusal that remains is ``ai_refused``.
* Errors: SDK exceptions become ``app.ai.exceptions`` errors with TRACE's own messages; the SDK's
  message text is not passed on.

The SDK is imported when the provider is created, so TRACE runs without it when AI is off.
"""

from __future__ import annotations

import logging
from typing import Any

from app.ai.exceptions import (
    AIAuthenticationError,
    AIContextTooLargeError,
    AICredentialsMissingError,
    AIError,
    AIMalformedResponseError,
    AINotConfiguredError,
    AIProviderError,
    AIProviderUnavailableError,
    AIRateLimitError,
    AIRefusalError,
    AITimeoutError,
)
from app.ai.providers.base import GenerationRequest, GenerationResult, LLMProvider, ProviderHealth, TokenUsage
from app.core.config import AISettings
from app.core.logging import get_logger, log_event

logger = get_logger("ai.anthropic")

DEFAULT_MODEL = "claude-opus-5-5"
FALLBACK_BETA = "server-side-fallback-2026-07-01"
# Older models that still accept sampling parameters. Every newer model (Opus 4.7+, Sonnet 5+,
# Fable, Mythos) rejects them, and a model TRACE does not know is assumed to reject them too.
_SAMPLING_PREFIXES = (
    "claude-3", "claude-haiku-4", "claude-sonnet-4", "claude-opus-4-0", "claude-opus-4-1", "claude-opus-4-2025",
    "claude-opus-4-5", "claude-opus-4-6",
)
# Models that accept server-side refusal fallbacks (``fallbacks: "default"``).
_FALLBACK_MODELS = frozenset({"claude-fable-5-1", "claude-opus-5-5", "claude-opus-5", "claude-sonnet-5-5"})


class AnthropicProvider(LLMProvider):
    name = "anthropic"

    def __init__(self, settings: AISettings, client: Any | None = None) -> None:
        try:
            import anthropic
        except ImportError:
            raise AINotConfiguredError(
                "TRACE_AI_PROVIDER is 'anthropic' but the 'anthropic' package is not installed "
                "(pip install -r requirements.txt)."
            ) from None
        self._sdk = anthropic
        self.model = settings.model or DEFAULT_MODEL
        api_key = settings.api_key.get_secret_value() if settings.api_key is not None else None
        self._credentials = "TRACE_AI_API_KEY" if api_key else "anthropic_sdk_default"
        self._client = client if client is not None else anthropic.Anthropic(
            api_key=api_key, timeout=settings.request_timeout, max_retries=settings.max_retries,
        )
        self._effort = settings.effort
        self._temperature_applied = self.model.startswith(_SAMPLING_PREFIXES)
        self._fallback = settings.refusal_fallback and self.model in _FALLBACK_MODELS
        self._structured = settings.structured_output

    def generate(self, request: GenerationRequest) -> GenerationResult:
        params: dict[str, Any] = {
            "model": self.model,
            "max_tokens": request.max_output_tokens,
            # The system prompt is static per prompt version, so it can be served from the prompt cache.
            "system": [{"type": "text", "text": request.system, "cache_control": {"type": "ephemeral"}}],
            "messages": [{"role": message.role, "content": message.content} for message in request.messages],
        }
        output_config: dict[str, Any] = {}
        if request.json_schema is not None and self._structured:
            output_config["format"] = {"type": "json_schema", "schema": request.json_schema}
        if self._effort is not None:
            output_config["effort"] = self._effort
        if output_config:
            params["output_config"] = output_config
        if self._temperature_applied:
            params["extra_body"] = {"temperature": request.temperature}

        try:
            if self._fallback:
                response = self._client.beta.messages.create(**params, betas=[FALLBACK_BETA], fallbacks="default")
            else:
                response = self._client.messages.create(**params)
        except Exception as exc:  # every SDK error is translated; nothing else is expected here
            raise self._translate(exc) from None

        if response.stop_reason == "refusal":
            details = getattr(response, "stop_details", None)
            category = getattr(details, "category", None) if details is not None else None
            raise AIRefusalError("The model declined to answer this question"
                                 + (f" (refusal category: {category})." if category else "."))
        # Thinking blocks and fallback markers are skipped. A non-streaming response leaves out the
        # partial output of a model that declined, so the text blocks are the served answer.
        text = "".join(block.text for block in response.content if getattr(block, "type", None) == "text")
        if response.stop_reason == "max_tokens":
            raise AIMalformedResponseError(
                "The model's output was cut off at the output token limit (TRACE_AI_MAX_OUTPUT_TOKENS)."
            )
        return GenerationResult(
            text=text,
            model=str(getattr(response, "model", None) or self.model),
            stop_reason=response.stop_reason,
            usage=_usage(getattr(response, "usage", None)),
        )

    def health_check(self, live: bool = False) -> ProviderHealth:
        details = self.describe()
        if not live:
            return ProviderHealth(available=True, provider=self.name, model=self.model, details=details)
        try:
            self._client.models.retrieve(self.model)  # metadata only: no tokens are generated
        except Exception as exc:
            error = self._translate(exc)
            return ProviderHealth(available=False, provider=self.name, model=self.model, reason=error.message,
                                  checked_live=True, details={**details, "error_code": error.code})
        return ProviderHealth(available=True, provider=self.name, model=self.model, checked_live=True, details=details)

    def describe(self) -> dict[str, Any]:
        return {
            "credentials": self._credentials,  # where the key comes from, never the key
            "temperature_applied": self._temperature_applied,
            "refusal_fallback": self._fallback,
            "structured_output": self._structured,
            "effort": self._effort,
        }

    def _translate(self, exc: Exception) -> AIError:
        """Map an SDK exception to a TRACE error. Most specific first; the SDK's message is not reused."""
        sdk = self._sdk
        log_event(logger, logging.WARNING, "ai_provider_error", provider=self.name, model=self.model,
                  error_type=type(exc).__name__, status_code=getattr(exc, "status_code", None))
        # With no key, token or profile at all, the SDK raises a plain TypeError at request time.
        if isinstance(exc, sdk.CredentialsError) or (
            isinstance(exc, TypeError) and "resolve authentication" in str(exc)
        ):
            return AICredentialsMissingError(
                "No credentials for the Anthropic provider: set TRACE_AI_API_KEY (or ANTHROPIC_API_KEY, or log in "
                "with `ant auth login`)."
            )
        if isinstance(exc, (sdk.AuthenticationError, sdk.PermissionDeniedError)):
            return AIAuthenticationError("The AI provider rejected the configured credentials.")
        if isinstance(exc, sdk.RateLimitError):
            return AIRateLimitError("The AI provider's rate limit was reached; try again later.",
                                    retry_after=_retry_after(exc))
        if isinstance(exc, sdk.APITimeoutError):  # a subclass of APIConnectionError: check it first
            return AITimeoutError("The AI provider did not respond within TRACE_AI_REQUEST_TIMEOUT.")
        if isinstance(exc, sdk.APIConnectionError):
            return AIProviderUnavailableError("The AI provider could not be reached.")
        if isinstance(exc, sdk.RequestTooLargeError):
            return AIContextTooLargeError("The request was too large for the AI provider.")
        if isinstance(exc, sdk.NotFoundError):
            return AIProviderError(f"The AI provider does not know the model {self.model!r} (TRACE_AI_MODEL).")
        if isinstance(exc, sdk.BadRequestError):
            if "too long" in str(getattr(exc, "message", "")).lower():
                return AIContextTooLargeError("The context exceeded the model's context window; "
                                              "lower TRACE_AI_MAX_CONTEXT_CHARS.")
            return AIProviderError("The AI provider rejected the request as invalid.")
        if isinstance(exc, sdk.APIStatusError):
            if getattr(exc, "status_code", 0) >= 500:
                return AIProviderUnavailableError("The AI provider is unavailable or overloaded; try again later.")
            return AIProviderError("The AI provider rejected the request.")
        return AIProviderError("The AI provider failed to process the request.")


def _usage(usage: Any) -> TokenUsage:
    """Token usage. With a refusal fallback, ``usage.iterations`` has every attempt; the top level only the last."""
    if usage is None:
        return TokenUsage()
    fields = ("input_tokens", "output_tokens", "cache_read_input_tokens", "cache_creation_input_tokens")
    iterations = getattr(usage, "iterations", None) or []
    if len(iterations) > 1:
        return TokenUsage(**{
            name: sum(getattr(entry, name, None) or 0 for entry in iterations) for name in fields
        })
    return TokenUsage(**{name: getattr(usage, name, None) for name in fields})


def _retry_after(exc: Exception) -> float | None:
    response = getattr(exc, "response", None)
    raw = response.headers.get("retry-after") if response is not None else None
    try:
        return float(raw) if raw is not None else None
    except ValueError:
        return None
