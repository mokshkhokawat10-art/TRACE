<div align="center">

<a href="#overview"><img src="assets/trace-banner.png" alt="TRACE, AI Codebase Detective. See the code. Understand the system. Shown beside the TRACE Overview screen." width="100%"></a>

<br>
<br>

<b>SEE THE CODE. UNDERSTAND THE SYSTEM.</b>

<p>TRACE parses every source file, resolves symbols and links imports, calls and inheritance<br>into one navigable graph — then lets you question it.</p>

<p><sub>its a database and codebase detection platform providing easy workflow and enhanced understanding over data</sub></p>

<img src="https://img.shields.io/badge/runs-locally-35D9FF?style=flat-square&labelColor=0B1220" alt="Runs locally">
<img src="https://img.shields.io/badge/UI-127.0.0.1%3A5173-8AEAFF?style=flat-square&labelColor=0B1220" alt="UI at 127.0.0.1:5173">
<img src="https://img.shields.io/badge/API-127.0.0.1%3A8000-8AEAFF?style=flat-square&labelColor=0B1220" alt="API at 127.0.0.1:8000">
<img src="https://img.shields.io/badge/AI%20provider-Anthropic%20or%20mock-8B7CFF?style=flat-square&labelColor=0B1220" alt="AI provider: Anthropic or the offline mock">
<br>
<img src="https://img.shields.io/badge/backend-Python%203.11%2B%20%C2%B7%20FastAPI-3B4560?style=flat-square&labelColor=0B1220" alt="Backend: Python 3.11+ and FastAPI">
<img src="https://img.shields.io/badge/frontend-React%2019%20%C2%B7%20TypeScript%20%C2%B7%20Vite-3B4560?style=flat-square&labelColor=0B1220" alt="Frontend: React 19, TypeScript and Vite">
<img src="https://img.shields.io/badge/parsing-ast%20%2B%20tree--sitter-3B4560?style=flat-square&labelColor=0B1220" alt="Parsing: Python ast and tree-sitter">

<br>
<br>

<a href="#features"><img src="assets/nav/features.svg" alt="Features" height="40"></a>&nbsp;
<a href="#architecture"><img src="assets/nav/architecture.svg" alt="Architecture" height="40"></a>&nbsp;
<a href="#getting-started"><img src="assets/nav/installation.svg" alt="Installation" height="40"></a>&nbsp;
<a href="#screenshots"><img src="assets/nav/screenshots.svg" alt="Screenshots" height="40"></a>

</div>

<br>

> [!NOTE]
> **Full documentation.** This page is the overview and quick start. Every endpoint, query type, setting, the security model, limitations and tests are documented in the [technical reference](docs/technical-reference.md).

## Contents

| Start | Understand | Run | Project |
|:--|:--|:--|:--|
| [Overview](#overview) | [Architecture](#architecture) | [Getting Started](#getting-started) | [Limitations](#limitations) |
| [Features](#features) | [Technical deep dive](#technical-deep-dive) | [Configuration](#configuration) | [Roadmap](#roadmap) |
| [Screenshots](#screenshots) | [Technology Stack](#technology-stack) | [Testing](#testing) | [Contributing](#contributing) |
| [Live demonstration](#live-demonstration) | [Project Structure](#project-structure) | [Troubleshooting](#getting-started) | [License](#license) |

<br>

## Overview

TRACE works on code that lives on your machine. Give it the path to a repository on disk and it indexes the code and links how the pieces depend on each other. You can then explore the result as architecture, symbols, dependencies and source, or ask questions and get answers that cite the code.

| `01` &nbsp;Index & parse | `02` &nbsp;Link relationships | `03` &nbsp;Investigate |
|:--|:--|:--|
| Files, modules and symbols | Imports, calls, inheritance | Explore and ask with citations |

<sub>This is how TRACE describes its own workflow on the Overview screen.</sub>

**TRACE never executes the code it analyzes.** It reads and parses source text. It doesn't run, import, compile or build anything from the repository, and it never writes to it. AI is optional: without a provider, everything except AI Investigation works.

### Live demonstration

TRACE has **no public deployment**. When it runs locally, the UI is at **`http://127.0.0.1:5173/`** and its server forwards API calls to the backend at **`http://127.0.0.1:8000`**. Both addresses work only on the machine running TRACE. The [screenshots](#screenshots) show it running against a real repository.

<br>

## Features

The sidebar organizes TRACE into four areas:

| Workspace | Analyze | Investigate | System |
|:--|:--|:--|:--|
| Overview · Repositories · Source | Architecture · Symbols · Dependencies · Queries | AI Investigation | Analysis History · Settings |

**Status legend**<br>
<img src="https://img.shields.io/badge/status-shown%20in%20running%20app-35D9FF?style=flat-square&labelColor=0B1220" alt="Shown in running app"> visible in the screenshots of the running app.<br>
<img src="https://img.shields.io/badge/status-checked%20against%20source-8B7CFF?style=flat-square&labelColor=0B1220" alt="Checked against source"> behaviour checked against the frontend and backend source; no screenshot.

<details>
<summary><b>Repository Analysis</b> — point TRACE at a path on disk and analyze it</summary>

<br>

<img src="https://img.shields.io/badge/status-shown%20in%20running%20app-35D9FF?style=flat-square&labelColor=0B1220" alt="Shown in running app">

**What it supports**
- The Overview screen has a **Repository path** field that takes the absolute path of a directory on the backend's machine, Windows (`C:\Projects\app`) or POSIX (`/Users/you/code/project`), plus an **Analyze** action.
- Analysis is one read-only request (`POST /api/graph`). The header shows the elapsed time; **Cancel** stops waiting, but the backend may still finish.
- The header shows the repository state. Before analysis it reads `No repository open`, and the repository switcher reads `No repository · Open a repository`.
- **Repositories** lists every repository you opened with its state (*Ready*, *Not loaded*, *Unavailable*, *Analyzing*) and the open repository's file inventory: language, lines, size, symbols and parse status.
- **Analysis History** records each run: status, timings, counts, warnings or the error, with *Run again* and *Copy error*.

**Languages**
- Symbols and inheritance for 13 languages: Python (standard `ast` module), and JavaScript, TypeScript, Java, Kotlin, C, C++, C#, Go, Rust, PHP, Ruby and Swift (tree-sitter grammars).
- Calls, references and uses are linked for **Python only**.
- Imports are also extracted from Vue, Svelte, Objective-C, Scala, Shell, HTML and CSS/SCSS/Sass/Less files. Other files are indexed without symbols.

**Persistence and limits**
- Graphs live in the backend's memory, at most 4 at once (`TRACE_MAX_GRAPHS`). After a backend restart a repository shows **Not loaded** with *Analyze again*.
- Analysis History and the repository list are kept in the browser's local storage (the last 60 runs).
- Files over 1 MiB are skipped (`TRACE_MAX_FILE_SIZE_BYTES`), and an analysis stops after 50,000 file entries (`TRACE_MAX_FILES`) and is marked truncated.
- Version-control folders, dependencies, virtual environments, build output and caches are ignored by default. `.gitignore` is not read.

<a href="assets/screenshots/analysis.png"><img src="assets/screenshots/analysis.png" alt="TRACE Overview right after analyzing Flask, with the repository's counts, architecture map and most connected symbols" width="100%"></a>

→ [How indexing works](#technical-deep-dive) · [Analysis workflow diagram](#2--repository-analysis-workflow)

</details>

<details>
<summary><b>Source Explorer</b> — read the files TRACE has indexed</summary>

<br>

<img src="https://img.shields.io/badge/status-shown%20in%20running%20app-35D9FF?style=flat-square&labelColor=0B1220" alt="Shown in running app">

**What it supports**
- A file explorer of the analysis, tabs, and a read-only code view with line numbers, syntax highlighting and find in file (<kbd>Ctrl</kbd>/<kbd>⌘</kbd> <kbd>F</kbd>).
- Names that resolve to a symbol of the analysis are underlined; click one to jump to it. The file's outline and the selected symbol's signature and relationships sit beside the code.
- Citations in AI Investigation open here with **Open in Source**.
- Text comes from `GET /api/source` in 400-line pages: redacted, analyzed files only, and credential files are withheld.

<a href="assets/screenshots/source-explorer.png"><img src="assets/screenshots/source-explorer.png" alt="Source explorer showing src/flask/app.py with Flask.dispatch_request highlighted, the file tree on the left and the outline on the right" width="100%"></a>

</details>

<details>
<summary><b>Code Structure &amp; Symbols</b> — the symbols resolved during indexing</summary>

<br>

<img src="https://img.shields.io/badge/status-checked%20against%20source-8B7CFF?style=flat-square&labelColor=0B1220" alt="Checked against source">

**What it supports**
- The backend extracts modules, classes, structs, interfaces, enums, types, functions and async functions, methods and async methods, properties, variables and constants, with exact source locations.
- **Symbols** lists every class, function and method, with fuzzy search (letters in order), a kind filter (all, class, function, method), sorting by references, and a source preview. The list stays fast with thousands of symbols.
- Variables aren't loaded into the workspace; Queries and AI Investigation still reach them.

</details>

<details>
<summary><b>Architecture Explorer</b> — the code graph as a visual map</summary>

<br>

<img src="https://img.shields.io/badge/status-shown%20in%20running%20app-35D9FF?style=flat-square&labelColor=0B1220" alt="Shown in running app">

**What it supports**
- The whole graph, grouped in directory clusters: modules, classes, functions, methods and external packages, plus unresolved imports (hidden by default).
- Relationship filters: imports, calls, inherits and contains (on by default), references (off).
- Search, scroll to zoom, drag to pan, fit, and a minimap. Double-click a node to open its source.
- The inspector shows the selection's signature, incoming and outgoing counts and every relationship by type, with *Source*, *Impact* and *Ask*. The selection is kept in the URL (`#/arch?sel=<node id>`).
- On large repositories, functions and methods are drawn only around the selection and for search matches (see [Limitations](#limitations)).

<a href="assets/screenshots/architecture.png"><img src="assets/screenshots/architecture.png" alt="Architecture Explorer with src/flask/sessions.py selected, its session classes labelled around it and the inspector listing its imports and importers" width="100%"></a>

</details>

<details>
<summary><b>Dependency Investigation</b> — who imports what</summary>

<br>

<img src="https://img.shields.io/badge/status-checked%20against%20source-8B7CFF?style=flat-square&labelColor=0B1220" alt="Checked against source">

**What it supports**
- Modules in rows by import depth. Cycles share a row; external packages and unresolved imports come last and can be hidden, as can test modules.
- Direction (dependencies, dependents or both) and depth (direct or transitive).
- The selection's impact: every dependent and dependency with its depth, and how many test modules a change reaches. The *Contained*, *Moderate* and *High* labels are display thresholds (0–2, 3–5, 6+ dependents), not a TRACE score.

</details>

<details>
<summary><b>Query Engine</b> — structured questions against the graph</summary>

<br>

<img src="https://img.shields.io/badge/status-shown%20in%20running%20app-35D9FF?style=flat-square&labelColor=0B1220" alt="Shown in running app">

**What it supports**
- A console for `POST /api/query` with all 22 deterministic query types: `FIND_SYMBOL`, `FIND_FILE`, `FIND_CLASS`, `FIND_FUNCTION`, `FIND_METHOD`, `FIND_REFERENCES`, `FIND_CALLERS`, `FIND_CALLEES`, `FIND_DEPENDENCIES`, `FIND_DEPENDENTS`, `FIND_CHILDREN`, `FIND_PARENTS`, `FIND_SUBCLASSES`, `FIND_BASE_CLASSES`, `FIND_PATH`, `FIND_IMPACT`, `FIND_CYCLES`, `FIND_ORPHANS`, `FIND_UNRESOLVED`, `SEARCH_CODE`, `SEARCH_FILES` and `SEARCH_SYMBOLS`.
- Filters and options, the request JSON, and results grouped by kind with *Open in Source* and *Reveal in Architecture*. Every result says why it matched.
- An ambiguous target is listed as candidates to re-run with, never guessed.
- Queries don't use the AI provider.

<a href="assets/screenshots/queries.png"><img src="assets/screenshots/queries.png" alt="Query console running FIND_CALLERS on Flask.ensure_sync, listing 12 confirmed callers with their call sites" width="100%"></a>

</details>

<details>
<summary><b>AI Investigation &amp; Source Evidence</b> — ask questions, get cited answers</summary>

<br>

<img src="https://img.shields.io/badge/status-shown%20in%20running%20app-35D9FF?style=flat-square&labelColor=0B1220" alt="Shown in running app">

**What it supports**
- Multi-turn investigations of the open repository. Follow-ups such as *"What calls it?"* are resolved by the backend from earlier evidence; an ambiguous name is asked back instead of guessed.
- The model gets no tools. It plans read-only TRACE queries from an allowlist, TRACE runs them, and the model answers only from the evidence they return.
- Citations appear as numbered chips (`[E1]`); the cited source shows as cards with the lines marked and **Open in Source**.
- TRACE verifies each answer: citations, files, line numbers and names must exist, every claim is labelled CONFIRMED, INFERRED or UNKNOWN, and confidence is HIGH, MEDIUM, LOW or INSUFFICIENT_EVIDENCE.
- The context panel shows the evidence list, the claim-by-claim verification and the entities the answer refers to.
- A header badge names the provider; with the mock it reads **MOCK PROVIDER**. The mock picks queries from keywords and lists evidence; it doesn't reason.

<a href="assets/screenshots/ai-investigation.png"><img src="assets/screenshots/ai-investigation.png" alt="AI Investigation answering what calls Flask.dispatch_request, with three numbered citations, claim verification and the MOCK PROVIDER badge" width="100%"></a>

<sub><b>MOCK PROVIDER</b>: captured with the offline mock provider, so the answer lists TRACE's evidence rather than reasoning about it.</sub>

</details>

<details>
<summary><b>Command Search</b> — <kbd>Ctrl</kbd> <kbd>K</kbd></summary>

<br>

<img src="https://img.shields.io/badge/status-shown%20in%20running%20app-35D9FF?style=flat-square&labelColor=0B1220" alt="Shown in running app">

The header has a global search field labelled *"Search files, symbols, commands"*, bound to <kbd>Ctrl</kbd>/<kbd>⌘</kbd> <kbd>K</kbd>. It finds screens, actions, files and symbols of the analysis, and text in the source once you type 3 or more characters. <kbd>?</kbd> lists every keyboard shortcut.

</details>

<details>
<summary><b>Backend &amp; AI Status</b> — always know what TRACE is connected to</summary>

<br>

<img src="https://img.shields.io/badge/status-shown%20in%20running%20app-35D9FF?style=flat-square&labelColor=0B1220" alt="Shown in running app">

The sidebar's **Backend** panel shows the backend address (`127.0.0.1:8000`), whether it's reachable, and the AI status (ready, not configured, unavailable or unknown). The UI checks every 30 seconds while the backend is online and every 15 seconds while it's offline, pauses while the tab is hidden, and checks again when the window regains focus. If the backend can't be reached, the panel shows **Offline · not reachable** and a *"TRACE backend is offline"* notification appears.

</details>

<br>

## Screenshots

Every image is a capture of the running app. Click one to open it at full size.

<table>
  <tr>
    <td width="50%" valign="top">
      <a href="assets/screenshots/overview.png"><img src="assets/screenshots/overview.png" alt="TRACE Overview screen with the repository path field, the Analyze button and the backend shown online"></a>
      <br><b>Main dashboard: Overview</b><br>
      <sub>Entry point: repository path, Analyze, and the three-stage workflow. No repository open; the sidebar shows the backend online.</sub>
    </td>
    <td width="50%" valign="top">
      <a href="assets/screenshots/analysis.png"><img src="assets/screenshots/analysis.png" alt="TRACE Overview after analyzing Flask: file, function, class, symbol and relationship counts, the architecture map and the most connected symbols"></a>
      <br><b>Repository analysis</b><br>
      <sub>Right after <b>Analyze</b> on Flask: 109 source files, 1,882 symbols and 7,608 relationships, analyzed in 1.4 s.</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <a href="assets/screenshots/architecture.png"><img src="assets/screenshots/architecture.png" alt="Architecture Explorer with src/flask/sessions.py selected, its session classes labelled around it and the inspector listing its imports and importers"></a>
      <br><b>Architecture graph</b><br>
      <sub><code>src/flask/sessions.py</code> selected: its classes, what it imports and what imports it, with the inspector.</sub>
    </td>
    <td width="50%" valign="top">
      <a href="assets/screenshots/source-explorer.png"><img src="assets/screenshots/source-explorer.png" alt="Source explorer showing src/flask/app.py with Flask.dispatch_request highlighted, the file tree on the left and the outline on the right"></a>
      <br><b>Source explorer</b><br>
      <sub><code>src/flask/app.py</code> with <code>Flask.dispatch_request</code> selected in the outline.</sub>
    </td>
  </tr>
  <tr>
    <td width="50%" valign="top">
      <a href="assets/screenshots/queries.png"><img src="assets/screenshots/queries.png" alt="Query console running FIND_CALLERS on Flask.ensure_sync, listing 12 confirmed callers with their call sites"></a>
      <br><b>Query interface</b><br>
      <sub><code>FIND_CALLERS Flask.ensure_sync</code>: 12 confirmed callers, each with its call site. No AI involved.</sub>
    </td>
    <td width="50%" valign="top">
      <a href="assets/screenshots/ai-investigation.png"><img src="assets/screenshots/ai-investigation.png" alt="AI Investigation answering what calls Flask.dispatch_request, with three numbered citations, claim verification and the MOCK PROVIDER badge"></a>
      <br><b>AI investigation · MOCK PROVIDER</b><br>
      <sub>Captured with the offline <b>MOCK PROVIDER</b>, which lists TRACE's evidence instead of reasoning: an answer with three citations, each claim CONFIRMED.</sub>
    </td>
  </tr>
</table>

<sub>Captured on 2026-10-12 from the running app at 1920×1080, analyzing <a href="https://github.com/pallets/flask">Flask</a> (BSD-3-Clause, commit <code>d086db8</code>) from <code>C:\Projects\flask</code>.</sub>

<br>

## Architecture

<a href="assets/architecture-overview.svg"><img src="assets/architecture-overview.svg" alt="TRACE architecture: browser UI talks to the backend, which reads the local repository, builds the code graph, and calls the AI provider" width="100%"></a>

<sub>The backend is a FastAPI application in <code>backend/app</code>: <code>analyzers</code> (scanning, parsing, linking), <code>graph</code> (the in-memory knowledge graph), <code>query</code> (the deterministic query engine), <code>ai</code> (reasoning over query results) and <code>chat</code> (conversations). The UI is a React app in <code>frontend/src</code>.</sub>

#### 1 · High-level application architecture

```mermaid
%%{init: {"theme":"base","themeVariables":{"primaryColor":"#0B1220","primaryTextColor":"#F2F5FA","primaryBorderColor":"#35D9FF","lineColor":"#8B7CFF","secondaryColor":"#0B1220","tertiaryColor":"#0B1220","clusterBkg":"#070A12","clusterBorder":"#2A3550","titleColor":"#8AEAFF","edgeLabelBackground":"#0B1220","fontFamily":"ui-monospace, SFMono-Regular, Menlo, monospace","fontSize":"14px"}}}%%
flowchart LR
  dev(["Developer"])
  subgraph machine["Your machine"]
    ui["TRACE UI · React + Vite<br/>127.0.0.1:5173"]
    api["TRACE backend · FastAPI<br/>127.0.0.1:8000"]
    repo[("Local repository<br/>read-only")]
    mem[("In-memory graphs<br/>and conversations")]
  end
  ai{{"AI provider<br/>Anthropic, or the offline mock"}}
  dev --> ui
  ui -- "/api: analyze · query · source · chat" --> api
  api -. "health · AI status" .-> ui
  api -- "reads source" --> repo
  api --- mem
  api -- "question + redacted evidence" --> ai
  ai -. "query plan · answer" .-> api
```

<details>
<summary><b>Explain this diagram</b></summary>

<br>

- **TRACE UI** runs in the browser at `127.0.0.1:5173` with hash-based routes (for example `#/overview`). It only calls same-origin `/api/...` paths; the Vite dev and preview servers forward them to the backend (`VITE_TRACE_API_URL`), so the backend needs no CORS rules.
- **TRACE backend** listens on `127.0.0.1:8000` and accepts only trusted `Host` headers (`localhost`, `127.0.0.1`), which blocks DNS rebinding. The UI polls its health and AI status for the sidebar's Backend panel.
- **Local repository**: TRACE analyzes a path on disk; it doesn't clone a remote. It reads files read-only and never executes them.
- **In-memory state**: graphs and conversations live in the backend process and are lost when it stops.
- **AI provider**: configured on the backend only (`TRACE_AI_PROVIDER`). The mock runs inside the backend and sends nothing anywhere. See [Configuration](#configuration).

</details>

#### 2 · Repository analysis workflow

```mermaid
%%{init: {"theme":"base","themeVariables":{"primaryColor":"#0B1220","primaryTextColor":"#F2F5FA","primaryBorderColor":"#35D9FF","lineColor":"#35D9FF","secondaryColor":"#0B1220","tertiaryColor":"#0B1220","edgeLabelBackground":"#0B1220","fontFamily":"ui-monospace, SFMono-Regular, Menlo, monospace","fontSize":"14px"}}}%%
flowchart TD
  path["Repository path<br/>Windows or POSIX"] --> analyze(["Analyze"])
  analyze --> check["Path check<br/>absolute · no .. · no UNC · allowed roots"]
  check --> index["01 · Index & parse<br/>files · modules · symbols"]
  index --> link["02 · Link relationships<br/>imports · calls · inheritance"]
  link --> codegraph[("Code graph<br/>in memory")]
  codegraph --> arch["Architecture"]
  codegraph --> sym["Symbols"]
  codegraph --> deps["Dependencies"]
  codegraph --> src["Source"]
  codegraph --> q["Queries"]
  analyze -.-> hist["Analysis History<br/>browser storage"]
  classDef stored stroke:#8B7CFF,stroke-dasharray:4 4;
  class hist stored
```

<details>
<summary><b>Explain this diagram</b></summary>

<br>

1. You enter a path on the Overview screen and press **Analyze**. The UI sends `POST /api/graph`.
2. The backend checks the path: absolute, existing, no `..`, no filesystem root, no UNC or device path, and inside `TRACE_ALLOWED_ROOTS` when that's set.
3. **Index & parse** walks the repository without following links, skips ignored and binary files, and reads each file once: language, lines, imports and symbols.
4. **Link relationships** resolves imports to files and names to symbols across files: imports, calls, inheritance, implementation, references and uses.
5. The resulting **code graph** is kept in memory and feeds every Analyze view.
6. Each run is recorded in **Analysis History**, which lives in the browser (dashed edge), not on the backend.

</details>

#### 3 · AI investigation and evidence retrieval

```mermaid
%%{init: {"theme":"base","themeVariables":{"primaryColor":"#0B1220","primaryTextColor":"#F2F5FA","primaryBorderColor":"#35D9FF","lineColor":"#8B7CFF","actorBkg":"#0B1220","actorBorder":"#35D9FF","actorTextColor":"#F2F5FA","signalColor":"#8B7CFF","signalTextColor":"#8B7CFF","noteBkgColor":"#17142E","noteTextColor":"#F2F5FA","noteBorderColor":"#8B7CFF","fontFamily":"ui-monospace, SFMono-Regular, Menlo, monospace","fontSize":"14px"}}}%%
sequenceDiagram
  actor Dev as Developer
  participant UI as TRACE UI
  participant API as TRACE backend
  participant G as Code graph
  participant AI as AI provider
  Dev->>UI: Ask a question in AI Investigation
  UI->>API: Question + conversation
  API->>API: Resolve follow-ups like "it"
  API->>AI: Question + repository counts (no code)
  AI-->>API: Plan of allowlisted read-only queries
  API->>G: Run the queries
  G-->>API: Evidence items E1, E2, ...
  Note over API,AI: Up to 3 query rounds, 8 queries each
  API->>AI: Question + redacted evidence and excerpts
  AI-->>API: Answer citing evidence ids
  API->>API: Verify citations, files, lines, claims
  API-->>UI: Answer + evidence + verification
  UI-->>Dev: Cited answer, linked to Source
```

<details>
<summary><b>Explain this diagram</b></summary>

<br>

The model never sees the repository directly. It first gets the question and a few repository-wide counts, and replies with a plan of read-only TRACE queries. TRACE validates each one against an allowlist and its limits, runs it on the code graph, and turns the results into numbered evidence items with bounded, redacted source excerpts. The model then answers from that evidence, citing evidence ids, or asks for another round. TRACE checks the answer before returning it: unknown citations, files, lines or names are flagged, and claims without suitable evidence are downgraded.

</details>

### Technical deep dive

Each entry gives what a stage does, what it takes in and what it produces, with the backend package that implements it. The [technical reference](docs/technical-reference.md) covers each stage in full.

<details>
<summary><b>Repository scanning &amp; parsing</b> (stage 01)</summary>

<br>

| | |
|:--|:--|
| **Does** | Walks the repository and parses every source file. |
| **Input** | A repository path on disk, from the Overview screen. |
| **Output** | Files, modules and symbols, with languages, line counts, imports and exact source locations. |
| **Talks to** | Feeds relationship linking. Its results appear in Source, Symbols and command search. |
| **Implementation** | `backend/app/analyzers`. Python with the standard `ast` module; 12 other languages with prebuilt tree-sitter grammars, which only build syntax trees. Each file is read once. Links, junctions, FIFOs, devices and binary files are skipped, as are default-ignored folders (VCS, dependencies, virtual environments, build output, caches) and `TRACE_EXTRA_IGNORED_*` patterns. A file that can't be parsed is marked `partial` or `failed` and never stops the analysis. |

</details>

<details>
<summary><b>Symbol resolution &amp; relationship linking</b> (stage 02)</summary>

<br>

| | |
|:--|:--|
| **Does** | Resolves symbols and links them across files. |
| **Input** | Files, modules and symbols from stage 01. |
| **Output** | Import, call and inheritance relationships in one navigable graph. |
| **Talks to** | Architecture, Dependencies and Queries read from the graph. |
| **Implementation** | `backend/app/analyzers/resolution` and `linking`, then `backend/app/graph`. Imports resolve per language. Python names follow Python's scoping and import rules (`self`, `super()`, re-exports, annotated and constructed types). What can't be resolved stays `unresolved` or `external` instead of being guessed. The graph is immutable, indexed and kept in an in-memory store (least recently used dropped). |

</details>

<details>
<summary><b>Query processing</b></summary>

<br>

| | |
|:--|:--|
| **Does** | Answers structured questions about the graph from the Queries view. |
| **Input** | A query type, a target (name, qualified name, `path::Name` or node id), filters and limits. |
| **Output** | Matches with the reason each one matched, or an `ambiguous_target` error listing the candidates. |
| **Implementation** | `backend/app/query`. Deterministic: exact lookups, ranked lexical search, bounded traversals, shortest paths, impact, cycles, orphans and plain-text code search. Results are cached per graph, except code search, which always reads the current files. |

</details>

<details>
<summary><b>AI context retrieval &amp; source citations</b> (stage 03)</summary>

<br>

| | |
|:--|:--|
| **Does** | Answers natural-language questions with citations into the code. |
| **Input** | A question plus the open repository's graph and source. |
| **Output** | An answer with evidence citations, labelled claims, a confidence level and limitations. |
| **Talks to** | The configured AI provider (Anthropic or the mock), and Source for citations. |
| **Implementation** | `backend/app/ai` and `backend/app/chat`. Retrieval is the query engine: the model plans allowlisted queries, at most 8 per round and 3 rounds per question. Context is bounded to 60,000 characters, 60 evidence items, 25 files and 400 source lines per model call (all configurable). Citations are evidence ids (`[E1]`) that point to files and line ranges. |

</details>

<details>
<summary><b>Security restrictions</b></summary>

<br>

- **Local only.** Both servers bind to `127.0.0.1`. The backend accepts only trusted `Host` headers. There's no authentication, so don't expose it on a network.
- **No CORS.** The browser talks to its own origin, and the Vite server forwards `/api`.
- **Paths.** The repository path must be absolute and readable, with no `..`, no filesystem root and no UNC path (UNC can be enabled with `TRACE_ALLOW_UNC_PATHS`). `TRACE_ALLOWED_ROOTS` restricts analysis to chosen directories, checked after links are resolved.
- **Source access.** The API never returns whole files: source is served in bounded, redacted pages of analyzed files only, and credential files are withheld.
- **What reaches a real AI provider:** the question, repository-wide counts, the evidence TRACE found, and bounded source excerpts. Obvious secrets are redacted first and credential files are never sent, but redaction is pattern-based. Don't configure a hosted provider for code that must not leave your machine; the mock stays local.
- **The built UI** has a strict Content Security Policy and renders repository text and AI answers as text, never as HTML.

</details>

<br>

## Technology Stack

| Layer | Technology | Confirmed |
|:--|:--|:--|
| Frontend | React 19, TypeScript 7 (strict), Vite 8, plain CSS; no router, state, Markdown or graph library | `frontend/package.json` |
| Backend | Python 3.11+, FastAPI, Pydantic 2, Uvicorn | `backend/requirements.txt`, `pyproject.toml` |
| Parsing / AST | Python `ast`; tree-sitter 0.24–0.25 with 12 language grammars | `backend/requirements.txt` |
| Graph storage | In-process memory, no database | `backend/app/graph/store.py` |
| AI providers | Anthropic (official SDK, default model `claude-opus-5-5`) or the offline mock | `backend/app/ai/providers` |
| Tests | pytest (backend), Vitest (frontend) | `requirements-dev.txt`, `package.json` |

<sub>Verified on 2026-10-11 with Python 3.11.9, Node.js 24.21, FastAPI 0.142, tree-sitter 0.25.2, React 19.3, Vite 8.3 and Vitest 5.0.</sub>

<br>

## Getting Started

The backend and frontend are separate processes. Start the backend first.

<details>
<summary><b>1 · Prerequisites</b></summary>

<br>

| Requirement | Version | Where to confirm |
|:--|:--|:--|
| Python | 3.11 or newer | `backend/pyproject.toml` |
| Node.js + npm | 22.12 or newer (Vite 8 alone runs on 20.19+, but Vitest 5 needs 22.12+) | the `engines` field of Vite 8 and Vitest 5 |
| A repository on disk to analyze | — | — |
| AI provider credentials | only for the Anthropic provider | [Configuration](#configuration) |

No system packages: the tree-sitter grammars are prebuilt wheels, and nothing is compiled or installed globally.

</details>

<details>
<summary><b>2 · Backend installation</b></summary>

<br>

```bash
cd backend
python -m venv .venv
source .venv/bin/activate              # macOS / Linux
pip install -r requirements.txt        # runtime
pip install -r requirements-dev.txt    # runtime + tests
```

| Shell | Activate the environment |
|:--|:--|
| PowerShell | `.venv\Scripts\Activate.ps1` |
| cmd.exe | `.venv\Scripts\activate.bat` |
| Git Bash | `source .venv/Scripts/activate` |
| macOS / Linux | `source .venv/bin/activate` |

</details>

<details>
<summary><b>3 · Frontend installation</b></summary>

<br>

```bash
cd frontend
npm install
```

</details>

<details>
<summary><b>4 · Environment configuration</b></summary>

<br>

Nothing is required. Without `TRACE_AI_PROVIDER`, every screen except AI Investigation works, and AI Investigation explains how to configure a provider. The mock provider needs no key and no network. See [Configuration](#configuration).

</details>

<details>
<summary><b>5 · Starting the application</b></summary>

<br>

```powershell
# Terminal 1: backend (PowerShell), answers at http://127.0.0.1:8000
cd backend
.venv\Scripts\Activate.ps1
$env:TRACE_AI_PROVIDER = "mock"   # optional: "mock" (offline) or "anthropic"
python -m app serve               # add --reload while developing
```

```bash
# Terminal 1: backend (macOS / Linux / Git Bash)
cd backend && source .venv/bin/activate
TRACE_AI_PROVIDER=mock python -m app serve
```

```bash
# Terminal 2: frontend, serves http://127.0.0.1:5173/
cd frontend
npm run dev
```

Then:

1. Open **http://127.0.0.1:5173/**. You'll land on `#/overview`.
2. Check the sidebar's **Backend** panel. It should show the backend as reachable.
3. Paste the absolute path of a repository into **Repository path** and press **Analyze**.

The backend's API docs are at http://127.0.0.1:8000/docs. To serve the production build instead: `npm run build`, then `npm run preview` (http://127.0.0.1:4173/).

</details>

<details>
<summary><b>6 · Troubleshooting</b></summary>

<br>

| Symptom | Meaning | Fix |
|:--|:--|:--|
| *"TRACE backend is offline"* notification; sidebar shows **Offline · 127.0.0.1:8000 · not reachable** | The UI can't reach the backend. | Start the backend. Check that nothing else is using port 8000, then reload the UI. |
| Sidebar shows **AI · unknown** | The UI has no AI status from the backend. This shows up alongside *Offline*. | Get the backend online first, then check the [provider configuration](#configuration). |
| AI Investigation says AI isn't configured | `TRACE_AI_PROVIDER` isn't set in the backend's environment. | Restart the backend with `TRACE_AI_PROVIDER=mock` or `anthropic`. |
| Anthropic provider reports missing credentials | No key was found. | Set `TRACE_AI_API_KEY` or `ANTHROPIC_API_KEY`, or log in with `ant auth login`. |
| A repository shows **Not loaded** | The backend restarted and its in-memory graph is gone. | Press *Analyze again*. |
| The path is rejected | It's relative, contains `..`, is a UNC path, or is outside `TRACE_ALLOWED_ROOTS`. | Use the absolute path of a local directory. |
| Port 5173 already in use | Another dev server is running. | Vite moves to the next free port and prints it. To choose one: `npm run dev -- --port 5180`. |
| Port 8000 already in use | Another server is running. | `python -m app serve --port 8001`, and set `VITE_TRACE_API_URL=http://127.0.0.1:8001` in `frontend/.env.local`, then restart `npm run dev`. |

</details>

<br>

## Configuration

### AI providers: mock vs. real

| | Mock provider | Real provider (Anthropic) |
|:--|:--|:--|
| **Use it for** | Running and developing TRACE without model credentials | Real answers from a language model |
| **Enable** | `TRACE_AI_PROVIDER=mock` | `TRACE_AI_PROVIDER=anthropic` |
| **Needs** | Nothing extra | The `anthropic` SDK (in `requirements.txt`) and a key: `TRACE_AI_API_KEY`, `ANTHROPIC_API_KEY` or an `ant auth login` profile |
| **Answers** | Not real analysis: it picks queries from keywords in the question and lists the strongest evidence | Depend on the model and the evidence TRACE found |
| **Data leaves the machine** | No: it runs inside the backend with no network access | Yes: the question, the evidence and redacted source excerpts go to the provider |

### Environment variables

TRACE reads environment variables; it doesn't load `.env` files itself. Invalid values stop the backend at startup. `backend/.env.example` is a commented reference.

| Variable | Purpose | Default |
|:--|:--|:--|
| `TRACE_AI_PROVIDER` | `anthropic` or `mock`; `none` or `off` disables AI | unset (AI off) |
| `TRACE_AI_MODEL` | Model id | `claude-opus-5-5` (Anthropic), `trace-mock-1` (mock) |
| `TRACE_AI_API_KEY` | Provider key. Never logged or returned. | unset |
| `TRACE_AI_EFFORT` | Anthropic effort: `low`, `medium`, `high`, `xhigh`, `max` | model default |
| `TRACE_AI_REQUEST_TIMEOUT` | Seconds per model call | `120` |
| `TRACE_ALLOWED_ROOTS` | Only analyze inside these directories (`;` on Windows, `:` elsewhere) | unset (any) |
| `TRACE_MAX_FILE_SIZE_BYTES` | Larger files are skipped | `1048576` |
| `TRACE_MAX_FILES` | File entries examined per analysis | `50000` |
| `TRACE_MAX_GRAPHS` | Graphs kept in memory | `4` |
| `TRACE_LOG_LEVEL` · `TRACE_LOG_FORMAT` | Logging | `INFO` · `json` |
| `VITE_TRACE_API_URL` | Frontend: where the dev and preview servers forward `/api` (`frontend/.env.local`) | `http://127.0.0.1:8000` |

<details>
<summary><b>All other variables</b></summary>

<br>

| Variable | Default |
|:--|:--|
| `TRACE_AI_TEMPERATURE` (sent only to models that accept it) | `0` |
| `TRACE_AI_MAX_OUTPUT_TOKENS` | `16000` |
| `TRACE_AI_MAX_RETRIES` | `2` |
| `TRACE_AI_REFUSAL_FALLBACK` | `true` |
| `TRACE_AI_STRUCTURED_OUTPUT` | `true` |
| `TRACE_AI_MAX_CONTEXT_CHARS` · `_MAX_EVIDENCE_ITEMS` · `_MAX_FILES` | `60000` · `60` · `25` |
| `TRACE_AI_MAX_SOURCE_LINES` · `_MAX_SNIPPET_LINES` | `400` · `60` |
| `TRACE_AI_MAX_ANSWER_SNIPPET_LINES` · `_CHARACTERS` · `_FILES` | `20` · `3000` · `3` |
| `TRACE_AI_MAX_OPERATIONS` · `_MAX_REASONING_ROUNDS` | `8` · `3` |
| `TRACE_CHAT_MAX_MESSAGES` · `_MAX_MESSAGE_LENGTH` | `10` · `2000` |
| `TRACE_CHAT_MAX_CONTEXT_CHARACTERS` (alias `_MAX_CONTEXT_SIZE`) | `6000` |
| `TRACE_CHAT_MAX_EVIDENCE_ITEMS` (alias `_MAX_REFERENCED_ENTITIES`) | `20` |
| `TRACE_CHAT_MAX_CONVERSATIONS` · `_MAX_MESSAGES_PER_CONVERSATION` | `100` · `200` |
| `TRACE_ALLOWED_HOSTS` (comma-separated) | `localhost,127.0.0.1` |
| `TRACE_ALLOW_UNC_PATHS` | `false` |
| `TRACE_EXTRA_IGNORED_DIRS` · `TRACE_EXTRA_IGNORED_PATTERNS` (comma-separated) | none |
| `TRACE_LARGEST_FILES_LIMIT` · `TRACE_HOTSPOTS_LIMIT` | `10` · `10` |

</details>

<sub>Every variable listed here is read in <code>backend/app/core/config.py</code> or <code>frontend/vite.config.ts</code>. Never put keys in <code>frontend/.env.local</code>: <code>VITE_</code> variables are compiled into the browser bundle.</sub>

### In-app settings

TRACE has a **Settings** view under *System*. It stores its choices in the browser:

- **Appearance:** theme (Obsidian, Midnight, Light), motion (System, Reduced, Full), sidebar.
- **Graph:** node labels, curved or straight edges, node size, animated edge flow, cluster outlines, minimap.
- **Backend:** the address (read-only) with a connection test, the AI provider status, the answer timeout, claim verification, provider and token usage, and source context lines around citations.
- **Workspace data:** clear the analysis history, or forget everything this browser keeps. Nothing on the backend or on disk changes.

<br>

## Testing

```bash
cd backend
python -m pytest        # 1051 passed, 3 skipped (2026-10-11)

cd frontend
npm test                # 29 tests, Vitest (2026-10-11)
npm run build           # strict type-check + production build
```

The 3 skipped backend tests call a real provider and are billed. They run only on request: `TRACE_AI_INTEGRATION=1 python -m pytest tests/test_ai_integration.py -v`. Every other test uses temporary repositories and the mock provider, with no network. What each test file covers is listed in the [technical reference](docs/technical-reference.md#17-running-the-tests).

<br>

## Project Structure

```text
TRACE.AI/
├── backend/                     # FastAPI service (Python)
│   ├── app/
│   │   ├── api/                 # routes: health, analysis, graph, query, ai, chat, source
│   │   ├── analyzers/           # scanner, imports, symbols (ast, tree-sitter), resolution, linking
│   │   ├── graph/               # in-memory knowledge graph, queries, store
│   │   ├── query/               # deterministic query engine
│   │   ├── ai/                  # AI reasoning and providers (anthropic, mock)
│   │   ├── chat/                # conversations
│   │   ├── core/ models/ services/ utils/
│   │   └── cli.py               # python -m app analyze | serve
│   ├── tests/                   # pytest suite
│   ├── requirements.txt, requirements-dev.txt, pyproject.toml, .env.example
│   └── README.md                # backend developer guide
├── frontend/                    # TRACE workspace (React + TypeScript + Vite)
│   ├── src/                     # pages, shell, state, model, components, services, utils, styles
│   ├── package.json, vite.config.ts, tsconfig.json, index.html, .env.example
│   └── README.md
├── design/
│   └── TRACE-design.html        # Claude Design prototype of the interface
├── assets/                      # README images
│   ├── trace-banner.png
│   ├── trace-logo.png
│   ├── architecture-overview.svg
│   ├── nav/                     # header navigation buttons
│   └── screenshots/             # captures of the running app (analyzing Flask)
│       ├── overview.png, analysis.png, architecture.png
│       ├── source-explorer.png, queries.png, ai-investigation.png
│       └── pending.svg          # placeholder for future captures
├── docs/
│   ├── technical-reference.md   # full technical documentation
│   └── README-VALIDATION.md     # checks for README changes
└── README.md
```

<br>

## Limitations

**Confirmed**
- **Local only.** There's no hosted deployment and no authentication. UI and backend run on `127.0.0.1`.
- **Backend required.** Without it the UI reports *Offline*.
- **AI answers need a provider.** The mock provider exists for development and doesn't reason. Real answers need the Anthropic provider and credentials.
- **Memory only.** Graphs and conversations are lost when the backend stops; there's no incremental re-analysis.

<details>
<summary><b>Details</b></summary>

<br>

| Area | What TRACE does today |
|:--|:--|
| Large architecture graphs | Functions and methods are drawn only around the selection and for search matches; entity and relationship filters and directory clusters keep the map usable. No size threshold has been measured. |
| Analysis persistence | Graphs live in backend memory (at most 4, least recently used dropped) and are gone after a restart. Analysis History is browser storage, per browser. |
| Supported languages | 13 languages get symbols and inheritance; calls, references and uses are Python-only. Several more get import analysis only, and other files are indexed without symbols. |
| AI provider requirements | Anthropic is the only real provider. Adding another means implementing `LLMProvider` in `backend/app/ai/providers`. |
| Evidence retrieval | Bounded per model call (60,000 characters, 60 items, 25 files, 400 source lines, by default). Citations, files, lines and backticked names are checked, but TRACE can't check that a claim's wording matches its evidence. |
| Static analysis | Calls through instance attributes, return values, unannotated parameters and dynamic dispatch stay `unresolved`, so TRACE shows fewer connections than exist at runtime, never invented ones. |

</details>

<br>

## Roadmap

**Implemented** (checked in the source and the test suites)
- [x] Overview with repository path input and Analyze
- [x] Workspace, Analyze, Investigate and System views in the sidebar
- [x] Command search (<kbd>Ctrl</kbd> <kbd>K</kbd>)
- [x] Backend and AI status reporting
- [x] Symbol extraction for 13 languages and a Python call graph
- [x] Deterministic query engine with 22 query types
- [x] AI investigation with verified citations (Anthropic or mock)

**Not part of TRACE today**: embeddings or vector search, authentication, Git integration, code changes and autonomous agents.

<br>

## Contributing

1. Open an issue that describes the change.
2. Create a branch, make the change, and run the [tests](#testing).
3. For README changes, follow [`docs/README-VALIDATION.md`](docs/README-VALIDATION.md).
4. Open a pull request that links the issue.

<br>

## License

TRACE has no license yet: the repository contains no `LICENSE` file, and neither `backend/pyproject.toml` nor `frontend/package.json` declares one.

Bundled third-party fonts keep their own license, the SIL Open Font License: Geist and Martian Mono (in `frontend/src/assets/fonts`) and JetBrains Mono (installed from npm).

<br>

<div align="center">
  <img src="assets/trace-logo.png" alt="TRACE logo" width="64">
  <br>
  <sub><b>TRACE</b> · See the code. Understand the system.</sub>
  <br>
  <sub><a href="#contents">Back to top ↑</a></sub>
</div>
