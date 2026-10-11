"""JavaScript and TypeScript (including JSX and TSX).

Symbols: classes, functions (declarations and functions/arrows assigned to
variables), methods, class fields, module-level variables, and for TypeScript
interfaces, type aliases, enums and namespaces. ES ``import`` statements,
``require()`` calls and ``export ... from`` re-exports become bindings, which the
linker uses to resolve base classes across files.
"""

from __future__ import annotations

from tree_sitter import Node

from app.analyzers.symbols.base import Binding
from app.analyzers.symbols.treesitter.languages.common import (
    declare_leaf,
    has_token,
    own_decorators,
    preceding_decorators,
    variable_type,
)
from app.analyzers.symbols.treesitter.metrics import MetricsConfig
from app.analyzers.symbols.treesitter.nodes import children, field_text, first_child, text, visibility_from
from app.analyzers.symbols.treesitter.parameters import ParameterRule, name_text
from app.analyzers.symbols.treesitter.walker import Context, Declaration, LanguageSpec, Walker
from app.models.enums import ParameterKind, SymbolModifier, SymbolType, Visibility
from app.models.symbols import Parameter

_FUNCTION_VALUES = frozenset({"arrow_function", "function_expression", "generator_function"})
_STATIC = SymbolModifier.STATIC
_EXPORTED = (SymbolModifier.EXPORTED,)
_DEFAULT_EXPORTED = (SymbolModifier.EXPORTED, SymbolModifier.DEFAULT_EXPORT)


# -- declarations ---------------------------------------------------------------------


def _class(node: Node, walker: Walker, context: Context, name: str | None = None, span: Node | None = None) -> None:
    name = name or field_text(node, "name") or _default_name(context)
    if not name:
        return  # an anonymous class expression: its members have no stable owner
    extends: list[Node] = []
    implements: list[Node] = []
    for heritage in children(node, "class_heritage"):
        for clause in heritage.named_children:
            if clause.type == "extends_clause":
                extends += clause.children_by_field_name("value")
            elif clause.type == "implements_clause":
                implements += clause.named_children
            else:  # JavaScript: ``extends <expression>``
                extends.append(clause)
    modifiers = (SymbolModifier.ABSTRACT,) if node.type == "abstract_class_declaration" else ()
    walker.declare(
        Declaration(
            name=name,
            type=SymbolType.CLASS,
            node=span or node,
            body=node.child_by_field_name("body"),
            modifiers=modifiers,
            decorators=tuple(_decorators(node, walker)),
            extends=tuple(extends),
            implements=tuple(implements),
        ),
        context,
    )


def _function(node: Node, walker: Walker, context: Context, name: str | None = None, span: Node | None = None) -> None:
    """A function declaration, or a function/arrow value named by ``name`` (``span`` covers ``name = ...``)."""
    name = name or field_text(node, "name") or _default_name(context)
    body = node.child_by_field_name("body")
    if not name:
        _anonymous_function(node, walker, context)
        return
    modifiers: list[SymbolModifier] = []
    if node.type.startswith("generator") or has_token(node, "*"):
        modifiers.append(SymbolModifier.GENERATOR)
    if body is None:
        modifiers.append(SymbolModifier.DECLARATION)  # overload signature or ``declare function``
    parameters = node.child_by_field_name("parameters")
    single = node.child_by_field_name("parameter")  # ``x => x * 2``
    walker.declare(
        Declaration(
            name=name,
            type=context.callable_type(has_token(node, "async")),
            node=span or node,
            body=body,
            modifiers=tuple(modifiers),
            parameters=parameters,
            parameter_nodes=[single] if single is not None else None,
            returns=node.child_by_field_name("return_type"),
            signature=text(single) if single is not None else None,
        ),
        context,
    )


def _anonymous_function(node: Node, walker: Walker, context: Context) -> None:
    """Callbacks and IIFEs: not symbols, but their locals must not become module variables."""
    walker.push_children(node.child_by_field_name("body"), walker.descend(context, in_callable=True))


def _method(node: Node, walker: Walker, context: Context) -> None:
    body = node.child_by_field_name("body")
    if not context.in_type:  # a method in an object literal
        walker.push_children(body, walker.descend(context, in_callable=True))
        return
    name = field_text(node, "name")
    modifiers: list[SymbolModifier] = []
    if has_token(node, "static"):
        modifiers.append(_STATIC)
    if has_token(node, "get", "set"):
        modifiers.append(SymbolModifier.ACCESSOR)
    if has_token(node, "*"):
        modifiers.append(SymbolModifier.GENERATOR)
    if node.type == "abstract_method_signature" or has_token(node, "abstract"):
        modifiers.append(SymbolModifier.ABSTRACT)
    if body is None:
        modifiers.append(SymbolModifier.DECLARATION)
    walker.declare(
        Declaration(
            name=name,
            type=context.callable_type(has_token(node, "async")),
            node=node,
            body=body,
            visibility=_member_visibility(node, name),
            modifiers=tuple(modifiers),
            decorators=tuple(_decorators(node, walker)),
            parameters=node.child_by_field_name("parameters"),
            returns=node.child_by_field_name("return_type"),
        ),
        context,
    )


def _field(node: Node, walker: Walker, context: Context) -> None:
    """Class fields; a field initialised with a function is a method (``handle = (e) => {...}``)."""
    if not context.in_type:
        return
    name = field_text(node, "name") or field_text(node, "property")
    value = node.child_by_field_name("value")
    modifiers = [modifier for token, modifier in (
        ("static", _STATIC), ("readonly", SymbolModifier.READONLY), ("abstract", SymbolModifier.ABSTRACT),
    ) if has_token(node, token)]
    if value is not None and value.type in _FUNCTION_VALUES:
        single = value.child_by_field_name("parameter")
        walker.declare(
            Declaration(
                name=name,
                type=context.callable_type(has_token(value, "async")),
                node=node,
                body=value.child_by_field_name("body"),
                visibility=_member_visibility(node, name),
                modifiers=tuple(modifiers),
                decorators=tuple(_decorators(node, walker)),
                parameters=value.child_by_field_name("parameters"),
                parameter_nodes=[single] if single is not None else None,
                returns=value.child_by_field_name("return_type"),
            ),
            context,
        )
        return
    declare_leaf(
        walker, context, name, variable_type(name, context), node,
        visibility=_member_visibility(node, name), modifiers=tuple(modifiers),
        decorators=tuple(_decorators(node, walker)),
    )


def _property_signature(node: Node, walker: Walker, context: Context) -> None:
    if context.in_type:
        name = field_text(node, "name")
        declare_leaf(walker, context, name, variable_type(name, context), node)


def _interface(node: Node, walker: Walker, context: Context) -> None:
    extends = [
        type_node
        for clause in children(node, "extends_type_clause")
        for type_node in clause.children_by_field_name("type")
    ]
    walker.declare(
        Declaration(
            name=field_text(node, "name"),
            type=SymbolType.INTERFACE,
            node=node,
            body=node.child_by_field_name("body"),
            extends=tuple(extends),
        ),
        context,
    )


def _type_alias(node: Node, walker: Walker, context: Context) -> None:
    declare_leaf(walker, context, field_text(node, "name"), SymbolType.TYPE, node)


def _enum(node: Node, walker: Walker, context: Context) -> None:
    symbol = walker.declare(Declaration(name=field_text(node, "name"), type=SymbolType.ENUM, node=node), context)
    members = walker.body_context(symbol)
    body = node.child_by_field_name("body")
    for member in body.named_children if body is not None else []:
        if member.type == "enum_assignment":
            declare_leaf(walker, members, field_text(member, "name"), SymbolType.CONSTANT, member)
        elif member.type in ("property_identifier", "string"):
            declare_leaf(walker, members, text(member).strip("'\""), SymbolType.CONSTANT, member)


def _namespace(node: Node, walker: Walker, context: Context) -> None:
    name = field_text(node, "name").strip("'\"")
    walker.declare(
        Declaration(name=name, type=SymbolType.MODULE, node=node, body=node.child_by_field_name("body")), context
    )


def _variables(node: Node, walker: Walker, context: Context) -> None:
    is_const = has_token(node, "const")
    for declarator in children(node, "variable_declarator"):
        name_node = declarator.child_by_field_name("name")
        value = declarator.child_by_field_name("value")
        if name_node is None:
            continue
        if not context.in_callable and value is not None and _is_require(value):
            _require_bindings(name_node, value, walker)
        if name_node.type != "identifier":
            if value is not None:
                walker.push([value], context)
            continue
        name = text(name_node)
        if value is not None and value.type in _FUNCTION_VALUES:
            _function(value, walker, context, name=name, span=declarator)
        elif value is not None and value.type == "class":
            _class(value, walker, context, name=name, span=declarator)
        else:
            if not context.in_callable:
                modifiers = (SymbolModifier.READONLY,) if is_const else ()
                declare_leaf(walker, context, name, variable_type(name, context), declarator, modifiers=modifiers)
            if value is not None:
                walker.push([value], context)


# -- imports and exports -------------------------------------------------------------------


def _import(node: Node, walker: Walker, context: Context) -> None:
    module = _string_value(node.child_by_field_name("source"))
    clause = first_child(node, "import_clause")
    if not module or clause is None:
        return
    line = node.start_point.row + 1
    for child in clause.named_children:
        if child.type == "identifier":
            walker.bindings.append(Binding(text(child), line, module=module, imported_name="default"))
        elif child.type == "namespace_import":
            alias = first_child(child, "identifier")
            if alias is not None:
                walker.bindings.append(Binding(text(alias), line, module=module))
        elif child.type == "named_imports":
            for specifier in children(child, "import_specifier"):
                imported = field_text(specifier, "name")
                local = field_text(specifier, "alias") or imported
                walker.bindings.append(Binding(local, line, module=module, imported_name=imported))


def _export(node: Node, walker: Walker, context: Context) -> None:
    modifiers = _DEFAULT_EXPORTED if has_token(node, "default") else _EXPORTED
    exported = walker.descend(context, modifiers=context.modifiers + modifiers)
    declaration = node.child_by_field_name("declaration")
    if declaration is not None:  # decorators of an exported class are its preceding siblings
        walker.push([declaration], exported)
        return
    value = node.child_by_field_name("value")
    if value is not None:
        if value.type == "identifier":
            walker.state.setdefault("exports", []).append((text(value), "default"))  # type: ignore[union-attr]
        elif value.type in _FUNCTION_VALUES:
            _function(value, walker, exported, name="default")
        elif value.type == "class":
            _class(value, walker, exported)
        else:
            walker.push([value], context)
        return
    clause = first_child(node, "export_clause")
    module = _string_value(node.child_by_field_name("source"))
    for specifier in children(clause, "export_specifier"):
        name = field_text(specifier, "name")
        alias = field_text(specifier, "alias") or name
        if module:  # ``export { x as y } from "./m"`` re-exports another module's name
            walker.bindings.append(Binding(alias, node.start_point.row + 1, module=module, imported_name=name))
        else:
            walker.state.setdefault("exports", []).append((name, alias))  # type: ignore[union-attr]


def _finish(walker: Walker) -> None:
    """Apply ``export { name }`` and ``export default name`` to the top-level symbols they name."""
    exports = walker.state.get("exports") or []
    top_level = {symbol.name: symbol for symbol in walker.symbols if symbol.parent_id is None}
    for name, alias in exports:  # type: ignore[union-attr]
        symbol = top_level.get(name)
        if symbol is None:
            continue
        modifiers = symbol.metadata.modifiers
        for modifier in _DEFAULT_EXPORTED if alias == "default" else _EXPORTED:
            if modifier not in modifiers:
                modifiers.append(modifier)


# -- helpers ---------------------------------------------------------------------------------


def _decorators(node: Node, walker: Walker) -> list[str]:
    return [*preceding_decorators(node), *own_decorators(node)]


def _member_visibility(node: Node, name: str) -> Visibility:
    """Explicit TypeScript accessibility, ``#private`` names, otherwise the language default (public)."""
    accessibility = first_child(node, "accessibility_modifier")
    if accessibility is not None:
        return visibility_from({text(accessibility)}) or Visibility.PUBLIC
    return Visibility.PRIVATE if name.startswith("#") else Visibility.PUBLIC


def _default_name(context: Context) -> str:
    return "default" if SymbolModifier.DEFAULT_EXPORT in context.modifiers else ""


def _string_value(node: Node | None) -> str:
    if node is None:
        return ""
    fragment = first_child(node, "string_fragment")
    return text(fragment) if fragment is not None else text(node).strip("'\"`")


def _is_require(value: Node) -> bool:
    if value.type != "call_expression" or field_text(value, "function") != "require":
        return False
    arguments = value.child_by_field_name("arguments")
    return arguments is not None and arguments.named_child_count == 1 and arguments.named_children[0].type == "string"


def _require_bindings(name_node: Node, call: Node, walker: Walker) -> None:
    """``const x = require("m")`` and ``const { a, b: c } = require("m")``."""
    module = _string_value(call.child_by_field_name("arguments").named_children[0])  # type: ignore[union-attr]
    line = call.start_point.row + 1
    if name_node.type == "identifier":
        walker.bindings.append(Binding(text(name_node), line, module=module))
    elif name_node.type == "object_pattern":
        for item in name_node.named_children:
            if item.type == "shorthand_property_identifier_pattern":
                walker.bindings.append(Binding(text(item), line, module=module, imported_name=text(item)))
            elif item.type == "pair_pattern":
                key, value = item.child_by_field_name("key"), item.child_by_field_name("value")
                if key is not None and value is not None and value.type == "identifier":
                    walker.bindings.append(Binding(text(value), line, module=module, imported_name=text(key)))


def _typed_parameter(node: Node) -> list[Parameter]:
    """TypeScript ``required_parameter`` / ``optional_parameter``."""
    pattern = node.child_by_field_name("pattern")
    if pattern is None or pattern.type == "this":  # ``this: Window`` only types the receiver
        return []
    kind = ParameterKind.VAR_POSITIONAL if pattern.type == "rest_pattern" else ParameterKind.POSITIONAL
    annotation = field_text(node, "type").lstrip(":").strip() or None
    default = field_text(node, "value") or None
    return [Parameter(name=name_text(pattern), kind=kind, annotation=annotation, default=default)]


# -- specs -----------------------------------------------------------------------------------

_METRICS_TYPES = dict(
    decisions=frozenset({
        "if_statement", "for_statement", "for_in_statement", "while_statement", "do_statement",
        "switch_case", "catch_clause", "ternary_expression",
    }),
    logical_types=frozenset({"binary_expression"}),
    nesting=frozenset({
        "if_statement", "for_statement", "for_in_statement", "while_statement", "do_statement",
        "switch_statement", "try_statement",
    }),
    functions=frozenset({
        "function_declaration", "function_expression", "arrow_function", "generator_function_declaration",
        "generator_function", "method_definition", "class_declaration", "class",
    }),
    logical_operators=frozenset({"&&", "||", "??"}),
)

_JS_HANDLERS = {
    "class_declaration": _class,
    "class": _class,
    "function_declaration": _function,
    "generator_function_declaration": _function,
    "function_expression": _anonymous_function,
    "arrow_function": _anonymous_function,
    "generator_function": _anonymous_function,
    "method_definition": _method,
    "field_definition": _field,
    "lexical_declaration": _variables,
    "variable_declaration": _variables,
    "import_statement": _import,
    "export_statement": _export,
}

_TS_HANDLERS = {
    **{key: handler for key, handler in _JS_HANDLERS.items() if key != "field_definition"},
    "abstract_class_declaration": _class,
    "function_signature": _function,
    "method_signature": _method,
    "abstract_method_signature": _method,
    "public_field_definition": _field,
    "property_signature": _property_signature,
    "interface_declaration": _interface,
    "type_alias_declaration": _type_alias,
    "enum_declaration": _enum,
    "internal_module": _namespace,
    "module": _namespace,
}

_JS_PARAMETERS = {
    "identifier": ParameterRule(name_fields=()),
    "assignment_pattern": ParameterRule(name_fields=("left",), default_fields=("right",)),
    # ``...rest`` has no name field: read the identifier inside it.
    "rest_pattern": ParameterRule(
        reader=lambda node: [Parameter(name=name_text(node), kind=ParameterKind.VAR_POSITIONAL)]
    ),
    "object_pattern": ParameterRule(name_fields=()),
    "array_pattern": ParameterRule(name_fields=()),
}
_TS_PARAMETERS = {
    **_JS_PARAMETERS,
    "required_parameter": ParameterRule(reader=_typed_parameter),
    "optional_parameter": ParameterRule(reader=_typed_parameter),
}

JAVASCRIPT = LanguageSpec(
    grammar="javascript",
    handlers=_JS_HANDLERS,
    metrics=MetricsConfig(**_METRICS_TYPES),
    parameter_rules=_JS_PARAMETERS,
    finish=_finish,
)
TYPESCRIPT = LanguageSpec(
    grammar="typescript",
    handlers=_TS_HANDLERS,
    metrics=MetricsConfig(**_METRICS_TYPES),
    parameter_rules=_TS_PARAMETERS,
    finish=_finish,
)
TSX = LanguageSpec(
    grammar="tsx",
    handlers=_TS_HANDLERS,
    metrics=MetricsConfig(**_METRICS_TYPES),
    parameter_rules=_TS_PARAMETERS,
    finish=_finish,
)
