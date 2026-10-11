# TRACE backend

FastAPI service and CLI for TRACE's read-only repository analysis, knowledge graph, deterministic
query engine, AI reasoning layer and codebase chat. The Phase 7 workspace (`../frontend`) is a
client of this API. See the [project README](../README.md) for setup and the
[technical reference](../docs/technical-reference.md) for the response format, the graph, the query engine, AI reasoning, chat, supported languages, the
security model and limitations. This document is the developer reference.

## Quick reference

```bash
python -m venv .venv && .venv\Scripts\activate      # macOS/Linux: source .venv/bin/activate
pip install -r requirements-dev.txt

uvicorn app.main:app --reload --reload-dir app     # API on http://127.0.0.1:8000 (/docs)
python -m app analyze C:/path/to/repo               # CLI summary
python -m app analyze C:/path/to/repo --json        # CLI full JSON
python -m pytest                                    # tests (no network, no API key)
```

To try `POST /api/ai/ask` offline, start the server with `TRACE_AI_PROVIDER=mock`
(PowerShell: `$env:TRACE_AI_PROVIDER = "mock"`).

`GET /api/source?repository_id=…&file_path=…&start_line=…&end_line=…` (Phase 7) serves the workspace's
source viewer: at most 400 redacted lines of a file of the analysis, looked up in the graph and read
through `app/ai/source.SourceReader` (`app/services/source_service.py`). Credential files are refused
(`source_withheld`). tree-sitter is pinned below 0.26: 0.26.0 corrupted memory on larger TypeScript
files and crashed the process.

## Configuration

Settings are environment variables, validated at startup (`app/core/config.py`).

| Variable                        | Default                 | Meaning |
|---------------------------------|-------------------------|---------|
| `TRACE_LOG_LEVEL`               | `INFO`                  | `DEBUG` also logs every skipped entry |
| `TRACE_LOG_FORMAT`              | `json`                  | `json` (one object per line) or `text` (`key=value`) |
| `TRACE_MAX_FILE_SIZE_BYTES`     | `1048576`               | Larger files are skipped (`too_large`) |
| `TRACE_MAX_FILES`               | `50000`                 | File entries examined per analysis before truncating |
| `TRACE_ALLOWED_ROOTS`           | *(unrestricted)*        | Only analyze inside these directories (`;`-separated on Windows, `:` elsewhere) |
| `TRACE_ALLOWED_HOSTS`           | `localhost,127.0.0.1`   | Accepted HTTP `Host` headers (DNS-rebinding protection) |
| `TRACE_ALLOW_UNC_PATHS`         | `false`                 | Allow `\\server\share` paths |
| `TRACE_EXTRA_IGNORED_DIRS`      | *(none)*                | Comma-separated extra directory names to skip |
| `TRACE_EXTRA_IGNORED_PATTERNS`  | *(none)*                | Comma-separated globs; a `/` in a pattern matches repository paths |
| `TRACE_MAX_GRAPHS`              | `4`                     | Knowledge graphs kept in memory (1–64); the least recently used is dropped |

PowerShell example: `$env:TRACE_ALLOWED_ROOTS = "C:\Projects"; uvicorn app.main:app`

Phase 5 adds the `TRACE_AI_*` variables (`AISettings` in `app/core/config.py`): provider, model, API
key (a `SecretStr`, never printed, logged or returned), temperature, output tokens, timeout, retries,
effort, refusal fallback, structured output, and the context and reasoning limits. They are listed in
the [technical reference](../docs/technical-reference.md) (section 9) and in `.env.example`. Unset `TRACE_AI_PROVIDER` means no AI.

Phase 6 adds `TRACE_CHAT_*` (`ChatSettings`): `MAX_MESSAGES` (context messages, 10),
`MAX_MESSAGE_LENGTH` (2,000), `MAX_CONTEXT_CHARACTERS` (6,000; alias `MAX_CONTEXT_SIZE`),
`MAX_EVIDENCE_ITEMS` (tracked entities, 20; alias `MAX_REFERENCED_ENTITIES`), `MAX_CONVERSATIONS`
(100, LRU) and `MAX_MESSAGES_PER_CONVERSATION` (200), and three `TRACE_AI_*` bounds on code in answers:
`MAX_ANSWER_SNIPPET_LINES` (20 per block), `MAX_ANSWER_SNIPPET_CHARACTERS` (3,000 per answer) and
`MAX_ANSWER_SNIPPET_FILES` (3 per answer). Phase 6 is read-only and keeps conversations in memory only.

## Architecture

```
POST /api/analyze
  └─ api/routes/analysis.py         validate the request body (Pydantic)
     └─ services/analysis_service   orchestrate one analysis and log its lifecycle
        ├─ core/security            validate and resolve the path (absolute, no "..", no UNC, allowed roots)
        ├─ analyzers/scanner        iterative walk; skips excluded dirs, links, special and binary files
        │    └─ analyzers/exclusions   configurable dir names, globs and binary extensions
        ├─ analyzers/file_analyzer  read once (bounded) → sniff binary → decode → language → lines
        │    │                       → imports → symbols; the text is not kept after this step
        │    ├─ analyzers/languages    central extension/filename/shebang registry
        │    ├─ analyzers/imports/     per-language extractors (Python via ast, others via regex)
        │    └─ analyzers/symbols/     per-file structure (StructureAnalyzer)
        │         ├─ base.py              StructureResult: symbols, bindings, name uses; deterministic ids
        │         ├─ python.py            Python via ast: symbols, scopes, call sites, receiver typing
        │         ├─ python_metrics.py    complexity and nesting for Python functions
        │         └─ treesitter/          generic Walker + one declarative LanguageSpec per language
        ├─ analyzers/resolution/    map imports to repository files (internal / external / unresolved)
        ├─ analyzers/linking        resolve name uses across files → calls/inherits/implements/references/uses
        ├─ analyzers/graph          imports + contains/parent_of edges, dedupe, hotspots
        └─ analyzers/statistics     language, directory, size, import and symbol aggregates

POST /api/graph
  └─ api/routes/graph.py            validate the request body
     └─ services/graph_service      AnalysisService.analyze → GraphBuilder → GraphStore; logs graph_built
        ├─ graph/builder            AnalysisResult → GraphNode/GraphEdge (never reads files)
        ├─ graph/ids                deterministic node and edge ids (sha1 of stable parts, no randomness)
        ├─ graph/knowledge_graph    immutable graph; indexes; rejects duplicate ids, dangling edges, mixed repos
        └─ graph/store              in-memory LRU of graphs by repository_id (TRACE_MAX_GRAPHS), thread-safe

GET /api/graph/...
  └─ api/routes/graph.py            resolve repository_id → GraphQueryService (404 graph_not_found)
     └─ graph/query                 lookups, neighbors, path, impact, cycles, orphans, statistics
        ├─ graph/algorithms         iterative BFS, reachability, Tarjan SCC, shortest cycle, union-find
        └─ graph/limits             defaults and bounds for max_depth / max_nodes / max_results

POST /api/query, GET /api/query/...
  └─ api/routes/query.py            validate the body or parameters into a Query; nothing else
     └─ services/query_service      repository by path or id → GraphService.query (graph_not_found)
        │                           per-graph GraphQueryState held weakly by the graph's query service
        └─ query/engine             QueryEngine.execute: repository check → filters → normalize →
           │                        cache lookup → handler for the type's family → QueryResponse
           ├─ query/catalog         QuerySpec per QueryType: family, target rule, relationships,
           │                        allowed targets, default depth and max_results
           ├─ query/filters         validate filters for the type and graph; NodeFilter predicate
           ├─ query/index           SearchIndex: folded names/paths, suffixes, stems, languages,
           │                        sorted file paths with running counts (directory ranges)
           ├─ query/search          search plans (smallest index first) and target resolution
           ├─ query/ranking         match types and fixed scores; rank and source-order keys
           ├─ query/traversal       bounded BFS with merged hops and leaves; extra shortest paths
           ├─ query/code_search     SEARCH_CODE: the only file reads in app/query
           ├─ query/formatters      nodes and matches → result models with reasons
           ├─ query/cache           QueryCache (LRU of responses) and GraphQueryState
           └─ graph/query           paths, impact, cycles, orphans come from GraphQueryService

POST /api/ai/ask, GET /api/ai/health
  └─ api/routes/ai.py               validate the body (AskRequest); nothing else
     └─ services/ai_service         provider (created on first use; ai_not_configured) → graph by id, or
        │                           by path (built read-only if missing) → engine; logs counts only
        └─ ai/engine                AIReasoningEngine.ask: plan → validate → execute → context → reason
           │                        (→ another bounded round) → verify → AskResponse
           ├─ ai/providers/         LLMProvider (generate / stream / health_check); anthropic, mock;
           │                        create_provider + PROVIDERS registry
           ├─ ai/planner            QueryPlanner: question + repository counts → raw operations
           ├─ ai/prompts            versioned system prompts, message blocks, JSON schemas, neutralize()
           ├─ ai/parsing            model output → PlanOutput / AnswerOutput (ai_malformed_response)
           ├─ ai/operations         ALLOWED_OPERATIONS and OperationValidator → Phase 4 Query objects
           ├─ ai/executor           ValidatedOperation → QueryService.execute (or graph statistics)
           ├─ ai/evidence           EvidenceCollector / EvidenceStore: results → Evidence with provenance
           ├─ ai/context            ContextBuilder: bounded evidence lines + excerpts, ContextReport
           ├─ ai/source             SourceReader: read-only excerpts via query/code_search.read_analyzed_file
           ├─ ai/redaction          Redactor: secret patterns, private keys across lines
           ├─ ai/safety             AnswerVerifier: citations, mentions, claim status, confidence
           ├─ ai/models             AskRequest/AskResponse, Evidence, Citation, Claim, enums
           └─ ai/exceptions         AIError subclasses, each with a code and HTTP status

POST /api/chat, /api/chat/conversations/...
  └─ api/routes/chat.py             validate bodies (no role field) and conversation ids; nothing else
     └─ chat/manager                ConversationManager: create/get/list/clear/delete; send = one turn (a failed one keeps the question)
        │                           under the conversation's lock (409 conversation_busy otherwise)
        ├─ chat/history             ConversationStore (LRU), ConversationState, Turn, PendingClarification
        ├─ chat/resolution          ReferenceResolver: references -> exact targets; ambiguous names via
        │                           QueryService (FIND_PARENTS target resolution); clarifications; choose()
        ├─ chat/context             ConversationContextBuilder: bounded, prioritized <conversation> text
        ├─ services/ai_service      AIService.reason(graph, question, conversation=...) -> AIReasoningEngine
        ├─ chat/entities            build_turn: subject and entities from evidence (query_roles markers)
        ├─ chat/staleness           EntityRefresher: after a re-analysis (new GraphService.analysis_id),
        │                           re-check tracked entities via QueryService; StaleReport for the reply
        ├─ chat/markdown            sanitize_markdown: escape HTML, keep safe link schemes
        └─ chat/models              Conversation, ChatMessage, ChatReply, requests, roles
```

Phase 2 splits structural analysis into two steps:

1. **Per file** (`analyzers/symbols`): an analyzer turns one file's text into a `StructureResult`. It
   holds the file's `Symbol`s, the names bound at module level (`Binding`: definitions, imports, typed
   variables), and the names it *uses* (`NameUse`: calls, base classes, decorators, annotations,
   and Python names used as values without being called).
   The receiver kind of each use is classified where it occurs (`self`, `super()`, a typed local, a
   function-local import, unknown…). Analyzers never look at other files.
2. **Across files** (`analyzers/linking.Linker`): name uses are resolved through the bindings and the
   Phase 1 import resolver. A use becomes an edge whose target is `internal` (with `confirmed` or
   `inferred` confidence), `external`, or `unresolved`. The linker reads nothing from disk.

Design rules:

- **Analyzers only read.** Nothing under `app/analyzers` imports, loads or executes repository code.
  Resolution is a lookup against an in-memory index of analyzed paths.
- **One place per concern.** Extension knowledge lives only in `analyzers/languages.py`, exclusion
  defaults only in `analyzers/exclusions.py`, and HTTP error mapping only in `api/errors.py`. Each domain
  exception carries its own `code` and HTTP status.
- **Failures are contained.** A malformed, unreadable or oddly-encoded file becomes a `skipped`
  entry, an empty import list, or a `partial`/`failed` structure status. It never aborts the analysis,
  and `StructureAnalyzer.analyze` never raises.
- **Never guess.** A relationship target that the source does not establish is `unresolved`, with
  the name as written. Prefer an unresolved edge over a plausible wrong one.
- **Contracts are Pydantic models** (`models/analysis.py`, `models/graph.py`). Add fields rather than
  change existing ones, and bump `SCHEMA_VERSION` / `GRAPH_FORMAT_VERSION` when a field's meaning
  changes. Later phases consume these schemas.
- **The graph layer only converts.** `app/graph` never reads files or parses source; it consumes an
  `AnalysisResult`. Queries never mutate the graph, and every traversal takes validated limits.
  Whole-graph results (statistics, cycles, orphans) are cached per graph.
- **The query engine sits above the graph.** `app/query` consumes `GraphQueryService` and the
  `KnowledgeGraph` indexes and never reimplements a Phase 3 query (paths, impact, cycles, orphans).
  It never parses source. Only `code_search.py` reads files, and only files the graph lists.
  Routes only build a `Query`; every endpoint goes through `QueryService.execute`.
- **Answers are deterministic and explained.** No randomness and no AI in `app/query`: the same query
  on the same graph returns the same response. Every result carries a `reason` and, where applicable, its match
  type and score, relationship, depth, path and source lines. Uncertainty stays visible (`unresolved`,
  `limit_reached`, `notes`).
- **The AI layer sits above the query engine.** `app/ai` has no graph or query logic of its own: every
  operation becomes a Phase 4 `Query` run by `QueryService` (Phase 3 statistics is the one exception).
  The model is never a source of facts; facts are `Evidence`, citations are built from evidence, and
  `ai/safety` verifies every answer. The AI layer reads files only through `SourceReader`, which reuses
  Phase 4's re-checked, read-only file access, and it has no process, network (other than the provider
  SDK), dynamic-import or write code (a test parses every module).
- **Bounded, never open-ended.** One question: at most `1 + max_reasoning_rounds` model calls,
  `max_operations` operations per round, and context within the configured limits.
- **The chat layer adds memory, not reasoning.** `app/chat` keeps conversation state and calls
  `AIService.reason` once per answered message; it has no planner, query or verification logic of its
  own, and reads no files (a test parses every module). Earlier phases got small additive hooks for
  it: an optional `conversation` text for `AIReasoningEngine.ask` and the planner (a delimited,
  redacted, untrusted prompt block), a `query_roles` marker on evidence for the nodes a query resolved
  its target or source to, bounded snippet verification in `ai/safety` (`SnippetLimits`), lookups of
  `path::Name` targets in `ai/operations` (the name restricted to the file), `AIService.reason` (one
  entry point for `/api/ai/ask` and chat) and `GraphService.analysis_id`. Without a conversation,
  `/api/ai/ask` works as before.
- **Follow-ups are resolved before the model.** References become exact `path::QualifiedName`
  targets from the structured memory of earlier answers; what cannot be resolved to exactly one
  target is asked back. Keep it that way: the model's reading of "it" cannot be verified.

## Extending

- **New language:** add a `Language(...)` entry to `LANGUAGES` in `analyzers/languages.py`. Duplicate
  extensions are rejected when the registry is built.
- **Import extraction for it:** write `extract_<lang>_imports(text) -> list[ExtractedImport]` and register
  it in `analyzers/imports/__init__.py`. Strip comments first (`imports/comments.py`), and only report
  imports you can read literally.
- **Resolution for it:** implement the `Resolver` protocol (`resolve(importer, imported) -> Resolution`)
  and register it in `analyzers/resolution/__init__.py`.
- **New exclusions:** edit the defaults in `analyzers/exclusions.py`, or configure them at runtime.
- **Symbols for a tree-sitter language:**
  1. add the grammar wheel to `requirements.txt` and its module to `GRAMMARS` in
     `analyzers/symbols/treesitter/parsing.py`;
  2. write a `LanguageSpec` in `analyzers/symbols/treesitter/languages/<lang>.py`. It maps node types
     to handlers that call `walker.declare(Declaration(...), context)`. It also has a `MetricsConfig`
     (decision, boolean-operator, nesting and nested-function node types) and `ParameterRule`s.
     Nodes without a handler are descended into, and `ERROR` nodes never are;
  3. register it in `_tree_sitter_specs()` in `analyzers/symbols/__init__.py`;
  4. add it to `tests/test_symbols_other_languages.py`.
     `test_language_specs_only_use_node_types_that_exist` checks every node type name against the
     grammar, so a typo cannot silently disable a handler.
- **Another structural analyzer** (not tree-sitter): return a `StructureResult` from
  `StructureAnalyzer.analyze`, and create ids with `SymbolIdFactory` so they stay deterministic.
- **A new graph relationship:** add it to `EdgeType` in `models/enums.py` (and to
  `DEPENDENCY_EDGE_TYPES` if it means "source needs target"), build it in `graph/builder.py` only from
  analysis facts, and give it evidence in `metadata`. Queries pick it up through the indexes.
- **A new graph query:** add a `GraphQueryService` method that validates its limits with
  `limits.check_limit`, use the `KnowledgeGraph` indexes (never scan all nodes per call), and expose it
  as a `GET` route in `api/routes/graph.py`. Update the endpoint list in
  `tests/test_api.py::test_api_exposes_only_read_only_endpoints`.
- **A new query type:** add it to `QueryType` (`query/models.py`) and give it a `QuerySpec` in
  `query/catalog.py` (an import-time assertion requires one per type). Reuse a `Family` if its
  handler fits; otherwise add a handler method to `QueryEngine` and register it in `_handlers`. Return
  existing result kinds where possible; a new kind needs a model with a `kind` literal added to
  `QueryResultItem`. Never name a model after a Phase 3 model: OpenAPI would rename both (a test checks).
- **A new match type:** add its score and reason to `query/ranking.py` and a branch to the classifier.
  Make sure `SearchIndex` still produces a superset of the candidates it can match.
- **A new AI provider:** subclass `LLMProvider` (`ai/providers/base.py`): `generate` returns a
  `GenerationResult` and raises only `app.ai.exceptions` errors with TRACE's own messages. Honor
  `json_schema` if the vendor supports constrained output (TRACE validates the JSON anyway). Import the
  vendor SDK inside the provider, register a factory in `PROVIDERS` (`ai/providers/__init__.py`) and add
  the name to `AIProviderName` in `core/config.py`. Never log or return credentials.
- **A new AI operation:** it must map to an existing read-only query. Add the query type first, then an
  `OperationSpec` in `ai/operations.py` (the planner prompt and both JSON schemas are generated from
  `ALLOWED_OPERATIONS`), and update `EXPECTED_OPERATIONS` in `tests/test_ai_planning.py`.
- **A prompt change:** edit `ai/prompts.py` and bump `PROMPT_VERSION`. System prompts must stay static
  (no repository text) so they can be cached and cannot be injected into.
- **A new chat reference form:** add the noun to `_KIND_NOUNS`, `_GROUP_NOUNS` or `_PLURALS` in
  `chat/resolution.py` (or a pattern next to `_TYPED`/`_PLURAL`/`_PRONOUN`), resolve it from `Turn`
  data only, return `ambiguous`/`unresolved` rather than a guess, and add cases to
  `tests/test_chat_resolution.py`. A new query type that finds nodes needs a group name in
  `chat/entities.GROUPS`.

## Error responses

All errors share one envelope:

```json
{ "error": { "code": "path_not_found", "message": "Path does not exist: C:/nope" } }
```

| Status | `code`                                    |
|--------|-------------------------------------------|
| 400    | `invalid_path`, `not_a_directory`, `invalid_query`, `invalid_graph`, `missing_target`, `invalid_filter`, `invalid_target`, `ambiguous_target` |
| 403    | `permission_denied`, `path_not_allowed`   |
| 404    | `path_not_found`, `not_found`, `graph_not_found`, `node_not_found`, `target_not_found` |
| 400    | `conversation_repository_mismatch` (chat) |
| 404    | `conversation_not_found` (chat)           |
| 409    | `conversation_busy` (chat: one message at a time) |
| 413    | `ai_context_too_large`                    |
| 422    | `validation_error` (with `details`), `ai_refused`, `message_too_long` (chat) |
| 429    | `ai_rate_limited` (`details`: `retry_after_seconds` when known) |
| 500    | `internal_error` (details only in server logs) |
| 502    | `ai_authentication_failed`, `ai_provider_error`, `ai_malformed_response`, `ai_invalid_plan` (`details` lists the rejected operations) |
| 503    | `ai_not_configured`, `ai_credentials_missing`, `ai_provider_unavailable` |
| 504    | `ai_timeout`                              |

`ambiguous_target` lists the candidates in `details`, `target_not_found` lists close partial matches,
and an unknown language's `invalid_filter` lists the repository's languages. A `TraceError` carries
these as its `details`, which must never contain file contents.

## Logging

Logs go to stderr, one JSON object per line by default:

```json
{"timestamp": "2026-10-04T06:01:30.873+00:00", "level": "INFO", "logger": "trace.analysis",
 "message": "analysis_completed", "event": "analysis_completed", "analysis_id": "f7fb3595e25f",
 "repository_path": "C:\\Projects\\example", "files": 52, "source_files": 52, "skipped": 9,
 "relationships": 127, "truncated": false, "duration_ms": 68.34}
```

Events: `analysis_started`, `files_discovered`, `files_skipped`, `analysis_completed`,
`analysis_rejected`, `analysis_failed`, `import_extraction_failed`, `import_resolution_failed`,
`structure_analysis_failed`, `structure_parser_unavailable`, `grammar_unavailable`, `graph_built`,
`query_executed`, `query_rejected`, `ai_request_started`, `ai_operation`, `ai_graph_build`,
`ai_request_completed`, `ai_request_failed`, `ai_provider_error`, `unhandled_error`, and
`entry_skipped` at `DEBUG`. Logs never contain file contents. Structure failures log the exception type
only, because exception messages can quote source text. Query events log the query type, repository
id, counts and duration, never the query text (a code search can name a secret). AI events log the
provider, model, query types, statuses, counts, confidence, tokens and duration, never the question,
operation targets, prompts, evidence, model output or credentials. Chat logs `chat_conversation_created`,
`chat_turn_completed`, `chat_turn_failed`, `chat_clarification`, `chat_graph_build`,
`chat_entities_refreshed`, `chat_conversation_cleared` and `chat_conversation_deleted` with ids, counts,
reference methods and confidence; never message text, answers or entity names. Messages are stored
redacted.

## Tests

`python -m pytest` runs 1048 tests (3 opt-in real-provider tests are skipped) in two to four minutes,
depending on CPU throttling. No test needs network access or an API key:

| File                              | Covers |
|-----------------------------------|--------|
| `test_languages.py`               | extension, filename and shebang detection; registry integrity |
| `test_exclusions.py`              | default and custom exclusions; binary categories |
| `test_scanner.py`                 | discovery, ignored dirs, binary/large files, file limit, symlinks and junctions |
| `test_file_analyzer.py`           | line counting, encodings, binary content, permission/IO errors, malformed source |
| `test_text_and_encoding.py`       | line counting, BOM/UTF-16, decoding fallbacks |
| `test_import_extraction.py`       | imports for every supported language, comments and strings ignored |
| `test_relationships.py`           | resolution per language and graph construction |
| `test_security.py`                | path validation: relative, `..`, UNC, roots, allowed roots, symlink escapes |
| `test_api.py`                     | `/api/health`, `/api/analyze`, error envelopes, host checks, OpenAPI |
| `test_read_only.py`               | analyzing booby-trapped code executes nothing |
| `test_cli_config_logging.py`      | CLI, environment settings, truncation, structured logs without contents |
| `test_symbols_python.py`          | Python symbols, hierarchy, locations, decorators, parameters, metrics, ids, receivers, malformed input |
| `test_symbols_javascript.py`      | JavaScript/JSX and TypeScript/TSX symbols, exports, imports, heritage, metrics, partial parses |
| `test_symbols_other_languages.py` | Java, Kotlin, C, C++, C#, Go, Rust, PHP, Ruby, Swift; grammar node-name validation; degraded grammars |
| `test_linking.py`                 | call graph, typed receivers, self/super/cls, re-exports, inheritance, references, determinism |
| `test_phase2_analysis.py`         | API response, ids across requests, encodings, large/empty/malformed files, no execution in any language |
| `test_graph_builder.py`           | nodes, edges, Phase 1/2 equivalence, deterministic ids, duplicates, integrity checks, store |
| `test_graph_queries.py`           | indexes, lookups, neighbors, path finding, impact, cycles, potential orphans, statistics, limits |
| `test_graph_serialization.py`     | serialize/deserialize equivalence, JSON round trip, invalid documents |
| `test_graph_api.py`               | every `/api/graph` endpoint, errors, limit validation, repository isolation, LRU store |
| `test_graph_security_performance.py` | no execution, no repository mutation, no file access in `app/graph`, 20,000-node and 300-module graphs |
| `test_query_search.py`            | Phase 4 symbol and file search, match types and ranking, filters and query plans |
| `test_query_relationships.py`     | callers/callees, references, dependencies, hierarchy, inheritance, target resolution, paths, impact, cycles, orphans, unresolved |
| `test_query_code_search.py`       | SEARCH_CODE modes, context, filters, limits, changed/deleted/symlinked files, missing repository |
| `test_query_api.py`               | `/api/query` and its GET shortcuts, validation and error codes, isolation, caching, graph lifecycle, OpenAPI |
| `test_query_security_performance.py` | no execution or modification by any query type, `app/query` source scan, 20,500-node graph, 200-module repository |
| `test_ai_providers.py`            | AI settings, provider registry, Anthropic provider via a fake SDK client (parameters, refusals, usage, every error), mock provider |
| `test_ai_planning.py`             | operation allowlist, validation (forbidden operations, limits, arguments, node ids, paths), planning |
| `test_ai_evidence_context.py`     | evidence provenance, context selection and limits, excerpts, tag neutralization, secret redaction |
| `test_ai_reasoning.py`            | the bounded loop, insufficient evidence, failures, hallucination control, confidence |
| `test_ai_security.py`             | prompt injection, a hijacked model, no execution/modification/processes/network, `app/ai` source scan, no secrets in logs |
| `test_ai_api.py`                  | `/api/ai/ask` and `/api/ai/health`, offline mode, validation, provider errors as HTTP responses |
| `test_ai_integration.py`          | opt-in real-provider test (`TRACE_AI_INTEGRATION=1`; billed calls), skipped otherwise |
| `test_chat_store_models.py`       | chat settings, request validation (no role/SYSTEM), conversation ids, bounded in-memory store |
| `test_chat_resolution.py`         | follow-up references, typed/group references, the subject's file, ambiguous names, clarification choices |
| `test_chat_context.py`            | bounded, prioritized conversation context; what the engine receives; earlier evidence not citable |
| `test_chat_conversation.py`       | multi-turn conversations, entity continuity, citations, snippets, failed turns, limits, lifecycle |
| `test_chat_api.py`                | every `/api/chat` endpoint, validation, errors, no-provider mode, repository isolation, OpenAPI |
| `test_chat_security.py`           | `app/chat` source scan, no execution/modification, prompt injection across turns, HTML, secrets in logs |
| `test_chat_staleness.py`          | re-analysis during a conversation: detection, refreshed and removed entities, the reply's notice |
| `test_chat_behavior.py`           | query failures, insufficient evidence, redacted history, kept unanswered questions, busy delete/clear, limit names, performance |
| `test_source_api.py`              | Phase 7 `GET /api/source`: numbered lines, bounds, redaction, credential files, analysis-only paths, errors, no writes |
| `graph_support.py`                | shared graph fixture repository and synthetic-graph helper (not a test file) |
| `query_support.py`                | the Phase 4 fixture repository and query helpers (not a test file) |
| `ai_support.py`                   | the Phase 5 fixture repository (secrets, keys, injection text) and scripted-model helpers (not a test file) |
| `chat_support.py`                 | Phase 6 helpers: managers with a mock provider, scripted answers, turns and entities (not a test file) |
