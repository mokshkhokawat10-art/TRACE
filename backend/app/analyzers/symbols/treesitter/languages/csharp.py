"""C#: namespaces (block and file-scoped), classes, structs, interfaces, enums,
records, delegates, methods, constructors, local functions, properties and fields.

A base list mixes the base class and interfaces; the linker decides which a
resolved base is.
"""

from __future__ import annotations

from tree_sitter import Node

from app.analyzers.symbols.treesitter.languages.common import declare_leaf, file_scoped_namespaces, variable_type
from app.analyzers.symbols.treesitter.metrics import MetricsConfig
from app.analyzers.symbols.treesitter.nodes import children, field_text, first_child, text, visibility_from
from app.analyzers.symbols.treesitter.parameters import ParameterRule
from app.analyzers.symbols.treesitter.walker import Context, Declaration, LanguageSpec, Walker
from app.models.enums import SymbolModifier, SymbolType

_TYPE_KINDS = {
    "class_declaration": SymbolType.CLASS,
    "record_declaration": SymbolType.CLASS,
    "struct_declaration": SymbolType.STRUCT,
    "interface_declaration": SymbolType.INTERFACE,
    "enum_declaration": SymbolType.ENUM,
}
_BASE_NODES = ("identifier", "qualified_name", "generic_name", "primary_constructor_base_type", "alias_qualified_name")
_FLAGS = (
    ("static", SymbolModifier.STATIC),
    ("abstract", SymbolModifier.ABSTRACT),
    ("readonly", SymbolModifier.READONLY),
)


def _modifiers(node: Node) -> tuple[set[str], list[SymbolModifier], list[str]]:
    words = {text(child) for child in children(node, "modifier")}
    attributes = [text(child) for child in children(node, "attribute_list")]
    return words, [modifier for word, modifier in _FLAGS if word in words], attributes


def _type(node: Node, walker: Walker, context: Context) -> None:
    words, flags, attributes = _modifiers(node)
    symbol_type = _TYPE_KINDS[node.type]
    bases = [
        # ``record R(int X) : Base(X)`` passes constructor arguments to the base type.
        base.named_children[0] if base.type == "primary_constructor_base_type" and base.named_children else base
        for base in children(first_child(node, "base_list"), *_BASE_NODES)
    ]
    body = node.child_by_field_name("body")
    symbol = walker.declare(
        Declaration(
            name=field_text(node, "name"),
            type=symbol_type,
            node=node,
            body=None if symbol_type is SymbolType.ENUM else body,
            visibility=visibility_from(words),
            modifiers=tuple(flags),
            decorators=tuple(attributes),
            # An interface's base list holds only interfaces; elsewhere the target decides.
            extends=tuple(bases) if symbol_type is SymbolType.INTERFACE else (),
            supertypes=() if symbol_type is SymbolType.INTERFACE else tuple(bases),
        ),
        context,
    )
    if symbol_type is SymbolType.ENUM:
        members = walker.body_context(symbol)
        for member in children(body, "enum_member_declaration"):
            declare_leaf(walker, members, field_text(member, "name"), SymbolType.CONSTANT, member)


def _delegate(node: Node, walker: Walker, context: Context) -> None:
    words, _, attributes = _modifiers(node)
    declare_leaf(walker, context, field_text(node, "name"), SymbolType.TYPE, node,
                 visibility=visibility_from(words), decorators=tuple(attributes))


def _method(node: Node, walker: Walker, context: Context) -> None:
    words, flags, attributes = _modifiers(node)
    body = node.child_by_field_name("body")
    if body is None:
        flags.append(SymbolModifier.DECLARATION)
    walker.declare(
        Declaration(
            name=field_text(node, "name"),
            type=context.callable_type("async" in words),
            node=node,
            body=body,
            visibility=visibility_from(words),
            modifiers=tuple(flags),
            decorators=tuple(attributes),
            parameters=node.child_by_field_name("parameters"),
            returns=node.child_by_field_name("returns") or node.child_by_field_name("type"),
        ),
        context,
    )


def _property(node: Node, walker: Walker, context: Context) -> None:
    words, flags, attributes = _modifiers(node)
    declare_leaf(walker, context, field_text(node, "name"), SymbolType.PROPERTY, node,
                 visibility=visibility_from(words), modifiers=tuple(flags), decorators=tuple(attributes))


def _field(node: Node, walker: Walker, context: Context) -> None:
    words, flags, attributes = _modifiers(node)
    declaration = first_child(node, "variable_declaration")
    for declarator in children(declaration, "variable_declarator"):
        name = field_text(declarator, "name")
        symbol_type = SymbolType.CONSTANT if "const" in words else variable_type(name, context)
        declare_leaf(walker, context, name, symbol_type, declarator,
                     visibility=visibility_from(words), modifiers=tuple(flags), decorators=tuple(attributes))


def _namespace(node: Node, walker: Walker, context: Context) -> None:
    walker.declare(
        Declaration(name=field_text(node, "name"), type=SymbolType.MODULE, node=node,
                    body=node.child_by_field_name("body")),
        context,
    )


def _compilation_unit(node: Node, walker: Walker, context: Context) -> None:
    file_scoped_namespaces(
        node, walker, lambda child: field_text(child, "name") if child.type == "file_scoped_namespace_declaration" else None
    )


CSHARP = LanguageSpec(
    grammar="c_sharp",
    handlers={
        "compilation_unit": _compilation_unit,
        **{node_type: _type for node_type in _TYPE_KINDS},
        "delegate_declaration": _delegate,
        "method_declaration": _method,
        "constructor_declaration": _method,
        "destructor_declaration": _method,
        "local_function_statement": _method,
        "property_declaration": _property,
        "field_declaration": _field,
        "namespace_declaration": _namespace,
    },
    metrics=MetricsConfig(
        decisions=frozenset({
            "if_statement", "for_statement", "foreach_statement", "while_statement", "do_statement",
            "switch_section", "catch_clause", "conditional_expression", "switch_expression_arm",
        }),
        logical_types=frozenset({"binary_expression"}),
        nesting=frozenset({
            "if_statement", "for_statement", "foreach_statement", "while_statement", "do_statement",
            "switch_statement", "try_statement", "using_statement", "lock_statement",
        }),
        functions=frozenset({"lambda_expression", "anonymous_method_expression", "local_function_statement"}),
        logical_operators=frozenset({"&&", "||", "??"}),
    ),
    parameter_rules={"parameter": ParameterRule(default_fields=())},
)
