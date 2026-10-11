"""Kotlin: classes, interfaces, objects, enums, functions, properties and type aliases.

``suspend`` functions are reported as async. Members of a ``companion object``
are reported as static members of the enclosing class.
"""

from __future__ import annotations

from tree_sitter import Node

from app.analyzers.symbols.treesitter.languages.common import declare_leaf, has_token, variable_type
from app.analyzers.symbols.treesitter.metrics import MetricsConfig
from app.analyzers.symbols.treesitter.nodes import children, field_text, first_child, text, visibility_from, words_in
from app.analyzers.symbols.treesitter.parameters import ParameterRule
from app.analyzers.symbols.treesitter.walker import Context, Declaration, LanguageSpec, Walker
from app.models.enums import SymbolModifier, SymbolType, Visibility
from app.models.symbols import Parameter

_TYPE_NODES = frozenset({"user_type", "nullable_type", "function_type", "parenthesized_type", "non_nullable_type"})


def _modifier_words(node: Node) -> tuple[set[str], list[str]]:
    """Modifier keywords and annotations. Only ``visibility_modifier`` words are visibilities
    (``open`` is an inheritance modifier in Kotlin)."""
    modifiers = first_child(node, "modifiers")
    annotations = [text(child) for child in children(modifiers, "annotation")]
    return words_in(modifiers) - set(" ".join(annotations).split()), annotations


def _visibility(node: Node) -> Visibility | None:
    modifiers = first_child(node, "modifiers")
    return visibility_from({text(child) for child in children(modifiers, "visibility_modifier")})


def _class(node: Node, walker: Walker, context: Context) -> None:
    words, annotations = _modifier_words(node)
    if has_token(node, "interface"):
        symbol_type = SymbolType.INTERFACE
    elif "enum" in words:
        symbol_type = SymbolType.ENUM
    else:
        symbol_type = SymbolType.CLASS
    extends: list[Node] = []
    supertypes: list[Node] = []
    for specifier in children(first_child(node, "delegation_specifiers"), "delegation_specifier"):
        invocation = first_child(specifier, "constructor_invocation")
        if invocation is not None:  # ``: Base()`` calls a superclass constructor
            extends += children(invocation, "user_type")
        else:
            supertypes += [child for child in specifier.named_children if child.type in _TYPE_NODES]
    if symbol_type is SymbolType.INTERFACE:  # an interface can only extend interfaces
        extends, supertypes = extends + supertypes, []
    modifiers = [SymbolModifier.ABSTRACT] if "abstract" in words else []
    symbol = walker.declare(
        Declaration(
            name=field_text(node, "name"),
            type=symbol_type,
            node=node,
            body=first_child(node, "class_body", "enum_class_body"),
            visibility=_visibility(node),
            modifiers=tuple(modifiers),
            decorators=tuple(annotations),
            extends=tuple(extends),
            supertypes=tuple(supertypes),
        ),
        context,
    )
    members = walker.body_context(symbol)
    constructor = first_child(node, "primary_constructor")
    for parameter in children(first_child(constructor, "class_parameters"), "class_parameter"):
        if has_token(parameter, "val", "var"):  # ``class User(val name: String)`` declares a property
            name_node = first_child(parameter, "identifier")
            declare_leaf(walker, members, text(name_node), SymbolType.PROPERTY, parameter)


def _object(node: Node, walker: Walker, context: Context) -> None:
    words, annotations = _modifier_words(node)
    supertypes = [
        child
        for specifier in children(first_child(node, "delegation_specifiers"), "delegation_specifier")
        for child in specifier.named_children
        if child.type in _TYPE_NODES
    ]
    walker.declare(
        Declaration(
            name=field_text(node, "name"),
            type=SymbolType.CLASS,
            node=node,
            body=first_child(node, "class_body"),
            visibility=_visibility(node),
            decorators=tuple(annotations),
            supertypes=tuple(supertypes),
        ),
        context,
    )


def _companion(node: Node, walker: Walker, context: Context) -> None:
    walker.push_children(first_child(node, "class_body"), walker.descend(context, modifiers=(SymbolModifier.STATIC,)))


def _function(node: Node, walker: Walker, context: Context) -> None:
    words, annotations = _modifier_words(node)
    parameters = first_child(node, "function_value_parameters")
    body = first_child(node, "function_body")
    returns = None
    if parameters is not None:
        sibling = parameters.next_named_sibling
        if sibling is not None and sibling.type in _TYPE_NODES:
            returns = sibling
    modifiers = [SymbolModifier.ABSTRACT] if "abstract" in words else []
    if body is None:
        modifiers.append(SymbolModifier.DECLARATION)
    walker.declare(
        Declaration(
            name=field_text(node, "name"),
            type=context.callable_type("suspend" in words),
            node=node,
            body=body,
            visibility=_visibility(node),
            modifiers=tuple(modifiers),
            decorators=tuple(annotations),
            parameters=parameters,
            returns=returns,
        ),
        context,
    )


def _property(node: Node, walker: Walker, context: Context) -> None:
    if context.in_callable:
        return  # local variable
    words, annotations = _modifier_words(node)
    for declaration in children(node, "variable_declaration"):
        name = text(first_child(declaration, "identifier"))
        symbol_type = SymbolType.CONSTANT if "const" in words else variable_type(name, context)
        modifiers = (SymbolModifier.READONLY,) if has_token(node, "val") else ()
        declare_leaf(walker, context, name, symbol_type, node, visibility=_visibility(node),
                     modifiers=modifiers, decorators=tuple(annotations))


def _type_alias(node: Node, walker: Walker, context: Context) -> None:
    declare_leaf(walker, context, field_text(node, "type"), SymbolType.TYPE, node)


def _enum_entry(node: Node, walker: Walker, context: Context) -> None:
    declare_leaf(walker, context, text(first_child(node, "identifier")), SymbolType.CONSTANT, node)


def _parameter(node: Node) -> list[Parameter]:
    name = first_child(node, "identifier")
    annotation = next((child for child in node.named_children if child.type in _TYPE_NODES), None)
    return [Parameter(name=text(name), annotation=text(annotation) if annotation is not None else None)]


KOTLIN = LanguageSpec(
    grammar="kotlin",
    handlers={
        "class_declaration": _class,
        "object_declaration": _object,
        "companion_object": _companion,
        "function_declaration": _function,
        "property_declaration": _property,
        "type_alias": _type_alias,
        "enum_entry": _enum_entry,
    },
    metrics=MetricsConfig(
        decisions=frozenset({
            "if_expression", "for_statement", "while_statement", "do_while_statement", "when_entry", "catch_block",
        }),
        logical_types=frozenset({"binary_expression"}),
        nesting=frozenset({
            "if_expression", "for_statement", "while_statement", "do_while_statement", "when_expression",
            "try_expression",
        }),
        functions=frozenset({"lambda_literal", "anonymous_function", "class_declaration", "object_literal", "function_declaration"}),
        logical_operators=frozenset({"&&", "||", "?:"}),
    ),
    parameter_rules={"parameter": ParameterRule(reader=_parameter)},
)
