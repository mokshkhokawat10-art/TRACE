"""The LLM provider interface. TRACE talks to every model through it, so no vendor is hard-coded.

A provider turns a ``GenerationRequest`` (a system prompt, messages and an optional JSON schema
for the output) into a ``GenerationResult`` (the text, and token usage when the provider reports
it). It raises the ``app.ai.exceptions`` errors, never vendor exceptions. A provider only sends
text to a model and returns text: it has no tools, executes nothing and touches no files.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterator
from typing import Any, Literal

from pydantic import BaseModel, Field

Purpose = Literal["plan", "answer"]


class ChatMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str


class GenerationRequest(BaseModel):
    purpose: Purpose = Field(..., description="What the call is for (logging, offline providers).")
    system: str
    messages: list[ChatMessage]
    max_output_tokens: int
    temperature: float
    json_schema: dict[str, Any] | None = Field(
        default=None, description="Constrain the output to this JSON schema when the provider supports it."
    )


class TokenUsage(BaseModel):
    input_tokens: int | None = None
    output_tokens: int | None = None
    cache_read_input_tokens: int | None = None
    cache_creation_input_tokens: int | None = None


class GenerationResult(BaseModel):
    text: str
    model: str = Field(..., description="The model that produced the text (a fallback model, if one took over).")
    stop_reason: str | None = None
    usage: TokenUsage = Field(default_factory=TokenUsage)


class ProviderHealth(BaseModel):
    available: bool
    provider: str
    model: str
    reason: str | None = None
    checked_live: bool = False
    details: dict[str, Any] = Field(default_factory=dict, description="Safe facts only: never credentials.")


class LLMProvider(ABC):
    """One LLM backend. Subclasses set ``name`` and ``model``."""

    name: str
    model: str

    @abstractmethod
    def generate(self, request: GenerationRequest) -> GenerationResult:
        """Run one non-streaming generation. Raises ``app.ai.exceptions.AIError`` subclasses."""

    def stream(self, request: GenerationRequest) -> Iterator[str]:
        """Yield the output in pieces. The default yields one piece; providers may override.

        Phase 5 answers are produced with ``generate``: an answer is only returned after it has
        been verified against TRACE's evidence, so streaming partial output is not used yet.
        """
        yield self.generate(request).text

    def health_check(self, live: bool = False) -> ProviderHealth:
        """Whether the provider can be used. ``live`` may contact the provider (no tokens are generated)."""
        return ProviderHealth(available=True, provider=self.name, model=self.model)

    def describe(self) -> dict[str, Any]:
        """Safe, non-secret facts for the health endpoint and responses."""
        return {}
