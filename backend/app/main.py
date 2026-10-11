"""FastAPI application factory.

Run with:  uvicorn app.main:app --reload   (from the ``backend`` directory)
"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.responses import RedirectResponse
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app import __version__
from app.api.errors import register_exception_handlers
from app.api.router import api_router
from app.core.config import Settings, get_settings
from app.core.logging import configure_logging
from app.chat.manager import ConversationManager
from app.services.ai_service import AIService
from app.services.analysis_service import AnalysisService
from app.services.graph_service import GraphService
from app.services.query_service import QueryService
from app.services.source_service import SourceService

DESCRIPTION = """
**TRACE — AI Codebase Detective** analyzes local source repositories.

Phase 1: file discovery, language detection, code statistics, import extraction
and file-to-file dependency relationships.

Phase 2: code intelligence. Symbols (classes, functions, methods, variables,
interfaces, types, enums...) with exact source locations, their hierarchy, and
the relationships between them: containment, calls (Python), inheritance and
implementation, and references. Targets that cannot be determined statically
are reported as unresolved, never guessed.

Phase 3: knowledge graph. `POST /api/graph` turns the analysis into an in-memory
graph of repository, directory, file and symbol nodes. The `GET /api/graph/...`
endpoints query it: lookups, callers and callees, dependencies, shortest paths,
potential impact, dependency cycles and potentially orphaned code. Every traversal
is bounded by `max_depth`, `max_nodes` and `max_results`.

Phase 4: deterministic query engine. `POST /api/query` answers structured questions about a
built graph without any AI: find symbols and files (exact lookups or ranked partial search),
callers and callees, references, dependencies and dependents (direct and indirect), children
and parents, subclasses and base classes, paths, potential impact, cycles, potentially orphaned
code, unresolved relationships, and static text search in the analyzed source files. Every result
explains why it matched. The `GET /api/query/...` endpoints are shortcuts for common questions.

Phase 5: AI reasoning. `POST /api/ai/ask` answers a developer question with a language model
that reasons over TRACE's evidence: the model plans read-only TRACE queries (validated against
an allowlist), TRACE runs them, and the model answers from the results. TRACE verifies the answer
before returning it: structured citations to evidence it produced, claims labelled CONFIRMED,
INFERRED or UNKNOWN, and a confidence of HIGH, MEDIUM, LOW or INSUFFICIENT_EVIDENCE.
`GET /api/ai/health` reports the provider. Without one (`TRACE_AI_PROVIDER`), AI requests answer
`ai_not_configured` and everything else works as before.

Phase 6: codebase chat. `/api/chat/conversations` holds multi-turn conversations about one
repository, answered by the Phase 5 reasoning engine. Follow-up questions ("What calls it?",
"Which of those callers...") are resolved deterministically from the entities in TRACE's earlier
evidence; an ambiguous target is asked back instead of guessed. The model receives a bounded,
untrusted conversation context, answers keep Phase 5's citations and verification, code snippets
must be verbatim from the analyzed source, and Markdown is returned without executable HTML.
Conversations live in memory only.

Phase 7: the TRACE workspace (the `frontend/` web app) is a client of these endpoints. Its source
viewer reads `GET /api/source`: a bounded, redacted line range of a file the analysis discovered.

TRACE parses source text only. It never executes, imports or builds repository
code, and never runs scripts, package managers or shell commands. The AI layer has no
tools for any of that: it can only request read-only queries.
"""


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings)

    app = FastAPI(
        title="TRACE — AI Codebase Detective",
        version=__version__,
        description=DESCRIPTION,
        openapi_tags=[
            {"name": "analysis", "description": "Repository analysis."},
            {"name": "graph", "description": "Knowledge graph: build, then query by repository_id."},
            {"name": "query", "description": "Deterministic query engine over a built graph."},
            {"name": "ai", "description": "AI reasoning over TRACE's evidence (needs TRACE_AI_PROVIDER)."},
            {"name": "chat", "description": "Multi-turn codebase chat about one repository (needs TRACE_AI_PROVIDER)."},
            {"name": "source", "description": "Read-only, redacted lines of analyzed files (for source viewers)."},
            {"name": "system", "description": "Service status."},
        ],
    )
    app.state.settings = settings
    app.state.analysis_service = AnalysisService(settings)
    app.state.graph_service = GraphService(settings, app.state.analysis_service)
    app.state.query_service = QueryService(settings, app.state.graph_service)
    app.state.ai_service = AIService(settings, app.state.graph_service, app.state.query_service)
    app.state.chat_manager = ConversationManager(settings, app.state.graph_service, app.state.query_service,
                                                 app.state.ai_service)
    app.state.source_service = SourceService(settings, app.state.graph_service)

    # Only accept requests addressed to known host names. Without this, a DNS-rebinding
    # web page could use the visitor's browser to query this local API.
    app.add_middleware(TrustedHostMiddleware, allowed_hosts=list(settings.allowed_hosts))
    register_exception_handlers(app)
    app.include_router(api_router, prefix="/api")

    @app.get("/", include_in_schema=False)
    def root() -> RedirectResponse:
        return RedirectResponse(url="/docs")

    return app


app = create_app()
