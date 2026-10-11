"""Swift: classes, structs, enums, actors, protocols, extensions, functions,
initializers, properties and type aliases.

Members declared in an ``extension`` are attached to the extended type when it
is declared in the same file; the extension's conformances become uses of that type.
An inheritance clause mixes a superclass and protocols; the linker decides which
a resolved base is.
"""

from __future__ import annotations

from tree_sitter import Node

from app.analyzers.symbols.base import UsageKind, is_constant_name
from app.analyzers.symbols.treesitter.languages.common import declare_leaf, has_token
from app.analyzers.symbols.treesitter.metrics import MetricsConfig
from app.analyzers.symbols.treesitter.nodes import children, first_child, name_parts, text, visibility_from, words_in
from app.analyzers.symbols.treesitter.parameters import ParameterRule
from app.analyzers.symbols.treesitter.walker import Context, Declaration, LanguageSpec, Walker
from app.models.enums import SymbolModifier, SymbolType
from app.models.symbols import Parameter

_KEYWORD_TYPES = {
    "class": SymbolType.CLASS,
    "actor": SymbolType.CLASS,
    "struct": SymbolType.STRUCT,
    "enum": SymbolType.ENUM,
}


def _modifiers(node: Node) -> tuple[set[str], list[str]]:
    modifiers = first_child(node, "modifiers")
    attributes = [text(child) for child in children(modifiers, "attribute")]
    return words_in(modifiers) - set(" ".join(attributes).split()), attributes


def _supertypes(node: Node) -> list[Node]:
    return [
        inherited
        for specifier in children(node, "inheritance_specifier")
        for inherited in specifier.children_by_field_name("inherits_from")
    ]


def _type(node: Node, walker: Walker, context: Context) -> None:
    keyword = next((child.type for child in node.children if not child.is_named and child.type in (*_KEYWORD_TYPES, "extension")), None)
    body = node.child_by_field_name("body")
    if keyword == "extension":
        parts = name_parts(node.child_by_field_name("name"))
        if not parts:
            return
        owner = parts[-1]
        for supertype in _supertypes(node):
            walker.defer_type_use(owner, UsageKind.SUPERTYPE, supertype)
        walker.push_children(body, walker.descend(context, owner=owner, in_type=False, in_callable=False))
        return
    if keyword is None:
        return
    words, attributes = _modifiers(node)
    walker.declare(
        Declaration(
            name=text(node.child_by_field_name("name")),
            type=_KEYWORD_TYPES[keyword],
            node=node,
            body=body,
            visibility=visibility_from(words),
            modifiers=(SymbolModifier.READONLY,) if "final" in words else (),
            decorators=tuple(attributes),
            supertypes=tuple(_supertypes(node)),
        ),
        context,
    )


def _protocol(node: Node, walker: Walker, context: Context) -> None:
    words, attributes = _modifiers(node)
    walker.declare(
        Declaration(
            name=text(node.child_by_field_name("name")),
            type=SymbolType.INTERFACE,
            node=node,
            body=node.child_by_field_name("body"),
            visibility=visibility_from(words),
            decorators=tuple(attributes),
            extends=tuple(_supertypes(node)),
        ),
        context,
    )


def _function(node: Node, walker: Walker, context: Context) -> None:
    words, attributes = _modifiers(node)
    if node.type == "init_declaration":
        name = "init"
    elif node.type == "deinit_declaration":
        name = "deinit"
    else:
        names = node.children_by_field_name("name")
        name = text(names[0]) if names else ""
    returns = _after_token(node, "->")
    body = node.child_by_field_name("body")
    modifiers: list[SymbolModifier] = []
    if words & {"static", "class"}:
        modifiers.append(SymbolModifier.STATIC)
    if body is None:
        modifiers.append(SymbolModifier.DECLARATION)
    parameters = children(node, "parameter")
    walker.declare(
        Declaration(
            name=name,
            type=SymbolType.METHOD if context.owner else context.callable_type(has_token(node, "async")),
            node=node,
            body=body,
            visibility=visibility_from(words),
            modifiers=tuple(modifiers),
            decorators=tuple(attributes),
            parameter_nodes=parameters,
            returns=returns,
            signature=_signature(node, returns),
        ),
        context,
    )


def _property(node: Node, walker: Walker, context: Context) -> None:
    if context.in_callable:
        return
    words, attributes = _modifiers(node)
    in_type = context.in_type or context.owner is not None
    for pattern in node.children_by_field_name("name"):
        identifier = pattern.child_by_field_name("bound_identifier") or first_child(pattern, "simple_identifier")
        name = text(identifier) if identifier is not None else text(pattern)
        if not name.isidentifier():
            continue
        if is_constant_name(name):
            symbol_type = SymbolType.CONSTANT
        else:
            symbol_type = SymbolType.PROPERTY if in_type else SymbolType.VARIABLE
        modifiers = [SymbolModifier.READONLY] if _binding_keyword(node) == "let" else []
        if words & {"static", "class"}:
            modifiers.append(SymbolModifier.STATIC)
        declare_leaf(walker, context, name, symbol_type, node, visibility=visibility_from(words),
                     modifiers=tuple(modifiers), decorators=tuple(attributes))


def _typealias(node: Node, walker: Walker, context: Context) -> None:
    names = node.children_by_field_name("name")
    declare_leaf(walker, context, text(names[0]) if names else "", SymbolType.TYPE, node)


def _enum_entry(node: Node, walker: Walker, context: Context) -> None:
    for name in node.children_by_field_name("name"):
        declare_leaf(walker, context, text(name), SymbolType.CONSTANT, node)


def _binding_keyword(node: Node) -> str | None:
    pattern = first_child(node, "value_binding_pattern")
    return text(pattern).split()[0] if pattern is not None and text(pattern) else None


def _after_token(node: Node, token: str) -> Node | None:
    """The named child right after an anonymous token, e.g. the return type after ``->``."""
    seen = False
    for child in node.children:
        if seen and child.is_named:
            return child
        if not child.is_named and child.type == token:
            seen = True
    return None


def _signature(node: Node, returns: Node | None) -> str | None:
    """From ``(`` to the end of the return type (or ``)``), as written."""
    opening = next((child for child in node.children if child.type == "("), None)
    closing = next((child for child in reversed(node.children) if child.type == ")"), None)
    if opening is None or closing is None:
        return None
    end = returns.end_byte if returns is not None and returns.start_byte > closing.end_byte else closing.end_byte
    source = node.text or b""
    return source[opening.start_byte - node.start_byte : end - node.start_byte].decode("utf-8", errors="replace")


def _parameter(node: Node) -> list[Parameter]:
    names = node.children_by_field_name("name")  # the grammar labels both the name and its type "name"
    name = next((text(child) for child in names if child.type == "simple_identifier"), "")
    annotation = next((text(child) for child in names if child.type != "simple_identifier"), None)
    return [Parameter(name=name, annotation=annotation)]


SWIFT = LanguageSpec(
    grammar="swift",
    handlers={
        "class_declaration": _type,
        "protocol_declaration": _protocol,
        "function_declaration": _function,
        "protocol_function_declaration": _function,
        "init_declaration": _function,
        "deinit_declaration": _function,
        "property_declaration": _property,
        "protocol_property_declaration": _property,
        "typealias_declaration": _typealias,
        "enum_entry": _enum_entry,
    },
    metrics=MetricsConfig(
        decisions=frozenset({
            "if_statement", "guard_statement", "for_statement", "while_statement", "repeat_while_statement",
            "switch_entry", "catch_block", "ternary_expression", "conjunction_expression", "disjunction_expression",
        }),
        logical_types=frozenset(),
        nesting=frozenset({
            "if_statement", "guard_statement", "for_statement", "while_statement", "repeat_while_statement",
            "switch_statement", "do_statement",
        }),
        functions=frozenset({"lambda_literal", "function_declaration", "class_declaration"}),
    ),
    parameter_rules={"parameter": ParameterRule(reader=_parameter)},
)
