"""C and C++: functions, prototypes, structs, unions, enums, typedefs, globals,
and for C++ also classes, namespaces, methods (inline and ``Type::method``
definitions), fields, access sections and base classes.

Preprocessor macros are not symbols. Declarations inside ``#if`` blocks are
reported as written, whichever branch a build would select.
"""

from __future__ import annotations

import re

from tree_sitter import Node

from app.analyzers.symbols.treesitter.languages.common import declare_leaf, has_token, variable_type
from app.analyzers.symbols.treesitter.metrics import MetricsConfig
from app.analyzers.symbols.treesitter.nodes import children, field_text, text, visibility_from
from app.analyzers.symbols.treesitter.parameters import ParameterRule, name_text
from app.analyzers.symbols.treesitter.walker import Context, Declaration, LanguageSpec, Walker
from app.models.enums import ParameterKind, SymbolModifier, SymbolType, Visibility
from app.models.symbols import Parameter

_RECORDS = {
    "struct_specifier": SymbolType.STRUCT,
    "union_specifier": SymbolType.STRUCT,
    "class_specifier": SymbolType.CLASS,
    "enum_specifier": SymbolType.ENUM,
}
_BASE_TYPES = frozenset({"type_identifier", "qualified_identifier", "template_type"})
_TEMPLATE_ARGUMENTS = re.compile(r"<[^<>]*>")
_DECLARATOR_WRAPPERS = frozenset({"pointer_declarator", "reference_declarator", "parenthesized_declarator", "attributed_declarator"})


def _function_declarator(node: Node | None) -> Node | None:
    """The ``function_declarator`` inside pointer/reference wrappers, if ``node`` declares a function."""
    for _ in range(8):
        if node is None:
            return None
        if node.type == "function_declarator":
            return node
        if node.type not in _DECLARATOR_WRAPPERS:
            return None
        node = node.child_by_field_name("declarator") or (node.named_children[-1] if node.named_children else None)
    return None


def _split_qualified(node: Node | None) -> tuple[str, str | None]:
    """``ns::Type<T>::method`` -> ("method", "ns.Type"); a plain name has no owner."""
    raw = text(node)
    while _TEMPLATE_ARGUMENTS.search(raw):
        raw = _TEMPLATE_ARGUMENTS.sub("", raw)
    parts = [part.strip() for part in raw.split("::") if part.strip()]
    if not parts:
        return "", None
    return parts[-1], (".".join(parts[:-1]) or None)


def _function(node: Node, walker: Walker, context: Context) -> None:
    """Function definitions, and prototypes (``declaration``/``field_declaration`` of a function)."""
    declarators = node.children_by_field_name("declarator")
    function = _function_declarator(declarators[0]) if len(declarators) == 1 else None
    if function is None:
        _variables(node, walker, context)
        return
    if context.in_callable and node.type != "function_definition":
        return  # a local prototype inside a function body
    name, owner = _split_qualified(function.child_by_field_name("declarator"))
    body = node.child_by_field_name("body")
    modifiers: list[SymbolModifier] = []
    if any(text(child) == "static" for child in children(node, "storage_class_specifier")):
        modifiers.append(SymbolModifier.STATIC)
    if body is None:
        modifiers.append(SymbolModifier.DECLARATION)
    if has_token(node, "virtual") and node.child_by_field_name("default_value") is not None:
        modifiers.append(SymbolModifier.ABSTRACT)  # pure virtual: ``virtual void run() = 0;``
    walker.declare(
        Declaration(
            name=name,
            type=context.callable_type(owner=owner),
            node=node,
            body=body,
            visibility=_member_visibility(context),
            modifiers=tuple(modifiers),
            parameters=function.child_by_field_name("parameters"),
            returns=node.child_by_field_name("type"),
            owner=owner if not context.in_type else None,
        ),
        context,
    )


def _variables(node: Node, walker: Walker, context: Context) -> None:
    """Globals (``declaration``) and fields (``field_declaration``); locals are not symbols."""
    if context.in_callable:
        return
    type_node = node.child_by_field_name("type")
    if type_node is not None and type_node.type in _RECORDS:
        _record(type_node, walker, context)  # ``struct point { ... } origin;``
    is_const = any(text(child) == "const" for child in children(node, "type_qualifier"))
    for declarator in node.children_by_field_name("declarator"):
        target = declarator.child_by_field_name("declarator") if declarator.type == "init_declarator" else declarator
        if target is None or _function_declarator(target) is not None:
            continue
        name = name_text(target)
        if not name.isidentifier():
            continue
        modifiers = (SymbolModifier.READONLY,) if is_const else ()
        declare_leaf(walker, context, name, variable_type(name, context), declarator,
                     visibility=_member_visibility(context), modifiers=modifiers)


def _record(node: Node, walker: Walker, context: Context, name: str | None = None) -> None:
    body = node.child_by_field_name("body")
    if body is None:
        return  # a use such as ``struct node *next`` or a forward declaration
    name = name or _split_qualified(node.child_by_field_name("name"))[0]
    if not name:
        return  # anonymous struct/union: no stable name to report
    symbol_type = _RECORDS[node.type]
    bases = [
        child
        for clause in children(node, "base_class_clause")
        for child in clause.named_children
        if child.type in _BASE_TYPES
    ]
    symbol = walker.declare(
        Declaration(
            name=name,
            type=symbol_type,
            node=node,
            body=None if symbol_type is SymbolType.ENUM else body,
            visibility=_member_visibility(context),
            extends=tuple(bases),
        ),
        context,
    )
    if symbol_type is SymbolType.ENUM:
        members = walker.body_context(symbol)
        for enumerator in children(body, "enumerator"):
            declare_leaf(walker, members, field_text(enumerator, "name"), SymbolType.CONSTANT, enumerator)


def _typedef(node: Node, walker: Walker, context: Context) -> None:
    type_node = node.child_by_field_name("type")
    names = [name_text(declarator) for declarator in node.children_by_field_name("declarator")]
    names = [name for name in names if name.isidentifier()]
    if type_node is not None and type_node.type in _RECORDS and type_node.child_by_field_name("body") is not None:
        record_name = _split_qualified(type_node.child_by_field_name("name"))[0]
        if not record_name and names:
            record_name = names.pop(0)  # ``typedef struct { ... } Point;`` names the struct
        _record(type_node, walker, context, name=record_name)
        names = [name for name in names if name != record_name]
    for name in names:
        declare_leaf(walker, context, name, SymbolType.TYPE, node)


def _alias(node: Node, walker: Walker, context: Context) -> None:
    declare_leaf(walker, context, field_text(node, "name"), SymbolType.TYPE, node)


def _namespace(node: Node, walker: Walker, context: Context) -> None:
    name = field_text(node, "name").replace("::", ".")
    body = node.child_by_field_name("body")
    if not name:  # anonymous namespace: its declarations belong to the file
        walker.push_children(body, context)
        return
    walker.declare(Declaration(name=name, type=SymbolType.MODULE, node=node, body=body), context)


def _access(node: Node, walker: Walker, context: Context) -> None:
    context.state["access"] = text(node).rstrip(":").strip()


def _member_visibility(context: Context) -> Visibility | None:
    """C++ access sections; members default to private in a class and public in a struct."""
    if not context.in_type or context.parent is None:
        return None
    access = context.state.get("access")
    if isinstance(access, str):
        return visibility_from({access})
    if context.parent.language != "C++":
        return None
    return Visibility.PRIVATE if context.parent.symbol_type is SymbolType.CLASS else Visibility.PUBLIC


_C_HANDLERS = {
    "function_definition": _function,
    "declaration": _function,
    "field_declaration": _function,
    "type_definition": _typedef,
    **{node_type: _record for node_type in _RECORDS if node_type != "class_specifier"},
}
_CPP_HANDLERS = {
    **_C_HANDLERS,
    "class_specifier": _record,
    "namespace_definition": _namespace,
    "alias_declaration": _alias,
    "access_specifier": _access,
}

_PARAMETERS = {
    "parameter_declaration": ParameterRule(name_fields=("declarator",)),
    "optional_parameter_declaration": ParameterRule(name_fields=("declarator",), default_fields=("default_value",)),
    "variadic_parameter": ParameterRule(reader=lambda node: [Parameter(name="...", kind=ParameterKind.VAR_POSITIONAL)]),
    "variadic_parameter_declaration": ParameterRule(kind=ParameterKind.VAR_POSITIONAL, name_fields=("declarator",)),
}

_C_DECISIONS = frozenset({
    "if_statement", "for_statement", "while_statement", "do_statement", "case_statement", "conditional_expression",
})
_C_NESTING = frozenset({"if_statement", "for_statement", "while_statement", "do_statement", "switch_statement"})

C = LanguageSpec(
    grammar="c",
    handlers=_C_HANDLERS,
    metrics=MetricsConfig(
        decisions=_C_DECISIONS,
        logical_types=frozenset({"binary_expression"}),
        nesting=_C_NESTING,
        functions=frozenset(),
    ),
    parameter_rules={key: _PARAMETERS[key] for key in ("parameter_declaration", "variadic_parameter")},
)
CPP = LanguageSpec(
    grammar="cpp",
    handlers=_CPP_HANDLERS,
    metrics=MetricsConfig(
        decisions=_C_DECISIONS | {"catch_clause", "for_range_loop"},
        logical_types=frozenset({"binary_expression"}),
        nesting=_C_NESTING | {"for_range_loop", "try_statement"},
        functions=frozenset({"lambda_expression", "class_specifier", "struct_specifier"}),
    ),
    parameter_rules={key: rule for key, rule in _PARAMETERS.items() if key != "variadic_parameter"},
)
