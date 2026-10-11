"""Cross-file linking: resolve name uses to symbols and build symbol relationships.

Each file's structural analyzer records how names are bound (definitions,
imports, typed variables) and where names are used (calls, base classes,
decorators, annotations). The linker follows those bindings across files with
the Phase 1 import resolver. It reads no files and runs no code.

It only links what the source states:

* Python names are resolved through Python's scoping and import rules
  (``self.method()``, ``super().method()``, ``module.function()``, re-exports in
  ``__init__.py``, a variable whose type is annotated or constructed, ``X().method()``);
* JavaScript/TypeScript base classes are resolved through ``import``/``require``;
* other languages' base types are resolved by name: in the same file, then in
  imported files, then a unique match in the same directory or repository
  (``inferred`` confidence);
* builtins and names imported from outside the repository are ``external``;
* anything else is ``unresolved``, with the name as written. Nothing is guessed.
"""

from __future__ import annotations

import builtins
import posixpath
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field

from app.analyzers.imports.base import ExtractedImport
from app.analyzers.resolution import DependencyResolver
from app.analyzers.symbols.base import Binding, NameUse, ReceiverKind, StructureResult, UsageKind
from app.models.analysis import ImportRecord, Relationship
from app.models.enums import (
    Confidence,
    ImportKind,
    ImportResolution,
    NodeKind,
    RelationshipType,
    SymbolModifier,
    SymbolType,
    TargetResolution,
)
from app.models.symbols import Symbol

_MAX_DEPTH = 8  # re-export chains, attribute walks and base-class searches
_PYTHON_BUILTINS = frozenset(dir(builtins))
# Builtins whose call returns an instance of themselves (``str(x)``, ``Path``-like classes...).
# Builtin functions (``next``, ``getattr``) can return anything; ``type(x)`` and ``super(...)``
# give access to repository classes.
_PYTHON_BUILTIN_TYPES = frozenset(
    name for name in _PYTHON_BUILTINS if isinstance(getattr(builtins, name), type)
) - {"type", "super"}
_JS_GLOBALS = frozenset({
    "Object", "Array", "Function", "Boolean", "Number", "BigInt", "String", "Symbol", "Date", "RegExp", "Promise",
    "Map", "Set", "WeakMap", "WeakSet", "WeakRef", "Proxy", "Reflect", "JSON", "Math", "Intl", "ArrayBuffer",
    "SharedArrayBuffer", "DataView", "Error", "TypeError", "RangeError", "SyntaxError", "ReferenceError",
    "EvalError", "URIError", "AggregateError", "Int8Array", "Uint8Array", "Uint8ClampedArray", "Int16Array",
    "Uint16Array", "Int32Array", "Uint32Array", "Float32Array", "Float64Array", "BigInt64Array", "BigUint64Array",
    "EventTarget", "Event", "CustomEvent", "Node", "Element", "HTMLElement", "Document", "Window", "Request",
    "Response", "Headers", "URL", "URLSearchParams", "Blob", "File", "FormData", "AbortController", "WebSocket",
    "Worker", "ReadableStream", "WritableStream", "TransformStream", "Iterable", "Iterator", "AsyncIterable",
    "PromiseLike", "ArrayLike", "Record", "Partial", "Required", "Readonly", "Pick", "Omit", "Exclude", "Extract",
    "NonNullable", "ReturnType", "Parameters", "InstanceType", "Awaited",
})
# Languages whose files can refer to each other's types without an import.
_FAMILIES = {"C": "C/C++", "C++": "C/C++", "JavaScript": "JS/TS", "TypeScript": "JS/TS"}
_JS_LANGUAGES = frozenset({"JavaScript", "TypeScript"})
_USAGE_RELATIONSHIPS = {
    UsageKind.CALL: RelationshipType.CALLS,
    UsageKind.DECORATOR: RelationshipType.REFERENCES,
    UsageKind.ANNOTATION: RelationshipType.REFERENCES,
    UsageKind.VALUE: RelationshipType.USES,
    UsageKind.EXTENDS: RelationshipType.INHERITS,
    UsageKind.IMPLEMENTS: RelationshipType.IMPLEMENTS,
    UsageKind.SUPERTYPE: RelationshipType.INHERITS,  # becomes IMPLEMENTS when the target is an interface
}
_TYPE_USAGES = frozenset({UsageKind.EXTENDS, UsageKind.IMPLEMENTS, UsageKind.SUPERTYPE})
_INTERNAL_ONLY = frozenset({UsageKind.ANNOTATION, UsageKind.VALUE})  # only repository targets become edges


@dataclass(frozen=True)
class FileStructure:
    """One analyzed file: its structure and its resolved imports."""

    path: str
    language: str
    structure: StructureResult
    imports: Sequence[ImportRecord] = ()


@dataclass(frozen=True)
class _Target:
    resolution: TargetResolution
    symbol: Symbol | None = None
    module: str | None = None  # a module file, while walking ``module.attribute``
    inferred: bool = False

    def weaker(self) -> _Target:
        return _Target(self.resolution, self.symbol, self.module, True)


_UNRESOLVED = _Target(TargetResolution.UNRESOLVED)
_EXTERNAL = _Target(TargetResolution.EXTERNAL)


def _internal(symbol: Symbol | None = None, *, module: str | None = None, inferred: bool = False) -> _Target:
    return _Target(TargetResolution.INTERNAL, symbol, module, inferred)


@dataclass
class _FileIndex:
    path: str
    language: str
    imports: dict[str, ImportRecord] = field(default_factory=dict)
    star_imports: list[ImportRecord] = field(default_factory=list)
    names: dict[str, list[tuple[int, Symbol | Binding]]] = field(default_factory=dict)
    types: dict[str, list[Symbol]] = field(default_factory=lambda: defaultdict(list))

    def lookup(self, name: str, before_line: int | None = None) -> Symbol | Binding | None:
        """The binding of a module-level name: the last one, or the last one before ``before_line``."""
        entries = self.names.get(name, ())
        if before_line is not None:
            entries = [entry for entry in entries if entry[0] <= before_line]
        return entries[-1][1] if entries else None


@dataclass
class LinkResult:
    relationships: list[Relationship]
    call_sites: int


class Linker:
    def __init__(self, files: Iterable[FileStructure], resolver: DependencyResolver) -> None:
        self._resolver = resolver
        self._files: dict[str, _FileIndex] = {}
        self._structures: list[FileStructure] = []
        self._symbols: dict[str, Symbol] = {}
        self._members: dict[str, dict[str, Symbol]] = defaultdict(dict)
        self._value_types: dict[str, str] = {}
        self._types_by_family: dict[str, dict[str, list[Symbol]]] = defaultdict(lambda: defaultdict(list))
        self._bases: dict[str, list[_Target]] = defaultdict(list)
        self._module_cache: dict[tuple[str, str], str | None] = {}
        for item in files:
            self._structures.append(item)
            self._files[item.path] = self._index(item)

    # -- indexing -------------------------------------------------------------------------

    def _index(self, item: FileStructure) -> _FileIndex:
        index = _FileIndex(item.path, item.language)
        for record in item.imports:
            index.imports.setdefault(record.module, record)
            if "*" in record.names and record.resolution is ImportResolution.INTERNAL:
                index.star_imports.append(record)
        entries: dict[str, list[tuple[int, Symbol | Binding]]] = defaultdict(list)
        family = _FAMILIES.get(item.language, item.language)
        for symbol in item.structure.symbols:
            self._symbols[symbol.id] = symbol
            if symbol.parent_id is None:
                entries[symbol.name].append((symbol.start_line, symbol))
            else:
                self._members[symbol.parent_id][symbol.name] = symbol
            if symbol.symbol_type.is_type:
                index.types[symbol.name].append(symbol)
                self._types_by_family[family][symbol.name].append(symbol)
        for binding in item.structure.bindings:
            if binding.symbol_id is not None:  # a module-level variable: already listed as a symbol
                if binding.value_type:
                    self._value_types[binding.symbol_id] = binding.value_type
            else:
                entries[binding.name].append((binding.line, binding))
        index.names = {name: sorted(found, key=lambda entry: entry[0]) for name, found in entries.items()}
        return index

    # -- linking -----------------------------------------------------------------------------

    def link(self) -> LinkResult:
        edges = _EdgeCollector()
        call_sites = 0
        # Base types first: member lookups (``self.m()``, ``super().m()``) search base classes.
        for item in self._structures:
            for use in item.structure.uses:
                if use.usage in _TYPE_USAGES:
                    target = self._resolve(item, use)
                    if use.source_id is not None:
                        self._bases[use.source_id].append(target)
                    edges.add(item.path, use, target, self._relationship_type(use, target))
        for item in self._structures:
            for use in item.structure.uses:
                if use.usage in _TYPE_USAGES:
                    continue
                call_sites += use.usage is UsageKind.CALL
                target = self._resolve(item, use)
                if use.usage in _INTERNAL_ONLY and target.resolution is not TargetResolution.INTERNAL:
                    continue  # ``int``, ``Optional``, reading a builtin... add noise, not knowledge
                edges.add(item.path, use, target, self._relationship_type(use, target))
        return LinkResult(edges.relationships(), call_sites)

    def _relationship_type(self, use: NameUse, target: _Target) -> RelationshipType:
        if use.usage is UsageKind.SUPERTYPE and target.symbol is not None:
            source = self._symbols.get(use.source_id or "")
            if target.symbol.symbol_type is SymbolType.INTERFACE and (
                source is None or source.symbol_type is not SymbolType.INTERFACE
            ):
                return RelationshipType.IMPLEMENTS
        return _USAGE_RELATIONSHIPS[use.usage]

    def _resolve(self, item: FileStructure, use: NameUse) -> _Target:
        index = self._files[item.path]
        try:
            if item.language == "Python":
                target = self._resolve_python(index, use)
            elif item.language in _JS_LANGUAGES:
                target = self._resolve_javascript(index, use)
            else:
                target = self._resolve_by_name(index, use)
        except RecursionError:  # pathological chains; never let one use break the analysis
            return _UNRESOLVED
        if target.resolution is TargetResolution.INTERNAL and target.symbol is None:
            return _UNRESOLVED  # a module is not a call target, base class or reference
        return target

    # -- Python ------------------------------------------------------------------------------

    def _resolve_python(self, index: _FileIndex, use: NameUse) -> _Target:
        parts = use.parts
        receiver = use.receiver
        if receiver is ReceiverKind.LITERAL:
            return _EXTERNAL  # a method of str, list, dict...
        if not parts:
            return _UNRESOLVED  # e.g. ``factory().run()``: the receiver has no static name
        if receiver is ReceiverKind.GLOBAL:
            return self._python_dotted(index, parts, self._definition_line(use))
        if receiver is ReceiverKind.LOCAL_SYMBOL:
            symbol = self._symbols.get(use.receiver_ref or "")
            return self._walk(_internal(symbol), parts[1:]) if symbol else _UNRESOLVED
        if receiver is ReceiverKind.IMPORT and use.binding is not None:
            return self._walk(self._python_import(index, use.binding, 0), parts[1:])
        if receiver in (ReceiverKind.SELF, ReceiverKind.CLS):
            owner = self._symbols.get(use.receiver_ref or "")
            if owner is None:
                return _UNRESOLVED
            if len(parts) == 1:  # ``cls(...)`` instantiates the class (or a subclass at runtime)
                return _internal(owner, inferred=True) if receiver is ReceiverKind.CLS else _UNRESOLVED
            return self._walk(self._member(owner, parts[1], include_self=True), parts[2:])
        if receiver is ReceiverKind.SUPER:
            owner = self._symbols.get(use.receiver_ref or "")
            if owner is None or len(parts) < 2:
                return _UNRESOLVED
            return self._walk(self._super_member(owner, parts[1]), parts[2:])
        if receiver is ReceiverKind.TYPED:
            if len(parts) < 2:
                return _UNRESOLVED
            owner = self._python_type(index, use.receiver_ref or "", use.binding, self._definition_line(use))
            return self._walk(self._instance_member(owner, parts[1]), parts[2:])
        return _UNRESOLVED  # a parameter or local of unknown type

    @staticmethod
    def _definition_line(use: NameUse) -> int | None:
        """Module-level code, decorators and base classes run at definition time: only earlier
        bindings are visible. Function bodies run later and see the final module namespace."""
        if use.source_id is None or use.usage in (UsageKind.DECORATOR, UsageKind.EXTENDS):
            return use.line
        return None

    def _python_dotted(self, index: _FileIndex, parts: tuple[str, ...], before: int | None, depth: int = 0) -> _Target:
        entry = index.lookup(parts[0], before)
        if isinstance(entry, Binding) and entry.binds_top_package:
            return self._python_package_path(index, entry, parts)
        return self._walk(self._python_global(index, parts[0], entry, depth), parts[1:])

    def _python_global(self, index: _FileIndex, name: str, entry: Symbol | Binding | None, depth: int) -> _Target:
        if isinstance(entry, Symbol):
            return _internal(entry)
        if isinstance(entry, Binding):
            return self._python_import(index, entry, depth)
        for record in index.star_imports:  # ``from module import *``
            for path in record.resolved_paths:
                found = self._python_module_attribute(path, name, depth + 1)
                if found.resolution is TargetResolution.INTERNAL:
                    return found.weaker()
        return _EXTERNAL if name in _PYTHON_BUILTINS else _UNRESOLVED

    def _python_import(self, index: _FileIndex, binding: Binding, depth: int) -> _Target:
        record = index.imports.get(binding.module or "")
        if record is None or record.resolution is ImportResolution.UNRESOLVED:
            return _UNRESOLVED
        if record.resolution is ImportResolution.EXTERNAL:
            return _EXTERNAL
        if binding.imported_name is None:  # ``import a.b as x``: x is the module a.b
            return _internal(module=record.resolved_paths[0]) if record.resolved_paths else _UNRESOLVED
        # ``from m import name``: an attribute of m, or else the submodule m.name.
        module_file = self._python_module_file(index.path, binding.module or "")
        if module_file is not None:
            found = self._python_module_attribute(module_file, binding.imported_name, depth + 1, submodules=False)
            if found.resolution is not TargetResolution.UNRESOLVED:
                return found
        submodule = self._python_module_file(index.path, _join_module(binding.module or "", binding.imported_name))
        return _internal(module=submodule) if submodule else _UNRESOLVED

    def _python_package_path(self, index: _FileIndex, binding: Binding, parts: tuple[str, ...]) -> _Target:
        """``import a.b.c`` binds ``a``; ``a.b.c.f()`` walks into module a.b.c."""
        record = index.imports.get(binding.module or "")
        if record is None or record.resolution is ImportResolution.UNRESOLVED:
            return _UNRESOLVED
        if record.resolution is ImportResolution.EXTERNAL:
            return _EXTERNAL
        imported = (binding.module or "").split(".")
        matched = 0
        while matched < min(len(parts), len(imported)) and parts[matched] == imported[matched]:
            matched += 1
        if matched == len(imported):
            module_file = record.resolved_paths[0] if record.resolved_paths else None
        else:  # ``a.helper()`` after ``import a.b``: a's own namespace
            module_file = self._python_module_file(index.path, ".".join(parts[:matched]))
        if module_file is None:
            return _UNRESOLVED
        return self._walk(_internal(module=module_file), parts[matched:])

    def _python_module_file(self, importer: str, module: str) -> str | None:
        """The repository file of a Python module, as Phase 1 import resolution finds it."""
        key = (importer, module)
        if key not in self._module_cache:
            resolution = self._resolver.resolve(
                "Python", importer, ExtractedImport(module, ImportKind.IMPORT, 1, is_relative=module.startswith("."))
            )
            path = resolution.paths[0] if resolution.status is ImportResolution.INTERNAL and resolution.paths else None
            self._module_cache[key] = path
        return self._module_cache[key]

    def _python_module_attribute(self, path: str, name: str, depth: int, *, submodules: bool = True) -> _Target:
        index = self._files.get(path)
        if index is None or depth > _MAX_DEPTH:
            return _UNRESOLVED
        entry = index.lookup(name)
        if entry is not None:
            return self._python_global(index, name, entry, depth)
        if submodules and posixpath.basename(path).startswith("__init__."):
            submodule = self._python_module_file(path, "." + name)  # package attribute: a submodule
            if submodule is not None:
                return _internal(module=submodule, inferred=True)
        for record in index.star_imports:
            for star_path in record.resolved_paths:
                found = self._python_module_attribute(star_path, name, depth + 1)
                if found.resolution is TargetResolution.INTERNAL:
                    return found.weaker()
        return _UNRESOLVED

    def _python_type(
        self, index: _FileIndex, expression: str, binding: Binding | None, before: int | None = None
    ) -> _Target:
        """The class named by a type expression such as ``AuthService`` or ``services.AuthService``:
        a repository type, an external type (``Path``, ``list``), or unresolved."""
        parts = tuple(part for part in expression.split(".") if part)
        if not parts:
            return _UNRESOLVED
        if binding is not None:
            target = self._walk(self._python_import(index, binding, 0), parts[1:])
        else:
            target = self._python_dotted(index, parts, before)
        if target.resolution is TargetResolution.EXTERNAL:
            is_builtin = binding is None and len(parts) == 1 and index.lookup(parts[0], before) is None
            if is_builtin and parts[0] not in _PYTHON_BUILTIN_TYPES:
                return _UNRESOLVED  # ``next(...)``, ``getattr(...)``, ``type(x)``: not a known type
            return target
        symbol = target.symbol
        return _internal(symbol) if symbol is not None and symbol.symbol_type.is_type else _UNRESOLVED

    def _instance_member(self, instance_of: _Target, name: str) -> _Target:
        """``name`` on an instance of a type. Relies on a declared or constructed type: ``inferred``."""
        if instance_of.resolution is TargetResolution.EXTERNAL:
            return _EXTERNAL
        if instance_of.symbol is None:
            return _UNRESOLVED
        return self._member(instance_of.symbol, name, include_self=True).weaker()

    # -- attribute and member walks ----------------------------------------------------------

    def _walk(self, target: _Target, rest: Sequence[str]) -> _Target:
        """Follow ``.attribute`` segments from a module or symbol target."""
        for depth, name in enumerate(rest):
            if target.resolution is not TargetResolution.INTERNAL or depth > _MAX_DEPTH:
                return target
            if target.symbol is None:
                found = self._python_module_attribute(target.module or "", name, depth + 1)
                target = found.weaker() if target.inferred and found.resolution is TargetResolution.INTERNAL else found
                continue
            symbol = target.symbol
            if symbol.symbol_type.is_container:
                member = self._member(symbol, name, include_self=True)
            elif symbol.id in self._value_types:  # a module variable holding an instance
                owner = self._python_type(self._files[symbol.file_path], self._value_types[symbol.id], None)
                member = self._instance_member(owner, name)
            else:
                return _UNRESOLVED
            target = member.weaker() if target.inferred and member.resolution is TargetResolution.INTERNAL else member
        return target

    def _member(self, owner: Symbol, name: str, *, include_self: bool) -> _Target:
        """``name`` in ``owner`` or, breadth-first, in its repository base classes (``inferred``)."""
        queue = [owner] if include_self else self._internal_bases(owner)
        seen: set[str] = set()
        while queue and len(seen) <= _MAX_DEPTH * 4:
            current = queue.pop(0)
            if current.id in seen:
                continue
            seen.add(current.id)
            member = self._members.get(current.id, {}).get(name)
            if member is not None:
                return _internal(member, inferred=current is not owner)
            queue.extend(self._internal_bases(current))
        return _UNRESOLVED

    def _super_member(self, owner: Symbol, name: str) -> _Target:
        """``super().name``: the first repository ancestor that defines it. When none does and no
        ancestor has an unresolved base, it can only come from outside the repository (an external
        base class or ``object``)."""
        found = self._member(owner, name, include_self=False)
        if found.resolution is TargetResolution.INTERNAL:
            return found
        ancestors = [owner, *self._ancestors(owner)]
        if any(base.resolution is TargetResolution.UNRESOLVED for ancestor in ancestors for base in self._bases[ancestor.id]):
            return _UNRESOLVED
        return _EXTERNAL  # only external bases (or the implicit ``object``) remain

    def _internal_bases(self, symbol: Symbol) -> list[Symbol]:
        return [base.symbol for base in self._bases.get(symbol.id, ()) if base.symbol is not None]

    def _ancestors(self, symbol: Symbol) -> list[Symbol]:
        found: list[Symbol] = []
        queue = self._internal_bases(symbol)
        while queue and len(found) <= _MAX_DEPTH * 4:
            current = queue.pop(0)
            if current not in found and current is not symbol:
                found.append(current)
                queue.extend(self._internal_bases(current))
        return found

    # -- JavaScript / TypeScript ----------------------------------------------------------------

    def _resolve_javascript(self, index: _FileIndex, use: NameUse, depth: int = 0) -> _Target:
        parts = use.parts
        entry = index.lookup(parts[0])
        if isinstance(entry, Symbol):
            return self._walk_members(_internal(entry), parts[1:])
        if isinstance(entry, Binding):
            return self._walk_members(self._javascript_import(index, entry, parts, depth), parts[1:])
        return _EXTERNAL if parts[0] in _JS_GLOBALS else _UNRESOLVED

    def _javascript_import(self, index: _FileIndex, binding: Binding, parts: tuple[str, ...], depth: int) -> _Target:
        record = index.imports.get(binding.module or "")
        if record is None or record.resolution is ImportResolution.UNRESOLVED:
            return _UNRESOLVED
        if record.resolution is ImportResolution.EXTERNAL:
            return _EXTERNAL
        path = record.resolved_paths[0] if record.resolved_paths else None
        if path is None or depth > _MAX_DEPTH:
            return _UNRESOLVED
        if binding.imported_name is None:  # ``import * as ns``: ``ns.Base`` names an export
            if len(parts) < 2:
                return _UNRESOLVED
            return self._javascript_export(path, parts[1], depth + 1)
        return self._javascript_export(path, binding.imported_name, depth + 1)

    def _javascript_export(self, path: str, name: str, depth: int) -> _Target:
        index = self._files.get(path)
        if index is None or depth > _MAX_DEPTH:
            return _UNRESOLVED
        if name == "default":
            for entries in index.names.values():
                for _, entry in entries:
                    if isinstance(entry, Symbol) and SymbolModifier.DEFAULT_EXPORT in entry.metadata.modifiers:
                        return _internal(entry)
            return _UNRESOLVED
        entry = index.lookup(name)
        if isinstance(entry, Symbol):
            return _internal(entry)
        if isinstance(entry, Binding):  # ``export { X } from "./x"``
            return self._javascript_import(index, entry, (name,), depth + 1)
        return _UNRESOLVED

    def _walk_members(self, target: _Target, rest: Sequence[str]) -> _Target:
        for name in rest:
            if target.resolution is not TargetResolution.INTERNAL or target.symbol is None:
                return target
            if not target.symbol.symbol_type.is_container:
                return _UNRESOLVED
            target = self._member(target.symbol, name, include_self=True)
        return target

    # -- other languages: by name ----------------------------------------------------------------

    def _resolve_by_name(self, index: _FileIndex, use: NameUse) -> _Target:
        """Base types in languages without import bindings: same file, imported files, then a
        unique match in the same directory or the whole repository (``inferred``)."""
        parts = use.parts
        name = parts[-1]
        candidates = self._matching(index.types.get(name, ()), parts, use.source_id)
        if len(candidates) == 1:
            return _internal(candidates[0])
        if len(candidates) > 1:
            return _UNRESOLVED  # ambiguous: never pick one

        imported = {
            path
            for record in index.imports.values()
            if record.resolution is ImportResolution.INTERNAL
            for path in record.resolved_paths
            if path != index.path
        }
        candidates = self._matching(
            [symbol for path in sorted(imported) if path in self._files for symbol in self._files[path].types.get(name, ())],
            parts, use.source_id,
        )
        if len(candidates) == 1:
            return _internal(candidates[0])

        for record in index.imports.values():  # ``import java.io.Closeable``
            if record.module == name or record.module.endswith(("." + name, "::" + name, "\\" + name)):
                if record.resolution is ImportResolution.EXTERNAL:
                    return _EXTERNAL
                if record.resolution is ImportResolution.UNRESOLVED:
                    return _UNRESOLVED

        family = _FAMILIES.get(index.language, index.language)
        everywhere = self._matching(self._types_by_family[family].get(name, ()), parts, use.source_id)
        directory = posixpath.dirname(index.path)
        nearby = [symbol for symbol in everywhere if posixpath.dirname(symbol.file_path) == directory]
        for group in (nearby, everywhere):
            if len(group) == 1:
                return _internal(group[0], inferred=True)
            if len(group) > 1:
                return _UNRESOLVED
        return _UNRESOLVED

    @staticmethod
    def _matching(symbols: Iterable[Symbol], parts: tuple[str, ...], source_id: str | None) -> list[Symbol]:
        """Type symbols matching a possibly qualified name (``Base``, ``ns.Base``, ``com.acme.Base``)."""
        written = ".".join(parts)
        matches: list[Symbol] = []
        for symbol in symbols:
            if symbol.id == source_id:
                continue
            if len(parts) > 1:
                package = posixpath.dirname(symbol.file_path).replace("/", ".")
                qualified = symbol.qualified_name
                in_file = qualified == written or qualified.endswith("." + written)
                if not (in_file or f".{package}.{qualified}".endswith("." + written)):
                    continue
            matches.append(symbol)
        return matches


class _EdgeCollector:
    """Merges uses into relationships: one edge per (type, source, target), with every source line."""

    def __init__(self) -> None:
        self._edges: dict[tuple[str, str, str, str], Relationship] = {}

    def add(self, file_path: str, use: NameUse, target: _Target, relationship: RelationshipType) -> None:
        source = use.source_id or file_path
        resolved = target.resolution is TargetResolution.INTERNAL and target.symbol is not None
        target_id = target.symbol.id if resolved and target.symbol is not None else None
        key = (relationship.value, source, target_id or "", "" if target_id else f"{target.resolution.value}:{use.expression}")
        confidence = (Confidence.INFERRED if target.inferred else Confidence.CONFIRMED) if resolved else None
        edge = self._edges.get(key)
        if edge is None:
            self._edges[key] = Relationship(
                source=source,
                target=target_id,
                type=relationship,
                source_kind=NodeKind.SYMBOL if use.source_id else NodeKind.FILE,
                target_kind=NodeKind.SYMBOL if target_id else None,
                resolution=target.resolution,  # ``_resolve`` never returns an internal target without a symbol
                target_name=use.expression,
                confidence=confidence,
                lines=[use.line],
            )
            return
        if use.line not in edge.lines:
            edge.lines.append(use.line)
        if confidence is Confidence.CONFIRMED:
            edge.confidence = Confidence.CONFIRMED  # the strongest evidence wins

    def relationships(self) -> list[Relationship]:
        edges = list(self._edges.values())
        for edge in edges:
            edge.lines.sort()
        edges.sort(key=lambda edge: (edge.type.value, edge.source, edge.target or "", edge.target_name or ""))
        return edges


def _join_module(module: str, name: str) -> str:
    """``app.models`` + ``User`` -> ``app.models.User``; ``.`` + ``deps`` -> ``.deps``."""
    return module + name if module.endswith(".") or not module else f"{module}.{name}"
