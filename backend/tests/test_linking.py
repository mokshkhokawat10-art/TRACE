"""Cross-file relationships: calls, inheritance, implementation and references."""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path

from app.models.analysis import AnalysisResult, Relationship
from app.services.analysis_service import AnalysisService

PY_REPO = {
    "app/__init__.py": "",
    "app/base.py": (
        "class BaseService:\n"
        "    def log(self, message):\n"
        "        return message\n"
        "\n"
        "    def close(self):\n"
        "        return None\n"
    ),
    "app/models/__init__.py": "from .user import User\n",
    "app/models/user.py": (
        "class User:\n"
        "    def __init__(self, name):\n"
        "        self.name = name\n"
        "\n"
        "    def check_password(self, password):\n"
        "        return bool(password)\n"
    ),
    "app/models/admin.py": "from .user import User\n\n\nclass AdminUser(User):\n    pass\n",
    "app/repo.py": (
        "from app.models import User\n"
        "\n"
        "\n"
        "class Repo:\n"
        "    def find(self, name) -> User:\n"
        "        return User(name)\n"
        "\n"
        "\n"
        "def create_user(name):\n"
        "    return User(name)\n"
    ),
    "app/services/__init__.py": "",
    "app/services/auth.py": (
        "import logging\n"
        "\n"
        "from app import repo as repository\n"
        "from app.base import BaseService\n"
        "from app.repo import Repo, create_user\n"
        "from app.decorators import audited\n"
        "\n"
        "logger = logging.getLogger(__name__)\n"
        "default_repo = Repo()\n"
        "\n"
        "\n"
        "class AuthService(BaseService):\n"
        "    def __init__(self, repo: Repo):\n"
        "        super().__init__()\n"
        "        self.repo = repo\n"
        "\n"
        "    @audited\n"
        "    def authenticate(self, username, password):\n"
        "        user = self.repo.find(username)\n"
        "        self.log('login')\n"
        "        self.validate(user)\n"
        "        self.validate(user)\n"
        "        return user.check_password(password)\n"
        "\n"
        "    def validate(self, user):\n"
        "        return len(user.name) > 0\n"
        "\n"
        "    def lookup(self, repo: Repo, name):\n"
        "        return repo.find(name)\n"
        "\n"
        "    @classmethod\n"
        "    def build(cls):\n"
        "        return cls(Repo())\n"
        "\n"
        "    def shutdown(self):\n"
        "        return super().close()\n"
        "\n"
        "\n"
        "def login(username, password, service):\n"
        "    created = create_user(username)\n"
        "    repository.create_user(username)\n"
        "    default_repo.find(username)\n"
        "    logger.info('x')\n"
        "    service.authenticate(username, password)\n"
        "    authenticate()\n"
        "    return created\n"
    ),
    "app/decorators.py": "def audited(function):\n    return function\n",
    "main.py": "from app.services.auth import login\n\nlogin('a', 'b', None)\n",
}


def analyze(make_repo: Callable[..., Path], service: AnalysisService, files: dict[str, str]) -> AnalysisResult:
    return service.analyze(str(make_repo(files)))


class Graph:
    """Readable views over an analysis result: endpoints by qualified name."""

    def __init__(self, result: AnalysisResult) -> None:
        self.result = result
        self.symbols = {symbol.id: symbol for symbol in result.symbols}

    def name(self, endpoint: str | None) -> str | None:
        if endpoint is None:
            return None
        symbol = self.symbols.get(endpoint)
        return symbol.qualified_name if symbol else endpoint

    def edges(self, relationship: str) -> list[Relationship]:
        return [edge for edge in self.result.relationships if edge.type.value == relationship]

    def targets(self, relationship: str, source: str) -> dict[str, Relationship]:
        """Edges from ``source`` keyed by target qualified name, or by ``<resolution>:<name>`` when not internal."""
        found: dict[str, Relationship] = {}
        for edge in self.edges(relationship):
            if self.name(edge.source) != source:
                continue
            key = self.name(edge.target) if edge.target else f"{edge.resolution.value}:{edge.target_name}"
            found[key] = edge
        return found


def test_python_call_graph(make_repo: Callable[..., Path], service: AnalysisService) -> None:
    graph = Graph(analyze(make_repo, service, PY_REPO))
    calls = graph.targets("calls", "AuthService.authenticate")

    # ``self.repo`` is an instance attribute; Phase 2 does not infer attribute types.
    assert calls["unresolved:self.repo.find"].target is None
    assert calls["BaseService.log"].confidence.value == "inferred"  # found in a base class
    assert calls["AuthService.validate"].confidence.value == "confirmed"
    assert calls["AuthService.validate"].lines == [21, 22]  # two call sites, one edge
    assert calls["unresolved:user.check_password"].target is None  # ``user`` has no static type


def test_typed_receivers_are_inferred(make_repo: Callable[..., Path], service: AnalysisService) -> None:
    graph = Graph(analyze(make_repo, service, PY_REPO))

    lookup = graph.targets("calls", "AuthService.lookup")["Repo.find"]
    assert lookup.confidence.value == "inferred"  # from the ``repo: Repo`` annotation


INSTANCE_REPO = {
    "shop/__init__.py": "",
    "shop/cart.py": (
        "class Cart:\n"
        "    def add(self, item):\n"
        "        return item\n"
        "\n"
        "\n"
        "class GiftCart(Cart):\n"
        "    pass\n"
        "\n"
        "\n"
        "def make_cart():\n"
        "    return Cart()\n"
    ),
    "shop/checkout.py": (
        "from pathlib import Path\n"
        "\n"
        "from shop import cart\n"
        "from shop.cart import Cart, GiftCart, make_cart\n"
        "\n"
        "\n"
        "def checkout(items):\n"
        "    Cart().add(1)\n"
        "    GiftCart().add(2)\n"
        "    cart.Cart().add(3)\n"
        "    Cart().missing()\n"
        "    make_cart().add(4)\n"
        "    Path('x').read_text()\n"
        "    next(iter(items)).add(5)\n"
        "    type(items).add(6)\n"
        "\n"
        "\n"
        "def local_import():\n"
        "    from shop.cart import Cart as LocalCart\n"
        "    LocalCart().add(7)\n"
        "\n"
        "\n"
        "def shadowed(Cart):\n"
        "    Cart().add(8)\n"
        "\n"
        "\n"
        "def assigned(items):\n"
        "    first = next(iter(items))\n"
        "    first.add(9)\n"
        "\n"
        "\n"
        "class Special(Cart):\n"
        "    def add(self, item):\n"
        "        return super(Special, self).add(item)\n"
        "\n"
        "\n"
        "Cart().add(10)\n"
    ),
}


def test_methods_called_on_a_new_instance(make_repo: Callable[..., Path], service: AnalysisService) -> None:
    graph = Graph(analyze(make_repo, service, INSTANCE_REPO))
    calls = graph.targets("calls", "checkout")

    add = calls["Cart.add"]
    assert add.lines == [8, 9, 10]  # ``Cart()``, ``GiftCart()`` (inherited) and ``cart.Cart()``
    assert add.confidence.value == "inferred"  # relies on ``X(...)`` returning an X
    assert add.target_name == "Cart().add"
    assert calls["external:Path('x').read_text"].target is None  # a method of an external class
    assert graph.targets("calls", "local_import")["Cart.add"].confidence.value == "inferred"
    assert graph.targets("calls", "shop/checkout.py")["Cart.add"].lines == [37]  # module-level code


def test_new_instance_receivers_are_never_guessed(make_repo: Callable[..., Path], service: AnalysisService) -> None:
    graph = Graph(analyze(make_repo, service, INSTANCE_REPO))
    calls = graph.targets("calls", "checkout")

    assert "unresolved:Cart().missing" in calls  # the class has no such member
    assert "unresolved:make_cart().add" in calls  # a function: its return type is not inferred
    assert "unresolved:next(iter(items)).add" in calls  # a builtin function can return anything
    assert "unresolved:type(items).add" in calls  # ``type(x)`` is x's class, not a ``type`` instance
    assert set(graph.targets("calls", "shadowed")) == {"unresolved:Cart", "unresolved:Cart().add"}  # the parameter
    assert "unresolved:first.add" in graph.targets("calls", "assigned")
    assert "unresolved:super(Special, self).add" in graph.targets("calls", "Special.add")


def test_imported_functions_modules_and_variables(make_repo: Callable[..., Path], service: AnalysisService) -> None:
    graph = Graph(analyze(make_repo, service, PY_REPO))
    calls = graph.targets("calls", "login")

    assert calls["create_user"].confidence.value == "confirmed"  # from app.repo import create_user
    assert calls["create_user"].target == next(s.id for s in graph.result.symbols if s.qualified_name == "create_user")
    assert calls["create_user"].lines == [40, 41]  # direct, and ``repository.create_user`` via the module
    assert calls["Repo.find"].confidence.value == "inferred"  # default_repo = Repo()
    assert calls["external:logger.info"].target is None  # logging.getLogger(...) returns an external type
    assert calls["unresolved:service.authenticate"].resolved is False  # untyped parameter: not guessed
    assert calls["unresolved:authenticate"].target is None  # no such module-level name


def test_unresolved_call_shape(make_repo: Callable[..., Path], service: AnalysisService) -> None:
    graph = Graph(analyze(make_repo, service, PY_REPO))
    edge = graph.targets("calls", "login")["unresolved:authenticate"]
    body = edge.model_dump(mode="json")

    assert body["target"] is None
    assert body["target_name"] == "authenticate"
    assert body["type"] == "calls"
    assert body["resolved"] is False
    assert body["resolution"] == "unresolved"
    assert body["source_kind"] == "symbol" and body["target_kind"] is None


def test_self_super_and_cls(make_repo: Callable[..., Path], service: AnalysisService) -> None:
    graph = Graph(analyze(make_repo, service, PY_REPO))

    init_calls = graph.targets("calls", "AuthService.__init__")
    assert "external:super().__init__" in init_calls  # BaseService defines no __init__: object's
    assert graph.targets("calls", "AuthService.shutdown")["BaseService.close"].confidence.value == "inferred"
    build = graph.targets("calls", "AuthService.build")
    assert build["AuthService"].confidence.value == "inferred"  # ``cls(...)``
    assert build["Repo"].confidence.value == "confirmed"


def test_module_level_calls_come_from_the_file(make_repo: Callable[..., Path], service: AnalysisService) -> None:
    graph = Graph(analyze(make_repo, service, PY_REPO))
    edge = graph.targets("calls", "main.py")["login"]

    assert edge.source_kind.value == "file" and edge.source == "main.py"
    assert graph.name(edge.target) == "login"


def test_builtins_and_external_modules_are_external(make_repo: Callable[..., Path], service: AnalysisService) -> None:
    graph = Graph(analyze(make_repo, service, PY_REPO))

    assert "external:len" in graph.targets("calls", "AuthService.validate")
    assert "external:logging.getLogger" in graph.targets("calls", "app/services/auth.py")
    assert "external:bool" in graph.targets("calls", "User.check_password")


def test_python_inheritance(make_repo: Callable[..., Path], service: AnalysisService) -> None:
    graph = Graph(analyze(make_repo, service, PY_REPO))

    assert graph.targets("inherits", "AuthService")["BaseService"].confidence.value == "confirmed"
    admin = graph.targets("inherits", "AdminUser")
    assert admin["User"].target_name == "User"
    files = {graph.symbols[edge.target].file_path for edge in admin.values()}
    assert files == {"app/models/user.py"}


def test_re_exports_through_package_init(make_repo: Callable[..., Path], service: AnalysisService) -> None:
    graph = Graph(analyze(make_repo, service, PY_REPO))
    edge = graph.targets("calls", "create_user")["User"]  # ``from app.models import User`` -> app/models/user.py

    assert graph.symbols[edge.target].file_path == "app/models/user.py"
    assert edge.confidence.value == "confirmed"


def test_references_from_decorators_and_annotations(make_repo: Callable[..., Path], service: AnalysisService) -> None:
    graph = Graph(analyze(make_repo, service, PY_REPO))

    assert "audited" in graph.targets("references", "AuthService.authenticate")
    assert "User" in graph.targets("references", "Repo.find")  # return annotation
    assert "Repo" in graph.targets("references", "AuthService.__init__")
    assert "external:classmethod" in graph.targets("references", "AuthService.build")  # decorators: always reported


def test_builtin_annotations_are_not_references(make_repo: Callable[..., Path], service: AnalysisService) -> None:
    files = {"a.py": "from typing import Optional\n\nclass Repo: ...\n\ndef f(a: int, b: Optional[str], r: Repo) -> bool: ...\n"}
    graph = Graph(analyze(make_repo, service, files))

    assert set(graph.targets("references", "f")) == {"Repo"}  # ``int``, ``Optional``, ``str``, ``bool`` add noise


def test_shadowed_names_are_not_linked(make_repo: Callable[..., Path], service: AnalysisService) -> None:
    files = {
        "a.py": (
            "def helper():\n    return 1\n\n"
            "def run(helper):\n    return helper()\n\n"
            "def other():\n    helper = lambda: 2\n    return helper()\n\n"
            "def uses_comprehension(items):\n    return [helper() for helper in items]\n"
        ),
    }
    graph = Graph(analyze(make_repo, service, files))

    assert set(graph.targets("calls", "run")) == {"unresolved:helper"}  # the parameter, not the function
    assert set(graph.targets("calls", "other")) == {"unresolved:helper"}
    assert set(graph.targets("calls", "uses_comprehension")) == {"unresolved:helper"}


def test_nested_function_calls(make_repo: Callable[..., Path], service: AnalysisService) -> None:
    files = {"a.py": "def outer():\n    def inner():\n        return 1\n    return inner()\n"}
    graph = Graph(analyze(make_repo, service, files))

    edge = graph.targets("calls", "outer")["outer.inner"]
    assert edge.confidence.value == "confirmed"


def test_relative_and_star_imports(make_repo: Callable[..., Path], service: AnalysisService) -> None:
    files = {
        "pkg/__init__.py": "",
        "pkg/tools.py": "def tool():\n    return 1\n",
        "pkg/main.py": "from . import tools\nfrom .tools import *\n\ndef run():\n    tools.tool()\n    return tool()\n",
    }
    graph = Graph(analyze(make_repo, service, files))
    calls = graph.targets("calls", "run")

    assert calls["tool"].lines == [5, 6]
    assert calls["tool"].confidence.value == "confirmed"  # ``tools.tool()`` is confirmed; the star import alone is inferred


def test_star_import_alone_is_inferred(make_repo: Callable[..., Path], service: AnalysisService) -> None:
    files = {
        "pkg/__init__.py": "",
        "pkg/tools.py": "def tool():\n    return 1\n",
        "pkg/main.py": "from .tools import *\n\ndef run():\n    return tool()\n",
    }
    graph = Graph(analyze(make_repo, service, files))
    assert graph.targets("calls", "run")["tool"].confidence.value == "inferred"


def test_only_earlier_bindings_are_visible_at_module_level(make_repo: Callable[..., Path], service: AnalysisService) -> None:
    files = {"a.py": "setup()\n\ndef setup():\n    return 1\n\nsetup()\n"}
    edges = Graph(analyze(make_repo, service, files)).targets("calls", "a.py")

    assert edges["setup"].lines == [6]
    assert edges["unresolved:setup"].lines == [1]  # called before it is defined


def test_javascript_and_typescript_inheritance(make_repo: Callable[..., Path], service: AnalysisService) -> None:
    files = {
        "src/base.ts": "export class Base {}\nexport interface Shape {}\nexport default class Root {}\n",
        "src/index.ts": "export { Base as ReBase } from './base';\n",
        "src/circle.ts": (
            "import { Shape } from './base';\nimport Root from './base';\nimport { ReBase } from './index';\n"
            "import { Component } from 'react';\n\n"
            "export class Circle extends ReBase implements Shape {}\n"
            "export class Widget extends Component {}\n"
            "export class Fancy extends Root {}\n"
            "export class Failure extends Error {}\n"
            "export class Mystery extends Unknown {}\n"
        ),
        "src/legacy.js": "const { Base } = require('./base');\nclass Legacy extends Base {}\n",
    }
    graph = Graph(analyze(make_repo, service, files))

    assert set(graph.targets("inherits", "Circle")) == {"Base"}  # through the re-export in index.ts
    assert set(graph.targets("implements", "Circle")) == {"Shape"}
    assert set(graph.targets("inherits", "Widget")) == {"external:Component"}
    assert set(graph.targets("inherits", "Fancy")) == {"Root"}  # default import
    assert set(graph.targets("inherits", "Failure")) == {"external:Error"}
    assert set(graph.targets("inherits", "Mystery")) == {"unresolved:Unknown"}
    assert set(graph.targets("inherits", "Legacy")) == {"Base"}


def test_inheritance_by_name_in_other_languages(make_repo: Callable[..., Path], service: AnalysisService) -> None:
    files = {
        "src/com/acme/Base.java": "package com.acme;\npublic class Base {}\n",
        "src/com/acme/Runner.java": "package com.acme;\npublic interface Runner {}\n",
        "src/com/acme/App.java": (
            "package com.acme;\nimport java.io.Closeable;\n"
            "public class App extends Base implements Runner, Closeable {}\n"
        ),
        "cs/IRunnable.cs": "public interface IRunnable {}\n",
        "cs/BaseApp.cs": "public class BaseApp {}\n",
        "cs/App.cs": "public class CsApp : BaseApp, IRunnable, IDisposable {}\n",
        "go/a/dup.go": "package a\ntype Dup interface{}\n",
        "go/b/dup.go": "package b\ntype Dup interface{}\n",
        "go/c/user.go": "package c\ntype User interface { Dup }\n",
    }
    graph = Graph(analyze(make_repo, service, files))

    app_inherits = graph.targets("inherits", "App")
    assert app_inherits["Base"].confidence.value == "inferred"  # unique match in the same directory
    assert set(graph.targets("implements", "App")) == {"Runner", "external:Closeable"}  # explicit java.io import
    assert set(graph.targets("inherits", "CsApp")) == {"BaseApp", "unresolved:IDisposable"}
    assert set(graph.targets("implements", "CsApp")) == {"IRunnable"}  # resolved to an interface
    assert set(graph.targets("inherits", "User")) == {"unresolved:Dup"}  # two candidates: never pick one


def test_rust_trait_implementation(make_repo: Callable[..., Path], service: AnalysisService) -> None:
    files = {"src/lib.rs": "pub trait Handler {}\npub struct Server;\nimpl Handler for Server {}\n"}
    graph = Graph(analyze(make_repo, service, files))
    assert set(graph.targets("implements", "Server")) == {"Handler"}


def test_relationships_are_deterministic(make_repo: Callable[..., Path], service: AnalysisService) -> None:
    root = make_repo(PY_REPO)
    first = service.analyze(str(root))
    second = service.analyze(str(root))

    assert [edge.model_dump() for edge in first.relationships] == [edge.model_dump() for edge in second.relationships]
    assert [symbol.id for symbol in first.symbols] == [symbol.id for symbol in second.symbols]


def test_every_endpoint_exists(make_repo: Callable[..., Path], service: AnalysisService) -> None:
    result = analyze(make_repo, service, PY_REPO)
    files = {file.path for file in result.files}
    symbols = {symbol.id for symbol in result.symbols}

    for edge in result.relationships:
        assert edge.source in (files if edge.source_kind.value == "file" else symbols)
        if edge.target is None:
            assert edge.target_kind is None and edge.resolution.value != "internal" and edge.target_name
        else:
            assert edge.target in (files if edge.target_kind.value == "file" else symbols)
            assert edge.resolved


USES_REPO = {
    "pkg/__init__.py": "",
    "pkg/handlers.py": (
        "LIMIT = 3\n"
        "\n"
        "\n"
        "def parse(text):\n"
        "    return text\n"
        "\n"
        "\n"
        "def render(text):\n"
        "    return text\n"
        "\n"
        "\n"
        "class Repo:\n"
        "    pass\n"
    ),
    "pkg/app.py": (
        "from pkg import handlers\n"
        "from pkg.handlers import LIMIT, Repo, parse\n"
        "\n"
        "REGISTRY = {'parse': parse, 'render': handlers.render}\n"
        "\n"
        "\n"
        "def run(items, parse_text):\n"
        "    ordered = sorted(items, key=parse)\n"
        "    repo: Repo = make()\n"
        "    local = [parse_text for parse_text in items]\n"
        "    return ordered[:LIMIT], repo, len, local, parse_text\n"
        "\n"
        "\n"
        "def make():\n"
        "    return None\n"
    ),
}


def test_names_used_as_values_become_uses(make_repo: Callable[..., Path], service: AnalysisService) -> None:
    graph = Graph(analyze(make_repo, service, USES_REPO))

    assert set(graph.targets("uses", "pkg/app.py")) == {"parse", "render"}  # registered in a dict
    uses = graph.targets("uses", "run")
    assert set(uses) == {"parse", "LIMIT"}  # key=parse; a module constant read
    assert uses["parse"].confidence.value == "confirmed" and uses["parse"].lines == [8]
    # Builtins, parameters and comprehension variables are never edges.
    assert all(edge.resolved for edge in graph.edges("uses"))


def test_uses_are_not_duplicated_as_calls_or_references(make_repo: Callable[..., Path], service: AnalysisService) -> None:
    graph = Graph(analyze(make_repo, service, USES_REPO))

    assert "make" not in graph.targets("uses", "run")  # called, so a ``calls`` edge
    assert "make" in graph.targets("calls", "run")
    assert "Repo" in graph.targets("references", "run")  # ``repo: Repo`` in the body is an annotation
    assert "Repo" not in graph.targets("uses", "run")
