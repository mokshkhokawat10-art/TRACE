"""Language-agnostic complexity and nesting for tree-sitter function bodies.

Each language supplies the node types that count as decisions and as nesting
blocks. A test checks that every configured name exists in its grammar, so a
typo cannot silently turn into a wrong metric. Nested functions and lambdas
are separate functions and are excluded, as most linters do.
"""

from __future__ import annotations

from dataclasses import dataclass

from tree_sitter import Node

_DEFAULT_CASE_TOKENS = frozenset({"default", "else", "default_keyword"})


@dataclass(frozen=True)
class MetricsConfig:
    decisions: frozenset[str]  # each occurrence adds 1 (if, loops, case, catch, ternary)
    logical_types: frozenset[str]  # binary-expression types checked for a logical operator
    nesting: frozenset[str]  # block types that increase nesting depth
    functions: frozenset[str]  # nested function/lambda types, excluded from the measurement
    logical_operators: frozenset[str] = frozenset({"&&", "||", "and", "or"})
    else_containers: frozenset[str] = frozenset({"else_clause"})

    def node_types(self) -> set[str]:
        return set(self.decisions | self.logical_types | self.nesting | self.functions)


def complexity_and_nesting(body: Node, config: MetricsConfig) -> tuple[int, int]:
    complexity = 1
    deepest = 0
    stack: list[tuple[Node, int]] = [(child, 0) for child in body.named_children]
    while stack:
        node, depth = stack.pop()
        node_type = node.type
        if node_type in config.functions:
            continue
        if node_type in config.decisions and not _is_default_case(node):
            complexity += 1
        elif node_type in config.logical_types and _has_logical_operator(node, config):
            complexity += 1

        if node_type in config.nesting and not _is_else_if(node, config):
            depth += 1
            deepest = max(deepest, depth)
        stack.extend((child, depth) for child in node.named_children)
    return complexity, deepest


def _is_default_case(node: Node) -> bool:
    first = node.child(0)
    return first is not None and first.type in _DEFAULT_CASE_TOKENS


def _has_logical_operator(node: Node, config: MetricsConfig) -> bool:
    return any(not child.is_named and child.type in config.logical_operators for child in node.children)


def _is_else_if(node: Node, config: MetricsConfig) -> bool:
    """``else if`` continues a chain at the same depth instead of nesting deeper."""
    parent = node.parent
    if parent is None:
        return False
    if parent.type in config.else_containers:
        return True
    alternative = parent.child_by_field_name("alternative")
    return alternative is not None and alternative.id == node.id and parent.type == node.type
