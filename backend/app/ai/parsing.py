"""Parse the model's JSON output. Anything that is not the expected JSON object is ``ai_malformed_response``.

Parsing is deliberately strict about shape (one JSON object, known field types) and lenient about
noise a model may add around it (a Markdown code fence, text before or after the object). Values
are only parsed here; what they mean is checked later (operations by ``operations``, claims and
citations by ``safety``).
"""

from __future__ import annotations

import json
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, ValidationError, field_validator

from app.ai.exceptions import AIMalformedResponseError

MAX_OUTPUT_CHARS = 200_000
MAX_ANSWER_CHARS = 12_000
MAX_CLAIMS = 30
MAX_LIMITATIONS = 10
MAX_ITEM_CHARS = 1_000


def parse_json_object(text: str, what: str) -> dict[str, Any]:
    if len(text) > MAX_OUTPUT_CHARS:
        raise AIMalformedResponseError(f"The model's {what} was too long to be valid.")
    candidate = text.strip()
    if candidate.startswith("```"):
        candidate = candidate.split("\n", 1)[1] if "\n" in candidate else ""
        candidate = candidate.rsplit("```", 1)[0]
    start, end = candidate.find("{"), candidate.rfind("}")
    if start == -1 or end < start:
        raise AIMalformedResponseError(f"The model's {what} was not a JSON object.")
    try:
        value = json.loads(candidate[start:end + 1])
    except json.JSONDecodeError:
        raise AIMalformedResponseError(f"The model's {what} was not valid JSON.") from None
    if not isinstance(value, dict):
        raise AIMalformedResponseError(f"The model's {what} was not a JSON object.")
    return value


class PlanOutput(BaseModel):
    """The planner's output. Operations stay raw here: each is validated on its own later."""

    model_config = ConfigDict(extra="ignore")

    intent: str = ""
    operations: list[Any] = Field(default_factory=list)

    @field_validator("intent", mode="before")
    @classmethod
    def _text(cls, value: Any) -> str:
        return _cut(value if isinstance(value, str) else "", MAX_ITEM_CHARS)


class ClaimOutput(BaseModel):
    model_config = ConfigDict(extra="ignore")

    text: str
    status: str = "INFERRED"
    evidence_ids: list[str] = Field(default_factory=list)

    @field_validator("text", "status", mode="before")
    @classmethod
    def _text(cls, value: Any) -> str:
        if not isinstance(value, str):
            raise ValueError("must be a string")
        return _cut(value.strip(), MAX_ITEM_CHARS)

    @field_validator("evidence_ids", mode="before")
    @classmethod
    def _ids(cls, value: Any) -> list[str]:
        if value is None:
            return []
        if isinstance(value, str):
            value = [value]
        if not isinstance(value, list):
            raise ValueError("must be a list")
        return [item.strip() for item in value if isinstance(item, str)][:20]


class AnswerOutput(BaseModel):
    model_config = ConfigDict(extra="ignore")

    status: Literal["answer", "need_more_evidence"] = "answer"
    answer: str = ""
    confidence: str = "LOW"
    claims: list[ClaimOutput] = Field(default_factory=list)
    limitations: list[str] = Field(default_factory=list)
    operations: list[Any] = Field(default_factory=list)

    @field_validator("status", mode="before")
    @classmethod
    def _status(cls, value: Any) -> str:
        """Only an explicit request for more evidence continues the loop; anything else is an answer."""
        text = str(value or "answer").strip().lower().replace(" ", "_").replace("-", "_")
        return "need_more_evidence" if text in ("need_more_evidence", "need_more", "more_evidence") else "answer"

    @field_validator("answer", "confidence", mode="before")
    @classmethod
    def _text(cls, value: Any) -> str:
        if value is None:
            return ""
        if not isinstance(value, str):
            raise ValueError("must be a string")
        return _cut(value.strip(), MAX_ANSWER_CHARS)

    @field_validator("claims", mode="before")
    @classmethod
    def _claims(cls, value: Any) -> list[Any]:
        if value is None:
            return []
        if not isinstance(value, list):
            raise ValueError("must be a list")
        # A claim without text says nothing: drop it rather than reject the whole answer.
        return [claim for claim in value if isinstance(claim, dict) and isinstance(claim.get("text"), str)
                and claim["text"].strip()][:MAX_CLAIMS]

    @field_validator("limitations", mode="before")
    @classmethod
    def _limitations(cls, value: Any) -> list[str]:
        if value is None:
            return []
        if isinstance(value, str):
            value = [value]
        if not isinstance(value, list):
            raise ValueError("must be a list")
        return [_cut(item.strip(), MAX_ITEM_CHARS) for item in value if isinstance(item, str) and item.strip()][
            :MAX_LIMITATIONS]

    @field_validator("operations", mode="before")
    @classmethod
    def _operations(cls, value: Any) -> list[Any]:
        return [] if value is None else value


def parse_plan(text: str) -> PlanOutput:
    data = parse_json_object(text, "query plan")
    if not isinstance(data.get("operations", []), list):
        raise AIMalformedResponseError("The model's query plan has no list of operations.")
    try:
        return PlanOutput.model_validate(data)
    except ValidationError:
        raise AIMalformedResponseError("The model's query plan did not have the expected fields.") from None


def parse_answer(text: str) -> AnswerOutput:
    data = parse_json_object(text, "answer")
    try:
        return AnswerOutput.model_validate(data)
    except ValidationError:
        raise AIMalformedResponseError("The model's answer did not have the expected fields.") from None


def _cut(value: str, limit: int) -> str:
    return value if len(value) <= limit else value[:limit] + "…"
