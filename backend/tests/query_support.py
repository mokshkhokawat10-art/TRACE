"""Shared fixtures for the Phase 4 query-engine tests (not a test file).

QUERY_REPO is small but covers every query family:
* files: backend/main.py -> api/routes.py -> services/auth.py -> database.py (imports, 3 hops);
* calls: create_app -> register_routes -> handle_login -> AuthService.authenticate -> query_user -> connect,
  plus an unresolved call (mystery_call) and external ones (hashlib);
* inheritance: User <- AdminUser <- SuperAdmin; two ``save`` methods and two ``helpers`` files (ambiguity);
* ranking: authenticate, authenticate_user_backup, authorization, auth_routes, AuthService;
* a two-file import cycle, a JavaScript file, and a Markdown file for code search.
"""

from __future__ import annotations

from app.query import Query, QueryEngine, QueryResponse

QUERY_REPO: dict[str, str | bytes] = {
    "backend/__init__.py": "",
    "backend/main.py": (
        "from backend.api.routes import register_routes\n"
        "\n"
        "\n"
        "def create_app():\n"
        "    register_routes()\n"
        "    return 'app'\n"
        "\n"
        "\n"
        "application = create_app()\n"
    ),
    "backend/api/__init__.py": "",
    "backend/api/routes.py": (
        "from backend.services.auth import AuthService, authenticate_user_backup\n"
        "\n"
        "\n"
        "def register_routes():\n"
        "    return handle_login('a', 'b')\n"
        "\n"
        "\n"
        "def handle_login(username, password):\n"
        "    return AuthService().authenticate(username, password)\n"
        "\n"
        "\n"
        "def auth_routes():\n"
        "    return authenticate_user_backup('x')\n"
    ),
    "backend/services/__init__.py": "",
    "backend/services/auth.py": (
        "import hashlib\n"
        "\n"
        "from backend.database import query_user\n"
        "from backend.models import User\n"
        "\n"
        "\n"
        "class AuthService:\n"
        "    def authenticate(self, username, password):\n"
        "        password_hash = hashlib.sha256(password.encode()).hexdigest()\n"
        "        self.check(username)\n"
        "        return query_user(username, password_hash)\n"
        "\n"
        "    def check(self, value):\n"
        "        mystery_call(value)\n"
        "        return bool(value)\n"
        "\n"
        "\n"
        "def authenticate_user_backup(name):\n"
        "    return name\n"
        "\n"
        "\n"
        "def authorization(user: User):\n"
        "    return user\n"
    ),
    "backend/services/billing.py": (
        "class BillingService:\n"
        "    def charge(self):\n"
        "        return 'Password reset is not needed'\n"
    ),
    "backend/database.py": (
        "def query_user(name, password_hash):\n"
        "    return connect(name)\n"
        "\n"
        "\n"
        "def connect(name):\n"
        "    return name\n"
    ),
    "backend/models.py": (
        "class User:\n"
        "    def save(self):\n"
        "        return True\n"
        "\n"
        "\n"
        "class AdminUser(User):\n"
        "    pass\n"
        "\n"
        "\n"
        "class SuperAdmin(AdminUser):\n"
        "    def save(self):\n"
        "        return False\n"
    ),
    "backend/helpers.py": "def slugify(text):\n    return text.lower()\n",
    "backend/cycle_a.py": "from backend import cycle_b\n\n\ndef ping():\n    return cycle_b.pong()\n",
    "backend/cycle_b.py": "from backend import cycle_a\n\n\ndef pong():\n    return cycle_a.ping()\n",
    "frontend/src/helpers.js": "export function slugify(text) {\n  return text.toLowerCase();\n}\n",
    "frontend/src/login.js": (
        "import { slugify } from './helpers';\n"
        "\n"
        "export function login(password) {\n"
        "  // the password is never logged\n"
        "  return slugify(password);\n"
        "}\n"
    ),
    "docs/notes.md": "# Notes\n\nThe password policy lives in backend/services/auth.py.\n",
}


def run(engine: QueryEngine, **fields: object) -> QueryResponse:
    return engine.execute(Query.model_validate(fields))


def names(response: QueryResponse) -> list[str]:
    """The main name of each result: qualified name, path, or target name as written."""
    found: list[str] = []
    for item in response.results:
        if item.kind == "symbol":
            found.append(item.qualified_name)
        elif item.kind == "file":
            found.append(item.path)
        elif item.kind == "relationship":
            found.append(item.name)
        elif item.kind in ("impact", "orphan"):
            found.append(item.node.qualified_name)
        elif item.kind == "code":
            found.append(f"{item.file_path}:{item.line}")
        else:
            found.append(item.description)
    return found
