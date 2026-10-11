"""Enumerations shared by the analyzers and the API schema."""

from __future__ import annotations

from enum import Enum


class LanguageCategory(str, Enum):
    PROGRAMMING = "programming"
    MARKUP = "markup"
    STYLESHEET = "stylesheet"
    QUERY = "query"
    DATA = "data"
    DOCUMENTATION = "documentation"
    BUILD = "build"
    UNKNOWN = "unknown"

    @property
    def is_source(self) -> bool:
        return self in _SOURCE_CATEGORIES


_SOURCE_CATEGORIES = frozenset(
    {
        LanguageCategory.PROGRAMMING,
        LanguageCategory.MARKUP,
        LanguageCategory.STYLESHEET,
        LanguageCategory.QUERY,
    }
)


class ImportKind(str, Enum):
    IMPORT = "import"  # Python/JS/Java/Go/Swift ``import``
    FROM_IMPORT = "from_import"  # Python ``from x import y``
    REQUIRE = "require"  # CommonJS/Ruby/PHP ``require``-style loading
    DYNAMIC_IMPORT = "dynamic_import"  # JS ``import("x")`` with a literal specifier
    RE_EXPORT = "re_export"  # JS ``export ... from "x"``
    INCLUDE = "include"  # C/C++ ``#include``, PHP ``include``
    USE = "use"  # Rust/PHP/C# ``use``/``using``
    MODULE = "module"  # Rust ``mod name;``
    SOURCE = "source"  # Shell ``source file`` / ``. file``
    REFERENCE = "reference"  # HTML src/href, CSS ``@import``


class ImportResolution(str, Enum):
    INTERNAL = "internal"  # resolved to a file in the analyzed repository
    EXTERNAL = "external"  # outside the repository: stdlib, third-party package, system header, URL
    UNRESOLVED = "unresolved"  # could not be resolved: broken path, alias, or no resolver yet


class RelationshipType(str, Enum):
    IMPORTS = "imports"  # file -> file, from resolved imports (unchanged since Phase 1)
    CONTAINS = "contains"  # file -> symbol declared at the file's top level
    PARENT_OF = "parent_of"  # symbol -> symbol declared directly inside it (class -> method, function -> nested function)
    CALLS = "calls"  # caller (symbol, or file for module-level code) -> callee
    INHERITS = "inherits"  # subtype -> supertype (class extends class, interface extends interface)
    IMPLEMENTS = "implements"  # type -> interface / protocol / trait
    REFERENCES = "references"  # symbol -> symbol named in a decorator or type annotation
    USES = "uses"  # symbol (or file) -> symbol it uses without calling: passed, stored or read (Python)


class NodeKind(str, Enum):
    """What a relationship endpoint identifies: a file path or a symbol id."""

    FILE = "file"
    SYMBOL = "symbol"


class Confidence(str, Enum):
    # Established by syntax plus an explicit static binding: a definition in scope,
    # an import that resolves to the defining file, or ``self.m()`` where the class defines m.
    CONFIRMED = "confirmed"
    # Depends on a stated assumption: a variable's type taken from its annotation or
    # constructor, a member found in a base class, or a unique-name match across files.
    INFERRED = "inferred"


class TargetResolution(str, Enum):
    """Where the target of a symbol relationship (call, base class, decorator...) lives."""

    INTERNAL = "internal"  # a file or symbol in the analyzed repository
    EXTERNAL = "external"  # a builtin, or a name imported from outside the repository
    UNRESOLVED = "unresolved"  # cannot be determined statically; never guessed


class StructureStatus(str, Enum):
    """How completely a file's symbols could be extracted."""

    PARSED = "parsed"  # parsed without syntax errors
    PARTIAL = "partial"  # parsed with syntax errors; symbols in broken regions are omitted
    FAILED = "failed"  # the parser rejected the file; no symbols were extracted
    UNSUPPORTED = "unsupported"  # no structural analyzer for this language


class SymbolType(str, Enum):
    MODULE = "module"  # namespaces and inline modules (C#, C++, Rust, TypeScript, Ruby)
    CLASS = "class"
    STRUCT = "struct"
    INTERFACE = "interface"  # interfaces, Swift protocols, Rust traits
    ENUM = "enum"
    TYPE = "type"  # type aliases and typedefs
    FUNCTION = "function"
    ASYNC_FUNCTION = "async_function"
    METHOD = "method"
    ASYNC_METHOD = "async_method"
    PROPERTY = "property"  # class attributes and fields
    VARIABLE = "variable"
    CONSTANT = "constant"

    @property
    def is_callable(self) -> bool:
        return self in _CALLABLE_TYPES

    @property
    def is_type(self) -> bool:
        return self in _TYPE_TYPES

    @property
    def is_container(self) -> bool:
        """Types whose children are members (``Class.member``)."""
        return self in _TYPE_TYPES or self is SymbolType.MODULE


_CALLABLE_TYPES = frozenset(
    {SymbolType.FUNCTION, SymbolType.ASYNC_FUNCTION, SymbolType.METHOD, SymbolType.ASYNC_METHOD}
)
_TYPE_TYPES = frozenset(
    {SymbolType.CLASS, SymbolType.STRUCT, SymbolType.INTERFACE, SymbolType.ENUM, SymbolType.TYPE}
)


class ParameterKind(str, Enum):
    POSITIONAL_ONLY = "positional_only"  # Python parameters before ``/``
    POSITIONAL = "positional"  # an ordinary parameter (Python: positional-or-keyword)
    KEYWORD_ONLY = "keyword_only"  # Python parameters after ``*``
    VAR_POSITIONAL = "var_positional"  # ``*args``, ``...rest``, varargs
    VAR_KEYWORD = "var_keyword"  # ``**kwargs``, Ruby ``**opts``
    BLOCK = "block"  # Ruby ``&block``


class Visibility(str, Enum):
    PUBLIC = "public"
    PROTECTED = "protected"
    INTERNAL = "internal"  # package / assembly / crate scope
    PRIVATE = "private"  # class- or module-private (incl. Python's leading underscore convention)


class SymbolModifier(str, Enum):
    STATIC = "static"
    ABSTRACT = "abstract"
    EXPORTED = "exported"  # JS/TS ``export``
    DEFAULT_EXPORT = "default_export"  # JS/TS ``export default``
    ACCESSOR = "accessor"  # getters/setters, Python ``@property``
    CLASS_METHOD = "class_method"  # Python ``@classmethod``
    GENERATOR = "generator"
    DECLARATION = "declaration"  # declared without a body (prototypes, interface members)
    READONLY = "readonly"


class NodeType(str, Enum):
    """Knowledge-graph node types (Phase 3)."""

    REPOSITORY = "repository"
    DIRECTORY = "directory"
    FILE = "file"
    MODULE = "module"  # namespaces and inline modules declared inside files
    CLASS = "class"  # classes and structs
    FUNCTION = "function"  # functions and async functions
    METHOD = "method"  # methods and async methods
    VARIABLE = "variable"  # variables, constants and properties
    INTERFACE = "interface"
    TYPE = "type"
    ENUM = "enum"

    @property
    def is_symbol(self) -> bool:
        return self not in _STRUCTURE_NODE_TYPES


_STRUCTURE_NODE_TYPES = frozenset({NodeType.REPOSITORY, NodeType.DIRECTORY, NodeType.FILE})

# Every Phase 2 symbol type maps to one node type; the exact type stays in node metadata.
SYMBOL_NODE_TYPES: dict[SymbolType, NodeType] = {
    SymbolType.MODULE: NodeType.MODULE,
    SymbolType.CLASS: NodeType.CLASS,
    SymbolType.STRUCT: NodeType.CLASS,
    SymbolType.INTERFACE: NodeType.INTERFACE,
    SymbolType.ENUM: NodeType.ENUM,
    SymbolType.TYPE: NodeType.TYPE,
    SymbolType.FUNCTION: NodeType.FUNCTION,
    SymbolType.ASYNC_FUNCTION: NodeType.FUNCTION,
    SymbolType.METHOD: NodeType.METHOD,
    SymbolType.ASYNC_METHOD: NodeType.METHOD,
    SymbolType.PROPERTY: NodeType.VARIABLE,
    SymbolType.VARIABLE: NodeType.VARIABLE,
    SymbolType.CONSTANT: NodeType.VARIABLE,
}


class EdgeType(str, Enum):
    """Knowledge-graph relationship types (Phase 3)."""

    IMPORTS = "imports"  # file -> file (or an external/unresolved module, target null)
    CONTAINS = "contains"  # repository/directory -> directory/file; symbol -> nested symbol
    PARENT_OF = "parent_of"  # reserved: symbol nesting is recorded once, as ``contains``
    CALLS = "calls"  # caller symbol (or file, for module-level code) -> callee
    INHERITS = "inherits"  # subtype -> supertype
    IMPLEMENTS = "implements"  # type -> interface / protocol / trait
    REFERENCES = "references"  # symbol -> symbol named in a decorator or type annotation
    DEFINES = "defines"  # file -> symbol declared at its top level
    USES = "uses"  # symbol (or file) -> symbol used without being called: passed, stored or read
    DEPENDS_ON = "depends_on"  # file -> file whose symbols its code calls, extends or references


# Edges that express "source needs target" (as opposed to structure).
DEPENDENCY_EDGE_TYPES = frozenset({
    EdgeType.IMPORTS, EdgeType.DEPENDS_ON, EdgeType.CALLS, EdgeType.INHERITS,
    EdgeType.IMPLEMENTS, EdgeType.REFERENCES, EdgeType.USES,
})
STRUCTURE_EDGE_TYPES = frozenset({EdgeType.CONTAINS, EdgeType.DEFINES, EdgeType.PARENT_OF})


class CycleKind(str, Enum):
    """Which part of the graph a cycle search covers."""

    IMPORTS = "imports"  # files, through ``imports``
    FILES = "files"  # files, through ``imports`` and ``depends_on``
    CALLS = "calls"  # symbols, through ``calls`` (recursion is a one-node cycle)
    SYMBOLS = "symbols"  # symbols, through calls, inheritance, implementation, references and uses


class SkipReason(str, Enum):
    IGNORED_DIRECTORY = "ignored_directory"
    IGNORED_FILE = "ignored_file"
    BINARY = "binary"
    TOO_LARGE = "too_large"
    SYMLINK = "symlink"
    SPECIAL_FILE = "special_file"
    PERMISSION_DENIED = "permission_denied"
    READ_ERROR = "read_error"
