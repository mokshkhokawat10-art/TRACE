"""Rust: functions, structs, unions, enums, traits, type aliases, constants,
statics, inline modules, and methods from ``impl`` blocks.

Methods in ``impl Type`` are attached to ``Type`` when it is declared in the
same file. ``impl Trait for Type`` adds an ``implements`` use to ``Type``;
supertraits (``trait A: B``) are inheritance.
"""

from __future__ import annotations

from tree_sitter import Node

from app.analyzers.symbols.base import UsageKind
from app.analyzers.symbols.treesitter.languages.common import declare_leaf, variable_type
from app.analyzers.symbols.treesitter.metrics import MetricsConfig
from app.analyzers.symbols.treesitter.nodes import field_text, first_child, name_parts, text
from app.analyzers.symbols.treesitter.parameters import ParameterRule
from app.analyzers.symbols.treesitter.walker import Context, Declaration, LanguageSpec, Walker
from app.models.enums import ParameterKind, SymbolModifier, SymbolType, Visibility
from app.models.symbols import Parameter

_TYPE_KINDS = {
    "struct_item": SymbolType.STRUCT,
    "union_item": SymbolType.STRUCT,
    "enum_item": SymbolType.ENUM,
    "trait_item": SymbolType.INTERFACE,
}


def _visibility(node: Node) -> Visibility | None:
    modifier = first_child(node, "visibility_modifier")
    if modifier is None:
        return None
    return Visibility.PUBLIC if text(modifier) == "pub" else Visibility.INTERNAL  # pub(crate), pub(super)...


def _attributes(node: Node) -> tuple[str, ...]:
    """``#[derive(...)]`` and other outer attributes written directly above the item."""
    found: list[str] = []
    sibling = node.prev_named_sibling
    while sibling is not None and sibling.type == "attribute_item":
        found.append(text(sibling))
        sibling = sibling.prev_named_sibling
    return tuple(reversed(found))


def _function(node: Node, walker: Walker, context: Context) -> None:
    modifiers_node = first_child(node, "function_modifiers")
    is_async = modifiers_node is not None and "async" in text(modifiers_node).split()
    body = node.child_by_field_name("body")
    modifiers: list[SymbolModifier] = [] if body is not None else [SymbolModifier.DECLARATION]
    parameters = node.child_by_field_name("parameters")
    in_impl = context.owner is not None or context.in_type
    if in_impl and first_child(parameters, "self_parameter") is None:
        modifiers.append(SymbolModifier.STATIC)  # an associated function such as ``Type::new``
    walker.declare(
        Declaration(
            name=field_text(node, "name"),
            type=context.callable_type(is_async),
            node=node,
            body=body,
            visibility=_visibility(node),
            modifiers=tuple(modifiers),
            decorators=_attributes(node),
            parameters=parameters,
            returns=node.child_by_field_name("return_type"),
        ),
        context,
    )


def _type(node: Node, walker: Walker, context: Context) -> None:
    symbol_type = _TYPE_KINDS[node.type]
    body = node.child_by_field_name("body")
    bounds = node.child_by_field_name("bounds")
    supertraits = [child for child in bounds.named_children if name_parts(child)] if bounds is not None else []
    symbol = walker.declare(
        Declaration(
            name=field_text(node, "name"),
            type=symbol_type,
            node=node,
            body=body if symbol_type is SymbolType.INTERFACE else None,
            visibility=_visibility(node),
            decorators=_attributes(node),
            extends=tuple(supertraits),
        ),
        context,
    )
    members = walker.body_context(symbol)
    for member in body.named_children if body is not None and symbol_type is not SymbolType.INTERFACE else []:
        if member.type == "field_declaration":
            declare_leaf(walker, members, field_text(member, "name"), SymbolType.PROPERTY, member, visibility=_visibility(member))
        elif member.type == "enum_variant":
            declare_leaf(walker, members, field_text(member, "name"), SymbolType.CONSTANT, member)


def _impl(node: Node, walker: Walker, context: Context) -> None:
    parts = name_parts(node.child_by_field_name("type"))
    owner = parts[-1] if parts else None
    if owner is None:
        return  # ``impl<T> Trait for &T`` and similar: no single named owner
    trait = node.child_by_field_name("trait")
    if trait is not None:
        walker.defer_type_use(owner, UsageKind.IMPLEMENTS, trait)
    walker.push_children(node.child_by_field_name("body"), walker.descend(context, owner=owner, in_callable=False))


def _value(node: Node, walker: Walker, context: Context) -> None:
    if context.in_callable:
        return
    name = field_text(node, "name")
    symbol_type = SymbolType.CONSTANT if node.type == "const_item" else variable_type(name, context)
    modifiers = (SymbolModifier.STATIC,) if node.type == "static_item" else ()
    declare_leaf(walker, context, name, symbol_type, node, visibility=_visibility(node), modifiers=modifiers)


def _type_alias(node: Node, walker: Walker, context: Context) -> None:
    declare_leaf(walker, context, field_text(node, "name"), SymbolType.TYPE, node, visibility=_visibility(node))


def _module(node: Node, walker: Walker, context: Context) -> None:
    body = node.child_by_field_name("body")
    if body is None:
        return  # ``mod name;`` loads another file (an import, handled in Phase 1)
    walker.declare(
        Declaration(name=field_text(node, "name"), type=SymbolType.MODULE, node=node, body=body, visibility=_visibility(node)),
        context,
    )


RUST = LanguageSpec(
    grammar="rust",
    handlers={
        "function_item": _function,
        "function_signature_item": _function,
        **{node_type: _type for node_type in _TYPE_KINDS},
        "impl_item": _impl,
        "const_item": _value,
        "static_item": _value,
        "type_item": _type_alias,
        "mod_item": _module,
    },
    metrics=MetricsConfig(
        decisions=frozenset({
            "if_expression", "for_expression", "while_expression", "loop_expression", "match_arm",
        }),
        logical_types=frozenset({"binary_expression"}),
        nesting=frozenset({"if_expression", "for_expression", "while_expression", "loop_expression", "match_expression"}),
        functions=frozenset({"closure_expression", "function_item"}),
    ),
    parameter_rules={
        "parameter": ParameterRule(name_fields=("pattern",)),
        "self_parameter": ParameterRule(receiver=True, reader=lambda node: [Parameter(name=text(node))]),
        "variadic_parameter": ParameterRule(
            reader=lambda node: [Parameter(name=text(node), kind=ParameterKind.VAR_POSITIONAL)]
        ),
    },
)
