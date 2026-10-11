"""Small helpers for reading tree-sitter nodes."""

from __future__ import annotations

import re

from tree_sitter import Node

from app.models.enums import Visibility

_IDENTIFIER = re.compile(r"^[A-Za-z_$][\w$]*$")
_SEPARATORS = re.compile(r"::|\.|\\")

VISIBILITY_WORDS = {
    "public": Visibility.PUBLIC,
    "open": Visibility.PUBLIC,
    "protected": Visibility.PROTECTED,
    "internal": Visibility.INTERNAL,
    "private": Visibility.PRIVATE,
    "fileprivate": Visibility.PRIVATE,
}


def text(node: Node | None) -> str:
    if node is None or node.text is None:
        return ""
    return node.text.decode("utf-8", errors="replace")


def field_text(node: Node, field: str) -> str:
    return text(node.child_by_field_name(field))


def keywords(node: Node) -> set[str]:
    """Anonymous tokens directly under ``node`` (``async``, ``static``, ``default``...)."""
    return {child.type for child in node.children if not child.is_named}


def first_child(node: Node | None, *types: str) -> Node | None:
    if node is None:
        return None
    for child in node.named_children:
        if child.type in types:
            return child
    return None


def children(node: Node | None, *types: str) -> list[Node]:
    if node is None:
        return []
    return [child for child in node.named_children if child.type in types]


def words_in(node: Node | None) -> set[str]:
    """All tokens of a small node such as a ``modifiers`` list, e.g. {"public", "static"}."""
    return set(text(node).split()) if node is not None else set()


def visibility_from(words: set[str]) -> Visibility | None:
    for word in ("private", "fileprivate", "protected", "internal", "public", "open"):
        if word in words:
            return VISIBILITY_WORDS[word]
    return None


def name_parts(node: Node | None) -> tuple[str, ...] | None:
    """Dotted name parts of a type reference: ``Base``, ``ns.Base``, ``ns::Base<T>``, ``App\\Base``.

    Calls such as ``mixin(Base)`` are not type names and yield None.
    """
    raw = text(node).strip()
    if not raw or "(" in raw:
        return None
    for stop in ("<", "["):
        raw = raw.split(stop, 1)[0]
    parts = tuple(part.strip() for part in _SEPARATORS.split(raw) if part.strip())
    if not parts or not all(_IDENTIFIER.match(part) for part in parts):
        return None
    return parts
