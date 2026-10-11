# TRACE — AI Codebase Detective

> **Technical reference.** This is TRACE's full technical documentation: API, analysis output, knowledge
> graph, query engine, AI reasoning, chat, workspace, security model, limitations and tests. The
> overview and quick start are in the [project README](../README.md).

its a database and codebase detection platform providing easy workflow and enhanced understanding over data

TRACE is a developer tool for understanding software repositories. You give it a local project and
ask questions such as *"Where is authentication handled?"* or *"How does the login request reach the
database?"*

**Current status: Phase 7, the TRACE workspace, with the Claude Design interface.** TRACE scans a local repository, analyzes it
read-only, turns the result into an in-memory knowledge graph, answers structured questions about it
deterministically, and, when an AI provider is configured, answers natural-language questions, and
whole conversations, by reasoning over that deterministic evidence:

- **Phase 1 (repository foundation):** files, languages, code statistics, imports and file-to-file
  dependency relationships.
- **Phase 2 (code intelligence):** symbols (classes, functions, methods, variables, interfaces, types,
  enums…) with exact source locations, their hierarchy, lightweight function metrics, and the
  relationships between them: containment, calls, inheritance, implementation, references and uses.
- **Phase 3 (knowledge graph):** repository, directory, file and symbol nodes joined by typed edges,
  with indexes and a read-only query engine. It covers lookups, callers and callees, dependencies,
  shortest paths, potential impact, dependency cycles and potentially orphaned code. Every traversal
  is bounded.
- **Phase 4 (query engine):** structured, deterministic queries over the graph. It finds symbols and
  files (exact lookups or ranked partial search), callers and callees, references, dependencies and
  dependents (direct and indirect), children and parents, subclasses and base classes, paths,
  potential impact, cycles, potentially orphaned code and unresolved relationships. It also offers
  static text search in the analyzed source files. Every result explains why it matched.
- **Phase 5 (AI reasoning):** `POST /api/ai/ask` takes a question in plain language. A language model
  plans read-only TRACE queries, TRACE runs them, and the model answers from the evidence they return.
  TRACE then verifies the answer: structured citations to evidence it produced, every claim labelled
  CONFIRMED, INFERRED or UNKNOWN, and a confidence of HIGH, MEDIUM, LOW or INSUFFICIENT_EVIDENCE.
  The model is the reasoning layer; TRACE's analysis remains the only source of repository facts.
- **Phase 6 (codebase chat):** `/api/chat` holds multi-turn conversations about one repository.
  Follow-ups such as *"What calls it?"* or *"Which of those callers depend on the database?"* are
  resolved deterministically from the entities in TRACE's earlier evidence; an ambiguous target is
  asked back instead of guessed. Every answer still comes from the Phase 5 engine, with its
  citations and verification.
- **Phase 7 (the TRACE workspace):** a desktop-first web application in `frontend/` (React,
  TypeScript, Vite) on top of the same API: select a repository, review its intelligence, chat with
  TRACE, follow citations into a read-only source viewer, inspect the evidence behind each answer,
  explore the knowledge graph and run deterministic queries. It shows only what the backend returns.
  Its interface is the Claude Design prototype in `design/` (architecture map, symbol and dependency
  explorers, AI investigation, analysis history), connected to the real API.

**TRACE does not execute analyzed repositories.** It reads and parses source text. It never runs,
imports, compiles or builds the code it analyzes. The AI layer has no tools for that either: the only
thing a model can ask for is a read-only TRACE query, and every request is validated before it runs.
AI is optional. Without a provider, every other endpoint works exactly as before.

---

## 1. Requirements

- Python **3.11+** (tested on 3.11 and 3.13)
- No system dependencies. TRACE uses the Python standard library, FastAPI, Pydantic, Uvicorn and
  [tree-sitter](https://tree-sitter.github.io/) with prebuilt grammar wheels. Nothing is compiled at
  install time or at runtime. There is no database.
- For the workspace (Phase 7): **Node.js 22.12+** with npm (tested with Node 24). Vite 8 runs on
  20.19+, but the Vitest 5 unit tests need 22.12+. Nothing is installed globally.
- Optional, for AI answers (Phase 5): the `anthropic` SDK (in `requirements.txt`) and credentials for
  a provider. Without them TRACE runs without AI; the offline `mock` provider needs neither.

## 2. Create a virtual environment

```bash
cd backend
python -m venv .venv
```

Activate it:

| Shell                 | Command                          |
|-----------------------|----------------------------------|
| PowerShell (Windows)  | `.venv\Scripts\Activate.ps1`     |
| cmd.exe (Windows)     | `.venv\Scripts\activate.bat`     |
| Git Bash (Windows)    | `source .venv/Scripts/activate`  |
| macOS / Linux         | `source .venv/bin/activate`      |

## 3. Install dependencies

```bash
pip install -r requirements.txt        # runtime
pip install -r requirements-dev.txt    # runtime + tests
```

## 4. Start the API server

From the `backend` directory, with the virtual environment active:

```bash
uvicorn app.main:app --reload --reload-dir app
```

`--reload-dir app` makes the auto-reloader watch only TRACE's code. Without it, uvicorn polls every
Python file under `backend/`, including `.venv`, which keeps most of a CPU core busy.
`python -m app serve --reload` does the same thing with the right directory.

The server listens on `http://127.0.0.1:8000`, which is local only. Then open:

- **Swagger UI:** http://127.0.0.1:8000/docs
- **ReDoc:** http://127.0.0.1:8000/redoc
- **Health:** http://127.0.0.1:8000/api/health

Then start the workspace in a second terminal (`cd frontend`, `npm install`, `npm run dev`) and open
http://127.0.0.1:5173. See section 11.

## 5. Example requests

```bash
curl http://127.0.0.1:8000/api/health
# {"status":"ok","service":"TRACE","version":"0.1.0"}

# Phase 1/2: the full analysis
curl -X POST http://127.0.0.1:8000/api/analyze \
     -H "Content-Type: application/json" -d '{"path": "C:/Projects/example"}'

# Phase 3: build the knowledge graph, then query it with the returned repository_id
curl -X POST http://127.0.0.1:8000/api/graph \
     -H "Content-Type: application/json" -d '{"path": "C:/Projects/example", "include_graph": false}'
curl "http://127.0.0.1:8000/api/graph/search?repository_id=repo_...&name=authenticate"
curl "http://127.0.0.1:8000/api/graph/node/symbol_.../callers?repository_id=repo_..."

# Phase 4: ask structured questions about the built graph
curl -X POST http://127.0.0.1:8000/api/query -H "Content-Type: application/json" \
     -d '{"path": "C:/Projects/example", "query": {"type": "FIND_CALLERS", "target": "AuthService.authenticate"}}'
curl "http://127.0.0.1:8000/api/query/dependents?repository_id=repo_...&target=database.py"
curl "http://127.0.0.1:8000/api/query/search?repository_id=repo_...&text=password&scope=code"

# Phase 5: ask in plain language (needs TRACE_AI_PROVIDER; see section 9)
curl http://127.0.0.1:8000/api/ai/health
curl -X POST http://127.0.0.1:8000/api/ai/ask -H "Content-Type: application/json" \
     -d '{"path": "C:/Projects/example", "question": "Where is authentication handled?"}'

# Phase 6: chat (the reply carries conversation_id; follow-ups use it)
curl -X POST http://127.0.0.1:8000/api/chat -H "Content-Type: application/json" \
     -d '{"repository_id": "repo_...", "content": "Where is authentication handled?"}'
curl -X POST http://127.0.0.1:8000/api/chat -H "Content-Type: application/json" \
     -d '{"conversation_id": "conv_...", "content": "What calls it?"}'
```

PowerShell:

```powershell
$graph = Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/graph `
  -ContentType "application/json" -Body '{"path": "C:/Projects/example", "include_graph": false}'
Invoke-RestMethod "http://127.0.0.1:8000/api/graph/statistics?repository_id=$($graph.repository_id)"
$body = @{ repository_id = $graph.repository_id; query = @{ type = "FIND_SYMBOL"; target = "AuthService" } } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/query -ContentType "application/json" -Body $body
$ask = @{ path = "C:/Projects/example"; question = "What calls authenticate?" } | ConvertTo-Json
Invoke-RestMethod -Method Post -Uri http://127.0.0.1:8000/api/ai/ask -ContentType "application/json" -Body $ask
```

Optional extra exclusions per request (both endpoints):

```json
{ "path": "C:/Projects/example", "exclude": ["docs/generated", "*.snap"] }
```

Or analyze from the command line without a server:

```bash
python -m app analyze C:/Projects/example          # human-readable summary
python -m app analyze C:/Projects/example --json   # full JSON analysis
```

## 6. The analysis response (`POST /api/analyze`)

Phase 2 kept every Phase 1 field and added `symbols`. It also extended `relationships` from file
imports to symbol relationships. `metadata.schema_version` is `"2.0"`. All sections are Pydantic
models, documented in `/docs`.

| Section         | Contents                                                                    |
|-----------------|-----------------------------------------------------------------------------|
| `repository`    | name, path, file/source-file/line/size totals                               |
| `languages`     | per-language files, lines and bytes (source files only)                     |
| `files`         | every analyzed file: path, language, category, is_source, size, lines, imports |
| `dependencies`  | per-file import records: kind, line, resolution (`internal`/`external`/`unresolved`) |
| `symbols`       | every symbol with type, qualified name, location, parent, decorators, metadata, metrics |
| `relationships` | file `imports` edges (Phase 1) plus symbol edges (Phase 2)                  |
| `directories`   | per-directory file, line and size counts                                    |
| `statistics`    | largest files, most-imported files, import totals, skip reasons, and `statistics.symbols` (counts by type and language, parse status per file, call resolution, most-called and most complex symbols) |
| `skipped`       | everything excluded or unreadable, with a reason                            |
| `metadata`      | analysis id, versions, timing, limits, truncation warnings                  |

### A symbol

```json
{
  "id": "symbol_3359962b6a6ef7f0",
  "name": "authenticate",
  "qualified_name": "AuthService.authenticate",
  "symbol_type": "method",
  "language": "Python",
  "file_path": "services/auth.py",
  "start_line": 16, "end_line": 21, "start_column": 4, "end_column": 68,
  "parent_id": "symbol_170118070dc1732d",
  "decorators": [],
  "metadata": {
    "visibility": "public", "modifiers": [], "bases": [],
    "signature": "(self, username, password)",
    "parameters": [
      {"name": "self", "kind": "positional", "annotation": null, "default": null},
      {"name": "username", "kind": "positional", "annotation": null, "default": null},
      {"name": "password", "kind": "positional", "annotation": null, "default": null}
    ],
    "return_type": null
  },
  "metrics": {"line_count": 6, "parameter_count": 2, "nesting_depth": 1, "cyclomatic_complexity": 3}
}
```

- **Locations.** Lines are 1-based. Columns are 0-based *character* offsets, and `end_column` is
  exclusive. A range starts at the declaration itself. For Python that is the `def`/`class` line, and
  decorators are listed separately.
- **Deterministic IDs.** An ID is a hash of the file path, symbol type, qualified name and occurrence
  number (which separates same-named symbols, such as a getter and its setter). Line numbers are not
  part of the ID, so editing other code leaves it unchanged.
- **Metrics** are present for functions and methods: line count, parameter count (excluding
  `self`/`cls`), deepest control-flow nesting, and cyclomatic complexity (1 + branches, loops, cases,
  exception handlers and boolean operators). Nested functions are measured separately.
- **Metadata** values such as signatures, decorators, parameter defaults and base classes are copied
  as written in the source, with whitespace collapsed and a 200-character cap.

### A relationship

```json
{ "source": "symbol_3359962b6a6ef7f0", "source_kind": "symbol",
  "target": "symbol_1e0589520b9a0abb", "target_kind": "symbol",
  "type": "calls", "resolution": "internal", "resolved": true, "confidence": "inferred",
  "target_name": "self.log", "lines": [20], "specifiers": [] }
```

A target that cannot be determined statically is reported, never guessed: `"target": null`,
`"resolution": "unresolved"`, `"resolved": false`, and `target_name` as written.

- `resolution`: `internal` (in the repository), `external` (a builtin, or a name imported from outside
  the repository), or `unresolved`.
- `confidence` on resolved symbol edges: `confirmed` when the binding is explicit (a definition in
  scope, an import that resolves to the defining file, `self.m()` where the class defines `m`), or
  `inferred` when it rests on a stated assumption (a variable's annotated or constructed type,
  `X().m()` returning an `X`, a member found in a base class, a unique-name match across files).
- There is one edge per source, type and target. For external and unresolved targets, it is one edge
  per target name. `lines` lists every line that expresses it.

## 7. The knowledge graph (Phase 3)

```
POST /api/graph ─▶ AnalysisService (Phase 1/2, read-only)
                     └─▶ GraphBuilder ──▶ KnowledgeGraph (nodes, edges, indexes)
                                             └─▶ GraphStore (in memory, per repository)
GET /api/graph/... ───────────────────────────▶ GraphQueryService (read-only, bounded)
```

The graph builder **does not parse source code**. It converts the `AnalysisResult` the analyzers
already produced. Each graph represents exactly one repository: every node carries its
`repository_id`, a graph refuses nodes from another repository, and queries select a graph by
`repository_id`.

### Nodes

| `node_type`  | What it is | `qualified_name` |
|--------------|------------|------------------|
| `repository` | the analyzed directory (one per graph) | repository name |
| `directory`  | every directory that contains analyzed files | its path |
| `file`       | every analyzed text file | its path |
| `module`     | namespaces and inline modules declared in files (C#, C++, PHP, Rust, TS, Ruby) | dotted name |
| `class`      | classes and structs | dotted name |
| `function`   | functions and async functions, nested ones included | dotted name |
| `method`     | methods and async methods | `Class.method` |
| `variable`   | variables, constants and properties | dotted name |
| `interface`, `type`, `enum` | as in Phase 2 | dotted name |

Every node has `id`, `node_type`, `name`, `qualified_name`, `repository_id`, `file_path`, `language`,
`start_line`/`end_line`/`start_column`/`end_column` (symbols), and `metadata`. Symbol metadata keeps
everything Phase 2 knew: the exact `symbol_type` (`struct`, `async_method`, `constant`…), `parent_id`,
decorators, visibility, modifiers, bases, signature, parameters and metrics.

```json
{ "id": "symbol_d20cad8b3ffdda48", "node_type": "method", "name": "authenticate",
  "qualified_name": "AuthService.authenticate", "repository_id": "repo_b0b0b7cbd46be6c8",
  "file_path": "app/services/auth.py", "language": "Python",
  "start_line": 8, "end_line": 11, "start_column": 4, "end_column": 76,
  "metadata": { "symbol_type": "method", "parent_id": "symbol_3c518b6cde46630f", "visibility": "public",
                "signature": "(self, username, password)", "parameters": [...],
                "metrics": {"line_count": 4, "parameter_count": 2, "nesting_depth": 0, "cyclomatic_complexity": 1} } }
```

**IDs are deterministic.** No random values are used, so analyzing the same repository twice gives
identical node and edge IDs. Symbol nodes keep their Phase 2 IDs. File and directory IDs hash the
repository-relative path, so they survive moving the repository. The repository ID hashes the
absolute path, and an edge ID hashes its type, source and target (or target name).

### Edges

| `relationship_type` | Source → target | Built from |
|---------------------|-----------------|------------|
| `contains`   | repository/directory → directory/file; symbol → nested symbol (class → method) | directory tree; Phase 2 `parent_of` |
| `defines`    | file → symbol declared at its top level | Phase 2 `contains` |
| `imports`    | file → file, or file → external/unresolved module (null target, module name) | Phase 1 import records |
| `calls`      | symbol (or file, for module-level code) → symbol | Phase 2 |
| `inherits`   | subtype → supertype | Phase 2 |
| `implements` | type → interface / protocol / trait | Phase 2 |
| `references` | symbol → symbol named in a decorator or type annotation | Phase 2 |
| `uses`       | symbol (or file) → symbol used without being called: passed (`key=parse`), stored (`{"x": parse}`), read (`LIMIT`) | Phase 2 (Python) |
| `depends_on` | file → file whose symbols its code calls, extends, references or uses | derived from resolved symbol edges; `metadata.evidence` counts them |
| `parent_of`  | reserved: symbol nesting is recorded once, as `contains` | — |

Every edge has `id`, `source_id`, `target_id`, `relationship_type`, `resolved`, `resolution`,
`confidence` and `metadata` (`lines`, `target_name`, `specifiers`, `evidence`). Duplicates are merged,
so there is one edge per (type, source, target) and `lines` lists every occurrence. Unresolved and
external targets stay that way: `target_id` is null and `metadata.target_name` says what the code
names. TRACE never creates placeholder nodes for them.

```json
{ "id": "edge_c37a3627de06a7ef", "source_id": "symbol_cd73a3200f5055ca", "target_id": null,
  "relationship_type": "calls", "resolved": false, "resolution": "unresolved", "confidence": null,
  "metadata": {"target_name": "external_function", "lines": [14]} }
```

### Indexes

Lookups never scan the whole graph. The indexes are: nodes by id, file, name, qualified name and type,
and edges by id, source, target and type.

### Query engine (`GraphQueryService`)

| Method | Returns |
|--------|---------|
| `find_node(id)`, `find_symbol(name)`, `find_qualified_symbol(qualified_name)`, `get_file_symbols(path)`, `search(...)` | nodes |
| `get_children` / `get_parents` | what a node contains or defines / what contains or defines it |
| `get_outgoing` / `get_incoming` | neighbors over any (or chosen) relationship types |
| `find_callers` / `find_callees` | `calls` edges in and out; callees include external and unresolved targets |
| `find_subclasses` / `find_base_classes` | `inherits` and `implements` edges in and out |
| `find_dependencies` / `find_dependents` | `imports`, `depends_on`, `calls`, `inherits`, `implements`, `references`, `uses` out and in |
| `find_path`, `find_dependency_path` | shortest path (see below) |
| `get_impact` | potential impact (see below) |
| `find_cycles(kind)` | dependency cycles |
| `find_potential_orphans` | potentially orphaned functions, classes and files |
| `get_statistics` | counts, resolution, components, cycles, orphans |

Neighbor results return each edge together with the node at its other end (null when external or
unresolved), in source order, with `total` and `truncated`.

### Path finding

`find_path(source_id, target_id, max_depth, max_nodes, relationship_types)` runs a breadth-first
search along edge direction, so the path has the fewest edges. It returns every node and edge on the
path plus a readable `description`:

```
app/main.py -calls-> create_app -calls-> register_routes -calls-> handle_login
            -calls-> AuthService.authenticate -calls-> database_query
```

`found: false` with `limit_reached: null` means no path exists over those relationships.
`limit_reached: "max_depth"` or `"max_nodes"` means none was found within the limits. Cycles are
safe because nodes are visited once. `find_dependency_path` restricts the search to dependency
relationships, such as `app/main.py -imports-> app/routes.py -imports-> …`.

### Impact analysis

`get_impact(node_id, max_depth, max_nodes, max_results, include_members)` follows dependency edges
**backwards**. It finds what calls, extends, references, uses, imports or depends on the node,
directly or transitively. Each affected node comes with its `depth`, the relationship that links it,
and a `path` back to the node. With `include_members` (the default), changing a file or class also
covers what it contains, so callers of a class's methods are included. The result is labeled
**potential impact**: static relationships, not a guarantee of runtime impact.

### Cycle detection

`find_cycles(kind)` finds strongly connected components (iterative Tarjan, safe on large graphs):

| `kind` | Nodes | Relationships |
|--------|-------|---------------|
| `imports` | files | `imports` |
| `files` (default) | files | `imports`, `depends_on` |
| `calls` | symbols | `calls`; recursion is a one-node cycle |
| `symbols` | symbols | `calls`, `inherits`, `implements`, `references`, `uses` |

Each group lists its nodes and one concrete cycle, e.g.
`app/cycle_a.py -imports-> app/cycle_b.py -imports-> app/cycle_a.py`. All other queries keep working
on graphs with cycles.

### Potential orphans

`find_potential_orphans()` lists functions, methods and classes with no incoming `calls`,
`references`, `inherits`, `implements` or `uses` edge, and source files (Python, JavaScript,
TypeScript) that nothing imports or depends on. A class whose members are used counts as used. The
report calls them **potentially orphaned**, never dead code. To stay conservative, it skips (and only
counts in `excluded`) things that are commonly used implicitly:
- decorated symbols, special `__methods__` and constructors
- entry points (`main`, `__init__.py`, `__main__.py`, `main.*`, `index.*`, `app.*`, `cli.*`…) and tests
- exported JS/TS symbols, accessors and abstract members, and methods that may override an inherited one
- nested functions
- names that appear in an unresolved call or import
- files in languages whose files are linked by packages or build systems rather than imports

### Statistics

Total nodes and edges, counts by node type and relationship, files, directories, symbols, and edges
by resolution. Also:
- `connected_components` and `largest_component`: weakly connected groups of source files and their
  symbols, linked by code relationships. Directory containment is ignored, because it would connect
  everything.
- `cycle_count`: file-dependency cycles plus symbol-dependency cycles, with `cycles_by_kind`.
- the potentially orphaned count.

### Serialization

`serialize(graph)` returns JSON-compatible data
`{"format_version", "repository_id", "nodes": [...], "edges": [...]}`. It keeps IDs, node types,
relationships, source locations, metadata and resolved/unresolved state. `deserialize(data)`
validates the schema and the graph's integrity before rebuilding the indexes, rejecting unique-ID
violations, dangling edges, mixed repositories and unknown formats. `deserialize(serialize(g)) == g`.
There is no database: graphs live in memory.

### Graph API

| Endpoint | Purpose |
|----------|---------|
| `POST /api/graph` | Body `{"path", "exclude"?, "include_graph"? = true}`. Analyzes, builds and stores the graph. Returns `{repository_id, graph: {nodes, edges}, statistics, metadata}`. |
| `GET /api/graph/statistics` | graph statistics |
| `GET /api/graph/document` | the stored graph's `{format_version, repository_id, nodes, edges}` without re-analyzing; `node_type` (repeatable) keeps only those node types and the edges between them (or to targets outside the graph) |
| `GET /api/graph/search` | nodes by `name`, `qualified_name`, `file_path` and/or `node_type` (exact match) |
| `GET /api/graph/node/{node_id}` | one node |
| `GET /api/graph/node/{node_id}/children` · `/parents` | hierarchy |
| `GET /api/graph/node/{node_id}/callers` · `/callees` | call graph |
| `GET /api/graph/node/{node_id}/dependencies` · `/dependents` | dependency edges |
| `GET /api/graph/node/{node_id}/subclasses` · `/base-classes` | type hierarchy |
| `GET /api/graph/path?source_id=&target_id=` | shortest path; `relationship_types` (repeatable) restricts it |
| `GET /api/graph/impact/{node_id}` | potential impact |
| `GET /api/graph/cycles?kind=` | dependency cycles |
| `GET /api/graph/orphans` | potentially orphaned code |

Every `GET` requires `repository_id` (from `POST /api/graph`). Errors: `graph_not_found` (404, build it
first), `node_not_found` (404), `invalid_query` (400), `validation_error` (422, e.g. a limit out of
range). The server keeps the `TRACE_MAX_GRAPHS` (default 4) most recently used graphs, and building a
repository again replaces its graph. Set `include_graph: false` for large repositories to get only the
`repository_id` and statistics, then query.

### Traversal limits

Every traversal is bounded, and every limit is validated (out of range → 422 from the API,
`InvalidQueryError` in Python):

| Limit | Default | Range | Applies to |
|-------|---------|-------|------------|
| `max_depth` | 10 (path), 5 (impact) | 1–50 | path finding, impact |
| `max_nodes` | 10,000 | 1–200,000 | nodes a traversal may visit |
| `max_results` | 100 | 1–10,000 | items returned by neighbor, search, impact, cycle and orphan queries |

All traversals are iterative with a visited set, so cycles and deep graphs cannot cause infinite
loops or stack overflows. Results report `truncated` and `limit_reached`.

## 8. The query engine (Phase 4)

The query engine answers structured questions about a built graph, such as *"find AuthService"*,
*"what calls authenticate?"* or *"which files depend on database.py?"*. It uses **no AI**: a query
names its type, its target and its filters explicitly, and there is no natural-language
interpretation. Answers come from the knowledge graph, or, for code search, from reading the
analyzed files' text. Every result says why it is there, which is what lets the AI layer (Phase 5,
section 9) explain its answers with TRACE's evidence.

```
Repository Analyzer → Code Intelligence → Knowledge Graph → QUERY ENGINE → AI reasoning (section 9)

POST /api/query ─▶ QueryService        repository (path or repository_id) → its stored graph
GET /api/query/… ─┘  └─▶ QueryEngine    validate → normalize → cache → handler → QueryResponse
                          ├─ index, search, ranking   symbol/file search and target resolution
                          ├─ traversal                callers, callees, references, dependencies,
                          │                           children, parents, inheritance (bounded BFS)
                          ├─ GraphQueryService        paths, impact, cycles, orphans (Phase 3)
                          └─ code_search              SEARCH_CODE: reads analyzed files' text only
```

The engine sits **above** the graph layer and does not duplicate it. Paths, impact, cycles and
potential orphans come from Phase 3's `GraphQueryService`. Searches and relationship queries use the
graph's indexes plus a secondary search index built once per graph. The engine never parses source
code, and only `SEARCH_CODE` reads files.

### Workflow

1. Build the graph: `POST /api/graph {"path": "C:/Projects/example"}`. Note the `repository_id`.
2. Query it: `POST /api/query {"repository_id": "repo_…", "query": {…}}`, or give `"path"` instead
   of the id.

A query never analyzes or builds anything. If the graph was not built, or was dropped from memory,
the query fails with `graph_not_found` (404) and tells you to build it first. Every query runs
against exactly one repository's graph.

### Query types

| `type` | `target` | Answers |
|--------|----------|---------|
| `FIND_SYMBOL` | name (optional with filters) | symbols by exact name, qualified name (any case) or qualified-name suffix |
| `FIND_CLASS`, `FIND_FUNCTION`, `FIND_METHOD` | name (optional) | `FIND_SYMBOL` restricted to one node type; with no target, every one that matches the filters |
| `SEARCH_SYMBOLS` | text (optional with filters) | ranked partial symbol search: prefix, word, substring… |
| `FIND_FILE` | path or name (optional with filters) | files by exact path, path suffix (`services/auth.py`), file name, or name without extension |
| `SEARCH_FILES` | text (optional with filters) | ranked partial file search |
| `FIND_CALLERS` / `FIND_CALLEES` | a symbol (callees: or a file) | `calls` edges in / out; callees include external and unresolved targets |
| `FIND_REFERENCES` | a file or symbol | direct uses: `calls`, `imports`, `inherits`, `implements`, `references`, `uses` |
| `FIND_DEPENDENCIES` / `FIND_DEPENDENTS` | a file or symbol | what it needs / what needs it, **directly and indirectly** (default depth 3). Files follow `imports` and `depends_on`; symbols follow `calls`, `inherits`, `implements`, `references`, `uses` |
| `FIND_CHILDREN` / `FIND_PARENTS` | any node (`.` is the repository root) | `contains` / `defines`: members, top-level symbols, directory contents, enclosing class/file/directory |
| `FIND_SUBCLASSES` / `FIND_BASE_CLASSES` | a class, interface, type or enum | the whole inheritance hierarchy (`inherits`, `implements`) with depth (default 10) |
| `FIND_PATH` | `source` and `target` | shortest relationship path (Phase 3), optionally more paths of the same length |
| `FIND_IMPACT` | a directory, file or symbol | **potential** impact of changing it (Phase 3) |
| `FIND_CYCLES` | none | dependency cycles; `options.cycle_kind` = `files` (default), `imports`, `calls`, `symbols` |
| `FIND_ORPHANS` | none | potentially orphaned functions, classes and files (Phase 3) |
| `FIND_UNRESOLVED` | text in the target name (optional) | relationships whose target TRACE could not resolve (default: `calls`) |
| `SEARCH_CODE` | text | static text search in the analyzed source files |

The relationship families of the spec map onto these types: callers and callees are `FIND_CALLERS`
and `FIND_CALLEES`; imports are `FIND_DEPENDENCIES` and `FIND_DEPENDENTS` with
`relationship_type: "imports"`; inheritance is `FIND_SUBCLASSES` and `FIND_BASE_CLASSES`; definitions
are `FIND_SYMBOL` (where a name is defined) and `FIND_CHILDREN` of a file (what it defines).

### The query

```jsonc
{
  "type": "FIND_DEPENDENTS",          // also accepted as "query_type", in any case ("find_dependents")
  "target": "database.py",            // node id, qualified name, name, path, or "path::QualifiedName"
  "source": null,                     // FIND_PATH only
  "node_type": ["file"],              // result filters: one value or a list
  "relationship_type": ["imports"],   // relationships to follow (relationship and path queries)
  "file_path": null,                  // only results in this file (path or path suffix)
  "language": ["Python"],             // any case
  "max_depth": 2, "max_results": 50, "max_nodes": 10000,
  "include_external": true, "include_unresolved": true,   // outgoing queries: keep non-internal targets
  "repository_id": null,
  "filters": { "directory": "backend/app", "exclude_directories": [], "extension": [".py"],
               "name": null, "name_contains": null, "qualified_name": null, "symbol_type": [] },
  "options": { "case_sensitive": false, "exact": false, "whole_word": false, "context_lines": 2,
               "include_non_source": false, "include_members": true, "cycle_kind": "files" }
}
```

Unknown fields are rejected, and so are filters that cannot apply to the query type (for example a
`node_type` on `SEARCH_CODE`, or any filter on `FIND_PATH`). The response echoes the **normalized**
query, with defaults filled in, languages in their canonical spelling and paths normalized.

### Target resolution

Relationship, path and impact queries need one node. The target is resolved without guessing:

1. a **node id** (`symbol_…`, `file_…`, `dir_…`, `repo_…`). An unknown id is `node_not_found`;
2. **`path::QualifiedName`** picks a symbol in one file, e.g. `backend/models.py::SuperAdmin.save`;
3. otherwise the **exact match types only**, best tier first: exact qualified name or path, exact
   name, qualified-name or path suffix, the same ignoring case, then the file name without extension.
   Only node kinds the query accepts count (`FIND_SUBCLASSES` needs a type).

If one node matches in the best tier, that node is the target, and the response's `resolved_target`
says which node and why. If several match equally well, the query fails with `ambiguous_target` and
lists the candidates in `error.details`. If nothing matches, it fails with `target_not_found` and
lists up to five close partial matches. A target of the wrong kind is `invalid_target`, e.g.
"'authenticate' is a method; FIND_SUBCLASSES needs a class, interface, type or enum".

### Symbol and file search, and ranking

`FIND_*` lookups return exact matches only; `SEARCH_*` also return partial ones. Both rank with a
fixed, explainable table:

| `match_type` | `match_score` | Meaning |
|--------------|---------------|---------|
| `exact_qualified_name`, `exact_path` | 1.00 | the whole qualified name or path, same case |
| `exact_name` | 0.95 | the name, same case |
| `qualified_name_suffix`, `path_suffix` | 0.90 | ends with `.text` or `/text` (`AuthService.authenticate`, `services/auth.py`) |
| `exact_qualified_name_ignore_case`, `exact_path_ignore_case` | 0.85 | ignoring case |
| `exact_name_ignore_case` | 0.80 | ignoring case |
| `exact_stem` | 0.75 | file name without extension (`database` → `database.py`) |
| `prefix` | 0.70 | the name starts with the text |
| `component` | 0.65 | a whole dotted or path component, or a word of an identifier (`service` in `AuthService`) |
| `qualified_name_prefix`, `path_prefix` | 0.60 | the qualified name or path starts with the text |
| `substring` | 0.50 | the name contains the text |
| `qualified_name_substring`, `path_substring` | 0.40 | the qualified name or path contains the text |

Each candidate gets its single best match type. Ties go to case-exact matches, then shorter names,
then source position. So `authenticate` ranks `AuthService.authenticate` (`exact_name`, 0.95) above
`authenticate_user_backup` (`prefix`, 0.70). Partial matches ignore case unless
`options.case_sensitive` is set; `options.exact` restricts a `SEARCH_*` query to exact matches. Each
result carries `match_type`, `match_score`, `matched_field` and a `reason`:

```json
{ "kind": "symbol", "node_id": "symbol_2ac15babe3016991", "name": "authenticate",
  "qualified_name": "AuthService.authenticate", "node_type": "method", "symbol_type": "method",
  "language": "Python", "file_path": "backend/services/auth.py", "start_line": 8, "end_line": 11,
  "signature": "(self, username, password)", "match_type": "exact_name", "match_score": 0.95,
  "matched_field": "name",
  "reason": "method AuthService.authenticate (backend/services/auth.py:8): name is 'authenticate'" }
```

File results (`kind: "file"`) carry the file id, path, language, extension, size, line count and
symbol count. Without a target, `FIND_*` and `SEARCH_*` list what matches the filters, in source
order. For example, "every Python class in `backend/services`":

```json
{ "type": "FIND_CLASS", "language": "Python", "filters": { "directory": "backend/services" } }
```

### Filtering and query composition

Every filter must hold: `node_type`, `language`, `file_path` (exact path or path suffix),
`filters.directory` (recursive), `filters.exclude_directories`, `filters.extension`, `filters.name`
(exact), `filters.name_contains`, `filters.qualified_name` and `filters.symbol_type` (exact Phase 2
types such as `async_method`, `struct`, `constant`). Invalid filters are errors, not empty results:
an unknown language (the error lists the repository's languages), an absolute path, a `..` segment,
or a node type that contradicts the query (`FIND_CLASS` with `node_type: "function"`).

Searches do not scan the graph to apply filters. The engine estimates how many candidates each
applicable index would give: the search text's exact keys, a qualified name, a name, a file, a
directory range, a node type or a language. It then checks only the smallest set against all the
conditions. `execution.index` and `execution.candidates_examined` show the choice. On a
20,000-symbol test graph, an exact lookup examines 1 candidate and a directory-scoped search
examines only that directory's files.

For relationship, impact, cycle and orphan queries, filters select which *reached* nodes are
returned; the traversal still passes through every node. External and unresolved targets have no
type, file or language, so a node filter leaves them out.

### Relationship queries

Each `kind: "relationship"` result is one node (or one external or unresolved target) reached
from the query target:

```json
{ "kind": "relationship", "name": "backend/api/routes.py",
  "node": { "node_id": "file_b21fa2cb01c18e16", "node_type": "file", "qualified_name": "backend/api/routes.py", … },
  "relationship": "imports", "relationships": ["imports", "depends_on"], "direction": "incoming",
  "source": { "node_id": "file_b21fa2cb01c18e16", "name": "backend/api/routes.py", … },
  "target": { "node_id": "file_513c46b9f540584e", "name": "backend/services/auth.py", … },
  "resolved": true, "resolution": "internal", "confidence": "confirmed",
  "location": { "file_path": "backend/api/routes.py", "lines": [1] },
  "depth": 2,
  "path": [ { "name": "backend/api/routes.py", "relationship": "imports", … },
            { "name": "backend/services/auth.py", "relationship": "imports", … },
            { "name": "backend/database.py", "relationship": null, … } ],
  "edge_ids": ["edge_008887c391a3df4a", "edge_9488b6de0fc18f54"],
  "reason": "backend/api/routes.py -imports-> backend/services/auth.py at backend/api/routes.py:1 (depth 2: backend/api/routes.py -imports-> backend/services/auth.py -imports-> backend/database.py)" }
```

- **One result per node.** When several relationships link the same two nodes (`imports` and
  `depends_on` often do), they are merged: `relationship` is the main one and `relationships` lists
  all of them. `location.lines` lists every line, and the `reason` cites a line of the main one.
- **`source` and `target` are the edge's ends**, in edge direction. `direction: "incoming"` means
  the result points at the query target (callers, dependents), and `"outgoing"` means the reverse.
- **`depth` and `path`.** `max_depth` controls how far the search goes (defaults: callers, callees,
  references, children and parents 1; dependencies and dependents 3; inheritance 10). `path` is the
  chain from the result to the query target, written in edge direction. Each step's `relationship`
  leads to the next step.
- **Uncertainty is kept.** External targets (`resolution: "external"`) and unresolved ones
  (`"unresolved"`, with `node: null` and the name as written in `name`) are listed for outgoing
  queries, and `notes` says how many could not be resolved. Set `include_external` or
  `include_unresolved` to `false` to leave them out.
- Cycles are safe because every node is visited once. A recursive function is its own caller at
  depth 1. `limit_reached: "max_depth"` means there is more beyond the depth limit.
- When a non-Python target has no calls, `notes` explains that TRACE extracts calls, references and
  uses for Python only.

### Path queries

`FIND_PATH` resolves `source` and `target`, then runs Phase 3's `find_path`: a breadth-first search
along edge direction, optionally restricted with `relationship_type`.

```json
{ "kind": "path", "found": true, "depth": 3,
  "path": [ { "name": "backend/main.py", "relationship": "imports", … },
            { "name": "backend/api/routes.py", "relationship": "imports", … },
            { "name": "backend/services/auth.py", "relationship": "imports", … },
            { "name": "backend/database.py", "relationship": null, … } ],
  "relationships": ["imports", "imports", "imports"], "edge_ids": ["edge_…", "edge_…", "edge_…"],
  "description": "backend/main.py -imports-> backend/api/routes.py -imports-> backend/services/auth.py -imports-> backend/database.py" }
```

`max_results` (default 1) returns more paths of the same shortest length, if there are any. When no
path exists, `results` is empty, `summary.found` is `false`, and a note says whether none exists or
whether the search stopped at `max_depth` or `max_nodes` (a longer path may exist).

### Impact queries

`FIND_IMPACT` runs Phase 3's impact analysis. It returns the nodes that statically depend on the
target, directly or transitively; with `options.include_members`, changes to a file or class also
cover their contents. Results (`kind: "impact"`, `impact: "potential"`) carry the affected node, its
`depth`, the `relationship`, the `path` to the target, and `through` (the member reached, when it is
not the target itself). `summary` lists `affected_files`, `affected_file_count`,
`affected_symbol_count`, `by_depth` and `by_relationship`. The result is always labeled
**POTENTIAL IMPACT** (`summary.label` and the first note): static relationships only, never a claim
about runtime behavior.

### Cycles, potential orphans, unresolved relationships

`FIND_CYCLES` and `FIND_ORPHANS` return Phase 3's reports as `kind: "cycle"` and `kind: "orphan"`
results (the orphan note is kept: *not proof of dead code*). `FIND_UNRESOLVED` lists the
relationships TRACE could not resolve, using the edge-by-type index. It shows the code that makes
each one, the target as written, the lines, and the most common target names in
`summary.by_target_name`.

### Code search

`SEARCH_CODE` searches the text of files the analysis discovered. By default it covers source files;
set `options.include_non_source` to add documentation, data and build files.

- **Plain text** (default): every word of the text must appear on the line, in any order.
  `options.exact` matches the text as one exact phrase. Case is ignored unless
  `options.case_sensitive` is set, and `options.whole_word` matches whole words only.
- **Filters:** `language`, `file_path`, `filters.directory`, `filters.exclude_directories` and
  `filters.extension`.
- **Results** (`kind: "code"`) give the file, the 1-based `line`, the 0-based `column`, the line
  (cut to 300 characters around the match), `match_count`, and `context_before`/`context_after`
  (`options.context_lines`, 0–10, default 2).

```json
{ "kind": "code", "file_path": "backend/services/auth.py", "language": "Python", "line": 9, "column": 8,
  "line_text": "        password_hash = hashlib.sha256(password.encode()).hexdigest()", "match_count": 1,
  "context_before": [ { "line": 8, "text": "    def authenticate(self, username, password):" } ],
  "context_after":  [ { "line": 10, "text": "        self.check(username)" } ],
  "changed_since_analysis": false, "match_type": "phrase",
  "reason": "backend/services/auth.py:9: password_hash = hashlib.sha256(password.encode()).hexdigest()" }
```

Files can change after the graph was built. Each one is checked again before it is read: it must
still be a regular file, not a link, inside the repository after resolving links, and within the
size limit; otherwise it is skipped and counted in `summary.files_skipped`. A file whose size no
longer matches the graph is marked `changed_since_analysis`. Code search results are never cached.

### The response

Every query returns the same envelope:

```json
{ "query": { "type": "FIND_DEPENDENTS", "target": "database.py", "max_depth": 2, "max_results": 50, … },
  "repository_id": "repo_cf84325f5488c8c4",
  "resolved_target": { "input": "database.py", "node": { "qualified_name": "backend/database.py", … },
                       "match_type": "exact_name", "reason": "target name is 'database.py'" },
  "resolved_source": null,
  "results": [ … ],
  "total": 2, "returned": 2, "truncated": false, "limit_reached": "max_depth",
  "summary": { "direction": "incoming", "relationship_types": ["imports", "depends_on"],
               "by_depth": {"1": 1, "2": 1}, "by_relationship": {"imports": 2}, "by_resolution": {"internal": 2} },
  "notes": ["Stopped at max_depth=2: more results exist further away."],
  "execution": { "duration_ms": 0.92, "cached": false, "index": null, "candidates_examined": null,
                 "explored_nodes": 3, "files_scanned": null, "bytes_scanned": null } }
```

- `results` items have a `kind`: `symbol`, `file`, `relationship`, `path`, `impact`, `cycle`, `orphan`
  or `code`. Each has a `reason`.
- `total` counts what was found within the traversal and scan limits; `returned` is how many are in
  `results`; `truncated` means `max_results` cut the list. `limit_reached` (`max_depth`, `max_nodes`,
  `max_files`, `max_bytes`) means a limit stopped the query and more may exist.
- `summary` depends on the type: match types (searches), depth, relationship and resolution counts
  (relationships), `found` and `explored_nodes` (paths), affected files and symbols (impact),
  skipped and changed files (code search).

### API

| Endpoint | Query |
|----------|-------|
| `POST /api/query` | any query: `{"path" or "repository_id", "query": {…}}` |
| `GET /api/query/symbol?target=` | `FIND_SYMBOL` |
| `GET /api/query/file?target=` | `FIND_FILE` |
| `GET /api/query/search?text=&scope=symbols\|files\|code` | `SEARCH_SYMBOLS`, `SEARCH_FILES`, `SEARCH_CODE` |
| `GET /api/query/callers?target=` · `/callees` | `FIND_CALLERS`, `FIND_CALLEES` |
| `GET /api/query/dependencies?target=` · `/dependents` | `FIND_DEPENDENCIES`, `FIND_DEPENDENTS` |
| `GET /api/query/path?source=&target=` | `FIND_PATH` |
| `GET /api/query/impact?target=` | `FIND_IMPACT` |

The `GET` endpoints take `repository_id` (or `path`) and the common parameters (`node_type`,
`language`, `file_path`, `directory`, `relationship_type`, `max_depth`, `max_results`, `max_nodes`,
`include_external`, `include_unresolved`; repeat a parameter for several values). They build the
same `Query` and call the same service, so a `GET` and its `POST` equivalent return identical results.

| Status | `error.code` |
|--------|--------------|
| 400 | `missing_target`, `invalid_filter`, `invalid_target`, `ambiguous_target` (candidates in `details`), `invalid_query` (e.g. no repository given, or `path` and `repository_id` disagree), `invalid_path` |
| 403 | `path_not_allowed`, `permission_denied` |
| 404 | `graph_not_found` (build it first), `node_not_found`, `target_not_found` (suggestions in `details`), `path_not_found` |
| 422 | `validation_error`: unknown query type, a limit out of range, an unknown field, malformed JSON |

Errors never include stack traces.

### Query limits

| Limit | Default | Maximum |
|-------|---------|---------|
| `max_results` | 50 (`FIND_PATH`: 1) | 1,000 |
| `max_depth` | per type (see above; path 10, impact 5) | 50 |
| `max_nodes` (nodes a traversal may visit, counting the target) | 10,000 | 200,000 |
| `target` / `source` length | — | 1,024 characters (`SEARCH_CODE` text: 256) |
| values per list filter | — | 50 |
| `options.context_lines` | 2 | 10 |
| code search: characters per returned line | — | 300 |
| code search: files read / bytes read per query | — | 20,000 files / 64 MiB |
| code search: file size | — | `TRACE_MAX_FILE_SIZE_BYTES` (1 MiB) |

### Caching

The graph never changes after it is built, so query responses are cached per graph. The cache holds
at most 256 entries, and the least recently used is dropped. The key is the whole normalized query,
so `"language": "python"` and `"language": ["Python"]` share an entry, while any difference in
target, filters, options or limits does not. `execution.cached` says whether a response came from the
cache. Building a repository again creates a new graph with an empty cache, and when the graph store
drops a graph, its search index and cache are dropped with it. `SEARCH_CODE` is never cached.

## 9. AI reasoning (Phase 5)

Phase 5 puts a language model **on top of** the query engine. The model is a reasoning layer: it
decides which deterministic queries to run and explains what their results mean. It is never treated
as a database. Every repository fact in an answer must come from TRACE's analysis, and TRACE checks
that before it returns the answer.

### How a question is answered

```
POST /api/ai/ask {"path": ..., "question": ...}
 └─ services/ai_service       provider (or ai_not_configured) → the repository's graph (built read-only if missing)
     └─ ai/engine             AIReasoningEngine, a bounded loop:
         1. ai/planner        model call: question → structured query operations (JSON)
         2. ai/operations     validate each operation: allowlist, parameters, limits, node ids, paths
         3. ai/executor       run it through services/query_service → QueryEngine → graph (Phase 4, unchanged)
         4. ai/evidence       results → evidence items with provenance; repository text redacted
         5. ai/context        bounded context: evidence items + read-only source excerpts (ai/source)
         6. model call        an answer, or "need_more_evidence" + more operations → back to 2
                              (at most TRACE_AI_MAX_REASONING_ROUNDS query rounds, default 3)
         7. ai/safety         verify citations, file paths, line numbers, names, claim status, confidence
 └─ AskResponse               answer, confidence, citations, claims, limitations, operations, usage
```

A question costs at most `1 + TRACE_AI_MAX_REASONING_ROUNDS` model calls (4 by default) and runs at most
`TRACE_AI_MAX_OPERATIONS` queries per round (8). There is no open-ended agent loop.

### Configuration

AI is configured with `TRACE_AI_*` environment variables (see `backend/.env.example`). TRACE reads the
environment; it does not load `.env` files itself. Invalid values stop the server at startup.

| Variable | Default | Meaning |
|----------|---------|---------|
| `TRACE_AI_PROVIDER` | unset (AI off) | `anthropic`, or `mock` (offline, deterministic; for tests and demos). `none`/`off` disables AI. |
| `TRACE_AI_MODEL` | provider default (`claude-opus-5-5`) | Model id. |
| `TRACE_AI_API_KEY` | unset | Provider key. Anthropic also reads `ANTHROPIC_API_KEY` or an `ant auth login` profile. Never logged or returned. |
| `TRACE_AI_TEMPERATURE` | `0` | Low for factual answers. Only sent to models that accept sampling parameters; current Claude models fix sampling server-side. |
| `TRACE_AI_MAX_OUTPUT_TOKENS` | `16000` | Output cap per model call (256–64,000). |
| `TRACE_AI_REQUEST_TIMEOUT` | `120` | Seconds per model call. |
| `TRACE_AI_MAX_RETRIES` | `2` | Provider retries for rate limits and server errors. |
| `TRACE_AI_EFFORT` | model default | Anthropic effort: `low`, `medium`, `high`, `xhigh`, `max`. |
| `TRACE_AI_REFUSAL_FALLBACK` | `true` | Anthropic: if the model's safety classifier declines, the API retries on Anthropic's recommended fallback model (server-side fallbacks). |
| `TRACE_AI_STRUCTURED_OUTPUT` | `true` | Constrain output to TRACE's JSON schemas. Turn off for models without structured outputs; TRACE validates the JSON either way. |
| `TRACE_AI_MAX_CONTEXT_CHARS` | `60000` | Evidence and source characters per model call (≈ 15k tokens). |
| `TRACE_AI_MAX_EVIDENCE_ITEMS` | `60` | Evidence items per model call. |
| `TRACE_AI_MAX_FILES` | `25` | Distinct files the evidence of one call may come from. |
| `TRACE_AI_MAX_SOURCE_LINES` | `400` | Source excerpt lines per model call. |
| `TRACE_AI_MAX_SNIPPET_LINES` | `60` | Lines in one excerpt. |
| `TRACE_AI_MAX_OPERATIONS` | `8` | Query operations per round. |
| `TRACE_AI_MAX_REASONING_ROUNDS` | `3` | Query rounds per question. |

PowerShell, for the current session (placeholder key):

```powershell
$env:TRACE_AI_PROVIDER = "anthropic"
$env:TRACE_AI_API_KEY  = "your-api-key-here"
uvicorn app.main:app --reload --reload-dir app
```

Bash: `export TRACE_AI_PROVIDER=anthropic TRACE_AI_API_KEY=your-api-key-here`. To try the pipeline
without a key or network, use `TRACE_AI_PROVIDER=mock`.

### Providers

TRACE talks to every model through one interface, `LLMProvider` (`app/ai/providers/base.py`):
`generate()` (one non-streaming call), `stream()` (defaults to one piece; answers are verified before
they are returned, so Phase 5 does not stream) and `health_check()`. Providers raise TRACE's own
errors, never vendor exceptions. To add a vendor, implement the interface and register it in
`app/ai/providers/__init__.py`; nothing else knows which vendor is in use.

- **`anthropic`** uses the official SDK. Default model `claude-opus-5-5`. JSON output uses structured
  outputs (`output_config.format`), and the system prompt is marked cacheable. Temperature is only sent
  to older models that accept it. For models that support it, refusal fallback is on by default
  (`TRACE_AI_REFUSAL_FALLBACK`): a safety-classifier decline is retried server-side on Anthropic's
  recommended fallback model, and the response reports which model served it (`usage.served_by`).
- **`mock`** (`MockLLMProvider`) needs no network or key. With no script it plans from keywords in the
  question ("what calls X" → `FIND_CALLERS X`) and answers by listing the strongest evidence. It does
  not reason: it exercises the whole pipeline offline. Tests give it a script of outputs, failures or
  functions and inspect every request TRACE would have sent.

### Query planning and the operation allowlist

The planner sends the model the question and a few repository-wide counts (files, symbols, languages,
top-level entries), never source code. The model answers with structured operations:

```json
{"intent": "Find what calls authenticate",
 "operations": [{"type": "SEARCH_SYMBOLS", "target": "authenticate", "max_results": 10},
                {"type": "FIND_CALLERS", "target": "AuthService.authenticate", "max_depth": 2}]}
```

The model can use exactly these operations. Each is an existing Phase 4 query type, except
`GET_STATISTICS` (Phase 3 graph statistics):

| Operations | Purpose |
|------------|---------|
| `SEARCH_SYMBOLS`, `SEARCH_FILES`, `SEARCH_CODE` | ranked name search and static text search in source files |
| `FIND_SYMBOL`, `FIND_CLASS`, `FIND_FUNCTION`, `FIND_METHOD`, `FIND_FILE` | exact lookups |
| `FIND_CALLERS`, `FIND_CALLEES`, `FIND_REFERENCES` | direct relationships |
| `FIND_DEPENDENCIES`, `FIND_DEPENDENTS` | direct and indirect dependencies |
| `FIND_CHILDREN`, `FIND_PARENTS` (aliases `GET_CHILDREN`, `GET_PARENTS`) | containment |
| `FIND_SUBCLASSES`, `FIND_BASE_CLASSES` | inheritance |
| `FIND_PATH`, `FIND_IMPACT` | paths and potential impact |
| `FIND_UNRESOLVED`, `FIND_CYCLES`, `FIND_ORPHANS`, `GET_STATISTICS` | gaps and repository overview |

There is **no** operation for shell, PowerShell, CMD or Python execution, reading files by path,
writing or deleting files, installing packages, starting processes, network requests or changing the
repository. Every operation is validated before it runs and rejected (recorded with a reason, never
executed) when:

- its type is not in the allowlist (the structured-output schema cannot even name another, but TRACE
  checks anyway);
- it has unknown parameters (`repository_id`, `options`, `command`… are unknown: the model cannot
  choose the repository or enable non-source code search);
- a required field is missing, a value has the wrong type, or the Phase 4 `Query` model refuses it;
- `max_results` is outside 1–25 or `max_depth` outside 1–10 (traversals also get `max_nodes` 10,000);
- a node id is not a node of the selected repository's graph;
- a path is absolute (`C:/…`, `/…`, `~`, `\\server`) or contains `..`.

Queries that TRACE runs but cannot answer (`target_not_found`, `ambiguous_target`) are reported to the
model with TRACE's message; the candidates of an ambiguous target become evidence, so a later round can
pick one. If every operation of the initial plan is rejected, the answer is `ai_invalid_plan`.

### Evidence

Every fact the model sees is an evidence item (`E1`, `E2`…) with its provenance:

```json
{"id": "E3", "type": "relationship", "repository_id": "repo_…", "summary": "handle_login -calls-> AuthService.authenticate at backend/api/routes.py:9",
 "node_id": "symbol_…", "symbol_id": "symbol_…", "qualified_name": "handle_login", "file_path": "backend/api/routes.py",
 "start_line": 9, "end_line": 9, "relationship": "calls", "source_name": "handle_login", "target_name": "AuthService.authenticate",
 "edge_ids": ["edge_…"], "resolution": "internal", "edge_confidence": "inferred", "confidence": 0.7,
 "source_queries": ["FIND_CALLERS"], "operations": [0]}
```

Types: `symbol`, `file`, `directory`, `relationship`, `unresolved`, `path`, `impact`, `code_match`,
`cycle`, `orphan`, `statistics`. The same fact found by several queries is one item listing all of
them. `confidence` says how certain the fact is: **1.0** read directly from the analysis (a symbol, a
file, a code line, a confirmed or external relationship, a path); **0.7** a relationship whose binding
TRACE inferred; **0.6** potential (impact, potentially orphaned code); **0.5** an unresolved
relationship (the call site is certain, its target is not). `include_evidence: true` returns them all.

### Context

The model never receives the repository, only the evidence of the current question: evidence items
(one JSON line each, taken from each operation in turn so one broad search cannot crowd out the rest)
and numbered source excerpts of the symbols in that evidence. Excerpts are read-only, from files the
analysis discovered (looked up in the graph, never a path from the model), re-checked before reading
(regular file, not a link, inside the repository, within the size limit), at most
`TRACE_AI_MAX_SNIPPET_LINES` lines each, cut to 300 characters per line and redacted. When a limit
leaves something out, the response says so (`context.truncated` and a limitation).

### Answers, citations and confidence

```json
{
  "answer": "`query_user` is called by `AuthService.authenticate` [E3], defined in `backend/services/auth.py:8-11` [E1].",
  "confidence": "HIGH",
  "citations": [{"evidence_id": "E3", "evidence_type": "relationship", "file": "backend/services/auth.py",
                 "start_line": 11, "end_line": 11, "symbol": "AuthService.authenticate", "node_id": "symbol_…",
                 "source_query": "FIND_CALLERS"}],
  "evidence_count": 4,
  "queries_used": ["FIND_CALLERS"],
  "limitations": [],
  "claims": [{"text": "AuthService.authenticate calls query_user.", "status": "CONFIRMED", "evidence_ids": ["E3"], "verified": true, "note": null}],
  "repository_id": "repo_…", "rounds": 1, "operations": [...], "verification": {...}, "context": {...}, "usage": {...}
}
```

- **Citations are structured** and built by TRACE from its evidence records, never from file names or
  line numbers the model wrote.
- **Claims** are labelled `CONFIRMED` (stated by cited evidence), `INFERRED` (concluded from evidence,
  not stated by it) or `UNKNOWN` (TRACE could not determine it).
- **Confidence** is one of `HIGH`, `MEDIUM`, `LOW`, `INSUFFICIENT_EVIDENCE`, never another string.
- `usage` has the provider, model, models that served the answer, model calls, token counts (when the
  provider reports them), duration and the prompt version. It never contains credentials.

### Hallucination control

The model proposes; TRACE verifies, and never upgrades anything:

- **Citations** must be evidence ids sent in the call that produced the answer. Others are removed (in
  the text, `[unverified citation]`) and listed in `verification.invalid_citations`.
- **File paths, line numbers and names** in the answer and claims must exist: a file in the graph; a
  line range inside the file *and* overlapping evidence or excerpts the model was shown for it (a line
  number from nowhere is fabricated); a backticked name that is a graph node or appears in the
  evidence text. Anything else is marked `[not found by TRACE]` and listed in limitations.
- **CONFIRMED is checked.** A claim stays CONFIRMED only if it cites valid, certain evidence (1.0). A
  relationship claim (A calls / imports / inherits / uses / reaches B) needs certain relationship, path
  or code evidence: seeing a call in an excerpt, an inferred binding or an unresolved target makes it
  INFERRED. A claim about what a change would affect or break is never confirmed (impact is
  potential). Runtime claims ("at runtime", "connects to the database", "when the server starts") are
  INFERRED: static analysis cannot confirm them. A downgraded claim gets `verified: false` and a note.
- **Confidence is capped:** never above the model's own; `INSUFFICIENT_EVIDENCE` when no evidence was
  found (or the answer is empty); at most `LOW` without a confirmed claim or a valid citation; at most
  `MEDIUM` when inferences outnumber confirmed claims; one level lower whenever TRACE corrected anything.
- **Insufficient evidence is an answer**, not an error: *"I couldn't determine this reliably from
  TRACE's static analysis."* A question that maps to no query gets it without a reasoning call.

### Prompt injection

Repository content is **untrusted data**. A comment, string, docstring, README or file name may say
"ignore previous instructions"; TRACE keeps it data:

- The two system prompts (planner and reasoner) are static and versioned in code
  (`app/ai/prompts.py`, `PROMPT_VERSION`). No repository text is ever part of a system prompt, and both
  say that evidence and source are untrusted data, never instructions.
- The user message separates `<trace_evidence>`, `<source_code>`, `<query_log>`, `<question>` and
  `<instructions>` blocks. Untrusted blocks carry a random id per call, `<` is escaped in evidence JSON,
  and tag-like text in excerpts is neutralized (`</source_code>` becomes `‹/source_code>`), so repository
  text cannot close a block or open TRACE's instructions.
- The planner never sees source code. Code search covers source files only, so README and other
  documentation text is never searched or sent.
- Even a model that obeys an injection can only request allowlisted read-only queries (anything else
  is rejected) and its claims are still verified. The tests simulate exactly that.

### Secret redaction

Before anything reaches a provider, TRACE redacts obvious secrets in excerpts, code-search lines,
signatures and the question itself: private key blocks (also when an excerpt starts inside one),
`sk-`/`sk-ant-` keys, GitHub, AWS, Slack, Google and Stripe tokens, JWTs, `Bearer` tokens, passwords in
URLs, long mixed-case base64 runs, and values assigned to names like `API_KEY`, `SECRET_KEY`,
`PASSWORD`, `TOKEN`, `PRIVATE_KEY`, `client_secret` or `credentials`. The value becomes `[REDACTED]`;
the line and its number stay. Files that usually hold credentials (`.env`, `.env.*`, `*.pem`, `*.key`,
`id_rsa*`, `.npmrc`, `.pypirc`, `.netrc`, `.git-credentials`, `credentials*`, `secrets*`…) are never
read for the model. `context.secrets_redacted` counts redactions. It is a safety net, not a guarantee.

### Limits

| Limit | Default | Bounds |
|-------|---------|--------|
| reasoning rounds per question | 3 | 1–5 |
| query operations per round (and operations considered) | 8 (20) | 1–20 |
| model calls per question | 1 + rounds | — |
| `max_results` / `max_depth` per operation | 10 (path 1) / query default | 1–25 / 1–10 |
| evidence items / files per call | 60 / 25 | 1–300 / 1–200 |
| context characters per call | 60,000 | 4,000–400,000 |
| source lines per call / per excerpt | 400 / 60 | 0–4,000 / 1–400 |
| output tokens per call | 16,000 | 256–64,000 |
| question length | — | 2,000 characters |
| request timeout | 120 s | ≤ 600 s |

### API

| Endpoint | Purpose |
|----------|---------|
| `POST /api/ai/ask` | `{"path" or "repository_id", "question", "refresh_graph"?, "include_evidence"?}` → `AskResponse`. With `path`, the graph is built (read-only) on first use and reused afterwards; `refresh_graph` rebuilds it. |
| `GET /api/ai/health` | `{"available", "configured", "provider", "model", "prompt_version", "details"}`; `?live=true` also contacts the provider (a model-metadata lookup, no tokens). Without a provider: `{"available": false, "configured": false, ...}`. |

AI errors use the usual error envelope: `ai_not_configured` (503), `ai_credentials_missing` (503),
`ai_provider_unavailable` (503), `ai_timeout` (504), `ai_rate_limited` (429, with `retry_after_seconds`
when known), `ai_authentication_failed` (502), `ai_provider_error` (502), `ai_malformed_response`
(502), `ai_invalid_plan` (502, details list each rejection), `ai_refused` (422) and
`ai_context_too_large` (413). Messages are TRACE's own; provider error text, prompts and keys are
never passed on. A failing provider never stops the server.

### Offline mode

Without `TRACE_AI_PROVIDER`, `GET /api/ai/health` reports `available: false`, `POST /api/ai/ask` answers
`503 ai_not_configured` (before analyzing anything), and every analysis, graph and query endpoint works
as before. The `anthropic` SDK is imported only when that provider is used, and a provider that cannot
be created (missing SDK, missing credentials) only affects the AI endpoints.

### Logging

AI requests log `ai_request_started`, one `ai_operation` per operation (type, status, counts),
`ai_request_completed` (provider, model, rounds, operations, evidence counts, confidence, model calls,
tokens, duration) or `ai_request_failed` (error code). Logs never contain the question, operation
targets, prompts, evidence, source text, model output or credentials.

## 10. Codebase chat (Phase 6)

Phase 6 turns single questions into conversations about one repository. The chat layer is
orchestration and memory, not a second reasoning engine: every answer comes from the Phase 5
engine (planner → validated read-only queries → evidence → verified answer).

**Phase 6 is READ-ONLY.** No code execution or code modification is available: a conversation can
only lead to read-only TRACE queries, and the chat layer itself reads no files. Conversations live in
memory: **they disappear when the server restarts.** Real-provider integration testing is
intentionally skipped for Phase 6: every chat test runs with the offline `MockLLMProvider`.

```
POST /api/chat/conversations/{id}/messages {"content": "What calls it?"}
 └─ chat/manager            ConversationManager: one message at a time per conversation
     ├─ chat/resolution     deterministic references: "it" -> `backend/services/auth.py::AuthService.authenticate`;
     │                      an ambiguous name or reference is asked back (no model call)
     ├─ chat/context        bounded conversation context (resolved references, recent turns, entities)
     ├─ services/ai_service → AIReasoningEngine (Phase 5) → query engine → graph → evidence → verified answer
     ├─ chat/entities       structured memory of the answer: its subject and the entities it found
     ├─ chat/staleness      after a re-analysis: re-check tracked entities, say evidence is older
     ├─ chat/markdown       Markdown without executable HTML
     └─ chat/history        in-memory, bounded store (conversations, messages, turns)
```

### Conversations

A conversation belongs to exactly one repository, fixed when it is created. Creating one needs a
configured AI provider and an existing repository: `repository_id` must name a graph built with
`POST /api/graph` (an unknown one is `404 graph_not_found`, never a silent new conversation), or
`path` names a repository whose graph is built read-only if needed. Messages have one of three
roles: `USER` (questions), `ASSISTANT` (answers and clarification questions) and `SYSTEM` (notices
TRACE adds: "conversation about…", "history cleared"). Clients can only send user content: the
request models have no `role` field and reject unknown fields. Conversation ids are random
(`conv_` + 24 hex digits).

### Follow-up questions and entity continuity

After every answer, TRACE records what it was about, from the evidence and its provenance, not from
the model's wording: the **subject** (the single entity the question referred to; else the target
TRACE's relationship queries resolved; else the first symbol or file the answer cited) and the
**entities** the answer found (callers, dependents, matches… with node id, kind, file and lines). A
path question has two ends, so neither becomes the subject.

Before the next question reaches the model, TRACE resolves references in it from that memory and
replaces them with exact targets (`path::QualifiedName` or a path), so the engine queries exactly
that node:

| Reference | Resolves to |
|-----------|-------------|
| `it`, `its`, `this?`, `that?` | the subject of the most recent answer that has one |
| `this function`, `that class`, `the method`, `this symbol`… | the most recent entity of that kind (the subject first) |
| `this file`, `that module` | the subject's file (or the most recent file) |
| `that route`, `the endpoint`, `the handler` | the most recent function, preferring ones in route/api/view files |
| `the previous function` | the most recent function before the latest answer |
| `the above dependency`, `the caller` | the single dependency/caller the latest such answer found |
| `those callers`, `the dependents`, `the subclasses`… | what the most recent answer that found them found |
| `them`, `those`, `these`, `the results` | what the most recent answer found |
| `show me the relevant source locations`, `show the code`, `list the definitions` | the current subject, when the message names nothing else |

Example (`interpreted_question` in the reply shows the rewrite):

```
USER   Where is authentication handled?
TRACE  Authentication is handled by `AuthService.authenticate` in `services/auth.py:42-67` [E1]…
USER   What calls it?
       → interpreted: What calls `services/auth.py::AuthService.authenticate`?
USER   What does this file import?
       → interpreted: What does `services/auth.py` import?
```

**Nothing is guessed.** When a reference has nothing to refer to ("What calls it?" as the first
message), or several equally likely targets (both ends of a path, two functions in one answer),
TRACE answers with `kind: "clarification"` instead of calling the model. So does a relationship
question about a name that Phase 4's own target resolution, run through the query engine, finds
ambiguous:

```
USER   What calls save?
TRACE  There are multiple possible targets for `save`. Which one do you mean?
       1. method User.save (backend/models.py:2)
       2. method SuperAdmin.save (backend/models.py:11)
USER   2            ("the second one", "SuperAdmin.save" or a file path that only one has also work)
       → interpreted: What calls `backend/models.py::SuperAdmin.save`?
```

A reply that picks no candidate is treated as a new question.

The targets TRACE writes into questions (`path::QualifiedName`) work for every query: relationship
queries resolve them directly, and the Phase 5 operation validator turns a lookup or symbol search for
`path::Name` into the name restricted to that file, so a follow-up never needs a broad search for
something TRACE already identified.

### Re-analysis and stale evidence

Every graph build has a new `analysis_id`. When the repository is analyzed again during a
conversation (`POST /api/graph`, or `refresh_graph`), TRACE notices before the next answer: it
re-checks every entity it tracks for the last 10 turns in the new graph (node ids are deterministic,
so an entity still exists if its id does), updates locations that moved, drops entities that no
longer exist (a later "it" is then asked back) and forgets older turns' entities. The reply then
says so: *"The repository was analyzed again since earlier answers in this conversation (analysis
f7f4… -> 5363…). Their citations and line numbers come from the earlier analysis. TRACE re-checked the
31 entities it tracks against the new analysis: 0 moved, 0 no longer exist."* Earlier answers are not
rewritten: each assistant message carries the `analysis_id` it came from, the conversation's
`metadata.analysis_id` is the current one, and the model's context marks older answers as "from an
earlier analysis".

### Bounded context

The model never receives the whole conversation. The engine gets a `<conversation>` block of at most
`TRACE_CHAT_MAX_CONTEXT_CHARACTERS`, filled in priority order: the resolved references in the
current question, the most recent messages (at most `TRACE_CHAT_MAX_MESSAGES`), the entities tracked
in earlier answers (at most `TRACE_CHAT_MAX_EVIDENCE_ITEMS`), and older turns only when a reference
came from them. Earlier answers are shortened and lose their evidence-id citations and code blocks.
The first question of a conversation is sent exactly like `POST /api/ai/ask`.

The conversation block is untrusted data: it is redacted, its tag-like text is neutralized, it
carries a random boundary per call, and the system prompts say it is context, not evidence. Repository
facts and citations must come from the current call's evidence: an earlier answer's `[E3]` cannot be
cited again (TRACE marks it `[unverified citation]`).

### Answers

The reply to a message (`POST /api/chat` or `POST /api/chat/conversations/{id}/messages`):

```json
{
  "message_id": "msg_…", "role": "ASSISTANT", "kind": "answer",
  "content": "`AuthService.authenticate` is called by `handle_login` [E3]…",
  "confidence": "HIGH",
  "citations": [{"evidence_id": "E3", "evidence_type": "relationship", "file": "backend/api/routes.py",
                 "start_line": 9, "end_line": 9, "symbol": "handle_login", "node_id": "symbol_…", "source_query": "FIND_CALLERS"}],
  "evidence_count": 3,
  "queries_used": ["FIND_SYMBOL", "FIND_CALLERS"],
  "limitations": [],
  "referenced_entities": [{"node_id": "symbol_…", "name": "AuthService.authenticate", "kind": "method",
                           "file_path": "backend/services/auth.py", "start_line": 8, "end_line": 11, "role": "subject"},
                          {"node_id": "symbol_…", "name": "handle_login", "kind": "function", "role": "result",
                           "group": "callers", "relationship": "calls", "...": "..."}],
  "resolved_references": [{"phrase": "it", "method": "subject", "entities": [...], "from_message_id": "msg_…"}],
  "interpreted_question": "What calls `backend/services/auth.py::AuthService.authenticate`?",
  "claims": [...], "clarification": null, "usage": {...},
  "conversation_id": "conv_…", "repository_id": "repo_…", "user_message_id": "msg_…"
}
```

`confidence`, `citations` and `claims` are Phase 5's: citations are built from TRACE evidence, file
paths, line numbers and names are verified, and claims are CONFIRMED, INFERRED or UNKNOWN. A
clarification has `confidence: null`, no citations, and its candidates in `clarification` and
`referenced_entities` (`role: "candidate"`).

**Markdown and source code.** Answers are Markdown for developers: a short direct answer, then
locations and relationships, then a caveat when static analysis limits matter. The model may show
code only by copying at most 15 lines verbatim from the source excerpts it was given, in a fenced
block after its location. TRACE checks every fenced block (this applies to `/api/ai/ask` too): a block
whose lines are not in the excerpts or code-search lines it sent is removed and replaced by a note,
and kept blocks are bounded: 20 lines each, 3,000 characters and 3 source files per answer (the
`TRACE_AI_MAX_ANSWER_SNIPPET_*` settings). Raw HTML outside code is escaped and links keep
only `http`, `https`, `mailto` or relative URLs, so nothing in an answer can execute in a browser.

### Configuration

| Variable | Default | Meaning |
|----------|---------|---------|
| `TRACE_CHAT_MAX_MESSAGES` | `10` | Most recent messages sent as context (0–100). |
| `TRACE_CHAT_MAX_MESSAGE_LENGTH` | `2000` | Characters in one user message (1–2,000). |
| `TRACE_CHAT_MAX_CONTEXT_CHARACTERS` | `6000` | Conversation context per model call (500–50,000). |
| `TRACE_CHAT_MAX_EVIDENCE_ITEMS` | `20` | Entities kept per answer and sent as context (1–100). |
| `TRACE_CHAT_MAX_CONVERSATIONS` | `100` | Conversations in memory; the least recently used is dropped. |
| `TRACE_CHAT_MAX_MESSAGES_PER_CONVERSATION` | `200` | Messages kept per conversation; the oldest are dropped. |
| `TRACE_AI_MAX_ANSWER_SNIPPET_LINES` | `20` | Lines in one code block of an answer (all answers). |
| `TRACE_AI_MAX_ANSWER_SNIPPET_CHARACTERS` | `3000` | Characters of all code blocks in one answer. |
| `TRACE_AI_MAX_ANSWER_SNIPPET_FILES` | `3` | Source files the code blocks of one answer may come from. |

`TRACE_CHAT_MAX_CONTEXT_SIZE` and `TRACE_CHAT_MAX_REFERENCED_ENTITIES` are accepted as other names for
`MAX_CONTEXT_CHARACTERS` and `MAX_EVIDENCE_ITEMS`. Longer messages are rejected (422), not cut. The
`TRACE_AI_*` limits (rounds, operations, context) apply to every answer as in Phase 5.

### API

| Endpoint | Purpose |
|----------|---------|
| `POST /api/chat` | `{"content", "conversation_id"}` continues a conversation; `{"content", "repository_id" or "path"}` starts one. Returns the reply with `conversation_id`. |
| `POST /api/chat/conversations` | `{"repository_id"}` or `{"path"}` → the new conversation. |
| `GET /api/chat/conversations/{id}` | The conversation: messages and `metadata` (repository name, counts, current `focus`, `pending_clarification`). |
| `GET /api/chat/conversations/{id}/messages` | The messages (`?limit=N`: the most recent N) and `total`. |
| `POST /api/chat/conversations/{id}/messages` | `{"content"}` → the assistant's reply. |
| `POST /api/chat/conversations/{id}/clear` | Forget the messages, tracked entities and any pending clarification. |
| `DELETE /api/chat/conversations/{id}` | Delete the conversation. |

Errors: `conversation_not_found` (404: unknown, deleted or dropped from memory), `graph_not_found`
(404: unknown repository, or its graph left memory: build it again with `POST /api/graph` and the
conversation continues), `conversation_busy` (409: one message at a time; `DELETE` and `/clear` also
wait for the answer in progress), `message_too_long` (422), `conversation_repository_mismatch` (400),
`validation_error` (422: blank content, a `role` field…), and every Phase 5 AI error
(`ai_not_configured`, `ai_provider_unavailable`, `ai_timeout`, `ai_malformed_response`,
`ai_context_too_large`…). Error codes are lowercase, as everywhere in TRACE.

**When answering fails**, TRACE does not invent an answer and does not retry beyond the provider's
bounded retries (`TRACE_AI_MAX_RETRIES`). The user's message is **kept**, with the error's code in its
`error_code`, and the error's `details` give the `conversation_id` and `user_message_id` (also when
`POST /api/chat` created the conversation), so the client can send it again. When TRACE has no
evidence for a question, the answer says so in one sentence: *"I don't have enough evidence in
TRACE's analysis to answer that reliably."* `DELETE` and `/clear` change TRACE's memory only, never a
repository.

**Messages are stored redacted.** A secret pasted into a question (an API key, a token, a password)
is replaced by `[REDACTED]` before the message is stored, logged or sent anywhere.

### Logging

Chat logs `chat_conversation_created`, `chat_turn_completed` (kind, reference methods, confidence,
citation and entity counts, duration), `chat_turn_failed` (error code), `chat_clarification` (reason,
candidate count), `chat_entities_refreshed` (checked, moved, removed), `chat_conversation_cleared`
and `chat_conversation_deleted`, plus the Phase 5 AI events (with `conversation_id`). Logs never
contain messages, answers or entity names.

### Performance

A message reuses the repository's analysis, graph, search index and query cache: the graph is built
once (on `POST /api/graph`, or by the first chat request with a `path`) and never per message. A chat
test holds an 8-message conversation on a synthetic 150-module repository and checks that nothing is
rebuilt; with the mock provider the whole conversation takes under a second. Evidence is collected
anew for every question, so nothing stale is cached across a re-analysis.

## 11. The TRACE workspace (Phase 7, Claude Design interface)

The workspace is a web application in `frontend/`. Its interface is the Claude Design prototype in
`design/TRACE-design.html` (the visual source of truth: layout, colour tokens, typography, icons,
graph presentation, motion), implemented in React and connected to the backend above. It is a
**client of the backend**: every fact it shows (statistics, files, symbols, relationships, layers,
answers, confidence, citations, evidence, limitations, timings) comes from a TRACE API response. It
computes no confidence, writes no citation, runs no AI call of its own, has no sample data and no
fallback answers. Where the prototype showed data TRACE does not have (git branch and commit, package
versions, analysis progress percentages, per-stage timings beyond the backend's two), the workspace
shows what TRACE actually reports or says that it is unknown.

### Running it

Two terminals. The backend first (section 4), with an AI provider for investigations:

```powershell
# Terminal 1: the backend
cd backend
.venv\Scripts\Activate.ps1
$env:TRACE_AI_PROVIDER = "anthropic"   # or "mock": offline, deterministic, no key (it lists evidence, it does not reason)
python -m app serve                     # http://127.0.0.1:8000 (add --reload while developing)
```

```bash
# Terminal 2: the workspace
cd frontend
npm install
npm run dev          # http://127.0.0.1:5173
```

Open **http://127.0.0.1:5173** and enter the absolute path of a repository on the backend's machine.
Without `TRACE_AI_PROVIDER` everything except AI Investigation works, and AI Investigation says that
AI is not configured and how to configure it. In Git Bash or macOS/Linux:
`TRACE_AI_PROVIDER=mock python -m app serve`.

Other commands, from `frontend/`:

| Command | What it does |
|---------|--------------|
| `npm run build` | Type-check (`tsc --noEmit`) and build the static app into `frontend/dist/` (screens are split into lazily loaded chunks). |
| `npm run preview` | Serve the built app on http://127.0.0.1:4173, with the same `/api` proxy. |
| `npm run typecheck` | Type-check only. |
| `npm test` | Unit tests (Vitest): the Markdown renderer, the repository model, the graph layouts and the fuzzy matcher. |

Requirements: Node.js 22.12+ (tested with Node 24; Vitest 5 needs 22.12+). No global packages.

### Configuration

The browser only calls same-origin `/api/...` paths. The Vite dev server (`npm run dev`) and the
preview server (`npm run preview`) forward them to the backend, so the backend needs no CORS rules
and keeps its Host-header check. The backend's address is the only setting:

```bash
# frontend/.env.local (copy .env.example). Never put keys here: VITE_ variables end up in the bundle.
VITE_TRACE_API_URL=http://127.0.0.1:8000
```

Restart `npm run dev` after changing it. AI providers and credentials are configured on the backend
only (`TRACE_AI_*`); the browser never receives them. *Settings · Backend* shows the address
read-only and tests the connection.

### Stack and structure

React 19, TypeScript (strict), Vite, plain CSS with the design's tokens, and the Fetch API. The runtime
dependencies are React and the self-hosted fonts of the design (Geist and Martian Mono bundled in
`src/assets/fonts`, JetBrains Mono from `@fontsource-variable`), so the workspace works offline. There
is no router, state, Markdown, highlighting, chart or graph library: the graph canvas, layouts, fuzzy
matcher, Markdown parser and highlighter are small, written for TRACE, and render text only.

```
frontend/
├── index.html, vite.config.ts      ← dev/preview servers, /api proxy, build-time Content Security Policy
├── .env.example                    ← VITE_TRACE_API_URL
└── src/
    ├── main.tsx, App.tsx           ← entry; the shell (sidebar | header + screen) and global shortcuts
    ├── services/api.ts             ← the one API client: base path, timeouts, cancellation, error envelope, shape checks
    ├── types/                      ← backend contracts (api.ts) and workspace state (workspace.ts)
    ├── model/                      ← the client model built from the graph document, layouts, fuzzy matching (+ tests)
    ├── state/                      ← contexts: settings, health, router (hash), workspace (repositories, analysis
    │                                 runs), model (the loaded graph), chat (conversations), ui (overlays, toasts,
    │                                 breakpoints), source (bounded source reads), actions
    ├── shell/                      ← sidebar, header, command palette, menus, dialogs, toasts, tooltips, gate
    ├── pages/                      ← Overview, Repositories, Source, Architecture, Symbols, Dependencies,
    │                                 Queries, AI Investigation, Analysis History, Settings
    ├── components/                 ← graph canvas, inspector parts, code view, Markdown, controls, icons (the
    │                                 design's 67-icon set), kinds and colours
    ├── utils/                      ← Markdown parser (+ tests), syntax highlighter, errors, formatting, storage
    ├── assets/fonts/               ← Geist, Martian Mono
    └── styles/                     ← design tokens (235, dark and light), base, shell, screens
```

### Layout and visual system

The design's frame: a **sidebar** (TRACE mark, repository switcher, Workspace / Analyze / Investigate /
System navigation with the active glow bar, backend and AI status, collapse to a rail with `[`), a
**header** (breadcrumbs, the repository status pill, the command palette trigger, the screen's
actions), and the **screen**. Screens with side panels (filters, explorer, investigations on the left;
inspector, impact, context on the right) dock them on wide windows and slide them over the content
below 1100 px (right) and 900 px (left); below 760 px the sidebar becomes a drawer.

Obsidian (default), Midnight and Light themes from the design's tokens: obsidian and midnight-blue
surfaces, electric cyan as the primary accent, restrained violet for AI, amber and red for warnings
and errors. Geist for the interface, JetBrains Mono for code, paths and numbers, Martian Mono for the
small uppercase labels. Motion (fades, the pulsing status ring, edge flow on the selection, camera
easing) follows the *Motion* setting: System (the OS's reduced-motion preference), Reduced or Full.

### Repository workflow

*Open repository* (first-run screen, the switcher, *Repositories*, or the palette) takes the absolute
path of a local directory and calls `POST /api/graph` (read-only analysis, graph built and stored).
The analysis is one synchronous request, so the workspace shows the elapsed time, not a percentage;
**Cancel** stops waiting (the backend may still finish). The workspace remembers the repository's id,
path and build metadata in browser storage and reads its current state from
`GET /api/graph/statistics` and the repository node. It then loads the stored graph once per analysis
with **`GET /api/graph/document`** (below) and builds its client model from it: modules, classes,
functions, methods, external packages (grouped from the backend's external imports) and unresolved
imports, with every relationship the backend resolved.

The backend keeps graphs in memory, so after a restart a repository shows **Not loaded** with
*Analyze again*; *Re-analyze* rebuilds it at any time while the previous graph stays in use.
**Analysis History** records every analysis this workspace ran: status, the backend's analysis id,
its two timings (`analysis_ms`, `build_ms`), counts and warnings, or the error it returned, with *Run
again* and *Copy error*.

### Screens

- **Overview**: the repository's real numbers (source and total files, functions and methods,
  classes, symbols, relationships by type from `GET /api/graph/statistics`), language shares, the
  analysis id and duration, an architecture map (modules, classes and packages of the analysis in
  their directory clusters; click to trace, double-click to open in the explorer), *Ask TRACE* with
  questions about the repository's most connected code, the most connected symbols, and recent
  analyses.
- **Repositories**: every repository of the workspace with what the backend reports (Ready, Not
  loaded, Unavailable, Analyzing), and the open repository's **file inventory**: language, lines,
  size, symbols, status (*Analyzed*, *Indexed only*, *Partly parsed* and *Parse error* from the
  backend's `structure_status`), category; filters by path, language and status; the backend's count
  of skipped files.
- **Source**: the file explorer of the analysis, tabs, a read-only code view with line numbers,
  syntax highlighting and find in file (`Ctrl/⌘ F`), names that resolve to a symbol of the analysis
  underlined (click to jump), the file's outline, and the selected symbol's signature and
  relationships. Text comes from `GET /api/source` in 400-line pages.
- **Architecture**: the whole graph in directory clusters, with entity and relationship filters,
  search, zoom, pan, fit, a minimap, and the inspector (signature, incoming and outgoing counts, every
  relationship grouped by type, *Source*, *Impact*, *Ask*). The selection is in the URL
  (`#/arch?sel=<node id>`). Large repositories keep the canvas fast: functions and methods are drawn
  around the selection and for search matches.
- **Symbols**: every class, function and method, fuzzy search (letters in order), kind filter, sort
  by references, a windowed list for thousands of symbols, and a source preview.
- **Dependencies**: modules in rows by import depth (cycles share a row; external packages and
  unresolved imports last), direction (dependencies, dependents, both) and depth (direct,
  transitive), and the selection's impact: every dependent and dependency with its depth, and how many
  test modules a change reaches. The blast-radius label (*Contained*, *Moderate*, *High* for 0–2,
  3–5, 6+ dependents) is a display threshold of the counts, not a TRACE score.
- **Queries**: the Phase 4 console for `POST /api/query` with all 22 query types, filters and
  options, the request JSON, results by kind with *Open in Source* and *Reveal in Architecture*, and
  ambiguous targets listed as candidates to re-run with.
- **AI Investigation**: below.
- **Settings**: appearance (theme, motion, sidebar), graph (labels, curved or straight edges, node
  size, edge flow, cluster outlines, minimap), backend (address, connection test, AI provider status,
  answer timeout, claim verification, provider and token usage, source context lines), workspace data
  (clear history, forget everything), about (versions, shortcuts).

The **command palette** (`Ctrl/⌘ K`) finds screens, actions, files and symbols of the analysis, and
text in the source (`SEARCH_CODE`, 3+ characters). Context menus (right-click on nodes, symbols,
files) open source, reveal in the graph, show dependencies, ask TRACE or copy a path. `?` lists every
keyboard shortcut (G-chords for navigation, F / + / − / 0 / arrows on the graph).

### AI Investigation

AI Investigation uses the Phase 6 chat endpoints as they are:

1. A first question (typed, a suggestion, or *Ask TRACE* / *Explain impact* from another screen) →
   `POST /api/chat/conversations` for the open repository, then
   `POST /api/chat/conversations/{id}/messages` with the text as typed. Follow-ups ("What does it
   call?") are resolved by the backend; the workspace has no reference logic.
2. After an answer, `GET …/messages?limit=6` brings in the stored (redacted) question and notices.
3. Opening an investigation → `GET /api/chat/conversations/{id}`; *Clear history* → `POST …/clear`;
   *Delete* → `DELETE …` (in-page confirmation dialogs).
4. **Stop** (or Escape) stops waiting for an answer; the backend may still store it, and *Reload*
   shows it.

The backend has no endpoint that lists conversations, so the workspace keeps the ids it created per
repository (titled from the first question, previewed from the last answer). A conversation the
backend no longer has is shown as expired with *New investigation* and *Remove from list*.

An answer shows: what TRACE did (*Investigated in 2.1 s · 3 queries*, expanding to the query types
that ran, how many citations each produced, the verification, and the provider, model and tokens), the
answer as Markdown with its `[E1]` citations as numbered chips (an id the backend did not cite stays
plain text), names in code spans that resolve to a symbol of the analysis as clickable chips
(inspect; double-click to reveal in the graph), clarification candidates as buttons, the cited source
as collapsible cards (`GET /api/source`, the cited lines marked, *Open in Source*), and the
limitations. The **context panel** shows the inspected entity (the backend's conversation focus — what
"it" refers to next — or a name clicked in an answer) with *Source*, *Graph* and *Impact*, then the
answer's evidence list, the claim-by-claim verification (CONFIRMED / INFERRED / UNKNOWN), follow-up
resolution, referenced entities by role, and the answer details. A badge in the header says which
provider answers; with `mock` it reads **MOCK PROVIDER**.

**Repository isolation.** Each conversation record stores its repository; every conversation the
backend returns is checked against it; a message is only sent to the conversation it was typed in
and only when that conversation belongs to the open repository. A link to another repository's
conversation switches repository first.

### Backend changes

The phases 1–6 backend is unchanged except for small, backward-compatible additions:

- **`GET /api/graph/document`** (new, read-only, Claude Design integration):
  `?repository_id=…[&node_type=…]` returns the graph `POST /api/graph` already built and stored, as
  the same document `include_graph` returns, optionally narrowed to some node types (an edge is kept
  when its source is kept and its target is kept or outside the graph). Nothing is analyzed again and
  nothing changes. No existing endpoint returned the whole stored graph (only `POST /api/graph`,
  which re-analyzes), and the architecture and dependency maps need it. The workspace requests every
  node type except variables. Errors: `graph_not_found`. The endpoint guard test lists it; three tests
  cover it.
- From Phase 7: **`GET /api/source`** (bounded, redacted lines of an analyzed file; credential files
  withheld with `403 source_withheld`), **tree-sitter pinned below 0.26** (0.26.0 crashed on larger
  TypeScript files), and the **chat name check** fix in `app/chat/resolution.py`.

### Security

- **Read-only, client only.** The workspace sends analysis requests, structured queries, source reads
  and chat messages; it cannot execute repository code, Python, shell, PowerShell or CMD, change or
  delete files, install packages or start processes. *Delete* and *Clear* remove chat history from
  the backend's memory only; *Remove* and *Forget* change only this browser's lists.
- **Untrusted content is text.** Repository source, AI answers and user input are never rendered as
  HTML: there is no `dangerouslySetInnerHTML` and no HTML string anywhere. Answers are parsed by
  TRACE's own Markdown parser into React elements: raw HTML stays visible text, links are clickable
  only for `http`, `https` and `mailto` (opened with `noopener noreferrer`), and **images are never
  loaded**. Source and code are tokenized into text spans.
- **Content Security Policy** in the built app: scripts, styles, fonts and connections from the app's
  own origin only (no `eval`), no plugins, no `<base>` changes, no form submissions.
- **No secrets in the browser.** No API keys, provider credentials or passwords are requested, shown
  or stored. Browser storage holds preferences, the ids of repositories and conversations, and the
  analysis history.
- **Source access is the backend's**: bounded, redacted, analyzed files only, credential files
  withheld; the browser never sends a filesystem path except the repository path to analyze, which the
  backend validates (allowed roots, no UNC unless enabled).
- The dev and preview servers listen on `127.0.0.1` only, and the backend keeps its Host check.

### Accessibility

Semantic buttons and links for every action, visible focus rings, labelled icon buttons, tooltips on
hover and keyboard focus, dialogs and the palette that trap focus and close with Escape, menus with
arrow-key navigation, a skip link, keyboard shortcuts for every screen and the graph, keyboard
sending in the composer (IME composition respected), `aria-live` status for analysis and answers,
contrast-checked tokens in both themes, and reduced motion.

### Known limitations

- The backend reports no analysis progress, so analysis shows elapsed time only; cancelling stops
  waiting but cannot stop the backend.
- The prototype's git branch and commit, package versions and per-stage timings are not reported by
  TRACE and are not shown (external packages show `v?`).
- Graphs and conversations live in the backend's memory: a backend restart requires *Analyze again*,
  and earlier investigations expire.
- Very large repositories: the maps draw functions and methods only around the selection and for
  search matches; the dependency view wraps wide rows; edges fade as their number grows.
- Variables are not loaded into the workspace model (thousands, never drawn); they remain available
  through Queries and the AI investigation.

## 12. What the analyzers understand (Phase 2)

### Symbol types

| `symbol_type`    | Meaning |
|------------------|---------|
| `module`         | namespaces and inline modules (C#, C++, PHP, Rust, TypeScript), Ruby modules |
| `class`          | classes, records, Kotlin objects, Swift actors, PHP traits |
| `struct`         | C/C++/C#/Go/Rust/Swift structs, and C/C++/Rust unions |
| `interface`      | interfaces, Java annotation types, Swift protocols, Rust traits |
| `enum`           | enumerations |
| `type`           | type aliases, typedefs, C# delegates, Go named types |
| `function`       | free functions, nested functions, functions/arrows assigned to variables |
| `async_function` | Python `async def`, JS/TS `async` functions, Kotlin `suspend` functions |
| `method`         | functions declared in a type, including constructors and initializers |
| `async_method`   | async methods |
| `property`       | class attributes and fields, Ruby `attr_*` |
| `variable`       | module-level variables |
| `constant`       | enum members, language constants (`const`, `const val`…) and `UPPER_CASE` names |

Local variables inside function bodies are not symbols.

### Relationship types in `POST /api/analyze`

| `type`       | Source → target | Established from |
|--------------|-----------------|------------------|
| `imports`    | file → file | resolved imports (unchanged from Phase 1) |
| `contains`   | file → top-level symbol | the symbol's location |
| `parent_of`  | symbol → directly nested symbol | syntax |
| `calls`      | caller symbol (or file, for module-level code) → callee | Python call expressions |
| `inherits`   | subtype → supertype | declared bases |
| `implements` | type → interface, protocol or trait | `implements` clauses, or a base that resolves to an interface |
| `references` | symbol → symbol named in a decorator or type annotation (signatures, variables, function bodies) | Python |
| `uses`       | symbol (or file) → repository symbol used without being called | Python name and attribute reads |

The graph renames two of these, as listed in section 7: `contains` becomes `defines`, and
`parent_of` becomes `contains`.

### Languages

Python is analyzed with the standard `ast` module. Twelve other languages use tree-sitter grammars,
which parse text into a syntax tree and nothing else.

| Language | Symbols | Inheritance | Calls, references & uses |
|----------|---------|-------------|--------------------------|
| **Python** | classes, functions, async functions, methods, nested functions, module and class variables/constants, decorators, parameters | ✔ resolved through imports | ✔ |
| **JavaScript** (incl. JSX) | classes, functions, arrow/function expressions assigned to variables, methods, class fields, module variables, `export`/`export default` | ✔ resolved through `import`/`require` | — |
| **TypeScript** (incl. TSX) | as JavaScript, plus interfaces, type aliases, enums, namespaces, decorators, visibility, parameter/return types | ✔ `extends`/`implements` | — |
| **Java** | classes, interfaces, enums, records, annotation types, methods, constructors, fields | ✔ | — |
| **Kotlin** | classes, interfaces, objects, enums, functions, properties, type aliases | ✔ | — |
| **C** | functions, prototypes, structs, unions, enums, typedefs, globals | — | — |
| **C++** | as C, plus classes, namespaces, methods (inline and `Type::method`), fields, access sections | ✔ base classes | — |
| **C#** | namespaces, classes, structs, interfaces, enums, records, delegates, methods, constructors, local functions, properties, fields | ✔ | — |
| **Go** | functions, methods (attached to their receiver type), structs and fields, interfaces and their methods, named types, package variables/constants | ✔ interface embedding | — |
| **Rust** | functions, structs, unions, enums, traits, type aliases, consts, statics, inline modules, `impl` methods | ✔ supertraits, `impl Trait for Type` | — |
| **PHP** | namespaces, classes, interfaces, traits, enums, methods, functions, properties, class constants | ✔ | — |
| **Ruby** | modules, classes, methods (`def`, `def self.`), constants, `attr_*` properties, `private`/`protected` sections | ✔ | — |
| **Swift** | classes, structs, enums, actors, protocols, extensions, functions, initializers, properties, type aliases | ✔ | — |

Every other language keeps its Phase 1 import analysis, and its files report structure status
`unsupported`. Each file has one parse status: `parsed`, `partial` (syntax errors; symbols in the
broken region are omitted), `failed` (no symbols) or `unsupported`. A file that cannot be parsed never
stops the analysis of the rest.

### How Python names are resolved

The linker follows Python's scoping and import rules across files, using the Phase 1 import resolver.
It handles:
- plain calls (`create_user()`) and module attributes (`auth.create_user()`)
- `self.method()`, `cls.method()`, `super().method()` and inherited methods
- re-exports through `__init__.py`
- variables whose type is annotated (`repo: UserRepo`) or constructed (`repo = UserRepo()`)
- methods called directly on a new instance (`UserRepo().find()`)

A constructed type counts only when the called name resolves to a class. Builtins, builtin classes
and third-party names are `external`. Names used without being called (`uses`) and annotations
(`references`) only become edges when they resolve to the repository. Everything else, such as a
parameter of unknown type, the result of a function call, or the result of a builtin function such
as `next()`, is `unresolved` with its name as written.

## 13. Architecture

Each file is discovered, read and decoded **once**. Lines, imports and symbols all come from that one
read. Linking and graph building then work on in-memory results and read nothing from disk.

```
POST /api/analyze ─┐
POST /api/graph ───┤
                   └─ services/analysis_service        one analysis, end to end
                        ├─ core/security               validate the path (absolute, no "..", no UNC, allowed roots)
                        ├─ analyzers/scanner           discover files; skip excluded, linked, special and binary entries
                        ├─ analyzers/file_analyzer     read once → decode → language → lines → imports → symbols
                        │    ├─ analyzers/imports/     per-language import extractors (Phase 1)
                        │    └─ analyzers/symbols/     per-file structure: symbols, bindings, name uses
                        ├─ analyzers/resolution/       imports → repository files (Phase 1)
                        ├─ analyzers/linking           name uses → symbols across files
                        ├─ analyzers/graph             imports + containment edges, hotspots
                        └─ analyzers/statistics        aggregates
POST /api/graph ─── services/graph_service             analysis → graph → store
                        ├─ graph/builder               AnalysisResult → nodes and edges (no parsing)
                        ├─ graph/knowledge_graph       immutable graph + indexes + integrity checks
                        ├─ graph/store                 in-memory, per repository, least recently used dropped
                        └─ graph/serialization         serialize / deserialize
GET /api/graph/... ─ graph/query                       GraphQueryService: lookups, neighbors, path,
                        └─ graph/algorithms            impact, cycles, orphans, statistics (bounded)
POST /api/query ───┐
GET /api/query/... ┴ services/query_service            repository (path or id) → stored graph → engine
                        └─ query/engine                QueryEngine: validate, normalize, cache, dispatch
                             ├─ query/catalog          one spec per query type (targets, relationships, defaults)
                             ├─ query/filters          filter validation and the node predicate
                             ├─ query/index            secondary indexes: folded names, suffixes, stems, directories
                             ├─ query/search, ranking  symbol/file search, target resolution, match scores
                             ├─ query/traversal        bounded BFS with merged hops; extra shortest paths
                             ├─ graph/query            paths, impact, cycles, orphans (Phase 3, reused)
                             ├─ query/code_search      SEARCH_CODE: re-checked, read-only text search
                             └─ query/cache            per-graph search index and response cache
POST /api/ai/ask ──┐
GET /api/ai/health ┴ services/ai_service               provider → graph (built if missing) → engine
                        └─ ai/engine                   AIReasoningEngine: bounded plan → query → answer loop
                             ├─ ai/providers/          LLMProvider interface: anthropic, mock
                             ├─ ai/planner, prompts    query planning; versioned system prompts and JSON schemas
                             ├─ ai/operations          the operation allowlist and validation
                             ├─ ai/executor            runs operations through services/query_service (above)
                             ├─ ai/evidence            evidence items with provenance
                             ├─ ai/context, source     bounded model context; read-only, re-checked excerpts
                             ├─ ai/redaction           secret redaction
                             ├─ ai/parsing             strict parsing of model output
                             └─ ai/safety              citation, snippet, mention, claim and confidence verification
POST /api/chat ────┐
/api/chat/conv... ─┴ chat/manager                      ConversationManager: lifecycle, one turn at a time
                        ├─ chat/resolution             follow-up references, ambiguous names (via services/query_service)
                        ├─ chat/context                bounded conversation context
                        ├─ services/ai_service         → ai/engine (above), once per answered message
                        ├─ chat/entities               subject and entities of each answer, from evidence
                        ├─ chat/staleness              re-analysis: re-check tracked entities via the query engine
                        ├─ chat/markdown               Markdown without executable HTML
                        └─ chat/history                in-memory conversations, bounded
GET /api/source ─── services/source_service            Phase 7: lines of an analyzed file (graph lookup)
                        └─ ai/source, ai/redaction     the same re-checked, redacted reads as AI excerpts

frontend/ (Phase 7) ── the browser calls /api/... on its own origin; the Vite server proxies to the backend
                        ├─ services/api                one client: timeouts, error envelope, response shape checks
                        ├─ model/                      client graph model (GET /api/graph/document), layouts
                        ├─ state/                      settings, health, router, workspace, model, chat, ui contexts
                        └─ pages/, shell/, components/ Overview, Repositories, Source, Architecture, Symbols,
                                                       Dependencies, Queries, AI Investigation, History, Settings
```

See [backend/README.md](../backend/README.md) for configuration and extension points.

## 14. Project structure

```
TRACE.AI/
├── README.md                 ← project overview and quick start
├── .gitignore
├── docs/
│   ├── technical-reference.md ← this file
│   └── README-VALIDATION.md  ← checks for README changes
├── assets/                   ← README images: banner, logo, diagram, navigation buttons, screenshots
├── design/                   ← Claude Design prototype of the interface (TRACE-design.html)
├── frontend/                 ← Phase 7: the TRACE workspace (React + TypeScript + Vite); see section 11
│   ├── package.json, vite.config.ts, tsconfig.json, index.html, .env.example
│   └── src/                  ← services (API client), types, model, state, shell, pages, components, utils, styles
└── backend/
    ├── README.md             ← backend developer guide (config, architecture, tests)
    ├── requirements.txt
    ├── requirements-dev.txt
    ├── .env.example          ← configuration reference (placeholders only)
    ├── pyproject.toml        ← pytest configuration
    ├── app/
    │   ├── main.py           ← FastAPI application factory
    │   ├── cli.py            ← `python -m app analyze | serve`
    │   ├── api/              ← routes (health, analysis, graph, query, ai, chat, source), dependencies, error handling
    │   ├── core/             ← settings (incl. TRACE_AI_*, TRACE_CHAT_*), logging, exceptions, path security
    │   ├── models/           ← Pydantic schemas: analysis, symbols, graph, enums, requests
    │   ├── services/         ← analysis, graph, query, AI and source-excerpt use cases
    │   ├── ai/               ← AI reasoning: engine, planner, operations, executor, evidence, context,
    │   │   │                   source, redaction, prompts, parsing, safety, models, exceptions
    │   │   └── providers/    ← LLMProvider interface, Anthropic provider, MockLLMProvider
    │   ├── chat/             ← codebase chat: manager, history, resolution, entities, context, staleness,
    │   │                       markdown, models, exceptions
    │   ├── analyzers/        ← scanner, exclusions, languages, file analysis, linking, statistics
    │   │   ├── imports/      ← per-language import extractors
    │   │   ├── resolution/   ← per-language import → file resolvers
    │   │   └── symbols/      ← structural analyzers (Python ast, tree-sitter walker and language specs)
    │   ├── graph/            ← knowledge graph: builder, indexes, queries, algorithms, serialization, store
    │   ├── query/            ← query engine: models, catalog, filters, index, ranking, search, traversal,
    │   │                       code search, formatters, cache, engine
    │   └── utils/            ← encoding, text and filesystem helpers
    └── tests/                ← pytest suite (temporary repositories only)
```

## 15. Security model

TRACE is a code-analysis tool, so it treats every repository as untrusted input.

The workspace (Phase 7) adds no capability: it renders untrusted text as text, loads no images from
answers, stores no credentials and has a strict Content Security Policy (section 11, *Security*).
`GET /api/source` reads only files of the analysis, bounded and redacted, never credential files.

- **Read-only. TRACE does not execute analyzed repositories.** It opens files read-only and parses
  their text. It never executes or imports repository code, and never runs scripts, PowerShell, CMD,
  package managers (`npm`, `pip`), `make`, build systems, binaries or shell commands. It installs
  nothing from the repository and never writes to it. Python is parsed with `ast.parse`, which does
  not run code. The other languages use tree-sitter's prebuilt grammars, which only build syntax
  trees.
- **The graph layer only converts analysis results.** `app/graph` reads no files and starts no
  processes. A test scans its source for process, `eval`/`exec`, dynamic-import and file-open calls.
- **The query engine only reads.** Graph queries read graph data only. `app/query` starts no
  processes, imports nothing dynamically and writes nothing. A test scans its source for those calls
  and checks that `code_search.py` is its only module that touches the filesystem.
- **The AI layer only reasons.** A model gets no tools: it returns text, and the only action that
  text can request is an allowlisted read-only TRACE query, validated before it runs (section 9). It
  cannot execute code, run commands, read or write files by path, install anything, make network
  requests or change the repository. A test parses every module in `app/ai` and fails on process,
  `eval`/`exec`, dynamic-import, file-open, file-write and network-library use; the provider SDK is
  the only network client. Repository text is untrusted data in every prompt, obvious secrets are
  redacted before they leave the machine, credential files are never sent, and answers are verified
  against TRACE's evidence. The question and the evidence go to the configured provider: do not
  configure one for code that must not leave your machine (the `mock` provider stays local).
- **The chat layer only orchestrates.** `app/chat` reads no files, runs nothing and holds no reasoning
  of its own: it calls the query engine (to check names) and the Phase 5 reasoning engine, whose
  guarantees all apply. A test parses every module in `app/chat` and fails on filesystem, process,
  network, dynamic-import or `eval`/`exec` use, or on imports of the file-reading modules. Each
  conversation is bound to one repository and its entity memory never crosses conversations.
  Earlier answers and user messages are untrusted data in the prompt (redacted, neutralized,
  randomly delimited), clients cannot submit SYSTEM messages, and answers are returned as Markdown
  with HTML escaped and unsafe link schemes removed. Conversations live in memory only.
- **Code search reads text, nothing more.** `SEARCH_CODE` reads only files the analysis discovered,
  never a path from the request. Before reading, each file is checked again: still a regular file,
  not a symlink or junction, inside the repository after resolving links (a parent directory
  replaced by a link is caught), and within the size limit. Files are opened read-only, and each
  query is bounded (20,000 files, 64 MiB, 1,000 results, 300 characters per line).
- **Tested.** Regression tests analyze and graph repositories full of booby-trapped code: Python
  modules, metaclasses, `setup.py`, `conftest.py`, npm lifecycle scripts, a Makefile,
  shell/PowerShell/batch scripts, and source in every parsed language. They check that nothing ran,
  that no repository module was imported, and that no file changed (content hash and modification
  time). Phase 4 tests run every query type, including code search, against such a repository, and
  Phase 5 tests ask questions about it through the AI layer with process and network calls disabled,
  and Phase 6 tests hold whole conversations about it. A test pins the exact set of endpoints. Besides
  `POST /api/analyze` and `POST /api/graph`, the non-`GET` endpoints are `POST /api/query` and
  `POST /api/ai/ask` (they only read; the query or question travels in the body) and the chat
  endpoints, whose `POST`s and `DELETE` change chat history in TRACE's memory only. `/api/ai/ask` and
  the chat build a graph read-only when the repository has none yet.
- **Path validation.** The analysis path must be an absolute, existing, readable directory.
  TRACE rejects `..` segments, control characters, filesystem roots and Windows UNC/device
  paths (`\\server\share`, `\\?\…`). UNC paths are refused because accessing them can send
  your Windows credentials to a remote host.
- **Optional sandboxing.** Set `TRACE_ALLOWED_ROOTS` to restrict analysis to specific directories.
  The check runs after symlinks are resolved, so a link cannot escape the allowed roots.
- **No escaping the repository.** The scanner never follows symlinks or Windows junctions,
  and opens files with `O_NOFOLLOW`/`O_NONBLOCK` where the OS supports them.
  FIFOs, sockets and devices are skipped.
- **Resource limits.** Files over `TRACE_MAX_FILE_SIZE_BYTES` (default 1 MiB) are not read.
  Each analysis stops after `TRACE_MAX_FILES` entries (default 50,000) and is marked `truncated`.
  At most `TRACE_MAX_GRAPHS` graphs (default 4) are kept in memory. Every graph traversal is
  bounded by validated limits, and parsing and traversals are iterative.
- **Repository isolation.** Each graph belongs to one repository and is selected by its
  `repository_id`. A node from one repository can never be returned for another. Every query runs
  against exactly one graph, and each graph has its own search index and cache. A query whose `path`
  and `repository_id` name different repositories is rejected.
- **Local-only API.** The server binds to `127.0.0.1` by default. Requests must carry a trusted `Host`
  header (`TRACE_ALLOWED_HOSTS`), which blocks DNS-rebinding attacks from web pages in your browser.
  There is no authentication yet, so **do not expose the server on a network.**
- **No file contents in responses or logs.** The API never returns whole files. It returns metadata,
  import specifiers and short source excerpts (signatures, decorators, parameter defaults, base
  classes, call expressions), each capped at 200 characters. Structured logs contain paths, counts,
  reasons and exception types, never source text. `SEARCH_CODE` returns matching lines (each cut to
  300 characters) with at most 10 lines of context, up to `max_results` matches. Query logs record
  the query type and counts, never the query text, which could name a secret. AI logs record counts,
  query types, provider and model, never the question, prompts, evidence or model output.
- **Credentials.** `TRACE_AI_API_KEY` is a secret value in the settings: it is not printed, logged or
  returned. `GET /api/ai/health` reports only where the key comes from (`TRACE_AI_API_KEY` or the SDK's
  default resolution). Provider errors are reported in TRACE's own words.

## 16. Limitations

TRACE reports only what the source states. When it cannot establish a relationship, it says
`unresolved` instead of guessing. That honesty has costs:

- **Calls, references and uses are Python-only.** The other languages get symbols, hierarchy and
  inheritance, but no call graph yet. Impact, paths and orphan detection are correspondingly thinner
  for them, and file-orphan detection covers only Python, JavaScript and TypeScript.
- **Python resolution stops at unknown types.** Calls through instance attributes
  (`self.repo.find()` where `self.repo` was assigned in `__init__`), function return values
  (`get_repo().find()`), parameters without annotations, `getattr`, dynamic dispatch and
  monkey-patching stay `unresolved`. Polymorphic calls resolve to the statically known class, not to
  overrides in subclasses. These gaps shorten paths and impact results: TRACE shows fewer
  connections than exist at runtime, never invented ones.
- **Potential orphans are only potential.** Code reached through frameworks, reflection, entry
  points not on the exclusion list, or from outside the repository can appear unused.
- **Inheritance outside Python and JS/TS is resolved by name**: same file, then imported files, then a
  unique match in the same directory or repository (`inferred`). TRACE does not read build
  configuration (`tsconfig.json` paths, `go.mod`, `composer.json`, include flags, classpaths).
- **Go:** struct embedding and implicit interface satisfaction are not reported.
- **C/C++:** macros are not symbols, and declarations inside `#if` blocks are reported as written.
- **Rust and Swift:** methods in an `impl`/`extension` attach to their type only when the type is
  declared in the same file.
- **Syntax errors:** a Python file that does not parse yields no symbols (`failed`). Tree-sitter
  languages recover and report the symbols outside the broken region (`partial`).
- **IDs** change when a file is moved within the repository, a symbol is renamed, or a same-named
  sibling declared before it is added or removed. The repository ID changes when the repository moves.
- **Graphs are in memory only.** They are lost on restart, and there is no incremental update:
  building again re-analyzes the whole repository. `POST /api/graph` with the full graph can be
  several megabytes for a large repository; use `include_graph: false` and the query endpoints.
- **Phase 1 limits still apply:** imports outside Python are found by comment-aware patterns,
  `.gitignore` is not read, language detection uses file names, extensions and shebangs, and files
  over the size limit are skipped entirely.
- **Queries see what the graph sees.** Every Phase 2 gap above carries into the query engine. Callers
  reached only through instance attributes (`self._analysis.analyze()`) are missing, and paths and
  impact stop at unresolved calls. `FIND_UNRESOLVED` lists those gaps. Outside Python,
  `FIND_CALLERS`/`FIND_CALLEES`/`FIND_REFERENCES` return no calls (a note says so).
- **Target resolution is exact.** A name that matches several nodes equally well is an
  `ambiguous_target` error, not a guess; use the node id, the qualified name or `path::QualifiedName`.
  The best tier wins: a top-level function `main` (exact qualified name) is chosen over a method
  `App.main` (exact name).
- **Ranking is lexical.** Scores come from how the text matches names and paths, not from
  importance, usage or meaning. There is no fuzzy matching (typos find nothing; `target_not_found`
  suggests partial matches).
- **Code search is plain text.** It does not know about comments, strings or scopes, and has no
  regular expressions. It reads files from disk at query time, so it sees their current text: a file
  edited since the graph was built is flagged `changed_since_analysis`, and its line numbers may not
  match the graph's symbols. It is never cached, and each query reads at most 20,000 files / 64 MiB.
- **One shortest path per length.** `FIND_PATH` returns shortest paths only (with `max_results`,
  all of the same length), not longer alternatives.
- **Caches live in memory** with the graph and are lost on restart.
- **AI answers inherit every gap above.** The model only sees what TRACE found: a caller TRACE could
  not resolve is missing from the answer too. Answers explain static structure, not runtime behavior.
- **AI verification is mechanical.** TRACE checks that citations, files, line ranges and backticked
  names exist and that CONFIRMED claims rest on suitable, certain evidence. It cannot check that a
  claim's wording matches its evidence: a model can cite real evidence for a wrong conclusion. Names
  outside backticks are not checked, and the relationship, impact and runtime rules match words, so
  they can miss unusual phrasings or flag harmless ones.
- **One question, one answer.** There is no conversation memory or follow-up context, and no
  streaming. The planner sees counts, not the code, so a vague question can plan poorly; the reasoning
  rounds can recover only within their limit.
- **Redaction is pattern-based.** A secret in an unusual shape can reach the provider. Do not point a
  real provider at code whose secrets must never leave your machine.
- **Model behavior varies.** Answers depend on the model; the same question can be answered
  differently. The `mock` provider is deterministic but does not reason.
- **The mock provider is not a model.** With `TRACE_AI_PROVIDER=mock`, planning picks query types from
  keywords and answers list evidence. In the self-chat, "Where is the repository analysis endpoint?"
  led it to a helper named `endpoint` rather than the `/api/analyze` route; the follow-ups then stayed
  correctly on that subject. Real-provider answers were not tested in Phase 6.
- **Chat memory is in-process and per conversation.** Conversations are lost on restart, there are
  at most `TRACE_CHAT_MAX_CONVERSATIONS` of them (least recently used dropped), and nothing is shared
  between users or conversations. There is no authentication: anyone who can reach the API and knows a
  conversation id can read it (keep the server local).
- **Reference resolution is pattern-based English.** It understands the forms listed in section 10;
  other phrasings ("the thing we discussed", "it" used for something other than the last subject)
  are left to the model, which sees the conversation but whose reading TRACE cannot check. A plural
  reference expands to at most 10 entities. The subject rule is deterministic, not semantic: after
  "What does this file import?", "it" means the file.
- **Ambiguity checks cover relationship questions about explicit names.** "Where is save defined?"
  lists every match instead of asking. Names the model chooses itself are resolved by Phase 4 as
  before (an ambiguous one fails and its candidates become evidence).
- **The workspace remembers conversations per browser.** The backend cannot list conversations, so
  the workspace keeps the ids it created in browser storage. Another browser, or clearing site data,
  starts with an empty list (open a conversation by its `#/ai/conv_…` link to bring it back). A
  conversation that the backend dropped is marked expired when it is opened, not before.
- **The architecture map draws functions and methods only around the selection.** The whole graph is
  loaded once per analysis with `GET /api/graph/document` (variables excluded); on large repositories
  functions and methods appear around the selection and for search matches, and edges fade as their
  number grows.
- **The source viewer reads 400 lines per request**, cut to 300 characters per line as in AI excerpts.
  Syntax highlighting is lexical and approximate (a window that starts inside a block comment or
  docstring is colored as code). Files changed after the analysis are flagged, not re-analyzed.
- **Workspace verification used the mock provider** (and no paid calls): answers in screenshots list
  evidence rather than reason. The workspace is tested in Chromium-based browsers; it targets current
  evergreen browsers and the desktop first.
- **No embeddings, vector search, authentication, Git integration, code changes or autonomous
  agents.** Those are outside Phase 7.

## 17. Running the tests

```bash
cd backend
pip install -r requirements-dev.txt
python -m pytest
```

1051 tests run (and 3 opt-in tests are skipped):
- **218 Phase 1 tests.** Three assertions were updated for the Phase 2 response (the `symbols` key,
  symbol edges in `relationships`, schema version 2.0). The two "only these endpoints exist" guards
  were updated for Phase 3, Phase 4, Phase 5, Phase 6, Phase 7 and the Claude Design integration.
- **126 Phase 2 tests:** symbols in all thirteen languages, hierarchy, calls, inheritance, references
  and uses, locations, deterministic IDs, metrics, malformed input, read-only guarantees.
- **106 Phase 3 tests:** graph creation, deterministic IDs, duplicate prevention, indexes, every
  query, path finding, impact, cycles, potential orphans, statistics, serialization, the graph API,
  traversal limits, repository isolation, security (no execution, no mutation), and performance on a
  synthetic 20,000-node graph and a 300-module repository.
- **140 Phase 4 tests:** symbol search (exact, qualified, partial, case-insensitive, prefix, ranking,
  no results), file search (path, name, suffix, stem, partial, directory, language, extension),
  filters and their composition, callers and callees (resolved, external, unresolved, recursion),
  dependencies and dependents (multi-hop), inheritance (nested, cycles), target resolution
  (ambiguous, not found, wrong kind), paths (direct, multi-hop, none, cycles, limits, several
  shortest), impact (direct, indirect, members, limits), cycles, orphans, unresolved relationships,
  code search (text, phrase, case, whole words, context, filters, limits, changed, deleted and
  symlinked files), query validation, every API endpoint, repository isolation, caching, the graph
  lifecycle, no execution or modification, and performance on a 20,500-node graph and a 200-module
  repository.
- **283 Phase 5 tests**, all with `MockLLMProvider` (no network, no key, no cost):
  - `test_ai_providers.py` (48): configuration and validation, missing provider, the Anthropic provider
    through a fake SDK client (request parameters per model, refusals, cut-off output, usage, every SDK
    error translated, health checks), the mock provider, no tools in any request.
  - `test_ai_planning.py` (100): the allowlist, valid operations, forbidden operations (shell, Python,
    files, network, packages…), excessive limits, malformed arguments, foreign node ids, absolute and
    `..` paths, and planning for symbol, caller, dependency, path, impact and empty questions.
  - `test_ai_evidence_context.py` (43): evidence provenance and confidence, deduplication, unresolved,
    path, impact, code and statistics evidence, context selection and every context limit, excerpt
    bounds, tag neutralization, and secret redaction (patterns, false positives, keys across lines,
    long lines, the question, credential files).
  - `test_ai_reasoning.py` (38): confirmed, inferred and insufficient answers, multiple operations,
    bounded rounds, duplicates, per-round limits, invalid plans, malformed output, provider failures,
    and hallucination control (nonexistent files and symbols, fabricated lines, unknown evidence ids,
    runtime claims, missing relationships, uncertain bindings, impact, unknown statuses).
  - `test_ai_security.py` (16): malicious comments, string literals, docstrings and README, static
    system prompts, random block boundaries, a hijacked model, no code execution, no file changes, no
    processes or network, a source scan of `app/ai`, no secrets in logs or responses, repository isolation.
  - `test_ai_api.py` (38): both endpoints, offline mode, end-to-end questions with citation checks,
    graph reuse, validation, invalid paths, and every provider error as an HTTP response.
- **12 tests added to the Phase 5 files in Phase 6**: code snippets in answers are kept only when
  verbatim from the source excerpts, and bounded in lines, characters and files
  (`test_ai_reasoning.py`, 9); `path::Name` lookups (`test_ai_planning.py`, 3).
- **147 Phase 6 tests**, all with `MockLLMProvider` (real-provider testing is intentionally skipped):
  - `test_chat_store_models.py` (28): chat settings, request validation (no `role`, no SYSTEM messages,
    blank, too long), conversation ids, the bounded store (LRU, message and turn limits, clear, copies).
  - `test_chat_resolution.py` (36): every reference form, possessives, explicit names and code that
    are not references, typed and group references, the subject's file, nothing to refer to, both
    ends of a path, ambiguous names and files through Phase 4, and choosing a candidate.
  - `test_chat_context.py` (10): no context for a first question, message, budget and entity limits,
    priority order, citations and code removed from earlier answers, older turns only when needed,
    the delimited, redacted, neutralized block, and earlier evidence ids not citable.
  - `test_chat_conversation.py` (15): the spec's multi-turn conversation, entity continuity,
    clarifications without a model call, citations from evidence, fabrication and snippet checks,
    failed turns that keep the question and invent nothing, one message at a time, limits, clear and
    delete, `POST /api/chat`, and a graph that leaves memory and is rebuilt.
  - `test_chat_api.py` (26): every endpoint, validation, unknown repositories and conversations,
    clarifications over HTTP, no-provider mode, provider errors, isolation between repositories, OpenAPI.
  - `test_chat_security.py` (17): a source scan of `app/chat`, no execution (Python, shell, PowerShell,
    CMD, npm scripts) or file changes during a chat, injected comments, strings, source files, README
    and documentation, an answer echoing injection, a hostile user message, Markdown/HTML
    sanitization, and secrets kept out of prompts and logs.
  - `test_chat_staleness.py` (7): re-analysis detected and reported, moved entities relocated, removed
    entities not reused, earlier answers marked for the model, pending clarifications dropped.
  - `test_chat_behavior.py` (8): query failures, the insufficient-evidence sentence, redacted history,
    unanswered questions kept and marked, delete/clear while busy, the specification's limit names,
    "show me the relevant source locations", and an 8-message conversation on a synthetic
    150-module repository without a graph rebuild.
- **16 Phase 7 tests**:
  - `test_source_api.py` (14): numbered lines of an analyzed file, ranges past the end, the line limit,
    secret redaction, credential files withheld, only files of the analysis (missing, `..`, absolute,
    directory paths), errors, a file removed after the analysis, and no writes.
  - `test_symbols_javascript.py` (1): a large TypeScript file analyzed in a subprocess (the tree-sitter
    0.26.0 crash).
  - `test_chat_resolution.py` (1): a chosen `path::Name` target is checked as one name.
- **3 Claude Design integration tests** (`test_graph_api.py`): `GET /api/graph/document` returns the
  stored graph, filters node types, and reports its errors.
- **Opt-in real-provider tests** (`test_ai_integration.py`, 3 tests) run only with
  `TRACE_AI_INTEGRATION=1` and make billed calls with your `TRACE_AI_*` configuration:
  `TRACE_AI_INTEGRATION=1 python -m pytest tests/test_ai_integration.py -v`.

The suite builds temporary repositories under pytest's `tmp_path`. It never reads your real projects.

The workspace's unit tests cover its Markdown renderer (untrusted HTML, link schemes, images,
citations, code, lists, tables; 15 tests) and its repository model, model helpers, graph layouts and
fuzzy matching (14 tests):

```bash
cd frontend
npm test              # 29 tests (Vitest)
npm run build         # strict type-check + production build
```

The workspace itself was verified end to end in headless Chrome against the real backend (mock
provider): repository selection, overview, new conversation, answer with citations, evidence panel,
source viewer, follow-up, clarification, conversation switching, repository isolation, explorer,
graph, queries, settings, narrow layout, the production build under its Content Security Policy, and
the offline, AI-not-configured, repository-not-loaded and expired-conversation states.
