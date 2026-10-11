"""Python structural analysis: symbols, hierarchy, locations, parameters, metrics and ids."""

from __future__ import annotations

from app.analyzers.symbols import StructureAnalyzer
from app.analyzers.symbols.base import ReceiverKind, StructureResult, UsageKind
from app.models.enums import ParameterKind, StructureStatus, SymbolModifier, SymbolType, Visibility
from app.models.symbols import Symbol

AUTH = '''\
import hashlib
from .base import BaseService

MAX_RETRIES = 3
default_timeout = 30


class AuthService(BaseService):
    """Authenticates users."""

    realm = "users"

    def __init__(self, repo):
        self.repo = repo

    def authenticate(self, username, password):
        def check(value):
            return hashlib.sha256(value.encode()).hexdigest()

        if username and password:
            return check(password)
        return None

    async def logout(self, session):
        await session.close()

    @staticmethod
    def version():
        return 1


async def fetch(url, *, timeout=5):
    return url
'''


def analyze(text: str, path: str = "services/auth.py") -> StructureResult:
    return StructureAnalyzer().analyze("Python", text, path)


def by_name(result: StructureResult) -> dict[str, Symbol]:
    return {symbol.qualified_name: symbol for symbol in result.symbols}


def test_detects_classes_functions_methods_and_variables() -> None:
    result = analyze(AUTH)
    symbols = by_name(result)

    assert result.status is StructureStatus.PARSED
    assert {name: symbol.symbol_type for name, symbol in symbols.items()} == {
        "MAX_RETRIES": SymbolType.CONSTANT,
        "default_timeout": SymbolType.VARIABLE,
        "AuthService": SymbolType.CLASS,
        "AuthService.realm": SymbolType.PROPERTY,
        "AuthService.__init__": SymbolType.METHOD,
        "AuthService.authenticate": SymbolType.METHOD,
        "AuthService.authenticate.check": SymbolType.FUNCTION,
        "AuthService.logout": SymbolType.ASYNC_METHOD,
        "AuthService.version": SymbolType.METHOD,
        "fetch": SymbolType.ASYNC_FUNCTION,
    }
    assert all(symbol.language == "Python" and symbol.file_path == "services/auth.py" for symbol in result.symbols)


def test_hierarchy_uses_parent_ids() -> None:
    symbols = by_name(analyze(AUTH))
    service = symbols["AuthService"]

    assert service.parent_id is None
    assert symbols["fetch"].parent_id is None
    for method in ("__init__", "authenticate", "logout", "version", "realm"):
        assert symbols[f"AuthService.{method}"].parent_id == service.id
    nested = symbols["AuthService.authenticate.check"]
    assert nested.parent_id == symbols["AuthService.authenticate"].id
    assert nested.name == "check"


def test_source_locations_are_exact() -> None:
    symbols = by_name(analyze(AUTH))

    service = symbols["AuthService"]
    assert (service.start_line, service.end_line, service.start_column) == (8, 29, 0)
    authenticate = symbols["AuthService.authenticate"]
    assert (authenticate.start_line, authenticate.end_line, authenticate.start_column) == (16, 22, 4)
    assert authenticate.end_column == len("        return None")
    check = symbols["AuthService.authenticate.check"]
    assert (check.start_line, check.end_line, check.start_column) == (17, 18, 8)
    constant = symbols["MAX_RETRIES"]
    assert (constant.start_line, constant.end_line, constant.start_column, constant.end_column) == (4, 4, 0, 15)


def test_columns_count_characters_not_bytes() -> None:
    text = 'GREETING = "héllo wörld"; LATER = 1\n\ndef ünïcode():\n    return "é"\n'
    symbols = by_name(analyze(text))

    assert symbols["LATER"].start_column == text.index("LATER")
    assert symbols["ünïcode"].start_column == 0
    assert symbols["GREETING"].end_column == len('GREETING = "héllo wörld"')


def test_decorators_and_modifiers() -> None:
    text = (
        "import functools\n\n"
        "class Shape:\n"
        "    @property\n"
        "    def area(self): ...\n"
        "    @area.setter\n"
        "    def area(self, value): ...\n"
        "    @classmethod\n"
        "    def unit(cls): ...\n"
        "    @functools.lru_cache(maxsize=None)\n"
        "    def cached(self): ...\n"
        "    def items(self):\n"
        "        yield 1\n"
    )
    symbols = analyze(text).symbols
    getter, setter = [symbol for symbol in symbols if symbol.name == "area"]

    assert getter.decorators == ["property"]
    assert setter.decorators == ["area.setter"]
    assert SymbolModifier.ACCESSOR in getter.metadata.modifiers
    unit = next(symbol for symbol in symbols if symbol.name == "unit")
    assert SymbolModifier.CLASS_METHOD in unit.metadata.modifiers
    cached = next(symbol for symbol in symbols if symbol.name == "cached")
    assert cached.decorators == ["functools.lru_cache(maxsize=None)"]
    items = next(symbol for symbol in symbols if symbol.name == "items")
    assert SymbolModifier.GENERATOR in items.metadata.modifiers


def test_inheritance_is_recorded_as_written() -> None:
    result = analyze("import abc\nclass Base: ...\nclass Admin(Base, abc.ABC, metaclass=abc.ABCMeta): ...\n")
    admin = by_name(result)["Admin"]

    assert admin.metadata.bases == ["Base", "abc.ABC"]
    extends = [use for use in result.uses if use.usage is UsageKind.EXTENDS]
    assert [(use.source_id, use.parts) for use in extends] == [(admin.id, ("Base",)), (admin.id, ("abc", "ABC"))]


def test_parameters_kinds_annotations_and_defaults() -> None:
    text = "def f(a, b: int, /, c=1, *args: str, d, e: 'Repo' = None, **kwargs) -> bool: ...\n"
    function = by_name(analyze(text))["f"]
    parameters = [(p.name, p.kind, p.annotation, p.default) for p in function.metadata.parameters]

    assert parameters == [
        ("a", ParameterKind.POSITIONAL_ONLY, None, None),
        ("b", ParameterKind.POSITIONAL_ONLY, "int", None),
        ("c", ParameterKind.POSITIONAL, None, "1"),
        ("args", ParameterKind.VAR_POSITIONAL, "str", None),
        ("d", ParameterKind.KEYWORD_ONLY, None, None),
        ("e", ParameterKind.KEYWORD_ONLY, "'Repo'", "None"),
        ("kwargs", ParameterKind.VAR_KEYWORD, None, None),
    ]
    assert function.metadata.return_type == "bool"
    assert function.metadata.signature.startswith("(a, b: int, /")
    assert function.metrics is not None and function.metrics.parameter_count == 7


def test_methods_do_not_count_the_receiver() -> None:
    symbols = by_name(analyze(AUTH))

    assert symbols["AuthService.authenticate"].metrics.parameter_count == 2
    assert symbols["AuthService.version"].metrics.parameter_count == 0  # staticmethod: no receiver
    assert [p.name for p in symbols["AuthService.authenticate"].metadata.parameters] == ["self", "username", "password"]


def test_function_metrics() -> None:
    text = (
        "def route(request, user):\n"           # 1
        "    if request.method == 'GET':\n"      # +1 if
        "        for item in user.items:\n"      # +1 for
        "            if item and item.ok:\n"     # +1 if, +1 and
        "                return item\n"
        "    elif request.method == 'POST':\n"   # +1 elif (same nesting level)
        "        try:\n"
        "            return save(user)\n"
        "        except ValueError:\n"           # +1 handler
        "            return None\n"
        "    return [x for x in user if x]\n"    # +1 comprehension, +1 its condition
    )
    metrics = by_name(analyze(text))["route"].metrics

    assert metrics is not None
    assert metrics.line_count == 11
    assert metrics.parameter_count == 2
    assert metrics.cyclomatic_complexity == 9
    assert metrics.nesting_depth == 3


def test_nested_function_complexity_is_not_counted_in_parent() -> None:
    text = "def outer():\n    def inner(x):\n        if x:\n            return 1\n    return inner\n"
    symbols = by_name(analyze(text))

    assert symbols["outer"].metrics.cyclomatic_complexity == 1
    assert symbols["outer.inner"].metrics.cyclomatic_complexity == 2


def test_visibility_follows_underscore_convention() -> None:
    symbols = by_name(analyze("class A:\n    def _helper(self): ...\n    def __init__(self): ...\n    def run(self): ...\n"))

    assert symbols["A._helper"].metadata.visibility is Visibility.PRIVATE
    assert symbols["A.__init__"].metadata.visibility is Visibility.PUBLIC
    assert symbols["A.run"].metadata.visibility is Visibility.PUBLIC


def test_imports_become_bindings() -> None:
    result = analyze("import os.path\nimport numpy as np\nfrom . import deps\nfrom ..db import get_session as session\n")
    bindings = {binding.name: binding for binding in result.bindings}

    assert bindings["os"].module == "os.path" and bindings["os"].binds_top_package
    assert bindings["np"].module == "numpy" and bindings["np"].imported_name is None
    assert (bindings["deps"].module, bindings["deps"].imported_name) == (".", "deps")
    assert (bindings["session"].module, bindings["session"].imported_name) == ("..db", "get_session")


def test_call_receivers_are_classified_without_guessing() -> None:
    text = (
        "class Service:\n"
        "    def run(self, other, repo: 'Repo'):\n"
        "        self.helper()\n"
        "        super().run()\n"
        "        other.anything()\n"
        "        repo.save()\n"
        "        ', '.join([])\n"
        "        local = Service()\n"
        "        local.helper()\n"
        "    def helper(self): ...\n"
    )
    uses = {use.expression: use for use in analyze(text).uses if use.usage is UsageKind.CALL}

    assert uses["self.helper"].receiver is ReceiverKind.SELF
    assert uses["super().run"].receiver is ReceiverKind.SUPER
    assert uses["other.anything"].receiver is ReceiverKind.UNKNOWN  # an untyped parameter
    assert (uses["repo.save"].receiver, uses["repo.save"].receiver_ref) == (ReceiverKind.TYPED, "Repo")
    assert uses["', '.join"].receiver is ReceiverKind.LITERAL
    assert (uses["local.helper"].receiver, uses["local.helper"].receiver_ref) == (ReceiverKind.TYPED, "Service")


def test_rebound_locals_get_no_type() -> None:
    text = "def f(items):\n    x = []\n    for x in items:\n        x.run()\n"
    call = next(use for use in analyze(text).uses if use.expression == "x.run")
    assert call.receiver is ReceiverKind.UNKNOWN


def test_ids_are_deterministic_and_unique() -> None:
    first = analyze(AUTH)
    second = analyze(AUTH)

    assert [symbol.id for symbol in first.symbols] == [symbol.id for symbol in second.symbols]
    assert len({symbol.id for symbol in first.symbols}) == len(first.symbols)
    assert all(symbol.id.startswith("symbol_") for symbol in first.symbols)


def test_ids_do_not_depend_on_line_numbers() -> None:
    shifted = analyze("# a new comment\n\n" + AUTH)

    assert {s.qualified_name: s.id for s in shifted.symbols} == {s.qualified_name: s.id for s in analyze(AUTH).symbols}


def test_ids_depend_on_file() -> None:
    assert by_name(analyze(AUTH, "a.py"))["fetch"].id != by_name(analyze(AUTH, "b.py"))["fetch"].id


def test_duplicate_names_get_distinct_ids() -> None:
    text = "def f(): ...\ndef f(): ...\nclass C:\n    def f(self): ...\n"
    symbols = analyze(text).symbols

    assert [symbol.qualified_name for symbol in symbols] == ["f", "f", "C", "C.f"]
    assert len({symbol.id for symbol in symbols}) == 4


def test_empty_and_comment_only_files() -> None:
    for text in ("", "\n\n", "# just a comment\n", '"""Docstring only."""\n'):
        result = analyze(text)
        assert result.status is StructureStatus.PARSED
        assert result.symbols == ()


def test_syntax_errors_fail_without_symbols() -> None:
    for text in ("def broken(:\n    pass\n", "print 'python 2'\n", "class A\n"):
        result = analyze(text)
        assert result.status is StructureStatus.FAILED
        assert result.symbols == ()


def test_deeply_nested_code_does_not_crash() -> None:
    deep = "x = " + "(" * 5000 + "1" + ")" * 5000 + "\n"
    result = analyze(deep)
    assert result.status in (StructureStatus.PARSED, StructureStatus.FAILED)

    nested = "".join("    " * level + f"def f{level}():\n" for level in range(60)) + "    " * 60 + "pass\n"
    result = analyze(nested)
    assert result.status is StructureStatus.PARSED
    assert len(result.symbols) == 60


def test_large_file() -> None:
    text = "".join(f"def function_{index}(a, b):\n    return a + b\n\n" for index in range(5000))
    result = analyze(text)

    assert len(result.symbols) == 5000
    assert result.symbols[-1].start_line == 3 * 4999 + 1
