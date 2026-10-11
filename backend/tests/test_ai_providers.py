"""Phase 5: AI configuration and the provider abstraction (Anthropic through a fake SDK client, and the mock).

No test here contacts a provider: the Anthropic provider gets a fake client, and its error handling
is tested with the SDK's own exception classes.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any

import anthropic
import httpx2
import pytest
from pydantic import ValidationError

from ai_support import ANTHROPIC_TEST_KEY
from app.ai import exceptions as errors
from app.ai.providers import PROVIDERS, MockLLMProvider, create_provider
from app.ai.providers.anthropic import FALLBACK_BETA, AnthropicProvider
from app.ai.providers.base import ChatMessage, GenerationRequest, LLMProvider
from app.core.config import AISettings, Settings

# -- configuration -------------------------------------------------------------------------------


def test_ai_is_off_by_default() -> None:
    settings = Settings.from_env({})
    assert settings.ai.provider is None
    with pytest.raises(errors.AINotConfiguredError) as raised:
        create_provider(settings.ai)
    assert raised.value.code == "ai_not_configured"
    assert raised.value.status_code == 503


@pytest.mark.parametrize("value", ["", "none", "off", "disabled", "  "])
def test_provider_can_be_switched_off(value: str) -> None:
    assert AISettings.from_env({"TRACE_AI_PROVIDER": value}).provider is None


def test_ai_settings_from_environment() -> None:
    ai = AISettings.from_env({
        "TRACE_AI_PROVIDER": "Anthropic", "TRACE_AI_MODEL": "claude-opus-5-5", "TRACE_AI_API_KEY": ANTHROPIC_TEST_KEY,
        "TRACE_AI_TEMPERATURE": "0.1", "TRACE_AI_MAX_OUTPUT_TOKENS": "8000", "TRACE_AI_REQUEST_TIMEOUT": "30",
        "TRACE_AI_EFFORT": "HIGH", "TRACE_AI_MAX_CONTEXT_CHARS": "20000", "TRACE_AI_MAX_REASONING_ROUNDS": "2",
        "TRACE_AI_MAX_OPERATIONS": "4", "TRACE_AI_STRUCTURED_OUTPUT": "false",
    })
    assert ai.provider == "anthropic"
    assert ai.model == "claude-opus-5-5"
    assert ai.temperature == 0.1 and ai.max_output_tokens == 8000 and ai.request_timeout == 30
    assert ai.effort == "high" and ai.max_context_chars == 20_000
    assert ai.max_reasoning_rounds == 2 and ai.max_operations == 4 and ai.structured_output is False
    assert ai.api_key is not None and ai.api_key.get_secret_value() == ANTHROPIC_TEST_KEY


def test_defaults_are_conservative() -> None:
    ai = AISettings()
    assert ai.temperature == 0.0  # factual answers
    assert ai.max_reasoning_rounds == 3
    assert ai.max_operations == 8
    assert ai.max_context_chars == 60_000
    assert ai.max_output_tokens == 16_000


@pytest.mark.parametrize(("name", "value"), [
    ("TRACE_AI_PROVIDER", "openai-compatible-shim"), ("TRACE_AI_TEMPERATURE", "1.5"),
    ("TRACE_AI_MAX_REASONING_ROUNDS", "50"), ("TRACE_AI_MAX_OPERATIONS", "0"), ("TRACE_AI_REQUEST_TIMEOUT", "-1"),
    ("TRACE_AI_MAX_CONTEXT_CHARS", "10"), ("TRACE_AI_EFFORT", "extreme"), ("TRACE_AI_MODEL", "claude opus"),
])
def test_invalid_ai_settings_are_rejected(name: str, value: str) -> None:
    with pytest.raises(ValidationError):
        AISettings.from_env({"TRACE_AI_PROVIDER": "mock", name: value})


def test_api_key_never_appears_in_settings_output() -> None:
    settings = Settings.from_env({"TRACE_AI_PROVIDER": "anthropic", "TRACE_AI_API_KEY": ANTHROPIC_TEST_KEY})
    for text in (repr(settings), str(settings), settings.model_dump_json(), json.dumps(settings.model_dump(mode="json"))):
        assert ANTHROPIC_TEST_KEY not in text


def test_every_registered_provider_implements_the_interface() -> None:
    assert set(PROVIDERS) == {"anthropic", "mock"}
    assert issubclass(AnthropicProvider, LLMProvider) and issubclass(MockLLMProvider, LLMProvider)
    mock = create_provider(AISettings(provider="mock"))
    assert isinstance(mock, MockLLMProvider) and mock.name == "mock"


# -- Anthropic provider (fake client) -----------------------------------------------------------


class FakeMessages:
    def __init__(self, outcome: Any) -> None:
        self.outcome = outcome
        self.calls: list[dict[str, Any]] = []

    def create(self, **params: Any) -> Any:
        self.calls.append(params)
        if isinstance(self.outcome, Exception):
            raise self.outcome
        return self.outcome


class FakeClient:
    def __init__(self, outcome: Any) -> None:
        self.messages = FakeMessages(outcome)
        self.beta = SimpleNamespace(messages=FakeMessages(outcome))
        self.models = SimpleNamespace(retrieve=self._retrieve)
        self.retrieved: list[str] = []
        self.retrieve_error: Exception | None = None

    def _retrieve(self, model: str) -> Any:
        self.retrieved.append(model)
        if self.retrieve_error is not None:
            raise self.retrieve_error
        return SimpleNamespace(id=model)


def response(text: str = '{"ok": true}', stop_reason: str = "end_turn", model: str = "claude-opus-5-5",
             **usage: Any) -> SimpleNamespace:
    return SimpleNamespace(
        content=[SimpleNamespace(type="thinking", thinking=""), SimpleNamespace(type="text", text=text)],
        stop_reason=stop_reason, stop_details=None, model=model,
        usage=SimpleNamespace(input_tokens=usage.get("input_tokens", 100), output_tokens=usage.get("output_tokens", 20),
                              cache_read_input_tokens=0, cache_creation_input_tokens=0,
                              iterations=usage.get("iterations")),
    )


def request(schema: dict[str, Any] | None = None, temperature: float = 0.0) -> GenerationRequest:
    return GenerationRequest(purpose="plan", system="SYSTEM", messages=[ChatMessage(role="user", content="hi")],
                             max_output_tokens=1_000, temperature=temperature, json_schema=schema)


def provider(outcome: Any, **settings: Any) -> tuple[AnthropicProvider, FakeClient]:
    client = FakeClient(outcome)
    values = {"provider": "anthropic", "api_key": ANTHROPIC_TEST_KEY, **settings}
    return AnthropicProvider(AISettings(**values), client=client), client


def test_default_model_uses_refusal_fallbacks_structured_output_and_no_sampling() -> None:
    llm, client = provider(response())
    result = llm.generate(request({"type": "object"}))
    assert llm.model == "claude-opus-5-5"
    params = client.beta.messages.calls[0]
    assert client.messages.calls == []  # the beta endpoint carries the fallback
    assert params["model"] == "claude-opus-5-5"
    assert params["betas"] == [FALLBACK_BETA] and params["fallbacks"] == "default"
    assert params["max_tokens"] == 1_000
    assert params["system"] == [{"type": "text", "text": "SYSTEM", "cache_control": {"type": "ephemeral"}}]
    assert params["output_config"] == {"format": {"type": "json_schema", "schema": {"type": "object"}}}
    assert "extra_body" not in params and "temperature" not in params  # Opus 5.5 rejects sampling parameters
    assert "thinking" not in params and "tools" not in params
    assert result.text == '{"ok": true}'  # thinking blocks are skipped
    assert result.usage.input_tokens == 100 and result.usage.output_tokens == 20


def test_older_models_get_temperature_and_no_fallback() -> None:
    llm, client = provider(response(), model="claude-haiku-4-5", refusal_fallback=False)
    llm.generate(request(temperature=0.2))  # the engine fills the request from TRACE_AI_TEMPERATURE
    params = client.messages.calls[0]
    assert params["extra_body"] == {"temperature": 0.2}
    assert "fallbacks" not in params and "output_config" not in params


@pytest.mark.parametrize("model", ["claude-fable-5-1", "claude-sonnet-5-5", "claude-opus-4-8", "claude-opus-6"])
def test_temperature_is_never_sent_to_models_that_reject_it(model: str) -> None:
    llm, client = provider(response(), model=model)
    llm.generate(request())
    calls = client.beta.messages.calls or client.messages.calls
    assert "extra_body" not in calls[0]


def test_effort_and_structured_output_switch() -> None:
    llm, client = provider(response(), effort="high", structured_output=False)
    llm.generate(request({"type": "object"}))
    assert client.beta.messages.calls[0]["output_config"] == {"effort": "high"}


def test_refusal_is_a_structured_error() -> None:
    refused = response(text="", stop_reason="refusal")
    refused.stop_details = SimpleNamespace(category="cyber", explanation=None)
    llm, _ = provider(refused)
    with pytest.raises(errors.AIRefusalError) as raised:
        llm.generate(request())
    assert raised.value.code == "ai_refused" and "cyber" in raised.value.message


def test_cut_off_output_is_malformed() -> None:
    llm, _ = provider(response(text='{"intent": "x", "operations": [', stop_reason="max_tokens"))
    with pytest.raises(errors.AIMalformedResponseError):
        llm.generate(request())


def test_usage_adds_up_fallback_attempts() -> None:
    attempts = [SimpleNamespace(input_tokens=50, output_tokens=0, cache_read_input_tokens=0, cache_creation_input_tokens=0),
                SimpleNamespace(input_tokens=60, output_tokens=30, cache_read_input_tokens=0, cache_creation_input_tokens=0)]
    llm, _ = provider(response(model="claude-opus-4-8", iterations=attempts))
    result = llm.generate(request())
    assert result.model == "claude-opus-4-8"  # the model that served the answer
    assert result.usage.input_tokens == 110 and result.usage.output_tokens == 30


_REQUEST = httpx2.Request("POST", "https://api.anthropic.com/v1/messages")


def _status(cls: type[anthropic.APIStatusError], code: int, message: str = "error", **headers: str) -> Exception:
    return cls(message, response=httpx2.Response(code, request=_REQUEST, headers=headers), body=None)


@pytest.mark.parametrize(("exc", "expected", "status"), [
    (_status(anthropic.AuthenticationError, 401), errors.AIAuthenticationError, 502),
    (_status(anthropic.PermissionDeniedError, 403), errors.AIAuthenticationError, 502),
    (_status(anthropic.RateLimitError, 429), errors.AIRateLimitError, 429),
    (anthropic.APITimeoutError(request=_REQUEST), errors.AITimeoutError, 504),
    (anthropic.APIConnectionError(request=_REQUEST), errors.AIProviderUnavailableError, 503),
    (_status(anthropic.InternalServerError, 500), errors.AIProviderUnavailableError, 503),
    (_status(anthropic.APIStatusError, 529), errors.AIProviderUnavailableError, 503),
    (_status(anthropic.NotFoundError, 404), errors.AIProviderError, 502),
    (_status(anthropic.RequestTooLargeError, 413), errors.AIContextTooLargeError, 413),
    (_status(anthropic.BadRequestError, 400, "prompt is too long: 1200000 tokens"), errors.AIContextTooLargeError, 413),
    (_status(anthropic.BadRequestError, 400, "invalid request"), errors.AIProviderError, 502),
    (anthropic.CredentialsError("no credentials"), errors.AICredentialsMissingError, 503),
    (TypeError("Could not resolve authentication method. Expected one of api_key..."),
     errors.AICredentialsMissingError, 503),
    (RuntimeError("something unexpected"), errors.AIProviderError, 502),
])
def test_provider_failures_become_trace_errors(exc: Exception, expected: type[errors.AIError], status: int) -> None:
    llm, _ = provider(exc)
    with pytest.raises(expected) as raised:
        llm.generate(request())
    assert raised.value.status_code == status
    # TRACE's own wording: provider messages, keys and request bodies are not passed on.
    assert ANTHROPIC_TEST_KEY not in raised.value.message and "1200000" not in raised.value.message


def test_rate_limit_keeps_retry_after() -> None:
    llm, _ = provider(_status(anthropic.RateLimitError, 429, **{"retry-after": "7"}))
    with pytest.raises(errors.AIRateLimitError) as raised:
        llm.generate(request())
    assert raised.value.retry_after == 7.0
    assert raised.value.details == [{"retry_after_seconds": 7.0}]


def test_health_check_is_safe_and_live_check_is_optional() -> None:
    llm, client = provider(response())
    health = llm.health_check()
    assert health.available and not health.checked_live and client.retrieved == []
    assert health.details["credentials"] == "TRACE_AI_API_KEY"
    assert ANTHROPIC_TEST_KEY not in health.model_dump_json()

    client.retrieve_error = _status(anthropic.AuthenticationError, 401)
    live = llm.health_check(live=True)
    assert client.retrieved == ["claude-opus-5-5"]  # metadata only, no generation
    assert not live.available and live.checked_live and live.details["error_code"] == "ai_authentication_failed"
    assert ANTHROPIC_TEST_KEY not in live.model_dump_json()


def test_provider_requests_carry_no_tools() -> None:
    """The model gets no tools at all: no shell, no files, no network. It can only return text."""
    assert "tools" not in GenerationRequest.model_fields
    llm, client = provider(response())
    llm.generate(request({"type": "object"}))
    params = client.beta.messages.calls[0]
    assert not {"tools", "tool_choice", "mcp_servers", "container"} & set(params)


# -- mock provider ---------------------------------------------------------------------------------


def test_mock_provider_scripts_responses_failures_and_callables() -> None:
    mock = MockLLMProvider(["first", lambda req: f"echo {req.purpose}", errors.AITimeoutError("slow")])
    assert mock.generate(request()).text == "first"
    assert mock.generate(request()).text == "echo plan"
    with pytest.raises(errors.AITimeoutError):
        mock.generate(request())
    with pytest.raises(errors.AIProviderError):  # the script ran out
        mock.generate(request())
    assert len(mock.requests) == 4


def test_mock_provider_is_offline_and_says_it_is_not_a_model() -> None:
    health = MockLLMProvider().health_check()
    assert health.available and health.provider == "mock" and health.model == "trace-mock-1"
    assert health.details["offline"] is True and "not a language model" in health.details["note"]


def test_mock_streaming_falls_back_to_generate() -> None:
    assert list(MockLLMProvider(["streamed"]).stream(request())) == ["streamed"]
