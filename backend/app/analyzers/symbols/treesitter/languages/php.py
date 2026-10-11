"""PHP: namespaces (block and file-scoped), classes, interfaces, traits, enums,
methods, functions, properties and class constants."""

from __future__ import annotations

from tree_sitter import Node

from app.analyzers.symbols.treesitter.languages.common import declare_leaf, file_scoped_namespaces
from app.analyzers.symbols.treesitter.metrics import MetricsConfig
from app.analyzers.symbols.treesitter.nodes import children, field_text, first_child, text, visibility_from
from app.analyzers.symbols.treesitter.parameters import ParameterRule
from app.analyzers.symbols.treesitter.walker import Context, Declaration, LanguageSpec, Walker
from app.models.enums import ParameterKind, SymbolModifier, SymbolType

_TYPE_KINDS = {
    "class_declaration": SymbolType.CLASS,
    "trait_declaration": SymbolType.CLASS,
    "interface_declaration": SymbolType.INTERFACE,
    "enum_declaration": SymbolType.ENUM,
}
_NAMES = ("name", "qualified_name")


def _visibility_and_flags(node: Node) -> tuple[set[str], list[SymbolModifier]]:
    words = {text(child) for child in children(node, "visibility_modifier")}
    flags: list[SymbolModifier] = []
    if first_child(node, "static_modifier") is not None:
        flags.append(SymbolModifier.STATIC)
    if first_child(node, "abstract_modifier") is not None:
        flags.append(SymbolModifier.ABSTRACT)
    if first_child(node, "readonly_modifier") is not None:
        flags.append(SymbolModifier.READONLY)
    return words, flags


def _attributes(node: Node) -> tuple[str, ...]:
    attributes = node.child_by_field_name("attributes")
    return (text(attributes),) if attributes is not None else ()


def _type(node: Node, walker: Walker, context: Context) -> None:
    symbol_type = _TYPE_KINDS[node.type]
    base = first_child(node, "base_clause")
    interfaces = first_child(node, "class_interface_clause")
    extends = children(base, *_NAMES)
    implements = children(interfaces, *_NAMES)
    _, flags = _visibility_and_flags(node)
    body = node.child_by_field_name("body")
    symbol = walker.declare(
        Declaration(
            name=field_text(node, "name"),
            type=symbol_type,
            node=node,
            body=body,
            modifiers=tuple(flags),
            decorators=_attributes(node),
            extends=tuple(extends),
            implements=tuple(implements),
        ),
        context,
    )
    if symbol_type is SymbolType.ENUM:
        members = walker.body_context(symbol)
        for case in children(body, "enum_case"):
            declare_leaf(walker, members, field_text(case, "name"), SymbolType.CONSTANT, case)


def _function(node: Node, walker: Walker, context: Context) -> None:
    words, flags = _visibility_and_flags(node)
    body = node.child_by_field_name("body")
    if body is None:
        flags.append(SymbolModifier.DECLARATION)
    walker.declare(
        Declaration(
            name=field_text(node, "name"),
            type=context.callable_type(),
            node=node,
            body=body,
            visibility=visibility_from(words),
            modifiers=tuple(flags),
            decorators=_attributes(node),
            parameters=node.child_by_field_name("parameters"),
            returns=node.child_by_field_name("return_type"),
        ),
        context,
    )


def _property(node: Node, walker: Walker, context: Context) -> None:
    words, flags = _visibility_and_flags(node)
    for element in children(node, "property_element"):
        variable = element.child_by_field_name("name") or first_child(element, "variable_name")
        declare_leaf(walker, context, text(variable).lstrip("$"), SymbolType.PROPERTY, element,
                     visibility=visibility_from(words), modifiers=tuple(flags))


def _constant(node: Node, walker: Walker, context: Context) -> None:
    words, _ = _visibility_and_flags(node)
    for element in children(node, "const_element"):
        name = first_child(element, "name")
        declare_leaf(walker, context, text(name), SymbolType.CONSTANT, element, visibility=visibility_from(words))


def _namespace(node: Node, walker: Walker, context: Context) -> None:
    body = node.child_by_field_name("body")
    name = field_text(node, "name").replace("\\", ".")
    if body is None or not name:
        walker.push_children(body, context)
        return
    walker.declare(Declaration(name=name, type=SymbolType.MODULE, node=node, body=body), context)


def _program(node: Node, walker: Walker, context: Context) -> None:
    def file_scoped(child: Node) -> str | None:
        if child.type != "namespace_definition" or child.child_by_field_name("body") is not None:
            return None
        return field_text(child, "name").replace("\\", ".") or None

    file_scoped_namespaces(node, walker, file_scoped)


PHP = LanguageSpec(
    grammar="php",
    handlers={
        "program": _program,
        **{node_type: _type for node_type in _TYPE_KINDS},
        "method_declaration": _function,
        "function_definition": _function,
        "property_declaration": _property,
        "const_declaration": _constant,
        "namespace_definition": _namespace,
    },
    metrics=MetricsConfig(
        decisions=frozenset({
            "if_statement", "else_if_clause", "for_statement", "foreach_statement", "while_statement",
            "do_statement", "case_statement", "catch_clause", "conditional_expression",
        }),
        logical_types=frozenset({"binary_expression"}),
        nesting=frozenset({
            "if_statement", "for_statement", "foreach_statement", "while_statement", "do_statement",
            "switch_statement", "try_statement",
        }),
        functions=frozenset({"anonymous_function", "arrow_function"}),
        logical_operators=frozenset({"&&", "||", "and", "or", "??"}),
    ),
    parameter_rules={
        "simple_parameter": ParameterRule(name_fields=("name",), default_fields=("default_value",)),
        "property_promotion_parameter": ParameterRule(name_fields=("name",), default_fields=("default_value",)),
        "variadic_parameter": ParameterRule(kind=ParameterKind.VAR_POSITIONAL, name_fields=("name",)),
    },
)
