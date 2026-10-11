"""Shared building blocks for structural (symbol) analyzers.

Analyzers work on one file at a time and only parse source text. Anything that
needs other files (imports, base classes, call targets) is recorded as a
``NameUse`` and resolved later by ``app.analyzers.linking``.
"""

from __future__ import annotations

import hashlib
from collections import Counter
from dataclasses import dataclass, field
from enum import Enum

from app.models.enums import StructureStatus, SymbolType, Visibility
from app.models.symbols import Symbol

MAX_TEXT = 200  # cap for decorators, signatures and call expressions copied from source


class UsageKind(Enum):
    CALL = "call"
    DECORATOR = "decorator"
    ANNOTATION = "annotation"
    EXTENDS = "extends"  # explicit superclass / interface-extends
    IMPLEMENTS = "implements"  # explicit implements clause
    SUPERTYPE = "supertype"  # combined lists (C#, Kotlin, Swift): kind depends on the target
    VALUE = "value"  # a name used without being called: passed, stored, compared or read (Python)


class ReceiverKind(Enum):
    """How the first segment of a used name is bound where it is used."""

    GLOBAL = "global"  # resolve in the file's module namespace
    LOCAL_SYMBOL = "local_symbol"  # a function/class defined in an enclosing scope (receiver_ref = symbol id)
    SELF = "self"  # ``self`` in a method (receiver_ref = class id)
    CLS = "cls"  # ``cls`` in a classmethod (receiver_ref = class id)
    SUPER = "super"  # ``super()`` (receiver_ref = class id)
    TYPED = "typed"  # a local whose type is annotated or constructed, or ``X(...)`` itself (receiver_ref = type expression)
    IMPORT = "import"  # a function-local import (binding is set)
    LITERAL = "literal"  # a literal of a builtin type, e.g. ``", ".join(...)``
    UNKNOWN = "unknown"  # a local or parameter of unknown type: never guessed


@dataclass(frozen=True)
class Binding:
    """A name bound in a file's module namespace."""

    name: str
    line: int
    symbol_id: str | None = None  # bound to a symbol defined in this file
    module: str | None = None  # bound by an import; matches ``ImportRecord.module``
    imported_name: str | None = None  # name taken from ``module``; None means the module itself
    binds_top_package: bool = False  # Python ``import a.b.c`` binds ``a``, not ``a.b.c``
    value_type: str | None = None  # declared or constructed type of a variable, as a dotted name


@dataclass(frozen=True)
class NameUse:
    """A use of a name that the linker resolves to a symbol (call, base class, decorator...)."""

    usage: UsageKind
    source_id: str | None  # symbol that contains the use; None = module-level code of the file
    parts: tuple[str, ...]  # dotted name; empty when the callee has no static name
    expression: str  # as written (truncated)
    line: int
    column: int
    receiver: ReceiverKind = ReceiverKind.GLOBAL
    receiver_ref: str | None = None
    binding: Binding | None = None  # function-local import binding (IMPORT receivers and TYPED locals)


@dataclass(frozen=True)
class StructureResult:
    status: StructureStatus
    symbols: tuple[Symbol, ...] = ()
    uses: tuple[NameUse, ...] = ()
    bindings: tuple[Binding, ...] = ()


UNSUPPORTED = StructureResult(StructureStatus.UNSUPPORTED)
FAILED = StructureResult(StructureStatus.FAILED)


@dataclass
class SymbolIdFactory:
    """Deterministic, stable symbol ids.

    The id hashes the file, symbol type, qualified name and occurrence number
    (to separate same-named symbols such as a property getter and its setter).
    Line numbers are not part of the id, so editing other code does not change it.
    """

    file: str
    _seen: Counter[tuple[str, str]] = field(default_factory=Counter)

    def make(self, qualified_name: str, symbol_type: SymbolType) -> str:
        key = (qualified_name, symbol_type.value)
        occurrence = self._seen[key]
        self._seen[key] += 1
        material = f"{self.file}\x00{symbol_type.value}\x00{qualified_name}\x00{occurrence}"
        digest = hashlib.sha1(material.encode("utf-8"), usedforsecurity=False).hexdigest()[:16]
        return f"symbol_{digest}"


def qualify(prefix: str, name: str) -> str:
    return f"{prefix}.{name}" if prefix else name


def clip(text: str, limit: int = MAX_TEXT) -> str:
    """Collapse whitespace and cap length, for text copied from source."""
    collapsed = " ".join(text.split())
    return collapsed if len(collapsed) <= limit else collapsed[: limit - 3] + "..."


def is_constant_name(name: str) -> bool:
    """UPPER_CASE names are constants by convention (``MAX_RETRIES``).

    A single capital letter (``X``, ``T``) is too short to signal the convention.
    """
    letters = [ch for ch in name if ch.isalpha()]
    return len(letters) >= 2 and all(ch.isupper() for ch in letters)


def underscore_visibility(name: str) -> Visibility:
    """Python/Ruby-style convention: a leading underscore marks a non-public name."""
    if name.startswith("_") and not (name.startswith("__") and name.endswith("__")):
        return Visibility.PRIVATE
    return Visibility.PUBLIC
