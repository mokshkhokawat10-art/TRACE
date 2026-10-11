"""ContextBuilder: turns the evidence store into compact, bounded model context.

The model never receives the repository, only the evidence of this question:

* evidence items, one JSON object per line, taken from each operation in turn so a broad search
  cannot crowd out the rest, until ``max_evidence_items``, ``max_files`` or half of
  ``max_context_chars`` is reached;
* numbered source excerpts of the symbols in that evidence (read-only, see ``source``), until
  ``max_source_lines`` or the character budget is reached. Each excerpt has at most
  ``max_snippet_lines`` lines; an excerpt inside one already shown is skipped.

Every item and excerpt is labelled with its evidence id, so the model can cite it and TRACE can
check the citation. Repository text has been redacted; '<' in evidence JSON is escaped and
tag-like text in excerpts is neutralized, so repository content cannot close a block.
"""

from __future__ import annotations

import json
import secrets
from dataclasses import dataclass, field
from typing import Any

from app.ai.evidence import EvidenceStore
from app.ai.models import ContextReport, Evidence, EvidenceType
from app.ai.prompts import neutralize
from app.ai.redaction import Redactor
from app.ai.source import Snippet, SourceReader, is_sensitive_file
from app.core.config import AISettings

EVIDENCE_SHARE = 0.5  # evidence lines may use up to this share of max_context_chars
_EXCERPT_KINDS = frozenset({
    "class", "struct", "interface", "enum", "type", "function", "async_function", "method", "async_method",
    "module", "constant", "variable", "property",
})


@dataclass
class BuiltContext:
    evidence_text: str
    source_text: str
    boundary: str  # random per call: block markers repository text cannot predict
    sent_ids: list[str]
    report: ContextReport
    unavailable_source: dict[str, str] = field(default_factory=dict)  # evidence id -> why no excerpt
    shown_ranges: dict[str, list[tuple[int, int]]] = field(default_factory=dict)  # file -> excerpt line ranges

    @property
    def text(self) -> str:
        """Everything repository-derived the model saw (to ground names the answer mentions)."""
        return self.evidence_text + "\n" + self.source_text


class ContextBuilder:
    def __init__(self, settings: AISettings, reader: SourceReader, redactor: Redactor) -> None:
        self._settings = settings
        self._reader = reader
        self._redactor = redactor

    def build(self, store: EvidenceStore, sensitive_withheld: int = 0) -> BuiltContext:
        settings = self._settings
        evidence_budget = int(settings.max_context_chars * EVIDENCE_SHARE)
        lines: list[str] = []
        sent: list[Evidence] = []
        files: set[str] = set()
        used = 0
        truncated = False
        for item in store.interleaved():
            if len(sent) >= settings.max_evidence_items:
                truncated = True
                break
            if item.file_path and item.file_path not in files and len(files) >= settings.max_files:
                truncated = True
                continue
            line = render_evidence(item)
            if used + len(line) + 1 > evidence_budget:
                truncated = True
                continue
            lines.append(line)
            sent.append(item)
            used += len(line) + 1
            if item.file_path:
                files.add(item.file_path)

        source_parts, source_lines, unavailable, source_truncated, shown = self._excerpts(
            sent, settings.max_context_chars - used)
        evidence_text = "\n".join(lines)
        source_text = "\n\n".join(source_parts)
        characters = len(evidence_text) + len(source_text)
        report = ContextReport(
            evidence_collected=len(store), evidence_sent=len(sent), files=len(files), snippets=len(source_parts),
            source_lines=source_lines, characters=characters, estimated_tokens=characters // 4,
            secrets_redacted=self._redactor.count, sensitive_files_withheld=sensitive_withheld,
            truncated=truncated or source_truncated,
        )
        return BuiltContext(evidence_text, source_text, secrets.token_hex(6), [item.id for item in sent], report,
                            unavailable, shown)

    def _excerpts(self, sent: list[Evidence], budget: int
                  ) -> tuple[list[str], int, dict[str, str], bool, dict[str, list[tuple[int, int]]]]:
        settings = self._settings
        parts: list[str] = []
        shown: dict[str, list[tuple[int, int]]] = {}
        unavailable: dict[str, str] = {}
        total_lines = 0
        truncated = False
        for item in sent:
            if (item.type is not EvidenceType.SYMBOL or item.node_type not in _EXCERPT_KINDS or not item.file_path
                    or item.start_line is None):
                continue
            if is_sensitive_file(item.file_path):
                unavailable[item.id] = "sensitive_file"
                continue
            end_line = item.end_line or item.start_line
            if any(start <= item.start_line and end_line <= end for start, end in shown.get(item.file_path, ())):
                continue  # already inside a larger excerpt
            room = min(settings.max_snippet_lines, settings.max_source_lines - total_lines)
            if room <= 0:
                truncated = True
                break
            excerpt = self._reader.excerpt(item.file_path, item.start_line, end_line, room)
            if isinstance(excerpt, str):
                unavailable[item.id] = excerpt
                continue
            block = render_excerpt(item, excerpt)
            if len(block) + 2 > budget:
                truncated = True
                break
            parts.append(block)
            budget -= len(block) + 2
            total_lines += len(excerpt.lines)
            truncated = truncated or excerpt.truncated
            shown.setdefault(item.file_path, []).append((excerpt.start_line, excerpt.end_line))
        return parts, total_lines, unavailable, truncated, shown


def render_evidence(item: Evidence) -> str:
    """One evidence item as a compact JSON line. '<' is escaped so the text cannot open or close a tag."""
    record: dict[str, Any] = {"id": item.id, "type": item.type.value, "summary": item.summary}
    optional: dict[str, Any] = {
        "location": item.location, "kind": item.node_type, "name": item.qualified_name or item.name,
        "node_id": item.node_id, "relationship": item.relationship.value if item.relationship else None,
        "source": item.source_name, "target": item.target_name,
        "resolution": item.resolution.value if item.resolution else None,
        "binding": item.edge_confidence.value if item.edge_confidence else None,
        "path": " -> ".join(item.path) if item.path else None, "text": item.text,
        "context": item.context or None, "confidence": item.confidence,
        "relevance": item.relevance, "queries": item.source_queries,
    }
    record.update({key: value for key, value in optional.items() if value not in (None, "", [])})
    for key in ("changed_since_analysis", "note"):
        if item.details.get(key):
            record[key] = item.details[key]
    return json.dumps(record, ensure_ascii=False).replace("<", "\\u003c")


def render_excerpt(item: Evidence, excerpt: Snippet) -> str:
    title = f"[{item.id}] {excerpt.file_path} lines {excerpt.start_line}-{excerpt.end_line}"
    if item.qualified_name:
        title += f" ({item.node_type} {item.qualified_name})"
    width = len(str(excerpt.end_line))
    body = [f"{number:>{width}} | {text}" for number, text in enumerate(excerpt.lines, excerpt.start_line)]
    notes = []
    if excerpt.truncated:
        notes.append(f"(excerpt cut at {len(excerpt.lines)} lines; the definition continues to line "
                     f"{item.end_line})")
    if excerpt.changed_since_analysis:
        notes.append("(the file changed since the analysis: these lines may not match the evidence)")
    return neutralize("\n".join([title, *body, *notes]))
