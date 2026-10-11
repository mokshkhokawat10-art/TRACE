"""Application settings.

Settings are read from ``TRACE_*`` environment variables. Pydantic validates
them, so a bad value fails fast at startup instead of in the middle of an analysis.
"""

from __future__ import annotations

import os
from collections.abc import Mapping
from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, SecretStr, field_validator

ENV_PREFIX = "TRACE_"
AI_ENV_PREFIX = "TRACE_AI_"

AIProviderName = Literal["anthropic", "mock"]
AIEffort = Literal["low", "medium", "high", "xhigh", "max"]


class AISettings(BaseModel):
    """Phase 5 AI reasoning layer (``TRACE_AI_*``).

    With no provider, TRACE has no AI: ``POST /api/ai/ask`` answers ``ai_not_configured`` and
    every other endpoint works as before. The API key is a ``SecretStr``: it is never printed,
    logged or returned by the API.
    """

    model_config = ConfigDict(frozen=True)

    provider: AIProviderName | None = Field(
        default=None,
        description="LLM provider: 'anthropic', or 'mock' (deterministic and offline, for tests and demos). "
        "None disables AI.",
    )
    model: str | None = Field(
        default=None, min_length=1, max_length=128, description="Model id. Default: the provider's default model."
    )
    api_key: SecretStr | None = Field(
        default=None, description="Provider API key. Anthropic also reads ANTHROPIC_API_KEY or an `ant` profile."
    )
    temperature: float = Field(
        default=0.0, ge=0.0, le=1.0,
        description="Sampling temperature, low for factual answers. Sent only to models that accept sampling "
        "parameters; current Claude models fix sampling server-side.",
    )
    max_output_tokens: int = Field(default=16_000, ge=256, le=64_000, description="Output cap per model call.")
    request_timeout: float = Field(default=120.0, gt=0, le=600, description="Seconds per model call.")
    max_retries: int = Field(default=2, ge=0, le=5, description="Provider retries of a failed call (rate limits, 5xx).")
    effort: AIEffort | None = Field(default=None, description="Anthropic effort level. Default: the model's default.")
    refusal_fallback: bool = Field(
        default=True,
        description="Anthropic: let the API retry a safety-declined request on its recommended fallback model.",
    )
    structured_output: bool = Field(
        default=True,
        description="Constrain model output to TRACE's JSON schemas (structured outputs). Turn off for models "
        "without structured-output support; TRACE validates the JSON either way.",
    )

    # Context and reasoning limits: one question can never consume unbounded context or calls.
    max_context_chars: int = Field(default=60_000, ge=4_000, le=400_000,
                                   description="Evidence and source characters per model call (~4 per token).")
    max_evidence_items: int = Field(default=60, ge=1, le=300, description="Evidence items per model call.")
    max_files: int = Field(default=25, ge=1, le=200, description="Distinct files the evidence of one call may cite.")
    max_source_lines: int = Field(default=400, ge=0, le=4_000, description="Source lines per model call.")
    max_snippet_lines: int = Field(default=60, ge=1, le=400, description="Lines in one source snippet.")
    max_answer_snippet_lines: int = Field(
        default=20, ge=1, le=200, description="Lines in one code block of an answer (verbatim source only).")
    max_answer_snippet_characters: int = Field(
        default=3_000, ge=100, le=50_000, description="Characters of all code blocks in one answer.")
    max_answer_snippet_files: int = Field(
        default=3, ge=1, le=50, description="Source files the code blocks of one answer may come from.")
    max_operations: int = Field(default=8, ge=1, le=20, description="Query operations per reasoning round.")
    max_reasoning_rounds: int = Field(default=3, ge=1, le=5, description="Query rounds per question.")

    @field_validator("model")
    @classmethod
    def _clean_model(cls, value: str | None) -> str | None:
        if value is None:
            return None
        value = value.strip()
        if not value or any(ord(ch) < 33 for ch in value):
            raise ValueError("model must be a non-empty id without whitespace or control characters")
        return value

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> AISettings:
        env = os.environ if environ is None else environ
        values: dict[str, object] = {}
        provider = (env.get(AI_ENV_PREFIX + "PROVIDER") or "").strip().lower()
        if provider and provider not in ("none", "off", "disabled"):
            values["provider"] = provider
        for name in (
            "model", "temperature", "max_output_tokens", "request_timeout", "max_retries", "effort",
            "refusal_fallback", "structured_output", "max_context_chars", "max_evidence_items", "max_files", "max_source_lines",
            "max_snippet_lines", "max_answer_snippet_lines", "max_answer_snippet_characters",
            "max_answer_snippet_files", "max_operations", "max_reasoning_rounds",
        ):
            raw = env.get(AI_ENV_PREFIX + name.upper())
            if raw is not None and raw.strip():
                values[name] = raw.strip().lower() if name == "effort" else raw.strip()
        api_key = env.get(AI_ENV_PREFIX + "API_KEY")
        if api_key and api_key.strip():
            values["api_key"] = api_key.strip()
        return cls.model_validate(values)


CHAT_ENV_PREFIX = "TRACE_CHAT_"


class ChatSettings(BaseModel):
    """Phase 6 codebase chat (``TRACE_CHAT_*``). Conversations live in memory only."""

    model_config = ConfigDict(frozen=True)

    max_messages: int = Field(default=10, ge=0, le=100,
                              description="Most recent messages sent to the model as conversation context.")
    max_message_length: int = Field(default=2_000, ge=1, le=2_000, description="Characters in one user message.")
    max_context_characters: int = Field(default=6_000, ge=500, le=50_000,
                                        description="Characters of conversation context per model call.")
    max_evidence_items: int = Field(default=20, ge=1, le=100,
                                    description="Entities from earlier answers kept per turn and sent as context.")
    max_conversations: int = Field(default=100, ge=1, le=10_000,
                                   description="Conversations kept in memory; the least recently used is dropped.")
    max_messages_per_conversation: int = Field(default=200, ge=10, le=10_000,
                                               description="Messages kept per conversation; the oldest are dropped.")

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> ChatSettings:
        env = os.environ if environ is None else environ
        values: dict[str, object] = {}
        for variable, name in [*_CHAT_ALIASES.items(), *((field.upper(), field) for field in cls.model_fields)]:
            raw = env.get(CHAT_ENV_PREFIX + variable)
            if raw is not None and raw.strip():
                values[name] = raw.strip()  # the field's own name, listed last, wins over an alias
        return cls.model_validate(values)


# Other names the Phase 6 specification uses for the same limits.
_CHAT_ALIASES = {"MAX_CONTEXT_SIZE": "max_context_characters", "MAX_REFERENCED_ENTITIES": "max_evidence_items"}


class Settings(BaseModel):
    """Runtime configuration for TRACE."""

    model_config = ConfigDict(frozen=True)

    log_level: Literal["DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL"] = "INFO"
    log_format: Literal["json", "text"] = "json"

    max_file_size_bytes: int = Field(
        default=1_048_576,
        ge=1,
        description="Files larger than this are skipped instead of being read.",
    )
    max_files: int = Field(
        default=50_000,
        ge=1,
        description="Maximum number of file entries examined per analysis; the result is "
        "marked as truncated when the limit is reached.",
    )
    largest_files_limit: int = Field(default=10, ge=0, le=1000)
    hotspots_limit: int = Field(default=10, ge=0, le=1000)
    max_graphs: int = Field(
        default=4,
        ge=1,
        le=64,
        description="Knowledge graphs kept in memory for the graph query endpoints; the least "
        "recently used graph is dropped first.",
    )

    allowed_roots: tuple[Path, ...] = Field(
        default=(),
        description="If non-empty, only repositories inside one of these directories may "
        "be analyzed.",
    )
    allow_unc_paths: bool = Field(
        default=False,
        description="Allow Windows UNC/network paths (\\\\server\\share). Disabled by default "
        "because touching a remote share can leak credentials to that host.",
    )
    allowed_hosts: tuple[str, ...] = Field(
        default=("localhost", "127.0.0.1"),
        description="Accepted HTTP Host headers; guards the local API against DNS rebinding.",
    )

    extra_ignored_dirs: tuple[str, ...] = ()
    extra_ignored_patterns: tuple[str, ...] = ()

    ai: AISettings = Field(default_factory=AISettings, description="Phase 5 AI reasoning (TRACE_AI_*).")
    chat: ChatSettings = Field(default_factory=ChatSettings, description="Phase 6 codebase chat (TRACE_CHAT_*).")

    @classmethod
    def from_env(cls, environ: Mapping[str, str] | None = None) -> Settings:
        env = os.environ if environ is None else environ
        values: dict[str, object] = {"ai": AISettings.from_env(env), "chat": ChatSettings.from_env(env)}

        scalar_fields = (
            "log_level",
            "log_format",
            "max_file_size_bytes",
            "max_files",
            "largest_files_limit",
            "hotspots_limit",
            "max_graphs",
            "allow_unc_paths",
        )
        for name in scalar_fields:
            raw = env.get(ENV_PREFIX + name.upper())
            if raw is not None and raw.strip():
                value = raw.strip()
                values[name] = value.upper() if name == "log_level" else value

        # Paths are separated with the OS path separator (";" on Windows, ":" elsewhere)
        # because ":" is part of every Windows drive path.
        roots = _split(env.get(ENV_PREFIX + "ALLOWED_ROOTS"), os.pathsep)
        if roots:
            values["allowed_roots"] = tuple(Path(root) for root in roots)

        for name in ("allowed_hosts", "extra_ignored_dirs", "extra_ignored_patterns"):
            items = _split(env.get(ENV_PREFIX + name.upper()), ",")
            if items:
                values[name] = tuple(items)

        return cls.model_validate(values)


def _split(raw: str | None, separator: str) -> list[str]:
    if not raw:
        return []
    return [item.strip() for item in raw.split(separator) if item.strip()]


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    return Settings.from_env()
