"""Python structural analysis with the standard ``ast`` module.

The source is parsed (``ast.parse``), never compiled to bytecode, imported or executed.
Per file, the analyzer produces:

* symbols: classes, functions, async functions, methods, nested functions,
  module-level variables/constants and class attributes, with locations,
  decorators, signatures and metrics;
* bindings: what each module-level name refers to (definitions, imports,
  variables with a known type);
* name uses: calls, decorators, annotations, base classes, and names used as
  values without being called (passed, stored, read). Each use carries
  how its first segment is bound locally (``self``, a parameter with a type
  annotation, a nested function, a global...), so the linker can resolve it
  across files later without guessing.

Python scoping is followed where it matters: class bodies do not enclose their
methods, a name assigned anywhere in a function is local to the whole function,
``global`` declarations are honoured, and lambda/comprehension variables shadow
outer names.
"""

from __future__ import annotations

import ast
from dataclasses import dataclass, field
from enum import Enum

from app.analyzers.imports.python import parse_python
from app.analyzers.symbols.base import (
    FAILED,
    Binding,
    NameUse,
    ReceiverKind,
    StructureResult,
    SymbolIdFactory,
    UsageKind,
    clip,
    is_constant_name,
    qualify,
    underscore_visibility,
)
from app.analyzers.symbols.python_metrics import function_metrics
from app.models.enums import ParameterKind, StructureStatus, SymbolModifier, SymbolType
from app.models.symbols import Parameter, Symbol, SymbolMetadata, SymbolMetrics
from app.utils.text import ColumnMapper

_DEFINITIONS = (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)
_COMPREHENSIONS = (ast.ListComp, ast.SetComp, ast.GeneratorExp, ast.DictComp)
_DECORATOR_MODIFIERS = {
    "staticmethod": SymbolModifier.STATIC,
    "classmethod": SymbolModifier.CLASS_METHOD,
    "property": SymbolModifier.ACCESSOR,
    "cached_property": SymbolModifier.ACCESSOR,
    "setter": SymbolModifier.ACCESSOR,
    "getter": SymbolModifier.ACCESSOR,
    "deleter": SymbolModifier.ACCESSOR,
    "abstractmethod": SymbolModifier.ABSTRACT,
    "abstractproperty": SymbolModifier.ABSTRACT,
}
# Methods whose first parameter is the class rather than an instance.
_IMPLICIT_CLASS_METHODS = frozenset({"__new__", "__init_subclass__", "__class_getitem__"})
# ``Optional[X]``, ``ClassVar[X]`` and ``Final[X]`` hold an X; ``Annotated[X, ...]`` too.
_TRANSPARENT_WRAPPERS = frozenset({
    "Optional", "typing.Optional", "ClassVar", "typing.ClassVar", "Final", "typing.Final",
    "Annotated", "typing.Annotated",
})
# Special forms whose value is not an instance of the subscripted name.
_SPECIAL_FORMS = frozenset({
    "Union", "typing.Union", "Literal", "typing.Literal", "Type", "typing.Type", "type",
    "Callable", "typing.Callable", "collections.abc.Callable", "TypeGuard", "typing.TypeGuard",
})
_MAX_ANNOTATION_STRING = 200


class PythonStructureAnalyzer:
    def analyze(self, text: str, path: str, language: str) -> StructureResult:
        tree = parse_python(text)  # shared with the import extractor: parsed once per file
        if tree is None:
            return FAILED
        return _ModuleAnalysis(text, path, language).run(tree)


class _ScopeKind(Enum):
    MODULE = "module"
    CLASS = "class"
    FUNCTION = "function"


@dataclass
class _Scope:
    kind: _ScopeKind
    symbol: Symbol | None
    qualifier: str
    parent: _Scope | None
    # Function scopes
    locals: set[str] = field(default_factory=set)
    global_names: set[str] = field(default_factory=set)
    local_symbols: dict[str, str] = field(default_factory=dict)
    local_imports: dict[str, Binding] = field(default_factory=dict)
    types: dict[str, str] = field(default_factory=dict)
    receiver_name: str | None = None
    receiver_kind: ReceiverKind | None = None
    class_id: str | None = None
    # Class scopes: names defined in the class body
    members: dict[str, str] = field(default_factory=dict)

    @property
    def source_id(self) -> str | None:
        return self.symbol.id if self.symbol else None


@dataclass
class _Contents:
    """What one scope's own code contains (nested function and class bodies excluded)."""

    definitions: list[ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef] = field(default_factory=list)
    calls: list[tuple[ast.Call, frozenset[str]]] = field(default_factory=list)
    # Names and dotted names used without being called: ``handlers = {"x": parse}``, ``key=func``.
    values: list[tuple[ast.Name | ast.Attribute, frozenset[str]]] = field(default_factory=list)
    bound: set[str] = field(default_factory=set)
    # Names bound other than by a plain ``name = ...`` assignment (loop targets, ``+=``,
    # ``with ... as``, unpacking...). Their type cannot be read from one assignment.
    rebound: set[str] = field(default_factory=set)
    global_names: set[str] = field(default_factory=set)
    nonlocal_names: set[str] = field(default_factory=set)
    imports: list[ast.Import | ast.ImportFrom] = field(default_factory=list)
    assignments: list[ast.Assign | ast.AnnAssign] = field(default_factory=list)
    has_yield: bool = False


class _ModuleAnalysis:
    def __init__(self, text: str, path: str, language: str) -> None:
        self._path = path
        self._language = language
        self._ids = SymbolIdFactory(path)
        self._columns = ColumnMapper(text)
        self._symbols: list[Symbol] = []
        self._uses: list[NameUse] = []
        self._bindings: list[Binding] = []

    def run(self, tree: ast.Module) -> StructureResult:
        self._analyze_scope(tree.body, _Scope(_ScopeKind.MODULE, None, "", None))
        self._symbols.sort(key=lambda symbol: (symbol.start_line, symbol.start_column))
        return StructureResult(
            StructureStatus.PARSED, tuple(self._symbols), tuple(self._uses), tuple(self._bindings)
        )

    # -- scopes -------------------------------------------------------------------

    def _analyze_scope(self, body: list[ast.stmt], scope: _Scope) -> _Contents:
        contents = _collect(body)
        if scope.kind is _ScopeKind.FUNCTION:
            scope.global_names = contents.global_names
            scope.locals |= contents.bound - contents.global_names - contents.nonlocal_names

        for statement in contents.imports:
            for binding in _import_bindings(statement):
                if scope.kind is _ScopeKind.MODULE:
                    self._bindings.append(binding)
                elif scope.kind is _ScopeKind.FUNCTION and binding.name in scope.locals:
                    scope.local_imports[binding.name] = binding

        if scope.kind is _ScopeKind.FUNCTION:
            scope.types.update(_local_types(contents.assignments, declared=scope.types, rebound=contents.rebound))
        else:
            self._define_variables(contents, scope)

        # Register every nested definition before analysing any body, so sibling
        # functions can refer to each other regardless of order.
        defined = [(node, self._define(node, scope)) for node in contents.definitions]
        for call, shadowed in contents.calls:
            self._record_call(call, scope, shadowed)
        for value, shadowed in contents.values:
            self._record_value(value, scope, shadowed)
        if scope.kind is _ScopeKind.FUNCTION and scope.source_id is not None:
            # ``x: Repo = ...`` and ``self.repo: Repo = ...`` in a body name types too.
            for statement in contents.assignments:
                if isinstance(statement, ast.AnnAssign):
                    self._record_annotation(statement.annotation, scope.source_id, scope)
        for node, symbol in defined:
            self._analyze_definition(node, symbol, scope)
        return contents

    def _analyze_definition(
        self, node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef, symbol: Symbol, scope: _Scope
    ) -> None:
        if isinstance(node, ast.ClassDef):
            self._analyze_scope(node.body, _Scope(_ScopeKind.CLASS, symbol, symbol.qualified_name, scope))
            return

        child = _Scope(_ScopeKind.FUNCTION, symbol, symbol.qualified_name, scope)
        arguments = [*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs]
        child.locals = {argument.arg for argument in arguments}
        child.locals |= {extra.arg for extra in (node.args.vararg, node.args.kwarg) if extra is not None}
        for argument in arguments:
            declared = _type_expression(argument.annotation)
            if declared:
                child.types[argument.arg] = declared
        if scope.kind is _ScopeKind.CLASS and scope.symbol is not None:
            child.class_id = scope.symbol.id
            positional = [*node.args.posonlyargs, *node.args.args]
            modifiers = symbol.metadata.modifiers
            if positional and SymbolModifier.STATIC not in modifiers:
                child.receiver_name = positional[0].arg
                is_class_receiver = SymbolModifier.CLASS_METHOD in modifiers or node.name in _IMPLICIT_CLASS_METHODS
                child.receiver_kind = ReceiverKind.CLS if is_class_receiver else ReceiverKind.SELF

        contents = self._analyze_scope(node.body, child)
        if contents.has_yield:
            symbol.metadata.modifiers.append(SymbolModifier.GENERATOR)

    # -- symbols ------------------------------------------------------------------

    def _define(self, node: ast.FunctionDef | ast.AsyncFunctionDef | ast.ClassDef, scope: _Scope) -> Symbol:
        in_class = scope.kind is _ScopeKind.CLASS
        decorator_names = [_last_segment(decorator) for decorator in node.decorator_list]
        modifiers = list(dict.fromkeys(_DECORATOR_MODIFIERS[name] for name in decorator_names if name in _DECORATOR_MODIFIERS))

        if isinstance(node, ast.ClassDef):
            symbol_type = SymbolType.CLASS
            metadata = SymbolMetadata(modifiers=modifiers, bases=[clip(_unparse(base)) for base in node.bases])
            metrics = None
        else:
            is_async = isinstance(node, ast.AsyncFunctionDef)
            if in_class:
                symbol_type = SymbolType.ASYNC_METHOD if is_async else SymbolType.METHOD
            else:
                symbol_type = SymbolType.ASYNC_FUNCTION if is_async else SymbolType.FUNCTION
            returns = clip(_unparse(node.returns)) if node.returns else None
            metadata = SymbolMetadata(
                modifiers=modifiers,
                signature=clip(f"({_unparse(node.args)})" + (f" -> {returns}" if returns else "")),
                parameters=_parameters(node.args),
                return_type=returns,
            )
            has_receiver = in_class and SymbolModifier.STATIC not in modifiers
            metrics = function_metrics(node, has_receiver=has_receiver)

        symbol = self._new_symbol(
            name=node.name,
            symbol_type=symbol_type,
            node=node,
            scope=scope,
            decorators=[clip(_unparse(decorator)) for decorator in node.decorator_list],
            metadata=metadata,
            metrics=metrics,
        )
        # Decorators, base classes and annotations are evaluated in the enclosing scope,
        # before the new name is bound (so ``@x.setter`` refers to the earlier ``x``).
        for decorator in node.decorator_list:
            target = decorator.func if isinstance(decorator, ast.Call) else decorator
            self._record_use(UsageKind.DECORATOR, target, symbol.id, scope)
        if isinstance(node, ast.ClassDef):
            for base in node.bases:
                self._record_use(UsageKind.EXTENDS, base.value if isinstance(base, ast.Subscript) else base, symbol.id, scope)
        else:
            annotated = [*node.args.posonlyargs, *node.args.args, *node.args.kwonlyargs, node.args.vararg, node.args.kwarg]
            for annotation in [argument.annotation for argument in annotated if argument is not None] + [node.returns]:
                self._record_annotation(annotation, symbol.id, scope)

        if scope.kind is _ScopeKind.FUNCTION:
            scope.local_symbols[node.name] = symbol.id
        elif in_class:
            scope.members[node.name] = symbol.id
        return symbol

    def _define_variables(self, contents: _Contents, scope: _Scope) -> None:
        """Module-level variables/constants and class attributes. The first assignment defines the symbol."""
        assignments = contents.assignments
        types = _local_types(assignments, declared={}, rebound=contents.rebound)
        seen: set[str] = set()
        for statement in assignments:
            targets = statement.targets if isinstance(statement, ast.Assign) else [statement.target]
            for target in targets:
                for name_node in _target_names(target):
                    if name_node.id in seen:
                        continue
                    seen.add(name_node.id)
                    if scope.kind is _ScopeKind.CLASS:
                        symbol_type = SymbolType.CONSTANT if is_constant_name(name_node.id) else SymbolType.PROPERTY
                    else:
                        symbol_type = SymbolType.CONSTANT if is_constant_name(name_node.id) else SymbolType.VARIABLE
                    symbol = self._new_symbol(
                        name=name_node.id, symbol_type=symbol_type, node=name_node, scope=scope, end_node=statement
                    )
                    if scope.kind is _ScopeKind.MODULE:
                        self._bindings.append(
                            Binding(name_node.id, statement.lineno, symbol_id=symbol.id, value_type=types.get(name_node.id))
                        )
                    else:
                        scope.members[name_node.id] = symbol.id
                    if isinstance(statement, ast.AnnAssign):
                        self._record_annotation(statement.annotation, symbol.id, scope)

    def _new_symbol(
        self,
        *,
        name: str,
        symbol_type: SymbolType,
        node: ast.AST,
        scope: _Scope,
        end_node: ast.AST | None = None,
        decorators: list[str] | None = None,
        metadata: SymbolMetadata | None = None,
        metrics: SymbolMetrics | None = None,
    ) -> Symbol:
        qualified = qualify(scope.qualifier, name)
        end = end_node or node
        start_line = node.lineno  # type: ignore[attr-defined]
        end_line = end.end_lineno or start_line  # type: ignore[attr-defined]
        metadata = metadata or SymbolMetadata()
        metadata.visibility = underscore_visibility(name)
        symbol = Symbol(
            id=self._ids.make(qualified, symbol_type),
            name=name,
            qualified_name=qualified,
            symbol_type=symbol_type,
            language=self._language,
            file_path=self._path,
            start_line=start_line,
            end_line=end_line,
            start_column=self._columns.char_column(start_line, node.col_offset),  # type: ignore[attr-defined]
            end_column=self._columns.char_column(end_line, end.end_col_offset or 0),  # type: ignore[attr-defined]
            parent_id=scope.source_id,
            decorators=decorators or [],
            metadata=metadata,
            metrics=metrics,
        )
        self._symbols.append(symbol)
        return symbol

    # -- uses ---------------------------------------------------------------------

    def _record_call(self, call: ast.Call, scope: _Scope, shadowed: frozenset[str]) -> None:
        parts = _dotted_parts(call.func)
        if parts is None:
            if isinstance(call.func, ast.Attribute) and _literal_type(call.func.value):
                # ``", ".join(items)``: a method of a builtin type.
                self._add_use(UsageKind.CALL, (), clip(_unparse(call.func)), call, scope.source_id, ReceiverKind.LITERAL)
            elif isinstance(call.func, ast.Attribute):
                self._record_call_on_result(call, scope, shadowed)
            return  # ``handlers[key]()`` and similar have no static name at all
        receiver, reference, binding = self._classify(parts, scope, shadowed)
        self._add_use(UsageKind.CALL, parts, ".".join(parts), call, scope.source_id, receiver, reference, binding)

    def _record_call_on_result(self, call: ast.Call, scope: _Scope, shadowed: frozenset[str]) -> None:
        """``X(...).m()``: typed by ``X`` like ``x = X(...); x.m()``, when ``X`` is a module-level or
        imported name. The linker decides whether ``X`` is a class; anything else stays unknown."""
        expression = clip(_unparse(call.func))
        members: list[str] = []
        node: ast.AST = call.func
        while isinstance(node, ast.Attribute):
            members.append(node.attr)
            node = node.value
        constructor = _dotted_parts(node.func) if isinstance(node, ast.Call) else None
        if constructor is not None:
            receiver, _, binding = self._classify(constructor, scope, shadowed)
            if receiver in (ReceiverKind.GLOBAL, ReceiverKind.IMPORT):
                type_expression = ".".join(constructor)
                parts = (f"{type_expression}()", *reversed(members))
                self._add_use(UsageKind.CALL, parts, expression, call, scope.source_id, ReceiverKind.TYPED,
                              type_expression, binding)
                return
        # e.g. ``self.factory().run()``: the method name is known, the receiver is not.
        self._add_use(UsageKind.CALL, (), expression, call, scope.source_id, ReceiverKind.UNKNOWN)

    def _record_value(self, node: ast.Name | ast.Attribute, scope: _Scope, shadowed: frozenset[str]) -> None:
        """A name used without being called. Only names that can resolve are kept: a local or
        parameter of unknown type never could."""
        parts = _dotted_parts(node)
        if parts is None or parts[0] == "super()":
            return
        receiver, reference, binding = self._classify(parts, scope, shadowed)
        if receiver is not ReceiverKind.UNKNOWN:
            self._add_use(UsageKind.VALUE, parts, ".".join(parts), node, scope.source_id, receiver, reference, binding)

    def _record_use(self, usage: UsageKind, node: ast.AST, source_id: str, scope: _Scope) -> None:
        parts = _dotted_parts(node)
        if parts is None or parts[0] == "super()":
            return
        receiver, reference, binding = self._classify(parts, scope, frozenset())
        self._add_use(usage, parts, ".".join(parts), node, source_id, receiver, reference, binding)

    def _record_annotation(self, annotation: ast.AST | None, source_id: str, scope: _Scope) -> None:
        for parts, location in _annotation_names(annotation):
            receiver, reference, binding = self._classify(parts, scope, frozenset())
            self._add_use(UsageKind.ANNOTATION, parts, ".".join(parts), location, source_id, receiver, reference, binding)

    def _add_use(
        self,
        usage: UsageKind,
        parts: tuple[str, ...],
        expression: str,
        node: ast.AST,
        source_id: str | None,
        receiver: ReceiverKind,
        reference: str | None = None,
        binding: Binding | None = None,
    ) -> None:
        line = node.lineno  # type: ignore[attr-defined]
        self._uses.append(
            NameUse(
                usage=usage,
                source_id=source_id,
                parts=parts,
                expression=expression,
                line=line,
                column=self._columns.char_column(line, node.col_offset),  # type: ignore[attr-defined]
                receiver=receiver,
                receiver_ref=reference,
                binding=binding,
            )
        )

    def _classify(
        self, parts: tuple[str, ...], scope: _Scope, shadowed: frozenset[str]
    ) -> tuple[ReceiverKind, str | None, Binding | None]:
        """Decide how the first segment of a dotted name is bound where it is used."""
        head = parts[0]
        if head == "super()":
            method_scope = _enclosing_method(scope)
            if method_scope is None or "super" in shadowed:
                return ReceiverKind.UNKNOWN, None, None
            return ReceiverKind.SUPER, method_scope.class_id, None
        if head in shadowed:
            return ReceiverKind.UNKNOWN, None, None

        current: _Scope | None = scope
        while current is not None:
            if current.kind is _ScopeKind.CLASS:
                # A class body sees its own names, but its methods do not.
                if current is scope and head in current.members:
                    return ReceiverKind.LOCAL_SYMBOL, current.members[head], None
            elif current.kind is _ScopeKind.FUNCTION:
                if head in current.global_names:
                    break
                if head in current.locals:
                    return self._classify_local(head, current)
            current = current.parent
        return ReceiverKind.GLOBAL, None, None

    @staticmethod
    def _classify_local(head: str, scope: _Scope) -> tuple[ReceiverKind, str | None, Binding | None]:
        if head == scope.receiver_name and scope.receiver_kind is not None:
            return scope.receiver_kind, scope.class_id, None
        if head in scope.local_symbols:
            return ReceiverKind.LOCAL_SYMBOL, scope.local_symbols[head], None
        if head in scope.local_imports:
            return ReceiverKind.IMPORT, None, scope.local_imports[head]
        if head in scope.types:
            type_expression = scope.types[head]
            return ReceiverKind.TYPED, type_expression, scope.local_imports.get(type_expression.split(".")[0])
        return ReceiverKind.UNKNOWN, None, None


# -- helpers ----------------------------------------------------------------------


def _collect(roots: list[ast.stmt]) -> _Contents:
    """Iteratively scan one scope's code without entering nested function or class bodies."""
    contents = _Contents()
    plain: set[int] = set()  # ids of Name nodes that are whole targets of an assignment
    # Name/Attribute nodes recorded as something else (callee, decorator, base class, annotation)
    # or that are inner parts of a dotted name: never also recorded as a value use.
    claimed: set[int] = set()
    stack: list[tuple[ast.AST, frozenset[str]]] = [(node, frozenset()) for node in reversed(roots)]
    while stack:
        node, shadowed = stack.pop()

        if isinstance(node, _DEFINITIONS):
            contents.definitions.append(node)
            contents.bound.add(node.name)
            evaluated_here: list[ast.AST] = list(node.decorator_list)
            claimed.update(id(part) for decorator in node.decorator_list for part in _chain(decorator))
            if isinstance(node, ast.ClassDef):
                evaluated_here += node.bases + [keyword.value for keyword in node.keywords]
                claimed.update(id(part) for base in node.bases for part in _chain(base))
            else:
                evaluated_here += node.args.defaults + [d for d in node.args.kw_defaults if d is not None]
            stack.extend((child, shadowed) for child in reversed(evaluated_here))
            continue
        if isinstance(node, ast.Lambda):
            parameters = frozenset(_argument_names(node.args))
            defaults = node.args.defaults + [d for d in node.args.kw_defaults if d is not None]
            stack.append((node.body, shadowed | parameters))
            stack.extend((child, shadowed) for child in reversed(defaults))
            continue
        if isinstance(node, _COMPREHENSIONS):
            targets = frozenset(
                name.id for generator in node.generators for name in _target_names(generator.target)
            )
            inner = shadowed | targets
            stack.extend((child, inner) for child in reversed(list(ast.iter_child_nodes(node))))
            continue

        if isinstance(node, ast.Call):
            contents.calls.append((node, shadowed))
            claimed.update(id(part) for part in _chain(node.func))
        elif isinstance(node, (ast.Name, ast.Attribute)) and isinstance(node.ctx, ast.Load):
            if id(node) not in claimed and _dotted_parts(node) is not None:
                contents.values.append((node, shadowed))
                claimed.update(id(part) for part in _chain(node))
        elif isinstance(node, ast.Attribute):  # ``self.x = ...``: an assignment target, not a use
            claimed.update(id(part) for part in _chain(node))
        elif isinstance(node, ast.Name) and isinstance(node.ctx, (ast.Store, ast.Del)):
            if node.id not in shadowed:
                contents.bound.add(node.id)
                if id(node) not in plain:
                    contents.rebound.add(node.id)
        elif isinstance(node, ast.Global):
            contents.global_names.update(node.names)
        elif isinstance(node, ast.Nonlocal):
            contents.nonlocal_names.update(node.names)
        elif isinstance(node, (ast.Import, ast.ImportFrom)):
            contents.imports.append(node)
            contents.bound.update(binding.name for binding in _import_bindings(node))
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            contents.assignments.append(node)
            if isinstance(node, ast.AnnAssign):  # annotation names are recorded as references
                claimed.update(id(part) for part in ast.walk(node.annotation))
            plain_targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            plain.update(id(target) for target in plain_targets if isinstance(target, ast.Name))
        elif isinstance(node, ast.ExceptHandler) and node.name:
            contents.bound.add(node.name)
        elif isinstance(node, (ast.MatchAs, ast.MatchStar)) and node.name:
            contents.bound.add(node.name)
        elif isinstance(node, ast.MatchMapping) and node.rest:
            contents.bound.add(node.rest)
        elif isinstance(node, (ast.Yield, ast.YieldFrom)):
            contents.has_yield = True
        stack.extend((child, shadowed) for child in reversed(list(ast.iter_child_nodes(node))))
    return contents


def _import_bindings(statement: ast.Import | ast.ImportFrom) -> list[Binding]:
    bindings: list[Binding] = []
    if isinstance(statement, ast.Import):
        for alias in statement.names:
            if alias.asname:
                bindings.append(Binding(alias.asname, statement.lineno, module=alias.name))
            else:
                bindings.append(
                    Binding(alias.name.split(".")[0], statement.lineno, module=alias.name, binds_top_package="." in alias.name)
                )
        return bindings
    module = "." * (statement.level or 0) + (statement.module or "")
    for alias in statement.names:
        if alias.name != "*":
            bindings.append(Binding(alias.asname or alias.name, statement.lineno, module=module, imported_name=alias.name))
    return bindings


def _local_types(
    assignments: list[ast.Assign | ast.AnnAssign], declared: dict[str, str], rebound: set[str]
) -> dict[str, str]:
    """Types of plainly-typed names: an annotation, or one consistent value type across every
    assignment (``x = SomeClass(...)``, ``x = []``). Names also bound in other ways are left untyped."""
    annotated: dict[str, str] = {}
    constructed: dict[str, set[str | None]] = {}
    for statement in assignments:
        if isinstance(statement, ast.AnnAssign):
            if isinstance(statement.target, ast.Name):
                type_expression = _type_expression(statement.annotation)
                if type_expression is None and statement.value is not None:
                    type_expression = _literal_type(statement.value)
                if type_expression:
                    annotated[statement.target.id] = type_expression
            continue
        single = len(statement.targets) == 1 and isinstance(statement.targets[0], ast.Name)
        for target in statement.targets:
            for name in _target_names(target):
                value_type = None
                if single and isinstance(statement.value, ast.Call):
                    parts = _dotted_parts(statement.value.func)
                    value_type = ".".join(parts) if parts and parts[0] != "super()" else None
                elif single:
                    value_type = _literal_type(statement.value)
                constructed.setdefault(name.id, set()).add(value_type)

    types: dict[str, str] = {}
    for name, candidates in constructed.items():
        if name not in declared and name not in rebound and len(candidates) == 1 and None not in candidates:
            types[name] = next(iter(candidates))  # type: ignore[arg-type]
    types.update({name: value for name, value in annotated.items() if name not in declared})
    return types


_LITERAL_TYPES: dict[type[ast.AST], str] = {
    ast.List: "list", ast.ListComp: "list", ast.Dict: "dict", ast.DictComp: "dict",
    ast.Set: "set", ast.SetComp: "set", ast.Tuple: "tuple", ast.JoinedStr: "str",
}


def _literal_type(node: ast.AST) -> str | None:
    """The builtin type of a literal (``[]`` -> ``list``, ``"x"`` -> ``str``), or None."""
    if isinstance(node, ast.Constant):
        value = node.value
        return type(value).__name__ if isinstance(value, (str, bytes, int, float, complex)) and not isinstance(value, bool) else None
    return _LITERAL_TYPES.get(type(node))


def _type_expression(annotation: ast.AST | None) -> str | None:
    """A plain dotted type from an annotation: ``AuthService``, ``"AuthService"``, ``Optional[x.Y]``, ``Y | None``."""
    if annotation is None:
        return None
    if isinstance(annotation, ast.Constant) and isinstance(annotation.value, str):
        return _type_expression(_parse_annotation_string(annotation.value))
    if isinstance(annotation, ast.Subscript):
        wrapper = _dotted_parts(annotation.value)
        name = ".".join(wrapper) if wrapper and wrapper[0] != "super()" else None
        if name is None or name in _SPECIAL_FORMS:
            return None
        if name in _TRANSPARENT_WRAPPERS:
            inner = annotation.slice
            if isinstance(inner, ast.Tuple) and inner.elts:  # Annotated[X, metadata]
                inner = inner.elts[0]
            return _type_expression(inner)
        return name  # ``list[int]`` is a list, ``Repository[User]`` a Repository
    if isinstance(annotation, ast.BinOp) and isinstance(annotation.op, ast.BitOr):
        sides = [side for side in (annotation.left, annotation.right) if not _is_none(side)]
        return _type_expression(sides[0]) if len(sides) == 1 else None
    parts = _dotted_parts(annotation)
    return ".".join(parts) if parts and parts[0] != "super()" else None


def _annotation_names(annotation: ast.AST | None) -> list[tuple[tuple[str, ...], ast.AST]]:
    """Every dotted name inside an annotation, including inside string (forward) references.

    Names parsed out of a string annotation are reported at the string's location.
    """
    found: list[tuple[tuple[str, ...], ast.AST]] = []
    stack: list[tuple[ast.AST, ast.AST | None]] = [(annotation, None)] if annotation is not None else []
    while stack:
        node, location = stack.pop()
        if isinstance(node, (ast.Name, ast.Attribute)):
            parts = _dotted_parts(node)
            if parts and parts[0] != "super()":
                found.append((parts, location or node))
                continue
        if isinstance(node, ast.Constant) and isinstance(node.value, str):
            parsed = _parse_annotation_string(node.value)
            if parsed is not None:
                stack.append((parsed, location or node))
            continue
        stack.extend((child, location) for child in reversed(list(ast.iter_child_nodes(node))))
    return found


def _parse_annotation_string(text: str) -> ast.expr | None:
    """Parse a string annotation as an expression. Parsing only; nothing is evaluated."""
    if len(text) > _MAX_ANNOTATION_STRING:
        return None
    try:
        return ast.parse(text.strip(), mode="eval").body
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return None


def _chain(node: ast.AST) -> list[ast.AST]:
    """``a.b.c`` -> [a.b.c, a.b, a]: a dotted expression and every node inside its chain."""
    parts = [node]
    while isinstance(node, ast.Attribute):
        node = node.value
        parts.append(node)
    return parts


def _dotted_parts(node: ast.AST) -> tuple[str, ...] | None:
    """``a.b.c`` -> ("a", "b", "c"); ``super().m`` -> ("super()", "m"); anything else -> None."""
    parts: list[str] = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if isinstance(node, ast.Name):
        parts.append(node.id)
    elif (
        parts
        and isinstance(node, ast.Call)
        and isinstance(node.func, ast.Name)
        and node.func.id == "super"
        and not node.args
    ):
        parts.append("super()")
    else:
        return None
    return tuple(reversed(parts))


def _target_names(target: ast.AST) -> list[ast.Name]:
    """Plain names bound by an assignment target (``a``, ``a, b``, ``[a, *rest]``)."""
    names: list[ast.Name] = []
    stack = [target]
    while stack:
        node = stack.pop()
        if isinstance(node, ast.Name):
            names.append(node)
        elif isinstance(node, (ast.Tuple, ast.List)):
            stack.extend(reversed(node.elts))
        elif isinstance(node, ast.Starred):
            stack.append(node.value)
    return names


def _parameters(arguments: ast.arguments) -> list[Parameter]:
    """Declared parameters in order, with kinds, annotations and defaults as written."""
    positional = [(argument, ParameterKind.POSITIONAL_ONLY) for argument in arguments.posonlyargs]
    positional += [(argument, ParameterKind.POSITIONAL) for argument in arguments.args]
    # Defaults belong to the last positional parameters.
    defaults: list[ast.expr | None] = [None] * (len(positional) - len(arguments.defaults)) + list(arguments.defaults)
    entries = [(argument, kind, default) for (argument, kind), default in zip(positional, defaults)]
    if arguments.vararg is not None:
        entries.append((arguments.vararg, ParameterKind.VAR_POSITIONAL, None))
    entries += [
        (argument, ParameterKind.KEYWORD_ONLY, default)
        for argument, default in zip(arguments.kwonlyargs, arguments.kw_defaults)
    ]
    if arguments.kwarg is not None:
        entries.append((arguments.kwarg, ParameterKind.VAR_KEYWORD, None))
    return [
        Parameter(
            name=argument.arg,
            kind=kind,
            annotation=clip(_unparse(argument.annotation)) if argument.annotation is not None else None,
            default=clip(_unparse(default)) if default is not None else None,
        )
        for argument, kind, default in entries
    ]


def _argument_names(arguments: ast.arguments) -> list[str]:
    names = [argument.arg for argument in (*arguments.posonlyargs, *arguments.args, *arguments.kwonlyargs)]
    names += [extra.arg for extra in (arguments.vararg, arguments.kwarg) if extra is not None]
    return names


def _enclosing_method(scope: _Scope | None) -> _Scope | None:
    while scope is not None:
        if scope.kind is _ScopeKind.FUNCTION and scope.class_id is not None:
            return scope
        scope = scope.parent
    return None


def _last_segment(decorator: ast.AST) -> str:
    target = decorator.func if isinstance(decorator, ast.Call) else decorator
    parts = _dotted_parts(target)
    return parts[-1] if parts else ""


def _is_none(node: ast.AST) -> bool:
    return isinstance(node, ast.Constant) and node.value is None


def _unparse(node: ast.AST | None) -> str:
    if node is None:
        return ""
    try:
        return ast.unparse(node)
    except (RecursionError, ValueError, AttributeError):
        return ""
