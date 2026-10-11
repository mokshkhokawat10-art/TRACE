"""Deterministic resolution of follow-up references, before any model sees the question.

TRACE resolves references from its structured memory of earlier answers (``Turn``), not from the
model's recollection of the conversation:

=========================================  ===============================================================
"it", "its", "this?", "that?"              the subject of the most recent answer that has one
"this function", "that class", "the file"  the most recent entity of that kind (the subject first)
"this file" after a symbol                 the file the subject is defined in
"that route", "the endpoint"               the most recent function, preferring ones in route/api/view files
"the previous function"                    the most recent function before the latest answer
"the above dependency"                     the single dependency/callee the latest such answer found
"those callers", "the dependents"          the callers/dependents the most recent such answer found
"them", "those", "these", "the results"    what the most recent answer found
"the relevant source locations", "the      the current subject, when the message names nothing else
code", "the definition"
=========================================  ===============================================================

Each resolved reference is replaced in the question by its exact target (``path::QualifiedName`` or a
path, in backticks), so the reasoning engine queries exactly that node. The original wording is kept
in the conversation.

Nothing is guessed. A reference with nothing to refer to, or with several equally likely targets
(both ends of a path, two functions in one answer), becomes a clarification question listing the
candidates. So does a name that a relationship question is about ("What calls save?") when Phase 4's
own target resolution, run through the query engine, finds several nodes that match it equally
well. The next message may then pick a candidate ("the second one", "SuperAdmin.save", a file path).
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from pydantic import ValidationError

from app.chat.entities import FUNCTION_KINDS, PATH_KINDS, TYPE_KINDS, VALUE_KINDS, describe, file_entity, target_text
from app.chat.history import ConversationState, PendingClarification, Turn
from app.chat.models import Clarification, ClarificationCandidate, ReferencedEntity, ResolvedReference
from app.core.exceptions import AmbiguousTargetError, TraceError
from app.query.models import Query
from app.services.query_service import QueryService

MAX_CANDIDATES = 10
MAX_GROUP = 10  # entities a plural reference expands to
MAX_NAMES_CHECKED = 5

_SYMBOL_KINDS = FUNCTION_KINDS | TYPE_KINDS | VALUE_KINDS | {"module"}
_KIND_NOUNS: dict[str, frozenset[str]] = {
    "function": FUNCTION_KINDS, "method": FUNCTION_KINDS, "handler": FUNCTION_KINDS, "route": FUNCTION_KINDS,
    "endpoint": FUNCTION_KINDS, "class": TYPE_KINDS, "type": TYPE_KINDS, "interface": frozenset({"interface"}),
    "service": TYPE_KINDS, "symbol": _SYMBOL_KINDS, "variable": VALUE_KINDS, "constant": VALUE_KINDS,
    "file": frozenset({"file"}), "module": frozenset({"file", "module"}),
}
_GROUP_NOUNS: dict[str, frozenset[str]] = {  # singular group references ("the above dependency")
    "dependency": frozenset({"dependencies", "callees"}), "caller": frozenset({"callers"}),
    "callee": frozenset({"callees"}),
}
_PLURALS: dict[str, frozenset[str] | None] = {  # None: whatever the latest answer found
    "callers": frozenset({"callers"}), "callees": frozenset({"callees"}), "dependencies": frozenset({"dependencies"}),
    "dependents": frozenset({"dependents"}), "subclasses": frozenset({"subclasses"}),
    "base classes": frozenset({"base classes"}), "references": frozenset({"references"}),
    "children": frozenset({"children"}), "members": frozenset({"children"}), "parents": frozenset({"parents"}),
    "results": None, "matches": None, "ones": None, "files": None, "functions": None, "methods": None,
    "classes": None, "symbols": None,
}
_PLURAL_KINDS = {"files": PATH_KINDS, "functions": FUNCTION_KINDS, "methods": FUNCTION_KINDS, "classes": TYPE_KINDS,
                 "symbols": _SYMBOL_KINDS}
_ROUTE_NOUNS = frozenset({"route", "endpoint", "handler"})
_ROUTE_HINTS = re.compile(r"route|endpoint|handler|view|controller|api", re.IGNORECASE)

_VERBISH = (r"(?:do|does|did|is|are|was|were|call|calls|use|uses|depend|depends|import|imports|inherit|inherits|"
            r"reach|reaches|have|has|return|returns|need|needs|live|lives|belong|belongs|get|gets|defined|that|"
            r"which|in|from|with|and|or)")
_TYPED = re.compile(
    r"\b(?P<det>this|that|the previous|the above|the same|the last|the)\s+"
    r"(?P<noun>" + "|".join(sorted([*_KIND_NOUNS, *_GROUP_NOUNS], key=len, reverse=True)) + r")\b"
    r"(?:\s*(?P<next>[?.!,;:)]|$|" + _VERBISH + r"\b|'s\b))?",  # what follows: punctuation, end, a verb
    re.IGNORECASE,
)
_PLURAL = re.compile(
    r"\b(?P<det>those|these|the above|the previous|the same|the)\s+"
    r"(?P<noun>" + "|".join(sorted(_PLURALS, key=len, reverse=True)) + r")\b"
    r"(?!\s+(?:of|for|named|called|to)\b)",
    re.IGNORECASE,
)
_PRONOUN = re.compile(
    r"\b(?P<word>its|it|they|them)\b|\b(?P<bare>those|these)\b"
    r"|\b(?P<demonstrative>this|that)\b(?=\s*(?:[?.!,;:)]|$))",
    re.IGNORECASE,
)
_PROTECTED = re.compile(r"`[^`]*`|\"[^\"]*\"")
# "Show me the relevant source locations": about the current subject when nothing else is named.
_ABOUT_SUBJECT = re.compile(
    r"\b(?:show|display|give|list|print|see|open)(?:\s+me)?\s+(?P<phrase>(?:the\s+|its\s+)?(?:relevant\s+)?"
    r"(?:source\s+locations?|source\s+code|source|code\s+locations?|code|definitions?|implementation|locations?))\b"
    r"(?=\s*(?:[.?!,;:]|$|please\b))",  # the request ends there: "the code review notes" is something else
    re.IGNORECASE,
)
_INTENT = re.compile(
    r"\b(?:call(?:s|ed|ers|ees|ing)?|depend(?:s|ency|encies|ents|ent)?|import(?:s|ed)?|inherit(?:s|ed|ance)?|"
    r"subclass(?:es)?|base class(?:es)?|extends?|implements?|impact|affect(?:s|ed)?|break(?:s)?|chang(?:e|es|ed|ing)|"
    r"path|reach(?:es)?|referenc(?:e|es|ed)|uses|used by)\b",
    re.IGNORECASE,
)
_CODE_TOKEN = re.compile(r"(?<![\w./:-])([A-Za-z_][\w$]*(?:(?:\.|::|/)[A-Za-z_][\w$]*)*(?:\.\w+)?)(\(\))?")
_OBJECT = re.compile(
    r"\b(?:calls?|callers of|callees of|uses|use|depends on|depend on|dependents of|dependencies of|subclasses of|"
    r"inherits? from|extends|implements|impact of|references to|changing|change|changed|reach|reaches|from|to)"
    r"\s+`?([A-Za-z_][\w.]*)(?![\w.:/\\])`?",  # a whole name: not `app` of `app/x.py::f` (Phase 7 fix)
    re.IGNORECASE,
)
_NOT_NAMES = frozenset({
    "it", "its", "this", "that", "them", "they", "those", "these", "the", "a", "an", "i", "we", "you", "what", "which",
    "who", "how", "where", "when", "why", "if", "is", "are", "be", "do", "does", "function", "method", "class",
    "file", "module", "code", "database", "db", "repository", "repo", "something", "anything", "everything",
})
_ORDINALS = {"first": 1, "second": 2, "third": 3, "fourth": 4, "fifth": 5, "sixth": 6, "seventh": 7, "eighth": 8,
             "ninth": 9, "tenth": 10}
_CHOICE = re.compile(
    r"^\s*(?:the\s+)?(?:#|no\.?\s*|number\s+|option\s+)?(?P<pick>\d{1,2}|first|second|third|fourth|fifth|sixth|seventh|"
    r"eighth|ninth|tenth|last)(?:st|nd|rd|th)?(?:\s+one)?\s*[.!]?\s*$",
    re.IGNORECASE,
)


@dataclass
class ResolutionResult:
    question: str  # with every resolved reference replaced by its exact target
    references: list[ResolvedReference] = field(default_factory=list)
    referred: ReferencedEntity | None = None  # the one entity the question referred to, if exactly one
    clarification: Clarification | None = None
    pending: PendingClarification | None = None
    candidates: list[ReferencedEntity] = field(default_factory=list)

    @property
    def changed(self) -> bool:
        return bool(self.references)


@dataclass
class _Found:
    """One reference in the question and what it resolved to."""

    start: int
    end: int
    phrase: str
    det: str = ""  # this, that, those, the previous...
    noun: str = ""  # function, callers... ("" for a pronoun)
    possessive: bool = False
    append: bool = False  # keep the phrase and add "of `target`" after it
    entities: list[ReferencedEntity] = field(default_factory=list)
    method: str = "subject"
    from_message_id: str | None = None
    ambiguous: list[ReferencedEntity] = field(default_factory=list)  # set: ask instead of guessing
    unresolved: bool = False


class ReferenceResolver:
    def __init__(self, queries: QueryService, repository_id: str) -> None:
        self._queries = queries
        self._repository_id = repository_id

    def resolve(self, text: str, state: ConversationState) -> ResolutionResult:
        pending = state.pending
        if pending is not None:
            chosen = choose(text, pending)
            if chosen is not None:
                start, end = pending.replace_span
                replacement = f"`{target_text(chosen)}`" + ("'s" if pending.possessive else "")
                question = pending.question[:start] + replacement + pending.question[end:]
                result = self._resolve(question, state.turns)
                result.references.insert(0, ResolvedReference(
                    phrase=pending.phrase, method="clarification",
                    entities=[chosen.model_copy(update={"role": "subject"})]))
                if result.referred is None and len(result.references) == 1:
                    result.referred = chosen.model_copy(update={"role": "subject"})
                return result
        return self._resolve(text, state.turns)

    def _resolve(self, text: str, turns: list[Turn]) -> ResolutionResult:
        found = [self._resolve_one(item, turns) for item in _references(text)]
        if not found and turns and not _names(text):
            about = _ABOUT_SUBJECT.search(text)
            if about is not None:
                start, end = about.span("phrase")
                found = [_subject(_Found(start, end, about.group("phrase"), append=True), turns)]
        question, spans = _rewrite(text, [item for item in found if item.entities])
        result = ResolutionResult(question)
        for item in found:
            if item.entities:
                result.references.append(ResolvedReference(
                    phrase=item.phrase, method=item.method, entities=item.entities,  # type: ignore[arg-type]
                    from_message_id=item.from_message_id))
        singles = [item for item in found if len(item.entities) == 1]
        if len(singles) == 1 and len(found) == 1:
            result.referred = singles[0].entities[0].model_copy(update={"role": "subject"})

        for item in found:
            if item.ambiguous or item.unresolved:
                return self._clarify_reference(result, item, spans)
        return self._check_names(result, text, found)

    # -- references ---------------------------------------------------------------------------------

    def _resolve_one(self, item: _Found, turns: list[Turn]) -> _Found:
        if item.noun in _PLURALS:
            return _plural(item, item.noun, turns)
        if item.noun:
            return _typed(item, item.det, item.noun, turns, self._file_exists)
        if item.phrase.lower() in ("they", "them", "those", "these"):
            return _plural(item, "", turns)
        return _subject(item, turns)

    def _file_exists(self, path: str) -> str | None:
        """The node id of an analyzed file (through the query engine), or None."""
        response = self._run({"type": "FIND_FILE", "target": path, "max_results": 2})
        if response is None:
            return None
        files = [result for result in response.results if getattr(result, "path", None) == path]
        return files[0].node_id if files else None

    # -- names ----------------------------------------------------------------------------------------

    def _check_names(self, result: ResolutionResult, text: str, found: list[_Found]) -> ResolutionResult:
        """A relationship question about a name that several nodes match equally well: ask which one."""
        if not _INTENT.search(text):
            return result
        masked = _mask(text, [(item.start, item.end) for item in found])
        for name in _names(masked)[:MAX_NAMES_CHECKED]:
            candidates = self._ambiguous(name)
            if not candidates:
                continue
            match = re.search(r"`?(?<![\w.])" + re.escape(name) + r"(?![\w])`?", result.question)
            span = match.span() if match else (len(result.question), len(result.question))
            clarification = Clarification(reason="ambiguous_name", phrase=name, candidates=_numbered(candidates))
            result.clarification = clarification
            result.candidates = candidates
            result.pending = PendingClarification(result.question, name, clarification, candidates, span)
            return result
        return result

    def _ambiguous(self, name: str) -> list[ReferencedEntity]:
        """Candidates when Phase 4 target resolution finds several equally good matches for ``name``."""
        try:
            query = Query.model_validate({"type": "FIND_PARENTS", "target": name, "max_results": 1})
            self._queries.execute(query, repository_id=self._repository_id)
        except AmbiguousTargetError as exc:
            return [_candidate(detail) for detail in (exc.details or [])[:MAX_CANDIDATES] if isinstance(detail, dict)
                    and detail.get("node_id")]
        except (TraceError, ValidationError):
            return []
        return []

    def _run(self, fields: dict[str, Any]) -> Any:
        try:
            return self._queries.execute(Query.model_validate(fields), repository_id=self._repository_id)
        except (TraceError, ValidationError):
            return None

    def _clarify_reference(self, result: ResolutionResult, item: _Found, spans: dict[int, tuple[int, int]]
                           ) -> ResolutionResult:
        start, end = spans.get(item.start, (item.start, item.end))
        reason = "ambiguous_reference" if item.ambiguous else "unresolved_reference"
        clarification = Clarification(reason=reason, phrase=item.phrase, candidates=_numbered(item.ambiguous))
        result.clarification = clarification
        result.candidates = item.ambiguous
        if item.ambiguous:
            result.pending = PendingClarification(result.question, item.phrase, clarification, item.ambiguous,
                                                  (start, end), item.possessive)
        return result


# -- finding references -------------------------------------------------------------------------------


def _references(text: str) -> list[_Found]:
    protected = [match.span() for match in _PROTECTED.finditer(text)]

    def free(start: int, end: int) -> bool:
        return not any(start < p_end and p_start < end for p_start, p_end in protected)

    found: list[_Found] = []
    for pattern in (_PLURAL, _TYPED, _PRONOUN):
        for match in pattern.finditer(text):
            if pattern is _TYPED:
                det = match.group("det").lower()
                if det == "the" and match.group("next") is None:
                    continue  # "the function create_app": a name follows, not a reference
                end = match.end("noun")
            else:
                end = match.end()
            start = match.start()
            if not free(start, end) or any(start < item.end and item.start < end for item in found):
                continue
            phrase = text[start:end]
            named = pattern is not _PRONOUN
            found.append(_Found(start, end, phrase, det=match.group("det").lower() if named else "",
                                noun=" ".join(match.group("noun").lower().split()) if named else "",
                                possessive=phrase.lower() == "its"))
    return sorted(found, key=lambda item: item.start)


def _subject(item: _Found, turns: list[Turn]) -> _Found:
    """"it": the subject of the most recent answer that has one; both ends of a path are ambiguous."""
    for position in range(len(turns) - 1, -1, -1):
        turn = turns[position]
        if turn.subject is not None:
            item.entities, item.method, item.from_message_id = [turn.subject], "subject", turn.message_id
            return item
        if turn.ambiguous_subjects:
            older = next((earlier.subject for earlier in reversed(turns[:position]) if earlier.subject), None)
            candidates = list(turn.ambiguous_subjects)
            if older is not None and all(older.node_id != candidate.node_id for candidate in candidates):
                candidates.append(older)
            item.ambiguous = candidates[:MAX_CANDIDATES]
            return item
    item.unresolved = True
    return item


def _typed(item: _Found, det: str, noun: str, turns: list[Turn], file_exists: Any) -> _Found:
    """"this function", "that class", "the above dependency": the most recent entity of that kind."""
    search = list(reversed(turns))
    if det == "the previous":
        search = search[1:]
    for turn in search:
        subject = turn.subject
        if noun in ("file", "module") and subject is not None:
            if subject.kind == "file":
                item.entities, item.method, item.from_message_id = [subject], "typed", turn.message_id
                return item
            if subject.file_path:
                node_id = file_exists(subject.file_path)
                if node_id:
                    item.entities = [file_entity(subject, node_id)]
                    item.method, item.from_message_id = "file_of_subject", turn.message_id
                    return item
        if noun in _GROUP_NOUNS:
            matches = [entity for entity in turn.entities if entity.group in _GROUP_NOUNS[noun]]
        else:
            kinds = _KIND_NOUNS[noun]
            if subject is not None and subject.kind in kinds:
                item.entities, item.method, item.from_message_id = [subject], "typed", turn.message_id
                return item
            matches = [entity for entity in turn.entities if entity.kind in kinds
                       and (subject is None or entity.node_id != subject.node_id)]
            if noun in _ROUTE_NOUNS:
                routes = [entity for entity in matches if _ROUTE_HINTS.search(f"{entity.file_path or ''} {entity.name}")]
                matches = routes or matches
        if len(matches) == 1:
            item.entities, item.method, item.from_message_id = matches, "typed", turn.message_id
            return item
        if len(matches) > 1:
            item.ambiguous = matches[:MAX_CANDIDATES]
            return item
    item.unresolved = True
    return item


def _plural(item: _Found, noun: str, turns: list[Turn]) -> _Found:
    """"those callers", "them": what the most recent answer (that found such nodes) found."""
    groups = _PLURALS.get(noun)
    kinds = _PLURAL_KINDS.get(noun)
    for turn in reversed(turns):
        found = [entity for entity in turn.entities if entity.role == "result"
                 and (groups is None or entity.group in groups) and (kinds is None or entity.kind in kinds)]
        if found:
            item.entities, item.method, item.from_message_id = found[:MAX_GROUP], "group", turn.message_id
            return item
    item.unresolved = True
    return item


def _rewrite(text: str, found: list[_Found]) -> tuple[str, dict[int, tuple[int, int]]]:
    """Replace each resolved reference by its exact target(s). Returns the text and new spans by old start."""
    out: list[str] = []
    spans: dict[int, tuple[int, int]] = {}
    position = shift = 0
    for item in sorted(found, key=lambda entry: entry.start):
        targets = [f"`{target_text(entity)}`" for entity in item.entities]
        replacement = targets[0] if len(targets) == 1 else ", ".join(targets[:-1]) + " and " + targets[-1]
        if item.append:
            replacement = item.phrase + " of " + replacement
        if item.possessive:
            replacement += "'s"
        out.append(text[position:item.start])
        out.append(replacement)
        spans[item.start] = (item.start + shift, item.start + shift + len(replacement))
        shift += len(replacement) - (item.end - item.start)
        position = item.end
    out.append(text[position:])
    return "".join(out), spans


# -- names and clarifications ----------------------------------------------------------------------------


def _mask(text: str, spans: list[tuple[int, int]]) -> str:
    chars = list(text)
    for start, end in spans:
        chars[start:end] = " " * (end - start)
    return "".join(chars)


def _names(text: str) -> list[str]:
    """Names a question asks about: backticked or code-like tokens, and objects of relationship verbs."""
    names: list[str] = []
    for match in re.finditer(r"`([^`\n]+)`", text):
        names.append(match.group(1).strip().removesuffix("()"))
    for match in _CODE_TOKEN.finditer(text):
        token = match.group(1)
        if match.group(2) or "_" in token or "." in token or "::" in token or "/" in token or \
                any(ch.isupper() for ch in token[1:]):
            names.append(token)
    for match in _OBJECT.finditer(text):
        names.append(match.group(1).rstrip("."))
    return [name for name in dict.fromkeys(names) if name and name.lower() not in _NOT_NAMES and len(name) > 1]


def _candidate(detail: dict[str, Any]) -> ReferencedEntity:
    return ReferencedEntity(
        node_id=str(detail["node_id"]), name=str(detail.get("qualified_name") or detail["node_id"]),
        kind=str(detail.get("node_type") or "node"), file_path=detail.get("file_path"),
        start_line=detail.get("start_line"), role="candidate",
    )


def _numbered(candidates: list[ReferencedEntity]) -> list[ClarificationCandidate]:
    return [ClarificationCandidate(number=number, node_id=entity.node_id, name=entity.name, kind=entity.kind,
                                   file_path=entity.file_path, start_line=entity.start_line)
            for number, entity in enumerate(candidates, 1)]


def choose(text: str, pending: PendingClarification) -> ReferencedEntity | None:
    """The candidate a reply to a clarification picks: by number, or by a name or path only it has."""
    candidates = pending.candidates
    match = _CHOICE.match(text)
    if match is not None:
        pick = match.group("pick").lower()
        number = len(candidates) if pick == "last" else _ORDINALS.get(pick) or int(pick)
        return candidates[number - 1] if 1 <= number <= len(candidates) else None
    hits = [candidate for candidate in candidates if any(_mentions(text, token) for token in _tokens(candidate, pending.phrase))]
    return hits[0] if len(hits) == 1 else None


def _tokens(candidate: ReferencedEntity, phrase: str) -> set[str]:
    tokens = {candidate.name, candidate.node_id, target_text(candidate)}
    if candidate.file_path:
        tokens.add(candidate.file_path)
    tokens.update(part for part in re.split(r"[.:/]+", candidate.name) if part.lower() != phrase.lower().strip("`"))
    return {token for token in tokens if token and len(token) > 1}


def _mentions(text: str, token: str) -> bool:
    return re.search(r"(?<![\w./])" + re.escape(token) + r"(?![\w])", text, re.IGNORECASE) is not None


def clarification_text(clarification: Clarification) -> str:
    """The question TRACE asks back, in Markdown."""
    phrase = clarification.phrase
    if clarification.reason == "unresolved_reference":
        return (f"I can't tell what \"{phrase}\" refers to: nothing earlier in this conversation matches it. "
                "Which symbol or file do you mean? Name it, or ask about it first.")
    lines = [f"There are multiple possible targets for `{phrase}`. Which one do you mean?"
             if clarification.reason == "ambiguous_name"
             else f"\"{phrase}\" could refer to more than one thing. Which one do you mean?", ""]
    for candidate in clarification.candidates:
        lines.append(f"{candidate.number}. {describe(_as_entity(candidate))}")
    lines += ["", "Reply with a number, a name or a file path."]
    return "\n".join(lines)


def _as_entity(candidate: ClarificationCandidate) -> ReferencedEntity:
    return ReferencedEntity(node_id=candidate.node_id, name=candidate.name, kind=candidate.kind,
                            file_path=candidate.file_path, start_line=candidate.start_line, role="candidate")
