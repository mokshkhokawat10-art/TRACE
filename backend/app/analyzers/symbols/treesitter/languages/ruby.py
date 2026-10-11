"""Ruby: modules, classes, methods (``def`` and ``def self.``), constants and
``attr_*`` properties, with ``private``/``protected``/``public`` sections."""

from __future__ import annotations

from tree_sitter import Node

from app.analyzers.symbols.treesitter.languages.common import declare_leaf
from app.analyzers.symbols.treesitter.metrics import MetricsConfig
from app.analyzers.symbols.treesitter.nodes import children, field_text, name_parts, text, visibility_from
from app.analyzers.symbols.treesitter.parameters import ParameterRule
from app.analyzers.symbols.treesitter.walker import Context, Declaration, LanguageSpec, Walker
from app.models.enums import ParameterKind, SymbolModifier, SymbolType, Visibility

_ACCESS_WORDS = frozenset({"private", "protected", "public"})
_ATTRIBUTE_MACROS = frozenset({"attr_reader", "attr_writer", "attr_accessor"})
_CONTAINERS = frozenset({SymbolType.CLASS, SymbolType.MODULE})


def _named(node: Node) -> tuple[str, str | None]:
    """``Billing::Invoice`` -> ("Invoice", "Billing")."""
    parts = name_parts(node.child_by_field_name("name"))
    if not parts:
        return "", None
    return parts[-1], (".".join(parts[:-1]) or None)


def _class(node: Node, walker: Walker, context: Context) -> None:
    name, owner = _named(node)
    superclass = node.child_by_field_name("superclass")
    extends = tuple(superclass.named_children[:1]) if superclass is not None else ()
    walker.declare(
        Declaration(
            name=name,
            type=SymbolType.CLASS if node.type == "class" else SymbolType.MODULE,
            node=node,
            body=node.child_by_field_name("body"),
            extends=extends,
            owner=owner,
        ),
        context,
    )


def _method(node: Node, walker: Walker, context: Context) -> None:
    in_container = context.parent is not None and context.parent.symbol_type in _CONTAINERS
    modifiers = [modifier for modifier in context.modifiers]
    if node.type == "singleton_method":
        modifiers.append(SymbolModifier.STATIC)
    overrides = walker.state.get("access_overrides") or {}
    access = overrides.get(node.id) or context.state.get("access")  # type: ignore[union-attr]
    visibility = visibility_from({access}) if isinstance(access, str) else (Visibility.PUBLIC if in_container else None)
    walker.declare(
        Declaration(
            name=field_text(node, "name"),
            type=SymbolType.METHOD if in_container or context.owner else context.callable_type(),
            node=node,
            body=node.child_by_field_name("body"),
            metrics_body=node.child_by_field_name("body") or node,  # an empty method still has complexity 1
            visibility=visibility,
            modifiers=tuple(modifiers),
            parameters=node.child_by_field_name("parameters"),
        ),
        context,
    )


def _singleton_class(node: Node, walker: Walker, context: Context) -> None:
    """``class << self``: methods inside are class methods of the enclosing class."""
    walker.push_children(node.child_by_field_name("body"), walker.descend(context, modifiers=(SymbolModifier.STATIC,)))


def _assignment(node: Node, walker: Walker, context: Context) -> None:
    left = node.child_by_field_name("left")
    if left is not None and left.type == "constant" and not context.in_callable:
        declare_leaf(walker, context, text(left), SymbolType.CONSTANT, node)
    walker.push_children(node.child_by_field_name("right"), context)


def _call(node: Node, walker: Walker, context: Context) -> None:
    method = field_text(node, "method")
    arguments = node.child_by_field_name("arguments")
    if method in _ATTRIBUTE_MACROS and context.in_type and node.child_by_field_name("receiver") is None:
        for symbol in children(arguments, "simple_symbol"):
            declare_leaf(walker, context, text(symbol).lstrip(":"), SymbolType.PROPERTY, node)
        return
    if method in _ACCESS_WORDS and arguments is not None:  # ``private def helper ... end``
        overrides = walker.state.setdefault("access_overrides", {})
        for argument in children(arguments, "method", "singleton_method"):
            overrides[argument.id] = method  # type: ignore[index]
    walker.push_children(node, context)


def _identifier(node: Node, walker: Walker, context: Context) -> None:
    """A bare ``private``/``protected``/``public`` starts an access section in a class body."""
    if text(node) in _ACCESS_WORDS and node.parent is not None and node.parent.type == "body_statement":
        context.state["access"] = text(node)


RUBY = LanguageSpec(
    grammar="ruby",
    handlers={
        "class": _class,
        "module": _class,
        "method": _method,
        "singleton_method": _method,
        "singleton_class": _singleton_class,
        "assignment": _assignment,
        "call": _call,
        "identifier": _identifier,
    },
    metrics=MetricsConfig(
        decisions=frozenset({
            "if", "unless", "elsif", "while", "until", "for", "when", "rescue", "conditional",
            "if_modifier", "unless_modifier", "while_modifier", "until_modifier",
        }),
        logical_types=frozenset({"binary"}),
        nesting=frozenset({"if", "unless", "while", "until", "for", "case", "begin"}),
        functions=frozenset({"block", "do_block", "lambda", "method", "singleton_method"}),
    ),
    parameter_rules={
        "identifier": ParameterRule(name_fields=()),
        "optional_parameter": ParameterRule(name_fields=("name",)),
        "splat_parameter": ParameterRule(kind=ParameterKind.VAR_POSITIONAL, name_fields=("name",)),
        "hash_splat_parameter": ParameterRule(kind=ParameterKind.VAR_KEYWORD, name_fields=("name",)),
        "block_parameter": ParameterRule(kind=ParameterKind.BLOCK, name_fields=("name",)),
        "keyword_parameter": ParameterRule(kind=ParameterKind.KEYWORD_ONLY, name_fields=("name",)),
        "destructured_parameter": ParameterRule(name_fields=()),
    },
)
