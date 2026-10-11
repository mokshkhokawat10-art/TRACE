"""Go: functions, methods (attached to their receiver type), structs and their
fields, interfaces and their methods, other named types, package-level
variables and constants.

Visibility follows Go's rule: capitalised names are exported (public),
others are package-internal. Interface embedding is reported as inheritance;
struct embedding and implicit interface satisfaction are not.
"""

from __future__ import annotations

from tree_sitter import Node

from app.analyzers.symbols.treesitter.languages.common import declare_leaf
from app.analyzers.symbols.treesitter.metrics import MetricsConfig
from app.analyzers.symbols.treesitter.nodes import children, field_text, name_parts, text
from app.analyzers.symbols.treesitter.parameters import ParameterRule
from app.analyzers.symbols.treesitter.walker import Context, Declaration, LanguageSpec, Walker
from app.models.enums import ParameterKind, SymbolModifier, SymbolType, Visibility


def _visibility(name: str) -> Visibility:
    return Visibility.PUBLIC if name[:1].isupper() else Visibility.INTERNAL


def _function(node: Node, walker: Walker, context: Context) -> None:
    owner = None
    receiver = node.child_by_field_name("receiver")
    if receiver is not None:  # func (s *Server) Start(...)
        for declaration in children(receiver, "parameter_declaration"):
            parts = name_parts(declaration.child_by_field_name("type"))
            owner = parts[-1].lstrip("*") if parts else None
            if owner is None:  # ``*Server`` and ``Server[T]`` are not plain names: strip the pointer
                type_text = text(declaration.child_by_field_name("type")).lstrip("*").split("[", 1)[0]
                owner = type_text if type_text.isidentifier() else None
    name = field_text(node, "name")
    walker.declare(
        Declaration(
            name=name,
            type=context.callable_type(owner=owner),
            node=node,
            body=node.child_by_field_name("body"),
            visibility=_visibility(name),
            parameters=node.child_by_field_name("parameters"),
            returns=node.child_by_field_name("result"),
            owner=owner,
        ),
        context,
    )


def _type_spec(node: Node, walker: Walker, context: Context) -> None:
    name = field_text(node, "name")
    type_node = node.child_by_field_name("type")
    kind = type_node.type if type_node is not None else ""
    if node.type == "type_alias" or kind not in ("struct_type", "interface_type"):
        declare_leaf(walker, context, name, SymbolType.TYPE, node, visibility=_visibility(name))
        return
    if kind == "struct_type":
        symbol = walker.declare(Declaration(name=name, type=SymbolType.STRUCT, node=node, visibility=_visibility(name)), context)
        members = walker.body_context(symbol)
        for fields in children(type_node, "field_declaration_list"):
            for field in children(fields, "field_declaration"):
                for field_name in field.children_by_field_name("name"):
                    declare_leaf(walker, members, text(field_name), SymbolType.PROPERTY, field,
                                 visibility=_visibility(text(field_name)))
        return
    embedded = [element.named_children[0] for element in children(type_node, "type_elem") if element.named_child_count == 1]
    symbol = walker.declare(
        Declaration(name=name, type=SymbolType.INTERFACE, node=node, visibility=_visibility(name), extends=tuple(embedded)),
        context,
    )
    members = walker.body_context(symbol)
    for method in children(type_node, "method_elem", "method_spec"):
        method_name = field_text(method, "name")
        walker.declare(
            Declaration(
                name=method_name,
                type=SymbolType.METHOD,
                node=method,
                visibility=_visibility(method_name),
                modifiers=(SymbolModifier.DECLARATION,),
                parameters=method.child_by_field_name("parameters"),
                returns=method.child_by_field_name("result"),
            ),
            members,
        )


def _values(node: Node, walker: Walker, context: Context) -> None:
    """Package-level ``var`` and ``const`` declarations; locals are not symbols."""
    if context.in_callable:
        return
    is_const = node.type == "const_declaration"
    for spec in node.named_children:
        if spec.type not in ("var_spec", "const_spec", "var_spec_list"):
            continue
        specs = children(spec, "var_spec") if spec.type == "var_spec_list" else [spec]
        for item in specs:
            for name_node in item.children_by_field_name("name"):
                name = text(name_node)
                if name == "_":
                    continue
                symbol_type = SymbolType.CONSTANT if is_const else SymbolType.VARIABLE
                declare_leaf(walker, context, name, symbol_type, item, visibility=_visibility(name))


GO = LanguageSpec(
    grammar="go",
    handlers={
        "function_declaration": _function,
        "method_declaration": _function,
        "type_spec": _type_spec,
        "type_alias": _type_spec,
        "var_declaration": _values,
        "const_declaration": _values,
    },
    metrics=MetricsConfig(
        decisions=frozenset({"if_statement", "for_statement", "expression_case", "type_case", "communication_case"}),
        logical_types=frozenset({"binary_expression"}),
        nesting=frozenset({
            "if_statement", "for_statement", "expression_switch_statement", "type_switch_statement", "select_statement",
        }),
        functions=frozenset({"func_literal"}),
    ),
    parameter_rules={
        "parameter_declaration": ParameterRule(name_fields=("name",)),
        "variadic_parameter_declaration": ParameterRule(kind=ParameterKind.VAR_POSITIONAL, name_fields=("name",)),
    },
)
