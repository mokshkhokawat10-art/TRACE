"""The AI's operation allowlist, and validation of every operation the model asks for.

The model can do exactly one thing: ask TRACE to run read-only queries. Each allowed operation
maps to an existing deterministic Phase 4 query type (or Phase 3 graph statistics). There is no
operation for shell, PowerShell, CMD or Python execution, file reads by path, writes, deletion,
package installation, processes, network requests or repository changes, and an operation name
outside this table is rejected, never interpreted.

Validation happens before anything runs. An operation is rejected when its type is not allowed,
it has unknown or mistyped parameters, a limit is out of the AI bounds, a node id is not in the
selected repository's graph, a path is absolute or leaves the repository, or the Phase 4 ``Query``
model refuses it. Repository identity is never taken from the model: TRACE sets it.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any

from pydantic import ValidationError

from app.graph.knowledge_graph import KnowledgeGraph
from app.query.catalog import SPECS, TargetRule
from app.query.models import Query, QueryType

AI_DEFAULT_MAX_RESULTS = 10
AI_MAX_RESULTS = 25
AI_MAX_DEPTH = 10
AI_MAX_NODES = 10_000  # traversal budget; not exposed to the model
MAX_TARGET_CHARS = 256
MAX_LIST_VALUES = 10
MAX_REASON_CHARS = 200

STATISTICS = "GET_STATISTICS"
PARAMETERS = frozenset({
    "type", "target", "source", "max_depth", "max_results", "relationship_type", "node_type", "file_path",
    "directory", "language", "reason",
})


@dataclass(frozen=True)
class OperationSpec:
    name: str
    query_type: QueryType | None  # None: graph statistics
    target: str  # what the target means, for the model
    description: str


def _spec(query_type: QueryType, target: str, description: str) -> OperationSpec:
    return OperationSpec(query_type.value, query_type, target, description)


Q = QueryType
ALLOWED_OPERATIONS: dict[str, OperationSpec] = {spec.name: spec for spec in (
    _spec(Q.SEARCH_SYMBOLS, "text", "Ranked partial search of symbol names (prefix, word, substring). Use it when "
          "you do not know exact names."),
    _spec(Q.SEARCH_FILES, "text", "Ranked partial search of file paths and names."),
    _spec(Q.SEARCH_CODE, "text", "Static text search in the analyzed source files; every word must be on the line. "
          "Returns matching lines with context."),
    _spec(Q.FIND_SYMBOL, "exact name, qualified name or node id", "Exact symbol lookup."),
    _spec(Q.FIND_CLASS, "exact name (optional with filters)", "Exact class lookup."),
    _spec(Q.FIND_FUNCTION, "exact name (optional with filters)", "Exact function lookup."),
    _spec(Q.FIND_METHOD, "exact name (optional with filters)", "Exact method lookup."),
    _spec(Q.FIND_FILE, "repository-relative path, path suffix or file name", "Exact file lookup."),
    _spec(Q.FIND_REFERENCES, "symbol or file", "Direct uses: calls, imports, inheritance, references, uses."),
    _spec(Q.FIND_CALLERS, "symbol", "What calls the symbol (depth 1; max_depth adds callers of callers)."),
    _spec(Q.FIND_CALLEES, "symbol or file", "What the symbol calls, including external and unresolved calls."),
    _spec(Q.FIND_DEPENDENCIES, "symbol or file", "What it needs, directly and indirectly (default depth 3)."),
    _spec(Q.FIND_DEPENDENTS, "symbol or file", "What needs it, directly and indirectly (default depth 3)."),
    _spec(Q.FIND_CHILDREN, "any node ('.' is the repository root)", "What it contains or defines."),
    _spec(Q.FIND_PARENTS, "any node", "What contains or defines it."),
    _spec(Q.FIND_SUBCLASSES, "class, interface, type or enum", "Types inheriting from or implementing it."),
    _spec(Q.FIND_BASE_CLASSES, "class, interface, type or enum", "Types it inherits from or implements."),
    _spec(Q.FIND_PATH, "source and target: any two nodes", "Shortest relationship path from source to target "
          "(default depth 10)."),
    _spec(Q.FIND_IMPACT, "symbol, file or directory", "POTENTIAL impact of changing it: static dependents, "
          "direct and transitive (default depth 5)."),
    _spec(Q.FIND_UNRESOLVED, "text in the target name (optional)", "Relationships whose target TRACE could not "
          "resolve statically (default: calls)."),
    _spec(Q.FIND_CYCLES, "none", "Dependency cycles between files."),
    _spec(Q.FIND_ORPHANS, "none", "Potentially orphaned functions, classes and files."),
    OperationSpec(STATISTICS, None, "none", "Repository-wide counts: files, symbols, relationships, cycles."),
)}
ALIASES = {"GET_CHILDREN": "FIND_CHILDREN", "GET_PARENTS": "FIND_PARENTS", "STATISTICS": STATISTICS}

_NODE_ID = re.compile(r"^(?:repo|dir|file|symbol)_[0-9a-f]{16}$")
_DRIVE = re.compile(r"^[A-Za-z]:")
# Target text that is never a path: searched text and names. Paths in it cannot reach any file.
_TEXT_TARGETS = frozenset({Q.SEARCH_CODE, Q.SEARCH_SYMBOLS, Q.FIND_UNRESOLVED})
_PATH_TARGETS = frozenset({Q.FIND_FILE, Q.SEARCH_FILES})
_NAME_SEARCHES = frozenset({Q.FIND_SYMBOL, Q.FIND_CLASS, Q.FIND_FUNCTION, Q.FIND_METHOD, Q.SEARCH_SYMBOLS})


@dataclass(frozen=True)
class ValidatedOperation:
    name: str
    query: Query | None  # None for GET_STATISTICS
    target: str | None
    source: str | None
    reason: str | None

    @property
    def key(self) -> str:
        """Identical operations have the same key (used to skip repeats across rounds)."""
        return self.name if self.query is None else self.query.model_dump_json()


@dataclass(frozen=True)
class RejectedOperation:
    type: str
    target: str | None
    source: str | None
    message: str
    reason: str | None = None


def normalize_name(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    name = value.strip().upper().replace("-", "_").replace(" ", "_")
    name = ALIASES.get(name, name)
    return name if name in ALLOWED_OPERATIONS else None


class OperationValidator:
    """Validates model-proposed operations against the allowlist and one repository's graph."""

    def __init__(self, graph: KnowledgeGraph) -> None:
        self._graph = graph

    def validate(self, raw: Any) -> ValidatedOperation | RejectedOperation:
        if not isinstance(raw, dict):
            return RejectedOperation(_shown(raw), None, None, "An operation must be a JSON object.")
        shown_type = _shown(raw.get("type"))
        target, source = _text_or_none(raw.get("target")), _text_or_none(raw.get("source"))
        reason = _text_or_none(raw.get("reason"))
        reason = reason[:MAX_REASON_CHARS] if reason else None

        def reject(message: str) -> RejectedOperation:
            return RejectedOperation(shown_type, _cut(target), _cut(source), message, reason)

        unknown = sorted(str(key) for key in raw if key not in PARAMETERS)
        if unknown:
            return reject(f"Unknown parameter(s) {', '.join(map(repr, unknown[:5]))}; allowed: "
                          f"{', '.join(sorted(PARAMETERS))}.")
        name = normalize_name(raw.get("type"))
        if name is None:
            return reject(f"Operation {shown_type!r} is not allowed. Only TRACE's read-only query operations can "
                          "be used.")
        spec = ALLOWED_OPERATIONS[name]
        problem = self._check_fields(raw, name, spec, target, source)
        if problem is not None:
            return reject(problem)
        if spec.query_type is None:
            return ValidatedOperation(name, None, None, None, reason)
        try:
            query = Query.model_validate(_query_fields(raw, spec.query_type, target, source))
        except ValidationError as exc:
            first = exc.errors(include_url=False)[0]
            where = ".".join(str(part) for part in first.get("loc", ()))
            return reject(f"Invalid {where or 'operation'}: {first.get('msg', 'invalid value')}.")
        return ValidatedOperation(name, query, target, source, reason)

    def _check_fields(self, raw: dict[str, Any], name: str, spec: OperationSpec, target: str | None,
                      source: str | None) -> str | None:
        for field in ("target", "source", "file_path", "directory", "reason"):
            value = raw.get(field)
            if value is not None and not isinstance(value, str):
                return f"{field} must be a string."
        for field in ("relationship_type", "node_type", "language"):
            value = raw.get(field)
            if value is None:
                continue
            values = [value] if isinstance(value, str) else value
            if not isinstance(values, list) or not all(isinstance(item, str) for item in values):
                return f"{field} must be a string or a list of strings."
            if len(values) > MAX_LIST_VALUES:
                return f"{field} takes at most {MAX_LIST_VALUES} values."
        for field, maximum in (("max_depth", AI_MAX_DEPTH), ("max_results", AI_MAX_RESULTS)):
            value = raw.get(field)
            if value is None:
                continue
            if isinstance(value, bool) or not isinstance(value, int):
                return f"{field} must be an integer."
            if not 1 <= value <= maximum:
                return f"{field} must be between 1 and {maximum}, got {value}."

        if spec.query_type is None:
            given = sorted(key for key in raw if key not in ("type", "reason") and raw[key] not in (None, [], ""))
            return f"{name} takes no parameters (got {', '.join(given)})." if given else None

        for field, value in (("target", target), ("source", source)):
            if value is not None and len(value) > MAX_TARGET_CHARS:
                return f"{field} is limited to {MAX_TARGET_CHARS} characters."
        rule = SPECS[spec.query_type].target
        if spec.query_type is Q.FIND_PATH:
            if target is None or source is None:
                return "FIND_PATH needs a source and a target."
        elif source is not None:
            return "source only applies to FIND_PATH."
        if rule is TargetRule.REQUIRED and target is None:
            return f"{name} needs a target."
        if rule is TargetRule.NONE and target is not None:
            return f"{name} takes no target."

        for field, value in (("target", target), ("source", source)):
            if value is None:
                continue
            if _NODE_ID.match(value) and self._graph.node(value) is None:
                return f"{field} {value!r} is not a node of this repository's graph."
            if spec.query_type not in _TEXT_TARGETS:
                checked = value.split("::", 1)[0] if "::" in value else value
                if spec.query_type in _PATH_TARGETS or "::" in value or "/" in checked or "\\" in checked:
                    problem = _unsafe_path(checked)
                    if problem:
                        return f"{field} {problem}"
        for field in ("file_path", "directory"):
            value = _text_or_none(raw.get(field))
            if value is not None:
                if len(value) > MAX_TARGET_CHARS:
                    return f"{field} is limited to {MAX_TARGET_CHARS} characters."
                problem = _unsafe_path(value)
                if problem:
                    return f"{field} {problem}"
        return None


def _query_fields(raw: dict[str, Any], query_type: QueryType, target: str | None, source: str | None) -> dict[str, Any]:
    default_results = min(AI_DEFAULT_MAX_RESULTS, SPECS[query_type].default_max_results)  # FIND_PATH: 1
    fields: dict[str, Any] = {
        "type": query_type, "target": target, "source": source,
        "max_results": raw.get("max_results") or default_results, "max_nodes": AI_MAX_NODES,
    }
    if SPECS[query_type].default_depth is not None and raw.get("max_depth") is not None:
        fields["max_depth"] = raw["max_depth"]
    for field in ("relationship_type", "node_type", "language", "file_path"):
        if raw.get(field) not in (None, [], ""):
            fields[field] = raw[field]
    directory = _text_or_none(raw.get("directory"))
    if directory is not None:
        fields["filters"] = {"directory": directory}
    # Lookups and symbol searches match names, not 'path::QualifiedName' (only relationship targets parse
    # it): the same target is the name, restricted to the file. Chat follow-ups name targets this way.
    if query_type in _NAME_SEARCHES and target and "::" in target:
        file_part, _, name = target.partition("::")
        if file_part.strip() and name.strip():
            fields["target"] = name.strip()
            fields.setdefault("file_path", file_part.strip())
    return fields


def _unsafe_path(path: str) -> str | None:
    """Why a model-supplied path cannot be used, or None. Only repository-relative paths are allowed."""
    text = path.strip()
    if text.startswith(("/", "\\", "~")) or _DRIVE.match(text):
        return f"{path!r} must be a repository-relative path, not an absolute one."
    if ".." in re.split(r"[\\/]", text):
        return f"{path!r} must not contain '..' segments."
    if any(ord(ch) < 32 for ch in text):
        return f"{path!r} must not contain control characters."
    return None


def _text_or_none(value: Any) -> str | None:
    if isinstance(value, str):
        value = value.strip()
        return value or None
    return None


def _shown(value: Any) -> str:
    """An operation name as written, cut short, for messages."""
    return _cut(str(value)) or "?" if value is not None else "?"


def _cut(value: str | None, limit: int = 80) -> str | None:
    if value is None:
        return None
    return value if len(value) <= limit else value[:limit] + "…"


def catalog_text() -> str:
    """The allowlist as the model sees it."""
    lines = []
    for spec in ALLOWED_OPERATIONS.values():
        lines.append(f"- {spec.name} (target: {spec.target}): {spec.description}")
    return "\n".join(lines)
