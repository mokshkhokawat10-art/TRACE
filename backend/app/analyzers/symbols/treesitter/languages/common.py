"""Helpers shared by the language specs."""

from __future__ import annotations

from collections.abc import Callable

from tree_sitter import Node

from app.analyzers.symbols.base import is_constant_name
from app.analyzers.symbols.treesitter.nodes import text
from app.analyzers.symbols.treesitter.walker import Context, Declaration, Walker
from app.models.enums import SymbolType

DECORATOR_TYPES = frozenset({"decorator", "marker_annotation", "annotation", "attribute_list", "attribute"})


def has_token(node: Node, *tokens: str) -> bool:
    """Whether an anonymous token such as ``async`` or ``static`` appears directly under ``node``."""
    return any(not child.is_named and child.type in tokens for child in node.children)


def preceding_decorators(node: Node, types: frozenset[str] = DECORATOR_TYPES) -> list[str]:
    """Decorators written as siblings immediately before ``node`` (TypeScript class members)."""
    found: list[str] = []
    sibling = node.prev_named_sibling
    while sibling is not None and sibling.type in types:
        found.append(text(sibling))
        sibling = sibling.prev_named_sibling
    return list(reversed(found))


def own_decorators(node: Node, types: frozenset[str] = DECORATOR_TYPES) -> list[str]:
    return [text(child) for child in node.named_children if child.type in types]


def variable_type(name: str, context: Context) -> SymbolType:
    """Variables declared in a type body are properties; UPPER_CASE names are constants by convention."""
    if is_constant_name(name):
        return SymbolType.CONSTANT
    return SymbolType.PROPERTY if context.in_type else SymbolType.VARIABLE


def declare_leaf(walker: Walker, context: Context, name: str, symbol_type: SymbolType, node: Node, **extra: object) -> None:
    """Declare a symbol without members (a field, constant or enum member)."""
    if name:
        walker.declare(Declaration(name=name, type=symbol_type, node=node, **extra), context)  # type: ignore[arg-type]


def file_scoped_namespaces(root: Node, walker: Walker, namespace_name: Callable[[Node], str | None]) -> None:
    """Root handler for ``namespace X;`` (C#, PHP): the namespace encloses every later declaration.

    ``namespace_name`` returns the name of a file-scoped namespace node, or None for any other node.
    """
    context = Context()
    nodes = root.named_children
    for index, node in enumerate(nodes):
        name = namespace_name(node)
        if name is None:
            walker.push([node], context)
            continue
        symbol = walker.declare(
            Declaration(name=name, type=SymbolType.MODULE, node=node, end_node=nodes[-1]), Context()
        )
        walker.push(nodes[index + 1 :], walker.body_context(symbol))
        return
