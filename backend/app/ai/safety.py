"""Hallucination control: TRACE checks the model's answer against its own evidence before returning it.

The model proposes an answer; TRACE verifies it and never upgrades anything:

1. **Citations.** Evidence ids in the answer text (``[E3]``) and in claims must be ids TRACE sent in
   the call that produced the answer. Any other id is dropped (in the text it becomes
   ``[unverified citation]``) and reported. ``citations`` are built from TRACE's evidence records,
   never from file names or line numbers the model wrote.
2. **Code snippets.** A fenced code block must be verbatim from the source excerpts (or code-search
   lines) TRACE sent; otherwise it is removed and reported. Kept blocks are bounded in length.
   **Mentions.** File paths, ``file:line`` references and code names in backticks must exist: a
   file in the repository graph; a line range that overlaps evidence the model was shown for that
   file; a name that is a node of the graph or appears in the evidence text the model saw. Anything
   else is marked ``[not found by TRACE]`` in the text and listed in limitations.
3. **Claims.** A claim stays CONFIRMED only if it cites valid evidence that is certain (confidence
   1.0: not an unresolved target, an inferred binding or a potential impact); a claim that one
   piece of code calls, imports, inherits, uses or reaches another must cite certain relationship,
   path or code evidence (a symbol whose excerpt shows a call is not enough); a claim about what a
   change would affect or break is never confirmed (impact is potential); it names nothing TRACE
   could not find; and it asserts no runtime behavior, which static analysis cannot confirm.
   Otherwise it becomes INFERRED, with ``verified`` false and a note saying why.
4. **Confidence.** One of HIGH, MEDIUM, LOW, INSUFFICIENT_EVIDENCE; never above the model's own;
   INSUFFICIENT_EVIDENCE without evidence; at most LOW with no confirmed claim or no valid citation;
   at most MEDIUM when inferences outnumber confirmed claims; one level lower when TRACE had to
   correct anything.
"""

from __future__ import annotations

import json
import posixpath
import re
from collections.abc import Iterable
from dataclasses import dataclass, field

from app.ai.models import AnswerConfidence, Citation, Claim, ClaimStatus, Evidence, EvidenceType, VerificationReport
from app.ai.parsing import AnswerOutput
from app.graph import ids
from app.graph.knowledge_graph import KnowledgeGraph
from app.models.enums import NodeType

NOT_FOUND = "[not found by TRACE]"
UNVERIFIED_CITATION = "[unverified citation]"
INSUFFICIENT_ANSWER = "I couldn't determine this reliably from TRACE's static analysis."
MAX_MENTIONS = 40  # mentions checked per text
MAX_SNIPPET_LINES = 20  # default lines in one code block of an answer
SNIPPET_REMOVED = "> [code removed: TRACE could not match it to the source excerpts it provided]"
SNIPPET_OMITTED = "> [code omitted: the answer already shows as much source as TRACE allows]"

_FENCE = re.compile(r"^[ \t]{0,3}(?P<fence>`{3,}|~{3,})[^`\n]*$")
_EXCERPT_LINE = re.compile(r"^\s*\d+ \| ?(.*)$")  # how ContextBuilder numbers excerpt lines
_EXCERPT_TITLE = re.compile(r"^\[E\d+\] (\S+) lines \d+-\d+")  # ... and titles each excerpt
_ELISION = re.compile(r"^[\s#/;*\-]*(?:\.\.\.|…)[\s*/;]*$")

_CITATION = re.compile(r"\[\s*(E\d+(?:\s*,\s*E\d+)*)\s*\]")
_BACKTICKED = re.compile(r"`([^`\n]{1,200})`")
_EXTENSIONS = (
    "py|pyi|js|jsx|mjs|cjs|ts|tsx|java|kt|kts|go|rs|rb|php|cs|c|h|cc|cpp|cxx|hpp|hh|swift|scala|m|mm|sh|bash|ps1|"
    "bat|sql|html|htm|css|scss|vue|svelte|md|rst|txt|json|yaml|yml|toml|ini|cfg|xml|gradle|lock"
)
# A path or file name with a known extension, optionally followed by :line or :start-end.
_FILE_REFERENCE = re.compile(
    rf"(?<![\w/.\-])((?:[\w.\-]+/)*[\w\-][\w.\-]*\.(?:{_EXTENSIONS}))(?::(\d+)(?:\s*[-–]\s*(\d+))?)?(?![\w/])",
    re.IGNORECASE,
)
# Technology names that look like file names.
_NOT_FILES = frozenset({
    "node.js", "next.js", "nuxt.js", "vue.js", "react.js", "express.js", "angular.js", "ember.js", "backbone.js",
    "three.js", "d3.js", "chart.js", "nest.js", "deno.js", "socket.io",
})
_IDENTIFIER = re.compile(r"^[A-Za-z_$][\w$]*(?:(?:\.|::)[A-Za-z_$][\w$]*)*$")
# Names that are language keywords or builtins rather than repository facts.
_GENERIC_NAMES = frozenset({
    "none", "true", "false", "null", "undefined", "nil", "self", "this", "cls", "super", "str", "int", "float", "bool",
    "bytes", "dict", "list", "set", "tuple", "object", "type", "any", "void", "string", "number", "boolean", "def",
    "class", "return", "import", "from", "async", "await", "yield", "lambda", "function", "const", "let", "var",
    "new", "if", "else", "for", "while", "try", "except", "raise", "throw", "catch", "pass", "and", "or", "not",
    "exception", "error", "init", "__init__", "main", "get", "post", "put", "patch", "delete",
})
# Claims that one piece of code relates to another: confirmed only by relationship-type evidence.
# Lower-case prose only (code spans are removed first), so a type named `Path` is not a relationship.
_RELATIONSHIP_CLAIM = re.compile(
    r"\b(?:calls?|called|calling|invokes?|invoked|imports?|imported|inherits?|inherited|extends|implements|"
    r"subclass(?:es)?|depends? on|dependents?|dependenc(?:y|ies)|uses|used by|reach(?:es|ed)?|"
    r"path (?:from|to|between))\b"
)
_CODE_SPAN = re.compile(r"`[^`\n]*`")
_RELATIONSHIP_EVIDENCE = frozenset({
    EvidenceType.RELATIONSHIP, EvidenceType.UNRESOLVED, EvidenceType.PATH, EvidenceType.CODE_MATCH, EvidenceType.CYCLE,
})
# Claims about the consequences of a change: impact analysis finds potential impact only.
_IMPACT_CLAIM = re.compile(r"\b(?:affect(?:s|ed|ing)?|break(?:s|ing)?|broken|impact(?:s|ed)?)\b")
# Statements about what happens when code runs. Static analysis can support them, never confirm them.
_RUNTIME = re.compile(
    r"\b(?:at run[- ]?time|during execution|in production|when (?:it|the (?:code|program|app|application|server|"
    r"service|script|request)) (?:runs|is run|executes|is executed|starts|is started|is called)|actually "
    r"(?:runs|executes|happens|connects|returns)|(?:connects?|connected|connection) to (?:the |a |an )?"
    r"(?:database|db|server|network)|(?:database|db) (?:is|will be) (?:used|queried|accessed|opened)|"
    r"will (?:always|never)|is guaranteed|(?:environment variable|config(?:uration)? value)s? (?:is|are) set)\b",
    re.IGNORECASE,
)


@dataclass
class VerifiedAnswer:
    answer: str
    confidence: AnswerConfidence
    claims: list[Claim]
    citations: list[Citation]
    limitations: list[str]
    report: VerificationReport


@dataclass
class _Grounding:
    """What the model was shown in the call that produced the answer."""

    evidence: dict[str, Evidence]  # sent evidence by id
    text: str  # the evidence and source text, for names that are not graph nodes
    ranges: dict[str, list[tuple[int, int]]] = field(default_factory=dict)  # file -> line ranges shown


class AnswerVerifier:
    """Checks one answer against the repository graph and the context of the call that produced it."""

    def __init__(self, graph: KnowledgeGraph, snippet_limits: SnippetLimits | None = None) -> None:
        self._graph = graph
        self._snippets = snippet_limits or SnippetLimits()
        self._files: list[str] | None = None
        self._qualified: set[str] | None = None
        self._suffixes: set[str] | None = None
        self._names: set[str] | None = None

    def verify(self, output: AnswerOutput, sent: Iterable[Evidence], context_text: str,
               shown_ranges: dict[str, list[tuple[int, int]]], *, evidence_total: int) -> VerifiedAnswer:
        sent = list(sent)  # read twice below
        grounding = _Grounding({item.id: item for item in sent}, context_text, _ranges(sent, shown_ranges))
        report = VerificationReport(model_confidence=output.confidence or None)
        invalid: list[str] = []

        answer, report.unverified_snippets = check_snippets(output.answer, grounding.text, self._snippets)
        answer, text_ids = self._check_citations(answer, grounding, invalid)
        answer, unverified = self._check_mentions(answer, grounding)

        claims: list[Claim] = []
        cited: list[str] = list(text_ids)
        for raw in output.claims:
            claim, missing, downgraded = self._claim(raw.text, raw.status, raw.evidence_ids, grounding, invalid)
            claims.append(claim)
            cited.extend(claim.evidence_ids)
            unverified.extend(missing)
            report.downgraded_claims += downgraded
        unverified = list(dict.fromkeys(unverified))

        report.invalid_citations = list(dict.fromkeys(invalid))
        report.unverified_mentions = unverified
        citations = [_citation(grounding.evidence[evidence_id]) for evidence_id in dict.fromkeys(cited)]

        limitations: list[str] = []
        if unverified:
            limitations.append("The answer names something TRACE could not find in the repository or in its "
                               f"evidence; treat it as unverified: {', '.join(unverified[:8])}.")
        if report.invalid_citations:
            limitations.append("The answer cited evidence TRACE never produced; those citations were removed: "
                               f"{', '.join(report.invalid_citations[:8])}.")
        if report.downgraded_claims:
            limitations.append(f"TRACE lowered {report.downgraded_claims} claim(s) from CONFIRMED to INFERRED "
                               "because the evidence does not establish them (see claims[].note).")
        if report.unverified_snippets:
            limitations.append(f"TRACE removed {report.unverified_snippets} code snippet(s) that did not match the "
                               "source excerpts it provided.")

        confidence = self._confidence(output, claims, citations, evidence_total, report)
        if not answer.strip():
            answer = INSUFFICIENT_ANSWER
            confidence = AnswerConfidence.INSUFFICIENT_EVIDENCE
        report.checks = [
            "citations reference evidence sent in this call",
            f"code blocks are verbatim from the source excerpts sent, at most {self._snippets.max_lines} lines each",
            "file paths, line ranges and backticked names exist in the repository or the evidence",
            "CONFIRMED claims rest on certain evidence and assert no runtime behavior",
            "confidence never exceeds the model's own or what the evidence supports",
        ]
        return VerifiedAnswer(answer, confidence, claims, citations, limitations, report)

    # -- citations ------------------------------------------------------------------------------

    @staticmethod
    def _check_citations(text: str, grounding: _Grounding, invalid: list[str]) -> tuple[str, list[str]]:
        found: list[str] = []

        def replace(match: re.Match[str]) -> str:
            ids_ = [part.strip() for part in match.group(1).split(",")]
            valid = [evidence_id for evidence_id in ids_ if evidence_id in grounding.evidence]
            invalid.extend(evidence_id for evidence_id in ids_ if evidence_id not in grounding.evidence)
            found.extend(valid)
            if not valid:
                return UNVERIFIED_CITATION
            return "[" + ", ".join(valid) + "]"

        return _CITATION.sub(replace, text), found

    # -- claims ---------------------------------------------------------------------------------

    def _claim(self, text: str, status_text: str, evidence_ids: list[str], grounding: _Grounding,
               invalid: list[str]) -> tuple[Claim, list[str], bool]:
        """The checked claim, the mentions in it TRACE could not find, and whether it was downgraded."""
        try:
            status = ClaimStatus(status_text.strip().upper())
        except ValueError:
            status = None
        valid = list(dict.fromkeys(evidence_id for evidence_id in evidence_ids if evidence_id in grounding.evidence))
        invalid.extend(evidence_id for evidence_id in evidence_ids if evidence_id not in grounding.evidence)
        text, _ = self._check_citations(text, grounding, invalid)
        text, missing = self._check_mentions(text, grounding)

        if status is not ClaimStatus.CONFIRMED:
            notes = [] if status is not None else ["unrecognized status; treated as INFERRED"]
            if missing:
                notes.append(f"names {', '.join(missing)}, which TRACE could not find")
            claim = Claim(text=text, status=status or ClaimStatus.INFERRED, evidence_ids=valid, verified=not notes,
                          note="; ".join(notes) or None)
            return claim, missing, False
        reasons = []
        cited = [grounding.evidence[evidence_id] for evidence_id in valid]
        prose = _CODE_SPAN.sub(" ", text)  # what the claim says, not the code names it quotes
        if not cited:
            reasons.append("it cites no evidence TRACE produced")
        elif _IMPACT_CLAIM.search(prose):
            reasons.append("impact is potential: TRACE finds what depends on a node, not what a change will break")
        elif _RELATIONSHIP_CLAIM.search(prose):
            related = [item for item in cited if item.type in _RELATIONSHIP_EVIDENCE]
            if not related:
                reasons.append("it asserts a relationship but cites no relationship, path or code evidence")
            elif all(item.confidence < 1.0 for item in related):
                reasons.append("its relationship evidence is not certain (an unresolved target or an inferred binding)")
        elif all(item.confidence < 1.0 for item in cited):
            reasons.append("its evidence is not certain (an unresolved target, an inferred binding or a "
                           "potential impact)")
        if missing:
            reasons.append(f"it names {', '.join(missing)}, which TRACE could not find")
        if _RUNTIME.search(prose):
            reasons.append("static analysis cannot confirm runtime behavior")
        if reasons:
            claim = Claim(text=text, status=ClaimStatus.INFERRED, evidence_ids=valid, verified=False,
                          note="Lowered from CONFIRMED: " + "; ".join(reasons) + ".")
            return claim, missing, True
        return Claim(text=text, status=ClaimStatus.CONFIRMED, evidence_ids=valid, verified=True), missing, False

    # -- mentions -------------------------------------------------------------------------------

    def _check_mentions(self, text: str, grounding: _Grounding) -> tuple[str, list[str]]:
        """Mark mentions TRACE cannot find. Returns the marked text and the mentions, as written."""
        missing = self._unverified_in(text, grounding)
        not_marked = r"(?!\s*" + re.escape(NOT_FOUND) + ")"
        for mention in sorted(missing, key=len, reverse=True):
            if mention.startswith("`"):
                pattern = re.escape(mention) + not_marked
            else:  # a bare path: not part of a longer path or line reference
                pattern = r"(?<![\w/.\-])" + re.escape(mention) + r"(?![\w/:])" + not_marked
            text = re.sub(pattern, lambda match: match.group(0) + " " + NOT_FOUND, text)
        return text, missing

    def _unverified_in(self, text: str, grounding: _Grounding) -> list[str]:
        missing: list[str] = []
        checked = 0
        for match in _FILE_REFERENCE.finditer(text):
            checked += 1
            if checked > MAX_MENTIONS:
                break
            path, start, end = match.group(1), match.group(2), match.group(3)
            if path.lower() in _NOT_FILES:
                continue
            if not self._file_found(path, start, end, grounding):
                begin, finish = match.span()
                quoted = 0 < begin and finish < len(text) and text[begin - 1] == "`" == text[finish]
                missing.append(f"`{match.group(0)}`" if quoted else match.group(0))  # mark after the code span
        for match in _BACKTICKED.finditer(text):
            checked += 1
            if checked > MAX_MENTIONS:
                break
            name = match.group(1).strip()
            if _FILE_REFERENCE.fullmatch(name):
                continue  # checked above
            candidate = name.removesuffix("()")
            if not _IDENTIFIER.match(candidate) or candidate.lower() in _GENERIC_NAMES:
                continue  # an expression, a route, a keyword: not a repository name
            if not self._name_found(candidate, grounding):
                missing.append(match.group(0))
        return list(dict.fromkeys(missing))

    def _file_found(self, path: str, start: str | None, end: str | None, grounding: _Grounding) -> bool:
        files = self._matching_files(path)
        if not files:
            return False
        if start is None:
            return True
        first = int(start)
        last = int(end) if end else first
        if first < 1 or last < first:
            return False
        for file in files:
            node = self._graph.node(ids.file_id(file))
            lines = node.metadata.get("lines") if node is not None else None
            if isinstance(lines, int) and last > lines + 1:
                continue
            if any(range_start <= last and first <= range_end for range_start, range_end in grounding.ranges.get(file, ())):
                return True
        return False

    def _matching_files(self, path: str) -> list[str]:
        normalized = path.replace("\\", "/").removeprefix("./")
        if self._graph.node(ids.file_id(normalized)) is not None:
            return [normalized]
        if self._files is None:
            self._files = [node.qualified_name for node in self._graph.nodes_of_type(NodeType.FILE)]
        folded = normalized.lower()
        return [file for file in self._files
                if file.lower().endswith("/" + folded) or posixpath.basename(file).lower() == folded]

    def _name_found(self, name: str, grounding: _Grounding) -> bool:
        if "::" in name:
            file_part, _, name = name.partition("::")
            if not self._matching_files(file_part):
                return False
        name = name.removeprefix("self.").removeprefix("this.")
        if self._qualified is None:
            self._index_names()
        assert self._qualified is not None and self._suffixes is not None and self._names is not None
        if name in self._qualified or name in self._suffixes or name in self._names:
            return True
        # A dotted module path (app.ai.engine) names a file or directory.
        if "." in name:
            as_path = name.replace(".", "/")
            if self._matching_files(as_path + ".py") or self._matching_files(as_path + "/__init__.py"):
                return True
            if self._graph.node(ids.directory_id(as_path)) is not None:
                return True
        # Names the evidence itself contains: external targets, local variables in excerpts...
        return re.search(r"(?<![\w$])" + re.escape(name) + r"(?![\w$])", grounding.text) is not None

    def _index_names(self) -> None:
        qualified: set[str] = set()
        suffixes: set[str] = set()
        names: set[str] = set()
        for node in self._graph.nodes():
            if not node.node_type.is_symbol:
                continue
            qualified.add(node.qualified_name)
            names.add(node.name)
            parts = node.qualified_name.split(".")
            suffixes.update(".".join(parts[index:]) for index in range(1, len(parts)))
        self._qualified, self._suffixes, self._names = qualified, suffixes, names

    # -- confidence -----------------------------------------------------------------------------

    @staticmethod
    def _confidence(output: AnswerOutput, claims: list[Claim], citations: list[Citation], evidence_total: int,
                    report: VerificationReport) -> AnswerConfidence:
        try:
            proposed = AnswerConfidence(output.confidence.strip().upper())
        except ValueError:
            proposed = AnswerConfidence.LOW
        if proposed is AnswerConfidence.INSUFFICIENT_EVIDENCE or evidence_total == 0:
            return AnswerConfidence.INSUFFICIENT_EVIDENCE
        confirmed = sum(1 for claim in claims if claim.status is ClaimStatus.CONFIRMED)
        uncertain = len(claims) - confirmed
        caps = [proposed]
        if not citations or confirmed == 0:
            caps.append(AnswerConfidence.LOW)
        elif uncertain > confirmed:
            caps.append(AnswerConfidence.MEDIUM)
        confidence = AnswerConfidence.lowest(*caps)
        if (report.invalid_citations or report.unverified_mentions or report.downgraded_claims
                or report.unverified_snippets):
            confidence = confidence.downgraded()
        return confidence


@dataclass(frozen=True)
class SnippetLimits:
    """Bounds on the code an answer may show (``TRACE_AI_MAX_ANSWER_SNIPPET_*``)."""

    max_lines: int = MAX_SNIPPET_LINES  # per code block
    max_characters: int = 3_000  # all code blocks of one answer
    max_files: int = 3  # source files the code blocks may come from


def check_snippets(text: str, context_text: str, limits: SnippetLimits = SnippetLimits()) -> tuple[str, int]:
    """Bound every fenced code block and keep it only if it is verbatim from the source TRACE sent.

    The source is the numbered excerpts (``42 | code``) and code-search lines in the context. Line-number
    prefixes the model copied are dropped, and ``...`` lines mark omissions. A block with any other line
    is replaced by a note. Kept blocks are cut to ``limits.max_lines`` lines; all blocks together to
    ``limits.max_characters`` characters and ``limits.max_files`` source files. Returns the text and how
    many blocks were removed as unverified.
    """
    if "```" not in text and "~~~" not in text:
        return text, 0
    source = _source_lines(context_text)
    lines = text.split("\n")
    out: list[str] = []
    removed = characters = 0
    files: set[str] = set()
    index = 0
    while index < len(lines):
        opening = _FENCE.match(lines[index])
        if opening is None:
            out.append(lines[index])
            index += 1
            continue
        fence = opening.group("fence")
        body: list[str] = []
        index += 1
        while index < len(lines) and not _closes(lines[index], fence):
            body.append(_EXCERPT_LINE.sub(r"\1", lines[index]))
            index += 1
        index += 1  # the closing fence, or past the end of an unclosed block
        code = [line.strip() for line in body if line.strip() and not _ELISION.match(line)]
        if not code:
            continue
        if not all(line in source for line in code):
            out.append(SNIPPET_REMOVED)
            removed += 1
            continue
        block_files = set.intersection(*(source[line] for line in code)) or set.union(*(source[line] for line in code))
        if len(files | block_files) > limits.max_files:
            out.append(SNIPPET_OMITTED)
            continue
        kept: list[str] = []
        for line in body[:limits.max_lines]:
            if characters + len(line) + 1 > limits.max_characters:
                break
            kept.append(line)
            characters += len(line) + 1
        if not any(line.strip() and not _ELISION.match(line) for line in kept):
            out.append(SNIPPET_OMITTED)
            continue
        files |= block_files
        out.extend([opening.group(0), *kept, *(["..."] if len(kept) < len(body) else []), fence])
    return "\n".join(out), removed


def _closes(line: str, fence: str) -> bool:
    stripped = line.strip()
    return len(stripped) >= len(fence) and set(stripped) == {fence[0]}


def _source_lines(context_text: str) -> dict[str, set[str]]:
    """Source lines the model was shown (stripped), with the files they come from: excerpt lines (under
    their ``[E1] path lines a-b`` title) and code-search lines (the evidence item's ``location``)."""
    found: dict[str, set[str]] = {}
    current: str | None = None
    for line in context_text.splitlines():
        title = _EXCERPT_TITLE.match(line)
        if title is not None:
            current = title.group(1)
            continue
        match = _EXCERPT_LINE.match(line)
        if match is not None and current is not None:
            found.setdefault(match.group(1).strip(), set()).add(current)
        elif line.startswith("{"):
            current = None
            try:
                record = json.loads(line)
            except ValueError:
                continue
            if isinstance(record, dict) and record.get("type") == "code_match":
                path = str(record.get("location") or "?").rsplit(":", 1)[0]
                texts = [record.get("text")] + [re.sub(r"^\d+: ", "", item) for item in record.get("context") or []
                                               if isinstance(item, str)]
                for item in texts:
                    if isinstance(item, str) and item.strip():
                        found.setdefault(item.strip(), set()).add(path)
    found.pop("", None)
    return found


def _ranges(sent: Iterable[Evidence], shown: dict[str, list[tuple[int, int]]]) -> dict[str, list[tuple[int, int]]]:
    """Line ranges per file that the model was shown: evidence locations, code-match context, excerpts."""
    ranges: dict[str, list[tuple[int, int]]] = {file: list(spans) for file, spans in shown.items()}
    for item in sent:
        if not item.file_path or item.start_line is None:
            continue
        spans = ranges.setdefault(item.file_path, [])
        start, end = item.start_line, item.end_line or item.start_line
        if item.type is EvidenceType.CODE_MATCH:
            start, end = start - len(item.context), end + len(item.context)
        spans.append((start, end))
        for line in item.details.get("lines", []) if isinstance(item.details.get("lines"), list) else []:
            if isinstance(line, int):
                spans.append((line, line))
    return ranges


def _citation(item: Evidence) -> Citation:
    if item.type in (EvidenceType.RELATIONSHIP, EvidenceType.UNRESOLVED):
        symbol = item.source_name  # the location is where the source side expresses the relationship
    elif item.type in (EvidenceType.SYMBOL, EvidenceType.IMPACT, EvidenceType.ORPHAN) and item.symbol_id:
        symbol = item.qualified_name
    else:
        symbol = None
    return Citation(
        evidence_id=item.id, evidence_type=item.type, file=item.file_path, start_line=item.start_line,
        end_line=item.end_line, symbol=symbol, node_id=item.node_id, source_query=item.source_queries[0],
    )
