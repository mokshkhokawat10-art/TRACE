"""Java: classes, interfaces, enums, records, annotation types, methods, constructors and fields."""

from __future__ import annotations

from tree_sitter import Node

from app.analyzers.symbols.treesitter.languages.common import declare_leaf, variable_type
from app.analyzers.symbols.treesitter.metrics import MetricsConfig
from app.analyzers.symbols.treesitter.nodes import children, field_text, first_child, text, visibility_from, words_in
from app.analyzers.symbols.treesitter.parameters import ParameterRule
from app.analyzers.symbols.treesitter.walker import Context, Declaration, LanguageSpec, Walker
from app.models.enums import ParameterKind, SymbolModifier, SymbolType
from app.models.symbols import Parameter

_ANNOTATIONS = ("marker_annotation", "annotation")
_TYPE_KINDS = {
    "class_declaration": SymbolType.CLASS,
    "record_declaration": SymbolType.CLASS,
    "interface_declaration": SymbolType.INTERFACE,
    "annotation_type_declaration": SymbolType.INTERFACE,
    "enum_declaration": SymbolType.ENUM,
}


def _modifiers(node: Node) -> tuple[set[str], list[str], list[SymbolModifier]]:
    """(modifier words, annotations as written, symbol modifiers) from a declaration's ``modifiers``."""
    modifiers_node = first_child(node, "modifiers")
    words = words_in(modifiers_node) if modifiers_node is not None else set()
    annotations = [text(child) for child in children(modifiers_node, *_ANNOTATIONS)]
    flags = [modifier for word, modifier in (
        ("static", SymbolModifier.STATIC), ("abstract", SymbolModifier.ABSTRACT), ("final", SymbolModifier.READONLY),
    ) if word in words]
    return words, annotations, flags


def _type(node: Node, walker: Walker, context: Context) -> None:
    words, annotations, flags = _modifiers(node)
    if node.type != "class_declaration":
        flags = [flag for flag in flags if flag is not SymbolModifier.READONLY]
    superclass = node.child_by_field_name("superclass")
    interfaces = node.child_by_field_name("interfaces")
    extended = first_child(node, "extends_interfaces")  # interface X extends A, B
    implements = [type_node for type_list in children(interfaces, "type_list") for type_node in type_list.named_children]
    extends = [type_node for type_list in children(extended, "type_list") for type_node in type_list.named_children]
    if superclass is not None and superclass.named_child_count:
        extends.insert(0, superclass.named_children[0])
    symbol_type = _TYPE_KINDS[node.type]
    body = node.child_by_field_name("body")
    symbol = walker.declare(
        Declaration(
            name=field_text(node, "name"),
            type=symbol_type,
            node=node,
            body=None if symbol_type is SymbolType.ENUM else body,
            visibility=visibility_from(words),
            modifiers=tuple(flags),
            decorators=tuple(annotations),
            extends=tuple(extends),
            implements=tuple(implements),
        ),
        context,
    )
    members = walker.body_context(symbol)
    if node.type == "record_declaration":  # record components are fields
        for component in children(node.child_by_field_name("parameters"), "formal_parameter"):
            declare_leaf(walker, members, field_text(component, "name"), SymbolType.PROPERTY, component)
    if symbol_type is SymbolType.ENUM and body is not None:
        for member in body.named_children:
            if member.type == "enum_constant":
                declare_leaf(walker, members, field_text(member, "name"), SymbolType.CONSTANT, member)
            elif member.type == "enum_body_declarations":
                walker.push_children(member, members)


def _method(node: Node, walker: Walker, context: Context) -> None:
    words, annotations, flags = _modifiers(node)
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
            modifiers=tuple(flag for flag in flags if flag is not SymbolModifier.READONLY),
            decorators=tuple(annotations),
            parameters=node.child_by_field_name("parameters"),
            returns=node.child_by_field_name("type"),
        ),
        context,
    )


def _field(node: Node, walker: Walker, context: Context) -> None:
    if not context.in_type:
        return
    words, annotations, flags = _modifiers(node)
    for declarator in node.children_by_field_name("declarator"):
        name = field_text(declarator, "name")
        declare_leaf(
            walker, context, name, variable_type(name, context), declarator,
            visibility=visibility_from(words), modifiers=tuple(flags), decorators=tuple(annotations),
        )


def _anonymous_class(node: Node, walker: Walker, context: Context) -> None:
    """``new Runnable() { ... }``: arguments may hold declarations, the anonymous body is not a named type."""
    walker.push([child for child in node.named_children if child.type != "class_body"], context)


def _spread_parameter(node: Node) -> list[Parameter]:
    declarator = first_child(node, "variable_declarator")
    type_node = next((child for child in node.named_children if child.type != "variable_declarator"), None)
    return [Parameter(
        name=field_text(declarator, "name") if declarator is not None else "",
        kind=ParameterKind.VAR_POSITIONAL,
        annotation=text(type_node) if type_node is not None else None,
    )]


JAVA = LanguageSpec(
    grammar="java",
    handlers={
        **{node_type: _type for node_type in _TYPE_KINDS},
        "method_declaration": _method,
        "constructor_declaration": _method,
        "field_declaration": _field,
        "constant_declaration": _field,
        "object_creation_expression": _anonymous_class,
    },
    metrics=MetricsConfig(
        decisions=frozenset({
            "if_statement", "for_statement", "enhanced_for_statement", "while_statement", "do_statement",
            "switch_label", "catch_clause", "ternary_expression",
        }),
        logical_types=frozenset({"binary_expression"}),
        nesting=frozenset({
            "if_statement", "for_statement", "enhanced_for_statement", "while_statement", "do_statement",
            "switch_expression", "try_statement", "try_with_resources_statement", "synchronized_statement",
        }),
        functions=frozenset({"lambda_expression", "class_body"}),
    ),
    parameter_rules={
        "formal_parameter": ParameterRule(default_fields=()),
        "spread_parameter": ParameterRule(reader=_spread_parameter),
        "receiver_parameter": ParameterRule(receiver=True, reader=lambda node: [Parameter(name="this", annotation=text(node))]),
    },
)
