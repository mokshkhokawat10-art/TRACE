# TRACE workspace

The web client of the TRACE backend, implementing the Claude Design interface in
`../design/TRACE-design.html`: overview, repositories and file inventory, source explorer,
architecture map, symbol and dependency explorers, query console, AI investigation with citations
and evidence, analysis history and settings. It is a client only: every fact it shows comes from the
backend API. The full guide (workflow, screens, security, limitations) is section 11 of the
[technical reference](../docs/technical-reference.md); setup is in the [project README](../README.md).

```bash
npm install
npm run dev        # http://127.0.0.1:5173 (the backend must run on http://127.0.0.1:8000)
npm test           # unit tests (Vitest)
npm run build      # type-check + production build into dist/
npm run preview    # serve dist/ on http://127.0.0.1:4173
```

The browser calls `/api/...` on its own origin; the dev and preview servers proxy it to
`VITE_TRACE_API_URL` (default `http://127.0.0.1:8000`, see `.env.example`). Never put API keys in
`VITE_` variables: they are compiled into the bundle. AI credentials belong to the backend.

Code map: `src/services/api.ts` (the only API client), `src/types/` (backend contracts and workspace
state), `src/model/` (client model and graph layouts built from `GET /api/graph/document`),
`src/state/` (contexts), `src/shell/` (sidebar, header, palette, overlays), `src/pages/` (screens),
`src/components/` (graph canvas, inspectors, code view, Markdown, controls, icons), `src/utils/`,
`src/styles/` (design tokens, base, shell, screens).
