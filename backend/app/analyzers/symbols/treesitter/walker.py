"""Generic, declarative symbol extraction over a tree-sitter syntax tree.

A ``LanguageSpec`` maps node types to small handler functions. A handler
inspects one node and either declares symbols (``Walker.declare``), descends
with an adjusted context, or ignores the node. Nodes without a handler are
descended into. The walk is iterative and never enters ``ERROR`` nodes, so a
syntax error loses the symbols inside the broken region but never invents structure.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping, Sequence
from dataclasses import dataclass, field, replace

from tree_sitter import Node

from app.analyzers.symbols.base import (
    Binding,
    NameUse,
    StructureResult,
    SymbolIdFactory,
    UsageKind,
    clip,
    qualify,
)
from app.analyzers.symbols.treesitter.metrics import MetricsConfig, complexity_and_nesting
from app.analyzers.symbols.treesitter.nodes import name_parts, text
from app.analyzers.symbols.treesitter.parameters import ParameterRule, read_parameters
from app.models.enums import StructureStatus, SymbolModifier, SymbolType, Visibility
from app.models.symbols import Parameter, Symbol, SymbolMetadata, SymbolMetrics
from app.utils.text import ColumnMapper


@dataclass(frozen=True)
class Context:
    parent: Symbol | None = None
    qualifier: str = ""
    in_type: bool = False  # directly inside a type body: functions are methods, variables are properties
    in_callable: bool = False  # inside a function body: local variables are not symbols
    modifiers: tuple[SymbolModifier, ...] = ()  # inherited by declarations (export, companion static)
    owner: str | None = None  # owning type for members declared outside its body (impl blocks...)
    state: dict[str, object] = field(default_factory=dict, compare=False)  # shared by one body's statements

    def callable_type(self, is_async: bool = False, *, owner: str | None = None) -> SymbolType:
        if self.in_type or owner or self.owner:
            return SymbolType.ASYNC_METHOD if is_async else SymbolType.METHOD
        return SymbolType.ASYNC_FUNCTION if is_async else SymbolType.FUNCTION


@dataclass
class Declaration:
    name: str
    type: SymbolType
    node: Node  # span of the symbol
    end_node: Node | None = None  # extends the span to this node's end (file-scoped namespaces)
    body: Node | None = None  # members/nested declarations are searched under this node
    visibility: Visibility | None = None
    modifiers: tuple[SymbolModifier, ...] = ()
    decorators: tuple[str, ...] = ()
    extends: tuple[Node, ...] = ()
    implements: tuple[Node, ...] = ()
    supertypes: tuple[Node, ...] = ()  # kind (inherits/implements) decided by the resolved target
    parameters: Node | None = None  # the parameter list
    parameter_nodes: Sequence[Node] | None = None  # explicit parameters, when the grammar has no list node
    returns: Node | None = None
    signature: str | None = None  # overrides the parameters..returns slice
    owner: str | None = None  # declared outside its type, e.g. Go receiver or C++ ``Type::method``
    metrics_body: Node | None = None  # defaults to ``body``


Handler = Callable[[Node, "Walker", Context], None]


@dataclass(frozen=True)
class LanguageSpec:
    grammar: str
    handlers: Mapping[str, Handler]
    metrics: MetricsConfig
    parameter_rules: Mapping[str, ParameterRule] = field(default_factory=dict)
    finish: Callable[[Walker], None] | None = None  # post-processing (e.g. JS export clauses)


class Walker:
    def __init__(self, spec: LanguageSpec, text_: str, path: str, language: str) -> None:
        self.spec = spec
        self.path = path
        self.language = language
        self.symbols: list[Symbol] = []
        self.uses: list[NameUse] = []
        self.bindings: list[Binding] = []
        self.state: dict[str, object] = {}  # per-file state for handlers and ``finish``
        self._ids = SymbolIdFactory(path)
        self._columns = ColumnMapper(text_)
        self._stack: list[tuple[Node, Context]] = []
        self._owned: list[tuple[Symbol, str]] = []
        self._deferred: list[tuple[str, UsageKind, Node]] = []

    # -- traversal ------------------------------------------------------------------

    def run(self, root: Node) -> StructureResult:
        root_handler = self.spec.handlers.get(root.type)
        if root_handler is not None:
            root_handler(root, self, Context())
        else:
            self.push_children(root, Context())
        while self._stack:
            node, context = self._stack.pop()
            if node.type == "ERROR" or node.is_missing:
                continue  # never guess inside broken code
            handler = self.spec.handlers.get(node.type)
            if handler is None:
                self.push_children(node, context)
            else:
                handler(node, self, context)
        self._attach_owned_members()
        if self.spec.finish is not None:
            self.spec.finish(self)
        self.symbols.sort(key=lambda symbol: (symbol.start_line, symbol.start_column))
        status = StructureStatus.PARTIAL if root.has_error else StructureStatus.PARSED
        return StructureResult(status, tuple(self.symbols), tuple(self.uses), tuple(self.bindings))

    def push_children(self, node: Node | None, context: Context) -> None:
        if node is not None:
            self._stack.extend((child, context) for child in reversed(node.named_children))

    def push(self, nodes: Iterable[Node], context: Context) -> None:
        self._stack.extend((node, context) for node in reversed(list(nodes)))

    # -- declarations ---------------------------------------------------------------

    def declare(self, declaration: Declaration, context: Context) -> Symbol:
        owner = declaration.owner or context.owner
        prefix = qualify(context.qualifier, owner) if owner else context.qualifier
        qualified = qualify(prefix, declaration.name)
        symbol_type = declaration.type
        start, end = declaration.node.start_point, (declaration.end_node or declaration.node).end_point
        metadata = SymbolMetadata(
            visibility=declaration.visibility,
            modifiers=list(dict.fromkeys((*context.modifiers, *declaration.modifiers))),
            bases=[clip(text(node)) for node in (*declaration.extends, *declaration.implements, *declaration.supertypes)],
        )
        metrics = None
        if symbol_type.is_callable:
            parameters, parameter_count = self._parameters(declaration)
            metadata.parameters = parameters
            metadata.return_type = _type_text(declaration.returns)
            metadata.signature = self._signature(declaration)
            metrics = self._metrics(declaration, parameter_count)
        symbol = Symbol(
            id=self._ids.make(qualified, symbol_type),
            name=declaration.name,
            qualified_name=qualified,
            symbol_type=symbol_type,
            language=self.language,
            file_path=self.path,
            start_line=start.row + 1,
            end_line=end.row + 1,
            start_column=self._columns.char_column(start.row + 1, start.column),
            end_column=self._columns.char_column(end.row + 1, end.column),
            parent_id=context.parent.id if context.parent else None,
            decorators=[clip(decorator) for decorator in declaration.decorators],
            metadata=metadata,
            metrics=metrics,
        )
        self.symbols.append(symbol)
        if owner and (context.parent is None or context.parent.qualified_name != prefix):
            self._owned.append((symbol, prefix))

        for usage, nodes in (
            (UsageKind.EXTENDS, declaration.extends),
            (UsageKind.IMPLEMENTS, declaration.implements),
            (UsageKind.SUPERTYPE, declaration.supertypes),
        ):
            for node in nodes:
                self.add_type_use(symbol.id, usage, node)

        if declaration.body is not None:
            self.push_children(declaration.body, self.body_context(symbol))
        return symbol

    @staticmethod
    def body_context(symbol: Symbol) -> Context:
        """The context for declarations nested directly inside ``symbol``."""
        symbol_type = symbol.symbol_type
        return Context(
            parent=symbol,
            qualifier=symbol.qualified_name,
            in_type=symbol_type.is_container and symbol_type is not SymbolType.MODULE,
            in_callable=symbol_type.is_callable,
            state={},
        )

    def add_type_use(self, source_id: str, usage: UsageKind, node: Node) -> None:
        parts = name_parts(node)
        if parts:
            line = node.start_point.row + 1
            self.uses.append(
                NameUse(usage, source_id, parts, clip(text(node)), line, self._columns.char_column(line, node.start_point.column))
            )

    def defer_type_use(self, owner_qualified: str, usage: UsageKind, node: Node) -> None:
        """A supertype declared outside the type's body (Rust ``impl Trait for Type``)."""
        self._deferred.append((owner_qualified, usage, node))

    @staticmethod
    def descend(context: Context, **changes: object) -> Context:
        return replace(context, **changes)

    # -- internals --------------------------------------------------------------------

    def _attach_owned_members(self) -> None:
        """Parent members declared outside their type (Go methods, Rust impls) to the type, if it is in this file."""
        types = {
            symbol.qualified_name: symbol
            for symbol in self.symbols
            if symbol.symbol_type.is_type
        }
        for symbol, owner in self._owned:
            parent = types.get(owner)
            if parent is not None and symbol.parent_id is None:
                symbol.parent_id = parent.id
        for owner, usage, node in self._deferred:
            parent = types.get(owner)
            if parent is not None:
                self.add_type_use(parent.id, usage, node)

    def _parameters(self, declaration: Declaration) -> tuple[list[Parameter], int]:
        nodes = declaration.parameter_nodes
        if nodes is None:
            nodes = declaration.parameters.named_children if declaration.parameters is not None else []
        return read_parameters(nodes, self.spec.parameter_rules)

    def _signature(self, declaration: Declaration) -> str | None:
        if declaration.signature is not None:
            return clip(declaration.signature)
        parameters = declaration.parameters
        if parameters is None or parameters.text is None:
            return None
        end = parameters.end_byte
        returns = declaration.returns
        if returns is not None and returns.start_byte >= end:
            end = returns.end_byte
        source = parameters.text if end == parameters.end_byte else _slice(declaration.node, parameters.start_byte, end)
        return clip(source.decode("utf-8", errors="replace"))

    def _metrics(self, declaration: Declaration, parameter_count: int) -> SymbolMetrics:
        node = declaration.node
        body = declaration.metrics_body or declaration.body
        complexity = depth = None
        if body is not None:
            complexity, depth = complexity_and_nesting(body, self.spec.metrics)
        return SymbolMetrics(
            line_count=(declaration.end_node or node).end_point.row - node.start_point.row + 1,
            parameter_count=parameter_count,
            nesting_depth=depth,
            cyclomatic_complexity=complexity,
        )


def _type_text(node: Node | None) -> str | None:
    """A declared return type as written, without the ``:``/``->`` that some grammars include."""
    if node is None:
        return None
    value = text(node).strip()
    for prefix in (":", "->"):
        if value.startswith(prefix):
            value = value[len(prefix):].strip()
    return clip(value) or None


def _slice(node: Node, start: int, end: int) -> bytes:
    """Bytes [start, end) of the source, taken from an ancestor-or-self node that covers the range."""
    covering = node
    while covering.parent is not None and covering.end_byte < end:
        covering = covering.parent
    data = covering.text or b""
    return data[start - covering.start_byte : end - covering.start_byte]
