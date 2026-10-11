"""Stale evidence after a re-analysis: refresh what a conversation tracks, and say so.

Every graph build has a new ``analysis_id``. When the repository of a conversation is analyzed again
(``POST /api/graph``, ``refresh_graph``), its earlier answers describe the previous analysis. Before
the next question, TRACE:

* re-checks every entity it tracks for the recent turns in the new graph, through the query engine.
  Node ids are deterministic (file, kind and qualified name), so an entity still exists if its id
  does; its location is updated when lines moved, and it is dropped when the node is gone. Entities of
  older turns are forgotten rather than reused unchecked;
* drops a pending clarification whose candidates changed;
* adds a limitation to the reply: earlier citations and line numbers come from the earlier analysis.

Earlier answers are never rewritten. Each assistant message keeps the ``analysis_id`` it came from, so
a client can mark them, and the conversation context marks them as coming from an earlier analysis.
"""

from __future__ import annotations

from dataclasses import dataclass

from pydantic import ValidationError

from app.chat.history import ConversationState
from app.chat.models import ReferencedEntity
from app.core.exceptions import NodeNotFoundError, TraceError
from app.query.models import NodeRef, Query
from app.services.query_service import QueryService

REFRESHED_TURNS = 10  # recent turns whose entities are re-checked; older ones are forgotten


@dataclass
class StaleReport:
    previous: str
    current: str
    checked: int = 0
    moved: int = 0
    removed: int = 0

    def note(self) -> str:
        return (f"The repository was analyzed again since earlier answers in this conversation (analysis "
                f"{self.previous} -> {self.current}). Their citations and line numbers come from the earlier analysis. "
                f"TRACE re-checked the {self.checked} entities it tracks against the new analysis: {self.moved} "
                f"moved, {self.removed} no longer exist.")


class EntityRefresher:
    def __init__(self, queries: QueryService, repository_id: str) -> None:
        self._queries = queries
        self._repository_id = repository_id
        self._nodes: dict[str, NodeRef | None | object] = {}

    def refresh(self, state: ConversationState, previous: str, current: str) -> StaleReport:
        report = StaleReport(previous, current)
        recent = state.turns[-REFRESHED_TURNS:]
        for turn in state.turns[:-REFRESHED_TURNS]:
            turn.subject, turn.entities, turn.ambiguous_subjects = None, [], []
        for turn in recent:
            turn.subject = self._update(turn.subject, report) if turn.subject else None
            turn.entities = [found for found in (self._update(entity, report) for entity in turn.entities) if found]
            turn.ambiguous_subjects = [found for found in (self._update(entity, report)
                                                           for entity in turn.ambiguous_subjects) if found]
            turn.analysis_id = current
        if state.pending is not None:
            candidates = [self._update(entity, report) for entity in state.pending.candidates]
            state.pending = None if any(found is None for found in candidates) else state.pending
            if state.pending is not None:
                state.pending.candidates = [found for found in candidates if found]
        report.checked = len(self._nodes)
        state.analysis_id = current
        return report

    def _update(self, entity: ReferencedEntity, report: StaleReport) -> ReferencedEntity | None:
        first_check = entity.node_id not in self._nodes
        node = self._lookup(entity.node_id)
        if node is _KEEP:
            return entity
        if node is None:
            report.removed += first_check
            return None
        assert isinstance(node, NodeRef)
        changes = {"name": node.qualified_name, "file_path": node.file_path, "start_line": node.start_line,
                   "end_line": node.end_line}
        # An end line the entity never had (clarification candidates) is filled in, not counted as a move.
        moved = any(getattr(entity, field) != value for field, value in changes.items()
                    if field != "end_line" or entity.end_line is not None)
        report.moved += moved and first_check
        return entity.model_copy(update=changes) if moved or entity.end_line != node.end_line else entity

    def _lookup(self, node_id: str) -> NodeRef | None | object:
        """The node in the current graph (through the query engine), None when it no longer exists, or
        ``_KEEP`` when the lookup does not apply to it (it is then kept as it is)."""
        if node_id not in self._nodes:
            try:
                query = Query.model_validate({"type": "FIND_PARENTS", "target": node_id, "max_results": 1})
                response = self._queries.execute(query, repository_id=self._repository_id)
                self._nodes[node_id] = response.resolved_target.node if response.resolved_target else None
            except NodeNotFoundError:
                self._nodes[node_id] = None
            except (TraceError, ValidationError):
                self._nodes[node_id] = _KEEP
        return self._nodes[node_id]


_KEEP = object()
