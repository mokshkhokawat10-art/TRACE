"""MockLLMProvider: an offline, deterministic stand-in for a language model (tests and demos).

Two modes:

* **Scripted** (tests): give it a list of outputs. Each call returns the next one; an item may be a
  string (the model's text), an exception (raised, to simulate provider failures) or a callable
  taking the ``GenerationRequest``. Every request is kept in ``requests`` so a test can inspect
  exactly what TRACE would have sent to a real provider.
* **Heuristic** (``TRACE_AI_PROVIDER=mock``): no script. Planning maps keywords and names in the
  question to query operations ("what calls X" -> FIND_CALLERS X...). Answering lists the strongest
  evidence items with their citations. It is not a language model and does not reason: it only
  exercises the pipeline (planning, validation, execution, evidence, verification) offline.

It never touches the network, files or processes.
"""

from __future__ import annotations

import json
import re
from collections import deque
from collections.abc import Callable, Iterable
from typing import Any, Union

from app.ai.exceptions import AIError, AIProviderError
from app.ai.providers.base import GenerationRequest, GenerationResult, LLMProvider, ProviderHealth, TokenUsage

DEFAULT_MODEL = "trace-mock-1"

ScriptItem = Union[str, Exception, Callable[[GenerationRequest], str]]

_STOPWORDS = frozenset("""
a an and are as at be been by can could does do for from handled handle happen happens how i if implemented in is it
its me my of on or reach reaches should that the their them then there these this those to trace was what when where
which who why will with would you your affected affect break change changes changed calls call called caller callers
depend depends dependency dependencies dependent dependents path between code repository function functions class
classes method methods defined define file files find discover discovers implement uses use used components
participate potentially could which
""".split())
_IDENTIFIER = re.compile(r"`([^`]+)`|\"([^\"]+)\"|'([^']+)'|([A-Za-z_][\w./:-]*[\w])")
_EVIDENCE_LINE = re.compile(r"^\{.*\}$")


class MockLLMProvider(LLMProvider):
    name = "mock"

    def __init__(self, script: Iterable[ScriptItem] | Callable[[GenerationRequest], str] | None = None, *,
                 model: str = DEFAULT_MODEL) -> None:
        self.model = model
        self.requests: list[GenerationRequest] = []
        self._responder = script if callable(script) else None
        self._script: deque[ScriptItem] | None = deque(script) if script is not None and not callable(script) else None

    @property
    def scripted(self) -> bool:
        return self._script is not None or self._responder is not None

    def generate(self, request: GenerationRequest) -> GenerationResult:
        self.requests.append(request)
        if self._responder is not None:
            text = self._responder(request)
        elif self._script is not None:
            if not self._script:
                raise AIProviderError("The mock provider's script has no more responses.")
            item = self._script.popleft()
            if isinstance(item, Exception):
                raise item
            text = item(request) if callable(item) else item
        else:
            text = heuristic_plan(request) if request.purpose == "plan" else heuristic_answer(request)
        if isinstance(text, AIError):
            raise text
        message = request.messages[-1].content if request.messages else ""
        return GenerationResult(text=text, model=self.model, stop_reason="end_turn",
                                usage=TokenUsage(input_tokens=(len(request.system) + len(message)) // 4,
                                                 output_tokens=len(text) // 4))

    def health_check(self, live: bool = False) -> ProviderHealth:
        return ProviderHealth(available=True, provider=self.name, model=self.model, checked_live=live,
                              details=self.describe())

    def describe(self) -> dict[str, Any]:
        return {"offline": True, "note": "Deterministic test provider. It is not a language model and does not reason."}


# -- heuristic planning ----------------------------------------------------------------------------


def _block(text: str, name: str) -> str:
    match = re.search(rf"<{name}(?: id=\"[0-9a-f]+\")?>\n(.*?)\n</{name}", text, re.DOTALL)
    return match.group(1) if match else ""


def _operation(kind: str, target: str | None = None, source: str | None = None, **extra: Any) -> dict[str, Any]:
    operation: dict[str, Any] = {
        "type": kind, "target": target, "source": source, "max_depth": None, "max_results": None,
        "relationship_type": [], "node_type": [], "file_path": None, "directory": None, "language": [],
        "reason": "mock heuristic",
    }
    operation.update(extra)
    return operation


def question_terms(question: str) -> list[str]:
    """Names in the question: backticked or quoted text, identifiers, paths; common words left out."""
    terms: list[str] = []
    for match in _IDENTIFIER.finditer(question):
        quoted = match.group(1) or match.group(2) or match.group(3)
        term = (quoted or match.group(4) or "").strip().strip("?.,!").removesuffix("()")
        if not term or (not quoted and term.lower() in _STOPWORDS) or len(term) < 3:
            continue
        terms.append(term)
    unique = list(dict.fromkeys(terms))
    # Code-like names (CamelCase, snake_case, dotted, paths) before plain words, otherwise in question order.
    return sorted(unique, key=lambda term: (not _code_like(term), unique.index(term)))


def _code_like(term: str) -> bool:
    return term[:1].isupper() or any(ch in term for ch in "_./") or any(ch.isupper() for ch in term[1:])


def heuristic_plan(request: GenerationRequest) -> str:
    message = request.messages[-1].content
    question = _block(message, "question")
    lowered = question.lower()
    terms = question_terms(question)
    first = terms[0] if terms else None
    operations: list[dict[str, Any]] = []

    if any(word in lowered for word in ("statistic", "how many", "overview", "how big")):
        operations.append(_operation("GET_STATISTICS"))
    if "cycle" in lowered:
        operations.append(_operation("FIND_CYCLES"))
    if any(word in lowered for word in ("orphan", "dead code", "unused")):
        operations.append(_operation("FIND_ORPHANS"))
    if "unresolved" in lowered:
        operations.append(_operation("FIND_UNRESOLVED"))
        operations.append(_operation("SEARCH_CODE", "unresolved"))

    if first is not None:
        if re.search(r"\bfrom\b.+\bto\b|\breach(es)?\b|\bpath\b", lowered) and len(terms) >= 2:
            operations += [_operation("SEARCH_SYMBOLS", terms[0]), _operation("SEARCH_SYMBOLS", terms[1]),
                           _operation("FIND_PATH", terms[1], source=terms[0])]
        elif re.search(r"\b(break|impact|affected|affect|changes?)\b", lowered):
            operations += [_operation("FIND_SYMBOL", first), _operation("FIND_IMPACT", first),
                           _operation("FIND_DEPENDENTS", first)]
        elif re.search(r"\b(what|who) calls\b|\bcallers?\b|\bcalled by\b", lowered):
            operations += [_operation("FIND_SYMBOL", first), _operation("FIND_CALLERS", first)]
        elif re.search(r"\bcallees\b|\bdoes .+ call\b", lowered):
            operations += [_operation("FIND_SYMBOL", first), _operation("FIND_CALLEES", first)]
        elif re.search(r"\bdoes\b.+\bdepend on\b|\bdependencies\b|\bimports?\b", lowered):
            operations += [_operation("FIND_DEPENDENCIES", first)]
        elif re.search(r"\bdepends? on\b|\bdependents\b|\bwhat uses\b", lowered):
            operations += [_operation("FIND_SYMBOL", first), _operation("FIND_DEPENDENTS", first)]
        elif re.search(r"\bsubclass|\binherit", lowered):
            operations += [_operation("FIND_SUBCLASSES", first), _operation("FIND_BASE_CLASSES", first)]
        else:
            operations += [_operation("SEARCH_SYMBOLS", first), _operation("SEARCH_CODE", first)]
            if len(terms) > 1:
                operations.append(_operation("SEARCH_SYMBOLS", terms[1]))
    intent = f"Mock plan for: {question[:120]}" if operations else "The question names nothing TRACE can look up."
    return json.dumps({"intent": intent, "operations": operations})


# -- heuristic answering ---------------------------------------------------------------------------

_TYPE_ORDER = {"symbol": 0, "relationship": 1, "path": 1, "impact": 2, "code_match": 3, "unresolved": 4, "file": 5,
               "statistics": 5, "cycle": 5, "orphan": 6, "directory": 7}
MAX_LISTED = 8


def heuristic_answer(request: GenerationRequest) -> str:
    message = request.messages[-1].content
    evidence = []
    for line in _block(message, "trace_evidence").splitlines():
        if _EVIDENCE_LINE.match(line.strip()):
            try:
                evidence.append(json.loads(line))
            except json.JSONDecodeError:
                continue
    if not evidence:
        return json.dumps({
            "status": "answer", "answer": "I couldn't determine this reliably from the static analysis: TRACE "
            "found no evidence for this question.", "confidence": "INSUFFICIENT_EVIDENCE",
            "claims": [{"text": "TRACE's queries returned no evidence for this question.", "status": "UNKNOWN",
                        "evidence_ids": []}],
            "limitations": ["Mock provider: no language model reasoned about this question."], "operations": [],
        })
    ranked = sorted(evidence, key=lambda item: (_TYPE_ORDER.get(item.get("type"), 9), -(item.get("relevance") or 0)))
    listed = ranked[:MAX_LISTED]
    lines = [f"- {item['summary']} [{item['id']}]" for item in listed]
    claims = [{"text": item["summary"], "status": "CONFIRMED" if item.get("confidence", 0) >= 1.0 else "INFERRED",
               "evidence_ids": [item["id"]]} for item in listed]
    certain = any(item.get("confidence", 0) >= 1.0 for item in listed)
    return json.dumps({
        "status": "answer",
        "answer": "TRACE found this evidence (mock provider: a list of evidence, not reasoning):\n" + "\n".join(lines),
        "confidence": "HIGH" if certain else "LOW",
        "claims": claims,
        "limitations": ["Mock provider: the evidence is listed, not interpreted by a language model."],
        "operations": [],
    })
