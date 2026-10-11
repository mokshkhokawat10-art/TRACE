"""Reading declared parameters from tree-sitter parameter lists.

Each language maps its parameter node types to a ``ParameterRule``. Names,
types and defaults are copied from the source as written; nothing is inferred.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass

from tree_sitter import Node

from app.analyzers.symbols.base import clip
from app.analyzers.symbols.treesitter.nodes import text
from app.models.enums import ParameterKind
from app.models.symbols import Parameter

_NAME_FIELDS = ("name", "pattern", "declarator")
# Fields and node types that wrap a parameter's name: C pointers, C++ references, rest patterns.
_WRAPPER_FIELDS = ("declarator", "name", "pattern")
_WRAPPER_TYPES = frozenset({"rest_pattern", "reference_declarator", "variadic_declarator", "parenthesized_declarator"})


@dataclass(frozen=True)
class ParameterRule:
    kind: ParameterKind = ParameterKind.POSITIONAL
    name_fields: tuple[str, ...] = _NAME_FIELDS  # empty: the node itself is the name (Ruby identifiers)
    type_fields: tuple[str, ...] = ("type",)
    default_fields: tuple[str, ...] = ("value", "default_value")
    receiver: bool = False  # explicit receiver (Rust ``self``): listed, but not counted as a parameter
    reader: Callable[[Node], list[Parameter]] | None = None  # custom reader for unusual grammars


def read_parameters(nodes: Iterable[Node], rules: Mapping[str, ParameterRule]) -> tuple[list[Parameter], int]:
    """Parameters of the given parameter-list children, and how many count (receivers excluded)."""
    parameters: list[Parameter] = []
    counted = 0
    for node in nodes:
        rule = rules.get(node.type)
        if rule is None:
            continue
        read = rule.reader(node) if rule.reader is not None else _read(node, rule)
        parameters.extend(read)
        if not rule.receiver:
            counted += len(read)
    return parameters, counted


def _read(node: Node, rule: ParameterRule) -> list[Parameter]:
    annotation = _first_field_text(node, rule.type_fields)
    default = _first_field_text(node, rule.default_fields)
    if not rule.name_fields:
        return [Parameter(name=text(node), kind=rule.kind)]
    for field_name in rule.name_fields:
        named = node.children_by_field_name(field_name)
        if named:
            # Go declares several names with one type: ``func f(a, b int)``.
            return [Parameter(name=name_text(item), kind=rule.kind, annotation=annotation, default=default) for item in named]
    if text(node).strip() == "void":  # C ``f(void)`` declares no parameters
        return []
    # Unnamed parameter, e.g. a C prototype ``int f(int)``: keep the type.
    return [Parameter(name="", kind=rule.kind, annotation=annotation or clip(text(node)), default=default)]


def name_text(node: Node) -> str:
    """The identifier inside a parameter name, unwrapping pointers, references and rest patterns."""
    current = node
    for _ in range(8):
        if current.named_child_count == 0:
            return text(current)
        inner = next((current.child_by_field_name(field) for field in _WRAPPER_FIELDS if current.child_by_field_name(field)), None)
        if inner is None and current.type in _WRAPPER_TYPES:
            inner = current.named_children[-1]
        if inner is None:
            break
        current = inner
    # Destructuring patterns such as ``{ a, b }`` have no single name: keep them as written.
    return clip(text(current))


def _first_field_text(node: Node, fields: tuple[str, ...]) -> str | None:
    for field_name in fields:
        child = node.child_by_field_name(field_name)
        if child is not None:
            value = text(child).strip()
            if value.startswith(":"):  # TypeScript type annotations include the colon
                value = value[1:].strip()
            return clip(value) if value else None
    return None
