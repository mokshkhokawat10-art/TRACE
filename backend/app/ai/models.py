"""AI layer contracts (Phase 5): the question, the structured answer, citations, claims and evidence.

An answer is never only Markdown: its ``citations`` are built by TRACE from evidence that TRACE
produced (never from file names or line numbers the model wrote), every ``claim`` is labelled
CONFIRMED, INFERRED or UNKNOWN, and ``confidence`` is one of four fixed values.
"""

from __future__ import annotations

from enum import Enum
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from app.models.enums import Confidence, EdgeType, TargetResolution
from app.query import limits as query_limits

MAX_QUESTION_CHARS = 2_000


class AnswerConfidence(str, Enum):
    HIGH = "HIGH"  # the evidence states the answer directly
    MEDIUM = "MEDIUM"  # mostly confirmed, partly inferred
    LOW = "LOW"  # mainly inferred, partial or unverified
    INSUFFICIENT_EVIDENCE = "INSUFFICIENT_EVIDENCE"  # TRACE could not determine it

    @property
    def rank(self) -> int:
        return _RANKS[self]

    @classmethod
    def lowest(cls, *values: AnswerConfidence) -> AnswerConfidence:
        return min(values, key=lambda value: value.rank)

    def downgraded(self) -> AnswerConfidence:
        """One level lower, but never below LOW (INSUFFICIENT_EVIDENCE is a statement, not a grade)."""
        if self is AnswerConfidence.HIGH:
            return AnswerConfidence.MEDIUM
        return AnswerConfidence.LOW if self is AnswerConfidence.MEDIUM else self


_RANKS = {AnswerConfidence.INSUFFICIENT_EVIDENCE: 0, AnswerConfidence.LOW: 1, AnswerConfidence.MEDIUM: 2,
          AnswerConfidence.HIGH: 3}


class ClaimStatus(str, Enum):
    CONFIRMED = "CONFIRMED"  # stated directly by cited TRACE evidence
    INFERRED = "INFERRED"  # concluded from the evidence, not stated by it
    UNKNOWN = "UNKNOWN"  # TRACE could not determine it


class EvidenceType(str, Enum):
    SYMBOL = "symbol"
    FILE = "file"
    DIRECTORY = "directory"
    RELATIONSHIP = "relationship"
    UNRESOLVED = "unresolved"  # a relationship whose target TRACE could not resolve
    PATH = "path"
    IMPACT = "impact"
    CODE_MATCH = "code_match"
    CYCLE = "cycle"
    ORPHAN = "orphan"
    STATISTICS = "statistics"


class Evidence(BaseModel):
    """One fact TRACE established, with its provenance. Repository text in it is already redacted."""

    id: str = Field(..., description="E1, E2... unique within one answer.")
    type: EvidenceType
    repository_id: str
    summary: str = Field(..., description="TRACE's one-line statement of the fact.")
    node_id: str | None = None
    symbol_id: str | None = Field(default=None, description="The node id when the node is a symbol.")
    node_type: str | None = None
    name: str | None = None
    qualified_name: str | None = None
    file_path: str | None = None
    start_line: int | None = None
    end_line: int | None = None
    language: str | None = None
    relationship: EdgeType | None = None
    source_name: str | None = Field(default=None, description="Relationships: the side that points.")
    target_name: str | None = Field(default=None, description="Relationships: the side pointed at, as written.")
    path: list[str] = Field(default_factory=list, description="Paths and impact: qualified names in edge direction.")
    edge_ids: list[str] = Field(default_factory=list)
    resolution: TargetResolution | None = None
    edge_confidence: Confidence | None = Field(default=None, description="Phase 2 confirmed / inferred binding.")
    confidence: float = Field(
        ..., ge=0.0, le=1.0,
        description="1.0 read directly from the analysis; 0.7 an inferred binding; 0.6 potential (impact, "
        "orphans); 0.5 unresolved target (the call site is certain, its target is not).",
    )
    relevance: float | None = Field(default=None, description="Search match score, when it came from a search.")
    text: str | None = Field(default=None, description="Code matches: the matching line (redacted).")
    context: list[str] = Field(default_factory=list, description="Code matches: numbered context lines (redacted).")
    details: dict[str, Any] = Field(default_factory=dict)
    source_queries: list[str] = Field(..., description="The query operations that produced it.")
    operations: list[int] = Field(..., description="Indexes of those operations in the response's operations list.")

    @property
    def location(self) -> str | None:
        if self.file_path is None:
            return None
        if self.start_line is None:
            return self.file_path
        if self.end_line is None or self.end_line == self.start_line:
            return f"{self.file_path}:{self.start_line}"
        return f"{self.file_path}:{self.start_line}-{self.end_line}"


class Citation(BaseModel):
    """Where a cited fact lives. Every field comes from TRACE evidence, never from the model's text."""

    evidence_id: str
    evidence_type: EvidenceType
    file: str | None
    start_line: int | None
    end_line: int | None
    symbol: str | None = Field(default=None, description="Qualified name of the symbol, when the evidence is one.")
    node_id: str | None = None
    source_query: str


class Claim(BaseModel):
    text: str
    status: ClaimStatus
    evidence_ids: list[str] = Field(default_factory=list, description="Evidence the claim rests on (verified ids only).")
    verified: bool = Field(..., description="CONFIRMED claims: every check passed. False marks a claim TRACE changed.")
    note: str | None = Field(default=None, description="Why TRACE changed the claim's status, if it did.")


OperationStatus = Literal["executed", "failed", "rejected", "duplicate", "over_limit"]


class OperationRecord(BaseModel):
    """One query operation the model asked for, and what TRACE did with it."""

    index: int
    round: int
    type: str = Field(..., description="The operation as normalized (e.g. FIND_CALLERS), or as written if rejected.")
    target: str | None = None
    source: str | None = None
    status: OperationStatus
    message: str | None = Field(default=None, description="Why it was rejected or failed (TRACE's wording).")
    total: int | None = None
    returned: int | None = None
    truncated: bool = False
    limit_reached: str | None = None
    evidence_ids: list[str] = Field(default_factory=list)
    reason: str | None = Field(default=None, description="The model's stated reason for the operation.")


class VerificationReport(BaseModel):
    """What TRACE checked in the model's answer, and what it changed."""

    model_confidence: str | None = Field(default=None, description="The confidence the model proposed.")
    invalid_citations: list[str] = Field(default_factory=list, description="Evidence ids cited that TRACE never sent.")
    unverified_mentions: list[str] = Field(
        default_factory=list, description="Files, symbols or lines the answer names that TRACE could not find."
    )
    downgraded_claims: int = 0
    unverified_snippets: int = Field(
        default=0, description="Code blocks removed because they did not match the source excerpts TRACE sent."
    )
    checks: list[str] = Field(default_factory=list)


class ContextReport(BaseModel):
    """How much evidence went to the model in the last call, after the context limits."""

    evidence_collected: int
    evidence_sent: int
    files: int
    snippets: int
    source_lines: int
    characters: int
    estimated_tokens: int = Field(..., description="characters / 4: an estimate, not the provider's count.")
    secrets_redacted: int
    sensitive_files_withheld: int
    truncated: bool = Field(..., description="Evidence or source was left out to stay within the limits.")


class AIUsage(BaseModel):
    provider: str
    model: str
    served_by: list[str] = Field(default_factory=list, description="Models that produced output (fallbacks included).")
    llm_calls: int
    input_tokens: int | None = None
    output_tokens: int | None = None
    duration_ms: float
    prompt_version: str


# -- API ------------------------------------------------------------------------------------------


class AskRequest(BaseModel):
    """Body of ``POST /api/ai/ask``."""

    model_config = ConfigDict(
        extra="forbid",
        json_schema_extra={
            "examples": [
                {"path": "C:/Projects/example", "question": "Where is authentication handled?"},
                {"repository_id": "repo_0123456789abcdef", "question": "What calls authenticate?"},
            ]
        },
    )

    path: str | None = Field(
        default=None, min_length=1, max_length=4096,
        description="Absolute path of the repository. Its graph is built (read-only) if it was not built yet.",
    )
    repository_id: str | None = Field(
        default=None, min_length=1, max_length=query_limits.MAX_REPOSITORY_ID_LENGTH,
        description="Alternative to path: a graph built with POST /api/graph.",
    )
    question: str = Field(..., min_length=1, max_length=MAX_QUESTION_CHARS)
    refresh_graph: bool = Field(default=False, description="With path: analyze the repository again first.")
    include_evidence: bool = Field(default=False, description="Return every evidence item TRACE collected.")

    @field_validator("question")
    @classmethod
    def _clean_question(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("question must not be blank")
        if any(ord(ch) < 32 and ch not in "\n\t" for ch in value):
            raise ValueError("question must not contain control characters")
        return value

    @model_validator(mode="after")
    def _repository_given(self) -> AskRequest:
        if self.path is None and self.repository_id is None:
            raise ValueError("give the repository's path or its repository_id")
        if self.refresh_graph and self.path is None:
            raise ValueError("refresh_graph needs path: TRACE rebuilds the graph from the repository directory")
        return self


class AskResponse(BaseModel):
    answer: str = Field(..., description="The answer, citing evidence as [E1], [E2]...")
    confidence: AnswerConfidence
    citations: list[Citation]
    evidence_count: int = Field(..., description="Evidence items TRACE collected for this question.")
    queries_used: list[str] = Field(..., description="Query types that ran, in order.")
    limitations: list[str]
    claims: list[Claim]
    repository_id: str
    rounds: int = Field(..., description="Query rounds used (at most TRACE_AI_MAX_REASONING_ROUNDS).")
    operations: list[OperationRecord]
    verification: VerificationReport
    context: ContextReport | None = None
    usage: AIUsage
    evidence: list[Evidence] | None = Field(default=None, description="Present when include_evidence is true.")


class AIHealthResponse(BaseModel):
    available: bool
    configured: bool
    provider: str | None = None
    model: str | None = None
    reason: str | None = None
    checked_live: bool | None = None
    prompt_version: str | None = None
    details: dict[str, Any] | None = None
