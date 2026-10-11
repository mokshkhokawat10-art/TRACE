"""Entity continuity: what each answered question was about, taken from TRACE's evidence, not the model.

After every answer, TRACE records a ``Turn``:

* **entities**: the repository nodes in the answer's evidence, cited ones first, with their kind,
  location, and how they were found (``group``: callers, dependents, matches...; ``relationship``);
* **subject**: what a follow-up's "it" means. In order of preference: the single entity the question
  itself referred to ("what calls it?" keeps the subject); the single target that TRACE's
  relationship queries resolved; otherwise the first symbol or file the answer cited (for "where
  is X?" questions). A path question has two ends: they become ``ambiguous_subjects``, so a later
  "it" is asked back instead of guessed.

Everything here comes from evidence items and their provenance (node ids, query types, the
``query_roles`` marker of resolved targets), so follow-ups work the same with any model.
"""

from __future__ import annotations

from app.ai.models import AskResponse, Evidence, EvidenceType
from app.chat.history import Turn
from app.chat.models import EntityRole, ReferencedEntity

# What the nodes a query found are called in conversation ("those callers").
GROUPS = {
    "FIND_CALLERS": "callers", "FIND_CALLEES": "callees", "FIND_REFERENCES": "references",
    "FIND_DEPENDENCIES": "dependencies", "FIND_DEPENDENTS": "dependents", "FIND_CHILDREN": "children",
    "FIND_PARENTS": "parents", "FIND_SUBCLASSES": "subclasses", "FIND_BASE_CLASSES": "base classes",
    "FIND_IMPACT": "impacted", "FIND_PATH": "path", "FIND_UNRESOLVED": "unresolved", "FIND_ORPHANS": "orphans",
    "FIND_CYCLES": "cycle", "SEARCH_SYMBOLS": "matches", "SEARCH_FILES": "matches", "SEARCH_CODE": "matches",
    "FIND_SYMBOL": "matches", "FIND_CLASS": "matches", "FIND_FUNCTION": "matches", "FIND_METHOD": "matches",
    "FIND_FILE": "matches",
}
# Queries whose resolved target is what the question is about.
SUBJECT_QUERIES = frozenset({
    "FIND_CALLERS", "FIND_CALLEES", "FIND_REFERENCES", "FIND_DEPENDENCIES", "FIND_DEPENDENTS", "FIND_CHILDREN",
    "FIND_PARENTS", "FIND_SUBCLASSES", "FIND_BASE_CLASSES", "FIND_IMPACT",
})
_NODE_EVIDENCE = frozenset({
    EvidenceType.SYMBOL, EvidenceType.FILE, EvidenceType.DIRECTORY, EvidenceType.IMPACT, EvidenceType.ORPHAN,
})
_RELATION_EVIDENCE = frozenset({EvidenceType.RELATIONSHIP, EvidenceType.UNRESOLVED})

FUNCTION_KINDS = frozenset({"function", "async_function", "method", "async_method"})
TYPE_KINDS = frozenset({"class", "struct", "interface", "enum", "type"})
VALUE_KINDS = frozenset({"variable", "constant", "property"})
PATH_KINDS = frozenset({"file", "directory", "repository"})


def target_text(entity: ReferencedEntity) -> str:
    """How a question names the entity exactly: 'path::QualifiedName' for a symbol, the path otherwise."""
    if entity.kind in PATH_KINDS or not entity.file_path:
        return entity.name
    return f"{entity.file_path}::{entity.name}"


def describe(entity: ReferencedEntity) -> str:
    """'method AuthService.authenticate (backend/services/auth.py:8-11)'."""
    where = entity.file_path or ""
    if where and entity.start_line:
        where += f":{entity.start_line}" + (f"-{entity.end_line}" if entity.end_line and entity.end_line != entity.start_line
                                           else "")
    if entity.kind in PATH_KINDS:
        return f"{entity.kind} {entity.name}"
    return f"{entity.kind} {entity.name}" + (f" ({where})" if where else "")


def entity(item: Evidence, role: EntityRole, group: str | None = None, relationship: str | None = None,
           source_query: str | None = None) -> ReferencedEntity:
    assert item.node_id is not None
    return ReferencedEntity(
        node_id=item.node_id, name=item.qualified_name or item.name or item.node_id, kind=item.node_type or "node",
        file_path=item.file_path, start_line=item.start_line, end_line=item.end_line, role=role, group=group,
        relationship=relationship, source_query=source_query or (item.source_queries[0] if item.source_queries else None),
    )


def file_entity(subject: ReferencedEntity, node_id: str) -> ReferencedEntity:
    """The file a symbol is defined in ("this file" right after talking about a symbol)."""
    assert subject.file_path is not None
    return ReferencedEntity(node_id=node_id, name=subject.file_path, kind="file", file_path=subject.file_path,
                            role="subject")


def build_turn(message_id: str, response: AskResponse, referred: ReferencedEntity | None, max_entities: int) -> Turn:
    """The turn's entities and subject. ``referred`` is the one entity the question referred to, if any."""
    evidence = response.evidence or []
    nodes: dict[str, Evidence] = {}
    relations: dict[str, Evidence] = {}
    for item in evidence:
        if item.node_id is None:
            continue
        if item.type in _NODE_EVIDENCE and item.node_id not in nodes:
            nodes[item.node_id] = item
        elif item.type in _RELATION_EVIDENCE and item.node_id not in relations:
            relations[item.node_id] = item

    targets: list[str] = []  # nodes that subject queries resolved their target to
    path_ends: list[str] = []
    for item in evidence:
        for role in item.details.get("query_roles", []):
            query = role.split(":", 1)[0]
            if item.node_id and query in SUBJECT_QUERIES and item.node_id not in targets:
                targets.append(item.node_id)
            elif item.node_id and query == "FIND_PATH" and item.node_id not in path_ends:
                path_ends.append(item.node_id)

    def make(node_id: str, role: EntityRole) -> ReferencedEntity | None:
        item = nodes.get(node_id)
        relation = relations.get(node_id)
        if item is None:
            return None
        source = (relation or item).source_queries[0] if (relation or item).source_queries else None
        # Candidates of an ambiguous target carry a note: they are not what the query found.
        found_by_query = relation is not None or not item.details.get("note")
        if role == "subject":  # what the question was about: how other queries reached it is irrelevant
            return entity(item, role, source_query=source)
        group = GROUPS.get(source) if source and found_by_query else None
        return entity(item, role, group, relation.relationship.value if relation and relation.relationship else None,
                      source)

    subject: ReferencedEntity | None = None
    ambiguous: list[ReferencedEntity] = []
    if referred is not None:
        subject = referred.model_copy(update={"role": "subject", "group": None})
    elif len(targets) == 1:
        subject = make(targets[0], "subject")
    elif len(targets) > 1:
        ambiguous = [found for found in (make(node_id, "subject") for node_id in targets) if found]
    elif path_ends:
        ambiguous = [found for found in (make(node_id, "subject") for node_id in path_ends) if found]
    if subject is None and not ambiguous:
        for citation in response.citations:
            item = nodes.get(citation.node_id or "")
            if item is not None and item.type in (EvidenceType.SYMBOL, EvidenceType.FILE):
                subject = make(item.node_id or "", "subject")
                break

    ordered: list[str] = []
    for node_id in [*(c.node_id for c in response.citations), *targets, *path_ends, *nodes]:
        if node_id and node_id in nodes and node_id not in ordered:
            ordered.append(node_id)
    entities: list[ReferencedEntity] = [subject] if subject is not None else []
    cited = {citation.node_id for citation in response.citations}
    for node_id in ordered:
        if subject is not None and node_id == subject.node_id:
            continue
        found = make(node_id, "result" if node_id in relations or _is_result(nodes[node_id]) else "mentioned")
        if found is not None and (found.role == "result" or node_id in cited):
            entities.append(found)
        if len(entities) >= max_entities:
            break
    return Turn(message_id, subject, entities, ambiguous)


def _is_result(item: Evidence) -> bool:
    """A node a query found (not a resolved target, nor a candidate listed by an ambiguous_target error)."""
    if item.details.get("query_roles") or item.details.get("note"):
        return False
    return bool(item.source_queries) and item.source_queries[0] in GROUPS and item.type is not EvidenceType.DIRECTORY
